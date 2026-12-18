# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions are
dated: `YYYY.M` for the month of the release (`2027.3`), `YYYY.M.N` for a
further release in the same month (`2027.3.1`).

Nothing has been released yet, so every entry sits under `## [Unreleased]`.
Entries start after the withdrawn v0.3.3 release (commit `71870e0`,
2026-04-21); for anything earlier, read `git log`.

## How to update this file

**What earns an entry.** A change belongs here exactly when a user can observe
it without reading the source: the CLI surface (a command, a flag, printed
output, an exit code), the files a run writes or the format of those files, the
GitHub Action's inputs/outputs/behaviour, or an install or runtime requirement.
Everything else — internal refactors, tests, tooling, docs — earns nothing.

**Which section.** Derive it from the Conventional Commit type:

| Commit | Section |
|---|---|
| `feat:` introducing new surface | `Added` |
| `feat:` or `fix:` that alters documented behaviour on purpose | `Changed` |
| `fix:` restoring intended behaviour | `Fixed` |
| removal of existing surface | `Removed` |
| surface kept but slated for removal | `Deprecated` |
| anything with a security impact | `Security` |
| `refactor:` `test:` `chore:` `ci:` `build:` `docs:` | *(none)* |

A `refactor:` or `chore:` that would need an entry was mistyped — it changed
behaviour, so it is a `feat:` or a `fix:`.

**When.** In the same pull request that makes the change, appended to
`## [Unreleased]`. Never reconstructed in a batch at release time.

**Granularity.** One line per user-visible change, not per commit: five commits
that build one flag are one entry. A contract change links its ADR and issue.

**Releasing.** Rename `## [Unreleased]` to `## [YYYY.M] - YYYY-MM-DD`, open a
fresh empty `## [Unreleased]` above it, and set `version` in `pyproject.toml`
to the same `YYYY.M` in the same commit — `dograpper --version` reads the
installed package metadata, so a tag without the bump ships a binary that
misreports itself. Tag it `vYYYY.M`. Write the month without a leading zero
(`2027.3`, not `2027.03`): Python packaging normalizes it away, so the
installed version would not match the tag. Until the first release, `version`
stays `0.0.0.dev0`.

`tests/test_changelog.py` enforces the mechanical half of these rules.

## [Unreleased]

### Added

- `download --downloader httrack --headless`, and the profile's fallback for a
  result that looks client-rendered, run Playwright under the profile instead
  of failing: every navigation is fetched by the profile's own client (TLS,
  headers, pacing, robots.txt, the challenge policy) and handed to the
  browser, so a challenge or a refused page is aborted before it renders and
  no challenge script runs; redirects, scope, names, link rewriting and
  manifest records follow the engine, and after an engine fetch the browser's
  report follows under `Playwright pass:`. `--cache`, `--updatehack`,
  `--do-not-recatch` and `--changes` with `--headless` are a usage error
  (exit 2), since no page is revalidated there. ([#78])

- `download --downloader fire-engine` (and on `sync`): the httrack crawl over a
  `curl_cffi` transport that sends a browser TLS/HTTP-2 fingerprint, for docs
  behind a WAF that rejects the stdlib handshake. Adds `--proxy` and
  `--impersonate` (an explicit `--user-agent` replaces the impersonated
  profile's User-Agent); needs the optional `fire-engine` extra (`curl_cffi`, plus
  `brotli` and `zstandard` to decode what the browser profile accepts), and
  fails loud with an install hint when it is missing. Same discovery, scope,
  pacing, robots.txt, link rewriting and update mode (a re-run revalidates the
  previous run's files, and the manifest records their validators) as
  `httrack`; automatic challenge/CAPTCHA solving is a non-goal.
  ([ADR-0011](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0011-fire-engine-downloader.md), [#130])

- `dograpper docs`: serves a self-contained, offline reference page for every
  command and option on `127.0.0.1` (`--port`, default 8000; `--no-browser`),
  generated from the installed CLI. Command descriptions and option help
  strings were rewritten to say what each flag does. ([#110])
- `pack` detects bot-challenge interstitial pages (Cloudflare "Just a
  moment..." title) in its input, warns once with the affected files, keeps
  them out of the chunks and reports `Challenge pages: N` in the summary; it
  fails if every input file is one. ([#69])
- `download --downloader httrack` (and the same flags on `sync`): a pure-Python
  fetcher that mirrors HTTrack 3.51's request identity, with `[httrack]` flags
  (`--user-agent`, `--no-robots`, `--connections`, `--max-conn-rate`,
  `--max-bandwidth`, `--timeout`, `--retries`, `--max-links`,
  `--max-retry-after`, `--disable-security-limits`, `--no-parse-scripts`,
  `--no-extended-parsing`, `--cache`, `--updatehack`, `--do-not-recatch`,
  `--changes`).
  When llms.txt and the sitemap give no URL list, it crawls the site from the
  start URL as HTTrack does: links from `href`, HTTrack's link attributes,
  meta refresh and CSS,
  from scripts and event handlers (HTTrack `-j`) and from quoted strings that
  name a file (HTTrack `-%P`), both on by default as in HTTrack;
  the start host and directory, `--filter` and `--depth` link hops as scope;
  meta robots `nofollow` honored and `/cdn-cgi/` never fetched; redirect
  targets queued as links; a deterministic output whatever the request order;
  `[progress] httrack crawl:` lines. On both paths, links between saved pages
  are rewritten to relative paths (HTTrack `-K0`), so the mirror browses
  offline and `pack --cross-refs` resolves them; the links found in scripts,
  stylesheets and quoted strings are rewritten too, in pages and in saved
  stylesheets and scripts, as HTTrack writes them ([#133]). A run over an earlier one is
  an update, as HTTrack `-C2`: each saved file is revalidated with
  `If-None-Match` / `If-Modified-Since` from its manifest record (new manifest
  fields `status`, `content_type`, `redirected` and `payload_md5`, the MD5 of
  the body as received; `etag` and `last_modified` filled in), a 304 or an error leaves the previous copy byte-identical, and
  the summary adds `Not modified (304)`, `Kept the previous copy after an
  error` and `Not reached this run, kept on disk`. `--cache` picks HTTrack's
  cache mode (`-C`, default `2` over a manifest, else `1`): `1` loads each
  recorded file still at its recorded size without a request (`Loaded from
  cache without a request: N`), `0` fetches everything in full and leaves the
  manifest's records as they were. `--updatehack` (HTTrack `-%s`, off) keeps
  a recorded file other than a page, script or stylesheet when a 200
  announces the size it has on disk, without reading the body (`Kept on a
  matching size (--updatehack): N`). `--do-not-recatch` (HTTrack `-%n`, off)
  leaves a recorded file other than a page, script or stylesheet that was
  erased since empty instead of fetching it again, and reports it as `null-size
  file not recaught`. `--changes` (HTTrack `-%d`, off) writes
  `hts-changes.json` in `-o`, HTTrack's change report: each file new, changed
  (a page by the MD5 of its payload against `payload_md5`), unchanged or gone
  against the previous run, and a `Change report:` line in the summary. `pack`
  and the manifest skip it. Each saved file gets the response's `Last-Modified`
  (else its `Date`) as its modification and access time, as HTTrack sets it.
  The Playwright fallback fails loud under this profile for now. The TLS
  handshake matches HTTrack's on OpenSSL >= 3.5 only; on an older build the
  profile warns that some CDNs may reject it.
- `httrack` install extra (`brotli`, `zstandard`) enabling `br` / `zstd`
  response decoding for the httrack profile.
- `download` (wget paths) lists the URLs behind a wget exit code 8 in the
  summary as `Failed: N URLs (first 5 shown)` with each URL and HTTP status;
  `--verbose` lists them all ([#97](https://github.com/lorenzoervedosa/dograpper/issues/97)).
- `pack --layout page` (config key `layout`, forwarded by `sync`) writes one
  file per page under `pages/`, mirroring `INPUT_DIR` with the `--format`
  extension (`Modding/vi.html` -> `pages/Modding/vi.md`), plus an `INDEX.md`
  with one line per page: `- [title](<path>), N words, URL`. Names are
  portable (HTTrack's forbidden characters, Windows reserved names and a
  trailing dot or space get `_`; case-only collisions get `-2`, `-3`...).
  Every run rebuilds `pages/` and swaps it in, with no word cap, chunk cap or
  size warning, and never touches other files in the output directory.
  `--context-header` writes one header per page; `--cross-refs` markers,
  `cross_refs.json`, `llm-readiness.json` and `delta_manifest.json` name pages
  by path. Chunk-only settings, `--bundle`, `--for-queries`, `--format jsonl`
  and `--dedup` other than `off` exit 2; a `pages/` without `INDEX.md` exits
  1. ([ADR-0010](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0010-per-page-pack-layout.md), [#84])
- `pack --layout page --context-header` writes exactly one
  `dograpper-context-v1` header per page file, at line 1, with a new
  optional `title` field first: the `<title>` minus the site suffix shared by
  more than half of the pages, else the raw page's first `h1`, else the file
  stem. The page header holds no `chunk_index`, `total_chunks` or
  `context_breadcrumb`. ([ADR-0010](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0010-per-page-pack-layout.md),
  [#85])
- `init --target claude-code`: a config for Claude Code (`layout: page`,
  `format: md`, `context-header`, `dedup: off`, no chunk-only key) and a
  `SKILL.md` stub in `--skill-dir` (default `docs-skill`, the directory to
  pack into) with the skill name, a description to fill in, a link to
  `INDEX.md` and grep-then-Read usage. An existing `SKILL.md` is never
  overwritten. The `claude-project` description now says it targets Claude
  Projects. ([#93])
- `download --filter RULE` (repeatable, config key `filter`, forwarded by
  `sync`): HTTrack scan rules (`+pattern` accepts, `-pattern` refuses, the last
  match wins) applied to every discovered link before it is fetched, under every
  downloader: the llms.txt/sitemap lists, `wget --mirror` (as
  `--accept-regex`/`--reject-regex`), Playwright, and the httrack crawl and
  redirect targets.
  A `+` rule lifts `--no-parent` for the URLs it matches; the start URL is never
  filtered. Refused URLs are counted as `Filtered by --filter: N` in the
  summary ([#96](https://github.com/lorenzoervedosa/dograpper/issues/96)).
- `pack --api-records` (config key `api_records`, `--format jsonl` only)
  writes each javadoc 25 type page as one container record (qualified name and
  kind, inheritance, signature, description, declared member names,
  "inherited from" lists; no summary tables) plus one member record per
  member (qualified name, full signature with type parameters, doc comment,
  notes), with ids `NN_path` and `NN_path#anchor`, `breadcrumb`
  `[container, member]`, `url` ending with the member anchor, and new optional
  JSONL fields `symbol`, `kind`, `symbol_kind`, `container` and `generator`.
  Split pages skip extraction and `--dedup`; every other page keeps one
  record, is listed in a warning with the reason and is counted in the
  summary's `API records:` line. With `--format md`/`txt`, `--bundle
  notebooklm` or `--layout page` it exits 2.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#76](https://github.com/lorenzoervedosa/dograpper/issues/76))
- `pack --api-records` also splits Sphinx autodoc pages (Python domain,
  Sphinx 9.1/9.2, recognised by their object markup since Sphinx writes no
  generator meta): the page's module becomes a container record (page text
  outside the objects, names of the top-level objects), each class and
  exception a container record, and each function, method, property,
  attribute and data a member record with its qualified name
  (`packaging.version.parse`), every signature with its annotations and its
  docstring, anchored at the object's HTML id. `symbol_kind` gains `module`,
  `exception`, `function`, `property`, `attribute` and `data`; `generator` is
  `sphinx`. A page with a `:no-index:` object or unmeasured markup keeps one
  record and is listed in the warning.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#75](https://github.com/lorenzoervedosa/dograpper/issues/75))
- `pack --api-records` also splits TypeDoc 0.28 pages (default theme,
  recognised by their page title block since TypeDoc writes no generator
  meta): a module, namespace, class, interface or enum page, or a type alias
  page with members, becomes a container record (title with its type
  parameters, comment, hierarchy, member names by group, inherited members by
  base) plus one member record per own member (`QueryClient.invalidateQueries`,
  every signature with its type parameters, doc comment, notes), anchored at
  the member's HTML id; a function, variable or type alias page becomes one
  member record with id `NN_path`. `symbol_kind` gains `namespace`,
  `enum_member`, `variable`, `type_alias` and `accessor`; `generator` is
  `typedoc`. Pages from TypeDoc 0.25-0.27
  and other unmeasured markup keep one record and are listed in the warning.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#75](https://github.com/lorenzoervedosa/dograpper/issues/75))
- `pack` cleans MediaWiki pages (detected by their `<meta name="generator">`)
  before extraction: navigation boxes (`navbox`), section edit links
  (`mw-editsection`) and maintenance boxes (stub, outdated, "help update"
  boxes with their `Edit (Create account)` links) leave the text; note boxes
  stay. The version banner leaves the text too: the context header (both
  layouts) and the JSONL records gain the optional page metadata fields
  `version` and `version_status` (`current`, `outdated`, `older-build`),
  read from the banner, else from the first hidden `Version X` category. A
  redirect alias (a page saved through a redirect, with its target's
  content) is skipped when its target page is packed too, listed on stderr
  and counted as `Redirect aliases: N` in the summary. Pages from any other
  generator are extracted exactly as before. ([schema](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/schema-v1.md),
  [#88])
- `download` (and so `sync`) prints `[progress]` lines while pages are
  fetched: at most one every 5 s per fetch step, only on change, plus a final
  one. A fixed URL list (`wget -i`, the httrack profile's seeded list) shows
  `37/120 URLs (31%) · 2.1 MB · 1m12s`, with an ETA once 10 URLs are done;
  `wget --mirror` shows files, size, elapsed time and the last URL, and
  Playwright files, elapsed time, queue size and the last URL. They are INFO
  lines, so `--quiet` hides them. The Playwright crawl's per-page
  `Downloading: <url>` line moves to `--verbose`. ([#98])
- `pack --api-records` also splits rustdoc pages (rustdoc 1.96, `<meta
  name="generator" content="rustdoc">`; a page from another rustdoc version
  keeps one record). A struct, enum, union, trait or type alias page becomes
  a container record (declaration, doc comment, member names, the `impl`
  headers of its trait and auto trait implementations; neither the members
  of those implementations nor the blanket implementations) plus one member
  record per field, variant, member of an inherent `impl` block and trait
  member (`itertools::Itertools::interleave`: its `impl` block's header,
  signature, deprecation note and doc comment),
  anchored at the rustdoc id (`#method.interleave`). A crate or module page
  is a container record naming its symbols; a function, constant, static or
  macro page is one member record with id `NN_path`. `symbol_kind` gains
  `crate`, `struct`, `union`, `trait`, `type_alias`, `variant`,
  `associated_constant`, `associated_type`, `constant`, `static` and `macro`;
  `generator` is `rustdoc`. `all.html`, source pages, redirect stubs and
  unmeasured markup (such as `Methods from Deref`) keep one record.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#75](https://github.com/lorenzoervedosa/dograpper/issues/75))
- `pack --api-records` also splits Doxygen pages of C and C++ (Doxygen 1.9.8,
  `<meta name="generator" content="Doxygen 1.9.8"/>`; a page from another
  Doxygen version keeps one record). A class, struct, union or namespace
  page, or a file page that documents members, becomes a container record
  (name and kind, description, template parameters, member names by summary
  section, inherited members by base) plus one member record per member the
  page documents (`std::vector< _Tp, _Alloc >::push_back`, `ring_push`: its
  template headers, signature, labels such as `virtual`, and documentation;
  a member with only a brief description gets its summary row and brief),
  anchored at Doxygen's member id. `symbol_kind` gains `file`, `group`,
  `typedef` and `define`; `generator` is `doxygen`. Member lists, source
  pages, indexes, topic (group) pages without member sections and unmeasured
  markup keep one record. A Doxygen page
  the adapter splits is now never deduplicated, with or without
  `--api-records`, like the other generators' split pages.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#168](https://github.com/lorenzoervedosa/dograpper/issues/168))
- `dograpper eval` — offline validation of a packed context: deterministic
  golden Q&A generated from heading breadcrumbs, BM25 retrieval, and
  hit-rate@k / MRR reported per readiness grade. No network calls.
- `dograpper explain` — read-only preview of exactly what the LLM receives per
  chunk (v1 headers, cross-references, grade). Writes nothing.
- `dograpper serve` — local MCP server over the packed JSONL, speaking
  newline-delimited JSON-RPC 2.0 on stdio: search, get, cross-refs, readiness.
- `dograpper init` — onboarding wizard that generates a `.dograpper.json` tuned
  per target (`notebooklm`, `rag`, `claude-project`). `--target` with `--yes`
  for scripted use.
- `dograpper drift` — diff between two `llm-readiness.json` snapshots, rendered
  as markdown or text, with `--fail-on-drift` for CI.
- Composite GitHub Action for context freshness: re-packs, computes the drift
  and posts a single upserted report comment on the pull request.
- `pack --for-queries` — reorders source files by BM25 affinity to a list of
  expected queries so content answering the same question is co-located.
  Requires `--strategy size`.
- `pack --report` — writes `readiness-report.html` with per-page before/after
  extraction data and the cause of each score penalty. Implies `--score`.
- `download --header 'Name: value'` (and on `sync`, and as a `"header"` list in
  `.dograpper.json`), repeatable, under `--downloader httrack` and
  `fire-engine`: adds a request header to every request, robots.txt included,
  in the place of the profile's header of the same name or after the
  profile's. `--header 'User-Agent: X'` acts as `--user-agent X`; giving both,
  one name on two lines, a malformed header, a CR, LF or NUL in a value, `Host`, `Content-Length`,
  `Transfer-Encoding` or `Connection`, and `--header` under `wget` are usage
  errors (exit 2) whose message never quotes the value. ([#136])
- `download --downloader httrack --cookies FILE` (and `sync`, and `"cookies"` in
  `.dograpper.json`): a Netscape cookies.txt jar, as HTTrack `-%K`. The cookies
  that match a request to the start URL's host go in its last header (no other
  host gets any), its `Set-Cookie` is taken in, and the jar is written back to
  `FILE` at the end of the run,
  `#HttpOnly_` lines and session cookies kept; a file dograpper creates is
  owner-only (`0600`), an existing one keeps its mode. A `--header 'Cookie: …'`
  line wins over the jar; under the browser pass the jar goes into the browser
  and comes back merged. Cookie values never reach the logs, the report or the
  manifest. `--cookies` under `--downloader wget` exits 2, as does a malformed
  line in the file. ([#169])
- `download --downloader httrack --browser-headers` / `--no-browser-headers`
  (and `sync`, and `"browser-headers"` in `.dograpper.json`), as HTTrack
  `-%Q`, on by default. With a `--user-agent` naming Chrome or Edge 108+ or
  Firefox 90+, the profile sends that browser's `Accept` per kind of request,
  `Accept-Language: en-US,en;q=0.9`, its header order and, for Chrome and Edge
  over https, its `sec-ch-ua*` client hints, from HTTrack's tables; the default
  User-Agent's headers are unchanged. `--no-browser-headers` drops
  `Sec-Fetch-*`, `Upgrade-Insecure-Requests` and the client hints. The flag
  under `--downloader wget` or `fire-engine` exits 2. ([#170])
- `download --downloader httrack --browser-login` (and `sync`, and
  `"browser-login"` in `.dograpper.json`): before the first request, a Chromium
  window opens on the start URL; a person logs in or passes the challenge, then
  presses Enter, and the run uses that browser's cookies and its own User-Agent
  (with `--cookies FILE`, the cookies are saved there for reuse). No
  CAPTCHA-solving service is involved. Without Playwright, a display or a
  terminal to press Enter in, the run exits 1 naming the fix; beside
  `--user-agent` or `--header 'User-Agent: …'`, or under `--downloader wget`,
  it exits 2. A challenged start URL's error now suggests the flag. ([#171])
- `download --downloader fire-engine --cookies FILE` and `--browser-login` (and
  `sync`, and the same `.dograpper.json` keys), as under `httrack`, with the
  run's jar as the only place cookies are kept: every `Cookie` sent comes from it and
  every `Set-Cookie` of every response goes into it. The login window presents
  the identity the crawl sends: one request to a throwaway listener on
  127.0.0.1 (no proxy, nothing logged) records the `--impersonate` profile's
  User-Agent and `sec-ch-ua*` client hints, and the window sends them, through
  `--proxy` when one is given; the run
  keeps its own User-Agent, so `--user-agent` beside `--browser-login` is
  accepted there and is what the window presents (an empty or blank one exits
  2: a window always sends one). A start URL still challenged
  under the browser fingerprint now suggests `--browser-login` instead of
  saying a solver is planned (after a login, it says the window's session did
  not pass). `--browser-headers` stays httrack-only. ([#152],
  [ADR-0011](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0011-fire-engine-downloader.md))

### Changed

- `download --downloader httrack --browser-headers` (and `sync`): with a Chrome, Edge or Firefox `--user-agent`, a CORS-mode request (a font, a `crossorigin` or `type=module` script) now carries `Origin`, the origin of the page that started it, in HTTrack's header order: Chrome and Edge always, Firefox only cross-origin. A `--header 'Origin: …'` line replaces it. ([#195])
- `pack --layout page` (md): a link to a redirect stub that `pack` skipped now points at the packed page its meta refresh names, as links to MediaWiki aliases do, instead of keeping a target the output does not have. Chains of stubs are followed (up to 8 hops); loops, absolute, root-relative, out-of-input, query-carrying and unpacked targets leave the link as written. ([#174])
- `download --downloader httrack` over a result that looks client-rendered (and `sync`) no longer requests each page a second time for the browser pass: the pages the engine already fetched in the run (up to 128 MiB in memory) are handed to the browser. ([#160])
- `download --downloader httrack --headless` requests a script or stylesheet that several pages share once per run, instead of once per page (a per-run in-memory cache of at most 64 MiB; nothing is written to disk). ([#167])
- `download --downloader httrack --headless` follows a navigation a page starts itself (meta refresh, `location =`) as a link of that page, within scope, `--filter`, `--depth` and `--max-links`, instead of dropping it. ([#159])
- `pack --api-records` also splits pages from the measured rustdoc nightly
  `1.102.0-nightly (6905905bb 2026-11-19)`, and drops its notable-trait mark
  from signatures; any other rustdoc version still keeps one record per page.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#162](https://github.com/lorenzoervedosa/dograpper/issues/162))
- `pack --token-encoding` with an unknown name is a usage error (exit 2) before anything is packed, from the command line and from the `token-encoding` config key; before, it packed, warned once per chunk and exited 0 without the token lines. ([#144])
- `pack --dedup-threshold` outside 0 to 10, or not an integer in the config, is a usage error (exit 2), from the command line and from the `dedup-threshold` config key; before, any integer was accepted. ([#142])
- `pack` now packs documentation formats only by default (`.html`, `.htm`,
  `.md`, `.txt`). `.js`, `.css`, `.json` and other text files are skipped and
  listed by extension in one summary line; `robots.txt`,
  `.dograpper-manifest.json`, `delta_manifest.json`, `pack_state.json` and
  `hts-changes.json` are always skipped. `--include-extensions` (config key
  `include-extensions`) brings other extensions back. Corpora that relied on
  packing e.g. `.json` or extensionless files must now opt in. ([#91])
- `pack --context-header` fills `url` for pages without a manifest entry from
  the marker in the page head: HTTrack's `Mirrored from <url>` footer or a
  browser's `saved from url=(N)<url>`. The value is validated (http/https,
  length, characters, host) and the manifest still wins. The pack summary gains
  a `Source URLs` line counting URLs by source and listing files left without
  one, including rejected or conflicting markers. ([#90])
- `download --manifest` resolves a relative path against `-o`, so the default
  `.dograpper-manifest.json` now lives in the output directory instead of the
  current one: a re-run from another directory stays incremental and two
  mirrors no longer share a manifest. A manifest left at the old location is
  not read; `download` prints a one-line note naming the new path.
  `pack --manifest` resolves against `INPUT_DIR`; by default `pack` looks in
  `INPUT_DIR` and, inside a mirror, up to its root (the parent of the host
  directory, at most 8 levels up), naming a manifest found above `INPUT_DIR`
  in a note. The GitHub Action's manifest moves into `input-dir` and is left
  out of the source-file drift list; a repo-root one from earlier runs is no
  longer read. ([#95])
- `pack --format md` (the default) writes each HTML page's structure as
  Markdown: `#`–`######` headings, reference links (`[text][n]` in the line
  and one `[n]: target` line per distinct target at the end of each page,
  numbered by first use, the target as the page wrote it, so a line is as
  long as its visible text and every line of a page-layout pack fits one
  `Read`), `-` / `N.` list items with nesting, and pipe tables with one line
  per row. A link to the same page, or with a scheme other than `http`,
  `https` or `mailto`, keeps only its text; a list item holding a block is
  written as its blocks. In the chunk layout each page section ends with its
  own link definitions, and each section a `--context-header` split makes ends
  with those of the links it holds. Counts leave the markup out (context
  headers, `INDEX.md`, `llm-readiness.json`), and `--max-words-per-chunk`
  measures each page's plain text, as for `txt`. `--dedup` compares a table
  or a list as one block, never removes a link definition and compares links
  by target. `txt` and `jsonl` output is unchanged. ([#87],
  [#115](https://github.com/lorenzoervedosa/dograpper/issues/115))
- `pack --delta` is now a change gate: the corpus state recorded by the last
  pack decides *whether* the run happens, not *which* files it packs. Nothing
  changed, nothing is written; anything changed, the pack runs in full. Partial
  runs used to renumber chunks from `01` and overwrite the artifacts of the
  files they did not touch. ([#39], [ADR-0008](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0008-delta-as-a-change-gate.md))
- `pack --delta` records `pack_state.json` in the output directory and diffs
  against it on the next run, so delta now works in pack-only flows. ([#39])
- `pack --manifest` no longer drives the delta comparison; its remaining role is
  resolving source URLs for `--context-header`. `pack` never writes it. ([#39])
- `--report` is a paired flag (`--report/--no-report`) so a config file that
  enables it can still be overridden from the command line.
- `--quiet` now silences the summaries and informational lines of `pack`,
  `download`, `sync` and `eval` (errors stay on stderr, `pack --dry-run` keeps
  its report; `eval -o` keeps the report), and log lines go to stderr instead
  of stdout. ([#139])
- `pack` skips redirect stubs (a meta refresh with a URL and at most 40 visible
  words, such as rustdoc's re-export pages): one stderr warning per page, a
  `Redirect stubs: N` summary line, counted in `Files excluded`, in both layouts
  and under `--dry-run`; an input of stubs only fails. ([#163])
- `download --downloader fire-engine --user-agent X` now also drops the
  profile's `sec-ch-ua`, `sec-ch-ua-mobile` and `sec-ch-ua-platform` client
  hints, which describe the profile's own User-Agent, and warns once per run
  that the TLS fingerprint stays the `--impersonate` profile's; the User-Agent
  keeps the profile's slot. ([#136], [ADR-0011](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0011-fire-engine-downloader.md))
- `pack --api-records` drops from Doxygen records the lines a site built with
  `SOURCE_BROWSER = YES` adds: "Definition at line N of file F." and the
  "References ..." and "Referenced by ..." lists, whose line numbers move with
  every release. ([#189](https://github.com/lorenzoervedosa/dograpper/issues/189))
- `pack --api-records` splits a Doxygen page where overloads share one anchor
  (Doxygen 1.9.8 gives overloads that differ only in their template
  constraints one id, as on libstdc++'s `std::optional` and `std::pair`)
  instead of keeping it whole: the overloads are one member record under that
  anchor, in page order. ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#188](https://github.com/lorenzoervedosa/dograpper/issues/188))
- `pack --api-records` splits a Doxygen topic (group) page that documents
  members in sections instead of keeping it whole: a container record with
  the new `symbol_kind` `group` (title, description, member names by summary
  section) and one member record per member it documents, with the group as
  `container` and the name the page writes (`std::copy`; `make_shared` for a
  `\relates` symbol). A group page without member sections keeps one record.
  ([ADR-0009](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0009-api-reference-symbol-records.md),
  [#187](https://github.com/lorenzoervedosa/dograpper/issues/187))
- `download --downloader fire-engine` keeps a site's cookies for the run in one
  jar, bound to the start URL's host and shared by every connection, as the
  `httrack` jar is, instead of `curl_cffi`'s own per-connection store: a
  cookie of another host, or one that jar refuses (a `Secure` one over plain
  http), is no longer sent back. ([#152],
  [ADR-0011](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0011-fire-engine-downloader.md))

### Removed

- `pack --format xml` is no longer a choice (it could only fail); `--format xml` and `format: "xml"` in `.dograpper.json` are usage errors (exit 2). ([#150])
- `sync --format xml`: the deprecated `xml` choice is gone from `sync --format`, as
  from `pack --format`; it is now a usage error (exit 2) (#150).

### Fixed

- `dograpper doctor` finds Playwright Chromium in `chrome-linux64` on Linux x64, so `--check-system-libs` checks that binary and `--install` skips reinstalling it. ([#208](https://github.com/lorenzoervedosa/dograpper/issues/208))
- `dograpper docs`: every usage line on the page reads `dograpper <command> …` instead of `cli <command> …`. ([#180])
- `download --downloader httrack --headless` (and the automatic browser fallback): the redirect of a page reached by a link is requested with the same `Sec-Fetch-Site` (and link metadata) as in the recursive crawl, instead of as if the page were the start URL. ([#173])
- `download --downloader httrack --changes`, when the result looks client-rendered and the browser pass runs, writes no `hts-changes.json` (it described the engine's shell, not the rendered files), removes one an earlier run left in `-o`, and prints `Change report skipped: the browser pass rewrote the files`. ([#172])
- `download --headless` (also with `--downloader httrack`, and `sync`) without an installed Chromium prints one line naming `dograpper doctor --install` and exits 1, instead of a Playwright traceback; any other browser launch failure prints Playwright's first line. ([#166])
- `pack --bundle`: `IMPORT_GUIDE.md` lists the chunk files the run wrote (its `--prefix` and the extension of `--format`) instead of always `docs_chunk_NN.md`. ([#143])
- `pack --api-records` help no longer names Javadoc alone; it points at the README list of supported generators. ([#141])
- `drift -o` and `eval -o` on a path that cannot be written print one error line
  with the path and exit 1, instead of a traceback; the report is written atomically,
  so a failed write leaves a previous one intact, and a missing parent directory
  is created, as `pack -o` does (#147).
- `doctor --check-system-libs --install` no longer drops `--install`: the install
  runs first, then the library check, so a machine without chromium no longer
  exits 3 asking for the `--install` that was passed (#146).
- `doctor --check-system-libs` suggests `libasound2t64` on Ubuntu 24.04+ / Debian 13+
  and `libasound2` on older releases, as the README lists them; where
  `/etc/os-release` cannot tell, it keeps `libasound2` and adds a note naming the
  `t64` package (#145).
- `download --help` and `sync --help`: `--depth` now says what it limits in each
  case (link hops for the wget, Playwright and httrack crawls; extra path segments
  below the start URL for llms.txt and sitemap URL lists) (#140).
- The `[httrack]` flags are labelled `[httrack, fire-engine]` in the help, and
  using one under the default downloader now says `requires --downloader httrack
  or fire-engine`; the `--user-agent` help states its default under each (#149).
- `download --downloader fire-engine` no longer aborts a body that is still
  arriving with `curl: (28) Operation too slow`. libcurl counts received bytes in
  one-second records, so a byte could reach its low-speed check a second late:
  with `--timeout 1` (or less) about one transfer in five longer than a second
  failed at the one-second mark, and with a larger `--timeout` so did a body
  that started in its last second and was still arriving. The low-speed window
  is now one second longer than `--timeout`, so a silent server is given up a
  second later. ([#154])
- `pack --delta` no longer reports "no files changed" when a file was rewritten
  with other bytes of the same size and the same modification time, as a
  downloader that stamps files with the server's time can leave it: the
  content hashes decide whenever both pack states have them, and the mtime
  only for a state written before hashes existed. ([#132])
- `pack` skips a saved HTTP error page (a `<title>` such as `404 Not Found`
  and almost no other text, as a mirror stores when a URL answered an error),
  warns once with the affected files (also in `--dry-run` and `--layout page`),
  reports `Error pages: N` in the pack summary (a `--dry-run` counts it in
  `Files excluded`), and fails if every input file is one. A page that
  documents or mentions the error, or a long page with that title, is kept.
  ([#121])
- `pack --dedup` no longer deduplicates a page recognised as an API reference
  (Javadoc), with or without `--api-records`: a member block repeated across
  pages, such as an override, stays on every page, and the summary and
  `--dry-run` report `Pages exempted: N (API reference)`. ([#68])
- `<br>` separates its neighbours instead of gluing them (`-debuglog=All-debuglog=Network,Sound`):
  a line break in body text (md and txt), and `; ` inside an md pipe-table cell, so the row stays
  on one line. Word counts are unchanged.
- Plain-text output (`--format txt`, `jsonl`) separates the cells of a table row with a tab
  (`debuglog<TAB>-debuglog=All`, not `debuglog-debuglog=All`). The tab is whitespace, so word counts
  change only where gluing had merged two words. md is unchanged.
  ([#125](https://github.com/lorenzoervedosa/dograpper/issues/125))
- md output renders Javadoc 25 summary grids (`div.summary-table`) as pipe tables, one line per
  row (`| static final double | PI | 3.14159 |`), so a grep hit on a member or constant carries its
  type and value. Word counts and readiness grades are unchanged.
  ([#120](https://github.com/lorenzoervedosa/dograpper/issues/120))
- `pack` renders MediaWiki red links (`a.new`, `redlink=1` or `action=edit`
  targets) as plain text, so no `index.php?...&action=edit&redlink=1`
  destination reaches the output.
  ([#119](https://github.com/lorenzoervedosa/dograpper/issues/119))
- `pack` drops the heading a MediaWiki page is left with once a navbox or
  maintenance box is removed from its section (the empty `## Navigation` that
  ended most wiki pages). A heading whose section still has content stays.
  ([#119](https://github.com/lorenzoervedosa/dograpper/issues/119))
- `pack --layout page --format md` points a link to a packed page at that
  page's file, relative to the linking file (`[1]: <../inventory/ItemContainer.md>`),
  instead of the source `.html` name, which the pack does not hold; a link to
  a redirect alias that `pack` skipped points at its target's file. Links to
  anything else keep their target.
  ([#118](https://github.com/lorenzoervedosa/dograpper/issues/118))
- `pack --format md` writes a link inside code (`<code>`, `<pre>`, a Javadoc
  `div.member-signature`) as its text, so a signature reads as the source
  shows it and greps as a phrase (`rg 'ItemContainer getInventory'`); links in
  prose are still written as links.
  ([#117](https://github.com/lorenzoervedosa/dograpper/issues/117))
- `download` and `pack --delta` exit 1 with the path in the message when the
  manifest (`.dograpper-manifest.json`) or `pack_state.json` cannot be written,
  instead of logging an error and exiting 0; both files are now written
  atomically, so an interrupted run keeps the previous one.
  ([#113](https://github.com/lorenzoervedosa/dograpper/issues/113))
- `pack` never reads its own output: when `-o` lies inside `INPUT_DIR` (the
  default for `sync`, `<output>/chunks`), that subtree is left out of the input
  and reported once as `Excluded own output directory: N file(s) under ...`,
  so a second run no longer re-packs the first one's chunks and the delta gate
  reports "no files changed". `-o` equal to `INPUT_DIR` is a usage error
  (exit 2). ([#112](https://github.com/lorenzoervedosa/dograpper/issues/112))
- `pack` zero-pads chunk file names, JSONL ids, `Chunk N of M` headers and sidecar
  chunk ids to one width per run (`max(2, digits of the chunk count)`), so
  100 or more chunks sort numerically; packs under 100 chunks keep their names
  ([#92](https://github.com/lorenzoervedosa/dograpper/issues/92)).
- `pack --score` no longer grades a chunk with empty extracted content as `A`;
  it is graded `C` with score 0. ([#69])
- `download` manifest entries record `url` as the URL dograpper requested for
  each file (never a redirect target, which may carry a signed token; without
  userinfo; none at all when its query has a parameter other than a
  navigation name such as `title`, `oldid`, `page` or `lang`) instead of
  appending the saved path to the seed URL, which doubled a seed's path
  segment (`.../PZ-API-Docs/PZ-API-Docs/index.html`), glued paths onto a page
  seed and kept the `.html` that `--adjust-extension` added. Query pages such
  as `index.php?title=...` get their real URL. A file no run recorded gets
  `"url": null`, and `pack --context-header` leaves `url` out for such
  sources. ([#94])
- `download` no longer lists its own manifest, `delta_manifest.json` or
  `pack_state.json` among the mirror's files when they sit inside `-o`, and
  `pack --delta` leaves them out of `pack_state.json`. ([#95])
- `download` sitemap discovery no longer crashes on a truncated or corrupt
  gzip sitemap or on a malformed URL in a sitemap index; the bad entry is
  skipped.
- `download` llms.txt discovery no longer crashes on a truncated or corrupt
  gzip body; the candidate is logged and skipped. ([#77])
- `pack --cross-refs` no longer corrupts words where a link's text is a
  substring of an unrelated word in the chunk (e.g. link text "Install"
  inside the word "Installation"). `annotate_cross_refs` now matches on
  word boundaries instead of doing a plain substring replace. ([#55])
- `pack --delta` no longer reports a byte-identical file as `modified` when
  only its mtime changed (a `touch`, a `cp` without `-p`, a fresh `git
  clone`). The manifest diff now compares an md5 content hash whenever size
  matches, instead of trusting mtime: the hash decides even when the mtime
  matches too (see [#132] above). Manifests written before this change still
  load and compare correctly. ([#56])
- `pack` no longer drops HTML-escaped angle brackets (`&lt;T&gt;`, escaped
  markup in code blocks) during content extraction; default output now keeps
  `List<T>` and `<div>` examples, matching `--no-extract`. ([#66])
- `pack --dedup` no longer deletes a page's own content. A block is never
  removed against another block of the same page, in any mode, and `fuzzy`
  keeps a near-duplicate that starts with a different token (a key, tag or
  parameter name) or differs only in numbers (a version banner, a date). The
  summary and the `--dry-run` report gain a `Matches kept` line counting the
  blocks each rule kept. A block identical on several pages, an identical
  version banner included, is still kept only on the first. ([#89])
- `pack --dedup` no longer deletes the version banner of a MediaWiki page
  because an earlier page carries the same one (as text, 137 banners became
  29 under `exact` on a 167-page wiki): the version is now page metadata in
  the context header, out of the text dedup reads, so with `--context-header`
  every page keeps its `version`. ([#88], [#89])
- `pack --cross-refs` annotates each page's own content, for the links that
  page holds, as the chunk is written, instead of the first occurrence of the
  link text anywhere in the written chunk file. Markers no longer rewrite
  JSONL `id`/`source` values, md/txt file indexes or context headers, land in
  another page that merely mentions the link text, or split a dotted
  identifier (`pkg.AttachedItems [-> docs_chunk_01].AttachedItems`), and
  large corpora no longer stall (each link text's pattern is compiled once
  per run). ([#67])
- `pack --context-header --manifest PATH` exits 1 with a clear message when
  PATH is missing or cannot be loaded, instead of silently packing without
  URLs. A broken file at the default manifest path is reported as a note and
  skipped. ([#90])
- `pack --context-header` resolves manifest URLs when `INPUT_DIR` is a
  subdirectory of the download output, instead of matching nothing. Files are
  matched on their path in the mirror, so a page in a subdirectory no longer
  takes the URL of a same-named page at the site root; a file that matches
  several entries gets no `url` and is listed in the summary. ([#90])
- `pack --context-header` writes `>` in header values as the JSON escape
  `\u003e`, so a heading or source path holding `-->` no longer closes the
  `dograpper-context-v1` comment early; JSON parsers read the same value.
  ([ADR-0010](https://github.com/lorenzoervedosa/dograpper/blob/main/docs/adr/0010-per-page-pack-layout.md))
- `pack` keeps the line breaks and indentation of HTML `<pre>` blocks in
  `md`, `txt` and `jsonl` instead of flattening each one to a single line.
  `md` writes them as fenced code blocks tagged with the language named by a
  `mw-highlight-lang-*`, `language-*`, `lang-*` or Sphinx `highlight-*` class
  (` ```lua `); `txt`
  and `jsonl` carry the code without the fence. `--dedup` and chunking no
  longer split a code block at a blank line, and `--score` counts a fenced
  block as intact even when its code holds backticks or a `<pre>` sample.
  ([#86])
- `download`'s Playwright layer follows the links of a page it skips as
  cached on an incremental run, instead of ending the crawl there. ([#94])
- `pack --cross-refs` writes its marker after a Markdown link whose text it
  matched (`[Item][1] [-> docs_chunk_02]`) instead of inside the brackets, and
  never inside a link definition, where it broke the link. ([#87])
- `pack --layout page --format txt` writes `<pre>` code without its fence
  lines, as txt chunks do, and leaves them out of the page's `INDEX.md` and
  header word counts. ([#86])
- The content extractor no longer discards the rest of a page after a
  blacklisted element whose end tag never arrives — a void element such as
  `<img class="copy-button">`, or stray markup inside a code sample. Extraction
  used to stop mid-sentence at an arbitrary point. ([#42])
- `sync` preserves explicit CLI flag precedence across `ctx.invoke`, so a
  `.dograpper.json` value no longer overrides a flag typed on the command line.
- `pack` skips binary files instead of counting their bytes as words. ([#2])
- `download` uses a binary reject-list so wget follows pretty URLs. ([#1])
- `pack` no longer aborts when a single page fails extraction during `--report`.
- `serve` survives malformed request params and tool handlers that raise.
- `drift` rejects malformed snapshots and delta manifests loudly instead of
  degrading silently, and omits the source-file section when no delta manifest
  was given.
- Boundary issues are attributed to the source page that caused them rather
  than to the joined chunk text.
- Query-oriented ordering ignores terms common to the corpus, excludes the
  queries file itself from the packed corpus, ranks on post-dedup text, warns
  on unreadable files instead of skipping them silently, and reports its
  summary in `--dry-run`.
- The release install script matches the filename referenced by its `.sha256`
  companion.
- `dograpper docs` shows `none` as the default of an option that has none,
  instead of `Sentinel.UNSET` (click 8.3).
- `dograpper docs` lists `-h` next to `--help`, as every command accepts both.
- `download --downloader fire-engine` no longer offers an h2c upgrade on plain
  `http://` URLs (`Upgrade: h2c`, `HTTP2-Settings`, `Connection: Upgrade, …`),
  which no browser sends; HTTPS still offers HTTP/2. ([#156])
- `download --downloader fire-engine --impersonate chrome_android` sends
  `sec-ch-ua-mobile: ?1` instead of the `?0` that `curl_cffi`'s target puts
  beside its Android User-Agent; the header keeps its position. ([#157])
- `download --downloader httrack|fire-engine` with an empty User-Agent
  (`--user-agent ''`, `--header 'User-Agent:'` or `"user-agent": ""` in
  `.dograpper.json`) sends no `User-Agent` header, as HTTrack `-F ""` and
  `curl -H 'User-Agent:'` do, instead of falling back silently to the
  profile's; under fire-engine the profile's `sec-ch-ua*` hints go too and the
  TLS warning is printed. ([#183])

- `pack --format txt|jsonl` with `--score` or `--context-header` writes the same
  text and word counts as without them: a `<br>` line break and the tab between
  table cells are no longer dropped, which merged words. A chunk that starts at
  a heading now has that heading in its `context_breadcrumb`; under
  `--no-extract` the text of `<noscript>`, `<svg>` and `<iframe>` now appears
  with those flags, as it does without them. ([#211])

### Security

- URLs that `download` logs during llms.txt and sitemap discovery drop
  credentials and escape control characters, so a hostile sitemap or
  robots.txt cannot inject terminal escape sequences.
- `download` never writes a credential from a URL's query into the manifest,
  and so into a pack: a URL is recorded only when every query parameter is a
  navigation name (`title`, `oldid`, `page`, `lang`, `q`, ... see README),
  otherwise `"url": null`. Logs and failure reports show the value of
  credential-like parameters (`token`, `secret`, `key`, `sig`, `jwt`,
  `X-Amz-*`, ...) as `REDACTED`. ([#94])
- `download --user-agent` (httrack and fire-engine, on the command line or in
  `.dograpper.json`) with a CR, LF or NUL is a usage error (exit 2) that never
  quotes the value; under fire-engine a line break in it used to put a header
  line of its own on the wire. ([#136])

[#1]: https://github.com/lorenzoervedosa/dograpper/issues/1
[#2]: https://github.com/lorenzoervedosa/dograpper/issues/2
[#39]: https://github.com/lorenzoervedosa/dograpper/issues/39
[#42]: https://github.com/lorenzoervedosa/dograpper/issues/42
[#55]: https://github.com/lorenzoervedosa/dograpper/issues/55
[#56]: https://github.com/lorenzoervedosa/dograpper/issues/56
[#66]: https://github.com/lorenzoervedosa/dograpper/issues/66
[#77]: https://github.com/lorenzoervedosa/dograpper/issues/77
[#91]: https://github.com/lorenzoervedosa/dograpper/issues/91
[#69]: https://github.com/lorenzoervedosa/dograpper/issues/69
[#89]: https://github.com/lorenzoervedosa/dograpper/issues/89
[#67]: https://github.com/lorenzoervedosa/dograpper/issues/67
[#94]: https://github.com/lorenzoervedosa/dograpper/issues/94
[#90]: https://github.com/lorenzoervedosa/dograpper/issues/90
[#84]: https://github.com/lorenzoervedosa/dograpper/issues/84
[#85]: https://github.com/lorenzoervedosa/dograpper/issues/85
[#93]: https://github.com/lorenzoervedosa/dograpper/issues/93
[#86]: https://github.com/lorenzoervedosa/dograpper/issues/86
[#95]: https://github.com/lorenzoervedosa/dograpper/issues/95
[#87]: https://github.com/lorenzoervedosa/dograpper/issues/87
[#88]: https://github.com/lorenzoervedosa/dograpper/issues/88
[#110]: https://github.com/lorenzoervedosa/dograpper/issues/110
[#121]: https://github.com/lorenzoervedosa/dograpper/issues/121
[#68]: https://github.com/lorenzoervedosa/dograpper/issues/68
[#98]: https://github.com/lorenzoervedosa/dograpper/issues/98
[#143]: https://github.com/lorenzoervedosa/dograpper/issues/143
[#144]: https://github.com/lorenzoervedosa/dograpper/issues/144
[#142]: https://github.com/lorenzoervedosa/dograpper/issues/142
[#150]: https://github.com/lorenzoervedosa/dograpper/issues/150
[#141]: https://github.com/lorenzoervedosa/dograpper/issues/141
[#133]: https://github.com/lorenzoervedosa/dograpper/issues/133
[#130]: https://github.com/lorenzoervedosa/dograpper/issues/130
[#132]: https://github.com/lorenzoervedosa/dograpper/issues/132
[#154]: https://github.com/lorenzoervedosa/dograpper/issues/154
[#156]: https://github.com/lorenzoervedosa/dograpper/issues/156
[#157]: https://github.com/lorenzoervedosa/dograpper/issues/157
[#136]: https://github.com/lorenzoervedosa/dograpper/issues/136
[#78]: https://github.com/lorenzoervedosa/dograpper/issues/78
[#166]: https://github.com/lorenzoervedosa/dograpper/issues/166
[#172]: https://github.com/lorenzoervedosa/dograpper/issues/172
[#173]: https://github.com/lorenzoervedosa/dograpper/issues/173
[#159]: https://github.com/lorenzoervedosa/dograpper/issues/159
[#167]: https://github.com/lorenzoervedosa/dograpper/issues/167
[#160]: https://github.com/lorenzoervedosa/dograpper/issues/160
[#139]: https://github.com/lorenzoervedosa/dograpper/issues/139
[#163]: https://github.com/lorenzoervedosa/dograpper/issues/163
[#180]: https://github.com/lorenzoervedosa/dograpper/issues/180
[#174]: https://github.com/lorenzoervedosa/dograpper/issues/174
[#183]: https://github.com/lorenzoervedosa/dograpper/issues/183
[#169]: https://github.com/lorenzoervedosa/dograpper/issues/169
[#170]: https://github.com/lorenzoervedosa/dograpper/issues/170
[#171]: https://github.com/lorenzoervedosa/dograpper/issues/171
[#195]: https://github.com/lorenzoervedosa/dograpper/issues/195
[#211]: https://github.com/lorenzoervedosa/dograpper/issues/211
[#152]: https://github.com/lorenzoervedosa/dograpper/issues/152
