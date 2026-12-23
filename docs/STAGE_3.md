# Stage 3: bounded Ask path over the local fixture

**Complete for the scripted, local-fixture gate; stopped before Stage 4.** Stage 1's IR and Stage 2's compiler/source/evidence path remain unchanged. This is not a claim that a live model or a remote SPARQL endpoint has been qualified.

## Implemented path and authority

`AskRuntime.ask(question)` supplies a bounded system context from one [curated synthetic profile](../profiles/synthetic.json) and the exact question to a `ModelProvider`. The portable response is a strict JSON object containing either one `Intent` or a short clarification request. Ariadne parses and structurally validates the `Intent` locally, requires the original question and exact configured source/view, rejects inferred constraints pending clarification, and matches relation signatures, entity keys, wording cues and literal values against the curated profile. The profile supplies the mapping and source-scoped identities; the model cannot supply them. A relation-free constant answer is refused. Ambiguous unqualified associations return `needs_user` before compilation.

On a supported proposal, Stage 2 prepares and executes one single-use `CompiledRequest`. Stage 3 renders its validated `Answer` deterministically as short English and creates one run-specific Ask directory. No final model call occurs. Model transport/protocol failures have `model_error` status; malformed or forbidden proposal structure has `invalid_proposal`; supported ambiguity or missing grounding returns `needs_user`; unsupported Stage 2 compilation returns `unsupported`. No automatic repair call was needed.

The real adapter is `OpenAICompatibleProvider`, implemented with Python's standard-library HTTP client. It sends one non-streaming, bounded chat-completions request to an administrator-configured local or API base URL, without environment proxies or redirects, and returns only response text to the local parser. Tests mock the HTTP response; **no live model service or real-model evaluation was available/run**. The scripted provider is the deterministic test double. No vendor SDK type enters semantic records.

## Ask artifacts and small UI

Each successful run writes under a configured query-artifact root:

```text
<root>/<32-hex-run-id>/
  question.txt       original question
  intent.json        validated typed intent
  query.rq           exact dispatched SPARQL
  response.json      faithful RDFLib SPARQL JSON response text
  result.json        validated structured Answer, including typed values
  result.tsv         tabular view (or boolean column)
  answer.txt         deterministic English answer
  evidence.sqlite    Stage 2 receipt: plan, view, source snapshot, request, result, answer
  manifest.json      run/view/receipt IDs, file hashes, creation and expiry timestamps
```

Default expiry metadata is 24 hours from completion and can be configured by `retention_seconds` or `--retention-hours`. `AskRuntime.artifact` and the UI download route refuse expired or altered files; this stage deliberately has **no deletion scheduler**. The receipt lives inside the ephemeral Ask directory and is not a persistent discovery/evidence store. A future validated discovery would need independent retained support before Ask artifacts are removed.

`python -m ariadne.web` starts a loopback-only, one-active-run Ask page with current runtime state, answer, validated result and fixed-name artifact downloads. It has no Documents or Explore routes, authentication layer, token-rate telemetry or general endpoint UI. The handler was tested without a live listener because this workspace sandbox denies socket creation; browser/real network smoke testing remains unverified.

Example from the Ariadne repository root, with an administrator-provided OpenAI-compatible model service:

```sh
python -m ariadne.web --graph tests/fixtures/source.nt --profile profiles/synthetic.json \
  --artifacts ./query-artifacts --model-url http://127.0.0.1:8080/v1 --model local-model
```

The example requires an already running model service; Ariadne does not install one. The UI binds only to `127.0.0.1`. Stage 2's `python -m ariadne inspect|export` can inspect a run's `evidence.sqlite` using the `receipt_id` in `manifest.json`.

## Size, public surface and tests

Physical Python lines include blanks/comments/docstrings, as in the prior stage reports.

| Production file | Lines |
| --- | ---: |
| Stage 2 total | 654 |
| `ask.py` | 258 |
| `provider.py` | 76 |
| `web.py` | 170 |
| **Stage 3 added / total** | **504 / 1,158** |

Stage 3 added **no direct or test dependency**; it uses existing Pydantic/RDFLib plus the standard library. New public surface: `ModelProvider`, `ModelError`, `ScriptedProvider`, `OpenAICompatibleProvider`; `AskRuntime.ask/inspect/artifact`; and `make_server` for the loopback UI. The curated profile is data outside the package core. `AskRuntime` returns a small status/result dictionary rather than introducing a future run-record hierarchy.

Run `PYTHONPATH=ariadne/src .build-venv/bin/python -m unittest discover -s ariadne/tests -q` from the workspace root. **94 tests pass:** 43 Stage 1, 39 Stage 2 and **12 Stage 3**. Stage 3 tests cover one-model/one-executor fast paths, direct versus contextual semantics against the independent fixture evaluator, named-role order, source/view and entity grounding, ambiguity/inferred constraints, model failure separation, proposal attacks, artifact content/expiry, HTTP adapter response parsing, and the UI handler/download path. They make no live model calls.

| Stage 3 exit criterion | Status |
| --- | --- |
| Known grounded question normally uses one model call, one executor call, zero probes | **Pass in scripted local tests.** No recon code exists. |
| Model proposes intent only; local validation preserves authority | **Pass.** Unknown fields, raw SPARQL, alternate endpoint/view, arbitrary path/capability/evidence/state fields, unsupported operators and invalid references fail before dispatch. |
| Material ambiguity or inferred constraint does not silently execute | **Pass for the curated synthetic cases.** Unqualified association and inferred origin return `needs_user`; a general natural-language entailment checker is not claimed. |
| Bounded provider and context | **Pass at the adapter boundary.** One curated context, 500-character question, 20 KB proposal, bounded HTTP timeout/response, no history/whole graph. Live model quality is unmeasured. |
| Validated result, deterministic English answer, inspectable/downloadable Ask artifacts | **Pass in scripted and handler tests.** Stage 2 retains and validates the exact query/result; the Stage 3 directory exposes them with expiry metadata. A live HTTP listener was unavailable in this sandbox. |
| No later modes or abstractions | **Pass.** No Explore, Documents, reusable profile, endpoint UI, token-rate stream, cleanup scheduler or second executor. |

## Reductions and next-stage cautions

No provider-neutral message object or general repair/retry framework was needed: the protocol returns plain text, and one local parser owns validity. No separate Answer model was added; Stage 2's `Answer` supports deterministic English rendering. No general cache, conversation history, retrieval system or recon lifecycle was added. The small cue/alias guard is a curated synthetic-domain gate, not proof that every stated span semantically entails its constraint. Stage 4 should keep this uncertainty visible rather than converting model claims or cue matches into reusable discoveries. For larger graphs, the Stage 2 full-snapshot receipt and this synthetic profile need a source-appropriate evidence strategy; they should not be generalized by copying them unchanged.
