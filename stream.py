#!/usr/bin/env python3
"""
THAMIZHAN RAJ ACADEMY (@thamizhanraj)
Automated TNPSC Live Stream Engine — White Theme, Smooth Animations & 4-Layer Live Chat Fallback
(Python + Pillow + FFmpeg + chat-downloader / pytchat / YouTube Innertube / YouTube Data API v3)
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, features

# ---------------------------------------------------------------------------
# Configuration & Constants
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
QUESTIONS_PATH = BASE_DIR / "questions" / "master_questions.json"
USED_QUESTIONS_PATH = BASE_DIR / "used_questions.json"

FONT_PRIMARY_PATH = BASE_DIR / "assets" / "fonts" / "NotoSansTamil-Bold.ttf"
SOUND_TICK_PATH = BASE_DIR / "assets" / "sounds" / "tick_tock.wav"
SOUND_CHIME_PATH = BASE_DIR / "assets" / "sounds" / "chime.wav"
SLIDE_INTRO_PATH = BASE_DIR / "assets" / "slides" / "intro_15s.png"
SLIDE_OUTRO_PATH = BASE_DIR / "assets" / "slides" / "outro_15s.png"

WIDTH, HEIGHT = 1280, 720
FPS = 24
SAMPLE_RATE = 44100

INTRO_SECONDS = 12
COUNTDOWN_SECONDS = 15
REVEAL_SECONDS = 8
OUTRO_SECONDS = 12

DEFAULT_QUESTION_LIMIT = 500
TEST_QUESTION_COUNT = 3
POINTS_PER_CORRECT = 1

BRAND_NAME = "THAMIZHAN RAJ ACADEMY"
BRAND_HANDLE = "@thamizhanraj"

# ---------------------------------------------------------------------------
# Modern Clean WHITE Theme Palette
# ---------------------------------------------------------------------------
COLOR_BG = (248, 250, 252)            # #F8FAFC Soft porcelain white
COLOR_BG_ALT = (239, 246, 255)        # #EFF6FF Subtle cool-blue tint
COLOR_SURFACE = (255, 255, 255)       # #FFFFFF Pure crisp white card
COLOR_BORDER = (226, 232, 240)        # #E2E8F0 Clean slate border
COLOR_BORDER_STRONG = (203, 213, 225) # #CBD5E1 Card outline
COLOR_SHADOW = (226, 232, 240)        # Soft drop shadow

COLOR_PRIMARY = (30, 58, 138)         # #1E3A8A Royal Navy Blue
COLOR_PRIMARY_LIGHT = (37, 99, 235)   # #2563EB Vibrant Blue
COLOR_PRIMARY_SOFT = (219, 234, 254)  # #DBEAFE Light Blue badge bg
COLOR_ACCENT = (245, 158, 11)         # #F59E0B Warm Gold/Amber
COLOR_ACCENT_SOFT = (254, 243, 199)   # #FEF3C7 Soft Gold bg

COLOR_TEXT_DARK = (15, 23, 42)        # #0F172A Crisp deep slate text
COLOR_TEXT_BODY = (51, 65, 85)        # #334155 Comfortable dark gray
COLOR_TEXT_MUTED = (100, 116, 139)    # #64748B Muted metadata text

COLOR_GREEN = (22, 163, 74)           # #16A34A Reveal correct green
COLOR_GREEN_SOFT = (220, 252, 231)    # #DCFCE7 Soft green reveal card
COLOR_GREEN_BORDER = (34, 197, 94)    # #22C55E Reveal border
COLOR_GREEN_DARK = (21, 128, 61)      # #15803D Dark green text

COLOR_RED = (220, 38, 38)             # #DC2626 Low-time alert red
COLOR_RED_SOFT = (254, 226, 226)      # #FEE2E2 Soft red alert bg
COLOR_BAR_BG = (226, 232, 240)        # Progress bar track
COLOR_WHITE = (255, 255, 255)

# Regex patterns for flexible answer parsing (e.g., "1 A", "Q12 B", "A", "option b", "1.c")
ANSWER_WITH_QNUM_REGEX = re.compile(
    r"^\s*(?:q(?:uestion)?\s*|#\s*)?(\d{1,4})\s*[\)\.\:\-\s]*(?:option\s*)?([a-dA-D])\s*[\)\.\:\-]?\s*$",
    re.IGNORECASE,
)
ANSWER_ONLY_REGEX = re.compile(
    r"^\s*(?:option\s*)?([a-dA-D])\s*[\)\.\:\-]?\s*$",
    re.IGNORECASE,
)
TAMIL_RUN_REGEX = re.compile(r"([\u0B80-\u0BFF]+)")
CITE_TAG_REGEX = re.compile(r"\s*\[cite:[^\]]*\]")

HAS_RAQM = bool(features.check("raqm"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("tnpsc-live")


def clean_display_text(text: object) -> str:
    """Strip stray [cite: ...] tags and collapse redundant whitespace."""
    return " ".join(CITE_TAG_REGEX.sub("", str(text or "")).split())


def normalize_options(options: object) -> Dict[str, str]:
    """Accept both dict {'A': ...} and list [opt1, opt2, opt3, opt4] formats."""
    keys = ["A", "B", "C", "D"]
    if isinstance(options, dict):
        return {k: clean_display_text(options.get(k, "")) for k in keys}
    if isinstance(options, list):
        return {keys[i]: clean_display_text(options[i]) if i < len(options) else "" for i in range(4)}
    return {k: "" for k in keys}


def extract_video_id(raw: str) -> str:
    """Accept a raw 11-char video ID or a full YouTube URL."""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"(?:v=|youtu\.be/|live/|embed/)([A-Za-z0-9_-]{11})", s)
    if m:
        return m.group(1)
    return s


# ---------------------------------------------------------------------------
# Easing functions for smooth animations
# ---------------------------------------------------------------------------
def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


# ---------------------------------------------------------------------------
# Dual-Font System (Tamil + Latin) & Mixed-Script Rendering
# ---------------------------------------------------------------------------
def resolve_tamil_font_path() -> Optional[Path]:
    candidates = [
        FONT_PRIMARY_PATH,
        Path("/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansTamil-Bold.otf"),
        Path("/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def resolve_latin_font_path() -> Optional[Path]:
    candidates = [
        BASE_DIR / "assets" / "fonts" / "NotoSans-Bold.ttf",
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def load_font(font_path: Optional[Path], size: int) -> ImageFont.ImageFont:
    if font_path is not None:
        kwargs = {}
        if HAS_RAQM:
            kwargs["layout_engine"] = ImageFont.Layout.RAQM
        try:
            return ImageFont.truetype(str(font_path), size=size, **kwargs)
        except Exception:
            try:
                return ImageFont.truetype(str(font_path), size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def split_mixed_runs(text: str) -> List[Tuple[str, bool]]:
    """Split text into [(segment, is_tamil), ...]."""
    runs: List[Tuple[str, bool]] = []
    pos = 0
    for m in TAMIL_RUN_REGEX.finditer(text):
        if m.start() > pos:
            runs.append((text[pos:m.start()], False))
        runs.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        runs.append((text[pos:], False))
    return runs


def measure_mixed_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
) -> float:
    total = 0.0
    for seg, is_ta in split_mixed_runs(text):
        font = tamil_font if is_ta else latin_font
        try:
            total += draw.textlength(seg, font=font)
        except Exception:
            bbox = draw.textbbox((0, 0), seg, font=font)
            total += float(bbox[2] - bbox[0])
    return total


def draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    xy: Tuple[float, float],
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
    fill: Tuple[int, int, int],
    anchor: str = "la",
) -> None:
    x, y = xy
    if anchor.startswith("m"):
        x -= measure_mixed_width(draw, text, tamil_font, latin_font) / 2.0
    elif anchor.startswith("r"):
        x -= measure_mixed_width(draw, text, tamil_font, latin_font)

    cur_x = x
    for seg, is_ta in split_mixed_runs(text):
        font = tamil_font if is_ta else latin_font
        draw.text((cur_x, y), seg, font=font, fill=fill, anchor="l" + anchor[1] if len(anchor) > 1 else "la")
        try:
            cur_x += draw.textlength(seg, font=font)
        except Exception:
            bbox = draw.textbbox((0, 0), seg, font=font)
            cur_x += float(bbox[2] - bbox[0])


def wrap_mixed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 4,
) -> List[str]:
    words = text.split()
    if not words:
        return [""]
    lines: List[str] = []
    current = words[0]
    for w in words[1:]:
        candidate = f"{current} {w}"
        if measure_mixed_width(draw, candidate, tamil_font, latin_font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = w
            if len(lines) >= max_lines - 1:
                break
    lines.append(current)
    # If remaining words were cut off, append ellipsis safely
    used_words = sum(len(ln.split()) for ln in lines)
    if used_words < len(words):
        last = lines[-1]
        while last and measure_mixed_width(draw, last + "…", tamil_font, latin_font) > max_width:
            last = " ".join(last.split()[:-1])
        lines[-1] = (last + "…") if last else words[used_words - 1][:12] + "…"
    return lines


# ---------------------------------------------------------------------------
# Audio Helpers (PCM 16-bit mono @ 44100 Hz)
# ---------------------------------------------------------------------------
def _synthesize_tick_tock(duration_s: float = 0.08, freq_hz: float = 1050.0) -> np.ndarray:
    t = np.linspace(0.0, duration_s, int(SAMPLE_RATE * duration_s), endpoint=False)
    env = np.exp(-t * 45.0)
    wave_data = 0.22 * np.sin(2.0 * np.pi * freq_hz * t) * env
    return (wave_data * 32767.0).astype(np.int16)


def _synthesize_chime(duration_s: float = 0.65) -> np.ndarray:
    t = np.linspace(0.0, duration_s, int(SAMPLE_RATE * duration_s), endpoint=False)
    env = np.exp(-t * 4.5)
    sig = (
        0.22 * np.sin(2.0 * np.pi * 523.25 * t)
        + 0.16 * np.sin(2.0 * np.pi * 659.25 * t)
        + 0.12 * np.sin(2.0 * np.pi * 783.99 * t)
    ) * env
    return (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)


def _read_wav_pcm(path: Path) -> Optional[np.ndarray]:
    if not path.exists():
        return None
    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            arr = np.frombuffer(frames, dtype=np.int16)
            if wf.getnchannels() == 2:
                arr = arr.reshape(-1, 2).mean(axis=1).astype(np.int16)
            return arr
    except Exception as exc:
        logger.warning("Failed reading audio %s: %s", path, exc)
        return None


def build_session_audio_wav(out_path: Path, num_questions: int) -> None:
    tick_pcm = _read_wav_pcm(SOUND_TICK_PATH)
    if tick_pcm is None:
        tick_pcm = _synthesize_tick_tock()
    chime_pcm = _read_wav_pcm(SOUND_CHIME_PATH)
    if chime_pcm is None:
        chime_pcm = _synthesize_chime()

    def pad_to_seconds(pcm: np.ndarray, secs: float) -> np.ndarray:
        target = int(round(secs * SAMPLE_RATE))
        if len(pcm) >= target:
            return pcm[:target]
        return np.pad(pcm, (0, target - len(pcm)), mode="constant")

    chunks: List[np.ndarray] = []
    # Intro silence
    chunks.append(np.zeros(INTRO_SECONDS * SAMPLE_RATE, dtype=np.int16))
    # Questions
    tick_sec = pad_to_seconds(tick_pcm, 1.0)
    rev_block = pad_to_seconds(chime_pcm, float(REVEAL_SECONDS))
    for _ in range(num_questions):
        for _s in range(COUNTDOWN_SECONDS):
            chunks.append(tick_sec)
        chunks.append(rev_block)
    # Outro silence
    chunks.append(np.zeros(OUTRO_SECONDS * SAMPLE_RATE, dtype=np.int16))

    full_pcm = np.concatenate(chunks)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(full_pcm.tobytes())


# ---------------------------------------------------------------------------
# Thread-Safe Leaderboard & Multi-Backend Live Chat Listener
# ---------------------------------------------------------------------------
@dataclass
class ScoreEntry:
    name: str
    score: int = 0
    correct: int = 0
    last_time: float = field(default_factory=time.monotonic)


class LeaderboardManager:
    """Thread-safe tracker allowing late/catch-up answers by question number (e.g. '1 A') anytime."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._scores: Dict[str, ScoreEntry] = {}
        self._answers_by_qnum: Dict[int, str] = {}
        self._attempted: set = set()
        self._current_q_num: Optional[int] = None
        self._scored_total = 0
        self._active_chat_backend = "Standby"
        self._last_chat_message = ""
        self._last_chat_user = ""
        self._last_chat_time = 0.0

    def set_chat_status(self, backend: str) -> None:
        with self._lock:
            self._active_chat_backend = backend

    def get_chat_status(self) -> str:
        with self._lock:
            return self._active_chat_backend

    def get_last_chat(self) -> Tuple[str, str, float]:
        with self._lock:
            return self._last_chat_user, self._last_chat_message, self._last_chat_time

    def load_dummy_data(self) -> None:
        dummy_students = [
            ("u1", "கார்த்திக் ராஜா", 18),
            ("u2", "பிரியதர்ஷினி", 17),
            ("u3", "அருண்குமார்", 16),
            ("u4", "காவியா ஸ்ரீ", 15),
            ("u5", "விக்னேஷ்", 14),
            ("u6", "திவ்யபாரதி", 13),
            ("u7", "சதீஷ்குமார்", 12),
            ("u8", "மீனாட்சி", 11),
            ("u9", "பிரவீன் குமார்", 10),
            ("u10", "அபிநயா", 9),
        ]
        with self._lock:
            self._scores.clear()
            now = time.monotonic()
            for idx, (uid, name, pts) in enumerate(dummy_students):
                self._scores[uid] = ScoreEntry(name=name, score=pts, correct=pts, last_time=now + idx)
            self._active_chat_backend = "DEMO"
            self._last_chat_user = "கார்த்திக் ராஜா"
            self._last_chat_message = "1 A"
            self._last_chat_time = now

    def register_shown_question(self, q_num: int, correct_answer: str) -> None:
        with self._lock:
            self._current_q_num = q_num
            self._answers_by_qnum[q_num] = correct_answer.strip().upper()

    def record_comment(self, user_id: str, display_name: str, message: str) -> bool:
        text = (message or "").strip()
        if not text:
            return False

        clean_name = (display_name or "Student").strip() or "Student"
        if len(clean_name) > 20:
            clean_name = clean_name[:19] + "…"

        with self._lock:
            self._last_chat_user = clean_name
            self._last_chat_message = text[:32]
            self._last_chat_time = time.monotonic()

        q_num: Optional[int] = None
        choice: Optional[str] = None

        m_q = ANSWER_WITH_QNUM_REGEX.match(text)
        if m_q:
            q_num = int(m_q.group(1))
            choice = m_q.group(2).upper()
        else:
            m_a = ANSWER_ONLY_REGEX.match(text)
            if m_a:
                choice = m_a.group(1).upper()

        if choice is None:
            return False

        with self._lock:
            if q_num is None:
                q_num = self._current_q_num
            if q_num is None or q_num not in self._answers_by_qnum:
                return False

            attempt_key = (user_id, q_num)
            if attempt_key in self._attempted:
                return False
            self._attempted.add(attempt_key)

            now = time.monotonic()
            if user_id not in self._scores:
                self._scores[user_id] = ScoreEntry(name=clean_name, score=0, correct=0, last_time=now)
            else:
                self._scores[user_id].name = clean_name

            if choice == self._answers_by_qnum[q_num]:
                self._scores[user_id].score += POINTS_PER_CORRECT
                self._scores[user_id].correct += 1
                self._scores[user_id].last_time = now
                self._scored_total += 1
                logger.info("SCORE +1 | %s -> Q%d (%s) | Total: %d", clean_name, q_num, choice, self._scores[user_id].score)
            return True

    def get_stats(self) -> Tuple[int, int]:
        with self._lock:
            return len(self._scores), self._scored_total

    def get_top_10(self) -> List[Tuple[str, int]]:
        with self._lock:
            ranked = sorted(self._scores.values(), key=lambda e: (-e.score, e.last_time))
            return [(e.name, e.score) for e in ranked[:10]]


class YouTubeChatListener(threading.Thread):
    """
    4-Layer Resilient YouTube Live Chat Listener:
      1. chat-downloader (primary, reliable & no API quota)
      2. pytchat (secondary, lightweight websocket-like polling)
      3. Direct YouTube Innertube API (zero extra dependency fallback)
      4. YouTube Data API v3 (optional if YOUTUBE_API_KEY env var is set)
    Automatically rotates on error with exponential backoff.
    """

    def __init__(
        self,
        video_id: str,
        leaderboard: LeaderboardManager,
        stop_event: threading.Event,
        api_key: str = "",
        preferred_backend: str = "auto",
    ) -> None:
        super().__init__(daemon=True)
        self.video_id = extract_video_id(video_id)
        self.leaderboard = leaderboard
        self.stop_event = stop_event
        self.api_key = (api_key or os.environ.get("YOUTUBE_API_KEY", "")).strip()
        self.preferred_backend = (preferred_backend or "auto").strip().lower()
        self._seen_msg_ids: set = set()

    def _run_chat_downloader(self) -> bool:
        try:
            from chat_downloader import ChatDownloader
        except ImportError:
            logger.warning("chat-downloader not installed; skipping.")
            return False

        url = f"https://www.youtube.com/watch?v={self.video_id}"
        self.leaderboard.set_chat_status("chat-dl")
        logger.info("[CHAT 1/4] Connecting chat-downloader to %s", url)
        downloader = ChatDownloader()
        chat = downloader.get_chat(url, chat_type="live")
        logger.info("[CHAT 1/4] chat-downloader connected!")

        for message in chat:
            if self.stop_event.is_set():
                break
            author = message.get("author") or {}
            author_name = author.get("name") or "Student"
            author_id = author.get("id") or author_name
            text = message.get("message") or ""
            self.leaderboard.record_comment(author_id, author_name, text)
        return True

    def _run_pytchat(self) -> bool:
        try:
            import pytchat
        except ImportError:
            logger.warning("pytchat not installed; skipping.")
            return False

        self.leaderboard.set_chat_status("pytchat")
        logger.info("[CHAT 2/4] Connecting pytchat to video ID: %s", self.video_id)
        chat = pytchat.create(
            video_id=self.video_id,
            interruptable=False,
            force_replay=False,
        )
        try:
            logger.info("[CHAT 2/4] pytchat connected!")
            while chat.is_alive() and not self.stop_event.is_set():
                try:
                    data = chat.get()
                    for item in data.sync_items():
                        author_id = (
                            getattr(item.author, "channelId", None)
                            or getattr(item.author, "name", "unknown")
                        )
                        author_name = getattr(item.author, "name", "Student")
                        text = getattr(item, "message", "")
                        self.leaderboard.record_comment(author_id, author_name, text)
                except Exception as inner_exc:
                    logger.warning("[CHAT 2/4] pytchat fetch error: %s", inner_exc)
                    return False
                self.stop_event.wait(1.2)
            return True
        finally:
            try:
                chat.terminate()
            except Exception:
                pass

    def _run_innertube(self) -> bool:
        """Pure-stdlib YouTube Innertube live_chat scraper fallback (no pytchat/chat-downloader needed)."""
        self.leaderboard.set_chat_status("innertube")
        watch_url = f"https://www.youtube.com/watch?v={self.video_id}"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9,ta;q=0.8",
        }
        logger.info("[CHAT 3/4] Connecting YouTube Innertube fallback: %s", watch_url)
        req = urllib.request.Request(watch_url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")

        m_key = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html)
        m_ver = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html)
        m_cont = re.search(r'"liveChatRenderer":\{.*?"continuation":"([^"]+)"', html, re.S)
        if not (m_key and m_cont):
            raise RuntimeError("Innertube could not extract live chat continuation token.")

        api_key = m_key.group(1)
        client_version = m_ver.group(1) if m_ver else "2.20260101.00.00"
        continuation = m_cont.group(1)
        endpoint = f"https://www.youtube.com/youtubei/v1/live_chat/get_live_chat?key={api_key}"

        logger.info("[CHAT 3/4] Innertube connected!")
        while not self.stop_event.is_set() and continuation:
            payload = {
                "context": {
                    "client": {
                        "clientName": "WEB",
                        "clientVersion": client_version,
                    }
                },
                "continuation": continuation,
            }
            data_bytes = json.dumps(payload).encode("utf-8")
            post_req = urllib.request.Request(
                endpoint,
                data=data_bytes,
                headers={**headers, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(post_req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="ignore"))

            cont_contents = body.get("continuationContents", {}).get("liveChatContinuation", {})
            actions = cont_contents.get("actions", [])
            for act in actions:
                item = act.get("addChatItemAction", {}).get("item", {})
                renderer = item.get("liveChatTextMessageRenderer")
                if not renderer:
                    continue
                msg_id = renderer.get("id")
                if msg_id and msg_id in self._seen_msg_ids:
                    continue
                if msg_id:
                    self._seen_msg_ids.add(msg_id)
                author_name = renderer.get("authorName", {}).get("simpleText", "Student")
                author_id = renderer.get("authorExternalChannelId", author_name)
                runs = renderer.get("message", {}).get("runs", [])
                text = "".join(r.get("text", "") for r in runs if isinstance(r, dict))
                if text:
                    self.leaderboard.record_comment(author_id, author_name, text)

            # Advance continuation token
            next_cont = None
            timeout_ms = 2000
            for c in cont_contents.get("continuations", []):
                if "invalidationContinuationData" in c:
                    next_cont = c["invalidationContinuationData"].get("continuation")
                    timeout_ms = int(c["invalidationContinuationData"].get("timeoutMs", 2000))
                    break
                if "timedContinuationData" in c:
                    next_cont = c["timedContinuationData"].get("continuation")
                    timeout_ms = int(c["timedContinuationData"].get("timeoutMs", 2000))
                    break
            continuation = next_cont
            self.stop_event.wait(max(1.0, min(timeout_ms / 1000.0, 4.0)))
        return True

    def _run_youtube_data_api(self) -> bool:
        """Official YouTube Data API v3 liveChatMessages fallback (requires YOUTUBE_API_KEY)."""
        if not self.api_key:
            return False

        self.leaderboard.set_chat_status("YT-API-v3")
        logger.info("[CHAT 4/4] Connecting YouTube Data API v3 for video ID: %s", self.video_id)
        vid_url = (
            "https://www.googleapis.com/youtube/v3/videos?"
            + urllib.parse.urlencode(
                {
                    "part": "liveStreamingDetails",
                    "id": self.video_id,
                    "key": self.api_key,
                }
            )
        )
        with urllib.request.urlopen(vid_url, timeout=15) as resp:
            vid_data = json.loads(resp.read().decode("utf-8"))
        items = vid_data.get("items", [])
        if not items:
            raise RuntimeError("Video not found via YouTube Data API v3.")
        live_chat_id = items[0].get("liveStreamingDetails", {}).get("activeLiveChatId")
        if not live_chat_id:
            raise RuntimeError("No activeLiveChatId found for this video.")

        page_token = ""
        logger.info("[CHAT 4/4] YouTube Data API v3 connected!")
        while not self.stop_event.is_set():
            params = {
                "liveChatId": live_chat_id,
                "part": "snippet,authorDetails",
                "key": self.api_key,
            }
            if page_token:
                params["pageToken"] = page_token
            msg_url = "https://www.googleapis.com/youtube/v3/liveChat/messages?" + urllib.parse.urlencode(params)
            with urllib.request.urlopen(msg_url, timeout=15) as resp:
                msg_data = json.loads(resp.read().decode("utf-8"))
            for it in msg_data.get("items", []):
                msg_id = it.get("id")
                if msg_id and msg_id in self._seen_msg_ids:
                    continue
                if msg_id:
                    self._seen_msg_ids.add(msg_id)
                author = it.get("authorDetails", {})
                author_id = author.get("channelId", "unknown")
                author_name = author.get("displayName", "Student")
                text = it.get("snippet", {}).get("displayMessage", "")
                if text:
                    self.leaderboard.record_comment(author_id, author_name, text)
            page_token = msg_data.get("nextPageToken", "")
            poll_ms = int(msg_data.get("pollingIntervalMillis", 2500))
            self.stop_event.wait(max(2.0, poll_ms / 1000.0))
        return True

    def run(self) -> None:
        if not self.video_id:
            logger.warning("Empty video ID; live chat listener disabled.")
            return

        if self.preferred_backend == "pytchat":
            backends = [("pytchat", self._run_pytchat), ("chat-dl", self._run_chat_downloader), ("innertube", self._run_innertube)]
        elif self.preferred_backend == "innertube":
            backends = [("innertube", self._run_innertube), ("chat-dl", self._run_chat_downloader), ("pytchat", self._run_pytchat)]
        elif self.preferred_backend == "api":
            backends = [("YT-API-v3", self._run_youtube_data_api), ("chat-dl", self._run_chat_downloader), ("pytchat", self._run_pytchat)]
        else:
            backends = [
                ("chat-dl", self._run_chat_downloader),
                ("pytchat", self._run_pytchat),
                ("innertube", self._run_innertube),
            ]
        if self.api_key and all(name != "YT-API-v3" for name, _ in backends):
            backends.append(("YT-API-v3", self._run_youtube_data_api))

        idx = 0
        backoff = 3
        while not self.stop_event.is_set():
            name, fn = backends[idx % len(backends)]
            try:
                ok = fn()
                if ok:
                    backoff = 3
                else:
                    idx += 1
                    backoff = 2
            except Exception as exc:
                logger.warning("Chat backend '%s' error (%s). Rotating to next fallback in %ds...", name, exc, backoff)
                idx += 1
                backoff = min(backoff * 2, 20)
            if not self.stop_event.is_set():
                self.stop_event.wait(backoff)


# ---------------------------------------------------------------------------
# White Theme Animated Frame Renderer (16:9 1280x720 & 9:16 720x1280)
# ---------------------------------------------------------------------------
class FrameRenderer:
    """Clean, high-contrast WHITE broadcast studio theme with smooth entrance, countdown & reveal animations."""

    def __init__(self, ratio: str = "16:9") -> None:
        self.ratio = ratio if ratio in ("16:9", "9:16") else "16:9"
        if self.ratio == "16:9":
            self.width, self.height = 1280, 720
        else:
            self.width, self.height = 720, 1280

        self.tamil_font_path = resolve_tamil_font_path()
        self.latin_font_path = resolve_latin_font_path()
        logger.info(
            "Theme: WHITE | Layout: %s (%dx%d) | Tamil: %s | Latin: %s | RAQM: %s",
            self.ratio,
            self.width,
            self.height,
            self.tamil_font_path or "default",
            self.latin_font_path or "default",
            HAS_RAQM,
        )

        self.font_brand_sm = load_font(self.latin_font_path, 16 if self.ratio == "16:9" else 15)
        self.font_badge = load_font(self.latin_font_path, 18)
        self.font_timer = load_font(self.latin_font_path, 22)
        self.font_opt_key = load_font(self.latin_font_path, 22 if self.ratio == "16:9" else 23)
        self.font_lb_title = load_font(self.latin_font_path, 15)
        self.font_lb_hint = load_font(self.latin_font_path, 12)
        self.font_lb_rank = load_font(self.latin_font_path, 13)
        self.font_lb_score = load_font(self.latin_font_path, 14)

        self._studio_bg = self._build_white_studio_bg()

    def _build_white_studio_bg(self) -> Image.Image:
        """Bright porcelain-white to soft-ice-blue gradient with subtle decorative geometric grid."""
        y_coords = np.linspace(0.0, 1.0, self.height, dtype=np.float32)[:, None]
        x_coords = np.linspace(0.0, 1.0, self.width, dtype=np.float32)[None, :]

        top_c = np.array([255.0, 255.0, 255.0], dtype=np.float32)
        bot_c = np.array([239.0, 246.0, 255.0], dtype=np.float32)
        rgb = top_c[None, None, :] * (1.0 - y_coords[:, :, None]) + bot_c[None, None, :] * y_coords[:, :, None]

        # Subtle warm radial light at top-left
        dist_sq = ((x_coords - 0.18) / 0.45) ** 2 + ((y_coords - 0.15) / 0.40) ** 2
        glow = np.exp(-dist_sq * 1.8)[:, :, None]
        rgb = np.clip(rgb + glow * np.array([4.0, 4.0, 0.0]), 0, 255).astype(np.uint8)

        img = Image.fromarray(rgb, mode="RGB")
        draw = ImageDraw.Draw(img)
        # Subtle dotted background accents for modern broadcast feel
        step = 48
        dot_color = (226, 232, 240)
        for gx in range(24, self.width, step):
            for gy in range(84, self.height - 24, step):
                draw.ellipse([gx - 1, gy - 1, gx + 1, gy + 1], fill=dot_color)
        return img

    def _draw_shadow_card(
        self,
        draw: ImageDraw.ImageDraw,
        box: List[int],
        radius: int = 16,
        fill: Tuple[int, int, int] = COLOR_SURFACE,
        outline: Tuple[int, int, int] = COLOR_BORDER,
        width: int = 2,
        shadow_offset: int = 4,
    ) -> None:
        x0, y0, x1, y1 = box
        draw.rounded_rectangle(
            [x0, y0 + shadow_offset, x1, y1 + shadow_offset],
            radius=radius,
            fill=(218, 226, 238),
        )
        draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=outline, width=width)

    def load_or_generate_slide(self, path: Path, is_intro: bool) -> Image.Image:
        if path.exists():
            try:
                img = Image.open(path).convert("RGB")
                if img.size != (self.width, self.height):
                    img = img.resize((self.width, self.height), Image.Resampling.LANCZOS)
                return img
            except Exception as exc:
                logger.warning("Failed to load slide %s (%s). Generating white theme slide.", path, exc)

        img = self._studio_bg.copy()
        draw = ImageDraw.Draw(img)
        w, h = self.width, self.height

        # Top & Bottom Royal Blue accent bars with Gold stripe
        draw.rectangle([0, 0, w, 10], fill=COLOR_PRIMARY)
        draw.rectangle([0, 10, w, 14], fill=COLOR_ACCENT)
        draw.rectangle([0, h - 10, w, h], fill=COLOR_PRIMARY)

        card_pad_x = 90 if self.ratio == "16:9" else 42
        card_pad_y = 78 if self.ratio == "16:9" else 180
        self._draw_shadow_card(
            draw,
            [card_pad_x, card_pad_y, w - card_pad_x, h - card_pad_y],
            radius=28,
            fill=COLOR_SURFACE,
            outline=COLOR_PRIMARY_SOFT,
            width=3,
            shadow_offset=8,
        )

        brand_f = load_font(self.latin_font_path, 42 if self.ratio == "16:9" else 34)
        sub_f = load_font(self.latin_font_path, 32 if self.ratio == "16:9" else 28)
        meta_f = load_font(self.latin_font_path, 22 if self.ratio == "16:9" else 20)
        ta_f = load_font(self.tamil_font_path, 26 if self.ratio == "16:9" else 24)

        cx = w // 2
        if is_intro:
            # Pill badge
            draw.rounded_rectangle([cx - 120, card_pad_y + 42, cx + 120, card_pad_y + 82], radius=20, fill=COLOR_PRIMARY_SOFT)
            draw.text((cx, card_pad_y + 62), "LIVE MCQ MARATHON", font=load_font(self.latin_font_path, 18), fill=COLOR_PRIMARY, anchor="mm")
            draw.text((cx, h // 2 - 70), BRAND_NAME, font=brand_f, fill=COLOR_PRIMARY, anchor="mm")
            draw.text((cx, h // 2 - 12), "TNPSC GROUP 4 / 2 / 1 LIVE QUIZ", font=sub_f, fill=COLOR_ACCENT, anchor="mm")
            draw_mixed_text(draw, (cx, h // 2 + 52), "Live Chat-ல் பதிலளியுங்கள்: 1 A / 1 B / 1 C / 1 D", ta_f, meta_f, COLOR_TEXT_BODY, anchor="mm")
            draw.text((cx, h // 2 + 110), BRAND_HANDLE, font=meta_f, fill=COLOR_PRIMARY_LIGHT, anchor="mm")
        else:
            draw.rounded_rectangle([cx - 120, card_pad_y + 42, cx + 120, card_pad_y + 82], radius=20, fill=COLOR_GREEN_SOFT)
            draw.text((cx, card_pad_y + 62), "SESSION COMPLETE", font=load_font(self.latin_font_path, 18), fill=COLOR_GREEN_DARK, anchor="mm")
            draw.text((cx, h // 2 - 60), "THANK YOU FOR WATCHING!", font=brand_f, fill=COLOR_PRIMARY, anchor="mm")
            draw.text((cx, h // 2 + 4), BRAND_NAME, font=sub_f, fill=COLOR_ACCENT, anchor="mm")
            draw_mixed_text(draw, (cx, h // 2 + 62), "Subscribe செய்து தினமும் TNPSC Live Quiz-ல் இணையுங்கள்", ta_f, meta_f, COLOR_TEXT_BODY, anchor="mm")
            draw.text((cx, h // 2 + 116), BRAND_HANDLE, font=meta_f, fill=COLOR_PRIMARY_LIGHT, anchor="mm")

        return img

    def _compute_layout(self) -> Dict[str, List[int]]:
        w, h = self.width, self.height
        if self.ratio == "16:9":
            return {
                "header": [0, 0, w, 66],
                "q_card": [28, 86, 868, 294],
                "opt_boxes": [
                    [28, 314, 868, 388],
                    [28, 404, 868, 478],
                    [28, 494, 868, 568],
                    [28, 584, 868, 658],
                ],
                "progress_bar": [28, 676, 868, 694],
                "lb_card": [892, 86, w - 28, 694],
            }
        else:
            return {
                "header": [0, 0, w, 72],
                "q_card": [24, 92, w - 24, 340],
                "opt_boxes": [
                    [24, 358, w - 24, 434],
                    [24, 450, w - 24, 526],
                    [24, 542, w - 24, 618],
                    [24, 634, w - 24, 710],
                ],
                "progress_bar": [24, 728, w - 24, 746],
                "lb_card": [24, 766, w - 24, h - 24],
            }

    def render_question_frame(
        self,
        q_index: int,
        total_questions: int,
        question_data: dict,
        leaderboard: List[Tuple[str, int]],
        remaining_ratio: float,
        remaining_secs: int,
        revealed: bool = False,
        enter_progress: float = 1.0,
        reveal_progress: float = 1.0,
        chat_status: str = "LIVE",
        last_chat: Tuple[str, str, float] = ("", "", 0.0),
    ) -> Image.Image:
        """Render a complete animated white-theme frame."""
        img = self._studio_bg.copy()
        draw = ImageDraw.Draw(img)
        layout = self._compute_layout()
        w, h = self.width, self.height

        # ---------------- HEADER ----------------
        hdr = layout["header"]
        draw.rectangle([0, 0, w, hdr[3]], fill=COLOR_SURFACE)
        draw.rectangle([0, hdr[3] - 3, w, hdr[3]], fill=COLOR_PRIMARY)
        draw.rectangle([0, hdr[3], w, hdr[3] + 2], fill=COLOR_ACCENT)

        # Brand Logo Pill
        draw.rounded_rectangle([24, 15, 290, 51], radius=18, fill=COLOR_PRIMARY)
        draw.text((40, 33), BRAND_NAME, font=self.font_brand_sm, fill=COLOR_WHITE, anchor="lm")

        # Question Counter Badge
        q_badge = f"Q {q_index} / {total_questions}"
        bx0 = 306 if self.ratio == "16:9" else w - 154
        draw.rounded_rectangle([bx0, 15, bx0 + 130, 51], radius=18, fill=COLOR_PRIMARY_SOFT, outline=COLOR_PRIMARY_LIGHT, width=1)
        draw.text((bx0 + 65, 33), q_badge, font=self.font_badge, fill=COLOR_PRIMARY, anchor="mm")

        # Subject pill (16:9)
        subject = clean_display_text(question_data.get("subject", "TNPSC"))
        if self.ratio == "16:9":
            subj_tf = load_font(self.tamil_font_path, 16)
            subj_lf = load_font(self.latin_font_path, 15)
            sw = int(min(260, measure_mixed_width(draw, subject, subj_tf, subj_lf) + 34))
            sx0 = 450
            draw.rounded_rectangle([sx0, 15, sx0 + sw, 51], radius=18, fill=COLOR_ACCENT_SOFT, outline=COLOR_ACCENT, width=1)
            draw_mixed_text(draw, (sx0 + sw // 2, 33), subject, subj_tf, subj_lf, COLOR_TEXT_DARK, anchor="mm")

        # Live blinking dot + Chat status badge (top-right)
        if self.ratio == "16:9":
            pulse = (math.sin(time.monotonic() * 5.0) + 1.0) * 0.5
            dot_r = 5 if pulse > 0.4 else 4
            status_text = f"LIVE  |  CHAT: {chat_status.upper()}"
            st_w = 190
            st_x0 = w - st_w - 24
            draw.rounded_rectangle([st_x0, 15, w - 24, 51], radius=18, fill=COLOR_RED_SOFT, outline=COLOR_RED, width=1)
            draw.ellipse([st_x0 + 16 - dot_r, 33 - dot_r, st_x0 + 16 + dot_r, 33 + dot_r], fill=COLOR_RED)
            draw.text((st_x0 + 30, 33), status_text, font=load_font(self.latin_font_path, 13), fill=COLOR_RED, anchor="lm")

        # ---------------- QUESTION CARD (with subtle slide-in animation) ----------------
        q_slide_y = int((1.0 - ease_out_cubic(enter_progress)) * 18)
        qx0, qy0, qx1, qy1 = layout["q_card"]
        self._draw_shadow_card(
            draw,
            [qx0, qy0 + q_slide_y, qx1, qy1 + q_slide_y],
            radius=20,
            fill=COLOR_SURFACE,
            outline=COLOR_BORDER_STRONG,
            width=2,
            shadow_offset=5,
        )
        # Left royal-blue accent strip on question card
        draw.rounded_rectangle(
            [qx0, qy0 + q_slide_y, qx0 + 10, qy1 + q_slide_y],
            radius=5,
            fill=COLOR_PRIMARY,
        )

        # Render Question text with auto-fit font size
        q_text = clean_display_text(question_data.get("question", ""))
        max_qw = (qx1 - qx0) - 56
        chosen_tf, chosen_lf, q_lines = None, None, [q_text]
        for fsz in (27, 25, 23, 21, 19, 17):
            tf = load_font(self.tamil_font_path, fsz)
            lf = load_font(self.latin_font_path, max(14, fsz - 1))
            lines = wrap_mixed_text(draw, q_text, tf, lf, max_qw, max_lines=5)
            line_h = int(fsz * 1.48)
            if len(lines) * line_h <= (qy1 - qy0) - 34:
                chosen_tf, chosen_lf, q_lines = tf, lf, lines
                break
        if chosen_tf is None:
            chosen_tf = load_font(self.tamil_font_path, 17)
            chosen_lf = load_font(self.latin_font_path, 16)
            q_lines = wrap_mixed_text(draw, q_text, chosen_tf, chosen_lf, max_qw, max_lines=5)

        line_h = int(getattr(chosen_tf, "size", 22) * 1.48)
        block_h = len(q_lines) * line_h
        text_y = qy0 + q_slide_y + ((qy1 - qy0) - block_h) // 2 + line_h // 2
        for ln in q_lines:
            draw_mixed_text(draw, (qx0 + 30, text_y), ln, chosen_tf, chosen_lf, COLOR_TEXT_DARK, anchor="lm")
            text_y += line_h

        # ---------------- OPTION CARDS (staggered entrance + green reveal pop) ----------------
        options = normalize_options(question_data.get("options", {}))
        correct_key = str(question_data.get("answer", "")).strip().upper()
        opt_keys = ["A", "B", "C", "D"]

        for i, key in enumerate(opt_keys):
            ox0, oy0, ox1, oy1 = layout["opt_boxes"][i]
            # Staggered entrance offset
            local_p = max(0.0, min(1.0, (enter_progress - i * 0.12) / 0.52))
            slide_x = int((1.0 - ease_out_cubic(local_p)) * 34)

            is_correct = revealed and (key == correct_key)
            if is_correct:
                pop = int(math.sin(min(1.0, reveal_progress) * math.pi) * 4)
                card_fill = COLOR_GREEN_SOFT
                card_outline = COLOR_GREEN_BORDER
                card_w = 3
                key_bg = COLOR_GREEN
                key_fg = COLOR_WHITE
                txt_fg = COLOR_GREEN_DARK
                ox0 -= pop
                ox1 += pop
                oy0 -= pop // 2
                oy1 += pop // 2
            else:
                card_fill = COLOR_SURFACE
                card_outline = COLOR_BORDER_STRONG
                card_w = 2
                key_bg = COLOR_PRIMARY_SOFT
                key_fg = COLOR_PRIMARY
                txt_fg = COLOR_TEXT_DARK if not revealed else COLOR_TEXT_MUTED

            self._draw_shadow_card(
                draw,
                [ox0 + slide_x, oy0, ox1 + slide_x, oy1],
                radius=16,
                fill=card_fill,
                outline=card_outline,
                width=card_w,
                shadow_offset=3,
            )

            # Option key circle badge
            kc_x = ox0 + slide_x + 36
            kc_y = (oy0 + oy1) // 2
            draw.ellipse([kc_x - 20, kc_y - 20, kc_x + 20, kc_y + 20], fill=key_bg)
            draw.text((kc_x, kc_y), key, font=self.font_opt_key, fill=key_fg, anchor="mm")

            # Option text
            opt_text = options.get(key, "")
            max_ow = (ox1 - ox0) - (130 if is_correct else 90)
            o_tf = load_font(self.tamil_font_path, 22 if self.ratio == "16:9" else 21)
            o_lf = load_font(self.latin_font_path, 21 if self.ratio == "16:9" else 20)
            o_lines = wrap_mixed_text(draw, opt_text, o_tf, o_lf, max_ow, max_lines=2)
            if len(o_lines) > 1:
                o_tf = load_font(self.tamil_font_path, 18)
                o_lf = load_font(self.latin_font_path, 17)
                o_lines = wrap_mixed_text(draw, opt_text, o_tf, o_lf, max_ow, max_lines=2)
            if len(o_lines) == 1:
                draw_mixed_text(draw, (ox0 + slide_x + 70, kc_y), o_lines[0], o_tf, o_lf, txt_fg, anchor="lm")
            elif len(o_lines) >= 2:
                draw_mixed_text(draw, (ox0 + slide_x + 70, kc_y - 12), o_lines[0], o_tf, o_lf, txt_fg, anchor="lm")
                draw_mixed_text(draw, (ox0 + slide_x + 70, kc_y + 12), o_lines[1], o_tf, o_lf, txt_fg, anchor="lm")

            # Checkmark badge on correct reveal
            if is_correct:
                cx_r = ox1 + slide_x - 56
                draw.rounded_rectangle([cx_r - 44, kc_y - 17, cx_r + 36, kc_y + 17], radius=17, fill=COLOR_GREEN)
                draw.text((cx_r - 4, kc_y), "CORRECT", font=load_font(self.latin_font_path, 13), fill=COLOR_WHITE, anchor="mm")

        # ---------------- PROGRESS BAR & TIMER ----------------
        px0, py0, px1, py1 = layout["progress_bar"]
        draw.rounded_rectangle([px0, py0, px1, py1], radius=9, fill=COLOR_BAR_BG)
        if revealed:
            bar_color = COLOR_GREEN
            fill_w = px1 - px0
            timer_label = "ANSWER REVEALED"
        else:
            ratio_clamped = max(0.0, min(1.0, remaining_ratio))
            fill_w = max(0, int((px1 - px0) * ratio_clamped))
            if remaining_secs <= 5:
                bar_color = COLOR_RED
            elif remaining_secs <= 9:
                bar_color = COLOR_ACCENT
            else:
                bar_color = COLOR_PRIMARY_LIGHT
            timer_label = f"{remaining_secs:02d}s"

        if fill_w > 0:
            draw.rounded_rectangle([px0, py0, px0 + fill_w, py1], radius=9, fill=bar_color)

        # Floating timer pill right edge of progress bar
        tw = 180 if revealed else 72
        tx0 = px1 - tw
        ty0 = py0 - 4
        draw.rounded_rectangle([tx0, ty0, px1, py1 + 4], radius=13, fill=bar_color, outline=COLOR_WHITE, width=2)
        draw.text((tx0 + tw // 2, (py0 + py1) // 2), timer_label, font=load_font(self.latin_font_path, 13 if revealed else 14), fill=COLOR_WHITE, anchor="mm")

        # ---------------- LEADERBOARD PANEL ----------------
        lx0, ly0, lx1, ly1 = layout["lb_card"]
        self._draw_shadow_card(
            draw,
            [lx0, ly0, lx1, ly1],
            radius=20,
            fill=COLOR_SURFACE,
            outline=COLOR_BORDER_STRONG,
            width=2,
            shadow_offset=5,
        )
        # Leaderboard header bar
        draw.rounded_rectangle([lx0, ly0, lx1, ly0 + 50], radius=18, fill=COLOR_PRIMARY)
        draw.rectangle([lx0, ly0 + 28, lx1, ly0 + 50], fill=COLOR_PRIMARY)
        draw.text(((lx0 + lx1) // 2, ly0 + 25), "TOP 10 LEADERBOARD", font=self.font_lb_title, fill=COLOR_WHITE, anchor="mm")

        draw.text(((lx0 + lx1) // 2, ly0 + 68), "Reply in Live Chat:  1 A  /  B  /  C  /  D", font=self.font_lb_hint, fill=COLOR_TEXT_MUTED, anchor="mm")
        draw.line([lx0 + 18, ly0 + 82, lx1 - 18, ly0 + 82], fill=COLOR_BORDER, width=1)

        row_y = ly0 + 92
        row_h = 44 if self.ratio == "16:9" else 39
        name_tf = load_font(self.tamil_font_path, 15)
        name_lf = load_font(self.latin_font_path, 14)

        for rank_idx in range(10):
            if row_y + row_h > ly1 - 56:
                break
            ry1 = row_y + row_h - 6
            if rank_idx == 0:
                r_bg, r_outline = COLOR_ACCENT_SOFT, COLOR_ACCENT
            elif rank_idx == 1:
                r_bg, r_outline = (241, 245, 249), (148, 163, 184)
            elif rank_idx == 2:
                r_bg, r_outline = (255, 237, 213), (251, 146, 60)
            else:
                r_bg, r_outline = (248, 250, 252) if rank_idx % 2 == 0 else COLOR_SURFACE, COLOR_BORDER

            draw.rounded_rectangle([lx0 + 14, row_y, lx1 - 14, ry1], radius=10, fill=r_bg, outline=r_outline, width=1)

            # Rank circle
            rc_x = lx0 + 34
            rc_y = (row_y + ry1) // 2
            badge_col = COLOR_ACCENT if rank_idx == 0 else (COLOR_PRIMARY if rank_idx < 3 else (148, 163, 184))
            draw.ellipse([rc_x - 13, rc_y - 13, rc_x + 13, rc_y + 13], fill=badge_col)
            draw.text((rc_x, rc_y), str(rank_idx + 1), font=self.font_lb_rank, fill=COLOR_WHITE, anchor="mm")

            if rank_idx < len(leaderboard):
                name, score = leaderboard[rank_idx]
                draw_mixed_text(draw, (lx0 + 56, rc_y), name[:18], name_tf, name_lf, COLOR_TEXT_DARK, anchor="lm")
                draw.rounded_rectangle([lx1 - 74, rc_y - 13, lx1 - 22, rc_y + 13], radius=13, fill=COLOR_PRIMARY_SOFT)
                draw.text((lx1 - 48, rc_y), f"{score}", font=self.font_lb_score, fill=COLOR_PRIMARY, anchor="mm")
            else:
                draw.text((lx0 + 56, rc_y), "---", font=name_lf, fill=COLOR_TEXT_MUTED, anchor="lm")
            row_y += row_h

        # Live chat ticker bar inside bottom of leaderboard card
        ticker_y0 = ly1 - 46
        draw.rounded_rectangle([lx0 + 14, ticker_y0, lx1 - 14, ly1 - 12], radius=10, fill=COLOR_PRIMARY_SOFT, outline=COLOR_PRIMARY_LIGHT, width=1)
        last_user, last_msg, _ = last_chat
        if last_msg:
            ticker_text = f"{last_user}: {last_msg}"
        else:
            ticker_text = "Waiting for Live Chat answers..."
        t_tf = load_font(self.tamil_font_path, 13)
        t_lf = load_font(self.latin_font_path, 12)
        draw_mixed_text(draw, (lx0 + 26, (ticker_y0 + ly1 - 12) // 2), ticker_text[:30], t_tf, t_lf, COLOR_PRIMARY, anchor="lm")

        return img


# ---------------------------------------------------------------------------
# Data Loading & Persistence
# ---------------------------------------------------------------------------
def load_used_ids() -> List[str]:
    if not USED_QUESTIONS_PATH.exists():
        return []
    try:
        with open(USED_QUESTIONS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [str(x) for x in data]
        if isinstance(data, dict) and isinstance(data.get("used_ids"), list):
            return [str(x) for x in data["used_ids"]]
    except Exception as exc:
        logger.warning("Could not read used_questions.json: %s", exc)
    return []


def save_used_questions(existing_ids: List[str], newly_used_ids: List[str]) -> None:
    seen = set(existing_ids)
    merged = list(existing_ids)
    for qid in newly_used_ids:
        if qid not in seen:
            merged.append(qid)
            seen.add(qid)
    with open(USED_QUESTIONS_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    logger.info("Saved %d used question IDs to %s", len(merged), USED_QUESTIONS_PATH.name)


def select_questions(test_mode: bool, limit: int) -> Tuple[List[dict], List[str]]:
    q_path = QUESTIONS_PATH if QUESTIONS_PATH.exists() else (BASE_DIR / "master_questions.json")
    if not q_path.exists():
        raise FileNotFoundError(f"Questions file not found at {q_path}")

    with open(q_path, "r", encoding="utf-8") as f:
        all_questions = json.load(f)

    if not isinstance(all_questions, list) or not all_questions:
        raise ValueError("master_questions.json must be a non-empty JSON array.")

    if test_mode:
        sample = all_questions[:TEST_QUESTION_COUNT]
        return sample, []

    used_ids = load_used_ids()
    used_set = set(used_ids)
    fresh = [q for q in all_questions if str(q.get("id", "")) not in used_set]
    if len(fresh) < limit:
        logger.warning("Only %d fresh questions left; cycling from full bank.", len(fresh))
        fresh = list(all_questions)
    random.shuffle(fresh)
    return fresh[:limit], used_ids


# ---------------------------------------------------------------------------
# FFmpeg Runner
# ---------------------------------------------------------------------------
def build_ffmpeg_command(
    audio_wav_path: Path,
    test_mode: bool,
    stream_key: str,
    width: int,
    height: int,
) -> List[str]:
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel", "warning",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(FPS),
        "-i", "-",
        "-i", str(audio_wav_path),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "zerolatency" if not test_mode else "animation",
        "-pix_fmt", "yuv420p",
        "-g", str(FPS * 2),
        "-b:v", "2500k",
        "-maxrate", "2500k",
        "-bufsize", "5000k",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", str(SAMPLE_RATE),
        "-shortest",
    ]
    if test_mode:
        out_path = str(BASE_DIR / "test_preview.mp4")
        cmd.extend(["-movflags", "+faststart", out_path])
    else:
        rtmp_url = f"rtmp://a.rtmp.youtube.com/live2/{stream_key}"
        cmd.extend(["-f", "flv", rtmp_url])
    return cmd


def pace_frame(frame_counter: int, start_clock: float, real_time: bool) -> None:
    if not real_time:
        return
    target = start_clock + (frame_counter / FPS)
    sleep_for = target - time.monotonic()
    if sleep_for > 0:
        time.sleep(sleep_for)


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(
        description="THAMIZHAN RAJ ACADEMY - TNPSC White Theme Animated Live Streamer"
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Render 3 questions to local test_preview.mp4 with dummy leaderboard; do not touch used_questions.json.",
    )
    parser.add_argument(
        "--ratio",
        choices=["16:9", "9:16"],
        default="16:9",
        help="Video aspect ratio: 16:9 (1280x720, default) or 9:16 (720x1280 vertical).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_QUESTION_LIMIT,
        help=f"Maximum number of fresh MCQs to stream in live mode (default: {DEFAULT_QUESTION_LIMIT}).",
    )
    parser.add_argument(
        "--video-id",
        type=str,
        default="",
        help="Optional YouTube Live Video ID or full URL (overrides YOUTUBE_VIDEO_ID env var).",
    )
    parser.add_argument(
        "--chat-backend",
        choices=["auto", "chat-dl", "pytchat", "innertube", "api"],
        default="auto",
        help="Preferred live chat backend (default: auto with 4-layer fallback).",
    )
    args = parser.parse_args()
    test_mode = bool(args.test)

    stream_key = (os.environ.get("YOUTUBE_STREAM_KEY", "").strip().splitlines() or [""])[0].strip()
    video_id = extract_video_id(args.video_id or os.environ.get("YOUTUBE_VIDEO_ID", ""))

    if not test_mode and not stream_key:
        logger.error("YOUTUBE_STREAM_KEY environment variable is required for live mode. Use --test for local preview.")
        return 1

    questions, existing_used_ids = select_questions(test_mode=test_mode, limit=args.limit)
    total_q = len(questions)

    leaderboard = LeaderboardManager()
    stop_event = threading.Event()
    chat_thread: Optional[YouTubeChatListener] = None

    if test_mode:
        leaderboard.load_dummy_data()
    elif video_id:
        chat_thread = YouTubeChatListener(
            video_id=video_id,
            leaderboard=leaderboard,
            stop_event=stop_event,
            preferred_backend=args.chat_backend,
        )
        chat_thread.start()
    else:
        logger.warning("YOUTUBE_VIDEO_ID not set; live chat leaderboard listener disabled.")

    renderer = FrameRenderer(ratio=args.ratio)
    intro_img = renderer.load_or_generate_slide(SLIDE_INTRO_PATH, is_intro=True)
    outro_img = renderer.load_or_generate_slide(SLIDE_OUTRO_PATH, is_intro=False)

    newly_used_ids: List[str] = []
    frame_counter = 0

    with tempfile.TemporaryDirectory(prefix="tnpsc_live_") as tmpdir:
        audio_wav = Path(tmpdir) / "session_audio.wav"
        build_session_audio_wav(audio_wav, num_questions=total_q)

        cmd = build_ffmpeg_command(
            audio_wav_path=audio_wav,
            test_mode=test_mode,
            stream_key=stream_key,
            width=renderer.width,
            height=renderer.height,
        )
        logger.info("Starting FFmpeg %s (%dx%d, %s mode)...", args.ratio, renderer.width, renderer.height, "TEST MP4" if test_mode else "LIVE RTMP")

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        start_clock = time.monotonic()
        real_time = not test_mode

        try:
            # 1) Intro Slide
            intro_bytes = intro_img.tobytes()
            for _ in range(INTRO_SECONDS * FPS):
                proc.stdin.write(intro_bytes)
                frame_counter += 1
                pace_frame(frame_counter, start_clock, real_time)

            # 2) Questions Loop
            total_cd_frames = COUNTDOWN_SECONDS * FPS
            total_rev_frames = REVEAL_SECONDS * FPS
            enter_frames = int(0.8 * FPS)

            for idx, q_data in enumerate(questions, start=1):
                q_id = str(q_data.get("id", f"Q-{idx}"))
                correct_ans = str(q_data.get("answer", "")).strip().upper()
                logger.info("Streaming Question %d/%d (%s)", idx, total_q, q_id)

                if not test_mode:
                    leaderboard.register_shown_question(idx, correct_ans)

                # Countdown with smooth entrance animation
                for f in range(total_cd_frames):
                    remaining_ratio = 1.0 - (f / max(1, total_cd_frames - 1))
                    remaining_secs = max(0, COUNTDOWN_SECONDS - (f // FPS))
                    enter_p = min(1.0, (f + 1) / max(1, enter_frames))
                    frame_img = renderer.render_question_frame(
                        q_index=idx,
                        total_questions=total_q,
                        question_data=q_data,
                        leaderboard=leaderboard.get_top_10(),
                        remaining_ratio=remaining_ratio,
                        remaining_secs=remaining_secs,
                        revealed=False,
                        enter_progress=enter_p,
                        reveal_progress=0.0,
                        chat_status=leaderboard.get_chat_status(),
                        last_chat=leaderboard.get_last_chat(),
                    )
                    proc.stdin.write(frame_img.tobytes())
                    frame_counter += 1
                    pace_frame(frame_counter, start_clock, real_time)

                if not test_mode:
                    u_cnt, c_cnt = leaderboard.get_stats()
                    logger.info("Live leaderboard — %d student(s), %d total correct answer(s).", u_cnt, c_cnt)

                # Answer reveal with pop animation
                for f in range(total_rev_frames):
                    rev_p = min(1.0, (f + 1) / max(1, int(0.6 * FPS)))
                    rev_img = renderer.render_question_frame(
                        q_index=idx,
                        total_questions=total_q,
                        question_data=q_data,
                        leaderboard=leaderboard.get_top_10(),
                        remaining_ratio=1.0,
                        remaining_secs=0,
                        revealed=True,
                        enter_progress=1.0,
                        reveal_progress=rev_p,
                        chat_status=leaderboard.get_chat_status(),
                        last_chat=leaderboard.get_last_chat(),
                    )
                    proc.stdin.write(rev_img.tobytes())
                    frame_counter += 1
                    pace_frame(frame_counter, start_clock, real_time)

                newly_used_ids.append(q_id)

            # 3) Outro Slide
            outro_bytes = outro_img.tobytes()
            for _ in range(OUTRO_SECONDS * FPS):
                proc.stdin.write(outro_bytes)
                frame_counter += 1
                pace_frame(frame_counter, start_clock, real_time)

            proc.stdin.close()
            ret = proc.wait()
            if ret != 0:
                logger.error("FFmpeg exited with status %d", ret)
                return ret

        except BrokenPipeError:
            logger.error("FFmpeg pipe broke unexpectedly.")
            return 1
        except KeyboardInterrupt:
            logger.warning("Interrupted by user.")
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
            proc.terminate()
            proc.wait(timeout=5)
            return 130
        finally:
            stop_event.set()
            if chat_thread is not None:
                chat_thread.join(timeout=2)

    if test_mode:
        logger.info("[TEST MODE] Completed! Preview saved to: %s", BASE_DIR / "test_preview.mp4")
    else:
        save_used_questions(existing_used_ids, newly_used_ids)
        logger.info("Live stream finished successfully!")

    return 0


if __name__ == "__main__":
    sys.exit(main())
