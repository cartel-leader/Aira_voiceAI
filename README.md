# Aira

Aira is a browser-based voice prototype for a fictional Indian diagnostic lab. It supports a local audio check, a speech-triggered rehearsal, Hinglish conversation and simulated home collection. Use fictional details only. No real appointments, calls or medical advice.

## Run locally

On an Apple Silicon Mac, install Python 3.12, uv, Node.js 22.12 or later, npm, Make and the macOS Rishi voice. Run `make setup` to install locked dependencies, verify the LiveKit server download and generate local speech fixtures.

Choose one launcher, then open [localhost:8000](http://127.0.0.1:8000). Click **Start call** and allow microphone access. Use Ctrl+C to stop the launcher before changing modes.

| Command | What to expect |
| --- | --- |
| `make run` | A prepared greeting after the first microphone frame. No keys. |
| `make rehearsal` | Speak after **Listening** appears. Real Silero detection triggers a sample CBC and HbA1c exchange. Both captions and the voice reply are fixtures. No keys. |
| `make live` | Metered speech and text generation. Speak in Hindi, English or Hinglish after **Listening** appears. |
| `make lab` | Metered speech with local demo bookings. One ticket, up to six replies or 100 seconds. |

For live mode, create a private `.env` using the placeholders in `.env.example`. Set `SARVAM_API_KEY`. LiveKit runs locally. Sarvam handles microphone audio, conversation text and speech synthesis by default. To send conversation text to Gemini instead, also set `GEMINI_API_KEY` and run `make live LLM=gemini`. Only the selected text model runs. Recording is off in Aira. Check provider data policies and available credits before use.

`make live` issues one ticket per run and limits the session to 45 seconds or two replies. Generation waits for a committed user turn. Each reply has a 192-token generation budget and a 180-character speech limit. Neither launcher enforces a provider billing cap.

## Fictional lab

Use **`make demo-lab`** for a key-free terminal replay. It simulates turns and interruptions, checks that the database is empty until confirmation and prints the saved visit. Its temporary database is deleted on exit.

For an optional microphone test use `make lab` with the same keys as live mode. The worker uses local rules for familiar requests and can ask the selected text model to classify an ambiguous request. Only the worker can submit a validated change to the local API. Model output cannot authorize it.

1. Ask for your CBC and your mother's thyroid profile tomorrow at 8 AM. Give the demo postal PIN 110001 when asked.
2. Interrupt the read-back with “Ruko, mummy ka thyroid nahi, HbA1c. Aur 9 baje kar do.”
3. Wait for the full revised summary. Check both people and the new time. Say “confirm” by itself. A correction invalidates the earlier summary. If the slot is full, give another time and wait for the updated summary.

The demo catalog covers CBC, thyroid profile and HbA1c. Ask for a price, sample type, turnaround or administrative preparation details. Demo PINs 110001, 110002 and 400001 share one household slot per hour at 8, 9, 10 and 11 AM India time. Use today, tomorrow or DD/MM/YYYY.

For report readiness, rescheduling or cancellation, supply the demo booking reference and simulation code 2468. This public code only exercises the verification flow. New reports are pending. The ready state is simulated in tests. A callback saves a request locally without placing a call.

Lab mode keeps synthetic records in `.local/lab.sqlite` across restarts. A transaction rechecks capacity and the booking version, then stores the change and its receipt together. On a lost response the worker looks up that receipt. If the outcome remains unknown, say “check again” in the same call. Avoid submitting another booking.

## Audio path

```mermaid
flowchart LR
    B[React] -->|Request token| API[FastAPI]
    API -->|Room URL and grant| B
    B <-->|WebRTC| LK[LiveKit]
    LK <-->|Audio and events| W[Python AgentSession]
    W --> V[Silero VAD]
    W --> S[Saaras v3]
    V --> T[LiveKit turn detection]
    S --> P[Transcript and pause policy]
    P --> T
    T -->|Interrupt and trim playback| W
    T --> G[Sarvam 105B Conversations or Gemini 3.8 Flash]
    G -->|Complete phrases| A[Bulbul v4 Flash]
    T -->|Lab mode| D[Per-call draft and confirmation]
    D -->|Validated lab request| API
    API <-->|Bookings and receipts| DB[(Local SQLite)]
    API -->|Result| D
    D -->|Read-back or outcome| A
    A --> W
```

FastAPI issues a two-minute microphone and subscription grant for a new room. Keep the app on localhost. It lacks user authentication.

**Transcript** shows the current call. **Timing** separates browser connection and playback events from worker timings. The first worker audio frame precedes network delivery to the speaker. The speech estimate uses the larger of submitted and SDK-reported usage per service. It excludes text generation, credits and taxes. [Sarvam rates](https://www.sarvam.ai/api-pricing) and [Gemini rates](https://ai.google.dev/gemini-api/docs/pricing) can change.

## Turn handling

A final transcript ending in a partial PIN or digit group extends the usual 500 ms endpoint delay to 1.4 s. A completed six-digit sequence restores the ordinary delay. A booking prefix ending in a supported test name without numeric tokens gets 900 ms. Invalid postal digits clear the pending PIN and trigger a digit-by-digit request while retaining valid fields. This is a timing heuristic, not PIN validation.

[LiveKit](https://docs.livekit.io/agents/build/turns/) handles playout pauses, resumption and interruption. Short acknowledgements that start during the reply are filtered before turn commitment. The same words after a question are normal input and never authorize a write. A correction such as “haan ji, ruko” passes through. Speech detection can briefly pause playback before the words are known. Captions use synchronized output and the final transcript reflects LiveKit's estimate of played speech.

## Voice evaluation

Stop other Aira launchers first. After setup, run `make benchmark` with Chrome installed. It starts its own loopback rehearsal, sends generated audio through LiveKit and shuts down both launchers. `make benchmark-fast` skips Chrome. Both run without provider credentials. Local JSON and Markdown reports in `reports/` include per-case outcomes, failures, revision and versions.

```mermaid
flowchart LR
    Cases[Ten labelled scenarios] --> Text[Reference transcript and gap]
    Text --> Desk[Dialogue and disposable SQLite]
    Text --> End[Fixed and number-aware endpointing]
    Cases --> Audio[Generated speech and noise variants]
    Audio --> VAD[Silero segments]
    Clips[Separate scripted overlap clips] --> Chrome[Chrome and LiveKit rehearsal]
    Chrome --> Timing[Received audio windows]
    Audio -. Optional clean clips .-> STT[Saaras and transcript scoring]
```

- Eight development and two held-out scenarios are defined in `scripts/bench_cases.py`. Splits follow the source, including corrections and variants. Treat these small samples as regression checks. The transcript replay compares normalized drafts and actual stored visits. The gap experiment uses scripted pauses, independent of audio detection.
- VAD counts speech segments on generated speech, reduced volume and two simulated noise conditions. To contribute your own voice locally, run `make record-prompts` or `make record-prompts SPLIT=holdout`. Choose one split per speaker. Read only the provided fictional prompts. Consent and explicit retention are required. Delete the session directory under `recordings/` to withdraw. Only the local VAD check reads these clips.
- The browser compares the SDK default interruption duration with 64 ms at two offsets per probe. Real VAD and transport use scripted recognition, replies and PCM. An acknowledgement that resumes and finishes counts as preserved. The same browser audio clock measures the last active caller sample to first received reply and the scheduled interruption onset to the last active reply window. These are signal proxies. Percentiles use nearest rank. Missed stops and invalid trials are separate.
- **Metered, optional.** Check [Sarvam pricing](https://www.sarvam.ai/api-pricing) and available credits before `make benchmark-live` (one generated prompt) or `make benchmark-stt` (ten prompts plus three corrections). Each asks before sending, caps generated input at two minutes and uses the Sarvam key from `.env`. No recorded mic clips are sent. Transcripts are scored against the source text and passed to isolated dialogue tests with scripted confirmations. WER and CER use pooled edit counts after case, decimal digit and punctuation normalization. CER excludes spaces. Roman and Devanagari differences count as edits. Generated pronunciation can differ from the script.

For a separate metered comparison, `make benchmark-digits` replays only the development cases with numeric postal groups. It renders each postal digit as a separate English word and retains the original scoring labels. Compare task outcomes on matching source IDs. Unchanged corrections are also synthesized again, so provider variation may affect a pair.

After hangup, the timing panel measures time from room join to hangup, including reconnects. Live speech cost per connected minute divides the estimated speech charges by that duration. Model tokens are shown separately. Local hosting and LiveKit use no cloud minutes.

### Clarification replay and microphone checks

Run `make human-check` after `make record-prompts` to count speech segments across consenting local sessions. Wait for “Recording now”, read each line once and type `KEEP` only after capture stops. Each take lasts 16 seconds with a countdown. A stalled take stops after 20 seconds including mic startup. Press Enter to retry after a failure, or choose `r` after a completed take. Rerunning the command resumes at the first missing prompt across local sessions for that split. The local check never transcribes the speaker. Use the separate metered `make lab` flow for an interactive microphone test.

`make benchmark-repair` is a metered synthetic replay. It adds three separate scenarios and eight scripted clarification clips to the original thirteen. The worker consumes a clarification only when the dialogue requests that field. Compare `scripted_followups` with `with_repair` on the same transcripts. The old holdout has been inspected and is now a regression set. The fresh set is reported separately. The additional mapped edit count uses a small Hindi vocabulary and splits postal digits. Keep literal WER for comparison. Missing digits still count as errors.

## Checks

- `make check` runs lint, Python tests, TypeScript checks and a production build.
- `make vad` compares a synthetic clip, quiet and paused variants, silence and two generated noise samples.
- With the matching launcher running, use a second terminal for `make test-call` or `make test-rehearsal`. Both use Chrome without provider keys.
- With `make rehearsal` running, use `make test-interrupt` to replay overlapping synthetic audio, check partial history, redial in silence and force a local signalling reconnect. The stop measurement uses the browser audio clock from scheduled clip start to the last active remote sample window. Only VAD and transport are real in this replay. The recognizer and replies use fixtures.
- `make test-live` consumes the live ticket and can incur charges. It sends one synthetic utterance through Chrome. The reported signal timing uses the scheduled end of the clip and the first detected remote audio energy. It cannot establish physical speaker latency.

For an optional Cloud transport check, fill in the LiveKit variables and run `make cloud`. The prepared greeting uses a local worker and a [LiveKit Cloud room](https://livekit.io/pricing). This does not deploy the application.

## Operating limits and verification

The token endpoint allows eight starts in a rolling 60 seconds per launcher for checks and rehearsals. A rejected start returns HTTP 429 with a retry delay. Live and lab launchers retain the stricter one-ticket rule. These counters reset on restart and are local to one process. The worker allows 20 seconds to connect. Once connected, conversation deadlines are 75 seconds in rehearsal, 45 in live and 100 in lab mode. Token expiry only governs joining a room.

Ctrl+C or SIGTERM stops the local stack in reverse startup order. The launcher allows each service eight seconds to exit before terminating a stuck process group. Session teardown has separate limits for sending pending events and closing SDK resources. A call ending does not undo a committed booking.

GitHub Actions installs locked dependencies on Linux and runs `make check` and `make demo-lab` with no provider keys. The tests include repository privacy checks, mocked timeouts, concurrent requests and a disposable lab. Dependency installation needs network access. Apple speech fixtures and Chrome calls run separately on a Mac. To reproduce the browser checks, use a fresh clone and run `make setup`, `make check` and `make run`. In a second terminal run `make test-call`. Stop the launcher before switching to `make rehearsal` and `make test-rehearsal`.

## Hosting checklist

This prototype runs on loopback. A hosted installation needs the following changes before accepting callers.

1. Serve the production files from `web/dist` over HTTPS. Route only the status and token endpoints through the same origin. Require authentication, explicit trusted hosts and shared usage limits before issuing room grants. Keep service credentials outside the browser bundle.
2. Keep FastAPI on a single instance with persistent storage for the demo SQLite database. Replace the public demo verification code. Replace the worker's loopback lab URL with a private authenticated HTTPS endpoint. Restrict that route to the worker and provision the same worker secret at both services.
3. Package the Python 3.12 worker from a clean checkout with its locked dependencies and model assets. Configure the worker health listener for its host, configure live mode and supply credentials through the host's secrets manager. Replace the local single-use admission flag with a shared admission policy. Preserve the dispatch name `aira-check`. Follow the [LiveKit build guide](https://docs.livekit.io/deploy/agents/builds/) and [deployment quickstart](https://docs.livekit.io/deploy/agents/quickstart/). Never upload a development directory containing local data.
4. Verify health and dispatch on an isolated project. Check microphone permission, transcript, correction, one confirmed synthetic row, rejection of duplicate requests, timeout, hangup and redacted logs. Review consent, retention, spend limits and rollback before enabling wider access.
