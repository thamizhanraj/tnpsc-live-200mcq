# TNPSC Live MCQ Streamer — White Theme & 4-Layer Live Chat

**THAMIZHAN RAJ ACADEMY (`@thamizhanraj`)**

Automated YouTube Live MCQ streaming engine with a clean **White Broadcast Theme**, smooth entrance/countdown/reveal animations, and a **4-layer resilient live chat listener**.

## Features Added
- **White Broadcast Theme**: Porcelain white background with subtle dot grid, crisp royal-blue header, gold accents, soft drop shadows, and high-contrast Tamil/Latin typography.
- **Smooth Animations**:
  - Question card slide-in animation
  - Staggered option card entrance (A -> B -> C -> D)
  - Smooth color-shifting countdown progress bar (Blue -> Amber -> Red)
  - Correct answer pop & green highlight badge
  - Blinking LIVE indicator + active chat backend status badge
  - Live chat ticker at the bottom of the Top 10 Leaderboard
- **4-Layer Live Chat Fallback** (if `pytchat` fails, it automatically switches):
  1. `chat-downloader` (primary, reliable & no quota)
  2. `pytchat` (secondary)
  3. Direct **YouTube Innertube** HTTP fallback (pure Python stdlib, no extra library needed)
  4. **YouTube Data API v3** (optional, set `YOUTUBE_API_KEY` env var)

## Local Test / Preview (No YouTube Stream Needed)
1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Make sure `ffmpeg` is installed on your computer.
3. Run the local preview:
   - **Windows**: Double-click `run_local_test.bat`
   - **Mac / Linux**: `chmod +x run_local_test.sh && ./run_local_test.sh`
   - **Or manually**:
     ```bash
     python stream.py --test --ratio 16:9
     ```
   This renders `test_preview.mp4` (3 questions + dummy Tamil leaderboard) without touching `used_questions.json`.

## Live Streaming with Chat
```bash
export YOUTUBE_STREAM_KEY="your-stream-key"
export YOUTUBE_VIDEO_ID="your-video-id-or-full-youtube-url"
# Optional fallback API key:
# export YOUTUBE_API_KEY="your-youtube-data-api-v3-key"

python stream.py --ratio 16:9 --limit 500 --chat-backend auto
```

Available `--chat-backend` options: `auto`, `chat-dl`, `pytchat`, `innertube`, `api`.
