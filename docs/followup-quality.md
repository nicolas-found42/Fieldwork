# Offline follow-up evaluation

The PRD asks how many words the seller changes before approving an email and whether at least 80% of follow-ups need only light edits. This evaluation uses independent editors on fictional accounts as a proxy for that seller. An actual field readout requires the seller's approvals and revisions. [Product requirements](gtm-agent-prd.md)

This page preserves the original follow-up protocol and its historical results. See the [offline acceptance report](workspace-review/offline-acceptance.md) for the latest measured package and the status of subsequent source changes.

## Protocol fixed before held-out generation

Ten development cases cover different customers, owners, decisions, deadlines, confidentiality constraints and next steps. A separate author created 15 held-out cases with 44 source records without seeing the writer, development cases or generated drafts. The original held-out file has SHA-256 `1d9ed8d4307f5e0c8400ee86d50187564a6665c52f4ec746f6e4dc03befc41d7`. The author supplied an editorial reference and factual rubric for every case. Only the request, recipient and simulated source records enter the product. Hold the final cohort back until the product settings and source snapshot are frozen. Keep every failed case in the results.

Use normal Desk actions to stage and sync each account, disconnect, submit the seller's original request and export the first reviewable email. Score the customer-facing copy. The Markdown source appendix and in-app provenance markers belong to the review interface. Preserve original and exported text and the writer trace. The baseline is the recorded application at commit `d62c884`. Evaluate the candidate on the laptop's normal automatic writer setting. Browser Pages runs its separate model-free path.

Two independent editors see shuffled, opaque draft identifiers, the request, sources and the actual message. Each edits the smallest amount they would require to send the email and flags any material unsupported statement or important omission. Equivalent wording can stand. Each submits the full edited message or rejects it. Editors receive no model identity, target percentage, reference or author rubric. Separately audit coverage and unsupported claims against the author rubric.

Count the minimum word insertions, deletions and substitutions between the delivered draft and the editor's copy. Divide by the original draft's word count. The scorer folds case and excludes punctuation outside words. A number or changed owner can carry material risk regardless of edit distance. For each editor independently, require pooled and mean per-email edit rates strictly below 20%, at least 80% of all requests individually below 20%, and a reviewable email for every request. Treat unresolved material unsupported claims as failures even if a reviewer leaves the text untouched. Report rejected and blocked requests. Report the standalone-reference word distance and the earlier raw SequenceMatcher comparison separately. A seller can approve two differently worded emails.

The post-edit design follows targeted editing in Snover et al. Our word distance uses the original candidate length and excludes phrase moves. Liu et al. and Xu et al. describe limitations of single-reference metrics for open-ended text, while Maynez et al. assess factual faithfulness separately. [Snover et al.](https://aclanthology.org/2006.amta-papers.25/) · [Liu et al.](https://aclanthology.org/D16-1230/) · [Xu et al.](https://aclanthology.org/2020.acl-main.455/) · [Maynez et al.](https://aclanthology.org/2020.acl-main.173/)

## Development findings

The original app at `d62c884` returned one reviewable email on 6 of the 10 requests. Four requests produced either no email or an unrequested additional deliverable. A blinded editor made 382 word edits to the six delivered emails, which initially contained 318 words. The pooled edit rate was 120.1%, and no case met the individual target. Insertions can take a rate above 100%. The separate reference comparison required 392 edits on the same six emails.

On the receiving-pilot case, the first local writer identified the two stores, duration, logging scope, shift leads and outstanding manager-time question during planning. It then rejected a non-verbatim citation twice and exported the source-based fallback. Both the original and early local versions showed a ready item despite omitting the concrete ask. These captures show the actual review surface. [Original review](followup-evidence/original-review.png) · [First local writer review](followup-evidence/first-local-review.png)

The numbered-passage iteration returned a verified model draft on one of the first four development requests. Three reached review with a fallback warning. We stopped that development screen early and kept the failures. On the pricing case, the draft preserved the three-depot scope but missed the unresolved depot choice. The next iteration checks omissions as well as factual assertions. [Fallback review in the app](followup-evidence/fallback-warning.png)

A subsequent writer let a separate local verifier select the final source passages. On the receiving pilot, a fresh account sync and request produced the two store names, Thursday commitment and shift-lead request in 8.5 seconds. The actual exported text still omitted the two-week duration and the limits on what to log. On a redaction case, a draft also implied that sharing a sample could authorize a production-drive connection. Both failures informed development. [Customer-facing export from the measured workspace](followup-evidence/grounded-export.png)

On the ten development accounts, that version returned 10 reviewable emails. The independent editor made 665 edits to 653 original words (101.8% pooled). No email fell below 20%. As a calibration check, another blinded editor assessed the ten independently authored reference emails using the same instructions. Those required 72 edits to 757 original words (9.5% pooled), with eight below 20%. Independent AI sessions performed the two editorial reviews. The reference control gives a scale for the results. It cannot establish any seller’s own editing rate.

Activity shows a separate word-edit rate and light-edit acceptance rate for follow-up emails on the current installation. The word denominator is the original customer-visible word count on approved emails. The acceptance denominator includes both approvals and rejections. In a headless fixture, changing one of 41 words and rejecting a second email displayed 2% and 50%, respectively. [Installation measurements](followup-evidence/installation-measurements.png)

In a development comparison, a locally installed Gemma 4 26B drafted the receiving-pilot email in 17.1 seconds when asked to compose from individual evidence points. The exported email included both stores, the two-week duration, restricted logging scope, sample-log deadline and shift-lead request. It left the dependency between confirming leads and agreeing a start date implicit. Other cases still encountered fallback. [Point-based export](followup-evidence/point-based-export.png)

## Run an independent review

Run from the root of the checkout with Python 3.11 or later. Use new artifact names for a new candidate. The generator imports each fictional account into a fresh Desk, switches the simulated connection off, and disallows external sockets. For an installed model it permits only Ollama on loopback. The run records the source fingerprint, model digests, initial copy and trace. [Command reference](reference.md#followup-eval)

```sh
cases=fixtures/followup-quality/development.json
run_dir="$(mktemp -d)"
python3 -m followup_eval generate --cases "$cases" --run "$run_dir/drafts.json" --writer auto --model gemma4:26b --strategy points
python3 -m followup_eval packet --cases "$cases" --run "$run_dir/drafts.json" --out "$run_dir/editor-a.json" --seed 11
python3 -m followup_eval packet --cases "$cases" --run "$run_dir/drafts.json" --out "$run_dir/editor-b.json" --seed 29
```

Give each editor only their own packet. Collect one JSON array per editor. Each entry needs its opaque `id`, an `accept` or `reject` decision, the full `edited_body` for an accepted item and a `blocking_issues` array. An accepted draft must have no unresolved blockers. Give a separate auditor the unchanged source records, request, rubrics and delivered draft. The audit JSON contains the run’s `run_id`, `cohort_sha256` and a `results` array. Each row names its opaque `reader_id` and lists `missing_required` and `material_unsupported` findings. Include both arrays for every request, including empty arrays when the auditor found nothing. Qualification requires two independently authored edits files and the complete factual audit.

```sh
python3 -m followup_eval score --cases "$cases" --run "$run_dir/drafts.json" --edits "$run_dir/edits-a.json" --edits "$run_dir/edits-b.json" --audit "$run_dir/audit.json" --legacy --out "$run_dir/scores.json"
```

To benchmark the no-server writer, use `--writer recorded` and omit the model and strategy flags. To measure a seller's actual approvals and rejections already stored on a laptop, use `python3 -m evaluation /path/to/workspace` or open **Activity → Quality measurements**.

## First held-out candidate

The frozen laptop setting for this trial used Gemma 4 26B with evidence-point drafting and independently checked sentence repairs. It was selected on development data. A larger Gemma 4 31B returned one verified model email and one extractive fallback on two development accounts. A separate plain-prose writer with two illustrative emails returned no verified emails on those same two accounts. The preceding 26B point-based writer returned emails on all ten development accounts, but one blinded editor still made 610 edits to 567 words (107.6%). The held-out trial tested whether the localized repair improved the customer-facing result. The Pages deployment exercised the model-free path.

On the receiving-pilot development case, the revised download explicitly conditions selecting the start date on confirming the two shift leads. The scoped stores, pilot duration and sample-log deadline remained in the email. The screenshot uses the exact exported text from the evaluated workspace. [Before and after the repair](followup-evidence/verified-omission-repair.jpg)

### Held-out results for the first candidate

At commit `4a07d3c`, the laptop returned a reviewable email on **13 of 15** previously unseen requests. Eight used verified model output and five used the local extractive fallback. Two requests produced the wrong set of deliverables. All 15 remain in the acceptance denominator.

| Frozen comparison | Ready | Pooled word edits | Mean per delivered draft | Under 20%, all requests |
| --- | ---: | ---: | ---: | ---: |
| Original recorded writer, one editor | 10/15 | 517/431 (120.0%) | 126.7% | 0/15 |
| Automatic laptop writer, editor A | 13/15 | 407/602 (67.6%) | 69.6% | 4/15 |
| Automatic laptop writer, editor B | 13/15 | 442/602 (73.4%) | 74.9% | 3/15 |

The candidate failed the edit target. An independent factual auditor found required content missing in 12 cases, including the two missing emails. One also made an unsupported commitment. In a separate check, Jev marked all 34 declarative statements presented to it as supported, with six requiring review at the chosen confidence threshold. It missed the auditor's contextual finding and could not measure missing content. The two editors worked in independent blinded AI sessions, so these results measure an offline drafting proxy. Seller acceptance remains unmeasured.

The evidence archive contains the original synthetic accounts, frozen runtime and weights, scored exports, reviewers’ edits, factual audit, claim checks and baseline. To reproduce the candidate scores, extract it and run the command below from the checkout with `trial` pointing to the extracted folder. The command exits with status 1 for the observed failed qualification. [Download the first held-out trial](followup-evidence/primary-offline-trial.zip)

```sh
python3 -m followup_eval score --cases "$trial/corpus.json" --run "$trial/drafts.json" --edits "$trial/reader-a.json" --edits "$trial/reader-b.json" --audit "$trial/audit.json" --legacy --out "$trial/replayed.json"
```

The next model-free writer selects the current recipient-aligned meeting and carries speaker attribution through supported requests and commitments. On the ten development accounts, the old fallback ended nine emails with a generic confirmation request. The revised fallback used none, with four genuine questions drawn from the conversation. All ten reached review, and headless Chromium exercised the updated Pages engine with browser networking disabled. [Model-free offline review](followup-evidence/transcript-fallback.png)
