# Sounds

Place these two files here (WAV, 16-bit PCM, any sample rate / mono or stereo):

| File            | Used for                                   | Length |
|-----------------|--------------------------------------------|--------|
| `tick_tock.wav` | 12-second countdown (looped/trimmed to fit) | ~12 s  |
| `chime.wav`     | 5-second answer reveal                      | 1-5 s  |

If a file is missing, `stream.py` automatically uses silent audio so the stream never crashes.
