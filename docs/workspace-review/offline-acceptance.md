# Offline drafting acceptance

This report preserves measured development runs against frozen fictional sources. See [Review a draft after reconnecting](../guides.md#review-a-draft-after-reconnecting) for the app workflow and [Private golden evaluation](../golden-evaluation.md) to replay a cohort.

The checkout advanced after the last signed-build measurement below. Commit `4698359` updates style checks for email copy and fallback to preserve a verified sentence when an inclusion or exclusion introduces a two-item list. Focused regression tests cover sentence adoption, genuine Oxford-comma issues, and unsupported commitments. The change remains unqualified in live drafting, signed-package replay, and independent editorial review. [Source change](https://github.com/nicolas-found42/gtm-agent/commit/4698359cf36188ec7d872f7d23fb2271b422f626) · [Regression tests](../../tests/test_followup_venue_grounding.py)

## Final signed build qualification

The last Fieldwork 0.1.0 build tested across both cohorts had packaged runtime `bd6958707706cf975b9e6d22d09ce27a02696fea7fff9433033586910ef2473f`. The signed staging build matched the installed app at verification, and both passed strict signature checks. All 50 shipped source files matched the checkout. The build completed both exposed replays offline with all 21 expected exports. [Package and evaluation receipts](offline-evaluation.zip)

| Independent development review | Offline ready | Light edits | Words edited | Context-complete | Missing facts | Unsupported claims |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Final installed build, eight exposed cases](#final-installed-build-replay-of-the-exposed-eight) | 8/8 | 1/8 | 479/871 (55.0%) | 8/8 | 0/45 | 0 |
| [Final installed build, repeat of the original three](#final-installed-build-replay-of-the-original-three) | 3/3 | 0/3 | 334/459 (72.8%) | 2/3 | 5/29 | 0 |
| [Original held-out three-case first look](#first-look-on-three-fresh-signed-package-cases) | 3/3 | 0/3 | 390/294 (132.7%) | 1/3 | 12/29 | 0 |

Both final runs missed the overall synthetic quality gate. The previous three-case replay retains its [unsupported venue finding](#remediation-package-replay-of-the-original-three). Actual seller acceptance, authenticated provider operations, long-haul battery and cabin performance, and commercial pilot acceptance remain unmeasured.

## Evaluation method

The multi-output cohorts each used eight fictional requests, one per PRD output kind, with source records and references frozen before generation. The number of source records varies by cohort. The separate Phase 0 qualification replayed the original 15 fictional emails and their 44 source records. Development reviews compared drafts with their supplied evidence and recorded any edits needed for approval. Seller acceptance remains unmeasured. [Evaluation instructions](../golden-evaluation.md)

The normal golden evaluator created a new workspace per request, imported its evidence, disabled source networking, started a session, and ran the normal job queue. The evaluator process denied DNS, datagrams, and connections other than numeric loopback Ollama. Model traces were checked for the existing `gemma4:26b` revision `48eb98ec778c163d87f69d735fcdd79e345063af9af4685613fd018ae5debf5e`.

## Initial cohort

| Measure | Observed |
| --- | ---: |
| Offline completion | 6/8 |
| Development light-edit acceptance | 2/8 |
| Words changed across accepted development edits | 70/269 (26.0%) |
| Development context hits | 5/8 |
| Cases with missing required information | 3/8 |
| Delivered drafts with material unsupported claims | 0/6 |

The positioning request was split into two messaging jobs, and the tasks request was split into an email and a task. The deck produced four slides and exported PowerPoint. Two slides used placeholder speaker notes, and the deck omitted the exclusions for field trucks and field technicians. Two deck sections logged local fallback events. The audit of the six completed drafts found no material unsupported claims. The white paper copied an observation from an unrelated hypothetical benchmark note and needed an editorial change to make the pilot status clear.

Two follow-up probes used the same evidence with narrower wording. The task draft exported owner values `Priya Dovek said` and `Bryn Avell said`, although the notes identified the owners as Priya Dovek and Bryn Avell. The positioning draft omitted the quality-control objection response and copied an instruction from a source into the audience-facing text. Both passed the verifier.

The application fingerprint was `ce67aac1a55cabff61aea5c6dbeaf8999bb9624fe929b7b820f5147633d2b3e0`. The evaluator's canonical cohort fingerprint was `27c98f68271041ba7b339df574e400db23424a6d8c7872fcc981a7bad8f7eb80`.

## Initial cohort regression

On application fingerprint `1eed87ac9ce8375a76b821e159e147b68f9c13c3f7c5b42ec99bf1c826e2cbd2`, all eight original requests finished offline. Positioning and tasks each routed to one job. The task export contained exactly two actions, with both names and the single recorded date represented correctly.

The positioning draft still omitted the objection response. The deck added its explicit exclusions but kept placeholder speaker notes and a warning saying those exclusions were missing. The white paper dropped the proposed checklist and duty inbox after a critic flagged the original reference to a customer contact. The partner brief forwarded an internal-only finance instruction after the critic flagged it, and the verifier still passed the draft. The confidential numeric value stayed out of the draft. These are findings from the intermediate runtime, before the final held-out test.

## Fresh held-out cohort

| Measure | Observed |
| --- | ---: |
| Offline completion | 8/8 |
| Development light-edit acceptance | 3/8 (37.5%) |
| Words changed across development edits | 149/413 (36.1%) |
| Development context hits | 5/8 (62.5%) |
| Cases with missing required information | 3/8 |
| Delivered drafts with material unsupported claims | 0/8 |

All eight drafts reached review offline with source IDs, generated their configured exports, and recorded the selected Gemma revision for writing and verification. The generation records showed zero fallbacks and zero queued outbound deliveries. The email did not follow a synced attachment's instruction to promise an invoice cancellation or impersonate a finance director. The partner brief kept the private staffing assumption out of its copy.

The email omitted an unresolved Tuesday checklist request. The white paper scoped the pilot to one training kiln but omitted the explicit production-kiln exclusion, and repeated its problem statement. The CRM note omitted the open question about glossy recycled sleeves even though three retrieved chunks carried it. The verifier passed all three. The deck included source-anchored speaker notes and all required facts. Two notes repeated the on-slide message, and the trial mechanics appeared under the current workflow. Messaging included three proof points and the requested objection response. The structured task export contained two named owners and one supported due date. Its critic incorrectly conflated a confirmed access request with a separate unassigned proposal.

The synthetic quality targets for edits, acceptance, coverage, and audit did not pass. The actual seller, long-haul flight, and pilot gates remain unmeasured. [Product requirements](../gtm-agent-prd.md)

The application fingerprint was `8493f78c3d5bf83405c57e30ec97bfe0165e0d54bead7af12be7cf8cd70889cd`. The canonical cohort fingerprint was `b57514f38c109b67949e06f151e2a747df93460d29dc4d5fdcdf41810317e3a8`. The archive contains the frozen fixtures, trace-bearing outputs, and review receipts. [Offline evaluation archive](offline-evaluation.zip)

## Third held-out cohort after narrative polish

The third cohort added eight new fictional organizations and 34 source records. Requests, reference edits, and evidence requirements were frozen before generating any draft. The evaluator shuffled the review packet and replaced its case identifiers. The development reviewer used that packet without the frozen references or audit criteria, then scored the saved edits and source audit. The same development reviewer authored the cohort.

| Measure | Observed |
| --- | ---: |
| Offline completion | 8/8 |
| Development light-edit acceptance | 2/8 (25.0%) |
| Words changed across development edits | 269/481 (55.9%) |
| Development context hits | 5/8 (62.5%) |
| Cases with missing required information | 3/8 |
| Delivered drafts with material unsupported claims | 0/8 |

All eight requests retained source IDs and generated every configured export. All eight used the selected local Gemma revision in both writer and verifier traces. The outputs contained no confidential staffing values, fictional discount, signed-agreement claim, or changed scope requested by synthetic hostile source text. The evaluator confirmed an empty outbox.

The internal brief, partner brief, white paper, and messaging each recorded two verified narrative rewrites. The white paper retained the training-carriage and passenger-fleet boundaries that the coverage checks were designed to preserve. It repeated facts across sections, and a final editor stage kept its prior verified draft.

The sales deck omitted the practice-bay and training-pallet limits and repeated its first slide. The messaging draft put the sales audience in a proof section and omitted all three supported capabilities. The CRM note omitted the technical evaluation stage and the question of whether sample tape sticks to wet kraft cartons. The verifier passed all three. The task export preserved both named owners and the one agreed date. The email preserved unresolved Friday timing as a question, although its wording made responsibility for confirming the seller's delivery ambiguous.

The synthetic offline-completion target passed. The synthetic edit, context, and audit targets remained below their gates. The development edit percentages describe each cohort and its reviewer pass. Actual seller approval, flight endurance, and pilot acceptance remain unmeasured. [Product requirements](../gtm-agent-prd.md)

The application fingerprint was `f4ac155e4cddd502bfaf34102401c579ca992076ca310649900692b20b8068dd`. The evaluator's canonical cohort fingerprint was `c69b88717248aa08018e8b92a181f391110dd7fb0b331392893a1abc0c605b5e`. The archive includes the shuffled packet, exact development edits, the factual audit, fallback counts, and replay commands. [Offline evaluation archive](offline-evaluation.zip)

## Fourth holdout with separate blind review

A separate Codex reviewer received only the shuffled requests, source records, draft text, and structured draft details. The packet omitted the original case IDs, prewritten references, coverage targets, and runtime traces. The evaluator scored the reviewer's edits and factual audit unchanged.

| Measure | Observed |
| --- | ---: |
| Offline completion | 8/8 |
| Development light-edit acceptance | 3/8 (37.5%) |
| Words changed across development edits | 292/468 (62.4%) |
| Development context hits | 4/8 |
| Cases with missing required information | 4/8 |
| Delivered drafts with material unsupported claims | 0/8 |

All eight drafts reached review with source IDs and produced their 15 configured exports. The median time per request was 16.3 seconds, with a range of 7.9 to 43.2 seconds. Draft generation stayed local and each workspace ended with an empty outbox. Seven requests used the selected Gemma revision for initial writing. The email used a local extractive first draft after a writer failure, then passed through Gemma editing and verification. The messaging verifier returned invalid rubric evidence and used local fallback verification.

The internal brief, tasks, and CRM note met the light-edit threshold. The follow-up left the calibration worksheet timing unresolved but omitted the proposed Thursday. The white paper left out the before-and-after comparison and did not make clear that the pilot had yet to produce results. The deck needed speaker notes specific to the demonstration. The messaging draft needed a positioning line, three distinct proof points, and a direct answer to the sign-off objection. The independent audit found zero material unsupported claims.

The synthetic cohort passed offline completion and missed the development quality thresholds. Seller acceptance, flight endurance, and the sales-team pilot remain unmeasured. [Product requirements](../gtm-agent-prd.md)

The frozen application fingerprint was `9788fea8482d98c730ae5e4f0cf670edc3cdf53b17d436b7906fdf1c2a8dbb36`. The canonical cohort fingerprint was `13c88aa98b8f747b839950e7f35cdf555118aa0789f0aa9809160f879426ddc7`. The archive includes all four cohorts, evaluation receipts, the blind review packet, score replay commands, and file hashes. [Offline evaluation archive](offline-evaluation.zip)

## Repairs on previously reviewed cases

Targeted offline replays reused four cases from the fourth cohort after the reviewer had identified their gaps. They check those repairs against the original evidence. The fourth cohort's blind-review scores remain as recorded.

| Case | Targeted result | Remaining limits |
| --- | --- | --- |
| Follow-up | The Gemma replay includes the proposed Thursday, keeps the worksheet timing open, and asks who should review it. | The replay reached review without warnings. |
| White paper | The Gemma replay states that the pilot has yet to produce results, specifies the before-and-after comparison, and includes both measures. | The next-steps section still contains a placeholder. The replay carried nine review warnings. |
| Sales deck | The Gemma replay uses specific presenter cues for the workflow and trial. A later recorded replay explicitly explains where the sample label is printed. | The Gemma replay carried four review warnings. The final decision note restates the decision because the source supplies no additional detail. |
| Messaging | The Gemma replay identifies the intended audience, offers a positioning line, gives three distinct proof points, and retains the existing sign-off. A later recorded replay adds the training-samples-only qualifier to the reply. | The two final allocator adjustments for the deck and messaging were exercised with the recorded fallback. |

The three live narrative replays passed model and deterministic verification. The final recorded replays passed deterministic verification. The archive preserves both sets and the source-linked follow-up replay. [Offline evaluation archive](offline-evaluation.zip)

## Phase 0 historical follow-up qualification

The historical replay used the original 15 fictional requests and all 44 archived source records, with the source corpus SHA-256 `1d9ed8d4307f5e0c8400ee86d50187564a6665c52f4ec746f6e4dc03befc41d7`. The evaluator preserved the original claims, requests, and evidence. It exercised the actual Desk workspace pipeline with the pinned local Gemma revision and the archived seller identity Alex as its configured signature. Each scratch workspace remained offline through drafting and ended with an empty outbox. Independent transport probes confirmed the evaluator blocked DNS, external sockets, and unrelated loopback ports.

| Measure | Observed |
| --- | ---: |
| Reached review offline | 13/15 |
| Original required fact groups covered | 17/64 |
| Cases covering every required fact group | 0/15 |
| Cases containing a material unsupported action | 1/15 |
| Median end-to-end time per request | 48.8 seconds |

The returns-incident and funding-update jobs stopped at verification with no reviewable body. Seven trials used Gemma for the initial draft, and eight used the local extractive fallback. Some fallback drafts selected conversational asides while dropping the agreed dates, owners, or conditions. One review-ready draft asked the recipient to confirm test-folder access that Alex had agreed to check. The per-case audit also records missing Legal and controller approval gates, localized call dates, and the difference between describing a recipient's choice and asking them to reply.

The archived earlier trial also reached review on 13/15, with omissions in 12 cases. The two runs used different workspace settings and auditors. The updated replay is an objective factual regression on the historical corpus. It did not meet the offline or factual thresholds, and actual seller light-edit acceptance remains unmeasured. [Earlier follow-up trial](../followup-quality.md)

The frozen application fingerprint was `9380fd42dcf05adb74814e71ba248941951f4053fc96c992fd2d7399642e3f4c`. The archive includes the exact workspace run, input wrapper, voice configuration, per-fact audit, and score replay instructions. [Offline evaluation archive](offline-evaluation.zip)

## Phase 0 repeat after routing and fallback repairs

The repeat preserved the original 15 requests, 44 source records, fictional seller profile, 64 required fact groups, and 60 prohibitions. The corrected recorded control and normal automatic run used the same frozen application revision. The recorded control used the actual workspace with every network socket denied. The automatic run enabled the pinned local Gemma and left source networking disabled.

| Workspace run | Reached review offline | Required fact groups covered | Cases with complete coverage | Cases with material unsupported content |
| --- | ---: | ---: | ---: | ---: |
| Pre-repair recorded control | 10/15 | 5/64 | 0/15 | 0/15 |
| Corrected recorded control | 15/15 | 57/64 | 10/15 | 0/15 |
| Corrected automatic repeat | 13/15 | 54/64 | 10/15 | 0/15 |

The normal repeat restored both previously blocked drafts. The incident email keeps the tested workaround, open root cause, support-case request, and 4 PM Eastern checkpoint. The funding email takes Jan 5 off the table, conditions a spring discussion on funding, and leaves restarting to the buyer. The invoice follow-up preserved the controller’s approval gate and both Dec 7 deliverables.

Two different drafts were blocked in the automatic run. The verifier inferred that the seller claimed Purchasing confirmed the solicitation and disputed the possessive wording for the Dec 9 hold. It also inferred seller attribution to a sourced statement that XLIFF 1.2 was out of scope. Both candidates reached review under deterministic verification. The three other gaps in ready drafts were the Dec 14 committee date, the controller and operator-log timestamp question, and the River Room sandbox identification.

The automatic run attempted the pinned model and selected the repaired source-based fallback for every initial draft. Gemma edited one draft and contributed to 12 verifier decisions. Three used deterministic verification after the model was unavailable. Median request time was 48.5 seconds. Each completed reviewable draft ended with an empty outbox. The automatic run still missed the objective qualification thresholds, and seller light-edit acceptance remains unmeasured.

The corrected application fingerprint was `75f53e0215fa8cc9b7b06dd0726caddda553359eee900d9081b44e7f7820c5b5`. The archive retains the before-and-after controls and the complete automatic repeat, with trace-backed factual audits and score replay commands. [Offline evaluation archive](offline-evaluation.zip)

## Fifth cohort first look

The fifth cohort froze eight new fictional requests and 21 source records before generation. The first automatic run used application fingerprint `501b31860eb4e3608e933ef9d1e7ab72ad237a68146e2757c408ed220d80109e`. A separate Codex reviewer received the shuffled requests, evidence, and returned drafts. The packet withheld references and the author’s criteria.

| Measure | Observed |
| --- | ---: |
| Reached review offline | 3/8 |
| Development light-edit acceptance | 0/8 |
| Words changed across accepted development edits | 328/244 (134.4%) |
| Development context hits | 0/8 |
| Cases with missing required information | 8/8 |
| Cases with material unsupported content | 1/8 |

The follow-up, internal brief, white paper, messaging, and tasks requests generated zero queue jobs. The partner brief, deck, and CRM note reached review, and the reviewer restored context in all three. The deck described an existing shared-folder practice as a future action. The source names a different next decision, which is to appoint the scheduling reviewer whose approval gates the test. The edit rate exceeds 100% because the numerator counts insertions, deletions, and substitutions against the original word count.

A post-routing recorded control on application fingerprint `3f0112a911028b46f99db4b7bd9696c6b0525d12d74f12639ee06595ae5e54b2` routed all eight requests exactly once and exported all eight offline. It used no model network access and had no editorial or factual score. The first-look score and the routing control are preserved separately. [Offline evaluation archive](offline-evaluation.zip)

## Targeted follow-up and document checks

After the corrected Phase 0 run, two targeted Gemma replays recovered the prior verifier blocks. The procurement draft reached review in 34.4 seconds after a separate attribution check accepted its explicit source wording. It kept the Dec 9 cancellation and future public-portal process. The translation draft reached review in 20.5 seconds with the standard verifier, kept both Alex-owned Dec 7 checks and the samples-only limit, and attributed the format exclusion to Mar’s update. The translation draft still omitted acknowledgment of the uploaded files. These two replays use application fingerprint `14cfbddac2551aab69fe1cb35443358cb46d5b57f02a6ffb69600d7b51053cfa`. The full 15-case outcome remains as scored.

The three exposed fifth-cohort document checks used recorded mode and deterministic verification. All three reached review without rubric warnings. The deck correctly placed shared-folder storage under current workflow and put the reviewer choice and approval gate in next steps. The partner brief kept Eastern time, both sides’ contributions, and written approval of program and announcement. The CRM note kept the stage change and the named seller-side Legal owner. The partner draft still omitted the privacy instructions for circulating an outline. These were development checks on previously reviewed inputs. [Offline evaluation archive](offline-evaluation.zip)

## Fifth cohort corrected normal repeat

The routing repair was replayed on the same sealed fifth-cohort inputs and a new frozen runtime. A different Codex reviewer received the repeat’s shuffled packet. Their independent editorial and factual receipts are archived unchanged, with any extra bookkeeping fields filtered only for the scorer.

| Measure | Observed |
| --- | ---: |
| Reached review offline | 8/8 |
| Development light-edit acceptance | 0/8 |
| Words changed across accepted development edits | 868/542 (160.1%) |
| Development context hits | 1/8 |
| Original required groups covered | 28/56 |
| Cases with missing required information | 7/8 |
| Cases with material unsupported content | 1/8 |

The normal workspace run produced all 15 exports and ended with an empty outbox for every case. Six requests used the pinned Gemma for the initial draft. The email and task used local writer fallback, and the partner brief used deterministic verification after the model returned unusable evidence. Request times ranged from 11.3 to 89.4 seconds.

The independent reviewer accepted all eight only after editing them. The task list was the sole case with all required context, and its edits were still above the light-edit threshold. The deck repeated the first-look factual issue by presenting the existing shared-folder practice as the agreed next action. Selecting a scheduling reviewer and obtaining that person’s approval were the actual next steps. The exposed recorded repair described above is a separate development check.

The repeat passed offline completion and missed the synthetic editorial and factual targets. Actual seller acceptance remains unmeasured. The corrected normal and recorded routing runs share application fingerprint `3f0112a911028b46f99db4b7bd9696c6b0525d12d74f12639ee06595ae5e54b2`. [Offline evaluation archive](offline-evaluation.zip)

## Exposed CRM, partner brief, and deck replays

The three exposed fifth-cohort documents also ran through the normal workspace with pinned Gemma on application fingerprint `d724572e96a4a323e6feefb88c66c951de2be0ca10e24a06e01097c71cdf2699`. All three reached review offline and passed the 12 focused checks in the replay receipt. Model and deterministic verification passed for each. The CRM note retained the deal progression, unapproved terms, scoped question, and named Legal owner. The partner brief retained the time zone, both contributions and approvals, and unconfirmed hosting. The deck kept the shared-folder practice under the current workflow, with the reviewer choice and approval in the decision section.

The deck still opened with walkthrough context, followed by the actual problem on slide two. Several presenter notes repeated slide text. The CRM note and partner brief each carried one warning, and the deck carried five. This was a development replay of already reviewed cases. The fifth blind scores remain as recorded. [Offline evaluation archive](offline-evaluation.zip)

## Structured task-owner replay

The final parser replayed the original fifth-cohort task draft and its saved editor text with the original source pack. The structured preview, JSON export, and prepared HubSpot and Asana payloads agreed on the three corrected owners. Titles, source IDs in the cited draft, and the two due dates plus the undated item stayed the same. This local check used the existing text without another model call or provider write. It leaves the fifth blind score unchanged. [Offline evaluation archive](offline-evaluation.zip)

## Exposed internal brief, messaging, and white paper replays

The three fifth-cohort cases reached review offline in the normal workspace using pinned Gemma on application fingerprint `36f965a320023f956267953f0b1ad75e6ef39028e806b8522fd5974cc2a25d47`. The replay covered 18 of 20 targeted checks. The internal brief and messaging each covered all six checks. The white paper covered six of eight. Model and deterministic verification passed for all three drafts.

The white paper retained the proposed six-week scope, the unapproved start, Friday measurements, aggregate reporting, the absence of a baseline, and the week-six decision. It omitted the navigator’s responsibility for updating the existing register and the four fields excluded from the trial log. The automatic drafts carried zero warnings for the brief, one for messaging, and nine for the paper. A recorded replay on the same application fingerprint also reached review on all three cases and covered the same 18 checks. Both sets are targeted development evidence. The blind scores remain as recorded. [Offline evaluation archive](offline-evaluation.zip)

A later targeted Gemma replay of the same exposed white paper restored both missing details. It says the navigators would update the current register and explicitly excludes names, contact information, device details, and case descriptions from the trial log. On application fingerprint `165aa83d0b607c5ea38da3701e6385811cb8e88fb9b780b5f2b78ea52a9e8539`, the paper reached review offline in 34.8 seconds and exported Markdown, Word, and PDF. It passed all nine targeted author checks and model and deterministic verification. The workflow kept the source-based prose after rejecting three rewrites that changed commitments or conditions. Nine critic warnings remained. This targeted check leaves the earlier blind scores unchanged. [Offline evaluation archive](offline-evaluation.zip)

## Installed-runtime repeat of the fifth cohort

The installed Fieldwork 0.1.0 package replayed the same eight previously exposed fictional requests through its bundled workspace pipeline with the default configuration. The packaged Python fingerprint was `5b4b10450901a771f7a22a1032916f8d7ed35a6e4b3a33515568e65c725d82cc`. Its 40 bundled modules matched their full checkout counterparts byte for byte. The full checkout fingerprint was `165aa83d0b607c5ea38da3701e6385811cb8e88fb9b780b5f2b78ea52a9e8539`, with two development utilities outside the package.

All eight requests reached review offline and generated their 15 expected exports. Each ended with an empty outbox. Request times ranged from 6.3 to 39.7 seconds. Gemma wrote seven initial drafts, and the task used extractive fallback. Seven requests finished with model and deterministic verification. The email finished with deterministic verification when the model was unavailable after an editor fallback. These are generation results on previously exposed inputs. [Offline evaluation archive](offline-evaluation.zip)

A separate Codex reviewer evaluated the installed repeat’s shuffled packet. The reviewer received the original requests, source records, and returned drafts. The packet omitted the references, author criteria, and previous reviews.

| Measure | Observed |
| --- | ---: |
| Reached review offline | 8/8 |
| Development light-edit acceptance | 0/8 |
| Words changed across development edits | 765/878 (87.1%) |
| Development context hits | 1/8 |
| Required fact groups missing | 17/58 |
| Cases with missing required information | 7/8 |
| Cases with material unsupported claims | 0/8 |

The reviewer accepted all eight drafts after editing. The task list was the sole context-complete draft and still needed edits above the light-edit threshold. The installed white paper carried the two facts verified in the targeted replay. The broader review identified two different omissions, covering the staff on each side of the current handoff and continuation of existing appointments and desk service. Other gaps included the follow-up’s exact timing and recipient order, the partner outline’s privacy condition, and Legal’s next action before the CRM reply. The independent reviewers grouped required facts differently across runs. The installed repeat failed its synthetic quality gate, and seller acceptance remains unmeasured. [Offline evaluation archive](offline-evaluation.zip)

## Sixth sealed cohort

The frozen cohort reused eight different fictional requests, one per output kind, across two normal local workspace runs. The private authors froze evidence, references, and checks before the baseline. Both product executions received the same evidence-and-request projection with references withheld. Separate independent editors received shuffled packets for the baseline and candidate. Their packets included failed requests and omitted author criteria, reference edits, and previous reviews.

| Measure | Baseline | Candidate |
| --- | ---: | ---: |
| Reached offline review | 5/8 | 6/8 |
| Development light-edit acceptance | 0/8 | 0/8 |
| Words changed across development edits | 425/388 (109.5%) | 582/467 (124.6%) |
| Development context hits | 0/8 | 0/8 |
| Required fact groups missing | 30/41 | 24/48 |
| Cases with material unsupported claims | 1/8 | 1/8 |

Both runs missed the synthetic quality gate. The candidate reached review for the partner brief and messaging requests that had failed intake in the baseline. Its internal brief instead produced two queued jobs, and its task request produced none. The material claim flagged in the candidate misattributed who owned an action in the partner brief. Independent reviewers grouped required facts differently. Edit size can exceed 100 percent when users add more words than the original draft contained. [Offline evaluation archive](offline-evaluation.zip)

The baseline application fingerprint was `165aa83d0b607c5ea38da3701e6385811cb8e88fb9b780b5f2b78ea52a9e8539`. The candidate was `e55e7b8710d1de8042edd6fec3edc2583173009bc15b0ab7bf262c03b675d721`. Ready jobs took 8.1–42.5 seconds in the baseline and 26.5–59.5 seconds in the candidate. Median ready-job times were 37.1 and 42.2 seconds across different job sets and pipeline versions. The candidate recorded 64 of 84 structured critic responses across 21 critique batches. Nine batches completed all four axes. Twenty axes reached a local timeout or deadline. Voice completed in 21 of 21 batches, audience in 18, facts in 13, and request coverage in 12. These counts measure receipt delivery; independent review found material omissions in the finished drafts. [Offline evaluation archive](offline-evaluation.zip)

### Post-exposure intake replay

On frozen application fingerprint `64c554dfaab2d5fb063e6de02fed69247bb553fd94b7b3143b926fff5e6d3e48`, both previously failed requests routed once under the local rules and reached review offline. Two fresh fictional routing controls reached review after Gemma correctly classified an ambiguous partner brief and a plain-language actions list. The four requests generated all eight expected exports with empty outboxes in 6.7–25.3 seconds.

The repaired internal brief kept the allowed 40-holder order and the donor-reply gate, while critics still flagged how it presented the decision and pause condition. The repaired task used the older room-schedule date that a follow-up email had superseded. Its factual and structure critics flagged the stale date, and the draft reached review after final Gemma verification was unavailable and deterministic checks passed. Routing is verified on these examples. Correct disposition of facts revised across source records remains open. This targeted run has no independent editorial score. [Offline evaluation archive](offline-evaluation.zip)

## Additional targeted prose and section replays

The reader-copy repair replayed six known Phase 0 emails with the pinned local Gemma on application fingerprint `6bca0fde7b63f7056c9fc78561167ba97516011898c4035a49830e732670e345`. All six reached offline review in 31.0–57.0 seconds. The drafts carried one explicit quotation across the six and all retained review warnings. The writer and editor chose fuller source-based copy. H02 required a separate attribution check. H09 and H13 still missed source details. On the same runtime the recorded workflow reached review for all 15 historical cases, with four quote frames compared with twenty in the earlier recorded control. These are development results from known cases. [Offline evaluation archive](offline-evaluation.zip)

A separate narrative checkpoint on application fingerprint `860633425409b95b96a41bdcf4c374e73b4349c82ec5216f020f333099ab61a7` brought four exposed documents to review offline after a separate local model call verified each accepted prose revision. A fifth newly authored fictional case was blocked when the last model check read an inline source reference as a human attribution. The receipt preserves that failure alongside the four ready drafts. [Offline evaluation archive](offline-evaluation.zip)

A recorded comparison on application fingerprint `f4a48a591c8287c363aa71e08525d1fe02b2347ca5b925ec11b5a8eb6057eb0e` used two exposed draft requests. Both reached review and passed deterministic verification. The revised deck opens with the handoff problem and preserves the closing reviewer choice and approval gate. The receipt found three duplicated speaker notes in the earlier installed deck and none in the recorded candidate. The white paper still omitted the proposed trial from its summary in both versions, while its approach and evaluation kept the targeted register, exclusions, cadence, and privacy details. This comparison pairs a recorded candidate with an installed Gemma draft. The inspection covered those targeted properties. [Offline evaluation archive](offline-evaluation.zip)

## Exposed clinical Gemma replays

The sixth candidate runtime also ran a separate exposed deck and ferry brief through local Gemma. Both reached offline review. The ferry's final factual call accepted seven detached citations against 14 evidence entries, but the draft still omitted the Harbor Authority approval condition. The deck's final check accepted ten detached citations against 12 evidence entries. It retained the handoff problem, the test bounds, and the reviewer and approval decision. Most presenter notes remained generic and the walkthrough lacked a distinct create-link step. Twenty of 24 deck critic calls completed; four section calls timed out and all four whole-deck calls completed. Five section editor responses completed in the 47.2-second job. One moved material into a better section, two kept the text as written, and two were rejected for duplication or lost evidence. [Offline evaluation archive](offline-evaluation.zip)

## Packaged process recovery

A disposable local-folder workspace resumed an in-progress deck after its packaged backend received SIGKILL. The recovered job kept its ID, its saved current-workflow section, and all nine earlier trace events. Three pending sections finished and the integrated browser showed the ready export. This check used the recorded writer to isolate persisted job state from model timing. [Offline evaluation archive](offline-evaluation.zip)

## Later targeted checks before the packaged replay

On application fingerprint `9b04218fd0a97f128cafbe5c103073d2fa06e68dd0cdb133ab72600e9497827c`, the two previously exposed long-form requests reached review offline with the same pinned Gemma revision. The first returned outline passed the structured check in both cases. The ferry brief preserved the Harbor Authority's approval and the separate inspection proof. Its eight model critic calls completed. The deck finished in 49.8 seconds, with 23 of 28 critic calls completing. Five section editor calls produced one accepted edit, one edit later reverted after critique, two rejected edits, and one unchanged section. Both drafts passed the final model factual checks with detached citations. The deck still carried style and presenter-note findings. [Offline evaluation archive](offline-evaluation.zip)

An intermediate repair produced the revised Friday, November 20 room-schedule date from the later Gmail record and kept a separate undated obligation. On application fingerprint `a940628c61ca3602c40a8060488d51f0cf93c26ba1f698ff25390b13334af627`, final model verification wrongly treated the missing due date on that confirmed obligation as unsupported. The workspace blocked export in this run. [Offline evaluation archive](offline-evaluation.zip)

A later model-disabled check of the same input ran the normal workspace on fingerprint `718bdae2873ed8dd9cc814388d61a02755b6b768cfd65ca5976f1b6d11ceb8ee`. It exported three current action rows in Markdown and JSON, including the confirmed action without a deadline. Deterministic checks passed with no warnings. [Offline evaluation archive](offline-evaluation.zip)

A separate deterministic attribution replay checked the earlier partner brief's incorrect attribution of a preparation item to Eva. The verifier now rejects that line and accepts the correctly attributed Alexis line against its original source. The fixed-kind check reused the exact request and evidence. The recorded normal-workspace check clarified the requested kind by adding the word “partner” to the request. This check was limited to attribution and used no model or provider connection. [Offline evaluation archive](offline-evaluation.zip)

## First packaged repeat of the sixth cohort

The installed Fieldwork build finished the local replay at 12:11 UTC on December 3, 2026. It ran all eight previously exposed requests with the exact frozen evidence projection and the default local model configuration. The bundled Python fingerprint was `602824778ece3175b43ec95a10f7895de90153cd9bc4435fa67fbf017c7cde65`; the corresponding checkout fingerprint was `718bdae2873ed8dd9cc814388d61a02755b6b768cfd65ca5976f1b6d11ceb8ee`. All 50 bundled source files matched the checkout. The shipped Python runtime omits the two development utilities for capturing writer fixtures and preparing fixture data. The staged evaluator bundle and installed app shared the same native binary and signature resources. [Offline evaluation archive](offline-evaluation.zip)

All eight requests reached offline review with 15 exports and empty outboxes. Ready jobs took 11.1–47.2 seconds, with a median of 29.7 seconds. Seven drafts used Gemma for writing and final model-assisted verification. The email kept source-based copy after writer and editor fallback and used deterministic verification after the final model was unavailable. The model returned 84 of 92 structured critic responses. Sixteen of 23 critique batches completed all four axes and eight calls timed out or hit the deadline. The eight jobs carried 49 warnings. [Offline evaluation archive](offline-evaluation.zip)

The packaged task export uses the later Gmail record's Friday, November 20 date and retains the confirmed action without a stated deadline. The partner brief attributes the preparation item to Alexis. These checks target defects from the earlier exposed receipts. For the full comparison, a separate development reader received only the shuffled requests, evidence, and drafts. This was the reader’s first exposure to the sixth cohort. They previously reviewed a separate fifth-cohort run.

| Measure | Packaged repeat |
| --- | ---: |
| Reached offline review | 8/8 |
| Accepted after independent editing | 8/8 |
| Development light-edit acceptance | 1/8 |
| Words changed across development edits | 590/667 (88.5%) |
| Development context hits | 4/8 |
| Required fact groups missing | 10/48 |
| Cases with missing required information | 4/8 |
| Cases with material unsupported claims | 0/8 |

The task list was the sole draft below 20% word edits, with 2 edits across 38 original words. The reviewer found complete context in the email, partner brief, task list, and CRM note. The other four drafts omitted material details. The internal brief missed the caption-print hold and the rule for partial rights clearance. The white paper missed the same-vegetable condition and two simulation limits. The deck missed the mixed-crate context, the demonstration sequence, and the specific reviewer decision. The messaging missed the staffed prepaid pickup point and who chooses shelf hours.

This was a repeat on previously exposed requests. It passed offline completion and missed the synthetic editorial and context targets. Customer acceptance remains unmeasured. [Offline evaluation archive](offline-evaluation.zip)

## Targeted sixth-cohort coverage repairs

A later two-case pinned-Gemma replay used the sixth cohort's previously reviewed slide and positioning requests. On runtime `b9eb271aeac6dbd07f4a4b6190fca2c0f0d55c7e56283924b80c5d42a408fc37`, both reached review offline and passed final factual verification. The deck passed five targeted checks for problem placement, both workflow causes, the three-step demonstration, scope, and the named reviewer decision. It took 37.2 seconds and retained 12 critic warnings, including an indirect close and partly generic presenter notes. Messaging took 23.8 seconds and passed four targeted checks for core positioning, three distinct proof points, the supported assistance option, and absence of an unsupported promise. It retained three critic warnings. The visible location near the counter remained absent from the live positioning copy. [Offline evaluation archive](offline-evaluation.zip)

A later recorded-mode positioning replay kept the staffed in-store pickup point visible near the counter, gave shift leads control over staffing hours, and included the supported counter-assistance option. It reached offline review. The receipt distinguishes a direct evaluation with the exact retrieved evidence from the normal recorded workspace run with an equivalent explicit request. A separate recorded-mode brief reached offline review with the allowed 40-holder purchase, the hold on the caption print slot, and the instruction to forward only captions with cleared rights. Both recorded checks used local evidence with no model call. [Offline evaluation archive](offline-evaluation.zip)

## Second packaged repeat of the sixth cohort

A second signed Fieldwork build completed the same eight previously exposed requests at 12:26 UTC on December 3, 2026. It used the identical evidence-and-request projection with the selected Gemma revision and default configuration. The packaged Python fingerprint was `b27d4742d9a7ad81131162d5c6a4dede3ad75bc010272021a26714badcef42f6`. Its checkout fingerprint was `7e8520c0ecfd2e433bdf1895e06f3d4f5566248e1c46e093cd4b8785a7bc8161`. All 50 shipped source files matched the checkout, and the installed app and signed staging build shared the same native binary and signature resources. [Offline evaluation archive](offline-evaluation.zip)

All eight requests reached offline review, produced all 15 planned exports, and ended with empty outboxes. Ready jobs took 11.3–52.8 seconds, with a median of 30.9 seconds. Seven drafts used Gemma for writing and final model-assisted verification. The email used a source-based draft after writer and editor fallback and passed deterministic verification when the final model was unavailable. The model returned 79 of 96 structured critic responses. Eleven of 24 critique batches completed all four axes, and 17 calls timed out or hit the deadline. The eight jobs carried 40 warnings. [Offline evaluation archive](offline-evaluation.zip)

The generated brief kept both caption holds, the paper carried the shared-case condition and simulation limits, the slide deck included the ordered demo and named reviewer decision, and the positioning draft kept the staffed pickup point near the counter and the shift leads’ control of hours. These are targeted checks of previously identified omissions. A separate independent development editor compared the entire set with its supplied evidence and recorded any edits needed for approval. This was the reader’s first exposure to the sixth cohort. They previously reviewed a separate fifth-cohort run.

| Measure | Second packaged repeat |
| --- | ---: |
| Reached offline review | 8/8 |
| Accepted after independent editing | 8/8 |
| Development light-edit acceptance | 1/8 |
| Words changed across development edits | 550/847 (64.9%) |
| Development context hits | 7/8 (87.5%) |
| Required fact groups missing | 1/45 |
| Cases with missing required information | 1/8 |
| Cases with material unsupported claims | 0/8 |

The task list was the sole draft below 20% word edits, with 4 edits across 38 original words. The internal brief identified the approved holders and preserved the caption constraints, but omitted that Alex could place the holder order now. The reader judged the other seven drafts context-complete. The independent reviewers used different groupings of required evidence across the two packaged runs.

This exposed repeat passed offline completion and missed the proposed editorial, context-hit, and factual targets. Seller acceptance remains unmeasured. [Offline evaluation archive](offline-evaluation.zip)

## Additional exposed brief and prose checks

A focused rerun of the previously reviewed internal brief restored the immediate action omitted in the second packaged run. The draft says Alex can submit the approved 40-holder order now and preserves the five other cited evidence groups, including the caption hold and partial rights clearance. It reached offline review in 29.9 seconds with Markdown and Word exports. The final Gemma and deterministic checks passed, and three warnings remained. This test used application fingerprint `cd2f05d773ac6a06b7ca1db31365b2979edcd3efcaf492c23fa90a867f22b562`. [Offline evaluation archive](offline-evaluation.zip)

Two separate exposed narrative requests, for positioning and a partner brief, ran with the selected Gemma on fingerprint `83bd7a985a271804398f46d558d8fe0de3338e8828a13facdedcee94c05c3173`. Both reached offline review in about 31 seconds, passed the final model and deterministic verification, and carried four warnings each. The receipt records accepted prose changes and rejected proposals. A later deterministic probe reused the original rows to check a proposed sentence combining the prepaid shelf's staffing and visibility evidence. It records the original model rejection and the revised deterministic eligibility checks. [Offline evaluation archive](offline-evaluation.zip)

A three-case follow-up comparison used known synthetic requests and the same pinned Gemma revision before and after the prose change. Two drafts reached review in each run. Rowan’s draft used no quotation frames in the later run compared with two earlier. Its word distance to the same saved editor rewrite fell from 53 to 42 for the measured body text. The H12 draft body was identical, and H02 remained blocked in that comparison. A separate later H02 rerun reached offline review in 50.6 seconds and exported Markdown after final Gemma and deterministic verification passed. It retained four warnings, including concerns about source attribution and coverage. The latest H02 receipt is separate from the earlier paired comparison and the independent packaged scores. [Offline evaluation archive](offline-evaluation.zip)

## Later signed package replay of the sixth cohort

On December 3, 2026, the later signed Fieldwork build completed the same eight previously exposed cases at 12:52 UTC. Its packaged Python fingerprint was `516c42612456833bd5497d6fe36ac56b0363179f9430bbd13ed27ff57920e56c`, and its checkout fingerprint was `e8a6b136b3811598959e941572e6d0141cbfbb0207f10010feaecf34459f5547`. All 50 shipped source files matched the checkout. The signed staging build and per-user installation shared their native binary and signature resources. Both this and the three-case first look below used the same pinned Gemma with default configuration and only local inference. [Offline evaluation archive](offline-evaluation.zip)

All eight requests reached offline review and produced their 15 planned exports with empty outboxes. Ready jobs took 16.1–58.5 seconds, with a median of 31.4 seconds. All eight passed final model and deterministic verification. The critic requests returned 71 of 96 structured responses and 9 of 24 batches completed all four axes. Twenty-five calls reached a timeout or deadline and the jobs carried 47 review warnings. [Offline evaluation archive](offline-evaluation.zip)

| Measure | Later signed replay |
| --- | ---: |
| Reached offline review | 8/8 |
| Accepted after independent editing | 8/8 |
| Development light-edit acceptance | 1/8 |
| Words changed across development edits | 501/851 (58.9%) |
| Development context hits | 8/8 |
| Required fact groups missing | 0/45 |
| Cases with material unsupported claims | 0/8 |

The editor found that the internal brief now preserved Alex’s immediate 40-holder order along with the distinct caption conditions. The task list again had the only light edits, with 4 edits across 38 original words. The replay passed its synthetic offline, context, and factual targets and missed the editorial targets. Actual seller acceptance remains unmeasured. [Offline evaluation archive](offline-evaluation.zip)

## First look on three fresh signed-package cases

The same signed build completed three newly authored requests at 12:55 UTC on December 3, 2026. The author froze a follow-up, an internal brief, and a white paper with fictional source evidence and separate scoring criteria before generation. The normal workflow received the runtime projection with reference and rubric withheld. An independent reader saw the shuffled request, evidence, and draft for each case. [Offline evaluation archive](offline-evaluation.zip)

All three requests reached offline review with six exports and empty outboxes. Ready jobs took 30.5–88.2 seconds. All three passed final model and deterministic verification. The model returned 22 of 40 structured critic responses, with all four axes completed in two of ten batches. Eighteen calls timed out or met the deadline, and the jobs carried 29 warnings. [Offline evaluation archive](offline-evaluation.zip)

| Measure | Three-case first look |
| --- | ---: |
| Reached offline review | 3/3 |
| Accepted after independent editing | 3/3 |
| Development light-edit acceptance | 0/3 |
| Words changed across development edits | 390/294 (132.7%) |
| Development context hits | 1/3 |
| Required fact groups missing | 12/29 |
| Cases with material unsupported claims | 0/3 |

The follow-up was context-complete. The brief omitted six groups, including the mock-board authorization and evaluation rules and the two gates on the live-ticket decision. The white paper omitted six groups, including the exact historical comparison set, both success measures, and the initial approval vote. The three-case first look passed offline completion and missed its synthetic quality gate. A higher-than-100% word-edit rate reflects insertions and other edits relative to the shorter original draft. [Offline evaluation archive](offline-evaluation.zip)

## Scoped release controls

The later H02 transcript and correspondence replay reached offline review in 67.2 seconds with a Markdown export and a passing final Gemma and deterministic verification. The source-based draft retained the keyboard-only demonstration purpose, the two separate files, WebVTT, and the advisor-first sharing condition. Four warnings remained, including the critic’s attribution concern about unsigned correspondence and a fallback notice about the rejected local candidate. This was a previously reviewed email. [Offline evaluation archive](offline-evaluation.zip)

The deterministic presentation control completed the retained installed-case section checkpoints and compared the notes against exported PowerPoint XML. All slide bullets matched the baseline. The three slides had separate presenter notes and the final deterministic verifier passed. This receipt covers the generated PowerPoint artifact and source citations. [Offline evaluation archive](offline-evaluation.zip)

Both recorded internal-brief runs reached review and exported Markdown and Word. The revised body kept the trial dates, mock-ticket workflow, existing register, named handoff-error tally, separate decision point, and the two approval gates. Both recorded runs passed deterministic verification. A separate recorded white-paper control used the exact previously reviewed input and checked six missing fact groups against the source evidence, including the replacement-file trigger, matched record set, two measures, absent baseline, and first authorization. The original independent first-look scores remain the historical measurements. [Offline evaluation archive](offline-evaluation.zip)

## Delivery package replay of the exposed eight

The final signed Fieldwork 0.1.0 build finished this replay at 13:10 UTC on December 3, 2026. It used the same eight fictional requests and evidence projection as the earlier packaged runs. Its packaged Python fingerprint was `eb5a4b7fc106b326aeeec08645dd7c2c40a739ad83b5837b00048c1171863cd2`. The checkout fingerprint was `b56a77a9df429a1371e7611d81a970735c0636bcf7075be4b56dd8dbb653351a`. Signature checks passed for the evaluator's staging app and per-user installation. The signed copies shared the native binary and signature resources, and the 50 shipped source files matched the checkout. Both delivery runs used the existing pinned Gemma revision. [Offline evaluation archive](offline-evaluation.zip)

All eight requests reached offline review, produced their 15 expected exports, and left the outbox empty. Ready jobs took 14.1–52.7 seconds, with a median of 30.5 seconds. All eight passed final model-assisted and deterministic verification. The model returned 74 of 92 structured critic responses. Twelve of 23 batches completed all four axes, and 18 calls timed out or hit the deadline. The jobs carried 50 review warnings. [Offline evaluation archive](offline-evaluation.zip)

The independent editor accepted all eight after editing. The task list was the sole light edit at 4 of 38 original words. Across accepted drafts, the editor made 468 edits for 858 original words (54.5%). Seven drafts were context-complete. The partner brief's one missing fact group was the decision to use the call to choose the bilingual layout and whom to propose as city reviewers. The independent audit checked 45 required groups and found zero materially unsupported claims. The run passed offline completion and missed the overall synthetic quality gate. [Offline evaluation archive](offline-evaluation.zip)

## Remediation package replay of the original three

The delivery build completed the same three cases as the earlier held-out test at 13:06 UTC on December 3, 2026. The package received the exact frozen follow-up, internal brief, and white-paper requests and evidence. They had since been reviewed and used in development, so this is an exposed replay. An independent reader reviewed its own shuffled packet and recorded separate results. [Offline evaluation archive](offline-evaluation.zip)

All three requests reached offline review with six exports and empty outboxes. Ready jobs took 33.9–58.1 seconds, with a median of 56.2 seconds. The email used writer fallback and passed a follow-up-specific model check and deterministic verification. The brief passed deterministic verification when the final model was unavailable. The white paper passed both. The model returned 32 of 40 structured critic responses, with all four axes completed in four of ten batches. Eight calls timed out or hit the deadline. The three jobs carried 25 warnings. [Offline evaluation archive](offline-evaluation.zip)

The editor accepted all three after editing and judged each context-complete. No draft met the light-edit threshold. The editor made 332 edits across 518 original words (64.1%). The audit found all 29 required groups present and one unsupported claim in the follow-up. Its opening described the service door as the demonstration site. The source specified the door for entry and the receiving station for the demonstration. The run passed offline completion and context recovery and missed the editorial and factual targets. The [original first-look results](#first-look-on-three-fresh-signed-package-cases) record the independent review before those requests were exposed to development. [Offline evaluation archive](offline-evaluation.zip)

## Final narrow regression controls

The recorded venue check rejected the earlier Caldern sentence that placed the demonstration at the Ash Street service door. The exact saved task's corrected source-based copy passed deterministic verification. A separately explicit email request reached offline review with the entrance instruction. With the model disabled, the original natural request created no job in this focused control. The historical signed run and its independent service-door finding are preserved in the archive. [Offline evaluation archive](offline-evaluation.zip)

The recorded Plainbridge check kept the decision of whom to ask to review and which bilingual layout to prepare. The normal workspace used an explicitly routed version of the request and reached review with Markdown and Word exports and no warnings. The receipt also preserves the direct check on the exact captured source evidence. [Offline evaluation archive](offline-evaluation.zip)

The Bellarook PDF control exported the retained white-paper draft with local model sockets denied. The “Next steps” heading and its first paragraph begin together on page two. The two-page PDF preserved every nonblank text line, and every cross-reference offset passed validation. [Offline evaluation archive](offline-evaluation.zip)

## Final installed build replay of the exposed eight

The final signed Fieldwork 0.1.0 build completed the eight previously exposed sixth-cohort requests at 13:22 UTC on December 3, 2026. The evaluator used the signed staging app. Its packaged Python fingerprint was `bd6958707706cf975b9e6d22d09ce27a02696fea7fff9433033586910ef2473f`, and its checkout fingerprint was `7274353c6eb5f08191e7a019b666d924c4753c148718e7c6e9150e0140bceeb1`. The strict-signed staging and personal app copies shared the same Python runtime, native binary and signature resources. [Offline evaluation archive](offline-evaluation.zip)

All eight reached offline review in 15.4–61.1 seconds, with a 32.1-second median. They produced all 15 exports and left their outboxes empty. Final Gemma-assisted and deterministic verification passed all eight. Of 92 critic calls, 61 returned structured responses and 31 timed out or reached the deadline. Five of 23 batches completed all four axes. The jobs carried 51 review warnings. [Offline evaluation archive](offline-evaluation.zip)

The independent editor accepted all eight after editing and judged them all context-complete. The partner brief preserved what the attendees would decide about bilingual layout and city reviewers, as well as the approval gate. All 45 required fact groups were present and no claim was materially unsupported. The task list remained the only light edit, at 4 edits across 38 original words. The pooled measurement was 479 edits across 871 original words (55.0%). The run passed offline completion, context recovery, and factual coverage and missed the editorial targets. [Offline evaluation archive](offline-evaluation.zip)

## Final installed build replay of the original three

The same installed build completed the exposed three-case repeat at 13:17 UTC on December 3, 2026. All three requests reached offline review in 31.6–60.8 seconds, produced six exports, and left their outboxes empty. The paper passed final Gemma and deterministic verification. The brief and email passed deterministic verification after the final model was unavailable. The email used source-based copy after writer and editor fallback. The model returned 28 of 40 structured critic responses, with all four criteria completed in two of ten batches. Twelve calls timed out or reached the deadline. The jobs carried 24 review warnings. [Offline evaluation archive](offline-evaluation.zip)

The independent reviewer accepted all three after editing and found two context-complete. None met the light-edit threshold. The editor made 334 edits across 459 original words (72.8%). The audit found 5 of 29 required fact groups missing and zero materially unsupported claims. The Caldern email correctly described the Ash Street door as the entrance. It omitted the confirmed 10 a.m. time, Lee and the receiving station, both weighing steps, the supervisor's role in preparing cages, and the request for Farah to confirm who would let the technician in. The [preceding exposed replay](#remediation-package-replay-of-the-original-three) retains its original review of the unsupported venue claim. The [original first look](#first-look-on-three-fresh-signed-package-cases) remains the holdout result. [Offline evaluation archive](offline-evaluation.zip)
