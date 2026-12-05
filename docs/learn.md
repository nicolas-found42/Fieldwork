# Learn Fieldwork

A customer asks for a recap after your laptop loses its connection. You still need the latest account facts, the wording you agreed on, and a place to check the draft before sending it. Fieldwork brings that work together. You can prepare and review drafts with local evidence, then decide what leaves the device when you reconnect.

## Workspace

Open **Home** to enter your workspace. **Sales & Market** is where you work on an account. Vault, Connections, Review queue, and Activity are available from every tab. The vault contains records for the whole workspace. After visiting a shared tool, use the navigation to return to your sales session or the saved workflow record you had open.

Your workspace holds the records and settings you use in Fieldwork. The laptop app keeps its vault and workspace data on the computer running it. Administrators can enroll a separate [managed workspace](managed-pilot.md). See [workspace launch and storage](reference.md#app) for the available locations.

Open **Decisions** to save a proposal or record an approval without selecting an account. Link the approval and any prerequisites to the notes that support them. Each saved revision keeps its own evidence. If a source changes, inspect it in Vault before choosing **Capture the current versions of linked sources**. **Prepare decision brief** adds a draft to the [Review queue](#review-queue).

Open **Today** to check upcoming meetings, due or blocked tasks, and recent requests from the records available locally. Expand an item to see why it appears, inspect its sources, and compare conflicting dates or owners. **Source coverage** shows which connectors have synced and which are still catching up.

Open **Meetings** from **Workflows** to prepare for a scheduled event. Select the records you want to use and save the meeting. When a transcript is available, verify the match and inspect the excerpts before preparing a recap, a [Gmail draft](reference.md#connector-gmail), or tasks. These drafts go through the [Review queue](#review-queue).

Open **Projects** from **Workflows** to choose a [tracked project](reference.md#connector-asana) and save related conversations, transcripts, and plans. Expand a blocked item to check its dependency, owner, and latest source observations. Compare tracker and plan dates before preparing a weekly update in the [Review queue](#review-queue). Each update saves a tracker snapshot for the next comparison.

Open **Knowledge** to find internal guidance in the vault. Inspect the excerpts and their dates before identifying a document as governing policy. When guidance exists only in conversations, prepare a handbook draft for the [Review queue](#review-queue).

Open **Practice** from **Workflows** to choose local documents and review a question and its criteria. Type an answer or correct the transcript from optional local dictation before choosing **Evaluate answer**. Inspect the passage for each finding and retry a weak criterion. A changed question, material, or set of criteria starts a separate comparison.

Open **Data Lab** to check one or two local CSV files. Use **Read inputs** to verify the delimiter and column names, then try an operation such as `sum Amount by Vendor`. Expand a result’s source rows to see how it was calculated. Save the analysis before downloading the CSV results and their transformation record.

Open **Paperwork** from **Workflows** to create a reimbursement packet. Attach receipts, compare proposed values with their excerpts, and supply missing dates and purposes. Check any potential duplicates and the separate currency totals. Save a draft or mark the packet reviewed before downloading its form, field record, and original attachments in one ZIP.

Open **Travel** from **Workflows** to save a trip and attach cached or uploaded confirmations, or add flights and hotels manually. Check departure and arrival dates and their local zones separately. Review original values beside your corrections, then prepare an offline pack with the itinerary, arrival brief, and available documents. The freshness indicator reports checks against local copies.

Open **Studio** from **Workflows** to write fiction, scripts, or game narrative. Save branches and choose one per scene for export. Approve story references as canon before using them in continuity review. Optional dictation and the installed local writer use the open branch and its selected references.

Open **Journal** from **Workflows** to write privately and choose records from a day or week. Include individual timeline items and accept evidence-based themes only when they fit your reflection. Refreshing the local timeline preserves your prose. Review an export with or without the selected evidence, or explicitly allow the saved reflection text to be selected in Chat.

Open **Chat** from **Workflows** to name a conversation and select local records. Each answer preserves its evidence packet and shows what came from the sources. Refresh the packet explicitly and pin only user statements you want to carry into later turns. Optional local suggestions appear separately, and you can review a transcript for download.

Open **Ideas** from **Workflows** to save a question or observation and attach relevant records. Confirm the connections you see, then compare starter concepts, local model proposals, or your own alternatives. Each concept keeps its original motivating evidence. Choose one for local export or prepare an evidence-backed brief in the [Review queue](#review-queue).

Open **Collaborators** from **Workflows** to find people through attributed contributions in the local Vault. Inspect the difference between a document byline, ownership, a task assignment, a transcript statement, and a scheduled invitation. Save a profile from the evidence you choose, and review identity matches explicitly before merging or splitting profiles.

Open **Experiments** to write down a trial plan before recording observations. Record and confirm each measurement, then choose which saved plan to compare it against. Review the result and its limitations before downloading the assessment.

## Vault

When you need to confirm what a buyer said, open **Vault**. The vault holds your source records and the notes you save during work. On the laptop it is a folder of linked Markdown notes that you can also open in a Markdown editor such as Obsidian. Imported notes retain their source IDs, which identify the original record.

For example, search for the name of an evaluation to find a meeting transcript and the email that updated its date. The locally available notes remain searchable during a connection loss. [Add records to the vault](guides.md#connect-your-sources)

## Session

When you are working on one account, a session keeps its requests, answers, and notes together. Select the account in **Sales & Market** and choose **Start session**. A session can include several requests. You can continue using the notebook while Fieldwork works on earlier requests.

For example, record a decision with [**Save as note**](reference.md#session-note), then use **Run request** to ask what the team committed to or request a customer follow-up. The account’s [vault](#vault) supplies the available evidence. [Work on an account offline](guides.md#work-on-an-account-offline)

## Draft

When you request an email, brief, deck, or another deliverable, Fieldwork creates a draft for review. A draft is editable copy with source citations and an output type. It may have a download format and a delivery destination. A single request can produce more than one draft.

For example, ask for a [partner brief](reference.md#output-partner-brief) and a [list of confirmed follow-ups](reference.md#output-task) in the same [session](#session). Each output gets its own draft. See the supported formats and destinations. [Downloads](reference.md#downloads) · [Destinations](reference.md#destinations)

## Review queue

The **Review queue** gives you a place to check drafts before approval. **Ready** means a draft is available for you to review. Open a numbered citation to check the source. Compare the draft’s names, dates, scope, and commitments with the evidence. You can edit the copy, request a revision, or reject it.

For example, if a draft says someone agreed to a date, check the conversation before approving. **Rate the first draft** records your assessment of the context the app found and the claims it supported. Independent reviews also record omissions in ready drafts. [Review a draft after reconnecting](guides.md#review-a-draft-after-reconnecting) · [Offline acceptance evidence](workspace-review/offline-acceptance.md)

## Delivery

Once you approve a draft, Fieldwork records the decision and prepares the selected delivery. **Activity** shows its status and the provider receipt when one is available. Delivery through a real provider depends on its connection and permissions.

For example, approving a follow-up uses [Gmail drafts](reference.md#output-email) by default. Check **Activity** to see when [Gmail](reference.md#connector-gmail) reports that the draft was created. [Review and resume delivery](guides.md#review-a-draft-after-reconnecting) · [Delivery destinations](reference.md#destinations)
