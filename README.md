# Aira

Aira is a browser-based voice prototype for a fictional Indian diagnostic lab. It supports a local audio check, a speech-triggered rehearsal and an opt-in Hinglish conversation. Use fictional details only. Lab data, bookings and medical advice are unavailable.

## Run locally

On an Apple Silicon Mac, install Python 3.12, uv, Node.js 22.12 or later, npm, Make and the macOS Rishi voice. Run `make setup` to install locked dependencies, verify the LiveKit server download and generate local speech fixtures.

Choose one launcher, then open [localhost:8000](http://127.0.0.1:8000). Click **Start call** and allow microphone access. Use Ctrl+C to stop the launcher before changing modes.

| Command | What to expect |
| --- | --- |
| `make run` | A prepared greeting after the first microphone frame. No keys. |
| `make rehearsal` | Speak after **Listening** appears. Real Silero detection triggers a sample CBC and HbA1c exchange. Both captions and the voice reply are fixtures. No keys. |
| `make live` | Metered speech and text generation. Speak in Hindi, English or Hinglish after **Listening** appears. |

For live mode, create a private `.env` using the placeholders in `.env.example`. Set `SARVAM_API_KEY`. LiveKit runs locally. Sarvam handles microphone audio, conversation text and speech synthesis by default. To send conversation text to Gemini instead, also set `GEMINI_API_KEY` and run `make live LLM=gemini`. Only the selected text model runs. Recording is off in Aira. Check provider data policies and available credits before use.

The live launcher issues one ticket per run and limits the session to 45 seconds or two replies. Generation waits for a committed user turn. Each reply has a 192-token generation budget and a 180-character speech limit. These safeguards do not enforce a provider billing cap.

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
