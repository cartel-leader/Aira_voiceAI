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

A final transcript ending in a partial PIN or digit group extends the usual 500 ms endpoint delay to 1.4 s. A completed six-digit sequence restores the ordinary delay. This is a timing heuristic, not PIN validation.

[LiveKit](https://docs.livekit.io/agents/build/turns/) handles playout pauses, resumption and interruption. Short acknowledgements that start during the reply are filtered before turn commitment. The same words after a question are normal input and never authorize a write. A correction such as “haan ji, ruko” passes through. Speech detection can briefly pause playback before the words are known. Captions use synchronized output and the final transcript reflects LiveKit's estimate of played speech.

## Checks

- `make check` runs lint, Python tests, TypeScript checks and a production build.
- `make vad` compares a synthetic clip, quiet and paused variants, silence and two generated noise samples.
- With the matching launcher running, use a second terminal for `make test-call` or `make test-rehearsal`. Both use Chrome without provider keys.
- With `make rehearsal` running, use `make test-interrupt` to replay overlapping synthetic audio, check partial history, redial in silence and force a local signalling reconnect. The stop measurement uses the browser audio clock from scheduled clip start to the last active remote sample window. Only VAD and transport are real in this replay. The recognizer and replies use fixtures.
- `make test-live` consumes the live ticket and can incur charges. It sends one synthetic utterance through Chrome. The reported signal timing uses the scheduled end of the clip and the first detected remote audio energy. It cannot establish physical speaker latency.

For an optional Cloud transport check, fill in the LiveKit variables and run `make cloud`. The prepared greeting uses a local worker and a [LiveKit Cloud room](https://livekit.io/pricing). This does not deploy the application.
