# Connect account sources

These steps apply to the [laptop workspace](learn.md#workspace). To try the workflow with fictional records, use the [browser demo](quick-starts.md#browser-demo).

Open **Connections** in the laptop workspace. Select a provider and save its configuration. Saved providers without a credential stay ready for setup. Add credentials when you have access to the provider. Fieldwork stores connector credentials in macOS Keychain, scoped to this workspace. An account replacement gives new data a new identity and temporarily hides the previous account’s cached records.

To import sources only, leave **Create approved items in …** unchecked and grant read access at the provider. Network sync runs when the laptop is online and enabled. You can work from your [vault](learn.md#vault) and sync local folders offline. Use the [review queue](learn.md#review-queue) to check drafts before [delivery](learn.md#delivery).

## Google accounts

1. In Google Cloud, enable the Gmail, Calendar, and Drive APIs you want to use. Configure the OAuth consent screen. For a project in testing, add the account as a test user.
2. Create an OAuth client of type **Desktop app**. In each Google source in Fieldwork, enter that client’s ID and secret, then save.
3. Select **Authorize** and finish Google consent. Each Google source has an independent grant, so a calendar-only account can stay read-only.
4. For Gmail drafts or Drive exports, enable **Create approved items in Gmail** or **Create approved items in Google Drive** before authorizing. Fieldwork requests Gmail’s compose scope for drafts. Google bundles draft creation and sending in this scope. Fieldwork creates drafts by default. To send on approval, enable **Grant permission to send approved email** in the Gmail connection, authorize the send grant, and turn on **Send email on approval** in **Settings**. To narrow scopes after changing write preferences, disconnect and authorize again.

[Google desktop OAuth, loopback and PKCE](https://developers.google.com/identity/protocols/oauth2/native-app) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

## Other accounts

| Source | Set up on the provider | Optional settings in Fieldwork |
| --- | --- | --- |
| HubSpot | Create a private or app access token with read permissions for contacts, companies, deals and notes. Grant task or notes write access if you will publish there. | Set the portal ID to generate clickable CRM record links. |
| Notion | Create an internal integration. Grant it read access and share the source pages with that integration. Grant insert capability for publication. | Enter the parent page ID for approved pages. Share the parent with the integration. |
| Asana | Create a personal access token or use an app access token authorized for the workspace and projects. Use an account that can read the selected projects. | Enter project IDs to limit reading, or enter a workspace ID to limit discovery. Set a destination project ID for task placement. |
| Slack | Install a Slack app with the read and history scopes of the conversation types you want to sync. Use a user token for public or private channel thread replies. | Enter channel IDs to limit sync. Leaving the field blank discovers conversations visible to the token. |
| Meeting transcripts | Copy a Fireflies API token from its integrations settings. Its plan and account sharing determine which meeting transcripts it can read. | For exported transcript files such as VTT and SRT, add their directory in **Local folders**. |
| Taming the Dragon | Create a token under **Account > Connections**. Choose read only for sync or read and write for approved task delivery. | Set a destination category, a custom HTTPS MCP endpoint, or a Dragon export file for older records. |
| Local folders | Choose absolute directory paths. Include plans, exported transcripts, and other local business records. | Watched files remain in place and sync offline. PDFs retain page numbers. Poppler reads text and Tesseract performs English OCR locally. Files over 32 MiB and extraction failures appear in the source status. The active workspace directory is excluded. |

[HubSpot private apps](https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview) · [Notion authorization and sharing](https://developers.notion.com/docs/authorization) · [Asana personal access tokens](https://developers.asana.com/docs/personal-access-token) · [Slack history](https://docs.slack.dev/reference/methods/conversations.history/) · [Slack thread access](https://docs.slack.dev/reference/methods/conversations.replies/) · [Fireflies API authentication](https://docs.fireflies.ai/fundamentals/authorization) · [Taming the Dragon](https://taming-the-dragon.web.app/)

## How your sources refresh

- Gmail resumes mailbox imports and history updates from a saved page. It advances the saved history ID after reading the final page of changes and re-enumerates the mailbox if the previous history ID expires. Draft, spam, trash, and known automated messages stay out of the vault. [Gmail sync](https://developers.google.com/workspace/gmail/api/guides/sync) · [Gmail history pages](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list)
- Google Calendar keeps a sync token per accessible calendar and saves its place between event pages. If a token expires, Fieldwork refreshes the inventory and removes records absent from the completed refresh. [Calendar sync](https://developers.google.com/workspace/calendar/api/guides/sync)
- Google Drive saves its place after each inventory or changes page for the authenticated user’s Drive and each accessible shared drive. It imports Docs, all tabs of Sheets, Slides and speaker notes, Office documents, and supported plain text. Provider export or download limits can leave an item with metadata only. [Drive changes](https://developers.google.com/workspace/drive/api/guides/manage-changes) · [Google export MIME types](https://developers.google.com/workspace/drive/api/guides/ref-export-formats)
- HubSpot polls modified records with overlap for search indexing delays. It periodically reconciles archived records and association changes with a full inventory. [HubSpot CRM search](https://developers.hubspot.com/docs/api-reference/latest/crm/search-the-crm)
- Notion uses visible page revisions and fetches changed blocks. Asana uses task revisions in the selected projects and accessible assigned tasks. Asana coverage follows the projects and task grants of the token. [Notion search](https://developers.notion.com/reference/post-search) · [Notion block children](https://developers.notion.com/reference/get-block-children) · [Asana tasks](https://developers.asana.com/reference/gettasks)
- Slack rotates through connected channels, overlaps recent messages during a delta, and periodically reconciles older edits, replies and removals. Slack applies limits per token and app. Fireflies polls recent meeting dates and periodically reconciles older transcript changes. [Slack conversations list](https://docs.slack.dev/reference/methods/conversations.list/) · [Fireflies transcripts](https://docs.fireflies.ai/graphql-api/query/transcripts)
- Dragon's `tasks_list` and `projects_list` scan at most the 500 newest records by creation time and return at most 50 per request. Filters run after that scan. Fieldwork queries the available filter groups and checks records it already knows by ID. A filtered response can report `truncated: false` while older records remain outside the scan.

When a supported provider has another page available, **Connections** shows its import progress. You can draft with cached records while it catches up. Approval waits for pending import pages, since a new reply can affect a draft even if its provider supplied none of the original context. A failed sync on a cited source also needs attention before approval. Temporary provider failures keep the last successful cursor and cached notes. Fieldwork saves the retry time and honors the provider’s `Retry-After` header when present, so a restart or manual sync preserves that window.

## Download older Dragon records

1. In your signed-in Dragon workspace, open **Account > Data** and select **Export** beside **Download tasks and projects**. Save the JSON file.
2. In Fieldwork, open the saved Taming the Dragon connection. Enter the absolute path under **Dragon export file** and confirm that you exported it from the same Dragon workspace. The export contains task and project IDs and omits the workspace identity. Your confirmation binds it to this connection. Fieldwork accepts files up to 32 MiB.
3. Save setup. Fieldwork loads tasks and projects locally, including while offline. Reconfirm the file when you replace its contents or change the Dragon connection.

Fieldwork keeps a single vault record per Dragon task or project in the connection. Current MCP reads supersede overlapping historical records. An explicit record-level deletion from Dragon takes precedence over an older export. Omission from a snapshot or bounded list leaves an existing vault record in place. On reconnect, Fieldwork checks newly imported IDs in batches through the scoped connection. Checks that confirm a record is absent remove its cached copy. Clear the file path to stop using that export for future imports.

Automatic history sync requires the Dragon service owner to expose pagination through `dragon.read`. The list tools need to accept a continuation cursor and return the next cursor until the authenticated workspace's results are exhausted. A stable ordering with a unique tie-breaker lets Fieldwork resume a scan without losing records with the same timestamp.
