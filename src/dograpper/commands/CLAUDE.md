# `src/dograpper/commands/`

Subcomandos click: um módulo por comando; os `_*.py` são modos de um comando. Contratos, gates e fluxo de sessão: `CLAUDE.md` da raiz.

## Módulos

```
src/dograpper/commands/
│   ├── _fire_engine_profile.py # Modo `--downloader fire-engine` do download (ADR-0011): run_fire_engine() — run_profile() de _httrack_profile.py com CurlCffiFetcher (--proxy, --impersonate); com User-Agent explícito, um aviso por execução de que o fingerprint TLS continua o do perfil; RunJar(always=True) — o transporte guarda cookies só no jar da execução (sem --cookies nem login, um jar só da execução), e o --browser-login apresenta a identidade do transporte (CurlCffiFetcher.probe_identity, a sonda local) pelo mesmo --proxy, sem trocar o UA da política (#152); fail-loud (curl_cffi ausente, onde quer que a 1ª sessão abra, sonda inclusive; desafio persistente → sugere --browser-login/--proxy/wget, e após um --browser-login diz que a sessão da janela não passou; SPA → wget --headless; --headless recusado)
│   ├── _httrack_profile.py # Modo `--downloader httrack` do download: resolve_profile() (opções do perfil, guarda sob wget, policy_kw; --header da CLI ou lista do config via _profile_headers.py, 'User-Agent: X' vira o --user-agent), config_note()/FROM_CONFIG (sufixo dos erros de valor vindo do .dograpper.json), discovery_fetch() (robots antes do GET), run_profile() — cascata única dos perfis sobre o motor httrack (httrack, fire-engine), com o transporte, as mensagens e a regra de --headless como únicas diferenças: fetch semeado, ou crawl recursivo quando a descoberta não acha lista; relatório; fail-loud do start URL e do fallback de navegador; com o manifest anterior a execução é atualização (previous=), e _unreached() lista os arquivos dele não alcançados (nunca sob --cache 0); com --changes grava hts-changes.json em -o (atômico) e acrescenta a linha de resumo; _browse() — layer 4 sob o perfil: run_playwright_crawl() com o Navigator de lib/httrack/browser.py sobre o mesmo Fetcher, com RunReport próprio (fallback=None; --headless pula o fetch do motor e recusa _PREVIOUS_RUN_FLAGS — --cache/--updatehack/--do-not-recatch/--changes — com exit 2, e sem página salva → front_failed, exit 1; após o fetch do motor o relatório do navegador vem sob "Playwright pass:" e não é front; crawl raso explicado por desafio não dispara o navegador); run_httrack() — run_profile() sobre o Fetcher da stdlib (aviso de OpenSSL; --headless e resultado client-rendered → Playwright sob a política)
│   ├── _run_jar.py         # RunJar — o jar de uma execução dos perfis do motor httrack (#169, #171, #152): open(policy, probe=None, proxy=None), chamado pela fábrica do Fetcher de run_httrack e de run_fire_engine depois das checagens de uso e antes do 1º pedido, lê o --cookies (linha ruim = exit 2 com o número) e abre o login de --browser-login (lib/playwright_crawl.run_browser_login com o diálogo Enter daqui; falha = exit 1): cookies no jar; sem probe (httrack) o UA do navegador vai à política, com probe (fire-engine) a janela apresenta os headers que ela devolve, e sai pelo proxy (o --proxy do fire-engine, já passado por split_proxy) e a política fica; always=True dá um jar à execução mesmo sem arquivo nem login; ao sair regrava o jar no arquivo (falha de escrita = exit 1, ou só log se a execução já falhou)
│   ├── _skip_pages.py      # skip_pages(): molde das etapas 6a a 6a-3 do pack (aviso com a listagem em stderr, filtro, falha quando nada sobra)
│   ├── _page_selection.py  # select_pages() → Selection (páginas, exclusões por motivo, `excluded` único, diff do --delta ou `unchanged`) e commit_state(), o único escritor do pack_state.json: etapas 3 a 6b do pack (varredura, ignore/extensão, 6a desafio, 6a-1 erro, 6a-2 alias, 6a-3 stub, portão); PACK_STATE_FILENAME vive aqui e pack.py o reexporta
│   ├── _page_layout.py     # Modo `pack --layout page` (ADR-0010): check_flags() (flags só-chunk na CLI ou no config, --bundle, --for-queries, --api-records, --format jsonl, --dedup ≠ off → exit 2), check_ownership() (pages/ sem INDEX.md → exit 1), write() (falha de escrita → exit 1)
│   ├── _profile_headers.py # --header e User-Agent dos perfis httrack/fire-engine (#136): user_headers() — cada linha checada por utils/http_headers.py (erro com o sufixo do config, nunca o valor; nome repetido, sem caixa, = exit 2), separando o User-Agent; checked_user_agent() — o valor do --user-agent pela mesma check_value() (CR/LF/NUL = exit 2); single_user_agent() — o User-Agent de no máximo uma fonte (--user-agent, --header, --browser-login só sob httrack), duas = exit 2 nomeando as flags
│   ├── docs.py             # `dograpper docs`: build_page() (HTML puro, autocontido, gerado da árvore click; command_context() e option_cells() também alimentam a diretiva de site/conf.py) + make_server() (http.server em 127.0.0.1; porta ocupada falha, nunca troca de porta)
│   ├── doctor.py           # Detecta e instala deps pesadas (wget, chromium) em DOGRAPPER_HOME; tabela de status sai 1 se falta alguma; --install com lock exclusivo (já travado → exit 4) e wget busybox conferido por SHA256 fixado; --check-system-libs (ldd do chromium: 0 ok, 2 faltam libs + comando de instalação, 3 sem chromium, 1 sem ldd)
│   ├── download.py         # Opções click + despacho do --downloader; cascade 4-layer do wget: llms.txt → sitemap → wget -i com as URLs descobertas (sem lista: wget --mirror) → Playwright bounded (sob --headless, ou SPA detectada após o wget -i) (layers 1+2 compartilhadas com os perfis httrack e fire-engine); manifest em -o (load → merge → save); --filter que o wget não exprime e --proxy/--impersonate fora do fire-engine → exit 2 antes de qualquer fetch; --header (repetível, flag do perfil); --cookies e --browser-login (flags [httrack, fire-engine] de PROFILE_OPTIONS, exit 2 sob wget; vão a run_httrack() e run_fire_engine(), que os entregam a _run_jar.py; --user-agent junto de --browser-login = exit 2 só sob httrack, #152) e --browser-headers/--no-browser-headers (flag [httrack]: HTTRACK_OPTIONS de _httrack_profile.py, exit 2 sob wget e fire-engine; vai à política)
│   ├── drift.py            # Drift de contexto entre dois llm-readiness.json (+ delta_manifest.json opcional)
│   ├── eval.py             # Hit-rate empírico do pack JSONL: golden Q&A offline → BM25 → hit-rate@k/MRR por grade
│   ├── explain.py          # Preview read-only do que o LLM recebe por chunk (headers v1, cross-refs, grade)
│   ├── init.py             # Wizard de onboarding: gera .dograpper.json por alvo (notebooklm/rag/claude-project/claude-code); claude-code também escreve um SKILL.md stub em --skill-dir (nunca sobrescreve; pack não toca nele)
│   ├── pack.py             # Orquestração: list files → filter → chunk → write → summary; --layout chunk|page (modo page em _page_layout.py); --api-records (só jsonl) chama utils/api_reference/; passos numerados nos comentários, citados pelas linhas de contexto: 2a layout page, 2f manifest de URLs, 3–6b seleção de páginas e portão --delta (em _page_selection.py: 6a desafio, 6a-1 página de erro, 6a-2 alias MediaWiki, 6a-3 redirect stub), 6c --api-records, 7 dedup, 7b headings, 7c URLs de origem, 7d --for-queries, 8b bundle, 9b dry-run, 9c score, 9d cross-refs, 10b delta, 10c guia de importação, 10d readiness e --report, 10e tokens, 10f pack_state.json (por último)
│   ├── serve.py            # Servidor MCP local (stdio) sobre o pack JSONL: search/get/cross-refs/readiness
│   └── sync.py             # Subcomando sync (download + pack em um passo); repassa --downloader, --filter, as flags do perfil (PROFILE_OPTIONS e HTTRACK_OPTIONS de _httrack_profile.py), as flags do fire-engine (--proxy, --impersonate) e --layout; o pack é sempre --delta, em --chunks-dir (padrão <output>/chunks); CLI_EXPLICIT_PARAMS em ctx.obj leva a precedência do config (contrato 6) através de cada ctx.invoke; --report e --dry-run do pack não são expostos
```

## Arquivos de contexto

| Arquivo | Quando ler |
|---|---|
| `tests/test_download_cascade.py` | Antes de alterar a orquestração de `commands/download.py` ou o threshold `MIN_URLS_TO_CONSIDER_DISCOVERED` |
| `tests/test_download_httrack_profile.py` | Antes de alterar `commands/_httrack_profile.py`, `commands/_profile_headers.py` (`--header`, `--user-agent`) ou o despacho `--downloader` de `commands/download.py` (flags `[httrack]`, mensagens fail-loud, injeção do `Fetcher` na descoberta) |
| `tests/test_init_wizard.py` | Antes de alterar `commands/init.py` ou os presets `TARGETS` |
| `tests/test_delta_artifacts.py` | Antes de alterar o portão de `--delta` e a escrita do estado em `commands/_page_selection.py` (`PACK_STATE_FILENAME`) (semântica fixada na ADR-0008) |
| `tests/test_page_selection.py` | Antes de alterar `commands/_page_selection.py` (ordem das etapas 3 a 6b, motivos de exclusão, portão do `--delta`, `commit_state`) |
| `tests/test_eval_command.py` | Antes de alterar `commands/eval.py` |
| `tests/test_docs_command.py` | Antes de alterar `commands/docs.py` (página gerada da árvore click, bind em 127.0.0.1, política de porta) |
| `tests/test_doctor.py` | Antes de alterar `commands/doctor.py` (detecção, `--install`, lock, `--check-system-libs`) |

## Comandos úteis

```bash
# Ver help dos comandos
uv run dograpper --help
uv run dograpper download --help
uv run dograpper pack --help

# Download de teste rápido (site pequeno)
uv run dograpper download https://click.palletsprojects.com/en/stable/ -o ./test-docs -d 1

# Pack com limite baixo para forçar múltiplos chunks
uv run dograpper pack ./test-docs -o ./chunks --max-words-per-chunk 5000

# Pack com verbose para debug
uv run dograpper -v pack ./test-docs -o ./chunks --strategy semantic

# Pack sem extração inteligente (HTML integral)
uv run dograpper pack ./test-docs -o ./chunks --no-extract

# Pack com contagem de tokens
uv run dograpper pack ./test-docs -o ./chunks --show-tokens

# Pack com deduplicação (remove blocos repetidos entre páginas)
uv run dograpper pack ./test-docs -o ./chunks --dedup both

# Dry-run para calibrar parâmetros sem escrever arquivos
uv run dograpper pack ./test-docs -o ./chunks --dry-run --dedup both --show-tokens

# Pack com formato JSONL (para pipelines RAG)
uv run dograpper pack ./test-docs -o ./chunks --format jsonl

# Pack com LLM Readiness Score
uv run dograpper pack ./test-docs -o ./chunks --score

# JSONL com contexto e score injetados
uv run dograpper pack ./test-docs -o ./chunks --format jsonl --context-header --score

# Pack com bundle NotebookLM
uv run dograpper pack ./test-docs -o ./chunks --bundle notebooklm --context-header --score

# Pack JSONL para RAG
uv run dograpper pack ./test-docs -o ./chunks --format jsonl --cross-refs

# Pack delta (apenas mudanças)
uv run dograpper pack ./test-docs -o ./chunks --delta

# Inspecionar o que o LLM recebe por chunk (read-only)
uv run dograpper explain ./chunks docs_chunk_01

# Servir o pack como servidor MCP local (stdio)
uv run dograpper serve ./chunks

# Sync (download + pack delta)
uv run dograpper sync https://click.palletsprojects.com/en/stable/ -o ./test-docs

# Drift entre dois snapshots llm-readiness.json (markdown com marcador p/ PR comment)
uv run dograpper drift --new ./chunks/llm-readiness.json --old ./old-readiness.json --delta-manifest ./chunks/delta_manifest.json

# Gerar .dograpper.json por alvo (wizard interativo; --target + --yes para scripts)
uv run dograpper init --target notebooklm --yes

# Verificar dependências (wget, chromium)
uv run dograpper doctor

# Instalar deps faltantes (wget + chromium)
uv run dograpper doctor --install

# Diagnosticar libs de sistema faltantes
uv run dograpper doctor --check-system-libs

# Buildar binário standalone (requer extras 'build' e 'headless')
uv run --extra build --extra headless pyinstaller dograpper.spec --clean
```
