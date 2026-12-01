"""Seeded-list fetch for the httrack profile: fetch each URL, write only clean 2xx bodies."""

import logging
import os
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from dograpper.lib.manifest import Manifest
from dograpper.lib.url_filter import UrlFilters
from dograpper.utils.atomic_write import atomic_write_bytes
from dograpper.utils.progress import ProgressReporter
from dograpper.utils.redact import redact_url

from .escape import request_target
from .fetcher import REDIRECTS, Fetcher, FetchResult, same_host
from .links import url_key
from .mirror_run import HttrackResult, MirrorRun, Previous, sends
from .naming import NameRegistry, no_page
from .payload import fsize, hypertext
from .policy import NAVIGATION, SITES, FetchMeta, HttrackPolicy, site_of
from .report import RunReport

logger = logging.getLogger(__name__)

MAX_REDIRECTS = 5


# What a run keeps in memory for a browser pass that may follow it (RunResponses): the
# pages of a documentation site are small, the cap only bounds a hostile one.
RUN_RESPONSES_BYTES = 128 * 1024 * 1024


class RunResponses:
    """The 2xx page responses of an engine run, in memory and up to `limit` bytes in total,
    so a browser pass over the same run hands them to the browser instead of requesting each
    page again (#160). A response past the cap is not stored, with no eviction (as
    browser.Navigator's subresource cache: a third such store would call for one shared
    class); a page an update left as it was (304) has no body this run, so is never here."""

    def __init__(self, limit: int = RUN_RESPONSES_BYTES):
        self._limit, self._bytes, self._lock = limit, 0, threading.Lock()
        self._by_url: dict[str, tuple[str, FetchResult]] = {}

    def keep(self, url: str, final: str, res: FetchResult) -> None:
        """`res` answered the request for `url`, at `final` after its redirects."""
        with self._lock:
            if self._bytes + len(res.body) <= self._limit and url not in self._by_url:
                self._bytes += len(res.body)
                self._by_url[url] = (final, res)

    def take(self, url: str) -> tuple[str, FetchResult] | None:
        """(final URL, response) kept for the request for `url`, once: its memory is freed."""
        with self._lock:
            kept = self._by_url.pop(url, None)
            if kept is not None:
                self._bytes -= len(kept[1].body)
            return kept


def seed_redirect_ok(url: str, nxt: str, report: RunReport,
                     filters: UrlFilters | None) -> bool:
    """Whether a seed's redirect from `url` is followed to `nxt`: on the same host only (else
    out of scope in `report`) and unless --filter refuses it (filters.excluded records it)."""
    if not same_host(url, nxt):
        report.out_of_scope.append(redact_url(nxt))
        return False
    return filters is None or filters.decide(nxt) is not False


def save_file(names: NameRegistry, url: str, content_type: str | None, body: bytes,
              exts: set[str], report: RunReport, safe: str, via: str | None, *,
              prefer: str | None = None, changes=None) -> str | None:
    """Save `body`, the answer to `url`, under the name NameRegistry gives it (`prefer` as
    assign() takes it) when --include-extensions keeps that name: atomically, sampled first
    for --changes. Return the file, or None with the cause in `report` (a name outside the
    output, filtered, a failed write). For the calling thread (mirror_site, the Playwright
    path); MirrorRun.save() takes the same steps across threads."""
    path = names.assign(url, content_type, prefer=prefer)
    if path is None:
        report.errors.append((safe, "unsafe local path", via))
    elif exts and os.path.splitext(path)[1].lower() not in exts:
        report.filtered.append(safe)
    else:
        try:
            if changes is not None:
                changes.overwriting(path)
            atomic_write_bytes(path, body)
            return path
        except OSError as exc:  # e.g. file/dir conflict or disk full: recorded, run continues
            report.errors.append((safe, f"write failed: {exc}", via))
    return None


NOT_RECAUGHT = "null-size file not recaught"


def _not_recaught(path: str, report: RunReport, safe: str, via: str | None) -> None:
    """-%n: a missing file is created empty ("erased by user ?), ignoring",
    htsback.c:2466-2480), and the URL is an error at its link (htsmirror.c:476-482)."""
    if not os.path.exists(path):
        try:
            open(path, "xb").close()
        except OSError as exc:
            report.errors.append((safe, f"empty file not created: {exc}", via))
    report.errors.append((safe, NOT_RECAUGHT, via))


def _size_hack(p: Previous, revalidating: bool) -> Callable[[int, dict], bool]:
    """HTTrack -%s at the headers (htsback.c:4281-4357): a 200 for a type that is no
    hypertext keeps the copy on disk when its Content-Length (htslib.c:1610) is that copy's
    size and, on a revalidation, the size recorded for it."""
    def stop(status: int, headers: dict) -> bool:
        if status not in (200, 203) or hypertext(headers.get("content-type")):
            return False
        m = re.match(r"\s*([0-9]+)", headers.get("content-length") or "")
        length, ondisk = (int(m[1]) if m else -1), fsize(p.path)
        if revalidating:  # "matching the cached size" (4283-4336)
            return length >= 0 and p.size == length and ondisk == length
        return ondisk >= 0 and ondisk == length  # "matching the announced size" (4338-4357)
    return stop


def _count(report: RunReport, status: int | None, error: bool) -> None:
    key = "error" if error or status is None else f"{status // 100}xx"
    report.status_counts[key] = report.status_counts.get(key, 0) + 1


def moved_request(url: str, referer: str | None, meta: FetchMeta, target: str, *, front: bool,
                  initiator: str | None) -> tuple[str | None, FetchMeta]:
    """Referer and fetch metadata of `target`, where `url` (requested with `referer` and
    `meta`) redirected, as htsmirror.c hts_mirror_check_moved sends it. A target with a
    known non-page extension, or one saved under the same name, is a fresh link with the
    moved link's parent (htsmirror.c:190-261); any other becomes the link of a stub page
    standing for the moved URL (279-324), so that URL is its Referer (its precedent,
    htscore.c:3424-3426). Both keep the moved link's metadata, with the worst Sec-Fetch-Site
    of the chain (htsfetch.c:452-465); a start URL's (`front`) "none" stays. `initiator` is
    the page whose link began the chain."""
    same_name = url_key(url).casefold() == url_key(target).casefold()  # xroche/httrack#159
    referer = referer if no_page(target) or same_name else url
    if front or not meta.dest:
        site = "none" if front else meta.site
    else:
        hops = (meta.site or site_of(initiator, url), site_of(initiator, target))
        site = max(hops, key=SITES.index)
    return referer, meta._replace(site=site)


def fetch_page(url: str, fetcher: Fetcher, report: RunReport, lock: threading.Lock,
               redirect_ok: Callable[[str, str], bool] | None, *, kind: str = "navigate",
               referer: str | None = None, meta: FetchMeta = NAVIGATION,
               prev: Previous | None = None, names: NameRegistry | None = None,
               tried: Callable[[str], None] | None = None,
               responses: RunResponses | None = None, front: bool = True,
               initiator: str | None = None
               ) -> tuple[str, str, FetchResult | None]:
    """GET `url` for every fetch path: /cdn-cgi/ is never requested, robots.txt is checked
    before each hop, and a redirect is followed (at most MAX_REDIRECTS) only when
    `redirect_ok(url, target)`, called under `lock`, accepts the target; `url` is then a
    start URL (`front`, as a seed is; a linked page says False and the `initiator` page
    that linked it), and each target is requested as moved_request() says. Return ("ok", final
    URL, result) for a 2xx that is no challenge, else ("scoped" | "refused", URL, None)
    with the cause recorded in `report` (an error names the request's referer). Without
    `redirect_ok` a redirect is not followed: ("moved", target, result).

    With `prev`, the file of the previous run this URL leads to, its validators go on the
    request of the hop it came from (sends; `names` checks a redirected one), and any answer
    but a 2xx or a redirect keeps that file: ("kept", URL, result), as HTTrack masks it as a
    304 (htsback.c:4266-4280, 4437-4494); a challenge is also listed as challenged. A failed
    transfer is an error that keeps it too (htsback.c:1307-1321): ("kept", URL, result)
    with result.error set. Without a request, a file -C1 (policy.cache 1) finds at its
    recorded size is ("kept", URL, an empty result), and one erased under -%n
    (prev.erased) ("kept", URL, result) with result.error NOT_RECAUGHT; a 200 that -%s
    (policy.updatehack) takes at its headers is ("kept", URL, result) with
    result.stopped. `tried(url)` is told of each hop requested past robots.txt; `responses`
    keeps each "ok" response (RunResponses)."""
    start = url
    via, hops = (redact_url(referer) if referer else None), 0
    while True:
        safe = redact_url(url)
        try:
            parts = urlsplit(url)
        except ValueError:
            with lock:
                report.errors.append((safe, "malformed URL", via))
            return "refused", url, None
        if parts.path.startswith("/cdn-cgi/"):
            with lock:
                report.out_of_scope.append(safe)
            return "scoped", url, None
        try:
            target = request_target(parts)  # robots sees exactly what goes on the wire
        except ValueError:
            with lock:
                report.errors.append((safe, "malformed URL", via))
            return "refused", url, None
        if not fetcher.robots_for(f"{parts.scheme}://{parts.netloc}").allowed(target):
            with lock:
                report.robots_blocked.append(safe)
            logger.info("robots.txt disallows %s", safe)
            return "refused", url, None
        if tried is not None:
            tried(url)
        mine = sends(prev, url, hops > 0, names)
        if mine and prev.erased:  # -%n: "Null-size file not recaught" (htsback.c:2653-2694)
            with lock:
                _not_recaught(prev.path, report, safe, via)
            return "kept", url, FetchResult(url, error=NOT_RECAUGHT)
        if mine and fetcher.policy.cache == 1 and fsize(prev.path) == prev.size:
            with lock:  # -C1: "File immediately loaded from cache" (htsback.c:2497-2556)
                report.from_cache += 1
            return "kept", url, FetchResult(url)
        # -C1 sends no validator: a file whose size changed is requested in full (2549-2554)
        sent = prev.validators if mine and fetcher.policy.cache != 1 else ()
        stop = _size_hack(prev, bool(sent)) if mine and fetcher.policy.updatehack else None
        res = fetcher.get(url, kind=kind, referer=referer, meta=meta,
                          **({"validators": sent} if sent else {}),
                          **({"stop": stop} if stop else {}))
        # the fetcher keeps a 3xx's Location even when its body fails to decode
        redirect = bool(res.status in REDIRECTS and res.location)
        with lock:
            report.retried += max(res.attempts - 1, 0)
            _count(report, res.status, res.error is not None and not redirect)
            if res.stopped:  # -%s forced a 304: the copy and its record stay
                report.size_kept.append(safe)
                return "kept", url, res
            if res.error is not None and not redirect:
                report.errors.append((safe, res.error, via))
                return ("kept", url, res) if sent else ("refused", url, None)
            if redirect:
                try:
                    nxt = urljoin(url, res.location)
                except ValueError:
                    report.errors.append((safe, "malformed redirect Location", via))
                    return "refused", url, None
                if redirect_ok is None:
                    return "moved", nxt, res
                if not redirect_ok(url, nxt):
                    return "scoped", url, None
                if hops >= MAX_REDIRECTS:
                    report.errors.append((safe, "too many redirects", via))
                    return "refused", url, None
                referer, meta = moved_request(url, referer, meta, nxt, front=front,
                                              initiator=initiator)
                via = redact_url(referer) if referer else None
                url, hops = nxt, hops + 1
                continue
            if sent and (res.challenged or res.status == 304 or not (
                    200 <= res.status < 300 or res.status in REDIRECTS)):
                if res.challenged:
                    report.challenged.append(safe)
                elif res.status == 304:
                    report.not_modified += 1
                else:
                    report.kept.append((safe, f"HTTP {res.status}"))
                return "kept", url, res
            if res.challenged:
                report.challenged.append(safe)
                return "refused", url, None
            if not (res.status and 200 <= res.status < 300):
                report.errors.append((safe, f"HTTP {res.status}", via))
                return "refused", url, None
        if responses is not None:
            responses.keep(start, url, res)
        return "ok", url, res


def fetch_url_list(urls: list[str], output_dir: str, policy: HttrackPolicy,
                   include_extensions: str, *, fetcher: Fetcher | None = None,
                   filters: UrlFilters | None = None,
                   previous: Manifest | None = None,
                   responses: RunResponses | None = None) -> HttrackResult:
    """Fetch `urls` (already scoped and filtered); a redirect target goes through the
    same-host check and `filters` (refusals land in `filters.excluded`) before its GET.
    The links of the saved HTML pages are then rewritten (relink), as wget -i
    --convert-links does. With the `previous` run's manifest, its files are revalidated
    (fetch_page) and a kept one is left byte-identical, relink included. `responses` collects
    the responses fetched, for a browser pass to reuse (RunResponses)."""
    fetcher = fetcher or Fetcher(policy)
    mirror = MirrorRun(output_dir, policy, previous, include_extensions)
    report, lock = mirror.report, mirror.lock
    seeds = list(dict.fromkeys(urls))
    if len(seeds) > policy.max_links:
        seeds, report.partial = seeds[:policy.max_links], True
    refused = [0]  # seeds that ended challenged, refused, errored or robots-blocked
    finished = [0]  # seeds done
    progress = ProgressReporter("httrack", total=len(seeds))

    def redirect_ok(url: str, nxt: str) -> bool:
        return seed_redirect_ok(url, nxt, report, filters)

    def fetch_one(url: str) -> str:
        """Return "refused", "scoped" (skipped by scope/filter), "written" or "kept"."""
        p = mirror.previous(url)
        outcome, final, res = fetch_page(url, fetcher, report, lock, redirect_ok, prev=p,
                                         names=mirror.names, tried=mirror.tried,
                                         responses=responses)
        if outcome == "kept":
            mirror.keep(final, p, requested=url)
            # still fails the front (spec 5.4, 5.8)
            return "refused" if res.challenged or res.error is not None else "kept"
        if outcome != "ok":
            return outcome
        return mirror.save(final, res, requested=url, prev=p)

    def run(seed: str) -> None:
        if fetch_one(seed) == "refused":
            with lock:
                refused[0] += 1
        with lock:
            finished[0] += 1
            progress.update(done=finished[0], size_bytes=mirror.bytes)

    with ThreadPoolExecutor(max_workers=max(policy.connections, 1)) as pool:
        list(pool.map(run, seeds))  # list() re-raises any worker exception
    progress.finish()
    # every seed refused: none wrote a file (a write that lands is "written")
    return mirror.finish(bool(seeds) and refused[0] == len(seeds), seeds)
