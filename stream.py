#!/usr/bin/env python3
"""
THAMIZHAN RAJ ACADEMY (@thamizhanraj)
Automated TNPSC 9:16 Vertical Live Stream Engine (Python + Pillow + FFmpeg + pytchat)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, features

# ---------------------------------------------------------------------------
# Configuration & Constants (9:16 Vertical Mobile-First)
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
QUESTIONS_PATH = BASE_DIR / "questions" / "master_questions.json"
USED_QUESTIONS_PATH = BASE_DIR / "used_questions.json"

FONT_PRIMARY_PATH = BASE_DIR / "assets" / "fonts" / "NotoSansTamil-Bold.ttf"
SOUND_TICK_PATH = BASE_DIR / "assets" / "sounds" / "tick_tock.wav"
SOUND_CHIME_PATH = BASE_DIR / "assets" / "sounds" / "chime.wav"
SLIDE_INTRO_PATH = BASE_DIR / "assets" / "slides" / "intro_15s.png"
SLIDE_OUTRO_PATH = BASE_DIR / "assets" / "slides" / "outro_15s.png"

WIDTH, HEIGHT = 720, 1280  # 9:16 vertical
FPS = 24
SAMPLE_RATE = 44100

INTRO_SECONDS = 15
COUNTDOWN_SECONDS = 15
REVEAL_SECONDS = 8
OUTRO_SECONDS = 15

DEFAULT_QUESTION_LIMIT = 500
TEST_QUESTION_COUNT = 3
POINTS_PER_CORRECT = 1

BRAND_NAME = "THAMIZHAN RAJ ACADEMY"
BRAND_HANDLE = "@thamizhanraj"

# Brand Palette
COLOR_BG = (38, 13, 25)            # #260D19 Dark maroon
COLOR_BG_DARK = (24, 8, 16)        # Deeper maroon header/footer
COLOR_NAVY = (15, 35, 66)          # #0F2342 Navy accent panel
COLOR_NAVY_CARD = (20, 46, 84)     # Option card navy
COLOR_NAVY_BORDER = (44, 84, 138)  # Panel border
COLOR_YELLOW = (255, 212, 38)      # #FFD426 Bright yellow highlight
COLOR_YELLOW_DIM = (212, 172, 24)  # Secondary gold
COLOR_GREEN = (22, 163, 74)        # #16A34A Reveal correct green
COLOR_GREEN_DARK = (15, 92, 44)    # Option reveal fill
COLOR_WHITE = (255, 255, 255)      # Crisp white text
COLOR_MUTED = (203, 213, 225)      # Soft slate-white
COLOR_BAR_BG = (60, 26, 42)        # Progress bar track
COLOR_RED = (239, 68, 68)          # Low-time countdown accent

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


HAS_RAQM = bool(features.check("raqm"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("tnpsc-live")


# ---------------------------------------------------------------------------
# Dual-Font System (Tamil + Latin) & Mixed-Script Rendering
# ---------------------------------------------------------------------------
def resolve_tamil_font_path() -> Optional[Path]:
    """Return the first available Tamil-capable font path."""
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
    """Return the first available bold Latin/ASCII font path."""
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
    """Load TrueType font with RAQM shaping when available for Tamil uyirmei glyphs."""
    if font_path is not None:
        kwargs = {}
        if HAS_RAQM:
            kwargs["layout_engine"] = ImageFont.Layout.RAQM
        try:
            return ImageFont.truetype(str(font_path), size=size, **kwargs)
        except Exception as exc:
            logger.warning("Failed to load font %s at size %d: %s", font_path, size, exc)
    return ImageFont.load_default()


def split_script_runs(text: str) -> List[Tuple[str, bool]]:
    """Split text into [(segment, is_tamil), ...] preserving exact order."""
    if not text:
        return []
    runs: List[Tuple[str, bool]] = []
    for part in TAMIL_RUN_REGEX.split(text):
        if not part:
            continue
        is_tamil = bool(TAMIL_RUN_REGEX.fullmatch(part))
        runs.append((part, is_tamil))
    return runs


def measure_mixed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
) -> int:
    """Compute exact rendered pixel width across mixed Tamil + Latin script runs."""
    total_w = 0
    for seg, is_tamil in split_script_runs(text):
        fnt = tamil_font if is_tamil else latin_font
        total_w += int(draw.textlength(seg, font=fnt))
    return total_w


def draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    xy: Tuple[int, int],
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
    fill: Tuple[int, int, int],
) -> int:
    """Draw mixed Tamil + Latin text cleanly without tofu boxes, returning final x."""
    x, y = xy
    for seg, is_tamil in split_script_runs(text):
        fnt = tamil_font if is_tamil else latin_font
        draw.text((x, y), seg, font=fnt, fill=fill)
        x += int(draw.textlength(seg, font=fnt))
    return x


def wrap_mixed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    tamil_font: ImageFont.ImageFont,
    latin_font: ImageFont.ImageFont,
    max_width: int,
) -> List[str]:
    """Word-wrap mixed Tamil/English text using exact pixel widths so nothing clips."""
    words = text.split()
    if not words:
        return [""]

    lines: List[str] = []
    current = words[0]

    for word in words[1:]:
        candidate = f"{current} {word}"
        if measure_mixed_text(draw, candidate, tamil_font, latin_font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            if measure_mixed_text(draw, word, tamil_font, latin_font) > max_width:
                chunk = ""
                for ch in word:
                    test_chunk = chunk + ch
                    if measure_mixed_text(draw, test_chunk, tamil_font, latin_font) <= max_width or not chunk:
                        chunk = test_chunk
                    else:
                        lines.append(chunk)
                        chunk = ch
                current = chunk
            else:
                current = word

    if current:
        lines.append(current)
    return lines


def fit_mixed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    tamil_font_path: Optional[Path],
    latin_font_path: Optional[Path],
    max_width: int,
    max_height: int,
    start_size: int,
    min_size: int = 15,
    line_spacing: float = 1.32,
) -> Tuple[ImageFont.ImageFont, ImageFont.ImageFont, List[str], int]:
    """Pick the largest font size that fits wrapped mixed-script text inside max_width x max_height."""
    for size in range(start_size, min_size - 1, -2):
        t_font = load_font(tamil_font_path, size)
        l_font = load_font(latin_font_path, size)
        lines = wrap_mixed_text(draw, text, t_font, l_font, max_width)
        line_h = int(size * line_spacing)
        if len(lines) * line_h <= max_height:
            return t_font, l_font, lines, line_h

    t_font = load_font(tamil_font_path, min_size)
    l_font = load_font(latin_font_path, min_size)
    lines = wrap_mixed_text(draw, text, t_font, l_font, max_width)
    line_h = int(min_size * line_spacing)
    max_lines = max(1, max_height // max(1, line_h))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + "..."
    return t_font, l_font, lines, line_h


# ---------------------------------------------------------------------------
# Audio Helpers (PCM 16-bit mono @ 44100 Hz)
# ---------------------------------------------------------------------------
def load_wav_pcm(path: Path, target_rate: int = SAMPLE_RATE) -> Optional[np.ndarray]:
    """Load a WAV file and convert it to mono int16 numpy array at target_rate."""
    if not path.exists():
        logger.warning("Audio file not found (%s). Using silent fallback.", path)
        return None

    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            raw = wf.readframes(n_frames)

        if sampwidth == 1:
            audio = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif sampwidth == 2:
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 4:
            audio = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            logger.warning("Unsupported sample width %d in %s. Using silence.", sampwidth, path)
            return None

        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1)

        if len(audio) == 0:
            return None

        if framerate != target_rate:
            new_len = max(1, int(round(len(audio) * target_rate / framerate)))
            old_idx = np.linspace(0.0, 1.0, len(audio))
            new_idx = np.linspace(0.0, 1.0, new_len)
            audio = np.interp(new_idx, old_idx, audio)

        return np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    except Exception as exc:
        logger.warning("Could not read WAV %s (%s). Using silent fallback.", path, exc)
        return None


def make_segment_pcm(
    source: Optional[np.ndarray],
    duration_sec: int,
    loop: bool = False,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    """Return an int16 mono array of exact length duration_sec * sample_rate."""
    target_len = int(duration_sec * sample_rate)
    if source is None or len(source) == 0:
        return np.zeros(target_len, dtype=np.int16)

    if len(source) >= target_len:
        return source[:target_len].copy()

    if loop:
        repeats = (target_len + len(source) - 1) // len(source)
        return np.tile(source, repeats)[:target_len].copy()

    out = np.zeros(target_len, dtype=np.int16)
    out[: len(source)] = source
    return out


def build_session_audio_wav(out_path: Path, num_questions: int) -> None:
    """Generate a sample-accurate WAV track matching the exact video timeline."""
    tick_raw = load_wav_pcm(SOUND_TICK_PATH)
    chime_raw = load_wav_pcm(SOUND_CHIME_PATH)

    intro_seg = np.zeros(INTRO_SECONDS * SAMPLE_RATE, dtype=np.int16)
    tick_seg = make_segment_pcm(tick_raw, COUNTDOWN_SECONDS, loop=True)
    chime_seg = make_segment_pcm(chime_raw, REVEAL_SECONDS, loop=False)
    outro_seg = np.zeros(OUTRO_SECONDS * SAMPLE_RATE, dtype=np.int16)

    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(intro_seg.tobytes())
        tick_bytes = tick_seg.tobytes()
        chime_bytes = chime_seg.tobytes()
        for _ in range(num_questions):
            wf.writeframes(tick_bytes)
            wf.writeframes(chime_bytes)
        wf.writeframes(outro_seg.tobytes())

    total_sec = INTRO_SECONDS + num_questions * (COUNTDOWN_SECONDS + REVEAL_SECONDS) + OUTRO_SECONDS
    logger.info("Built session audio track: %s (%ds total)", out_path.name, total_sec)


# ---------------------------------------------------------------------------
# Thread-Safe Leaderboard & Live Chat Listener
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
        self._attempted: set = set()  # (user_id, q_num) prevents duplicate/spam attempts
        self._current_q_num: Optional[int] = None
        self._scored_total = 0

    def load_dummy_data(self) -> None:
        """Populate realistic Tamil student names/scores for --test visual verification."""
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

    def register_shown_question(self, q_num: int, correct_answer: str) -> None:
        """Register a question as soon as it appears on screen; stays open for the whole stream."""
        with self._lock:
            self._current_q_num = q_num
            self._answers_by_qnum[q_num] = correct_answer.strip().upper()

    def record_comment(self, user_id: str, display_name: str, message: str) -> bool:
        """Parse '1 A' / 'Q12 B' (any shown question anytime) or plain 'A' (current question)."""
        text = (message or "").strip()
        if not text:
            return False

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

        clean_name = (display_name or "Student").strip() or "Student"
        if len(clean_name) > 20:
            clean_name = clean_name[:19] + "…"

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
        """Return (unique_students, total_correct_answers)."""
        with self._lock:
            return len(self._scores), self._scored_total

    def get_top_10(self) -> List[Tuple[str, int]]:
        with self._lock:
            ranked = sorted(
                self._scores.values(),
                key=lambda e: (-e.score, e.last_time),
            )
            return [(e.name, e.score) for e in ranked[:10]]


class YouTubeChatListener(threading.Thread):
    """Background daemon reading YouTube Live Chat via chat-downloader (primary) with resilient pytchat fallback."""

    def __init__(self, video_id: str, leaderboard: LeaderboardManager, stop_event: threading.Event) -> None:
        super().__init__(daemon=True)
        self.video_id = video_id.strip()
        self.leaderboard = leaderboard
        self.stop_event = stop_event

    def _run_chat_downloader(self) -> bool:
        try:
            from chat_downloader import ChatDownloader
        except ImportError:
            logger.warning("chat-downloader not installed; falling back to pytchat.")
            return False

        url = f"https://www.youtube.com/watch?v={self.video_id}"
        logger.info("Connecting chat-downloader to YouTube Live: %s", url)
        downloader = ChatDownloader()
        chat = downloader.get_chat(url, chat_type="live")
        logger.info("chat-downloader connected! Listening for comments...")

        for message in chat:
            if self.stop_event.is_set():
                break
            author = message.get("author") or {}
            author_name = author.get("name") or "Student"
            author_id = author.get("id") or author_name
            text = message.get("message") or ""
            self.leaderboard.record_comment(author_id, author_name, text)
        return True

    def _run_pytchat(self) -> None:
        import pytchat

        logger.info("Connecting pytchat to video ID: %s", self.video_id)
        chat = pytchat.create(
            video_id=self.video_id,
            interruptable=False,
            force_replay=False,
        )
        try:
            logger.info("pytchat connected! Listening for comments...")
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
                    logger.warning("pytchat item fetch error: %s", inner_exc)
                    break

                # Poll every 1.2s instead of 0.35s to avoid YouTube throttling
                self.stop_event.wait(1.2)

            if not self.stop_event.is_set():
                try:
                    chat.raise_for_status()
                except Exception as status_exc:
                    logger.warning("pytchat stopped with status: %s", status_exc)
                else:
                    logger.warning("pytchat session ended unexpectedly (is_alive=False).")
        finally:
            try:
                chat.terminate()
            except Exception:
                pass

    def run(self) -> None:
        backoff = 3
        use_chat_downloader = True

        while not self.stop_event.is_set():
            try:
                if use_chat_downloader:
                    ok = self._run_chat_downloader()
                    if not ok:
                        use_chat_downloader = False
                        continue
                    backoff = 3
                else:
                    self._run_pytchat()
                    # Re-check quickly if pytchat dropped, then back off gradually
                    backoff = min(backoff + 2, 20)
            except Exception as exc:
                logger.warning(
                    "%s error (%s); switching/retrying in %ds...",
                    "chat-downloader" if use_chat_downloader else "pytchat",
                    exc,
                    backoff,
                )
                use_chat_downloader = not use_chat_downloader
                backoff = min(backoff * 2, 30)

            if not self.stop_event.is_set():
                self.stop_event.wait(backoff)


# ---------------------------------------------------------------------------
# Vertical 9:16 Slide & Frame Renderer (720x1280, Pillow)
# ---------------------------------------------------------------------------
class FrameRenderer:
    """Broadcast-pro minimal dual-ratio renderer supporting 16:9 (1280x720) and 9:16 (720x1280)."""

    def __init__(self, ratio: str = "16:9") -> None:
        self.ratio = ratio if ratio in ("16:9", "9:16") else "16:9"
        if self.ratio == "16:9":
            self.width, self.height = 1280, 720
        else:
            self.width, self.height = 720, 1280

        self.tamil_font_path = resolve_tamil_font_path()
        self.latin_font_path = resolve_latin_font_path()
        logger.info(
            "Layout: %s (%dx%d) | Tamil: %s | Latin: %s | RAQM: %s",
            self.ratio,
            self.width,
            self.height,
            self.tamil_font_path or "default",
            self.latin_font_path or "default",
            HAS_RAQM,
        )

        # Crisp pro typography (compact header + smaller leaderboard text)
        self.font_brand_sm = load_font(self.latin_font_path, 16 if self.ratio == "16:9" else 15)
        self.font_badge = load_font(self.latin_font_path, 18)
        self.font_timer = load_font(self.latin_font_path, 23)
        self.font_opt_key = load_font(self.latin_font_path, 23 if self.ratio == "16:9" else 24)
        self.font_lb_title = load_font(self.latin_font_path, 15)
        self.font_lb_hint = load_font(self.latin_font_path, 13)
        self.font_lb_rank = load_font(self.latin_font_path, 13)
        self.font_lb_score = load_font(self.latin_font_path, 14)

        self._studio_bg = self._build_studio_bg()

    def _build_studio_bg(self) -> Image.Image:
        """Build a rich dark-maroon to deep-obsidian gradient with soft radial spotlight."""
        y_coords = np.linspace(0.0, 1.0, self.height, dtype=np.float32)[:, None]
        x_coords = np.linspace(0.0, 1.0, self.width, dtype=np.float32)[None, :]

        top_c = np.array([48.0, 15.0, 32.0], dtype=np.float32)
        bot_c = np.array([15.0, 5.0, 11.0], dtype=np.float32)
        rgb = top_c[None, None, :] * (1.0 - y_coords[:, :, None]) + bot_c[None, None, :] * y_coords[:, :, None]

        cx = 0.35 if self.ratio == "16:9" else 0.5
        cy = 0.38 if self.ratio == "16:9" else 0.30
        dist_sq = ((x_coords - cx) / 0.55) ** 2 + ((y_coords - cy) / 0.34) ** 2
        glow = np.exp(-dist_sq * 1.4)[:, :, None]
        glow_color = np.array([46.0, 18.0, 34.0], dtype=np.float32)
        rgb = np.clip(rgb + glow * glow_color, 0, 255).astype(np.uint8)
        return Image.fromarray(rgb, mode="RGB")

    def load_or_generate_slide(self, path: Path, is_intro: bool) -> Image.Image:
        """Load intro/outro PNG slide if present, else generate pro dark-maroon slide."""
        if path.exists():
            try:
                img = Image.open(path).convert("RGB")
                if img.size != (self.width, self.height):
                    img = img.resize((self.width, self.height), Image.Resampling.LANCZOS)
                logger.info("Loaded slide image: %s", path.name)
                return img
            except Exception as exc:
                logger.warning("Failed to load slide %s (%s). Generating fallback slide.", path, exc)

        logger.info("Generating fallback %s %s slide.", self.ratio, "intro" if is_intro else "outro")
        img = self._studio_bg.copy()
        draw = ImageDraw.Draw(img)

        w, h = self.width, self.height
        draw.rectangle([0, 0, w, 8], fill=COLOR_YELLOW)
        draw.rectangle([0, h - 8, w, h], fill=COLOR_YELLOW)

        if self.ratio == "16:9":
            self._draw_shadow_card(draw, [90, 80, w - 90, h - 80], radius=26, fill=(14, 30, 56), outline=COLOR_YELLOW, width=3)
            brand_f = load_font(self.latin_font_path, 44)
            sub_f = load_font(self.latin_font_path, 38)
            meta_f = load_font(self.latin_font_path, 24)
            small_f = load_font(self.latin_font_path, 20)

            self._draw_centered_text(draw, BRAND_NAME, 160, brand_f, COLOR_YELLOW)
            self._draw_centered_text(draw, BRAND_HANDLE, 222, small_f, COLOR_MUTED)
            draw.line([w // 2 - 200, 270, w // 2 + 200, 270], fill=COLOR_YELLOW, width=2)
            if is_intro:
                self._draw_centered_text(draw, "TNPSC LIVE TEST", 315, sub_f, COLOR_WHITE)
                self._draw_centered_text(draw, "Comment: QNo + Answer  (e.g. 1 A)", 405, meta_f, COLOR_YELLOW)
                self._draw_centered_text(draw, "15s Timer  |  8s Answer Reveal  |  Top 10 Leaderboard", 470, small_f, COLOR_MUTED)
            else:
                self._draw_centered_text(draw, "TEST COMPLETED", 315, sub_f, COLOR_WHITE)
                self._draw_centered_text(draw, "Thank you for participating!", 405, meta_f, COLOR_YELLOW)
                self._draw_centered_text(draw, f"Subscribe & Turn on Bell  |  {BRAND_HANDLE}", 470, small_f, COLOR_MUTED)
        else:
            self._draw_shadow_card(draw, [44, 190, w - 44, h - 190], radius=28, fill=(14, 30, 56), outline=COLOR_YELLOW, width=3)
            brand_f = load_font(self.latin_font_path, 38)
            sub_f = load_font(self.latin_font_path, 34)
            meta_f = load_font(self.latin_font_path, 22)
            small_f = load_font(self.latin_font_path, 19)

            self._draw_centered_text(draw, "THAMIZHAN RAJ", 340, brand_f, COLOR_YELLOW)
            self._draw_centered_text(draw, "ACADEMY", 390, brand_f, COLOR_YELLOW)
            self._draw_centered_text(draw, BRAND_HANDLE, 446, small_f, COLOR_MUTED)
            draw.line([w // 2 - 140, 496, w // 2 + 140, 496], fill=COLOR_YELLOW, width=2)
            if is_intro:
                self._draw_centered_text(draw, "TNPSC LIVE TEST", 548, sub_f, COLOR_WHITE)
                self._draw_centered_text(draw, "Comment: QNo + Answer  (e.g. 1 A)", 642, meta_f, COLOR_YELLOW)
                self._draw_centered_text(draw, "15s Timer  |  8s Answer Reveal", 710, small_f, COLOR_MUTED)
                self._draw_centered_text(draw, "Live Top 10 Leaderboard", 748, small_f, COLOR_MUTED)
            else:
                self._draw_centered_text(draw, "TEST COMPLETED", 548, sub_f, COLOR_WHITE)
                self._draw_centered_text(draw, "Thank you for participating!", 645, meta_f, COLOR_YELLOW)
                self._draw_centered_text(draw, "Subscribe & Turn on Bell", 712, small_f, COLOR_MUTED)
                self._draw_centered_text(draw, BRAND_HANDLE, 748, small_f, COLOR_MUTED)

        return img

    @staticmethod
    def _draw_shadow_card(
        draw: ImageDraw.ImageDraw,
        box: List[int],
        radius: int,
        fill: Tuple[int, int, int],
        outline: Tuple[int, int, int],
        width: int = 2,
    ) -> None:
        x1, y1, x2, y2 = box
        draw.rounded_rectangle([x1 + 2, y1 + 5, x2 + 2, y2 + 5], radius=radius, fill=(8, 4, 9))
        draw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=fill, outline=outline, width=width)

    def _draw_centered_text(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        y: int,
        font: ImageFont.ImageFont,
        fill: Tuple[int, int, int],
    ) -> None:
        tw = int(draw.textlength(text, font=font))
        draw.text(((self.width - tw) // 2, y), text, font=font, fill=fill)

    @staticmethod
    def _draw_checkmark(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color: Tuple[int, int, int]) -> None:
        pts = [
            (cx - int(size * 0.45), cy + int(size * 0.02)),
            (cx - int(size * 0.12), cy + int(size * 0.36)),
            (cx + int(size * 0.50), cy - int(size * 0.36)),
        ]
        draw.line(pts, fill=color, width=4, joint="curve")

    def render_question_base(
        self,
        q_index: int,
        total_questions: int,
        question_data: dict,
        leaderboard: List[Tuple[str, int]],
        revealed: bool = False,
    ) -> Image.Image:
        if self.ratio == "16:9":
            return self._render_question_16x9(q_index, total_questions, question_data, leaderboard, revealed)
        return self._render_question_9x16(q_index, total_questions, question_data, leaderboard, revealed)

    def _render_header(self, draw: ImageDraw.ImageDraw, q_index: int, total_questions: int, header_h: int, pad: int) -> None:
        w = self.width
        draw.rectangle([0, 0, w, header_h], fill=(16, 6, 12))
        draw.rectangle([0, header_h - 2, w, header_h], fill=(92, 54, 72))

        pill_y1 = (header_h - 36) // 2
        pill_y2 = pill_y1 + 36
        draw.rounded_rectangle([pad, pill_y1, pad + 132, pill_y2], radius=18, fill=(22, 42, 74), outline=COLOR_YELLOW, width=2)
        q_label = f"Q {q_index}/{total_questions}"
        qw = int(draw.textlength(q_label, font=self.font_badge))
        draw.text((pad + (132 - qw) // 2, pill_y1 + 8), q_label, font=self.font_badge, fill=COLOR_YELLOW)

        self._draw_centered_text(draw, BRAND_NAME, (header_h - 18) // 2 + 1, self.font_brand_sm, (230, 200, 120))

    def _render_option_card(
        self,
        draw: ImageDraw.ImageDraw,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        key: str,
        opt_text: str,
        revealed: bool,
        correct_key: str,
        start_size: int = 24,
    ) -> None:
        card_h = y2 - y1
        card_w = x2 - x1
        is_correct = revealed and key == correct_key
        if is_correct:
            fill = (14, 94, 54)
            outline = COLOR_YELLOW
            border_w = 3
            badge_bg = COLOR_YELLOW
            badge_fg = (14, 24, 38)
            text_color = COLOR_WHITE
            text_max_w = card_w - 138
        elif revealed:
            fill = (18, 30, 48)
            outline = (42, 58, 82)
            border_w = 1
            badge_bg = (46, 62, 86)
            badge_fg = (148, 163, 184)
            text_color = (148, 163, 184)
            text_max_w = card_w - 102
        else:
            fill = (20, 42, 74)
            outline = (52, 90, 140)
            border_w = 2
            badge_bg = COLOR_YELLOW
            badge_fg = (16, 20, 32)
            text_color = COLOR_WHITE
            text_max_w = card_w - 102

        self._draw_shadow_card(draw, [x1, y1, x2, y2], radius=14, fill=fill, outline=outline, width=border_w)

        b_size = min(52, card_h - 24)
        bx1 = x1 + 16
        by1 = y1 + (card_h - b_size) // 2
        draw.rounded_rectangle([bx1, by1, bx1 + b_size, by1 + b_size], radius=12, fill=badge_bg)
        kw = int(draw.textlength(key, font=self.font_opt_key))
        draw.text((bx1 + (b_size - kw) // 2, by1 + (b_size - 24) // 2), key, font=self.font_opt_key, fill=badge_fg)

        ot_f, ol_f, o_lines, o_line_h = fit_mixed_text(
            draw,
            opt_text,
            self.tamil_font_path,
            self.latin_font_path,
            max_width=text_max_w,
            max_height=card_h - 16,
            start_size=start_size,
            min_size=15,
            line_spacing=1.26,
        )
        total_oh = len(o_lines) * o_line_h
        oty = y1 + (card_h - total_oh) // 2
        tx = bx1 + b_size + 18
        for line in o_lines:
            draw_mixed_text(draw, (tx, oty), line, ot_f, ol_f, text_color)
            oty += o_line_h

        if is_correct:
            cx, cy = x2 - 32, y1 + card_h // 2
            draw.ellipse([cx - 17, cy - 17, cx + 17, cy + 17], fill=COLOR_YELLOW)
            self._draw_checkmark(draw, cx, cy, 16, (14, 70, 40))

    def _render_leaderboard_row(
        self,
        draw: ImageDraw.ImageDraw,
        rx: int,
        ry: int,
        col_w: int,
        row_h: int,
        rank: int,
        row_idx: int,
        leaderboard: List[Tuple[str, int]],
    ) -> None:
        medal_colors = {
            1: (255, 212, 38),
            2: (209, 217, 230),
            3: (218, 148, 86),
        }
        if rank == 1:
            row_bg, row_outline = (58, 42, 18), (160, 126, 36)
        elif rank == 2:
            row_bg, row_outline = (34, 48, 70), (92, 112, 142)
        elif rank == 3:
            row_bg, row_outline = (48, 34, 28), (128, 86, 56)
        else:
            row_bg = (19, 34, 58) if row_idx % 2 == 0 else (16, 29, 50)
            row_outline = (34, 54, 84)

        inner_h = row_h - 8
        draw.rounded_rectangle([rx, ry, rx + col_w, ry + inner_h], radius=10, fill=row_bg, outline=row_outline, width=1)
        ty = ry + (inner_h - 16) // 2

        if rank <= len(leaderboard):
            name, score = leaderboard[rank - 1]
            r_col = medal_colors.get(rank, (148, 163, 184))
            draw.text((rx + 10, ty), f"{rank:>2}.", font=self.font_lb_rank, fill=r_col)

            nt_f, nl_f, n_lines, _ = fit_mixed_text(
                draw, name, self.tamil_font_path, self.latin_font_path, col_w - 86, 24, 14, 12
            )
            draw_mixed_text(draw, (rx + 38, ty - 1), n_lines[0], nt_f, nl_f, (241, 245, 249))

            sc_text = f"{score}"
            sw = int(draw.textlength(sc_text, font=self.font_lb_score))
            pill_x1 = rx + col_w - max(36, sw + 16) - 8
            py1 = ry + (inner_h - 24) // 2
            draw.rounded_rectangle([pill_x1, py1, rx + col_w - 8, py1 + 24], radius=12, fill=(10, 20, 36))
            draw.text((pill_x1 + ((rx + col_w - 8 - pill_x1) - sw) // 2, py1 + 4), sc_text, font=self.font_lb_score, fill=COLOR_YELLOW)
        else:
            draw.text((rx + 10, ty), f"{rank:>2}.", font=self.font_lb_rank, fill=(84, 104, 134))
            draw.text((rx + 38, ty), "—", font=self.font_lb_rank, fill=(84, 104, 134))
            draw.text((rx + col_w - 24, ty), "0", font=self.font_lb_score, fill=(84, 104, 134))

    def _render_question_16x9(
        self,
        q_index: int,
        total_questions: int,
        question_data: dict,
        leaderboard: List[Tuple[str, int]],
        revealed: bool,
    ) -> Image.Image:
        img = self._studio_bg.copy()
        draw = ImageDraw.Draw(img)

        pad = 24
        self._render_header(draw, q_index, total_questions, header_h=60, pad=pad)

        # Left main zone (Question + 4 stacked Options)
        left_x1, left_x2 = pad, 888
        left_w = left_x2 - left_x1

        q_top, q_bot = 80, 306
        self._draw_shadow_card(draw, [left_x1, q_top, left_x2, q_bot], radius=18, fill=(14, 30, 56), outline=(58, 96, 148), width=2)
        draw.rounded_rectangle([left_x1 + 28, q_top, left_x2 - 28, q_top + 5], radius=2, fill=COLOR_YELLOW)

        q_text = clean_display_text(question_data.get("question", ""))
        qt_f, ql_f, q_lines, q_line_h = fit_mixed_text(
            draw,
            q_text,
            self.tamil_font_path,
            self.latin_font_path,
            max_width=left_w - 52,
            max_height=(q_bot - q_top) - 40,
            start_size=30,
            min_size=18,
            line_spacing=1.34,
        )
        total_qh = len(q_lines) * q_line_h
        qy = q_top + ((q_bot - q_top) - total_qh) // 2 + 2
        for line in q_lines:
            draw_mixed_text(draw, (left_x1 + 26, qy), line, qt_f, ql_f, COLOR_WHITE)
            qy += q_line_h

        options = normalize_options(question_data.get("options", {}))
        correct_key = str(question_data.get("answer", "")).strip().upper()
        opt_h, opt_gap, opt_y = 76, 12, 324
        for key in ["A", "B", "C", "D"]:
            self._render_option_card(
                draw, left_x1, opt_y, left_x2, opt_y + opt_h, key, str(options.get(key, "")).strip(), revealed, correct_key, start_size=23
            )
            opt_y += opt_h + opt_gap

        # Right sidebar (Compact 1-column Top 10 Leaderboard)
        lb_x, lb_y, lb_w, lb_h = 910, 80, self.width - pad - 910, 584
        self._draw_shadow_card(draw, [lb_x, lb_y, lb_x + lb_w, lb_y + lb_h], radius=18, fill=(13, 25, 44), outline=(72, 92, 126), width=2)

        draw.rounded_rectangle([lb_x, lb_y, lb_x + lb_w, lb_y + 42], radius=16, fill=(26, 44, 74))
        draw.rectangle([lb_x, lb_y + 24, lb_x + lb_w, lb_y + 42], fill=(26, 44, 74))
        draw.line([lb_x + 1, lb_y + 42, lb_x + lb_w - 1, lb_y + 42], fill=(72, 92, 126), width=1)
        draw.text((lb_x + 16, lb_y + 13), "TOP 10", font=self.font_lb_title, fill=COLOR_YELLOW)
        hint_txt = "Comment: 1 A"
        hw = int(draw.textlength(hint_txt, font=self.font_lb_hint))
        draw.text((lb_x + lb_w - 16 - hw, lb_y + 14), hint_txt, font=self.font_lb_hint, fill=(180, 198, 224))

        row_h = 52
        row_start_y = lb_y + 52
        for idx in range(10):
            self._render_leaderboard_row(draw, lb_x + 12, row_start_y + idx * row_h, lb_w - 24, row_h, idx + 1, idx, leaderboard)

        # Bottom thin progress bar track
        draw.rounded_rectangle([pad, 684, self.width - pad, 700], radius=8, fill=(44, 22, 34), outline=(86, 50, 68), width=1)
        return img

    def _render_question_9x16(
        self,
        q_index: int,
        total_questions: int,
        question_data: dict,
        leaderboard: List[Tuple[str, int]],
        revealed: bool,
    ) -> Image.Image:
        img = self._studio_bg.copy()
        draw = ImageDraw.Draw(img)

        pad = 24
        content_w = self.width - pad * 2
        self._render_header(draw, q_index, total_questions, header_h=68, pad=pad)

        q_top, q_bot = 88, 376
        self._draw_shadow_card(draw, [pad, q_top, self.width - pad, q_bot], radius=20, fill=(14, 30, 56), outline=(58, 96, 148), width=2)
        draw.rounded_rectangle([pad + 28, q_top, self.width - pad - 28, q_top + 5], radius=2, fill=COLOR_YELLOW)

        q_text = clean_display_text(question_data.get("question", ""))
        qt_f, ql_f, q_lines, q_line_h = fit_mixed_text(
            draw,
            q_text,
            self.tamil_font_path,
            self.latin_font_path,
            max_width=content_w - 52,
            max_height=(q_bot - q_top) - 44,
            start_size=31,
            min_size=19,
            line_spacing=1.36,
        )
        total_qh = len(q_lines) * q_line_h
        qy = q_top + ((q_bot - q_top) - total_qh) // 2 + 2
        for line in q_lines:
            draw_mixed_text(draw, (pad + 26, qy), line, qt_f, ql_f, COLOR_WHITE)
            qy += q_line_h

        options = normalize_options(question_data.get("options", {}))
        correct_key = str(question_data.get("answer", "")).strip().upper()
        opt_h, opt_gap, opt_y = 92, 14, 398
        for key in ["A", "B", "C", "D"]:
            self._render_option_card(
                draw, pad, opt_y, self.width - pad, opt_y + opt_h, key, str(options.get(key, "")).strip(), revealed, correct_key, start_size=24
            )
            opt_y += opt_h + opt_gap

        lb_x, lb_y, lb_w, lb_h = pad, 840, content_w, 344
        self._draw_shadow_card(draw, [lb_x, lb_y, lb_x + lb_w, lb_y + lb_h], radius=18, fill=(13, 25, 44), outline=(72, 92, 126), width=2)

        draw.rounded_rectangle([lb_x, lb_y, lb_x + lb_w, lb_y + 40], radius=16, fill=(26, 44, 74))
        draw.rectangle([lb_x, lb_y + 22, lb_x + lb_w, lb_y + 40], fill=(26, 44, 74))
        draw.line([lb_x + 1, lb_y + 40, lb_x + lb_w - 1, lb_y + 40], fill=(72, 92, 126), width=1)
        draw.text((lb_x + 18, lb_y + 12), "TOP 10 LEADERBOARD", font=self.font_lb_title, fill=COLOR_YELLOW)
        hint_txt = "Comment: 1 A"
        hw = int(draw.textlength(hint_txt, font=self.font_lb_hint))
        draw.text((lb_x + lb_w - 18 - hw, lb_y + 13), hint_txt, font=self.font_lb_hint, fill=(180, 198, 224))

        col_gap = 10
        col_w = (lb_w - 24 - col_gap) // 2
        row_h = 56
        row_start_y = lb_y + 50
        for idx in range(10):
            col = 0 if idx < 5 else 1
            row = idx if idx < 5 else idx - 5
            self._render_leaderboard_row(
                draw, lb_x + 12 + col * (col_w + col_gap), row_start_y + row * row_h, col_w, row_h, idx + 1, row, leaderboard
            )

        draw.rounded_rectangle([pad, 1218, self.width - pad, 1236], radius=9, fill=(44, 22, 34), outline=(86, 50, 68), width=1)
        return img

    def overlay_countdown(
        self,
        base_img: Image.Image,
        remaining_ratio: float,
        remaining_secs: int,
        revealed: bool = False,
    ) -> Image.Image:
        frame = base_img.copy()
        draw = ImageDraw.Draw(frame)

        pad = 24
        header_h = 60 if self.ratio == "16:9" else 68
        pill_y1 = (header_h - 36) // 2
        pill_y2 = pill_y1 + 36

        if revealed:
            pill_fill, pill_text, text_color = COLOR_GREEN, "ANS", COLOR_WHITE
        elif remaining_secs <= 4:
            pill_fill, pill_text, text_color = COLOR_RED, f"{max(0, remaining_secs):02d}s", COLOR_WHITE
        else:
            pill_fill, pill_text, text_color = COLOR_YELLOW, f"{max(0, remaining_secs):02d}s", (16, 20, 32)

        px1, px2 = self.width - pad - 102, self.width - pad
        draw.rounded_rectangle([px1, pill_y1, px2, pill_y2], radius=18, fill=pill_fill)
        pw = int(draw.textlength(pill_text, font=self.font_timer))
        draw.text((px1 + (102 - pw) // 2, pill_y1 + 6), pill_text, font=self.font_timer, fill=text_color)

        if self.ratio == "16:9":
            track_x1, track_y1, track_x2, track_y2, rad = pad + 2, 686, self.width - pad - 2, 698, 6
        else:
            track_x1, track_y1, track_x2, track_y2, rad = pad + 2, 1220, self.width - pad - 2, 1234, 7

        max_bar_w = track_x2 - track_x1
        draw.rounded_rectangle([track_x1, track_y1, track_x2, track_y2], radius=rad, fill=(44, 22, 34))

        ratio = max(0.0, min(1.0, remaining_ratio))
        bar_w = int(max_bar_w * ratio)
        if revealed:
            bar_color, bar_w = COLOR_GREEN, max_bar_w
        elif remaining_secs <= 4:
            bar_color = COLOR_RED
        else:
            bar_color = COLOR_YELLOW

        if bar_w > 6:
            draw.rounded_rectangle([track_x1, track_y1, track_x1 + bar_w, track_y2], radius=rad, fill=bar_color)

        return frame


# ---------------------------------------------------------------------------
# Data Loading & Persistence
# ---------------------------------------------------------------------------
def load_json_list(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def select_questions(test_mode: bool, limit: int) -> Tuple[List[dict], List[str]]:
    """Select 3 questions in --test mode or up to `limit` fresh random-mix MCQs in normal mode."""
    all_questions = load_json_list(QUESTIONS_PATH)
    if not all_questions:
        raise RuntimeError(f"No questions found in {QUESTIONS_PATH}")

    used_ids: List[str] = [str(qid) for qid in load_json_list(USED_QUESTIONS_PATH)]

    if test_mode:
        selected = list(all_questions)[:TEST_QUESTION_COUNT]
        logger.info("[TEST MODE] Selected %d questions (used_questions.json will NOT be modified).", len(selected))
        return selected, used_ids

    used_set = set(used_ids)
    fresh = [q for q in all_questions if str(q.get("id", "")) not in used_set]
    if not fresh:
        raise RuntimeError("No fresh unused questions remain. Add more MCQs or reset used_questions.json.")

    random.shuffle(fresh)
    target = max(1, limit)
    if len(fresh) < target:
        logger.warning(
            "Only %d fresh questions available (requested %d). Proceeding with all %d fresh questions.",
            len(fresh),
            target,
            len(fresh),
        )
        return fresh, used_ids

    return fresh[:target], used_ids


def save_used_questions(used_ids: List[str], newly_used: List[str]) -> None:
    seen = set(used_ids)
    merged = list(used_ids)
    for qid in newly_used:
        if qid not in seen:
            merged.append(qid)
            seen.add(qid)
    with open(USED_QUESTIONS_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    logger.info("Updated %s (%d total used IDs).", USED_QUESTIONS_PATH.name, len(merged))


# ---------------------------------------------------------------------------
# FFmpeg Runner
# ---------------------------------------------------------------------------
def build_ffmpeg_command(audio_wav_path: Path, test_mode: bool, stream_key: str, width: int, height: int) -> List[str]:
    """Construct FFmpeg command optimized for 2-core GitHub Actions runners."""
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel", "warning",
        "-thread_queue_size", "64",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(FPS),
        "-i", "pipe:0",
        "-i", str(audio_wav_path),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-x264-params", "nal-hrd=cbr:force-cfr=1",
        "-pix_fmt", "yuv420p",
        "-g", str(FPS * 2),
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", str(SAMPLE_RATE),
        "-ac", "1",
        "-shortest",
    ]

    if test_mode:
        out_file = str(BASE_DIR / "test_preview.mp4")
        cmd += ["-f", "mp4", "-movflags", "+faststart", out_file]
    else:
        rtmp_url = f"rtmp://a.rtmp.youtube.com/live2/{stream_key}"
        cmd += ["-b:v", "2500k", "-minrate", "2500k", "-maxrate", "2500k", "-bufsize", "5000k", "-f", "flv", rtmp_url]

    return cmd


def pace_frame(frame_idx: int, start_time: float, real_time: bool) -> None:
    """Pace frame emission at 24 fps during live RTMP streaming; run unthrottled in --test."""
    if not real_time:
        return
    target_elapsed = frame_idx / FPS
    now_elapsed = time.monotonic() - start_time
    sleep_for = target_elapsed - now_elapsed
    if sleep_for > 0:
        time.sleep(sleep_for)


# ---------------------------------------------------------------------------
# Main Pipeline
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(
        description="THAMIZHAN RAJ ACADEMY - TNPSC 9:16 Vertical YouTube Live Streamer"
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
    args = parser.parse_args()
    test_mode = bool(args.test)

    stream_key = (os.environ.get("YOUTUBE_STREAM_KEY", "").strip().splitlines() or [""])[0].strip()
    video_id = os.environ.get("YOUTUBE_VIDEO_ID", "").strip()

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
        chat_thread = YouTubeChatListener(video_id=video_id, leaderboard=leaderboard, stop_event=stop_event)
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

        cmd = build_ffmpeg_command(audio_wav_path=audio_wav, test_mode=test_mode, stream_key=stream_key, width=renderer.width, height=renderer.height)
        logger.info("Starting FFmpeg %s (%dx%d, %s mode)...", args.ratio, renderer.width, renderer.height, "TEST MP4" if test_mode else "LIVE RTMP")

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        start_clock = time.monotonic()
        real_time = not test_mode

        try:
            # 1) Intro Slide (15s)
            intro_bytes = intro_img.tobytes()
            for _ in range(INTRO_SECONDS * FPS):
                proc.stdin.write(intro_bytes)
                frame_counter += 1
                pace_frame(frame_counter, start_clock, real_time)

            # 2) Questions Loop
            total_cd_frames = COUNTDOWN_SECONDS * FPS
            for idx, q_data in enumerate(questions, start=1):
                q_id = str(q_data.get("id", f"Q-{idx}"))
                correct_ans = str(q_data.get("answer", "")).strip().upper()
                logger.info("Streaming Question %d/%d (%s)", idx, total_q, q_id)

                if not test_mode:
                    leaderboard.register_shown_question(idx, correct_ans)

                top_10 = leaderboard.get_top_10()
                base_cd_img = renderer.render_question_base(
                    q_index=idx,
                    total_questions=total_q,
                    question_data=q_data,
                    leaderboard=top_10,
                    revealed=False,
                )

                # 15-second countdown
                for f in range(total_cd_frames):
                    remaining_ratio = 1.0 - (f / max(1, total_cd_frames - 1))
                    remaining_secs = max(0, COUNTDOWN_SECONDS - (f // FPS))
                    frame_img = renderer.overlay_countdown(
                        base_cd_img,
                        remaining_ratio=remaining_ratio,
                        remaining_secs=remaining_secs,
                        revealed=False,
                    )
                    proc.stdin.write(frame_img.tobytes())
                    frame_counter += 1
                    pace_frame(frame_counter, start_clock, real_time)

                # Log live chat score totals (questions remain open for late/catch-up answers)
                if not test_mode:
                    u_cnt, c_cnt = leaderboard.get_stats()
                    logger.info("Live leaderboard — %d student(s), %d total correct answer(s).", u_cnt, c_cnt)

                # 8-second answer reveal
                updated_top_10 = leaderboard.get_top_10()
                base_rev_img = renderer.render_question_base(
                    q_index=idx,
                    total_questions=total_q,
                    question_data=q_data,
                    leaderboard=updated_top_10,
                    revealed=True,
                )
                rev_img = renderer.overlay_countdown(
                    base_rev_img,
                    remaining_ratio=1.0,
                    remaining_secs=0,
                    revealed=True,
                )
                rev_bytes = rev_img.tobytes()
                for _ in range(REVEAL_SECONDS * FPS):
                    proc.stdin.write(rev_bytes)
                    frame_counter += 1
                    pace_frame(frame_counter, start_clock, real_time)

                newly_used_ids.append(q_id)

            # 3) Outro Slide (15s)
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
        out_path = BASE_DIR / "test_preview.mp4"
        logger.info("[TEST MODE] Completed! 9:16 preview saved to: %s", out_path)
    else:
        save_used_questions(existing_used_ids, newly_used_ids)
        logger.info("Live stream finished successfully!")

    return 0


if __name__ == "__main__":
    sys.exit(main())
