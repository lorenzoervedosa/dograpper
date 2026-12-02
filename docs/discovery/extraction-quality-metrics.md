# How main-content extraction quality is measured

Research for #232 (map #229). Question: which metrics and public benchmarks exist for
main-content extraction (boilerplate removal), how do they build ground truth, and which apply to
documentation sites?

Date of research: 2026-12-02. Everything under "Sourced facts" was read in the cited primary
source; anything not found is marked **unverified**. The last section is interpretation, not fact.

## Sourced facts

### 1. CleanEval (Baroni, Chantree, Kilgarriff, Sharoff, LREC 2008)

Source: [paper PDF](https://www.lrec-conf.org/proceedings/lrec2008/pdf/162_paper.pdf),
[ACL Anthology L08-1369](https://aclanthology.org/L08-1369/).

- **Metric.** Token-level Levenshtein edit distance between a system's cleaned file and the gold
  file: insertions and deletions only, no substitutions, with "token" replacing "character".
  The score is the edit distance divided by file length, i.e. the share of tokens from either file
  that cannot be matched in the other. A second score, "segment validity", compares paragraph/
  header/list structure (`p`, `h`, `l` tags). (Section 3.1.)
- **Gold.** Pages were a random sample from existing English and Chinese web corpora built from
  Google queries of four frequent words, so the sample is biased towards pages with stretches of
  running text. Annotators were 23 Masters students in Computer-Assisted Translation (Section
  2.1, 2.3 of the paper; the exact count and background are read from the PDF text). They deleted
  boilerplate by hand and added `p`/`h`/`l` tags under a two-page guideline. Only HTML was used.
- **Agreement.** Only the development set was double-annotated. Mean pairwise score between
  annotators was 94%, "substantially higher than the best systems taking part". Disagreements were
  mostly about borderline items (publication dates, links to related pages).
- **Corpus.** Dev: 57 EN and 60 ZH files. Test: 684 EN and 653 ZH files (Table 1).
- **Licence.** **Unverified** (not stated in the paper; the distribution site was not retrieved).
- **Blind spots.** HTML only; no JavaScript-rendered content (pages are static HTML from
  2007-era corpora); structure labels limited to paragraph/header/list, so tables and code are not
  represented; the authors themselves note the sampling method is "open to challenge".

### 2. Zyte (Scrapinghub) article-extraction-benchmark (Lopukhin, 2019, updated since)

Sources: [repo README](https://github.com/scrapinghub/article-extraction-benchmark) (MIT, now
archived; `github.com/zytedata/...` returns 404),
[technical report v1.0.0](https://github.com/scrapinghub/article-extraction-benchmark/releases/tag/v1.0.0),
[whitepaper landing page](https://www.zyte.com/whitepaper-ebook/in-depth-analysis-and-evaluation-on-the-quality-of-article-body-extraction/)
(lists topics only, no method).

- **Metric.** Per page: precision, recall and F1 over bags of 4-grams, using counts rather than sets
  (so repeated unwanted text is penalised). Tokenisation = alphanumeric sequences, punctuation and
  whitespace discarded. Also "accuracy" = share of pages whose output equals gold exactly after
  normalisation (best latest-run value about 0.33 for the tools re-run in the table; AutoExtract
  0.47 in 2019). Confidence intervals by bootstrap. Only the `articleBody` field is evaluated.
- **Gold.** 181 pages after exclusions: domains sampled from the Alexa top million plus Google News
  articles; max two pages per domain; 6 Japanese/Korean pages excluded because the authors were not
  confident in the gold or the tokeniser. Annotation rules are written down in the report (what
  counts as article body: e.g. embedded related posts and copyright notices included, gallery
  controls and reading-time blocks excluded). Who annotated and any inter-annotator agreement:
  **unverified** (not stated in the report).
- **Corpus / licence.** 181 pages, HTML in `html/` plus `ground-truth.json`; repo MIT. Page-level
  licence of the crawled HTML: **unverified**.
- **Blind spots.** News/blog/article pages only. The README says HTML was fetched with Splash with
  JS disabled by default, so client-side content is not tested; the report says the commercial
  services render in a headless browser and the libraries get that browser's HTML (the two
  statements are not reconciled in the sources). Run by a vendor that sells one of the compared
  services (stated as a caveat in the README). No code, table, or heading-structure scoring.
- **Notable result.** Baseline `html-text` (all page text) has recall 0.994 but precision 0.500,
  F1 0.665: recall-only or length-ratio style metrics are saturated by a no-op.

### 3. Bevendorff, Gupta, Kiesel, Stein: "An Empirical Comparison of Web Content Extraction Algorithms" (SIGIR 2023)

Sources: [paper](https://downloads.webis.de/publications/papers/bevendorff_2023c.pdf) (CC BY-SA 4.0;
DOI [10.1145/3539618.3591920](https://doi.org/10.1145/3539618.3591920)),
[code and data](https://github.com/chatnoir-eu/web-content-extraction-benchmark) (Apache-2.0).

- **Metric.** ROUGE-LSum: longest-common-subsequence precision, recall and F1 between extractor
  output and the gold plain text, sentence-split with NLTK punkt, whitespace tokens (Section 4.3).
  They also computed normalised Levenshtein and Jaccard and report them as highly correlated with
  ROUGE-L. Pages are bucketed by an "extraction complexity" (ratio of HTML text tokens to gold
  tokens).
- **Gold.** Not newly labelled. Eight existing public datasets are combined into 3,985 pages:
  CleanEval (738 EN), CleanPortalEval (71), CETD (700), Dragnet (1,379 after removals; source has
  1,381), L3S-GN1 (621), Google-Trends-2017 (180), Readability (115), Scrapinghub (181). Each keeps
  its original labelling; the authors flatten everything to plain text and note that definitions of
  "main content" differ per dataset and that they "have to go with what the original annotators saw
  as main content". Inter-annotator agreement: not reported by this paper for the sub-datasets
  (only CleanEval's 94% above).
- **Results (mean ROUGE-LSum F1, Table 3).** Trafilatura 0.883, Readability 0.861, Resiliparse
  0.859, DOM Distiller 0.858, Boilerpipe 0.834 ... `html_text` 0.683, BS4 0.680 (precision 0.567,
  recall 0.992). Majority-vote ensembles reach 0.885-0.899. Median baseline F1 is 0.738, i.e. most
  pages are mostly main content.
- **Blind spots stated by the authors.**
  - Datasets are old and the web has changed; CleanEval is "overly simplistic" and needs a
    successor (Conclusion).
  - In CETD, some text annotated as main content (DISQUS comments) was loaded by JavaScript and
    is absent from the source HTML; the authors did not correct all such cases.
  - Ground truth is plain text, so structure (headings, code, tables) is not scored.
  - No documentation-site pages are named among the eight datasets (observation from the dataset
    list in Section 3.1).
- **Licence of the sub-datasets.** **Unverified**; only the combined repo's code licence was read.

### 4. trafilatura's own evaluation

Source: [trafilatura docs, Evaluation](https://trafilatura.readthedocs.io/en/latest/evaluation.html).

- **Metric.** Per document, text and boilerplate segments are labelled; each tool is scored with
  precision, recall, accuracy and F-score over those segments, plus run time relative to a
  baseline. Latest run (2026-10-02) on 990 documents (2,951 text and 2,966 boilerplate segments):
  trafilatura 2.3.0 P 0.906 / R 0.946 / F 0.926; raw HTML P 0.528 / R 0.906; inscriptis R 0.991 /
  P 0.534.
- **Gold.** Documents are articles and blogs from large German web collections (20-30% in other
  languages), some with lists, tables and invalid HTML. The page says decisive segments were
  "singled out" but not by whom, how, or under what licence: **unverified**. Data and script are in
  the repo's `tests` directory.
- **Caveats stated.** Comment extraction not evaluated; old tool versions; justext and trafilatura
  were tuned on this data, so it is not independent. The page's external-evaluation list cites
  Bevendorff 2023, Lejeune & Barbaresi 2020 and the Zyte benchmark; it does not mention CleanEval.

### 5. Mozilla Readability test collection

Source: described in Bevendorff 2023 Section 3.1: 115 test cases, raw HTML paired with a cleaned
version containing only main content and reduced markup; 50% of its pages are "low complexity".
Mozilla's own repository/documentation of how those expectations are labelled or licensed was
**not read**: **unverified**.

### 6. WebMainBench (opendatalab, with the Dripper paper, 2025)

Sources: [dataset card](https://huggingface.co/datasets/opendatalab/WebMainBench/raw/main/README.md)
(Apache-2.0), [arXiv 2511.23119](https://arxiv.org/abs/2511.23119).

- **Corpus.** 7,809 pages, 5,434 domains, 46 languages (about 85% English, 9% Chinese, 58% `.com`).
  Ground truth: "100% human-annotated" at HTML-tag level through a 3-round process (annotator,
  reviewer, senior inspector); `main_html` is the pruned HTML subtree and a Markdown version is
  derived from it with `html2text`. GPT-5 only tags page style and difficulty.
- **Metrics.** Primary: ROUGE-N F1 (N=5, jieba tokenisation) on the Markdown. On a 545-page subset
  with manually calibrated Markdown: `text_edit`, `code_edit`, `formula_edit`, `table_edit`
  (1 - edit distance / max length), `table_TEDS` (tree edit distance), and `overall` = their mean.
  It is the only source found that scores code blocks and tables separately.
- **Reported result.** Dripper/MinerU-HTML 0.8182 ROUGE-N F1 vs Trafilatura 0.6358 (from a
  secondary search summary; the arXiv abstract page itself only says it outperforms heuristics:
  exact figures **unverified** against the paper body).
- **Blind spots.** No inter-annotator agreement reported (card and abstract); capture method
  (JS-rendered or not) not stated; fine-grained metrics rest on 545 pages; page styles are
  article, listing, forum, other, so documentation sites are not a named category.

### Cross-cutting observations (all from the sources above)

- Every benchmark scores **extracted text against gold text**, via token overlap (CleanEval edit
  distance, Zyte 4-gram P/R/F1, Bevendorff ROUGE-LSum, trafilatura segment P/R/F, WebMainBench
  ROUGE-N plus edit distance). Precision penalises leftover boilerplate; recall penalises missing
  content; both need a gold text.
- The "no-op" baseline (take all text) scores recall near 1.0 and F1 about 0.67 in three
  independent benchmarks (Zyte, Bevendorff, trafilatura). A score using only precision-like or
  retained-fraction information cannot be distinguished from it.
- Gold agreement is rarely reported: CleanEval 94% (dev set only); the others none found.
- Client-side content: Zyte (JS off by default), Bevendorff (CETD comments), WebMainBench (not
  stated) all leave it as a blind spot.
- Code blocks and tables: only WebMainBench scores them separately; the others flatten to text.

## Implications for dograpper

Interpretation, not sourced fact.

- **The current score is on the wrong axis.** `scorer.py`'s `noise` is the share of raw words
  removed. In benchmark terms that is a precision-like quantity with the gold replaced by the
  extractor's own output, and no recall term. The literature's baselines show why that cannot
  validate extraction: a no-op extractor scores recall 1.0 and the metric rewards or punishes only
  how much boilerplate a site has.
- **Fits docs sites with modest effort: token-level P/R/F1 against a small hand-labelled gold.**
  Take the Zyte-style 4-gram count metric (about 50 lines, alphanumeric tokenisation, simple to
  reproduce) or ROUGE-LSum (order-aware, slower). Gold needed: for each frozen page, the main
  content as plain text or Markdown. For 5-8 generators and about 10-20 pages each (50-150 pages),
  labelling by pruning DOM subtrees (WebMainBench's tag-level approach) is cheaper than retyping
  text and yields both text and Markdown. Have a second labeller on a subset to report agreement;
  CleanEval's 94% is the only precedent found.
- **Docs-specific scoring is not covered by older benchmarks.** None of CleanEval, Zyte,
  Bevendorff or trafilatura's set includes code blocks, tables or API signatures as scored
  elements, and all are article-biased. For dograpper, add per-element recall (fenced code
  characters, table rows, headings) in the style of WebMainBench's `code_edit` and `table_edit`,
  computed against the labelled subtrees. Doing this with element counts needs no LLM.
- **Client-side content needs its own ground truth.** Benchmarks treat it as a blind spot; for
  dograpper (#228) the gold should be the rendered text, with the extraction measured as recall of
  that text, so missing payload text moves the metric.
- **Do not reuse the public corpora as the yardstick.** They are article/news oriented and old;
  they could only sanity-check the metric implementation (reproduce published numbers). Licences of
  their pages are unverified, so they should not be vendored until checked. Code licences found:
  Zyte repo MIT, ChatNoir repo Apache-2.0, WebMainBench card Apache-2.0.
- **Licensing of the docs-site gold.** The page HTML and labels of third-party sites carry the
  site's own terms; whether snapshots can live in a public repo has to be decided per site. Labels
  alone (selectors or text offsets) are lighter than HTML snapshots, which is a decision for the
  benchmark-design ticket.
- **Offline score derived from this.** Without gold at runtime, a shipped score could only use
  proxies; the research suggests validating each proxy by its rank correlation with the labelled
  P/R/F1 per page, and dropping proxies that do not correlate. Cost: the labelled set above and a
  correlation script.
