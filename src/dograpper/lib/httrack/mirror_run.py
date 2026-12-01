"""The Mirror run of the httrack engine: what one pass of a walker knows about its mirror.

A walker (crawl.fetch_url_list, mirror.mirror_site) keeps its scope and order decisions
and fetch_page; it reports to one MirrorRun per pass what happened to each URL, and the
MirrorRun owns the rest: the names (NameRegistry), the previous run's files (Update: the
lookup, the reserved names, which request a file came from), the kept files, the URL each
file is recorded under, link rewriting then stamping, the sorted report, `uncached`
records under --cache 0, the change report (Changes) and the pass's HttrackResult.
"""

import hashlib
import os
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

from dograpper.lib.manifest import RECORD_FIELDS, Manifest
from dograpper.utils.atomic_write import atomic_write_bytes
from dograpper.utils.portable_names import resolve_under
from dograpper.utils.redact import recordable_url, redact_url

from .changes import Changes
from .fetcher import FetchResult
from .links import JS_MIMES, rewrite_file_links, rewrite_links, url_key
from .naming import NameRegistry, mime_type
from .payload import hypertext
from .policy import HttrackPolicy, conditional_headers, response_validators
from .report import RunReport


@dataclass
class HttrackResult:
    success: bool
    files_downloaded: list[str]
    files_skipped: int
    report: RunReport
    front_failed: bool
    urls: dict[str, str] = field(default_factory=dict)  # written file -> seed URL requested
    kept: list[str] = field(default_factory=list)  # files an update kept as they were
    records: dict[str, dict] = field(default_factory=dict)  # file -> manifest RECORD_FIELDS
    changes: tuple[str, str] | None = None  # --changes: (hts-changes.json, summary line)


class Previous(NamedTuple):
    """A file of the previous run that this one revalidates (HTTrack update mode)."""
    url: str                                 # the URL recorded for it
    path: str                                # where it is saved (real path)
    validators: tuple[tuple[str, str], ...]  # policy.conditional_headers
    redirected: bool                         # its URL reached it through a redirect
    record: dict                             # its manifest RECORD_FIELDS, kept with it
    size: int | None = None                  # its recorded size_bytes (--cache 1 checks it)
    erased: bool = False                     # missing or empty since: -%n leaves it so


def _named(name: str | None, path: str) -> bool:
    """`path` is `name` or the -N suffixed name a collision gives it (claim_unique)."""
    if name is None:
        return False
    stem, ext = os.path.splitext(name)
    return re.fullmatch(re.escape(stem) + r"(-[0-9]+)?" + re.escape(ext), path) is not None


def previous_files(previous: Manifest | None, names: NameRegistry, output_dir: str,
                   cache: int | None = None, do_not_recatch: bool = False
                   ) -> dict[str, Previous]:
    """url_key of the recorded URL -> Previous, for each file `previous` recorded and still
    on disk, not empty, as the cache mode (policy.cache) reads the cache: -C2 (None over a
    previous run) revalidates a cached 200 only (htsback.c:2557-2607; 203 is stored as 200,
    4224-4226), with the validators it has (none: a plain request, -%s may keep the file),
    -C1 loads any recorded 2xx (2497-2556), -C0 reads nothing (htscache.c:1174). A file
    erased or emptied since is fetched in full (2414-2492), unless `do_not_recatch` (-%n)
    and its type is no hypertext: it is `erased` then (2466-2480, 2653-2694). A file not
    named as its URL would be (an edited manifest) is left out, so a manifest never chooses
    where a page is written; one reached through a redirect is checked against the hop
    that reaches it (sends)."""
    if cache == 0:
        return {}
    root, out = os.path.realpath(output_dir), {}
    for key, e in sorted((previous.files if previous else {}).items()):
        validators = conditional_headers(e.etag, e.last_modified)
        path = resolve_under(root, e.local_path or key)
        status = e.status if type(e.status) is int else None  # an edited manifest: no bool
        ok = status is not None and 200 <= status < 300
        present = bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0
        erased = (do_not_recatch and bool(path) and not present and ok
                  and not hypertext(e.content_type))  # data on disk only (htscache.c:264)
        usable = erased or present and (ok if cache == 1 else status in (200, 203))
        if not (e.url and usable):
            continue
        try:
            k = url_key(e.url)
            if not e.redirected and not _named(names.name_of(e.url, e.content_type), path):
                continue
        except ValueError:  # an unusable URL (an edited manifest)
            continue
        out.setdefault(k, Previous(e.url, path, validators, bool(e.redirected),
                                   {f: getattr(e, f) for f in RECORD_FIELDS}, e.size_bytes,
                                   erased))
    return out


def uncached(records: dict[str, dict], urls: Mapping[str, str], previous: Manifest | None,
             output_dir: str) -> dict[str, dict]:
    """The records of a -C0 run (file -> URL requested in `urls`): HTTrack writes no cache
    then (htscache.c:59, 1174), and the previous one survives as it was, so each file keeps
    the record the previous run made for its URL, and one it did not record gets none."""
    root = os.path.realpath(output_dir)
    old = {resolve_under(root, e.local_path or k): e
           for k, e in (previous.files if previous else {}).items()}

    def kept(f: str) -> dict:
        e = old.get(f)
        if e is None or e.url is None or e.url != recordable_url(urls[f]):
            return dict.fromkeys(RECORD_FIELDS)
        return {x: getattr(e, x) for x in RECORD_FIELDS}
    return {f: kept(f) for f in records}


def sends(p: Previous | None, url: str, redirected: bool, names: NameRegistry | None) -> bool:
    """Whether `url` (reached through a redirect or not) is where `p`'s file came from: its
    request carries p's validators and its answer takes p's name. A file recorded through a
    redirect is the hop whose name is exactly that file's; a chain leading elsewhere now
    gets plain requests, as HTTrack has no cache entry for its new target."""
    if p is None or redirected != p.redirected:
        return False
    return not p.redirected or names.name_of(url, p.record["content_type"]) == p.path


def record_of(res: FetchResult) -> dict:
    """RECORD_FIELDS of the 2xx response `res` a file is saved from ("redirected" aside),
    with the MD5 of its payload as received (HTTrack --changes, htschanges.c:299-345)."""
    etag, last_modified = response_validators(res.headers)
    return {"status": res.status, "content_type": res.headers.get("content-type"),
            "etag": etag, "last_modified": last_modified,
            "payload_md5": hashlib.md5(res.body).hexdigest()}


def extension_set(include_extensions: str) -> set[str]:
    """--include-extensions as the dotted, lower-case extensions it keeps; empty keeps all.
    (lib/ignore_parser.split_by_extension parses the same flag for pack.)"""
    return {"." + e.strip().lower().lstrip(".") for e in include_extensions.split(",")
            if e.strip()}


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec"
_NUMBER = re.compile(r"[ \t\n\v\f\r]*\+?([0-9]+)")  # hts_scan_llint, after a "+" zone sign


def file_time(date: str | None) -> int | None:
    """Seconds since the epoch HTTrack stamps a saved file with, from its recorded
    Last-Modified or Date, read as htsdate.c convert_time_rfc822 (pivot 50) reads it:
    tokens split on blanks, "-", ":" and ","; a three-letter month name; the first five
    numbers are the day, then year, hour, minute and second, or hour, minute, second and
    year when the fifth has four digits; a two-digit year up to 50 is 20xx; any zone is
    ignored (GMT); no range check. None when it does not read, or reads as 0 or -1
    (hts_tm_filetime, htsdate.c:200-208)."""
    if not date or len(date) > 200:
        return None
    month, nums = None, []
    for tok in re.sub("[-:,]", " ", date.lower()).split(" "):
        if len(tok) == 3 and _MONTHS.find(tok) % 4 == 0:
            month = _MONTHS.find(tok) // 4
        elif (m := _NUMBER.match(tok)) and int(m[1]) <= 2**31 - 1 and len(nums) < 5:
            nums.append(int(m[1]))
    if month is None or len(nums) < 5:
        return None
    day, n1, n2, n3, n4 = nums
    if n4 >= 1000:
        year, hour, minute, second = n4, n1, n2, n3
    else:
        hour, minute, second = n2, n3, n4
        year = n1 + 2000 if n1 <= 50 else n1 + 1900 if n1 < 1000 else n1
    # htsdate.c hts_utc_seconds: days from the civil date, years counted from March
    y = year - (month < 2)
    yoe = y - y // 400 * 400
    doy = (153 * ((month + 10) % 12) + 2) // 5 + day - 1
    days = y // 400 * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468
    t = days * 86400 + hour * 3600 + minute * 60 + second
    return None if t in (0, -1) else t


def stamp(files: Mapping[str, str], fields: Mapping[str, dict], report: RunReport) -> None:
    """Set the access and modification times of each file this run wrote (file -> URL
    requested for it) to file_time() of its record, as HTTrack does once a file is
    complete (htscore.c:451-452, htsback.c:2119-2128); a failure is an error of the
    report, the file kept."""
    for path, url in files.items():
        t = file_time(fields[path]["last_modified"])
        if t is not None:
            try:
                os.utime(path, (t, t))
            except (OSError, OverflowError, ValueError) as exc:
                report.errors.append((redact_url(url), f"file time not set: {exc}", None))


def relink(pages: Mapping[str, str], local: Mapping[str, str], report: RunReport,
           scripts: Mapping[str, tuple[str, str | None, bool]] | None = None, *,
           parse_scripts: bool = True, extended_parsing: bool = True) -> None:
    """Rewrite the links of the saved HTML `pages` (file -> URL it was fetched from) and of
    the saved stylesheets and `scripts` (file -> (URL, page that loaded a script or None,
    stylesheet?)) as HTTrack -K0 does, `local` mapping links.url_key() to saved files; the
    links the script scans take are rewritten under the same switches. A failure is an
    error of the report, the file keeps its links."""
    def one(path: str, url: str, rewrite, **kw) -> None:
        try:
            with open(path, "rb") as f:
                body = f.read()
            new = rewrite(body, url, path, local, parse_scripts=parse_scripts,
                          extended_parsing=extended_parsing, **kw)
            if new is not body:
                atomic_write_bytes(path, new)
        except OSError as exc:
            report.errors.append((redact_url(url), f"link rewrite failed: {exc}", None))

    for path, url in pages.items():
        one(path, url, rewrite_links)
    for path, (url, page, css) in (scripts or {}).items():
        one(path, url, rewrite_file_links, css=css, page=page,
            page_path=local.get(url_key(page)) if page else None)


class MirrorRun:
    """One pass of a walker over `output_dir`, an update of the `previous` run's mirror
    when there is one. Every call but finish(), made once they are done, may come from the
    walker's worker threads: the run state and the report stay under `lock`, the one
    fetch_page records the report under, and a write, or the wait for another thread's
    write of the same file, happens outside it. The lock is reentrant: mirror_site handles each response under it (and so writes under
    it, on its one handling thread)."""

    def __init__(self, output_dir: str, policy: HttrackPolicy, previous: Manifest | None,
                 include_extensions: str):
        self._output_dir, self._policy, self._previous = output_dir, policy, previous
        self.names = NameRegistry(output_dir)
        self._prev = previous_files(previous, self.names, output_dir, policy.cache,
                                    policy.do_not_recatch)
        for p in self._prev.values():  # a file an update may keep: only its URL gets it back
            self.names.reserve(p.path)
        # local path, as the previous manifest names it -> the URL it recorded
        self.recorded_url = {e.local_path or k: e.url
                             for k, e in (previous.files if previous else {}).items() if e.url}
        self._changes = Changes(output_dir, previous, policy.cache) if policy.changes else None
        self.tried = self._changes and self._changes.tried  # fetch_page(tried=)
        self.exts = extension_set(include_extensions)
        self.report, self.lock = RunReport(), threading.RLock()
        self.bytes_written = 0
        self._written: set[str] = set()
        self._kept: set[str] = set()         # disjoint from _written: the first claim wins
        self._writing: dict[str, threading.Event] = {}  # file -> set once its write ended
        self._fields: dict[str, dict] = {}   # file -> record_of() its response, or the kept one
        # file -> (redirected?, URL requested): of several requests reaching one file, the
        # one that needed no redirect, else the smallest, whichever thread came first
        self._claims: dict[str, tuple[bool, str]] = {}
        self._reached: list[tuple[str, str]] = []  # (url_key, file), in the order reached
        self._saved: dict[str, str] = {}     # url_key -> the file last reached for it
        self._moved: dict[str, str] = {}     # url_key -> url_key of its redirect target
        self._asked: dict[str, set[str]] = {}  # url_key -> URLs links asked for (not redirects)
        self._pages: dict[str, str] = {}     # written HTML file -> URL, for relink
        self._scripts: dict[str, tuple] = {}  # written stylesheet or script -> relink's tuple

    def previous(self, url: str) -> Previous | None:
        """The previous run's file recorded for `url`, which its request revalidates."""
        try:
            return self._prev.get(url_key(url))
        except ValueError:  # a malformed URL: fetch_page records it
            return None

    def _claim(self, path: str, requested: str | None, redirected: bool) -> None:
        if requested is not None:
            c = (redirected, requested)
            self._claims[path] = min(self._claims[path], c) if path in self._claims else c

    def _reach(self, path: str, *urls: str | None) -> None:
        for u in urls:
            if u is not None:
                k = url_key(u)
                self._reached.append((k, path))
                self._saved[k] = path

    @property
    def saved_count(self) -> int:
        """How many URLs got a file so far, written or kept."""
        with self.lock:
            return len(self._saved)

    def saved_to(self, url: str) -> str | None:
        """The file written or kept for `url` itself (not through its redirect)."""
        k = url_key(url)
        with self.lock:
            return self._saved.get(k)

    def moved(self, url: str, target: str) -> None:
        """`url` answered a redirect to `target`, which the walker queues as its own URL."""
        k, t = url_key(url), url_key(target)
        with self.lock:
            self._moved[k] = t

    def asked(self, url: str) -> None:
        """A link asked for `url` (the URL the walker queued for its url_key): the file it
        leads to, itself or through redirects, may be recorded under it."""
        k = url_key(url)
        with self.lock:
            self._asked.setdefault(k, set()).add(url)

    def keep(self, url: str, prev: Previous, *, requested: str | None = None) -> None:
        """`prev`'s file was kept for `url` (fetch_page's "kept"); `requested`: the URL whose
        redirects led to `url`, when the walker records that one."""
        self.names.assign(url, prev.record["content_type"], prefer=prev.path)
        with self.lock:
            self._claim(prev.path, requested, url != requested)
            self._reach(prev.path, url, requested)
            if prev.path not in self._written:
                self._kept.add(prev.path)
                self._fields[prev.path] = prev.record

    def save(self, url: str, res: FetchResult, *, requested: str | None = None,
             prev: Previous | None = None, referer: str | None = None,
             via: str | None = None) -> str:
        """Write `res`, the 2xx answer to `url` (`requested`, prev: as keep() takes them),
        under the name NameRegistry gives it when --include-extensions keeps that name:
        atomically, sampled first for --changes. Return "written" (also when another request
        wrote or kept that file first), "scoped" (filtered) or "refused" (no safe name, or
        the write failed), the cause in the report, at `via` (the redacted referer). A script
        takes the links of `referer`, the page that loaded it, when relinked."""
        # crawl.save_file takes the same steps on one thread, for the browser pass (#216)
        safe = redact_url(url)
        ctype = res.headers.get("content-type")
        redirected = requested is not None and url != requested
        mine = prev.path if sends(prev, url, redirected, self.names) else None
        path = self.names.assign(url, ctype, prefer=mine)
        if path is None:
            with self.lock:
                self.report.errors.append((safe, "unsafe local path", via))
            return "refused"
        if self.exts and os.path.splitext(path)[1].lower() not in self.exts:
            with self.lock:
                self.report.filtered.append(safe)
            return "scoped"
        while True:
            with self.lock:
                if path in self._kept or (path in self._written and path not in self._writing):
                    self._claim(path, requested, redirected)  # same file from several seeds
                    self._reach(path, requested)
                    return "written"
                if path not in self._writing:
                    self._written.add(path)
                    self._writing[path] = threading.Event()
                    self._claim(path, requested, redirected)
                    break
                pending = self._writing[path]
            pending.wait()  # another thread writes this file: written only if it lands
        try:
            if self._changes is not None:
                self._changes.overwriting(path)
            atomic_write_bytes(path, res.body)
        except OSError as exc:  # e.g. file/dir conflict or disk full: recorded, run continues
            with self.lock:
                self._written.remove(path)
                self._claims.pop(path, None)
                self.report.errors.append((safe, f"write failed: {exc}", via))
            return "refused"
        finally:
            with self.lock:
                self._writing.pop(path).set()
        with self.lock:
            self.bytes_written += len(res.body)
            self._fields[path] = record_of(res)
            self._reach(path, url, requested)
            mime = mime_type(ctype)
            if mime == "text/html":
                self._pages[path] = url
            elif mime == "text/css" or mime in JS_MIMES:  # a script: its page's base
                self._scripts[path] = (url, None if mime == "text/css" else referer,
                                       mime == "text/css")
        return "written"

    def finish(self, front_failed: bool, seeds: list[str] | None = None) -> HttrackResult:
        """End the pass: rewrite the links of the files written (-K0), stamp them, sort the
        report and return the result. A file asked for by links is recorded under one of
        the URLs that reach it (asked), itself or through redirects (moved). The change
        report lists the files in the order of `seeds` (the URL each is recorded under),
        else in the order they were reached."""
        saved = {k: p for k, p in self._reached if p in self._written or p in self._kept}

        def file_of(k: str) -> str | None:
            hops = set()
            while k not in saved and k in self._moved and k not in hops:
                hops.add(k)
                k = self._moved[k]
            return saved.get(k)

        local = {k: f for k in (*saved, *self._moved) if (f := file_of(k))}
        relink(self._pages, local, self.report, self._scripts,
               parse_scripts=self._policy.parse_scripts,
               extended_parsing=self._policy.extended_parsing)
        for k, asked in self._asked.items():
            if (f := file_of(k)) is not None:
                for u in asked:
                    self._claim(f, u, k not in saved)  # reached through a redirect
        stamp({p: u for p, (_, u) in self._claims.items() if p in self._written},
              self._fields, self.report)
        r = self.report
        for urls in (r.challenged, r.robots_blocked, r.out_of_scope, r.filtered, r.kept,
                     r.size_kept):
            urls.sort()
        r.errors.sort(key=lambda e: (e[0], e[1]))
        files = sorted(self._written)
        chosen = sorted(self._claims.items())
        urls = {p: u for p, (_, u) in chosen}
        records = {p: {**self._fields[p], "redirected": d} for p, (d, _) in chosen}
        if self._policy.cache == 0:
            records = uncached(records, urls, self._previous, self._output_dir)
        changes = None
        if self._changes is not None:
            if seeds is None:
                order = list(dict.fromkeys(p for _, p in self._reached))
            else:
                rank = {s: i for i, s in enumerate(seeds)}  # threads finish in any order
                order = sorted(self._claims, key=lambda p: rank[self._claims[p][1]])
            changes = self._changes.report(order, self._written, urls, self._fields)
        return HttrackResult(bool(files or self._kept), files, len(self._kept), r,
                             front_failed, urls, sorted(self._kept), records, changes)
