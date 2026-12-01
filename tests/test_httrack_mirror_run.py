"""MirrorRun (lib/httrack/mirror_run.py), the run state of one engine pass, on tmp_path with
no server: a walker's events are played by hand (save() for a 2xx body, keep() for the
previous file a revalidation kept, finish() at the end of the pass). The walkers' own
tests (test_httrack_crawl, test_httrack_mirror) keep what goes on the wire."""

import hashlib
import json
import os

import pytest

from dograpper.lib.httrack.fetcher import FetchResult
from dograpper.lib.httrack.mirror_run import MirrorRun, file_time
from dograpper.lib.httrack.policy import build_policy
from dograpper.lib.httrack.report import format_report
from dograpper.lib.manifest import RECORD_FIELDS, Manifest, ManifestEntry, build_manifest

B = "http://h.test"
LM = "Mon, 01 Jan 2024 00:00:00 GMT"
JAN1 = 1704067200  # LM
HTML = {"content-type": "text/html"}
TXT = {"content-type": "text/plain"}


def answer(body: bytes, headers=HTML, status: int = 200) -> FetchResult:
    return FetchResult("", status, dict(headers), body)


def new_run(out, previous=None, exts="html,txt", **kw) -> MirrorRun:
    return MirrorRun(str(out), build_policy(**kw), previous, exts)


def seeded(out, pages: dict, previous=None, **kw):
    """A pass that saves each `pages` URL -> answer, requested as itself; its result."""
    run = new_run(out, previous, **kw)
    for url, res in pages.items():
        run.save(url, res, requested=url, prev=run.previous(url))
    return run.finish(False, list(pages))


def manifest(res, out) -> Manifest:
    """The manifest a download saves after `res`."""
    return build_manifest(B + "/", str(out), res.urls, records=res.records)


def file(out, name: str) -> str:
    return os.path.realpath(os.path.join(out, "h.test", name))


# -- the URL each file is recorded under, and its record --

@pytest.mark.parametrize("order", [("b", "t", "a"), ("a", "b", "t"), ("b", "a")])
def test_of_several_requests_reaching_one_file_one_is_recorded(tmp_path, order):
    """Whichever request reached the file first: the one that needed no redirect, else the
    smallest URL."""
    run = new_run(tmp_path)
    for name in order:
        run.save(f"{B}/t", answer(b"<p>t</p>"), requested=f"{B}/{name}")
    res = run.finish(False, [f"{B}/{n}" for n in order])
    t = file(tmp_path, "t.html")
    want = f"{B}/t" if "t" in order else f"{B}/a"
    assert res.files_downloaded == [t] and res.urls == {t: want}
    assert res.records[t]["redirected"] is (want != f"{B}/t")


def test_the_record_holds_what_a_revalidation_needs(tmp_path):
    res = seeded(tmp_path, {
        f"{B}/a": answer(b"<p>a</p>", {**HTML, "etag": '"a1"', "last-modified": LM}),
        f"{B}/d": answer(b"<p>d</p>", {**HTML, "date": "Tue, 02 Jan 2024 00:00:00 GMT"})})
    run = new_run(tmp_path / "r")
    run.save(f"{B}/new", answer(b"<p>n</p>", {**HTML, "etag": '"n1"'}), requested=f"{B}/old")
    moved = run.finish(False, [f"{B}/old"])
    recs = {os.path.basename(p): r for p, r in {**res.records, **moved.records}.items()}
    assert recs["a.html"] == {"status": 200, "content_type": "text/html", "etag": '"a1"',
                              "last_modified": LM, "redirected": False,
                              "payload_md5": hashlib.md5(b"<p>a</p>").hexdigest()}
    assert recs["d.html"]["etag"] is None  # the Date stands for a missing Last-Modified
    assert recs["d.html"]["last_modified"] == "Tue, 02 Jan 2024 00:00:00 GMT"
    assert recs["new.html"]["redirected"] is True and recs["new.html"]["etag"] == '"n1"'
    assert moved.urls == {file(tmp_path / "r", "new.html"): f"{B}/old"}


def test_the_record_keeps_the_md5_of_the_payload_as_received(tmp_path):
    """--changes compares a parsed page by its payload, the body before -K0 rewrote its
    links (htschanges.c:299-345); the record keeps that MD5, the file on disk differs."""
    body = b'<a href="b">b</a>'
    res = seeded(tmp_path, {f"{B}/a": answer(body), f"{B}/b": answer(b"<p>b</p>")})
    a = file(tmp_path, "a.html")
    assert open(a, "rb").read() == b'<a href="b.html">b</a>'  # relinked
    assert res.records[a]["payload_md5"] == hashlib.md5(body).hexdigest()


@pytest.mark.parametrize("linked", [False, True])
def test_a_crawled_file_is_recorded_under_a_url_a_link_asked_for(tmp_path, linked):
    """The crawl's events: links ask for URLs (asked), a redirect's target is queued as a URL
    of its own (moved). A file is recorded under a URL asked for that leads to it, one that
    needed no redirect first; the change report follows the order files were reached."""
    run = new_run(tmp_path, changes=True)
    for name in ("z", "old", *(["new"] if linked else [])):
        run.asked(f"{B}/{name}")
    run.moved(f"{B}/old", f"{B}/new")
    run.save(f"{B}/z", answer(b"<p>z</p>"))
    run.save(f"{B}/new", answer(b"<p>n</p>"))
    new, z = file(tmp_path, "new.html"), file(tmp_path, "z.html")
    assert run.saved_to(f"{B}/new") == new and run.saved_to(f"{B}/old") is None
    assert run.saved_count == 2
    res = run.finish(False)
    recorded = f"{B}/new" if linked else f"{B}/old"
    assert res.urls == {new: recorded, z: f"{B}/z"}
    assert res.records[new]["redirected"] is not linked and not res.records[z]["redirected"]
    assert [e["url"] for e in json.loads(res.changes[0])["new"]] == [f"{B}/z", recorded]


# -- the first claim on a file wins: written and kept stay disjoint --

def test_a_kept_file_is_never_written_over(tmp_path):
    first = seeded(tmp_path, {f"{B}/x": answer(b"<p>x</p>", {**HTML, "etag": '"x1"'})})
    run = new_run(tmp_path, manifest(first, tmp_path))
    x = file(tmp_path, "x.html")
    run.keep(f"{B}/x", run.previous(f"{B}/x"), requested=f"{B}/x")
    assert run.save(f"{B}/x", answer(b"<p>x v2</p>"), requested=f"{B}/y") == "written"
    res = run.finish(False, [f"{B}/x", f"{B}/y"])
    assert res.files_downloaded == [] and res.kept == [x] and res.files_skipped == 1
    assert open(x, "rb").read() == b"<p>x</p>"
    assert res.urls == {x: f"{B}/x"} and res.records == {x: first.records[x]}


def test_a_written_file_is_never_counted_kept(tmp_path):
    first = seeded(tmp_path, {f"{B}/x": answer(b"<p>x</p>", {**HTML, "etag": '"x1"'})})
    run = new_run(tmp_path, manifest(first, tmp_path))
    p = run.previous(f"{B}/x")
    run.save(f"{B}/x", answer(b"<p>x v2</p>", {**HTML, "etag": '"x2"'}), requested=f"{B}/x",
             prev=p)
    run.keep(f"{B}/x", p, requested=f"{B}/x")
    res = run.finish(False, [f"{B}/x"])
    x = file(tmp_path, "x.html")
    assert res.files_downloaded == [x] and res.kept == [] and res.files_skipped == 0
    assert open(x, "rb").read() == b"<p>x v2</p>" and res.records[x]["etag"] == '"x2"'


def test_a_new_url_never_takes_the_name_of_a_file_the_update_may_keep(tmp_path):
    """Names come in the walker's order; a URL new to the site must not overwrite a file
    whose URL comes later (NameRegistry.reserve): only that URL gets the name back."""
    first = seeded(tmp_path, {f"{B}/a/x": answer(b"<p>x</p>", {**HTML, "etag": '"x1"'})})
    run = new_run(tmp_path, manifest(first, tmp_path))
    run.save(f"{B}/a/X", answer(b"<p>new page</p>"), requested=f"{B}/a/X")
    run.keep(f"{B}/a/x", run.previous(f"{B}/a/x"), requested=f"{B}/a/x")
    res = run.finish(False, [f"{B}/a/X", f"{B}/a/x"])
    x, x2 = file(tmp_path, "a/x.html"), file(tmp_path, "a/X-2.html")
    assert res.files_downloaded == [x2] and res.kept == [x]
    assert open(x, "rb").read() == b"<p>x</p>" and open(x2, "rb").read() == b"<p>new page</p>"
    assert sorted(os.listdir(os.path.dirname(x))) == sorted(["x.html", "X-2.html"])


# -- link rewriting, then stamping (-K0, file times) --

def test_written_files_are_relinked_then_stamped_and_kept_ones_left_alone(tmp_path):
    """htscore.c:451-452, htsback.c:2119-2128: a written file's times are its recorded
    Last-Modified, set once its links are rewritten; a kept copy is neither rewritten nor
    stamped."""
    first = seeded(tmp_path, {f"{B}/k": answer(b'<a href="a">a</a>',
                                               {**HTML, "etag": '"k1"', "last-modified": LM})})
    k, a = file(tmp_path, "k.html"), file(tmp_path, "a.html")
    kept = open(k, "rb").read()
    assert kept == f'<a href="{B}/a">a</a>'.encode()  # a was not saved: absolute
    os.utime(k, (1234567890, 1234567890))
    run = new_run(tmp_path, manifest(first, tmp_path))
    run.keep(f"{B}/k", run.previous(f"{B}/k"), requested=f"{B}/k")
    run.save(f"{B}/a", answer(b'<a href="k">k</a>', {**HTML, "last-modified": LM}),
             requested=f"{B}/a")
    res = run.finish(False, [f"{B}/k", f"{B}/a"])
    assert (os.stat(a).st_mtime, os.stat(a).st_atime) == (JAN1, JAN1)  # before any read
    assert open(a, "rb").read() == b'<a href="k.html">k</a>'
    assert os.stat(k).st_mtime == 1234567890
    assert res.kept == [k] and open(k, "rb").read() == kept


def test_a_relinked_stylesheet_is_stamped_after_its_links_are_rewritten(tmp_path):
    """relink() rewrites a saved stylesheet's links after its write (#133); its file time is
    set after that, as HTTrack sets it once the file is complete. The crawl's events: links
    ask for each URL, a stylesheet is saved with the page that loaded it."""
    css = {"content-type": "text/css", "last-modified": LM}
    run = new_run(tmp_path, exts="html,css")
    for name in ("", "a.css", "b.css"):
        run.asked(f"{B}/{name}")
    run.save(f"{B}/", answer(b'<link rel="stylesheet" href="a.css">'))
    run.save(f"{B}/a.css", answer(f'@import "{B}/b.css";'.encode(), css), referer=f"{B}/")
    run.save(f"{B}/b.css", answer(b"p{}", css), referer=f"{B}/a.css")
    run.finish(False)
    a = file(tmp_path, "a.css")
    assert os.stat(a).st_mtime == JAN1
    assert open(a, "rb").read() == b'@import "b.css";'  # relinked


def test_a_link_to_a_seed_redirected_to_a_file_already_written_is_rewritten_to_it(tmp_path):
    """The seeded list: `old` redirects to new.html, which another seed wrote first; a page
    linking `old` gets the local file all the same."""
    run = new_run(tmp_path)
    assert run.save(f"{B}/new.html", answer(b"<p>new</p>"), requested=f"{B}/new.html") == "written"
    assert run.save(f"{B}/new.html", answer(b"<p>new</p>"), requested=f"{B}/old") == "written"
    run.save(f"{B}/a.html", answer(b'<a href="old">old</a>'), requested=f"{B}/a.html")
    res = run.finish(False, [f"{B}/new.html", f"{B}/old", f"{B}/a.html"])
    new = file(tmp_path, "new.html")
    assert open(file(tmp_path, "a.html"), "rb").read() == b'<a href="new.html">old</a>'
    assert res.files_downloaded == [file(tmp_path, "a.html"), new]
    assert res.urls[new] == f"{B}/new.html"


def test_file_time_failure_is_reported_and_the_file_kept(tmp_path, monkeypatch):
    def refuse(path, times):
        raise PermissionError("read-only")
    monkeypatch.setattr("dograpper.lib.httrack.mirror_run.os.utime", refuse)
    res = seeded(tmp_path, {f"{B}/a": answer(b"<p>a</p>", {**HTML, "last-modified": LM})})
    assert open(res.files_downloaded[0], "rb").read() == b"<p>a</p>" and res.success
    assert res.report.errors == [(f"{B}/a", "file time not set: read-only", None)]


@pytest.mark.parametrize("date, expected", [
    ("Sun, 06 Nov 1994 08:49:37 GMT", 784111777),    # IMF-fixdate
    ("Sunday, 06-Nov-94 08:49:37 GMT", 784111777),   # RFC 850
    ("Sun Nov  6 08:49:37 1994", 784111777),         # asctime: a four-digit fifth number
    ("Sun, 06 Nov 1994 08:49:37 +0100", 784111777),  # any zone is ignored (GMT)
    ("Sun, 06 Nov 50 08:49:37 GMT", 2551337377),     # a two-digit year up to 50 is 20xx
    ("Sun, 06 Nov 51 08:49:37 GMT", -572886623),     # ... above, 19xx
    ("Wed, 32 Jan 2024 00:00:00 GMT", JAN1 + 31 * 86400),  # no range check
    ("Thu, 01 Jan 1970 00:00:00 GMT", None),         # 0 is never applied
    ("Sun, 06 Nov 1994", None), ("garbage", None), ("", None), (None, None),
])
def test_file_time_reads_dates_as_htsdate_c(date, expected):
    """htsdate.c convert_time_rfc822 (pivot 50) and hts_tm_filetime: lenient tokens, the
    first five numbers, the zone ignored, 0 or -1 never applied (htsdate.c:53-157, 200-208)."""
    assert file_time(date) == expected


# -- the previous run's files, as each cache mode reads them (--cache, -%n) --

PREVIOUS = {"ok.txt": answer(b"ok", {**TXT, "etag": '"o"'}),
            "plain.txt": answer(b"plain", TXT),  # no validator at all
            "nonauth.txt": answer(b"nonauth", {**TXT, "etag": '"n"'}, status=203),
            "partial.txt": answer(b"partial", {**TXT, "etag": '"p"'}, status=206)}


@pytest.mark.parametrize("cache, read", [
    (None, {"ok.txt", "plain.txt", "nonauth.txt"}),  # -C2 over a previous run
    (2, {"ok.txt", "plain.txt", "nonauth.txt"}),
    (1, {"ok.txt", "plain.txt", "nonauth.txt", "partial.txt"}),
    (0, set()),
])
def test_the_cache_mode_chooses_the_previous_files_read(tmp_path, cache, read):
    """-C2 revalidates a cached 200 (203 is stored as 200) with the validators it has, none
    for a plain request (htsback.c:2557-2607, 4224-4226); -C1 loads any recorded 2xx
    (2497-2556); -C0 reads nothing (htscache.c:1174)."""
    first = seeded(tmp_path, {f"{B}/{n}": r for n, r in PREVIOUS.items()})
    run = new_run(tmp_path, manifest(first, tmp_path), cache=cache)
    found = {n: run.previous(f"{B}/{n}") for n in PREVIOUS}
    assert {n for n, p in found.items() if p is not None} == read
    if "ok.txt" in read:
        assert found["ok.txt"].validators == (("If-None-Match", '"o"'),)
        assert found["plain.txt"].validators == () and found["ok.txt"].size == 2
        assert found["ok.txt"].path == file(tmp_path, "ok.txt")


@pytest.mark.parametrize("do_not_recatch", [False, True])
def test_a_file_erased_since_is_fetched_in_full_unless_do_not_recatch(tmp_path,
                                                                     do_not_recatch):
    """htsback.c:2414-2492: a file missing or empty is fetched again; under -%n one that is
    no hypertext is `erased` instead (2466-2480), a page never (htscache.c:264)."""
    first = seeded(tmp_path, {f"{B}/n.txt": answer(b"notes", {**TXT, "etag": '"n"'}),
                              f"{B}/e.txt": answer(b"empty me", {**TXT, "etag": '"e"'}),
                              f"{B}/p": answer(b"<p>p</p>", {**HTML, "etag": '"p"'})})
    previous = manifest(first, tmp_path)
    os.remove(file(tmp_path, "n.txt")), os.remove(file(tmp_path, "p.html"))
    open(file(tmp_path, "e.txt"), "wb").close()
    run = new_run(tmp_path, previous, do_not_recatch=do_not_recatch)
    assert run.previous(f"{B}/p") is None
    for name in ("n.txt", "e.txt"):
        p = run.previous(f"{B}/{name}")
        assert (p is not None and p.erased) if do_not_recatch else p is None


def test_an_edited_manifest_never_chooses_where_a_page_is_written(tmp_path):
    (tmp_path / "notes.txt").write_bytes(b"my own notes")
    entry = dict(size_bytes=1, etag='"a1"', status=200, content_type="text/html")
    run = new_run(tmp_path, Manifest(B, "", {
        "x": ManifestEntry(url=f"{B}/a", local_path="notes.txt", **entry),
        "y": ManifestEntry(url="http://[bad", local_path="notes.txt", **entry)}))
    assert run.previous(f"{B}/a") is None and run.previous("http://[bad") is None


def test_cache_0_keeps_the_previous_records_and_reads_no_previous_file(tmp_path):
    """-C0 writes no cache (htscache.c:59, 1174): each file keeps the record the previous
    run made for its URL (the next -C2 run revalidates against it), one it did not record
    has none, and the change report has no index."""
    first = seeded(tmp_path, {f"{B}/a": answer(b"<p>a</p>", {**HTML, "etag": '"a1"'})})
    previous = manifest(first, tmp_path)
    res = seeded(tmp_path, {f"{B}/a": answer(b"<p>a, new</p>", {**HTML, "etag": '"a2"'}),
                            f"{B}/c": answer(b"<p>c</p>", {**HTML, "etag": '"c1"'})},
                 previous, cache=0, changes=True)
    a, c = file(tmp_path, "a.html"), file(tmp_path, "c.html")
    assert res.files_downloaded == [a, c] and res.kept == []
    assert open(a, "rb").read() == b"<p>a, new</p>"
    assert res.records[a] == first.records[a] and res.records[a]["etag"] == '"a1"'
    assert res.records[c] == dict.fromkeys(RECORD_FIELDS)
    data = json.loads(res.changes[0])
    assert data["first_crawl"] is None and data["gone"] == []


# -- the change report (--changes) --

def test_the_change_report_lists_the_files_in_seed_order(tmp_path):
    """The seeded list's threads report in any order; the change report follows the seeds."""
    seeds = [f"{B}/z", f"{B}/a", f"{B}/m"]
    run = new_run(tmp_path, changes=True)
    for s in reversed(seeds):
        run.save(s, answer(b"<p>x</p>"), requested=s)
    res = run.finish(False, seeds)
    data = json.loads(res.changes[0])
    assert data["first_crawl"] is True and [e["url"] for e in data["new"]] == seeds
    assert res.changes[1] == ("Change report: first crawl, 3 files mirrored, nothing to "
                              "compare against (hts-changes.json)")


def test_the_change_report_sorts_written_kept_and_gone_files(tmp_path):
    first = seeded(tmp_path, {f"{B}/{n}": answer(f"<p>{n}</p>".encode(), {**HTML, "etag": '"1"'})
                              for n in ("a", "b", "g")})
    run = new_run(tmp_path, manifest(first, tmp_path), changes=True)
    run.keep(f"{B}/a", run.previous(f"{B}/a"), requested=f"{B}/a")
    run.save(f"{B}/b", answer(b"<p>b, v2</p>"), requested=f"{B}/b", prev=run.previous(f"{B}/b"))
    run.save(f"{B}/c", answer(b"<p>c</p>"), requested=f"{B}/c")
    res = run.finish(False, [f"{B}/a", f"{B}/b", f"{B}/c"])
    data = json.loads(res.changes[0])
    assert {b: [(e["url"], os.path.basename(e["file"])) for e in data[b]]
            for b in ("new", "changed", "unchanged", "gone")} == {
        "new": [(f"{B}/c", "c.html")], "changed": [(f"{B}/b", "b.html")],
        "unchanged": [(f"{B}/a", "a.html")], "gone": [("", "g.html")]}
    assert data["changed"][0]["previous_size"] == 8 and data["changed"][0]["size"] == 12


# -- the report, sorted once --

def test_the_report_lists_are_sorted_whichever_thread_filled_them(tmp_path):
    """fetch_page fills the report on the walkers' worker threads, in the order they finish;
    finish() sorts each list once, so the report reads the same on every run."""
    run = new_run(tmp_path)
    r = run.report
    r.challenged[:] = [f"{B}/c2", f"{B}/c1"]
    r.robots_blocked[:] = [f"{B}/r2", f"{B}/r1", f"{B}/r3"]
    r.out_of_scope[:] = [f"{B}/o2", f"{B}/o1"]
    r.filtered[:] = [f"{B}/f2", f"{B}/f1"]
    r.kept[:] = [(f"{B}/k2", "HTTP 500"), (f"{B}/k1", "timed out")]
    r.size_kept[:] = [f"{B}/s2", f"{B}/s1"]
    res = run.finish(False, [])
    assert {n: getattr(res.report, n) for n in ("challenged", "robots_blocked", "out_of_scope",
                                                 "filtered", "kept", "size_kept")} == {
        "challenged": [f"{B}/c1", f"{B}/c2"],
        "robots_blocked": [f"{B}/r1", f"{B}/r2", f"{B}/r3"],
        "out_of_scope": [f"{B}/o1", f"{B}/o2"],
        "filtered": [f"{B}/f1", f"{B}/f2"],
        "kept": [(f"{B}/k1", "timed out"), (f"{B}/k2", "HTTP 500")],
        "size_kept": [f"{B}/s1", f"{B}/s2"]}


def test_the_report_never_shows_the_credentials_or_tokens_of_a_url(tmp_path, monkeypatch):
    """Each report line MirrorRun writes (save, stamp, relink) carries the URL redacted
    (utils/redact.py): userinfo dropped, a credential-looking query value masked."""
    def refuse(*args, **kwargs):
        raise PermissionError("read-only")
    monkeypatch.setattr("dograpper.lib.httrack.mirror_run.os.utime", refuse)
    monkeypatch.setattr("dograpper.lib.httrack.mirror_run.rewrite_links", refuse)
    s, q = "http://user:pw@h.test/docs", "?token=abc123"
    run = new_run(tmp_path)
    events = [(f"{s}/%2e%2e/%2e%2e/p.html{q}", answer(b"<p>p</p>")),  # leaves the mirror
              (f"{s}/f.png{q}", answer(b"png", {"content-type": "image/png"})),
              (f"{s}/x.txt", answer(b"x", TXT)),
              (f"{s}/x.txt/y.html{q}", answer(b"<p>y</p>")),  # x.txt is a file: no dir
              (f"{s}/t.html{q}", answer(b"<p>t</p>", {**HTML, "last-modified": LM}))]
    assert [run.save(u, r, requested=u) for u, r in events] == [
        "refused", "scoped", "written", "refused", "written"]
    res = run.finish(False, [u for u, _ in events])
    r = "http://h.test/docs"
    assert [(u, m.split(":")[0], via) for u, m, via in res.report.errors] == [
        (f"{r}/%2e%2e/%2e%2e/p.html?token=REDACTED", "unsafe local path", None),
        (f"{r}/t.html?token=REDACTED", "file time not set", None),
        (f"{r}/t.html?token=REDACTED", "link rewrite failed", None),
        (f"{r}/x.txt/y.html?token=REDACTED", "write failed", None)]
    assert res.report.filtered == [f"{r}/f.png?token=REDACTED"]
    text = "\n".join(format_report(res.report, verbose=True))
    assert "user:pw" not in text and "abc123" not in text
