# Offline GTM prototype evidence

## Judgment engine

Three research assignments covered Jev availability, local writing, and speech input. All three returned findings. External probes used public documentation and fictional content. The product brief, vault, human edits, and recorded voice sessions remain outside the fixture-preparation input path.

TypeSafe documents Jev as a typed decision model. OpenRouter provides its Decisions API. A public on-device release of the requested Jev 1.14 weights was unverified in the sources inspected. Ollama documents other local models that implement decision interfaces. Exact replay lets this prototype work on a flight while preserving the identity of the judgment engine. [TypeSafe documentation](https://docs.typesafe.ai/llms.txt) · [OpenRouter Jev guide](https://openrouter.ai/docs/guides/community/jev) · [Ollama decision models](https://docs.ollama.com/capabilities/decision)

The bundled 65 synthetic requests returned revision `typesafe/jev-1.14-20261014` for the pinned `typesafe/jev-1.14` request. They include Noul and Choice answers, totaling 54,851 input and 7,677 output tokens in the retained receipts. These counts exclude development probes. The application checks model identity, answer keys, types, and distributions before applying its policy. [Recorded requests and answers](../fixtures/jev.json) · [Decision definitions](../judgments.py)

## Local generation and speech

Ollama 0.40.19 generated eight first drafts using the installed Q4_K_M Qwen3 0.6B model on this Mac. One Fenwick draft assigned the day-shift trial to the sender. The fixture records preserve those mistakes so critic and verifier behavior is inspectable. A fresh loopback writer run on the original Fenwick follow-up proceeded through revision to the review queue. [Local writer records](../fixtures/local-writer.json) · [Ollama generation API](https://docs.ollama.com/api/generate)

MLX Whisper 0.4.3 accepts a local model directory. With the Base English weights cached and Hugging Face offline mode enabled, a synthetic WAV transcribed exactly as “Draft the follow-up email.” A headless browser recording of the looping test audio yielded “draft the follow up email draft”. The interface lets the user correct the text before starting a job. Cabin noise and a physical microphone were outside this check. [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) · [Local speech adapter](../voice.py)

## Synthetic evaluation

The standard-length fixture matrix below was exercised offline. Ready means the verifier cleared the draft for human review. A reviewer must acknowledge outstanding critic findings individually. Three cases remained blocked. These observations measure the behavior of the shipped fixture set. Human acceptance and edit distance remain unmeasured.

| Account and source snapshot | Follow-up email | Internal brief |
| --- | --- | --- |
| Fenwick, original | Ready, grounding critic flagged | Ready |
| Fenwick, customer reply | Ready, grounding critic flagged | Blocked on recipient identity |
| Larkspur, original | Blocked on action ownership | Blocked on ownership and recipient identity |
| Larkspur, customer reply | Ready, audience and grounding critics flagged | Ready |

The regression suite prohibits socket connections on the recorded-writer path. It covers crash recovery from a persisted checkpoint, unknown requests, edit invalidation, locally edited files, stale-source rejection, bulk rollback, and idempotent approval. Browser walkthroughs exercised both recorded first drafts and fresh local Ollama generation. Each covered offline drafting, stale-source comparison after reconnect, regeneration, and approval into the two mock destinations. A narrow mobile viewport check found no horizontal document overflow. Real account authorization, delivery, and a 24-hour session remain untested. [Regression tests](../tests/test_desk.py)

Jev checked the anonymized synthetic test results. The full project diff stayed in the local workspace for review.
