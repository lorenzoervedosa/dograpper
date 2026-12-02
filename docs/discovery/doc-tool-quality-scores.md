# Quality scores in other doc-to-LLM tools

Research for #234 (map #229). Snapshot: 2026-12-02. Question: do tools that turn documentation into LLM context ship a quality or "readiness" score, what does it measure, and has any been validated against outcomes?

Every fact below cites its primary source. "Unverified" marks anything not confirmed at the source.

## Answer in brief

- Extractors and packers (Firecrawl, Jina Reader, Repomix, gitingest) ship **no** per-output quality score. They report size or load status only.
- Crawl4AI has an internal per-block score, used only to *filter* blocks. It is not exposed as a page score.
- Scores exist on the **site-readiness** side: Agent-Friendly Docs (AFDocs, which also powers Fern's and Mintlify's scores), Cloudflare Agent Readiness, Lighthouse Agentic Browsing, Context CLI, other checkers. They score whether a *site* is discoverable, fetchable and well served to agents (llms.txt, markdown availability, robots, page size), not whether an *extracted page* preserves its content.
- **No score found is validated against retrieval or answer quality.** The closest is AFDocs, whose weights are "based on observed behavior" with no published study. Lighthouse and Cloudflare publish no such evidence. Context CLI's README gives a rationale and no validation.
- Nothing found measures what dograpper's `noise` term measures (share of raw words removed by extraction), and nothing measures completeness of extraction against the source.

## Table

| Tool | Has score? | Inputs | Formula | Validation evidence |
|---|---|---|---|---|
| AFDocs / Fern Agent Score / Mintlify score | Yes, 0-100 + letter | 28 automated checks on a live site: llms.txt, markdown availability, page size, rendering strategy, code-fence validity, auth, redirects | `sum(check scores) / sum(non-skipped weights) x 100`; weights 10/7/4/2; warn coefficients 0.25-0.75; caps (e.g. llms.txt missing caps at 59) | None published. Weights "based on observed behavior"; spec gives no study, sample or outcome measure |
| Agent Ready (agent-ready.dev) | Yes, 0-100 | 72 checks (site, page, llms.txt, protocol) | passing / total, rounded; llms.txt sub-score weighted 3x/1x/0.5x | None; changelog records score shifts from check-logic fixes only |
| Cloudflare Agent Readiness | Yes | 4 dimensions: discoverability, content, bot access control, capabilities | Not disclosed | None; benchmark in post compares docs sites, does not test the score |
| Lighthouse Agentic Browsing | Pass ratio, **no 0-100** | WebMCP, agent-centric a11y subset, CLS, llms.txt presence | Ratio of passed checks; docs state no weighted average | None; claims determinism only |
| Context CLI (`context-linter`) | Yes, 0-100 | Content density, robots.txt, Schema.org, llms.txt (+ agent-readiness in V3) | Fixed point budgets (40/25/25/10; V3 35/20/20/20/5) | None found; README gives rationale only |
| ReadMe Docs Audit | Yes, avg /10 | Pages vs the user's own style-guide rules | Not documented | None |
| Crawl4AI `PruningContentFilter` | Internal block score, not exposed | Text density, link density, tag weight, class/id, text length | Weighted sum, weights 0.4/0.2/0.2/0.1/0.1, keep if `score >= 0.48` | None; docs only claim lxml variant is ~10x faster |
| Firecrawl (scrape, llms.txt generator) | No | n/a | n/a | n/a |
| Jina Reader | No per-page score | n/a | n/a | Model benchmark only (Reader-LM) |
| Repomix | No | Token counts, top files, Secretlint warnings | n/a | n/a |
| gitingest | No | File count, lines, estimated tokens | n/a | n/a |
| llms.txt spec | No | n/a | n/a | n/a |

## Findings per tool

### AFDocs (also behind Fern Agent Score and Mintlify score)

- 28 checks, 7 categories, 0-100 score and letter grade (SCORING.md, scoring version 0.2.0, spec v0.6.0): https://github.com/agent-ecosystem/afdocs/blob/main/SCORING.md
- Formula, quoted from SCORING.md: `score = (sum of check scores) / (sum of weights for non-skipped checks) x 100`. Weight tiers are Critical 10, High 7, Medium 4, Low 2. Pass earns full weight, warn earns a coefficient (0.25 to 0.75), fail earns zero. Multi-page checks score proportionally (3 of 50 pages failing gives about 94% of the weight).
- Caps: `llms-txt-exists` failing caps the score at 59; `rendering-strategy` proportion <= 0.25 caps at 39; auth-gated >= 75% of pages caps at 39 (same file).
- Checks that overlap dograpper's components: `markdown-code-fence-validity` (Medium, pass/fail, unclosed fence "corrupts all content after the break point"), `markdown-content-parity` (markdown vs HTML versions contain the same content), `single-fetch-completeness`, `embedded-data-serialization`, `section-header-quality`. None measure boilerplate-removed-by-extraction (same file).
- Validation: the file says weights "reflect observed agent behavior as of September 2026". The spec says it is "grounded in empirical observation of real agent workflows" but gives no study design, sample or outcome linking check results to agent task success, and calls some guidance "unproven in either direction": https://agentdocsspec.com/spec/web/ . The About page says checks are "based on observed behavior" across Claude Code, Cursor, Copilot, Codex, Gemini CLI: https://github.com/agent-ecosystem/afdocs/blob/main/docs/about.md
- Fern Agent Score is "based on the AFDocs spec" with the engine public: https://buildwithfern.com/agent-score . Mintlify's score describes 29 checks in 7 categories, built on the same spec, with no weights or formula in the post, and invites readers to report patterns that correlate with good or bad agent behavior (i.e. no validation yet): https://mintlify.com/blog/agent-score . The 28 vs 29 check count is a version difference (unverified which).

### Agent Ready (agent-ready.dev)

- 72 checks; site score is "count of passing checks divided by total checks, rounded"; llms.txt sub-score weights L1-L3 at 3x, L4-L9 at 1x, L10 at 0.5x: https://agent-ready.dev/methodology
- No outcome validation; the changelog documents score changes caused by check fixes only (same page).

### Cloudflare Agent Readiness

- Four dimensions (discoverability, content, bot access control, capabilities). Weights and formula not disclosed. llms.txt is skipped by default. Cites Lighthouse as precedent for scores driving adoption of standards. The 31% fewer tokens / 66% faster answers benchmark compares Cloudflare's docs to others and does not test the score: https://blog.cloudflare.com/agent-readiness/

### Lighthouse Agentic Browsing

- Explicitly not a 0-100 score: it "does not have a weighted average score from 0 to 100"; it shows a pass ratio. Audits: WebMCP, agent-centric accessibility subset, CLS, llms.txt presence. Experimental. Claims determinism and CI suitability only: https://developer.chrome.com/docs/lighthouse/agentic-browsing/scoring
- The llms.txt audit checks presence, H1, minimum length and links: https://developer.chrome.com/docs/lighthouse/agentic-browsing/llms-txt (content read via search summary; page itself not fetched, unverified detail).

### Context CLI (`context-linter`)

- README scoring tables: V2 content density 40, robots.txt 25, Schema.org 25, llms.txt 10; V3 adds a 20-point agent-readiness pillar: https://github.com/hanselhansel/context-cli/blob/main/README.md
- "Scoring rationale" argues weights reflect how AI search engines consume content. The README contains no study or correlation claim (grepped for validated/correlat/empirical: no hits). Its "content density" pillar is the only content-level signal; its internal formula is in `docs/scoring-v3.md`, not read (unverified).

### ReadMe Docs Audit

- Average score out of 10 of pages against user-defined style rules; no formula, and an example uses a percentage that does not match the /10 scale. No outcome validation: https://docs.readme.com/main/docs/docs-audit
- The academic README linter LintMe defines no aggregate score and evaluates usability (N=11), not outcomes: https://arxiv.org/abs/2603.00331

### Crawl4AI

- `PruningContentFilter` weights and threshold, from source: `metric_weights = text_density 0.4, link_density 0.2, tag_weight 0.2, class_id_weight 0.1, text_length 0.1`; `threshold: float = 0.48`; fixed mode removes a block if `score < self.threshold`; dynamic mode multiplies the threshold by 0.8 / 0.9 / 1.2 on tag importance, text ratio, link ratio. File: https://github.com/unclecode/crawl4ai/blob/main/crawl4ai/content_filter_strategy.py (weights and threshold confirmed by direct grep; the composite-score body was read through a fetch summary, so treat its exact arithmetic as partly unverified).
- `BM25ContentFilter` keeps chunks with `adjusted_score >= bm25_threshold` (default 1.0) with tag boosts (same file). `LLMContentFilter` does not score; it prompts a model (same file).
- The score is a per-block keep/drop heuristic, not reported to users. Docs expose `fit_markdown` alongside `raw_markdown` and no quality score; the only performance claim is the lxml variant being "~10x faster on large pages with identical output", with no benchmark given: https://docs.crawl4ai.com/core/markdown-generation/
- Relevance to dograpper: this is the closest analogue of `noise`, and it is used as a filter with a fixed threshold, never validated as a predictor.

### Firecrawl

- Scrape response carries `markdown` plus metadata (`title`, `statusCode`, `contentType`, `sourceURL`, ...). No quality or confidence field. `statusCode` 2xx or 304 means a clean load, "A successful response alone is not proof of current state": https://docs.firecrawl.dev/features/scrape
- llms.txt generator (`/v1/llmstxt`) produces `llms.txt` and `llms-full.txt` with `maxUrls` and `showFullText`; no scoring. It is deprecated, with removal announced for 2026-12-10 in favour of `/v2/map` + `/v2/batch/scrape`: https://docs.firecrawl.dev/features/alpha/llmstxt.md

### Jina Reader

- README documents `Title:`/`URL Source:` header and frontmatter fields; no quality or confidence field: https://github.com/jina-ai/reader/blob/main/README.md
- Reader-LM was evaluated with ROUGE-L, Token Error Rate and Word Error Rate against reference markdown (reader-lm-1.5b: 0.72 / 1.87 / 0.19), plus a 1-5 visual rating on 22 HTML sources. These are model benchmarks, not a per-page score shipped to users: https://jina.ai/news/reader-lm-small-language-models-for-cleaning-and-converting-html-to-markdown/ . TER ("tokens not present in the original HTML") is a hallucination metric against a reference.

### Repomix and gitingest

- Repomix reports token counts (per file and total), a largest-files list, a `--token-budget` pass/fail guard and a Secretlint warning list; no score: https://github.com/yamadashy/repomix/blob/main/README.md . `src/core/metrics/calculateMetrics.ts` has no "score"/"quality" matches (grep).
- gitingest emits summary lines "Files analyzed", "Lines", "Estimated tokens" (tiktoken `o200k_base`): https://github.com/coderamp-labs/gitingest/blob/main/src/gitingest/output_formatter.py

### llms.txt spec and generators

- The spec defines a format (H1 required, other sections optional) and no validator or score; its only validation advice is to test by asking an agent questions with only the llms.txt: https://llmstxt.org/
- Third-party checkers score llms.txt compliance (Agent Ready L1-L10 above; AFDocs `llms-txt-valid`), which is structural conformance.

### Not checked

- Vale, markdownlint and similar docs linters: no primary source read. The one search returned no LLM-readiness score from them (unverified, treat as "not found").
- Docs platforms other than Mintlify, Fern, ReadMe (GitBook, Docusaurus plugins): not checked.
- Unrelated: arXiv 2603.27355 "LLM Readiness Harness" is about LLM/RAG application deployment gating, not documentation input: https://arxiv.org/abs/2603.27355

## Implications for dograpper

Interpretation, not sourced fact.

1. **The shipped score has no peer with outcome validation.** Nobody publishes a correlation between a readiness score and retrieval or answer quality. Validating dograpper's score would be new work, and "no prior art validated it" is not itself evidence against it.
2. **Prior art scores a different object.** Site scorers grade discoverability and serving (is there llms.txt, markdown, SSR, sane size). Dograpper's input is already-crawled pages, so those checks mostly do not apply. The reusable ideas are the content-level ones: AFDocs's code-fence validity, markdown/HTML content parity (the missing-content signal that #228 shows dograpper lacks), and size bands.
3. **Closest analogue to `noise` is Crawl4AI's pruning score**, and it is a filter, not a reported grade. That supports reporting extraction removal as a diagnostic or warning rather than a component of a quality grade.
4. **Design patterns worth copying:** AFDocs caps (a fatal defect bounds the grade regardless of other checks), skip-when-not-measurable (null instead of 0 when data is too thin, following Lighthouse), proportional credit across pages, and versioned scoring ("scores from different scoring versions are not comparable"). Lighthouse's choice to publish a pass ratio rather than a weighted number is a precedent for removing the grade letter.
5. **Weights are heuristic everywhere.** AFDocs, Context CLI and Agent Ready all hand-pick weights; dograpper's 0.4/0.3/0.3 is in the same position. A benchmark (map #229) that measures outcomes would put dograpper ahead of the field, and it can also justify dropping the score.
6. **Packers (Repomix, gitingest) ship only size metrics (tokens).** A token-count and warnings report is the common baseline and may be enough for the core product.
