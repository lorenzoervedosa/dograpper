"""Page selection of `pack` (commands/_page_selection.py), on tmp_path and without the CLI."""

import os

import click
import pytest

from dograpper.commands._page_selection import PACK_STATE_FILENAME, commit_state, select_pages
from dograpper.lib.manifest import build_manifest, save_manifest
from tests.test_mediawiki import MEDIAWIKI, _page as wiki_page
from tests.test_pack_challenge import CHALLENGE

REAL = "<html><head><title>Doc</title></head><body><h1>Doc</h1><p>%s</p></body></html>" % " ".join(["words here"] * 30)
ERROR = ("<html><head><title>404 Not Found</title></head><body><h1>404 Not Found</h1>"
         "<p>The requested URL was not found.</p></body></html>")
STUB = ('<html><head><meta http-equiv="refresh" content="0; url=/new/"><title>Moved</title></head>'
        "<body><p>Moved to a new page.</p></body></html>")


def _write(root, files):
    os.makedirs(root, exist_ok=True)
    for rel, body in files.items():
        with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
            f.write(body)


def _select(tmp_path, files, **kw):
    src = tmp_path / "docs"
    _write(src, files)
    kw.setdefault("include_exts", "html,htm")
    kw.setdefault("ignore_file", "/nonexistent/.docsignore")
    kw.setdefault("ignore_inline", [])
    return select_pages(str(src), str(tmp_path / "out"), **kw), src


def _names(paths):
    return sorted(os.path.basename(p) for p in paths)


def test_each_skip_reason_is_recorded_and_counted_once(tmp_path):
    sel, _ = _select(tmp_path, {
        "ok.html": REAL, "chal.html": CHALLENGE, "err.html": ERROR, "stub.html": STUB,
        "style.css": "body {}"})
    assert _names(sel.pages) == ["ok.html"]
    assert _names(sel.challenge) == ["chal.html"]
    assert _names(sel.error) == ["err.html"]
    assert _names(sel.stub) == ["stub.html"]
    assert sel.alias == []
    # the .css is an extension split, not a skip pass: found counts every file
    assert (sel.found, sel.excluded) == (5, 4)


def test_ignore_rules_and_own_output_are_left_out(tmp_path):
    src = tmp_path / "docs"
    _write(src, {"a.html": REAL, "b.html": REAL})
    _write(src / "chunks", {"old.html": REAL})
    sel = select_pages(str(src), str(src / "chunks"), include_exts="html,htm", ignore_file="/nonexistent/.docsignore",
                       ignore_inline=["b.html"])
    assert _names(sel.pages) == ["a.html"]
    assert sel.found == 2 and sel.excluded == 1


def test_the_queries_file_is_never_a_page(tmp_path):
    queries = tmp_path / "docs" / "queries.txt"
    sel, _ = _select(tmp_path, {"a.html": REAL, "queries.txt": "q"}, queries_path=str(queries))
    assert sel.found == 1


def test_alias_is_skipped_only_while_its_target_is_selected(tmp_path):
    target = wiki_page(title="T", page_name="T")
    alias = wiki_page(title="T", page_name="T", redirected_from="A")
    sel, _ = _select(tmp_path, {"T.html": target, "A.html": alias})
    assert _names(sel.alias) == ["A.html"] and _names(sel.pages) == ["T.html"]
    # a target that is an error page is gone before aliases are looked for: the alias stays
    err_target = ERROR.replace("<head>", "<head>" + MEDIAWIKI + '<script>RLCONF={"wgPageName":"T"};</script>')
    sel, _ = _select(tmp_path / "two", {"T.html": err_target, "A.html": alias, "ok.html": REAL})
    assert _names(sel.error) == ["T.html"] and sel.alias == []
    assert _names(sel.pages) == ["A.html", "ok.html"]


def test_alias_is_looked_for_before_stubs_are_removed(tmp_path):
    stub_target = STUB.replace(
        "<head>", "<head>" + MEDIAWIKI + '<script>RLCONF={"wgPageName":"T"};</script>')
    alias = wiki_page(title="T", page_name="T", redirected_from="A")
    sel, _ = _select(tmp_path, {"T.html": stub_target, "A.html": alias, "ok.html": REAL})
    assert _names(sel.alias) == ["A.html"] and _names(sel.stub) == ["T.html"]


@pytest.mark.parametrize("page,message", [
    (CHALLENGE, "bot-challenge"), (ERROR, "saved HTTP error"), (STUB, "redirect stub")])
def test_a_corpus_of_only_one_skipped_kind_fails(tmp_path, page, message):
    with pytest.raises(click.ClickException, match=message):
        _select(tmp_path, {"a.html": page})


def _seed(src, out):
    os.makedirs(out, exist_ok=True)
    save_manifest(build_manifest(base_url="", output_dir=str(src)), os.path.join(out, PACK_STATE_FILENAME))


def test_gate_first_run_adds_everything(tmp_path):
    sel, _ = _select(tmp_path, {"a.html": REAL, "b.html": REAL}, delta=True)
    assert not sel.unchanged
    assert sorted(sel.diff.added) == ["a.html", "b.html"]


def test_gate_unchanged_modified_and_removed(tmp_path):
    src = tmp_path / "docs"
    _write(src, {"a.html": REAL, "b.html": REAL, "style.css": "body {}"})
    out = tmp_path / "out"
    _seed(src, out)
    kw = dict(include_exts="html,htm", ignore_file="/nonexistent/.docsignore", ignore_inline=[], delta=True)

    assert select_pages(str(src), str(out), **kw).unchanged

    _write(src, {"a.html": REAL + "<!-- more -->"})
    sel = select_pages(str(src), str(out), **kw)
    assert sel.diff.modified == ["a.html"] and not sel.unchanged

    _write(src, {"a.html": REAL})
    _seed(src, out)
    os.remove(src / "style.css")  # never packed, still a removal: it fires the gate
    sel = select_pages(str(src), str(out), **kw)
    assert sel.diff.removed == ["style.css"] and not sel.unchanged
    assert _names(sel.pages) == ["a.html", "b.html"]


def test_gate_drops_changes_outside_the_selection(tmp_path):
    src = tmp_path / "docs"
    _write(src, {"a.html": REAL, "err.html": ERROR})
    out = tmp_path / "out"
    _seed(src, out)
    _write(src, {"err.html": ERROR + "<!-- edit -->"})
    sel = select_pages(str(src), str(out), include_exts="html,htm", ignore_file="/nonexistent/.docsignore",
                       ignore_inline=[], delta=True)
    assert sel.unchanged


def test_commit_state_is_the_only_writer_and_a_noop_without_delta(tmp_path):
    sel, _ = _select(tmp_path, {"a.html": REAL}, delta=True)
    state = tmp_path / "out" / PACK_STATE_FILENAME
    assert not state.exists()
    commit_state(sel)
    assert state.exists()
    plain, _ = _select(tmp_path / "plain", {"a.html": REAL})
    commit_state(plain)
    assert not (tmp_path / "plain" / "out" / PACK_STATE_FILENAME).exists()


def test_commit_state_failure_names_the_path(tmp_path):
    sel, _ = _select(tmp_path, {"a.html": REAL}, delta=True)
    (tmp_path / "out" / PACK_STATE_FILENAME).mkdir(parents=True)
    with pytest.raises(click.ClickException, match=PACK_STATE_FILENAME):
        commit_state(sel)
