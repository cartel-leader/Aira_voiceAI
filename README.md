<div align="center">

# Aira

**A real-time Hinglish voice receptionist for a fictional diagnostic lab**

[![Offline checks](https://github.com/cartel-leader/Aira_voiceAI/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/cartel-leader/Aira_voiceAI/actions/workflows/check.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-27628B?logo=python&logoColor=white)](pyproject.toml)
[![LiveKit Agents](https://img.shields.io/badge/LiveKit-Agents-5B43B7)](aira/worker.py)
[![FastAPI](https://img.shields.io/badge/FastAPI-API-087F73?logo=fastapi&logoColor=white)](aira/api.py)
[![React and TypeScript](https://img.shields.io/badge/React-TypeScript-18364D?logo=react)](web/src/main.tsx)

[**Run the demo**](#demo-command) · [Follow a call](#architecture) · [See the results](#results)

</div>

## Problem

> **Caller** — “Kal subah 8 baje mera CBC aur mummy ka thyroid profile ghar pe karwana hai.”<br>
> **During the read-back** — “Haan ji… ruko, mummy ka thyroid nahi, HbA1c. Aur 9 baje kar do.”

A caller just changed two details while the receptionist was speaking. Which test belongs to whom? Did “haan ji” authorize the original booking? What if 9 AM fills up before the caller confirms?

A fluent reply can hide an incorrect write. The most useful check is the row that actually lands in the database.

## Solution

Aira stops the old reply, keeps the caller’s CBC, replaces only the mother’s test and checks the new slot. It asks for a fresh confirmation after the revised summary finishes playing.

| Visit detail | First proposal | After interruption |
| :--- | :--- | :--- |
| Caller | CBC | CBC |
| Mother | Thyroid profile | **HbA1c** |
| Home collection | 8 AM IST | **9 AM IST** |
| Stored visits | 0 | **0 until confirmation, then 1** |

- **Listen through pauses.** A partial postal PIN extends the usual 500 ms end-of-turn delay to 1.4 s. A complete six-digit sequence restores the normal delay.
- **Separate acknowledgement from consent.** An overlapping “haan ji” can let the reply continue. A correction invalidates the old proposal. Only an explicit confirmation of the current, completed read-back can authorize a change.
- **Recover a lost response.** SQLite saves the booking and its receipt in one transaction. If the response times out, the worker checks the receipt before reporting an outcome.

## Architecture

```mermaid
flowchart TD
    B["Browser · React + TypeScript"] <-->|WebRTC audio| L["LiveKit room"]
    B -->|Request a scoped token| F["FastAPI"]
    L <-->|Audio and captions| W["Python voice worker"]
    W --> V["Silero · speech activity"]
    W --> S["Saaras v3 · transcript"]
    V --> T{"Turn policy"}
    S --> T
    T -->|Conversation| M["Sarvam 105B or Gemini"]
    T -->|Lab request| D["Draft, validation and consent"]
    D <--> F
    F <-->|Visits and receipts| Q[("SQLite")]
    M --> A["Bulbul v4 Flash · speech"]
    D --> A
    A --> W
    classDef voice fill:#12344B,color:#FFFFFF,stroke:#4585A7
    classDef action fill:#075F55,color:#FFFFFF,stroke:#3EAC99
    class B,L,W,V,S,A voice
    class D,F,Q action
```

The diagram shows the **live** path. FastAPI signs a two-minute room grant and handles lab operations. Microphone audio travels through LiveKit. Familiar lab requests use Python rules. For ambiguous requests, a model can suggest an intent. The application owns validation and writes. The worker authenticates lab requests with a private token and sends complete phrases to speech synthesis.

| Follow the code | Decision to inspect |
| :--- | :--- |
| [Browser](web/src/call.ts) → [worker](aira/worker.py) | How does a call join, reconnect and release the mic? |
| [Turn policy](aira/turns.py) → [streaming](aira/streaming.py) | Which pauses count as a turn end? How are late audio chunks discarded? |
| [Spoken details](aira/details.py) → [dialogue](aira/dialog.py) → [playback](aira/lab_voice.py) | What survives a correction? When is confirmation valid? |
| [Lab client](aira/lab_client.py) → [SQLite](aira/lab.py) | How do retries and two callers competing for one slot behave? |

## Demo Command

From the repository root on an **Apple Silicon Mac**, run

```bash
make demo
```

Install Python 3.12, uv, Node.js 22.12+, npm, Make and the macOS Rishi voice first. The first launch needs internet access for dependencies and the checksum-verified LiveKit binary. Subsequent launches reuse installed assets. **No API key or provider credits are needed for this command.**

1. **Watch the terminal.** A scripted Hinglish conversation runs against a temporary database. Look for the final SQLite row with CBC, HbA1c and hour `9`. The replay verifies zero writes before confirmation and removes its database on exit.
2. **Try the browser.** The launcher opens [localhost:8000](http://127.0.0.1:8000). Click **Start call**, allow the microphone and wait for **Listening**. Say “CBC aur HbA1c ke baare mein bataiye.” Open **Transcript** and **Timing**.
3. **Stop the demo.** Click **End call**, then press **Ctrl+C** in the terminal. The local stack shuts down. Use `AIRA_NO_BROWSER=1 make demo` to open the page manually.

> [!NOTE]
> The browser rehearsal uses real microphone activity, Silero and WebRTC with a fixed transcript and sample reply. The terminal booking replay is a separate check. For a caller’s actual words to drive a booking, use the optional live mode below.

<details>
<summary><strong>Optional · Live Hinglish booking with Sarvam credits</strong></summary>

Create a private `.env` using [the template](.env.example) and set `SARVAM_API_KEY`. Stop the rehearsal first. Run `make demo MODE=lab` and type `LIVE` only if you accept metered use. The launcher allows one ticket, six replies or 100 seconds. These limits do not enforce a billing cap.

1. Ask for your CBC and your mother’s thyroid profile tomorrow at 8 AM. Give fictional PIN `110001`.
2. Interrupt with “Ruko, mummy ka thyroid nahi, HbA1c. Aur 9 baje kar do.”
3. Wait for the complete corrected summary and say “Confirm.” If the slot is full, pick another available time and verify the new summary.

Sarvam receives microphone audio and synthesis text. Ambiguous requests can send the current utterance for classification. Live demo bookings persist in `.local/lab.sqlite`. Recording is disabled in Aira. Check [provider rates](https://www.sarvam.ai/api-pricing) and data policies before use. Only use fictional details.

</details>

<details>
<summary><strong>Other modes, lab fixtures and troubleshooting</strong></summary>

| Command | Behaviour |
| :--- | :--- |
| `make setup` | Refresh dependencies, local server and synthetic audio. |
| `make run` | Play a greeting after the first mic frame. |
| `make rehearsal` | Launch the browser rehearsal after setup. |
| `make demo-lab` | Run only the terminal booking replay. |
| `make live` | Metered open conversation with Sarvam, two replies or 45 seconds. |
| `make lab` | Start the metered lab directly after setup. |
| `make share-demo` | Requires a deployed `aira-demo` worker, LiveKit credentials and `.local/cli/cloudflared`. Type `SHARE`. The launcher checks the code form and locked API locally and over HTTPS. It retries failed connections automatically. If the Mac cannot reach a connected tunnel, open the full `Phone check` link on mobile data. Aira waits for that page request before displaying the code in the terminal. Send the 10-digit code separately. Only the first browser to enter it can use the demo. One ticket per launch, 10-minute window. Keep the Mac awake. End the call before Ctrl+C. Cloud and speech charges may apply. |
| `make cloud` | Optional Cloud transport check with a local worker and greeting. Requires LiveKit credentials and can consume cloud minutes. |

For the direct live launchers, set `GEMINI_API_KEY` and append `LLM=gemini` to use Gemini for text generation. Sarvam continues to handle speech. The default model is Sarvam 105B Conversations. Each open conversation reply has a 192-token generation budget and 180-character speech limit.

The catalog covers CBC, thyroid profile and HbA1c. Demo PINs `110001`, `110002` and `400001` share one household slot per hour at 8, 9, 10 and 11 AM IST. Use today, tomorrow or DD/MM/YYYY. Report status, changes and cancellation require the demo reference and simulation code `2468`. A callback stores a local request. If a write outcome is uncertain, say “check again” in the same call.

Run one launcher at a time. Check TCP ports 8000, 8081, 7880 and UDP 7882. For checks and rehearsals, eight starts are allowed per rolling minute per launcher. HTTP 429 includes a retry delay. Live mode requires a restart for another ticket. The connection timeout is 20 seconds on the worker. Rehearsal runs for up to 75 seconds.

</details>

## Results

**Local regression checks** · Small, labelled experiments on fictional inputs. Browser timings use received audio energy on a single browser clock. They exclude physical speaker playback.

| What was measured | Observed | Scope |
| :--- | ---: | :--- |
| Scripted task completion | **10/10** | Reference text and isolated SQLite databases |
| Premature turn endings | **6/6 → 0/6** | Fixed vs adaptive policy on the same scripted pauses |
| Speech activity detected | **40/40** | 10 generated clips and 30 variants |
| Task completion with clarification | **7/10 → 9/10** | Same synthetic STT cases before and after scripted follow-ups. Separate fresh set scored 2/3 |
| Interruption stop, P50 | **694 → 229 ms** | Default vs 64 ms threshold, two interruptions per setting in one matched replay |
| Non-tool reply, P50 / P95 | **1,636 / 1,682 ms** | Four tuned trials. Median missed the 1,000 ms goal |

A separate interruption check measured 292 ms. Timing varies across runs. The small samples cannot establish population-level latency or human transcription accuracy.

<details>
<summary><strong>Reproduce the checks and understand the measurements</strong></summary>

- `make check` runs Ruff, Python tests, TypeScript checks and a production build. Linux CI also runs the disposable booking replay.
- After setup, stop other launchers and run `make benchmark` with Chrome installed. Use `make benchmark-fast` to skip Chrome. Both are provider-free. Local reports include configuration, revision, scenario counts and failures.
- [Labelled cases](scripts/bench_cases.py) group each source and its variants together. The eight development and two originally held-out examples are now regression cases. [Browser scoring](scripts/bench_replay.py) separates missed stops, false stops and invalid probes. Percentiles use nearest rank.
- `make vad` tests generated audio. `make record-prompts` records consented local examples. Use one split per speaker, optionally `SPLIT=holdout`. A take lasts 16 seconds, with a 20-second device deadline. Type `KEEP` to retain a take. Rerun to resume. Delete the local session to withdraw. `make human-check` counts speech segments without transcription or upload.
- In a second terminal, use `make test-call` with the greeting launcher, or `make test-rehearsal` and `make test-interrupt` with rehearsal. Chrome uses generated input to exercise playback, hangup, redial and reconnect.
- **Metered tests** use synthetic speech. `make test-live` uses the live ticket. `make benchmark-live`, `make benchmark-stt`, `make benchmark-digits` and `make benchmark-repair` exercise one prompt, the STT suite, spoken digits and clarification respectively. WER and CER count edits against reference text. Script differences can inflate literal errors.
- The timing panel separates worker output from browser playback. Speech cost uses the larger of submitted and SDK-reported usage per service, divided by connected minutes for the per-minute estimate. It excludes text generation, credits, taxes and hosting.

</details>

## Why this matters

The caller can change their mind mid-sentence without creating two appointments. **An interrupted or outdated summary cannot authorize a booking.** [Dialogue tests](tests/test_dialog.py) exercise corrections and [storage tests](tests/test_lab.py) exercise capacity and lost responses.

This is a local prototype for fictional visits. It provides no clinical advice, real appointments or telephone transfers. Public hosting would require real authentication, shared usage limits, persistent storage, private worker access, consent and retention controls, and separate hosted validation.
