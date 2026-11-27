# Deploying cn-workspace-mcp (Phase 4)

Checklist from zero to the first working connection. **[You]** = needs your
accounts (Google Cloud, Coolify, DNS, Claude Team). **[Done]** = prepared in the repo.

Image: `Dockerfile.cn` (fixed production settings baked in). Per-deployment
values and secrets: `deploy/coolify.env.example`.

---

## 0. Decisions (settled 2026-09-23)

| Question | Decision |
|---|---|
| Single Workspace tenant? | **No → External**, In production. 100-user **lifetime** cap: keep the pilot small, don't let strangers try it. |
| Workspace domains | cheminneuf.community, wyd2027.org (you're admin), chemin-neuf.org (Workspace, **not** your admin). All on Workspace → `CN_ALLOWED_DOMAINS_WITHOUT_HD` stays empty. |
| gmail.com | **Specific addresses only**, listed in `CN_ALLOWED_EMAILS`. |
| Hostname | `gws.mcp.cheminneuf.community` (DNS record to the Coolify server). |
| Claude callback | `https://claude.ai/api/mcp/auth_callback` (hosted Claude), plus Claude Code loopback `http://localhost:*/callback`, `http://127.0.0.1:*/callback`. Source: claude.com/docs/connectors/building/authentication. Already in `deploy/coolify.env.example`, verified against FastMCP's matcher. |
| Privacy page | **`https://gws.mcp.cheminneuf.community/privacy`**, served by the connector itself (`cn_extras/static/privacy/`, CCN charte, FR/EN). It supplements the CCN general policy (linked), discloses Anthropic/Azure as recipients and the Google *Limited Use* statement. Contact: Secrétariat général – Protection des données. |

Facts from Claude's docs that matter here:
- On Team, **only an Owner (or Primary Owner)** can add the connector (*Organization settings → Connectors*). Members then click *Connect* individually.
- Claude reaches the server from **Anthropic's published IP ranges**. The server must be public (or those ranges allowlisted in any firewall/WAF). The same applies to `/.well-known/` discovery.
- Leave "Advanced settings → OAuth Client ID/Secret" **empty** in Claude: this server uses Dynamic Client Registration / CIMD, and Google's client ID stays server-side.

## 1. Google Cloud project [You]

Google Cloud console → **Google Auth Platform**:

1. Create the project `cn-workspace-mcp` (under the organisation if you have one).
2. **APIs & Services → Library**: enable **Gmail API** and **Google Drive API**.
3. **Branding**:
   - app name "Chemin Neuf – Claude connector";
   - support email; **no logo** (a logo requires Google's brand verification, which this unverified app avoids);
   - privacy policy URL: `https://gws.mcp.cheminneuf.community/privacy` (live as soon as the app is deployed);
   - authorised domain `cheminneuf.community`.
4. **Audience**: **External**, then click **Publish app** → *In production* (never leave it in Testing: 7-day tokens).
5. **Data access** → add exactly these 5 scopes:
   `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`,
   `.../auth/gmail.readonly`, `.../auth/drive.readonly`.
6. **Clients** → *Create client* → type **Web application**.
   Authorised redirect URI: `https://gws.mcp.cheminneuf.community/oauth2callback`.
   Copy the client ID and secret.

## 2. Secrets [You]

```bash
openssl rand -base64 48   # → FASTMCP_SERVER_AUTH_GOOGLE_JWT_SIGNING_KEY
```

Keep it in Coolify only. **Rotating it signs everyone out** (it also derives the session-store encryption key).

## 3. Coolify application [You]

1. **New resource** → Public/Private repository → `lucouto/cn-workspace-mcp`.
   Branch: `cn/main` (the fork's integration branch, already on GitHub).
2. **Build pack**: Dockerfile. **Dockerfile location**: `/Dockerfile.cn`.
3. **Ports exposed**: `8000`. **Domain**: `https://gws.mcp.cheminneuf.community` (Traefik issues the certificate).
4. **Persistent storage**: a volume mounted at **`/data`**. Without it, every redeploy signs everyone out.
5. **Environment variables**: copy `deploy/coolify.env.example`, fill the values, and mark the `SECRET` lines as secret.
6. Health check: the image has one (`/health`); leave Coolify's default or point it at `/health`.
7. Optional hardening: read-only root filesystem plus a tmpfs at `/tmp` (tested: works).
8. **Deploy.**

## 4. Smoke tests after deploy [You or me, no Google login needed]

```bash
H=https://gws.mcp.cheminneuf.community
curl -fsS $H/health                                           # 200
curl -s $H/.well-known/oauth-authorization-server | jq .scopes_supported   # exactly the 5 scopes
curl -s -o /dev/null -w '%{http_code}\n' -X POST $H/mcp -d '{}'            # 401
curl -s -X POST $H/register -H 'content-type: application/json' \
  -d '{"client_name":"x","redirect_uris":["https://evil.example/cb"],"token_endpoint_auth_method":"none"}'
# → rejected (not a Claude callback)
```

In the Coolify logs, check for:
`[allowlist] Active: 3 domain(s)… enforce=True` and `FileTreeStore … directory=/data/oauth-proxy`.

## 5. First connection [You]

1. A Team **Owner**: Claude → **Organization settings → Connectors → Add custom connector**. URL: `https://gws.mcp.cheminneuf.community/mcp`. Leave Advanced settings empty. Members then find it under their connectors.
2. **Connect** → Google sign-in with your CCN account.
   - External app: "Google hasn't verified this app" → *Advanced* → *Go to …*.
   - Accept the 5 scopes.
3. In a chat, ask Claude to call **whoami**. You should see your address and the 5 scopes.

## 5a. Guide for other admins

**https://gws.mcp.cheminneuf.community/admin** (FR/EN): for Claude Team Owners (add the connector: Organization settings → Connectors → Add → Custom → Web; Advanced settings empty; don't use Enterprise-managed auth) and Google Workspace admins (approve the client ID with *Specific* access), plus onboarding, the 100-user lifetime cap, access management, troubleshooting and who does what. Source: `cn_extras/static/admin/index.html`.

## 5b. Onboarding other Team members

Send them **https://gws.mcp.cheminneuf.community/guide** (FR/EN, CCN charte): connect step by step (incl. the Google "unverified app" screen and ticking every permission box), a whoami test, examples, troubleshooting, disconnecting. Source: `cn_extras/static/guide/index.html`. It assumes the connector is named **"GWS mcp"** in Organization settings and that the consent-screen app name is **cheminneuf.community**: update the page if either changes. Styles are shared with `/privacy` in `/privacy/ccn-page.css` (cached a day: bump `?v=` in both pages when it changes).

## 5c. Claude Code

Claude Code relays only one of the two organisation connectors (`/mcp` lists it as `claude.ai GWS mcp – …`), and a hand-added server at the same host and path hides it, query string or not (both observed 2026-11-04). So in Claude Code add **both** accounts by hand, once, and ignore the relayed one:

```bash
claude mcp add --transport http --scope user gws-1 "https://gws.mcp.cheminneuf.community/mcp"
claude mcp login gws-1          # first Google account in the browser
claude mcp add --transport http --scope user gws-2 "https://gws.mcp.cheminneuf.community/mcp?account=2"
claude mcp login gws-2          # the OTHER Google account
claude mcp logout gws-1         # later: sign out of one only
```

`whoami` on each shows `Connector slot: default (/mcp)` / `account=2` and the address. With a single Google account the relayed connector is enough; add nothing.

Facts (code.claude.com/docs/en/mcp, 2026-10-29): Claude Code treats a different query string as a distinct server; its OAuth callback is `http://localhost:<random port>/callback` (allowed in `WORKSPACE_MCP_ALLOWED_CLIENT_REDIRECT_URIS`; `--callback-port` pins the port); a user-added server at the same host and path hides the relayed connector even when their query strings differ (seen 2026-11-04: adding `gws-1` on `/mcp` removed the relayed `?account=2` connector from `claude mcp list`), hence "add both by hand". Under OAuth 2.1 no tool asks for `user_google_email` (the server fills it from the sign-in); if a client shows that parameter, it is talking to a dev/stdio server. `whoami` prints `Connector slot: account=2` so Claude can tell the two servers apart. The server accepts any `?account=N` (FastMCP strips the query when matching the OAuth `resource`). Fallback if Claude Code ever refuses the query URL: a second Coolify app of the same image on `gws2.mcp.cheminneuf.community` (own `/data`, own redirect URI on the Google client).

## 6. Acceptance tests (PLAN §9) [You, 30 min]

| # | Test | Expected |
|---|---|---|
| 1 | `whoami` | your address, 5 scopes |
| 2 | "List the attachments of <an e-mail with a PDF>" | part_ids, types, sizes |
| 3 | Read that PDF | text with page markers, `untrusted` marker |
| 4 | Read a Google Doc | Markdown |
| 5 | Read a Google Sheet with ≥ 2 tabs | every sheet as CSV under `=== Sheet N ===` |
| 6 | Read a Google Slides deck with speaker notes | slide text + `Speaker notes:` |
| 7 | A PDF in a shared drive | readable |
| 8 | Redeploy/restart the app in Coolify, then call `whoami` | still connected |
| 9 | Connect with a gmail.com account not in `CN_ALLOWED_EMAILS` | browser shows "Access not allowed" |
| 10 | Two people connected at the same time, each runs `whoami` + a search | each sees only their own data |
| 11 | `docker exec <container> /app/.venv/bin/python -m cn_extras.admin list` | lists the connected addresses |
| 12 | "Read <an HTML e-mail>" (`gmail_read_message`) | headers + body with line breaks, attachments with part_ids, `[E-mail content <nonce> — untrusted …]` markers |
| 13 | "Read the whole conversation" (`gmail_read_thread`), then `include_bodies=false` | every message, oldest first; `truncated: true` + `next_offset` on a long thread |
| 14 | `gmail_list_drafts` → `gmail_read_draft`; `gmail_list_labels with_counts=true`; `gmail_list_filters` | drafts listed and readable; label counts; filters with label names |
| 15 | "Give me a download link for <attachment>" (`gmail_download_attachment`) → `curl -fSL -o …` | file saved, `shasum -a 256` matches the reported hash; second `curl` → 404; after 10 min → 404 |
| 16 | `drive_download` of a Google Sheet | a valid `.xlsx`; Coolify access log shows `/download/<redacted>` |

Also collect for the Phase 5 pilot: whether Docs Markdown export and the XLSX export of formulas behave as expected. (Code falls back safely either way.)

## 7. Per-domain admin approval [You]

Users of a domain whose admin restricts third-party apps see `Error 400: admin_policy_enforced`.

| Domain | Who | Action |
|---|---|---|
| cheminneuf.community | you | Admin console → Security → API controls → App access control → Configure new app → search the client ID → **Specific** (gmail.readonly, drive.readonly) |
| wyd2027.org | you | same |
| chemin-neuf.org | its admin (to identify) | send `docs/admin-request-note.md` with the client ID |

Test with one account per domain **before** announcing to the Team.

## 8. Operations

- **Who is connected:** `docker exec <c> /app/.venv/bin/python -m cn_extras.admin list`
- **Who uses it:** `docker exec <c> /app/.venv/bin/python -m cn_extras.admin usage [--days 30]` → per address: tool calls, errors, OCR pages, active days, last day seen, calls per tool. Stored in `/data/usage/usage.json` (counts only, no file names or content), kept `CN_USAGE_RETENTION_DAYS` (default 90) days; `purge` deletes a person's counts too. From the laptop: `ssh coolify-vm`, container name via `sudo docker ps --filter name=0yyaz9fot838pqbnensz9dbo`.
- **Remove someone:** remove them from `CN_ALLOWED_*` → cut off on their next request; their refresh is refused and purged. For immediate deletion of their stored tokens: `... cn_extras.admin purge someone@domain` (add `--dry-run` first).
- **Store sanity after changing secrets:** `... cn_extras.admin check`, which fails if the signing key no longer matches the stored sessions.
- **Second Google account per person:** a second org connector `GWS mcp – 2nd account` (the first is `GWS mcp – 1st account` → `/mcp`) → `https://gws.mcp.cheminneuf.community/mcp?account=2` (Claude refuses a duplicate URL; the server ignores the query). Each connector holds its own sign-in; verified 2026-09-24 with whoami on chemin-neuf.org and cheminneuf.community. Documented in /guide and /admin §1a.
- **Users disconnect themselves:** Claude connector settings, plus https://myaccount.google.com/permissions.
- **Download links** (`gmail_download_attachment`, `drive_download`): bytes are parked in the server's memory only, single use, `CN_DOWNLOAD_TTL_S` (600 s). Caps: per file `WORKSPACE_MCP_MAX_FILE_BYTES`, total `CN_DOWNLOAD_MAX_TOTAL_BYTES` (100 MB), `CN_DOWNLOAD_MAX_PENDING_PER_USER` (5), and one user may hold at most a quarter of the total (never less than one max-size file). The store is per process: keep **one replica** (links would 404 on another), and a restart drops pending links (the user reruns the tool). The access log shows `/download/<redacted>`.
- **Rollback:** redeploy the previous commit in Coolify; sessions survive (volume).
- **Upstream updates:** rebase on a new upstream tag, then `uv lock`, run the tests, redeploy. Check the "Private FastMCP internals" list in FORK_CHANGES.md.
- **OCR (scanned PDFs):** dedicated Azure Document Intelligence resource `cn-workspace-mcp-di` (RG `CCN-AI`, **France Central**, S0, pay per page). `~/Projets_apps_github/mcp_google/set-coolify-di.sh` reads the key from Azure and sets `CN_DI_ENABLED=true`, `CN_DI_ENDPOINT`, `CN_DI_KEY` in Coolify; then redeploy. Keep the resource in an EU region: the privacy page says "EU region". Rotate the key: `az cognitiveservices account keys regenerate -n cn-workspace-mcp-di -g CCN-AI --key-name key1`, rerun the script, redeploy.

## 9. Private drafts app (`gws-drafts`, PLAN §5.8)

A second Coolify app from the same repo and branch, for Luciano's own accounts only. Same image; the only difference is `CN_GMAIL_DRAFTS=true` (adds `gmail.compose` and `gmail_create_draft`; never sends). The shared app is untouched.

1. **DNS:** Azure DNS zone `cheminneuf.community` (RG `nextcloud`): A `gws-drafts.mcp` → same IP as `gws.mcp`, TTL 300.
2. **Google Cloud** (same project, **new OAuth client**):
   - **Data access** → add `.../auth/gmail.compose` (6th scope; the shared app keeps requesting only its 5).
   - **Clients** → *Create client* → Web application "cn-workspace-mcp drafts", redirect URI `https://gws-drafts.mcp.cheminneuf.community/oauth2callback`. Download its JSON. A separate client matters: Google revokes per client, so a refused sign-in or an `admin purge` on the drafts app (both revoke the grant) can never sign the same account out of the shared app.
3. **Coolify:** new application, same settings as §3 (repo, branch `cn/main`, `/Dockerfile.cn`, port 8000, health `/health`, memory 1g), domain `https://gws-drafts.mcp.cheminneuf.community`, **its own `/data` volume**. Environment: `deploy/coolify-drafts.env.example`.
4. **Secrets:** a **new** signing key for this app (never reuse the shared app's) and the new client's secret: `APP_UUID=<new uuid> ENV_FILE=~/Projets_apps_github/mcp_google/coolify-cn-workspace-mcp-drafts.env ~/Projets_apps_github/mcp_google/set-coolify-secrets.sh <new client JSON>` (it refuses a JSON whose client ID differs from the env file's).
5. **Workspace admin:** where a domain restricts third-party apps to *Specific* scopes, `gmail.compose` must be granted too, or sign-in fails with `admin_policy_enforced`.
6. **Smoke:** `/health` 200, `/mcp` 401, `/.well-known/oauth-protected-resource/mcp` lists 6 scopes including `gmail.compose`; the shared app still lists 5.
7. **Claude Code:** one server per account, all on the drafts host (Claude Code ignores the query when matching, so add them by hand, §5c):
   `claude mcp add --transport http gws-d1 https://gws-drafts.mcp.cheminneuf.community/mcp`, `gws-d2 …/mcp?account=2`, `gws-d3 …/mcp?account=3`, then `claude mcp login <name>` for each and check `whoami`.
8. **Acceptance:** `whoami` shows `gmail.compose`; a new draft and a reply draft appear in Gmail → Drafts with the right recipients, subject and thread; nothing is sent (Sent folder unchanged).
