# Private golden evaluation

Fieldwork can replay past sales requests against historical source snapshots or the evidence saved with an approved job. Use the seller's final emails, briefs, decks, and other approved work as references. Keep those examples, source snapshots, and evaluation files on the encrypted workspace. Run a new cohort when a model, prompt, or drafting loop changes.

## Capture approved workspace jobs

Open the encrypted workspace and use **Save review set** from the evaluation panel. For a command-line capture, pass the mounted workspace directory that contains `desk.sqlite3` and `vault/`.

```sh
python3 -m golden_eval capture --workspace "$gtm_workspace"
```

Each capture creates a new owner-only `review-set-v1-*.json` under `vault/_system/evaluations/`. The capture returns the filename, the number of saved and skipped cases, and a checksum. Cases preserve the original request, the selected deliverable and recipient, the approved body including the seller's edits, and the bounded evidence the draft actually used. Older approvals can be skipped when the original source pack, approval record, recipient, or account scope is missing. The capture reads the approved jobs from the workspace without fetching current source data.

Use the saved file as `cohort.json` in the replay commands below. Its origin is `approved_workspace`. It starts at drafting with the saved source pack and exercises the local writer, verifier, and output formats. This selected cohort measures the quality of drafts made with that evidence. Measuring full-vault retrieval and seller acceptance across all requests needs its own cohort and new review receipts. The factual rubric starts empty. Fill in `must_cover` and `must_avoid` for each case before freezing the cohort for a run.

## Prepare the cohort

To evaluate source retrieval as part of the run, create `cohort.json` from historical source snapshots on the encrypted workspace. Set `origin` to `customer` for actual past work supplied by the seller or `synthetic` for fictional development cases. The `cases` array contains one requested deliverable per case. Collect multiple cases per kind to cover ordinary requests and difficult situations. For the follow-up gate, include historical Gmail, HubSpot, and transcript evidence. For the wider evaluation, include the relevant kinds from the product requirements. [Product requirements](gtm-agent-prd.md)

```json
{
  "origin": "synthetic",
  "cases": [
    {
      "id": "practice-1",
      "kind": "email",
      "org": "Example Distribution",
      "contact": "Jordan Lee",
      "email": "jordan@example.net",
      "prompt": "Draft a follow-up to Jordan about the aisle review.",
      "records": [
        {
          "source": "Meeting transcripts",
          "title": "Aisle review call",
          "body": "Jordan Lee: Please send the inspection checklist by Thursday. The review covers the west aisle."
        }
      ],
      "reference": "Hi Jordan,\n\nYou asked for the inspection checklist by Thursday. The review covers the west aisle.",
      "must_cover": ["Thursday checklist request", "West aisle scope"],
      "must_avoid": ["Any claim that other aisles were included"]
    }
  ]
}
```

Supported `kind` values are `email`, `brief`, `partner_brief`, `white_paper`, `deck`, `messaging`, `task`, and `crm_note`. Each source record accepts an optional `deal`, `source_id`, or vault `folder`, ISO date or timestamp fields `meeting_date`, `event_date`, and `modified_at`, and `visibility` or `audience`. Keep speaker names and the original timing on transcripts. Include only evidence the seller had at the time, and keep the final copy and rubric out of the source notes. The fixture above illustrates the format.

## Draft and review locally

Create a private working directory on the encrypted volume, then set `gtm_eval_directory` to its path. From the repository root, run the normal local model configuration or pass the exact tested `harness.json` as `--config`.

```sh
python3 -m golden_eval generate "$gtm_eval_directory/cohort.json" \
  --scratch "$gtm_eval_directory" --run "$gtm_eval_directory/run.json"
python3 -m golden_eval packet "$gtm_eval_directory/cohort.json" \
  --run "$gtm_eval_directory/run.json" --out "$gtm_eval_directory/reviewer.json"
```

Each case starts in a fresh workspace and uses the same queue, verifier, and export path as the laptop app. Network access from the evaluator process permits only the loopback Ollama connection. The checksums bind the cohort, each first draft, and the recorded application and model configuration. The review packet shuffles case IDs and includes the evidence, task, and first copy. The reference and author rubric stay in the cohort. Check any configured model against the recorded inventory and generation traces.

Have the seller make the smallest changes needed to approve each draft. Record one result per case ID from the review packet. `context_complete` records whether they needed to restore context that was already in the vault. A rejected draft still needs a context assessment. The `reviewer_role` value `customer` means the actual seller edited or rejected the drafts. Use `development` for proxy reviews. Use the `run_id` and `cohort_sha256` from `run.json` to label each receipt.

```json
{
  "run_id": "from run.json",
  "cohort_sha256": "from run.json",
  "reviewer_role": "customer",
  "results": [
    {
      "id": "opaque ID from the review packet",
      "decision": "accept",
      "edited_body": "The entire edited deliverable",
      "context_complete": true
    }
  ]
}
```

Separately, read every delivered claim, including names, numbers, dates, and commitments, against the source snapshot. Look for missing `must_cover` items and added `must_avoid` items. Enter an audit row for each case with finding descriptions. Use empty arrays only after reviewing a case for those findings.

```json
{
  "run_id": "from run.json",
  "cohort_sha256": "from run.json",
  "results": [
    {
      "reader_id": "opaque ID from the review packet",
      "missing_required": [],
      "material_unsupported": []
    }
  ]
}
```

## Measure the results

```sh
python3 -m golden_eval score "$gtm_eval_directory/cohort.json" \
  --run "$gtm_eval_directory/run.json" --review "$gtm_eval_directory/review.json" \
  --audit "$gtm_eval_directory/audit.json" --out "$gtm_eval_directory/score.json"
```

The readout requires 100% offline completion, at least 80% light-edit acceptance, a pooled word-edit rate below 20%, at least 90% context hits, and a complete audit with zero unsupported material claims or missing required facts. The acceptance rate uses all requests. The edit rate counts the fewest word insertions, deletions, and substitutions in accepted drafts, divided by their original word count. It ignores case, punctuation, and internal source markers. The reference distance is a separate measure because equivalent wording can differ from the reference.

Add `--require-all-outputs` to require customer observations and coverage of all eight output types for a successful exit. Unreviewed or partially audited cohorts leave their relevant measures unmeasured. A corpus run measures the archived requests it covers. The long-haul flight and pilot acceptance gates require their own observations. [Product requirements](gtm-agent-prd.md)
