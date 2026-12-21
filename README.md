# tnpsc-live-200mcq

Automated daily YouTube Live quiz for **THAMIZHAN RAJ ACADEMY** ([@thamizhanraj](https://youtube.com/@thamizhanraj)):
200 TNPSC Tamil MCQs, a live Top-10 leaderboard fed by chat answers, rendered with **Python + Pillow**, encoded by **FFmpeg**, scheduled by **GitHub Actions**. No human faces, no webcam - everything is generated.

## Show format (~58 minutes)

| Segment | Length | Details |
|---|---|---|
| Intro | 15 s | `assets/slides/intro_15s.png` (generated fallback if missing) |
| Per question (x200) | 12 s + 5 s | countdown with shrinking bar + `tick_tock.wav`, then answer reveal (correct option green/yellow) + `chime.wav` |
| Outro | 15 s | `assets/slides/outro_15s.png` (generated fallback if missing) |

Video: 1280x720, 24 fps, `libx264 -preset veryfast`, yuv420p, ~2.5 Mbps, 2-second keyframes. Audio: AAC 128k, 48 kHz.

## Project layout

```
.github/workflows/live_stream.yml   daily 8 PM IST schedule + manual run
assets/fonts/                       NotoSansTamil-Bold.ttf
assets/sounds/                      tick_tock.wav, chime.wav
assets/slides/                      intro_15s.png, outro_15s.png
questions/master_questions.json     question bank
used_questions.json                 IDs already streamed (auto-updated)
stream.py                           the whole pipeline
requirements.txt
```

## Setup

1. **Push** this folder to a GitHub repo.
2. **Add assets** (see the README in each `assets/` subfolder). All are optional for `--test`; the stream falls back to silent audio and generated slides, but **the Tamil font is strongly recommended** (a copy of Noto Sans Tamil Bold, SIL OFL, is included for convenience).
3. **YouTube Studio -> Create -> Go live -> Stream**: copy the **Stream key**. Turn on *Enable auto-start / auto-stop* so the broadcast goes live when FFmpeg connects.
4. **GitHub -> Settings -> Secrets and variables -> Actions -> New repository secret**:
   - `YOUTUBE_STREAM_KEY` - the stream key.
   - `YOUTUBE_VIDEO_ID` - the 11-character ID of the live broadcast (`youtube.com/watch?v=<ID>`), used by the chat reader.
     If you create a new broadcast every day, update this secret (or use a persistent/reusable broadcast); if it is empty or wrong the stream still runs, just without the chat leaderboard.
5. **Settings -> Actions -> General -> Workflow permissions**: allow *Read and write* (the workflow also requests `contents: write`).
6. The workflow runs daily at `30 14 * * *` UTC (8:00 PM IST). GitHub cron can start several minutes late, so schedule the YouTube broadcast a little after 8:00 PM or rely on auto-start. Run it manually anytime from the **Actions** tab (*Run workflow*).

## Local testing

```bash
sudo apt-get install ffmpeg libraqm0 libfribidi0      # Linux; install FFmpeg on macOS with brew
pip install -r requirements.txt
python -m py_compile stream.py
python stream.py --test                                # -> test_preview.mp4 (~81 s)
```

`--test` picks 3 questions, writes `test_preview.mp4` (`-movflags +faststart`) as fast as possible instead of streaming, skips `pytchat`, shows a dummy Tamil Top-10 leaderboard, and **never touches `used_questions.json`**.

Normal mode (`python stream.py`) needs `YOUTUBE_STREAM_KEY`; it picks 200 random unused questions, streams in real time to `rtmp://a.rtmp.youtube.com/live2/<key>`, runs the chat listener in a background thread, and saves used IDs at the end (also when interrupted or on a crash). `--count N` changes the number of questions.

## Question format

`questions/master_questions.json` is a JSON array:

```json
{
  "id": 6,
  "subject": "பொதுத் தமிழ்",
  "question": "...",
  "options": ["...", "...", "...", "..."],
  "answer": "B",
  "source": "TNPSC Group 4 - ..."
}
```

`id` must be unique, there must be exactly 4 options, and `answer` is `A`-`D`. Invalid entries are skipped with a log message. The 5 included questions are samples - **verify every answer against official sources before going live**, and add at least 200 for a full show. If fewer than 200 unused questions remain the show is shorter; when none remain, the cycle resets automatically.

## Chat leaderboard rules

- A comment counts only if it is just a choice: `A`, `b`, `(C)`, `d.` - case-insensitive. "I think B" is ignored.
- It must be posted during the question's 12-second countdown plus a latency allowance (`CHAT_GRACE_SECONDS`, default 4 - viewers see the stream a few seconds late; keep it under 5).
- Only the **first** answer per viewer per question counts (changing your answer is ignored).
- Correct answer = 10 points + up to 10 speed-bonus points. The leaderboard (Top 10, by score) refreshes every second.
- If YouTube chat disconnects, the listener retries with back-off (5 s up to 60 s); the stream is never affected.

## Notes and troubleshooting

- **Tamil looks broken (vowel signs misplaced):** Pillow needs RAQM. On Linux install `libraqm0 libfribidi0 libharfbuzz0b` (the workflow does). `stream.py` logs a warning if RAQM is unavailable.
- **Performance:** only the progress bar is redrawn per frame; the rest is cached per second, so a 2-core runner has plenty of headroom (~100 fps locally).
- **YouTube shows "no data":** check the stream key, and that the channel is enabled for live streaming (first-time verification takes up to 24 hours).
- **Runner minutes:** a 58-minute daily run uses ~1,750 min/month; public repos are free, private repos on the free plan get 2,000 min/month.
