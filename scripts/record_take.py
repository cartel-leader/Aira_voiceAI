"""One microphone take in a disposable process. Only PCM goes after the ready byte."""

import sys


def capture(rate, seconds):
    import sounddevice as sd

    with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16") as mic:
        sys.stdout.buffer.write(b"R")
        sys.stdout.buffer.flush()
        for _ in range(seconds * 10):
            pcm, missed = mic.read(rate // 10)
            if missed:
                return 1
            sys.stdout.buffer.write(pcm)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(capture(int(sys.argv[1]), int(sys.argv[2])))
    except KeyboardInterrupt:
        sys.exit(130)
