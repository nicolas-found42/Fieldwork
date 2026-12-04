# Connector authentication research

Researched 2026-12-04 for wiring per-connector credential links into **Connections** (`cloud_sources.py SETUP`, `public/app.js`). Evidence is from official provider documentation and provider-owned pages only; the hosted consoles' logged-in states were not observed. Each claim lists its primary locator.

## Observed results (tested or primary-doc verified)

### Google (Gmail, Calendar, Drive) — OAuth desktop client

- OAuth clients for native apps are created at the current Clients page, `https://console.developers.google.com/auth/clients` ("Go to Clients" link in [create-credentials](https://developers.google.com/workspace/guides/create-credentials) and [native-app](https://developers.google.com/identity/protocols/oauth2/native-app)). Application type **Desktop app** requires no additional registration: [Manage OAuth clients](https://support.google.com/cloud/answer/15549257).
- Enable-API deep links are what Google's quickstarts publish: Gmail `https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com` ([Gmail quickstart](https://developers.google.com/workspace/gmail/api/quickstart/python)), Calendar `https://console.cloud.google.com/flows/enableapi?apiid=calendar-json.googleapis.com` ([Calendar quickstart](https://developers.google.com/workspace/calendar/api/quickstart/python)), Drive `https://console.cloud.google.com/flows/enableapi?apiid=drive.googleapis.com` ([Drive quickstart](https://developers.google.com/workspace/drive/api/quickstart/python)).
- A consent screen is required for every OAuth app ([configure-oauth-consent](https://developers.google.com/workspace/guides/configure-oauth-consent)). For an External project in testing, the user adds themselves under **Audience** → Test users (`https://console.developers.google.com/auth/audience`).
- Verification is not required while the project stays in Testing ([restricted-scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)), but Fieldwork's scopes include restricted ones — `gmail.readonly`, `gmail.compose`, `drive.readonly` are Restricted; `calendar.readonly` is Sensitive ([scope categories](https://support.google.com/cloud/answer/13807380)) — so a production release would need verification plus a security assessment.
- Testing-mode authorizations **expire after 7 days, including the refresh token** ([publishing status](https://support.google.com/cloud/answer/15549945)). The unverified-app warning still appears for test projects ([unverified apps](https://support.google.com/cloud/answer/7454865)).
- Loopback redirect + PKCE S256 remains the documented native-app flow and loopback deprecation does not apply to Desktop clients ([loopback migration](https://developers.google.com/identity/protocols/oauth2/resources/loopback-migration), updated 2026-11-19).
- Single-user alternative: **Personal mode** at `https://console.cloud.google.com/auth/overview/personal` — one-step project + client, no verification, no unverified screen, no 7-day expiry; irreversible and limited to the creator's account ([personal mode](https://support.google.com/cloud/answer/15549945)).

### HubSpot — service keys (legacy private apps retired)

- **Legacy private app creation is disabled** — 2026-09-28 for accounts created on/after that date, 2026-10-26 for older accounts ([sunset changelog](https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset)). Existing legacy apps keep working; their token lives under Development → Legacy apps → Auth ([private apps overview](https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview)).
- The replacement is a **service key**, created under Settings → Integrations → Service keys (or Development → Keys → Service keys) by a super admin or a user with Developer tools access ([account service keys](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/account-service-keys), [service keys changelog](https://developers.hubspot.com/changelog/service-keys)). HubSpot publishes no stable deep URL for the settings page; unauthenticated probes of candidate URLs returned the app error page.
- Scopes used by Fieldwork's CRM calls: `crm.objects.contacts.read`, `crm.objects.companies.read`, `crm.objects.deals.read` ([scopes list](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/scopes)); notes/tasks read/write names `crm.objects.notes.*` / `crm.objects.tasks.*` appear in the API reference security schemes (e.g. [create note](https://developers.hubspot.com/docs/api-reference/latest/crm/activities/notes/create-note)).

### Notion — internal connections (my-integrations retired)

- `www.notion.so/my-integrations` now redirects to login/`app.notion.com/developers/connections` (browser-verified 2026-12-04). The current flow is the **Developer portal → Developer connections → New connection** at `https://app.notion.com/developers/connections` ([internal connections guide](https://developers.notion.com/guides/connections-and-tokens/internal-connections)); token is copied from the connection's Configuration tab.
- New connections start with zero page access: share pages via the portal's **Content access** or a page's **••• → Connections** menu; sharing a parent covers children (same guide). Capabilities needed: Read content, plus Insert content for publication ([capabilities](https://developers.notion.com/reference/capabilities)).
- Alternative: a **personal access token** at `https://www.notion.com/developers/tokens` acts as the creator with their existing page permissions ([personal access tokens](https://developers.notion.com/guides/connections-and-tokens/personal-access-tokens)).

### Asana — personal access token (unchanged)

- The current creation page is `https://app.asana.com/0/my-apps` ("developer console"), the exact URL linked by [personal-access-token](https://developers.asana.com/docs/personal-access-token), [authentication](https://developers.asana.com/docs/authentication), and [quick start](https://developers.asana.com/docs/quick-start). `app.developer.asana.com/console` returned a TLS error — treat as stale.
- A PAT carries the creator's own permissions in the web product; no scopes are configured ([authentication](https://developers.asana.com/docs/authentication)).

### Slack — app install + OAuth token

- All three methods Fieldwork calls (`conversations.list`, `conversations.history`, `conversations.replies`) accept **both** bot (`xoxb-`) and user (`xoxp-`) tokens ([list](https://docs.slack.dev/reference/methods/conversations.list/), [history](https://docs.slack.dev/reference/methods/conversations.history/), [replies](https://docs.slack.dev/reference/methods/conversations.replies/)).
- The decisive difference is membership: a bot token only reads conversations the app was invited to; a user token reads all public conversations plus private ones the user is a member of, and is the only token type that can read public channels the user is not in (usage-info tables on the history/replies pages).
- Required scopes: `channels:read`, `groups:read`, `im:read`, `mpim:read` for listing; `channels:history`, `groups:history`, `im:history`, `mpim:history` for history and replies ([scope pages](https://docs.slack.dev/reference/scopes/channels.history) et al.). Conversations-connect and admin scopes are not needed ([conversations.connect.read](https://docs.slack.dev/reference/scopes/conversations.connect.read) covers Slack Connect invite management only).
- App creation deep link: `https://api.slack.com/apps?new_app=1` ([quickstart](https://docs.slack.dev/app-management/quickstart-app-settings/#creating)); token copied from OAuth & Permissions → OAuth Tokens after install ([obtaining a token](https://docs.slack.dev/apis/web-api/using-web-api-with-postman/#obtaining-a-token)).

### Fireflies.ai — API key

- Key flow per official docs: log in → **Integrations** → **Fireflies API** → copy key ([quickstart](https://docs.fireflies.ai/getting-started/quickstart#obtaining-authentication-credentials), [authorization](https://docs.fireflies.ai/fundamentals/authorization#acquiring-a-token)). Deep link: `https://app.fireflies.ai/integrations/custom/fireflies`. A secondary doc path says **Settings → Developer settings** ([MCP configuration](https://docs.fireflies.ai/getting-started/mcp-configuration)) — keep as fallback wording.
- No plan gate for API access: Free works with 30 req/min and 500 req/day ([limits](https://docs.fireflies.ai/fundamentals/limits)). Auth is `Authorization: Bearer <key>` on `https://api.fireflies.ai/graphql` ([concepts](https://docs.fireflies.ai/fundamentals/concepts)).

### Taming the Dragon — MCP token

- The app exposes an MCP server at `https://taming-the-dragon.web.app/mcp` with bearer auth and `dragon.read` / `dragon.write` scopes, verified through its OAuth-protected-resource metadata ([resource metadata](https://taming-the-dragon.web.app/.well-known/oauth-protected-resource/mcp)).
- Token creation lives in **Account → Connections → MCP connections → Manage**: choose "Connection permissions" (Read only → `dgnr_` token; Read and write → `dgn_` token), then Create connection; the token is shown once. Verified from the site's shipped `mcp.js`; the in-app UI itself requires sign-in, so the exact rendered labels were not clicked through.
- The site's [guide](https://taming-the-dragon.web.app/guide.html) documents a different path (the Claude OAuth custom connector) — not the flow Fieldwork uses.
- No primary source documents a self-hosted Dragon MCP deployment; the custom `base_url` field in Fieldwork remains a local capability, not a verified server feature.

## Transferable method

Per-provider credential pages change often; the app's `SETUP` table in `cloud_sources.py` keeps the hint plus labeled links per connector so a stale console URL is a one-entry fix. `setup_url` (legacy single link) is kept in sync with the first-listed credential page.

## Untested leads and scoped negatives

- HubSpot service-key semantics with Fieldwork's `/crm/v3` calls were not exercised live (credential required). The latest docs show versioned `/crm/objects/2026-09/...` paths; Fieldwork uses `/crm/v3/...`, whose continued acceptance is unverified.
- The Fireflies in-app page labels were verified from docs, not from a live logged-in session.
- Dragon token creation was verified from shipped site code, not a signed-in session; whether the hosted deployment currently enables MCP connections is unknown until someone signs in.
- Google console redirect equivalence between `console.developers.google.com/auth/clients` and `console.cloud.google.com/apis/credentials` was not verified.
