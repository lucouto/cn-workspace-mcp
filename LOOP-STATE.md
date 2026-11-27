# LOOP-STATE

## Phase 7 — private drafts app `gws-drafts` (2026-11-27)

Decision (Luciano, 2026-11-27): drafts only, never send, separate app for his own accounts. As built: `docs/PLAN.md` §5.8; deploy: `docs/DEPLOY.md` §9. Verify: `uv run pytest -q` + `uv run ruff check .`.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `cn_extras/drafts.py` (`CN_GMAIL_DRAFTS`, `gmail_create_draft`, guards, guard middleware) + `tests/cn_extras/test_drafts.py` | done | 35 tests incl. 2 cold starts; full suite 2869 passed |
| 2 | Codex read-only review | done | 13 findings: 9 fixed (see PLAN §5.8), 3 accepted risks, 1 (separate OAuth client) moved to deploy |
| 3 | Docs: PLAN §1/§5.8, DEPLOY §9, `deploy/coolify-drafts.env.example`, CLAUDE.md exception, FORK_CHANGES helper list, /privacy v1.3 | done | |
| 4 | Branch `cn/drafts` pushed, fast-forwarded into `cn/main` (e93b6ff) | done | |
| 5 | Shared app redeployed | done 2026-11-27 | `/health` 200, `/mcp` POST 401, still 5 scopes, /privacy v1.3 |
| 6 | Drafts app: DNS, GCP client + scope, Coolify app + volume + env, secrets, deploy, smoke | done 2026-11-27 | facts below; `/health` 200, `/mcp` POST 401, 6 scopes; log: `gmail_create_draft` registered, `draft_gmail_message` + `send_gmail_message` blocked, no removal failure |
| 7 | Claude Code `gws-d1/2/3` + acceptance | `gws-d3` done; `gws-d1`/`gws-d2` added, sign-in pending (Luciano) | `gws-d3` whoami → contact@wyd2027.org, 6 scopes incl. gmail.compose. New draft → To/Subject right, "new e-mail". Reply draft in a thread whose last message was sent by contact@ → threaded in the same thread, To = that message's recipient, "confirm recipients" note shown. Sent folder unchanged (5 today before and after). Test drafts left for Luciano to delete |

### Drafts app facts (2026-11-27)
- URL `https://gws-drafts.mcp.cheminneuf.community` (DNS: A `gws-drafts.mcp` → `52.167.168.48`, TTL 300, zone `cheminneuf.community`, RG `nextcloud`, sub "CCN PT").
- Coolify (now 4.7.9) app `cn-workspace-mcp-drafts` uuid **`0zxjchnoct7vm3a2jgcbkvf7`**, branch `cn/main`, `/Dockerfile.cn`, port 8000, health `/health`, 1g; volume `/data` (storage `gov66z9umoc29qof3wrohm1k`). No OCR (`CN_DI_ENABLED` default false).
- Own OAuth client `385359822646-i31ornbvc36c9qe6dun67h3qjtpctphj.apps.googleusercontent.com` (project `cn-workspace-mcp`); consent screen Data access now also lists `gmail.compose` ("Email productivity", justification filled; no verification submitted).
- Allowlist: `CN_ALLOWED_EMAILS` = luciano.couto@chemin-neuf.org, luciano.couto@cheminneuf.community, contact@wyd2027.org; no domains.
- Secrets pushed by Luciano with `APP_UUID=0zxjchnoct7vm3a2jgcbkvf7 ENV_FILE=…/coolify-cn-workspace-mcp-drafts.env set-coolify-secrets.sh <json>`; private copy `~/Projets_apps_github/mcp_google/coolify-cn-workspace-mcp-drafts.env` (600). Client JSON deleted from Downloads.
- Claude Code (user scope, this Mac): `gws-d1` `/mcp`, `gws-d2` `?account=2`, `gws-d3` `?account=3`.

## Phase 6 — full Gmail read, original-file downloads, two accounts in Claude Code (2026-10-30)

Spec: `~/.claude/plans/plan-an-adaptation-of-cozy-tome.md` (approved 2026-10-30) → as-built `docs/PLAN.md` §5.7. Verify: `uv run pytest -q` + `uv run ruff check .` + reviewer agent.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `output.py` kind-aware markers, `mime.walk_bodies`, `message.py` renderer + tests | done | attachment wording unchanged; e-mail look-alikes neutralised |
| 2 | `gmail_tools.py`: read_message, read_thread, list/read drafts, list labels, list filters + tests | done | all on `gmail_read`; 14 tools |
| 3 | `handoff.py` store + `GET /download/{token}` + `log_hygiene` path redaction + tests | done | GET only (HEAD 405), active MIME types → octet-stream |
| 4 | `gmail_download_attachment` (tools.py), `drive_download` (drive_tools.py) + hints + tests | done | links need `https://` external URL |
| 5 | `whoami` connector slot + tests | done | optional `user_google_email` dropped: upstream already strips it under OAuth 2.1 |
| 6 | Docs, /guide, /admin, /privacy, DEPLOY §5c + §6 rows 12–16, PLAN §5.7/§7, env example, CLAUDE.md, FORK_CHANGES | done | |
| 7 | Reviewer agent, full suite, commit + push | done | 15 findings (1 HIGH), all fixed with regression tests; 2834 passed / 2 skipped, ruff clean. **Deployed 2026-11-04** (Coolify deployment finished; smoke: `/health` 200, `/mcp` 401, `/download/<unknown>` 404, HEAD 405, 5 scopes, block list applied, `whoami` via claude.ai shows `Connector slot: account=2`) |

### Phase 6 review fixes
- HIGH: `curl -o` name could be a dotfile (`.zshrc`) or `-` → `safe_download_name` strips leading `.`/`-`, quotes, backslashes; browser `filename`/`filename*` use the same name.
- Body decoding: strict UTF-8 first (Gmail re-encodes `body.data` as UTF-8 whatever the header says), then the declared charset, then cp1252.
- A body can't forge `=== Message n of N ===` or `--- body of attached e-mail ---` lines (`defuse_separators`).
- Draft listings, label names and filter criteria are inside untrusted markers too (`[Gmail data <nonce> …]`); ids and page tokens stay outside.
- Handoff store: a refused `put` never evicts working links; per-user byte share (total/4, at least one max-size file) so one user can't fill the shared buffer; logged MIME is the validated one.
- HTML parts outside a `multipart/alternative` are converted and appended (forwarded HTML bodies); undecodable parts are skipped with a note instead of failing the tool; label lookup skipped when no message has labels; drafts fetched 5 at a time.
- Verified by a local production-like run: `/mcp` 401 without token, `/download/<unknown>` 404, HEAD 405, 14 tools after the block list.

### Needs validation (Luciano)
- Finding 2026-11-04: the connector Claude Code relays on Luciano's machine is the **`?account=2`** one (`claude.ai GWS mcp – community`, cheminneuf.community), not `/mcp`. Only one of the two org connectors is relayed. Docs now say "run `whoami`, add the other slot by hand". 2026-11-04 16:58: Luciano ran `claude mcp add … gws-1 "…/mcp"` + `claude mcp login gws-1` on his MacBook (not the Mac mini); the server log shows the Claude Code CIMD client (`claude.ai/oauth/claude-code-client-metadata`) authorize → callback → token 200 → whoami, so the hand-added `/mcp` server works. Confirmed 17:05 on the MacBook: `claude mcp list` shows `gws-1 … Connected` and the relayed `claude.ai GWS mcp – community` is **gone** → Claude Code hides a relayed connector behind a hand-added server on the same host+path, query string ignored. Decision: docs now say "add both by hand" (`gws-1` on `/mcp`, `gws-2` on `?account=2`). 17:30: `gws-1` verified on the MacBook (`whoami` → cheminneuf.community, slot default), `gws-2` verified (`whoami` → chemin-neuf.org, slot account=2). Same two servers added and logged in on the Mac mini (17:35). Claude Desktop needs nothing (shares the claude.ai org connectors). Notion Projects row + Memory Log updated. Phase 6 closed. Fallback if the query URL is ever refused: second Coolify app on `gws2.mcp.cheminneuf.community` (decision).
- ~~Acceptance tests DEPLOY §6 rows 12–16~~ **run 2026-11-04** through fresh headless `claude -p` sessions on the relayed (`?account=2`) connector: all PASS. Row 12: headers, line breaks, 2 attachments with part_ids, matching nonce markers. Row 13: 3-message thread, oldest first, `truncated: true` + `next_offset` continues without gap, headers-only ≈ 9 % of the size. Row 14: first run showed every draft as "(details unavailable)" → cause: 5 concurrent `drafts.get` on the shared httplib2 transport (not thread-safe), error swallowed → fixed in 17cb179 (sequential + WARNING with exception class), redeployed, re-run: 8/8 drafts with message_id/to/subject/date; labels 15 system + 12 user with counts; 4 filters with label names. Row 15: PDF via `curl`, SHA-256 and size match, second GET 404, un-downloaded link 404 after its 10-min TTL. Row 16: Google Sheet → valid `.xlsx` (`xl/workbook.xml` present), hash matches, second GET 404, `export_format=pdf` works; access log redaction verified on the smoke-test requests (`GET /download/<redacted>` 404, `HEAD … 405`, no raw token anywhere); the row-15/16 request lines were lost with the container at the next redeploy.
- Row 12 note: no "converted from HTML" line appeared on the tested mail because it carried a text/plain part (the note is unit-tested on the HTML-only path); not a defect.

## Phase 4 — Google Cloud + Coolify deploy (code side done; account steps are Luciano's)

Checklist: `docs/DEPLOY.md`.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `Dockerfile.cn` (production defaults baked in, non-root, `/data` volume, bytecode precompiled) | done | built + run locally: refuses to start without allowlist; healthy with it; 5 scopes; 401; sessions survive restart; works with read-only rootfs; no writes outside /data |
| 2 | `deploy/coolify.env.example` | done | redirect allowlist verified in container (evil 400, Claude 201) |
| 3 | `cn_extras/admin.py` — check / list / purge (+ tests) | done | `check` decrypts a real server's store; wrong key detected |
| 4 | `docs/DEPLOY.md`, privacy page draft (FR/EN), admin request note (FR) | done | |
| 5 | DNS, GCP project, Coolify app, secrets, first deploy | done 2026-09-23 | see "Production facts" below. Smoke tests §4 all pass. |
| 6 | First connection from Claude, acceptance tests §6, admin approvals §7 | **[Luciano]** | |

### Production facts (2026-09-23)
- URL `https://gws.mcp.cheminneuf.community` (MCP endpoint `/mcp`, privacy `/privacy`). DNS: Azure DNS zone `cheminneuf.community` (RG `nextcloud`, sub "CCN PT"), A `gws.mcp` → `52.167.168.48`, TTL 300.
- Host: Coolify 4.3.23 on `vm-coolify-n8n` (Azure **eastus2**, sub "CCN BR", B2ms, shared with ~20 apps). Coolify server `bc8c4ok80oogg4gswws4ks80`, project "Production Stack" `q4sgkowosk88os848k008o0o`, env `production`.
- App `cn-workspace-mcp` uuid **`0yyaz9fot838pqbnensz9dbo`**: branch `cn/main`, `/Dockerfile.cn`, port 8000, health `/health`, memory limit 1g, volume `/data` (storage `8hued72sdjnmq5jbnb0ww8vc`). No auto-deploy webhook (public repo): deploy with `POST $COOLIFY_API_URL/deploy {"uuid":…}`.
- Google OAuth client `385359822646-ihp90c1i6llfha04tk1h4pa6vk5mjk25.apps.googleusercontent.com`, project `cn-workspace-mcp`, External / In production. Consent-screen app name currently "cheminneuf.community".
- OCR: Azure Document Intelligence `cn-workspace-mcp-di` (RG `CCN-AI`, sub "CCN PT", **francecentral**, S0), endpoint `https://cn-workspace-mcp-di.cognitiveservices.azure.com/`, created 2026-09-24, dedicated to this app (not shared with feuilles_jaunes, which uses `claude-code-resource-ccn` in eastus2). Live OCR test of a scanned PDF passed on it, and in production on 2026-09-24 (`engine=di-read`, 1 page, 5 s, cleanup done). Key pushed by Luciano with `set-coolify-di.sh`.
- Secrets (signing key, client secret) were written by Luciano with `~/Projets_apps_github/mcp_google/set-coolify-secrets.sh` (the permission classifier blocks Claude from writing Coolify secrets). Private copy of the settings: `~/Projets_apps_github/mcp_google/coolify-cn-workspace-mcp.env` (600).

### Needs validation (Luciano)
- ~~DEPLOY.md §0 decisions~~ settled 2026-09-23 (External; 3 Workspace domains; specific gmail addresses; gws.mcp.cheminneuf.community; claude.ai callback + Claude Code loopback). **Still open:** privacy page URL + contact; the list of allowed gmail.com addresses; who administers chemin-neuf.org.
- ~~cn/main~~ created and pushed.


## Phase 3 — auth hardening

Spec: `docs/PLAN.md` §6 (+ as-built), §9 (allowlist, multi-user isolation), §10 Phase 3.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `allowlist.py` policy + startup validation (`CN_ALLOWLIST_ENFORCE`) | done | |
| 2 | `auth_provider.py`: callback hook (403 page, code deleted, grant revoked), token-exchange hook, per-call middleware | done | real server: refuses to start when enforce+empty; starts with domains |
| 3 | Upstream touch: `core/server.py` import swap (1 line) | done | upstream tests that patch `GoogleProvider` still pass |
| 4 | Logging policy | done | kept upstream tools log query length at INFO, query at DEBUG; stateless mode disables the DEBUG log file; cn tools covered by log-hygiene tests |
| 5 | Tool surface | done | 6 tools (Phase 2 check); disable list in PLAN §7 |
| 6 | `user_google_email` isolation tests | done | override + mismatch raise |
| 7 | Independent security reviewer | done | No bypass found in standard mode. 7 findings fixed with regression tests (20 of 23 new tests fail on pre-review code; 3 are baselines). |

### Phase 3 review fixes
- `hd` required for domain matches at sign-in/refresh (ghost personal accounts on member domains); `CN_ALLOWED_DOMAINS_WITHOUT_HD` escape hatch.
- Fail closed by default with OAuth 2.1; other auth modes refused per request when enforced; middleware also registered from `cn_extras.tools`.
- Registration rejects fragment / `code=` redirect URIs; callback fails closed on an unverifiable code; uses the last `code`.
- Refresh re-checked; removed users' Google tokens deleted + revoked.
- Catch-all `on_request` (lists too), handshake excepted.
- Revoke only for a known identity, in the background. Trailing dots / case normalised.

### Needs validation (Luciano)
- Which of cheminneuf.community / chemin-neuf.org / wyd2027.org are Google Workspace domains? Any that isn't goes in `CN_ALLOWED_DOMAINS_WITHOUT_HD` (and loses the ghost-account protection).
- Confirm Claude's exact OAuth callback URL(s) for `WORKSPACE_MCP_ALLOWED_CLIENT_REDIRECT_URIS` (Phase 4).


## Phase 2b — Document Intelligence fallback (code only)

Spec: `docs/PLAN.md` §5.6 (+ as-built notes). No Azure resource yet: everything is tested against a fake client that mirrors the SDK signatures read from azure-ai-documentintelligence 1.0.2 / azure-core 1.41.0.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `heuristics.py` — scanned + garbled-table metrics (env thresholds) | done | |
| 2 | `quota.py` — per-user daily pages, reserve/settle, totals logged | done | in-memory; Valkey if multi-replica |
| 3 | `extract_di.py` — status, page-range parsing/cap, analyze with delete in `finally`, timeout, size cap | done | |
| 4 | `pages.py` — pypdfium2 rendering, long edge ≤ 1568 px | done | |
| 5 | Routing in `extract()`, multi-image results, tool params `pages`/`render_pages` | done | |
| 6 | Tests (`test_ocr.py`) incl. tool-level and missing-SDK | done | |
| 7 | Independent reviewer | done | 11 findings (3 high); 10 fixed with regression tests, #11 (no render time limit) mitigated by the lock + 5-page cap. New tests fail on pre-fix code except 1 intended baseline. |

### Phase 2b review fixes
- HIGH pdfium thread-safety → process-wide lock. HIGH timeout left results undeleted and closed the client under the SDK's poller → deferred delete via `add_done_callback`. HIGH retries could exceed the timeout and double-bill → `retry_read=0`, bounded total.
- TIFF quota/page-cap bypass; OCR re-billing on pagination (noted); mixed PDFs dropping text; GIF/WebP sent to DI; config errors surfacing as parse errors; quota across midnight; O(n²) page-spec parsing.
- Accepted: a hostile page can hold one render slot for a while (bounded memory, 5 pages, serialised).

### Needs validation (Luciano)
- OCR text cache: every `offset` page of an OCR result re-bills OCR. Option: short-lived (≤24 h) encrypted in-memory cache of the *extracted text* keyed by user + file + pages (PLAN §5.6 said "decide after the pilot"). Recommendation: decide after seeing real pilot usage.
- Create the Azure Document Intelligence resource (EU region, F0 for dev, S0 for the integration tests), put endpoint/key in Coolify secrets, set the budget alert (PLAN §8). Then run the §9 DI integration set and tune thresholds.
- Monthly DI budget → sets `CN_DI_DAILY_PAGES_PER_USER`.


## Phase 2 — Drive tool (`drive_read`)

Spec: `docs/PLAN.md` §5.3 (+ as-built notes). Verify: `uv run pytest -q` + `uv run ruff check .` + stdio tools/list + independent reviewer.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `cn_extras/office.py` — XLSX per sheet as CSV (openpyxl, read-only, sheet selection, hidden flag, typed cells), PPTX slides + speaker notes; zip-size guard, output cap | done | also used for Gmail/Drive uploaded .xlsx/.pptx; upstream fallback without openpyxl |
| 2 | `cn_extras/render.py` — shared result rendering (text/image/unsupported) | done | gmail_read_attachment refactored onto it |
| 3 | `cn_extras/drive_tools.py` — `drive_read`: Docs md→text, Sheets XLSX→CSV fallback, Slides PPTX→text fallback, Drawings PNG, folders/other native, uploaded files, shortcuts, shared drives, refusals | done | |
| 4 | Tests (`test_office.py`, `test_drive_tools.py`, fixtures) | done | 2564 passed / 2 skipped |
| 5 | Docs: PLAN as-built §5.3, FORK_CHANGES | done | |
| 6 | Independent reviewer | done | 7 findings, all fixed with regression tests; each new test fails on pre-fix code except 2 intended baselines. Sparse-sheet test hangs the old code. |

### Phase 2 review fixes
- HIGH: sparse XLSX (A1 + XFD1048576, 4.8 KB) → ~14 min CPU. Fixed: `reset_dimensions()` (0.16 s) + 5 M cell-visit budget (wide rows).
- Only allowlisted reasons are refusals; rate limits/permissions/auth propagate to upstream's handler.
- Per-part limit (upstream 25 MiB) on in-memory-parsed parts; package total 256 MB; worksheets streamed.
- Our byte cap on rich exports falls back to the smaller export.
- Lost `sheet` selection on CSV fallback is noted.
- Markdown image regexes: bounded, single-line, only data-URI references replaced, linear time.
- "sheet ignored" note uses the filename-normalised type.

## Needs validation
- (none)

## Carry-over notes
- **Unverified against live Google:** Docs `text/markdown` export support and its exact image syntax; real `exportSizeLimitExceeded` reason string; XLSX exports containing cached formula values (openpyxl `data_only=True` relies on them). Check in the Phase 5 pilot with real files; code falls back safely in each case.
- Deploy (Phase 4): Dockerfile must `uv sync --extra cn`, and `WORKSPACE_MCP_TOOLS=gmail,drive,cn`.
- DI fallback (`mode="ocr"`, page rendering with pypdfium2) is Phase 2b.

---

## Phase 1 — extraction + Gmail tools (done, `cn/phase-1`)

Verify after each item: `uv run pytest tests/cn_extras -q` + `uv run ruff check cn_extras tests/cn_extras`.
Final gate: full `uv run pytest -q` + `uv run ruff check .` + independent reviewer agent.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | `cn_extras/mime.py` — recursive MIME walker (attachmentId + inline `body.data`, rfc822, partId, disposition, signature-image flag) | done | |
| 2 | `cn_extras/output.py` — pagination (`offset`/`max_chars`), header, untrusted-content wrapper | done | |
| 3 | `cn_extras/extract_local.py` + `extract.py` — PDF/Office via upstream, CSV/TXT (UTF-8 → cp1252 fallback), HTML → text, images, unsupported/encrypted | done | `mode` param accepted; `ocr` → "not available until Phase 2b" |
| 4 | `cn_extras/images.py` — Pillow resize to ≤1568 px long edge, graceful fallback without Pillow | done | |
| 5 | `cn_extras/tools.py` — `gmail_list_attachments`, `gmail_read_attachment`, `whoami` | done | part_id is the stable key (attachment IDs rotate) |
| 6 | Upstream touch: `main.py` SERVICE_MODULES `"cn"`; `pyproject.toml` extra `cn` (Pillow) | done | log in FORK_CHANGES §3 |
| 7 | Fixtures + tests (`tests/cn_extras/`) | done | fixtures generated in code, no binary blobs |
| 8 | Full suite + ruff + reviewer agent | done | 2521 passed / 2 skipped; ruff clean; stdio tools/list shows exactly the 6 intended tools. Reviewer: 9 findings, all fixed with regression tests (23/28 fail on pre-fix code; the rest are baselines). |

## Needs validation (decisions for Luciano)
- ~~Listing omits Gmail `attachment_id`s, keyed on `part_id`~~ → **confirmed by Luciano** (23 Sept 2026).

## Review fixes (Phase 1 reviewer agent)
- Images: bytes/MIME mismatch for non-native Pillow formats (ICO/PPM/TGA/MPO) → always re-encode; pixel-bomb cap (40 MP) checked before decode; JPEG draft decode; no copy.
- Untrusted boundary: per-call nonce in both markers + neutralise look-alikes (case, full-width bracket, zero-width). No NFKC (would alter content).
- Parser crashes (email header IndexError/RecursionError, pypdf LimitReachedError) → catch-all in `extract()`; EML headers salvage raw values.
- HTML: `head`/`svg` no longer skip tags; `<body>` resets skipping.
- UTF-16 (BOM) text supported.
- Own too-large message; reasons, MIME types and notes single-lined with `clean_label`.
- Single-part message attachment → `part_id: root`; listing warns when the MIME walk hits its cap.
- Not done: raw `.eml` fixtures for MIME walking (PLAN §9). The Gmail API returns parsed JSON payloads, not raw MIME, so hand-built payload dicts test the real input shape.

## Carry-over notes
- Deploy (Phase 4): Dockerfile must `uv sync --extra cn`, and `WORKSPACE_MCP_TOOLS=gmail,drive,cn`.
- `get_drive_shareable_link` survives `--read-only`; added to the disable list (found by the stdio tools/list run).
- Upstream's PPTX extractor reads slides only, not speaker notes (relevant to PLAN §5.3, Phase 2).
- `tool_tiers.yaml` edit not needed: with `--tools` (no tier) all imported tools stay enabled (`core/tool_registry.py:166`).
- DI fallback (`mode="ocr"`, page rendering with pypdfium2) is Phase 2b.
