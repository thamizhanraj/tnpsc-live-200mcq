# Sounds Directory

Place your audio files in this folder (PCM WAV format recommended, 44100 Hz):

- `tick_tock.wav` — Played (looped/trimmed to exactly 12 seconds) during each question's countdown window.
- `chime.wav` — Played (trimmed/padded to exactly 5 seconds) during each question's answer reveal.

> **Fallback behavior:** If either WAV file is missing, `stream.py` automatically generates clean silent fallback audio so `--test` and live runs never crash.
