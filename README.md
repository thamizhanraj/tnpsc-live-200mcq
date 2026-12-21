# tnpsc-live-200mcq (9:16 Vertical Manual Live Stream)

Manual-trigger **YouTube Vertical Live (9:16) MCQ Test Engine** for **THAMIZHAN RAJ ACADEMY (`@thamizhanraj`)**, built with **Python**, **Pillow**, **FFmpeg rawvideo piping**, **pytchat**, and **GitHub Actions**.

## Features
- **Manual run (no cron schedule):** Click **Actions → TNPSC Live Stream (Manual 9:16 Vertical) → Run workflow** and type any `question_limit` (default `500`).
- **Higher question limit:** Supports up to **~1,000–1,150 MCQs per run** inside GitHub Actions' 6-hour max job limit (`timeout-minutes: 340`):
  - `200` MCQs ≈ **57 mins**
  - `500` MCQs ≈ **2 hrs 22 mins**
  - `1,000` MCQs ≈ **4 hrs 44 mins**
- **Vertical 9:16 Mobile Layout (720×1280 @ 24 fps):** Dark maroon (`#260D19`), navy blue accent panels, bright yellow highlights, crisp white text, stacked A/B/C/D cards, and a compact 2×5 Top 10 leaderboard.
- **Dual-font Tamil + Latin rendering:** `NotoSansTamil-Bold.ttf` (RAQM shaping) for Tamil runs + `NotoSans-Bold.ttf` for English/UI runs with pixel-width wrapping.
- **Exact timing & audio:**
  - `15s` Intro slide (`assets/slides/intro_15s.png` or auto-generated 9:16 fallback)
  - Per MCQ: `12s` countdown (`tick_tock.wav`) + `5s` answer reveal (`chime.wav`)
  - `15s` Outro slide (`assets/slides/outro_15s.png` or auto-generated 9:16 fallback)
- **Live Chat Leaderboard:** Background `pytchat` thread parses `A / B / C / D` during the 12s countdown, blocks duplicate answers per user per question, awards points, and auto-reconnects on disconnects.

## Local Testing (`--test` Mode)
```bash
pip install -r requirements.txt
python stream.py --test
```
Custom question limit in live mode:
```bash
python stream.py --limit 500
```

## GitHub Actions Setup
1. Push this folder to a GitHub repository.
2. Add repository secrets under **Settings → Secrets and variables → Actions**:
   - `YOUTUBE_STREAM_KEY`
   - `YOUTUBE_VIDEO_ID`
3. Whenever you want to go live, open **Actions → Run workflow**, enter your `question_limit` (e.g., `500` or `1000`), and click **Run**.
