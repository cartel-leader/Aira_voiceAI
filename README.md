# Aira

Aira is a browser-based voice prototype for a fictional diagnostic lab. The current version checks both directions of a WebRTC call. Once the worker receives a microphone frame, it plays a short greeting. The transcript shows that greeting. The app doesn't record or transcribe the caller.

## Run locally

The local setup targets Apple Silicon Macs. You'll need Python 3.12, uv, Node.js 22.12 or later, npm, Make and the Rishi voice in macOS.

```sh
make setup
make run
```

Open [localhost:8000](http://127.0.0.1:8000), click **Start call** and allow microphone access. Silence is enough to trigger the greeting. Click **End call** to release the mic. Press Ctrl+C in the terminal to stop the services.

The installer checks the LiveKit server download against a pinned checksum and generates the greeting on your Mac. Local calls need no API keys.

## How the call works

```mermaid
flowchart LR
    Browser[React] -->|Request a token| API[FastAPI]
    API -->|Room URL and token| Browser
    Browser <-->|WebRTC| Room[LiveKit]
    Room <-->|Audio| Worker[Python worker]
```

FastAPI issues a two-minute token for a new room and dispatches the worker. The browser can publish its microphone and subscribe to the reply. The worker streams mono PCM audio at 24 kHz in 20 ms frames.

The timing panel measures room connection and the browser's playback event from the initial click. Those times include the microphone prompt. The playback event can fire before the first audible word.

## Tests

```sh
make check
```

This runs lint, Python tests, TypeScript checks and a production build. For an end-to-end check, leave the local services running and run `make test-call` in a second terminal. It uses Chrome with a simulated microphone to check playback, redial, hangup, denied microphone access and token errors.

## Optional LiveKit Cloud connection

Copy `.env.example` to `.env` and fill in your LiveKit project credentials. Stop the local server before running `make cloud`. The worker and web app stay on your Mac while audio passes through LiveKit Cloud. [Usage charges may apply](https://livekit.io/pricing).

Keep the app on localhost. The token endpoint has no user authentication.
