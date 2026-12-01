"""Page selection of `pack`: which pages are packed, which were left out and why, and the `--delta` gate.

The order is fixed: walk, ignore rules and extension split, then the skip passes (challenge pages,
error pages, MediaWiki redirect aliases, redirect stubs), then the gate. A redirect alias is
skipped only while its target is still selected, so alias detection runs after the challenge
and error passes and before the stub pass; the gate's narrowing runs after every skip.
"""

import logging
import os
from dataclasses import dataclass, field

import click

from ..lib.ignore_parser import exclude_subtree, filter_files, split_by_extension
from ..utils.challenge import find_challenge_files
from ..utils.error_page import find_error_page_files
from ..utils.mediawiki import find_redirect_aliases
from ..utils.output import say
from ..utils.redirect_stub import find_redirect_stub_files
from ._skip_pages import skip_pages

logger = logging.getLogger(__name__)

# State of the corpus as of the last successful pack, written next to the
# chunks it describes. It cannot be the download manifest: `download` rewrites
# that file after downloading, so it always reflects the current tree and
# would report "nothing changed" on the very run that needs packing.
PACK_STATE_FILENAME = "pack_state.json"


@dataclass
class Selection:
    pages: list                 # absolute paths of the pages to pack
    found: int                  # files found under the input directory
    challenge: list = field(default_factory=list)
    error: list = field(default_factory=list)
    alias: list = field(default_factory=list)
    stub: list = field(default_factory=list)
    diff: object = None         # --delta: the change set, narrowed to ``pages`` but for removals
    unchanged: bool = False     # --delta: nothing changed since the last pack
    state: object = None        # --delta: the corpus state ``commit_state`` records
    state_path: str = ""

    @property
    def excluded(self) -> int:
        return self.found - len(self.pages)


def select_pages(input_dir: str, output_dir: str, *, include_exts, ignore_file, ignore_inline,
                 queries_path: str | None = None, delta: bool = False) -> Selection:
    """The pages `pack` packs from ``input_dir``, and with ``delta`` whether anything changed.

    The queries file drives the ordering and is never corpus content, even inside
    ``input_dir``; the output directory never is either.
    """
    queries_realpath = os.path.realpath(queries_path) if queries_path else None
    all_files = []
    for root, _, files in os.walk(input_dir):
        for f in files:
            fpath = os.path.join(root, f)
            if queries_realpath and os.path.realpath(fpath) == queries_realpath:
                continue
            all_files.append(fpath)
    all_files, own_output_files = exclude_subtree(all_files, output_dir)
    if own_output_files:
        say(f"Excluded own output directory: {own_output_files} file(s) under {output_dir}")

    if not all_files:
        raise click.ClickException(f"No files found in {input_dir}. Did you run `download` first?")

    doc_files, skipped_types = split_by_extension(all_files, include_exts)
    if skipped_types:
        listing = ", ".join(f"{k} x{n}" for k, n in sorted(skipped_types.items()))
        say(f"Skipped non-documentation files: "
            f"{sum(skipped_types.values())} ({listing}). "
            f"Use --include-extensions to pack other extensions.")
    pages = filter_files(doc_files, ignore_file, ignore_inline, input_dir)

    if not pages:
        raise click.ClickException("All files were excluded by ignore rules. Check your .docsignore or --ignore flags.")

    # 6a. Bot-challenge interstitials saved instead of the real page: no content, so keep them out
    challenge = find_challenge_files(pages)
    pages = skip_pages(
        pages, challenge, input_dir,
        f"Warning: {len(challenge)} bot-challenge page(s) skipped "
        "(the source is missing their real content)",
        "Every input file is a bot-challenge page; nothing to pack.")

    # 6a-1. Saved HTTP error pages (404 Not Found...): same handling as the challenge pages (#121)
    error = find_error_page_files(pages)
    pages = skip_pages(
        pages, error, input_dir,
        f"Warning: {len(error)} saved HTTP error page(s) skipped "
        "(the source is missing their real content)",
        "Every input file is a saved HTTP error page; nothing to pack.")

    # 6a-2. MediaWiki redirect aliases: the content of a page that is packed too, under another name (#88)
    alias = find_redirect_aliases(pages)
    pages = skip_pages(
        pages, alias, input_dir,
        f"Note: {len(alias)} redirect alias page(s) skipped "
        "(the page they redirect to is packed)")

    # 6a-3. Redirect stubs (meta refresh + a line of text, e.g. rustdoc's re-export pages): no content of their own (#163)
    stub = find_redirect_stub_files(pages)
    pages = skip_pages(
        pages, stub, input_dir,
        f"Warning: {len(stub)} redirect stub page(s) skipped "
        "(they only redirect to another page)",
        "Every input file is a redirect stub; nothing to pack.")

    selection = Selection(pages=pages, found=len(all_files), challenge=challenge,
                          error=error, alias=alias, stub=stub)
    if delta:
        _gate(selection, input_dir, output_dir)
    return selection


def _gate(selection: Selection, input_dir: str, output_dir: str) -> None:
    """The manifest diff decides WHETHER this run happens, not WHICH files it
    packs: a partial run renumbers chunks from 01 and overwrites the
    artifacts of the files it did not touch. See ADR-0008 / issue #39."""
    from ..lib.manifest import (
        build_manifest, diff_manifests, load_manifest, narrow_diff_to_paths,
    )

    selection.state_path = os.path.join(output_dir, PACK_STATE_FILENAME)
    previous_state = load_manifest(selection.state_path)
    selection.state = build_manifest(base_url="", output_dir=input_dir)
    diff = selection.diff = narrow_diff_to_paths(
        diff_manifests(previous_state, selection.state),
        selection.state,
        (os.path.relpath(f, input_dir).replace(os.sep, '/') for f in selection.pages),
    )

    logger.info(f"[delta] {len(selection.pages)} files packed; "
                f"{len(diff.added)} added, {len(diff.modified)} modified, "
                f"{len(diff.removed)} removed")

    selection.unchanged = not (diff.added or diff.modified or diff.removed)


def commit_state(selection: Selection) -> None:
    """Record the corpus for the next `--delta` run: the only writer of the pack state.

    Called after every other write, so a run that dies partway through does not
    claim these files as packed (issue #39). A no-op without `--delta`.
    """
    if selection.state is None:
        return
    from ..lib.manifest import save_manifest

    try:
        save_manifest(selection.state, selection.state_path)
    except OSError as e:
        raise click.ClickException(f"Failed to save pack state to {selection.state_path}: {e}")
