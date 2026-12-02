"""Download subcommand with 4-layer discovery cascade."""

import os
import click
import logging
from typing import Dict, List, Tuple

from ._fire_engine_profile import run_fire_engine
from ._httrack_profile import config_note, resolve_profile, run_httrack
from ..utils.output import say
from ..lib.config_loader import is_explicit, load_config
from ..lib.ignore_parser import normalize_extensions
from ..lib.llms_txt_parser import fetch_llms_txt
from ..lib.manifest import load_manifest, save_manifest, build_manifest, merge_manifests
from ..lib.playwright_crawl import run_playwright_crawl
from ..lib.sitemap_parser import fetch_sitemap
from ..lib.spa_detector import is_spa
from ..lib.url_filter import UrlFilters, filter_urls
from ..lib.wget_mirror import format_failures, run_wget_mirror, run_wget_urls, url_filter_args

logger = logging.getLogger(__name__)

# Minimum URLs a discovery layer must yield to be declared the cascade winner.
# Below this, the layer "falls through" to the next one so that a 2-URL
# llms.txt boilerplate stub does not short-circuit the full crawl.
MIN_URLS_TO_CONSIDER_DISCOVERED = 3


def _snapshot_dir(path: str) -> dict:
    """Snapshot existing files under ``path`` mapping absolute path -> mtime."""
    snapshot: dict = {}
    if not os.path.exists(path):
        return snapshot
    for root, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                snapshot[fp] = os.path.getmtime(fp)
            except OSError:
                pass
    return snapshot


def _compute_stats(
    files_downloaded: List[str],
    pre_snapshot: dict,
    is_incremental: bool,
) -> Tuple[int, int]:
    """Compare post-wget file list against pre-snapshot mtimes.

    Returns (touched, unchanged) counts. In non-incremental mode, everything
    counts as touched.
    """
    if not is_incremental:
        return len(files_downloaded), 0
    touched = 0
    unchanged = 0
    for p in files_downloaded:
        prev_mtime = pre_snapshot.get(p)
        try:
            curr_mtime = os.path.getmtime(p)
        except OSError:
            continue
        if prev_mtime is None or curr_mtime > prev_mtime:
            touched += 1
        else:
            unchanged += 1
    return touched, unchanged


def _url_filters(ctx: click.Context, rules) -> UrlFilters:
    """The --filter rules (CLI tuple or JSON list) as UrlFilters; a bad value is a usage error."""
    src = config_note(not is_explicit(ctx, 'filter'))
    if not isinstance(rules, (list, tuple)) or not all(isinstance(r, str) for r in rules):
        raise click.UsageError(f"--filter{src} must be a list of rules, got {rules!r}")
    try:
        return UrlFilters(rules)
    except ValueError as e:
        raise click.UsageError(f"--filter{src}: {e}")


def _discover_urls(url: str, depth: int, fetch=None,
                   sitemap_hints=(), filters=None) -> Tuple[List[str], str]:
    """Run Layer 1 (llms.txt) then Layer 2 (sitemap). Return (urls, layer).

    Layers 1+2 run unconditionally (regardless of --headless) because
    llms.txt/sitemap are the canonical authoritative indexes for SPAs like
    Mintlify; skipping them under --headless would throw away the strongest
    signal on the exact code path designed for SPAs.

    The httrack profile passes its ``fetch`` (shared pacing and robots cache) and
    the robots.txt ``sitemap_hints``; without them the parsers use their own HTTP,
    exactly as before. ``filters`` (--filter) scopes both lists.
    """
    parser_kw: dict = {}
    sitemap_kw: dict = {}
    if fetch is not None:
        parser_kw = {"fetch": fetch}
        sitemap_kw = {"fetch": fetch, "extra_candidates": sitemap_hints}

    logger.info("[cascade] layer-1 llms.txt: probing")
    llms_urls = fetch_llms_txt(url, **parser_kw)
    filtered_llms = filter_urls(llms_urls, url, depth, filters)
    logger.info(
        f"[cascade] layer-1 llms.txt: raw={len(llms_urls)} in-scope={len(filtered_llms)}"
    )
    if len(filtered_llms) >= MIN_URLS_TO_CONSIDER_DISCOVERED:
        logger.info(
            f"[cascade] layer-1 llms.txt: WIN (>={MIN_URLS_TO_CONSIDER_DISCOVERED})"
        )
        return filtered_llms, "llms.txt"

    logger.info("[cascade] layer-2 sitemap.xml: probing")
    sitemap_urls = fetch_sitemap(url, **sitemap_kw)
    filtered_sitemap = filter_urls(sitemap_urls, url, depth, filters)
    logger.info(
        f"[cascade] layer-2 sitemap: raw={len(sitemap_urls)} in-scope={len(filtered_sitemap)}"
    )
    if len(filtered_sitemap) >= MIN_URLS_TO_CONSIDER_DISCOVERED:
        logger.info(
            f"[cascade] layer-2 sitemap: WIN (>={MIN_URLS_TO_CONSIDER_DISCOVERED})"
        )
        return filtered_sitemap, "sitemap.xml"

    return [], "none"


def _run_download_cascade(
    url: str,
    output: str,
    depth: int,
    delay: int,
    include_extensions: str,
    manifest_data,
    headless: bool,
    report_lines: List[str],
    verbose: bool,
    filters: UrlFilters,
) -> Tuple[int, int, Dict[str, str]]:
    """Orchestrate the 4-layer cascade. Returns (downloaded, skipped) counts and
    the URL each written file was fetched from; wget's failed-URL summary lines
    are appended to `report_lines`."""
    is_incremental = bool(manifest_data)

    # Layers 1+2 — authoritative URL discovery (always, even under --headless).
    discovered_urls, winning_layer = _discover_urls(url, depth, filters=filters)

    if discovered_urls:
        if headless:
            logger.info(
                f"[cascade] layer-4 playwright: hydrating {len(discovered_urls)} "
                f"seed URLs from {winning_layer}"
            )
            try:
                result = run_playwright_crawl(
                    url, output, depth, delay, include_extensions,
                    manifest_data, seed_urls=discovered_urls, filters=filters,
                )
            except RuntimeError as e:
                raise click.ClickException(str(e))
            if not result.success:
                raise click.ClickException("Playwright seeded crawl failed.")
            skipped = result.files_skipped
            downloaded = max(0, len(result.files_downloaded) - skipped)
            return downloaded, skipped, result.urls

        logger.info(
            f"[cascade] layer-3 wget -i: fetching {len(discovered_urls)} URLs from {winning_layer}"
        )
        pre_snapshot = _snapshot_dir(output) if is_incremental else {}
        try:
            wget_res = run_wget_urls(
                discovered_urls, output, delay, include_extensions,
            )
        except RuntimeError as e:
            raise click.ClickException(str(e))
        if not wget_res.success:
            raise click.ClickException("wget -i failed.")
        report_lines.extend(format_failures(wget_res.failed, verbose))

        # Sanity: if the fetched pages are empty shells, fall through to
        # playwright with the discovered URLs as seeds (v2 Critic layer-1
        # stale-URLs gap).
        if is_spa(output):
            logger.info(
                "[cascade] layer-4 playwright: SPA detected post-wget-i, "
                "re-hydrating seed URLs"
            )
            logger.info("SPA detected, falling back to playwright")
            try:
                result = run_playwright_crawl(
                    url, output, depth, delay, include_extensions,
                    manifest_data, seed_urls=discovered_urls, filters=filters,
                )
            except RuntimeError as e:
                raise click.ClickException(str(e))
            if not result.success:
                raise click.ClickException("Playwright seeded fallback failed.")
            skipped = result.files_skipped
            downloaded = max(0, len(result.files_downloaded) - skipped)
            return downloaded, skipped, {**wget_res.urls, **result.urls}

        return (*_compute_stats(wget_res.files_downloaded, pre_snapshot, is_incremental),
                wget_res.urls)

    # No discovery — legacy fallback path.
    if headless:
        logger.info("[cascade] layer-4 playwright: no discovered URLs, direct crawl")
        try:
            result = run_playwright_crawl(
                url, output, depth, delay, include_extensions, manifest_data,
                filters=filters,
            )
        except RuntimeError as e:
            raise click.ClickException(str(e))
        if not result.success:
            raise click.ClickException("Playwright crawl failed.")
        skipped = result.files_skipped
        downloaded = max(0, len(result.files_downloaded) - skipped)
        return downloaded, skipped, result.urls

    logger.info("[cascade] layer-3 wget --mirror: link-graph fallback")
    pre_snapshot = _snapshot_dir(output) if is_incremental else {}
    try:
        wget_res = run_wget_mirror(
            url, output, depth, delay, include_extensions,
            incremental=is_incremental, filters=filters,
        )
    except RuntimeError as e:
        raise click.ClickException(str(e))
    report_lines.extend(format_failures(wget_res.failed, verbose))

    touched, unchanged = _compute_stats(
        wget_res.files_downloaded, pre_snapshot, is_incremental
    )

    html_count = sum(
        1 for p in wget_res.files_downloaded if p.lower().endswith((".html", ".htm"))
    )
    mirror_too_shallow = wget_res.success and html_count <= 1

    if wget_res.success and (is_spa(output) or mirror_too_shallow):
        if mirror_too_shallow and not is_spa(output):
            logger.info(
                f"[cascade] layer-4 playwright: --mirror yielded only {html_count} "
                f"HTML file(s) (likely client-rendered index)"
            )
        logger.info("SPA detected, falling back to playwright")
        logger.info("[cascade] layer-4 playwright: SPA detected after --mirror")
        try:
            result = run_playwright_crawl(
                url, output, depth, delay, include_extensions, manifest_data,
                filters=filters,
            )
        except RuntimeError as e:
            raise click.ClickException(str(e))
        if not result.success:
            raise click.ClickException("Playwright fallback crawl failed.")
        skipped = result.files_skipped
        downloaded = max(0, len(result.files_downloaded) - skipped)
        return downloaded, skipped, {**wget_res.urls, **result.urls}

    return touched, unchanged, wget_res.urls


@click.command(
    epilog=(
        "\b\n"
        "Examples:\n"
        "  dograpper download https://docs.rust-lang.org -o ./rust-docs\n"
        "  dograpper download https://react.dev --headless -o ./react-docs --delay 500\n"
        "  dograpper download https://docs.python.org/3/ -o ./py -d 3 --include-extensions html,md\n"
    )
)
@click.argument('url', type=str, required=True)
@click.option('--output', '-o', required=True, type=click.Path(),
              help="Directory the site is mirrored into; created if missing. Also the default home of the manifest.")
@click.option('--depth', '-d', type=int, default=0, show_default=True,
              help="Depth limit; 0 (default) means no limit. wget, Playwright and httrack crawls: maximum link hops from the start URL. URL lists from llms.txt and sitemap (any downloader): maximum extra path segments below the start URL.")
@click.option('--headless', is_flag=True, default=False, show_default=True,
              help="Skip wget and crawl directly with Playwright, which runs the page JavaScript. Use for single-page apps whose HTML is empty without it.")
@click.option('--delay', type=int, default=0, show_default=True,
              help="Pause between requests, in milliseconds, to avoid hammering the server. 0 (default) adds no pause.")
@click.option('--include-extensions', type=str, default="html,md,txt", show_default=True,
              help="Comma-separated file extensions to keep from the mirror; other files are discarded. Default: html,md,txt.")
@click.option('--manifest', type=str, default=".dograpper-manifest.json", show_default=True,
              help="JSON cache file for incremental downloads; a relative path "
                   "resolves against --output")
@click.option('--filter', multiple=True, metavar='RULE',
              help="URL rule in HTTrack syntax, repeatable: +pattern accepts, -pattern "
                   "refuses, the last match wins (e.g. --filter '-*' --filter '+example.com/wiki/On*')")
@click.option('--downloader', type=click.Choice(['wget', 'httrack', 'fire-engine']),
              default='wget', show_default=True,
              help="Download backend: wget (default), the httrack profile (pure-Python fetch "
                   "and crawl), or fire-engine (httrack crawl over a curl_cffi browser-"
                   "fingerprint transport, for docs behind a TLS-checking WAF)")
@click.option('--proxy', type=str, default=None,
              help="[fire-engine] Proxy URL for every request (e.g. http://user:pass@host:port)")
@click.option('--impersonate', type=str, default='chrome', show_default=True,
              help="[fire-engine] curl_cffi browser profile to impersonate (e.g. chrome124)")
@click.option('--user-agent', type=str, default=None,
              help="[httrack, fire-engine] User-Agent header. Default: the dograpper identifier under httrack; the impersonated browser profile's own User-Agent under fire-engine. A value given here replaces it; under fire-engine it also drops the profile's sec-ch-ua client hints.")
@click.option('--header', multiple=True, default=(), metavar="'NAME: VALUE'",
              help="[httrack, fire-engine] Extra request header, repeatable; also the "
                   "\"header\" list in .dograpper.json. A header named like one the profile "
                   "sends takes its place (your spelling of the name is kept), any other is "
                   "added; robots.txt requests carry them too. 'User-Agent: X' acts exactly "
                   "as --user-agent X. Host, Content-Length, Transfer-Encoding and Connection "
                   "are refused, as are values with CR, LF or NUL.")
@click.option('--cookies', type=click.Path(dir_okay=False, writable=True), default=None,
              metavar='FILE',
              help="[httrack, fire-engine] Netscape cookies.txt jar, as HTTrack -%K: its "
                   "matching cookies are sent (#HttpOnly_ lines included), every Set-Cookie of "
                   "the run is taken in, and the jar is written back to FILE at the end, "
                   "created owner-only (0600) when missing. A --header 'Cookie: …' line wins "
                   "over it. Default: no jar file; httrack sends no cookie, and fire-engine "
                   "keeps the site's cookies for the run alone.")
@click.option('--browser-headers/--no-browser-headers', default=True,
              help="[httrack] Send the headers a browser sends, as HTTrack -%Q: Sec-Fetch-* and "
                   "Upgrade-Insecure-Requests to an https or loopback URL, and, when "
                   "--user-agent names Chrome or Edge 108+ or Firefox 90+, that browser's "
                   "Accept values, Accept-Language, header order and (Chrome, Edge, over "
                   "https) client hints. Default: on; --no-browser-headers sends HTTrack's "
                   "plain header set.")
@click.option('--browser-login', is_flag=True, default=False,
              help="[httrack, fire-engine] Before the run, open a Chromium window on the start "
                   "URL: log in, or pass a challenge, as a person, then press Enter in the "
                   "terminal. The run then uses that browser's cookies. Under httrack it also "
                   "uses the browser's own User-Agent (so --user-agent is refused); under "
                   "fire-engine the window presents the run's User-Agent and client hints "
                   "instead, the impersonated profile's or --user-agent's. With --cookies FILE "
                   "the cookies are saved for reuse. Needs Playwright and a display. Default: "
                   "off.")
@click.option('--no-robots', is_flag=True, default=False,
              help="[httrack, fire-engine] Ignore robots.txt")
@click.option('--connections', type=click.IntRange(min=1), default=4, show_default=True,
              help="[httrack, fire-engine] Parallel connections (clamped to 8 unless --disable-security-limits)")
@click.option('--max-conn-rate', type=click.FloatRange(min=0, min_open=True), default=5.0,
              show_default=True,
              help="[httrack, fire-engine] Max connections opened per second")
@click.option('--max-bandwidth', type=click.IntRange(min=1), default=100000, show_default=True,
              help="[httrack, fire-engine] Max bandwidth in bytes/second")
@click.option('--timeout', type=click.FloatRange(min=0, min_open=True), default=120.0,
              show_default=True, help="[httrack, fire-engine] Per-request timeout in seconds")
@click.option('--retries', type=click.IntRange(min=0), default=2, show_default=True,
              help="[httrack, fire-engine] Retries per URL")
@click.option('--max-links', type=click.IntRange(min=1), default=100000, show_default=True,
              help="[httrack, fire-engine] Max URLs fetched per run")
@click.option('--max-retry-after', type=click.IntRange(min=0), default=60, show_default=True,
              help="[httrack, fire-engine] Max seconds honored from Retry-After / Crawl-delay")
@click.option('--disable-security-limits', is_flag=True, default=False,
              help="[httrack, fire-engine] Lift the connection, rate and bandwidth clamps")
@click.option('--no-parse-scripts', is_flag=True, default=False,
              help="[httrack, fire-engine] Do not scan scripts, event handlers and stylesheets for links "
                   "(HTTrack -j4, which also stops CSS links). Default: scanned, as HTTrack does")
@click.option('--no-extended-parsing', is_flag=True, default=False,
              help="[httrack, fire-engine] Do not guess links from quoted strings in other attributes and "
                   "in scripts (HTTrack -%P0). Default: guessed, as HTTrack does")
@click.option('--cache', type=click.IntRange(0, 2), default=None,
              help="[httrack, fire-engine] Cache mode, as HTTrack -C: 0 ignores the manifest (every file "
                   "fetched in full, its records left as they were), 1 trusts it (a recorded "
                   "file still on disk at its recorded size is not requested, HTTrack "
                   "--continue), 2 revalidates each recorded file (HTTrack --update). "
                   "Default: 2 when -o holds a manifest, else 1")
@click.option('--updatehack', is_flag=True, default=False,
              help="[httrack, fire-engine] Keep a recorded file other than a page, script or stylesheet "
                   "when a 200 announces the size it has on disk (and, on a revalidation, the "
                   "size recorded); its body is not read (HTTrack -%s). Default: off, as in "
                   "HTTrack")
@click.option('--changes', is_flag=True, default=False,
              help="[httrack, fire-engine] Write hts-changes.json in -o: which files this run left new, "
                   "changed, unchanged or gone against the previous run (HTTrack -%d). "
                   "Default: off, as in HTTrack")
@click.option('--do-not-recatch', is_flag=True, default=False,
              help="[httrack, fire-engine] Do not fetch again a recorded file other than a page, script "
                   "or stylesheet that was erased or emptied since: it is left empty and "
                   "reported (HTTrack -%n). Default: off, fetched again in full, as in "
                   "HTTrack")
@click.pass_context
def download(ctx: click.Context, url: str, output: str, depth: int, headless: bool, delay: int, include_extensions: str, manifest: str, filter: Tuple[str, ...], downloader: str, proxy, impersonate: str, user_agent, header: Tuple[str, ...], cookies, browser_headers: bool, browser_login: bool, no_robots: bool, connections: int, max_conn_rate: float, max_bandwidth: int, timeout: float, retries: int, max_links: int, max_retry_after: int, disable_security_limits: bool, no_parse_scripts: bool, no_extended_parsing: bool, cache, updatehack: bool, do_not_recatch: bool, changes: bool):
    """Mirror a documentation site locally for offline processing.

    Discovers URLs via a 4-layer cascade: llms.txt → sitemap.xml → wget --mirror →
    Playwright (bounded hydration). Layers 1+2 run even with --headless so
    SPAs that publish authoritative indexes (Mintlify, Stripe, Anthropic) are
    handled correctly.

    Downloads are incremental via a JSON manifest.
    """
    ctx.ensure_object(dict)
    config_path = ctx.obj.get('CONFIG_PATH', '.dograpper.json')

    cli_params = {
        'output': output,
        'depth': depth,
        'headless': headless,
        'delay': delay,
        'include_extensions': include_extensions,
        'manifest': manifest,
        'filter': filter,
        'downloader': downloader,
        'proxy': proxy,
        'impersonate': impersonate,
        'user_agent': user_agent,
        'header': header,
        'cookies': cookies,
        'browser_headers': browser_headers,
        'browser_login': browser_login,
        'no_robots': no_robots,
        'connections': connections,
        'max_conn_rate': max_conn_rate,
        'max_bandwidth': max_bandwidth,
        'timeout': timeout,
        'retries': retries,
        'max_links': max_links,
        'max_retry_after': max_retry_after,
        'disable_security_limits': disable_security_limits,
        'no_parse_scripts': no_parse_scripts,
        'no_extended_parsing': no_extended_parsing,
        'cache': cache,
        'updatehack': updatehack,
        'do_not_recatch': do_not_recatch,
        'changes': changes,
    }
    merged_params = load_config(config_path, 'download', cli_params, ctx)

    output = merged_params.get('output', output)
    depth = merged_params.get('depth', depth)
    headless = merged_params.get('headless', headless)
    delay = merged_params.get('delay', delay)
    include_extensions = normalize_extensions(
        merged_params.get('include_extensions', include_extensions)
    )
    manifest_name = merged_params.get('manifest', manifest)
    # Relative to -o, not the CWD, so a re-run from anywhere finds it (#95).
    manifest_path = os.path.join(output, manifest_name)

    downloader = merged_params.get('downloader', downloader)
    if downloader not in ('wget', 'httrack', 'fire-engine'):
        raise click.UsageError(
            f"invalid downloader {downloader!r}; allowed: wget, httrack, fire-engine")
    proxy = merged_params.get('proxy', proxy)
    impersonate = merged_params.get('impersonate', impersonate)
    if downloader != 'fire-engine':  # no silent fallback: a misplaced flag is an error
        if proxy is not None:
            raise click.UsageError("--proxy requires --downloader fire-engine")
        if impersonate != 'chrome':
            raise click.UsageError("--impersonate requires --downloader fire-engine")
    policy_kw, from_config, run_kw = resolve_profile(ctx, merged_params, downloader)
    filters = _url_filters(ctx, merged_params['filter'])
    if downloader == 'wget':
        try:  # wget --mirror's regexes cannot say every rule order: refuse before any fetch
            url_filter_args(filters, url)
        except ValueError as e:
            raise click.UsageError(f"--filter: {e}")
    report_lines: List[str] = []

    os.makedirs(output, exist_ok=True)
    if (not os.path.isabs(manifest_name) and not os.path.exists(manifest_path)
            and os.path.isfile(manifest_name)):
        say(f"Note: ignoring {manifest_name} in the current directory (the old "
                   f"default location); the manifest is now kept in -o: {manifest_path}",
                   err=True)
    manifest_data = load_manifest(manifest_path)

    records = None
    if downloader == 'httrack':
        files_downloaded, files_skipped, report_lines, fetched, records = run_httrack(
            url, output, depth, delay, include_extensions, headless,
            bool(ctx.obj.get('VERBOSE')), policy_kw, from_config, _discover_urls, filters,
            previous=manifest_data, **run_kw,
        )
    elif downloader == 'fire-engine':
        files_downloaded, files_skipped, report_lines, fetched, records = run_fire_engine(
            url, output, depth, delay, include_extensions, headless,
            bool(ctx.obj.get('VERBOSE')), policy_kw, from_config, _discover_urls, filters,
            previous=manifest_data, proxy=proxy, impersonate=impersonate, **run_kw,
        )
    else:
        files_downloaded, files_skipped, fetched = _run_download_cascade(
            url, output, depth, delay, include_extensions, manifest_data, headless,
            report_lines, bool(ctx.obj.get('VERBOSE')), filters,
        )

    new_manifest = build_manifest(url, output, fetched, previous=manifest_data,
                                  manifest_path=manifest_path, records=records)
    final_manifest = merge_manifests(manifest_data, new_manifest)
    try:
        save_manifest(final_manifest, manifest_path)
    except OSError as e:
        raise click.ClickException(f"Failed to save manifest to {manifest_path}: {e}")

    total_size = sum(f.size_bytes for f in final_manifest.files.values())

    say("Download complete:")
    say(f"  URL:              {url}")
    say(f"  Output:           {output}")
    say(f"  Files downloaded: {files_downloaded}")
    say(f"  Files skipped:    {files_skipped} (cached)")
    say(f"  Total size:       {total_size / 1024 / 1024:.1f} MB")
    say(f"  Manifest:         {manifest_path}")
    if filters.rules:
        say(f"  Filtered by --filter: {len(filters.excluded)}")
    for line in report_lines:
        say(f"  {line}")
