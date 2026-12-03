# Offline drafting acceptance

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
