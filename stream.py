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
COUNTDOWN_SECONDS = 12
REVEAL_SECONDS = 5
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
    r"^\s*(?:q(?:uestion)?\s*|#\s*)?(\d{1,4})\s*[\)\.\:\-\s]+(?:option\s*)?([a-dA-D])\s*[\)\.\:\-]?\s*$",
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
    """Background daemon thread polling YouTube Live Chat via pytchat with reconnection."""

    def __init__(self, video_id: str, leaderboard: LeaderboardManager, stop_event: threading.Event) -> None:
        super().__init__(daemon=True)
        self.video_id = video_id
        self.leaderboard = leaderboard
        self.stop_event = stop_event

    def run(self) -> None:
        try:
            import pytchat
        except ImportError:
            logger.error("pytchat is not installed; live chat leaderboard disabled.")
            return

        backoff = 3
        while not self.stop_event.is_set():
            chat = None
            try:
                logger.info("Connecting pytchat to YouTube video ID: %s", self.video_id)
                chat = pytchat.create(video_id=self.video_id)
                logger.info("pytchat connected! Listening for QNo+Answer comments (e.g. 1 A)...")
                backoff = 3
                while chat.is_alive() and not self.stop_event.is_set():
                    for item in chat.get().sync_items():
                        author_id = getattr(item.author, "channelId", None) or getattr(item.author, "name", "unknown")
                        author_name = getattr(item.author, "name", "Student")
                        message = getattr(item, "message", "")
                        self.leaderboard.record_comment(author_id, author_name, message)
                    self.stop_event.wait(0.35)
                if not self.stop_event.is_set():
                    logger.warning("pytchat stream ended; reconnecting in %ds...", backoff)
            except Exception as exc:
                logger.warning("pytchat error (%s); retrying in %ds...", exc, backoff)
            finally:
                if chat is not None:
                    try:
                        chat.terminate()
                    except Exception:
                        pass
            if not self.stop_event.is_set():
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 30)


# ---------------------------------------------------------------------------
# Vertical 9:16 Slide & Frame Renderer (720x1280, Pillow)
# ---------------------------------------------------------------------------
class FrameRenderer:
    """Renders mobile-first 9:16 THAMIZHAN RAJ ACADEMY frames."""

    def __init__(self) -> None:
        self.tamil_font_path = resolve_tamil_font_path()
        self.latin_font_path = resolve_latin_font_path()
        logger.info(
            "Fonts | Tamil: %s | Latin: %s | RAQM: %s",
            self.tamil_font_path or "default",
            self.latin_font_path or "default",
            HAS_RAQM,
        )

        self.font_brand = load_font(self.latin_font_path, 28)
        self.font_handle = load_font(self.latin_font_path, 16)
        self.font_badge = load_font(self.latin_font_path, 19)
        self.font_timer = load_font(self.latin_font_path, 30)
        self.font_lb_title = load_font(self.latin_font_path, 20)
        self.font_lb_rank = load_font(self.latin_font_path, 16)
        self.font_lb_score = load_font(self.latin_font_path, 18)
        self.font_opt_key = load_font(self.latin_font_path, 24)

    def load_or_generate_slide(self, path: Path, is_intro: bool) -> Image.Image:
        """Load 9:16 intro/outro PNG slide if present, else generate dark maroon slide."""
        if path.exists():
            try:
                img = Image.open(path).convert("RGB")
                if img.size != (WIDTH, HEIGHT):
                    img = img.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
                logger.info("Loaded slide image: %s", path.name)
                return img
            except Exception as exc:
                logger.warning("Failed to load slide %s (%s). Generating fallback slide.", path, exc)

        logger.info("Generating fallback 9:16 %s slide.", "intro" if is_intro else "outro")
        img = Image.new("RGB", (WIDTH, HEIGHT), COLOR_BG)
        draw = ImageDraw.Draw(img)

        draw.rectangle([0, 0, WIDTH, 16], fill=COLOR_YELLOW)
        draw.rectangle([0, HEIGHT - 16, WIDTH, HEIGHT], fill=COLOR_YELLOW)
        draw.rounded_rectangle([42, 160, WIDTH - 42, HEIGHT - 160], radius=28, fill=COLOR_NAVY, outline=COLOR_YELLOW, width=4)

        brand_f = load_font(self.latin_font_path, 40)
        sub_f = load_font(self.latin_font_path, 36)
        meta_f = load_font(self.latin_font_path, 24)
        small_f = load_font(self.latin_font_path, 21)

        self._draw_centered_text(draw, "THAMIZHAN RAJ", 310, brand_f, COLOR_YELLOW)
        self._draw_centered_text(draw, "ACADEMY", 362, brand_f, COLOR_YELLOW)
        self._draw_centered_text(draw, BRAND_HANDLE, 424, meta_f, COLOR_MUTED)
        draw.line([WIDTH // 2 - 160, 482, WIDTH // 2 + 160, 482], fill=COLOR_YELLOW, width=3)

        if is_intro:
            self._draw_centered_text(draw, "TNPSC LIVE", 535, sub_f, COLOR_WHITE)
            self._draw_centered_text(draw, "MODEL TEST", 585, sub_f, COLOR_WHITE)
            self._draw_centered_text(draw, "Comment A / B / C / D in Live Chat!", 685, meta_f, COLOR_YELLOW)
            self._draw_centered_text(draw, "12s Timer  |  5s Answer Reveal", 755, small_f, COLOR_MUTED)
            self._draw_centered_text(draw, "Real-Time Top 10 Leaderboard", 792, small_f, COLOR_MUTED)
        else:
            self._draw_centered_text(draw, "LIVE TEST", 535, sub_f, COLOR_WHITE)
            self._draw_centered_text(draw, "COMPLETED!", 585, sub_f, COLOR_WHITE)
            self._draw_centered_text(draw, "Thank you for participating!", 690, meta_f, COLOR_YELLOW)
            self._draw_centered_text(draw, "Subscribe & Turn on Bell", 760, small_f, COLOR_MUTED)
            self._draw_centered_text(draw, BRAND_HANDLE, 796, small_f, COLOR_MUTED)

        return img

    @staticmethod
    def _draw_centered_text(
        draw: ImageDraw.ImageDraw,
        text: str,
        y: int,
        font: ImageFont.ImageFont,
        fill: Tuple[int, int, int],
    ) -> None:
        tw = int(draw.textlength(text, font=font))
        draw.text(((WIDTH - tw) // 2, y), text, font=font, fill=fill)

    @staticmethod
    def _draw_checkmark(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color: Tuple[int, int, int]) -> None:
        """Draw a crisp vector checkmark without relying on font glyph support."""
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
        """Render vertical 9:16 question + stacked A/B/C/D options + 2x5 Top 10 leaderboard."""
        img = Image.new("RGB", (WIDTH, HEIGHT), COLOR_BG)
        draw = ImageDraw.Draw(img)

        # ---- Top Header Brand Band ----
        draw.rectangle([0, 0, WIDTH, 118], fill=COLOR_BG_DARK)
        draw.rectangle([0, 115, WIDTH, 119], fill=COLOR_YELLOW)
        self._draw_centered_text(draw, BRAND_NAME, 12, self.font_brand, COLOR_YELLOW)
        self._draw_centered_text(draw, f"{BRAND_HANDLE}  |  TNPSC LIVE TEST", 44, self.font_handle, COLOR_MUTED)

        # Row 2 inside header: Q counter | Subject | Timer slot (timer drawn per frame)
        draw.rounded_rectangle([20, 68, 178, 106], radius=9, fill=COLOR_NAVY, outline=COLOR_YELLOW, width=2)
        q_label = f"Q {q_index}/{total_questions}"
        qw = int(draw.textlength(q_label, font=self.font_badge))
        draw.text((20 + (158 - qw) // 2, 75), q_label, font=self.font_badge, fill=COLOR_YELLOW)

        subject = clean_display_text(question_data.get("subject", "TNPSC GK"))
        draw.rounded_rectangle([190, 68, 560, 106], radius=9, fill=COLOR_NAVY, outline=COLOR_NAVY_BORDER, width=2)
        st_f, sl_f, s_lines, _ = fit_mixed_text(
            draw, subject, self.tamil_font_path, self.latin_font_path, 350, 28, 19, 14
        )
        subj_text = s_lines[0] if s_lines else subject
        sw = measure_mixed_text(draw, subj_text, st_f, sl_f)
        draw_mixed_text(draw, (190 + (370 - sw) // 2, 74), subj_text, st_f, sl_f, COLOR_WHITE)

        # ---- Question Card ----
        pad = 20
        content_w = WIDTH - pad * 2
        q_top, q_bot = 136, 372
        draw.rounded_rectangle([pad, q_top, WIDTH - pad, q_bot], radius=16, fill=COLOR_NAVY, outline=COLOR_NAVY_BORDER, width=2)

        q_text = clean_display_text(question_data.get("question", ""))
        qt_f, ql_f, q_lines, q_line_h = fit_mixed_text(
            draw,
            q_text,
            self.tamil_font_path,
            self.latin_font_path,
            max_width=content_w - 44,
            max_height=(q_bot - q_top) - 34,
            start_size=28,
            min_size=18,
            line_spacing=1.35,
        )
        total_qh = len(q_lines) * q_line_h
        qy = q_top + ((q_bot - q_top) - total_qh) // 2
        for line in q_lines:
            draw_mixed_text(draw, (pad + 22, qy), line, qt_f, ql_f, COLOR_WHITE)
            qy += q_line_h

        # ---- 4 Stacked Option Cards (Mobile-Friendly) ----
        options = normalize_options(question_data.get("options", {}))
        correct_key = str(question_data.get("answer", "")).strip().upper()
        opt_keys = ["A", "B", "C", "D"]
        opt_h = 84
        opt_gap = 12
        opt_y = 390

        for key in opt_keys:
            opt_text = str(options.get(key, "")).strip()
            is_correct = revealed and key == correct_key
            if is_correct:
                fill = COLOR_GREEN_DARK
                outline = COLOR_YELLOW
                border_w = 4
                badge_bg = COLOR_YELLOW
                badge_fg = COLOR_BG_DARK
                text_color = COLOR_WHITE
            else:
                fill = COLOR_NAVY_CARD
                outline = COLOR_NAVY_BORDER
                border_w = 2
                badge_bg = COLOR_YELLOW if not revealed else (55, 72, 98)
                badge_fg = COLOR_BG_DARK if not revealed else COLOR_MUTED
                text_color = COLOR_WHITE if not revealed else COLOR_MUTED

            draw.rounded_rectangle([pad, opt_y, WIDTH - pad, opt_y + opt_h], radius=14, fill=fill, outline=outline, width=border_w)

            # Key badge
            draw.rounded_rectangle([pad + 14, opt_y + 15, pad + 68, opt_y + 69], radius=11, fill=badge_bg)
            kw = int(draw.textlength(key, font=self.font_opt_key))
            draw.text((pad + 14 + (54 - kw) // 2, opt_y + 27), key, font=self.font_opt_key, fill=badge_fg)

            # Option text
            ot_f, ol_f, o_lines, o_line_h = fit_mixed_text(
                draw,
                opt_text,
                self.tamil_font_path,
                self.latin_font_path,
                max_width=content_w - 98,
                max_height=opt_h - 18,
                start_size=24,
                min_size=16,
                line_spacing=1.28,
            )
            total_oh = len(o_lines) * o_line_h
            oty = opt_y + (opt_h - total_oh) // 2
            for line in o_lines:
                draw_mixed_text(draw, (pad + 84, oty), line, ot_f, ol_f, text_color)
                oty += o_line_h

            opt_y += opt_h + opt_gap

        # ---- Answer / Live Chat Hint Bar ----
        info_y = 776
        info_h = 52
        if revealed:
            source = clean_display_text(question_data.get("source", ""))
            answer_banner = f"Answer: ({correct_key})  |  {source}" if source else f"Answer: ({correct_key})"
            draw.rounded_rectangle([pad, info_y, WIDTH - pad, info_y + info_h], radius=10, fill=COLOR_GREEN, outline=COLOR_YELLOW, width=2)
            self._draw_checkmark(draw, pad + 24, info_y + info_h // 2, 18, COLOR_YELLOW)
            sf_t, sf_l, slines, _ = fit_mixed_text(
                draw, answer_banner, self.tamil_font_path, self.latin_font_path, content_w - 58, info_h - 12, 18, 13
            )
            draw_mixed_text(draw, (pad + 44, info_y + 15), slines[0], sf_t, sf_l, COLOR_WHITE)
        else:
            draw.rounded_rectangle([pad, info_y, WIDTH - pad, info_y + info_h], radius=10, fill=COLOR_BG_DARK, outline=COLOR_YELLOW_DIM, width=1)
            hint = "Comment: QNo + Answer  (e.g. 1 A  |  12 C)"
            hf_t, hf_l, hlines, _ = fit_mixed_text(
                draw, hint, self.tamil_font_path, self.latin_font_path, content_w - 28, info_h - 12, 19, 14
            )
            hw = measure_mixed_text(draw, hlines[0], hf_t, hf_l)
            draw_mixed_text(draw, (pad + (content_w - hw) // 2, info_y + 14), hlines[0], hf_t, hf_l, COLOR_YELLOW)

        # ---- Compact 2x5 Top 10 Student Leaderboard ----
        lb_x, lb_y, lb_w, lb_h = pad, 848, content_w, 344
        draw.rounded_rectangle([lb_x, lb_y, lb_x + lb_w, lb_y + lb_h], radius=16, fill=COLOR_NAVY, outline=COLOR_YELLOW, width=2)

        draw.rounded_rectangle([lb_x, lb_y, lb_x + lb_w, lb_y + 46], radius=14, fill=COLOR_YELLOW)
        draw.rectangle([lb_x, lb_y + 28, lb_x + lb_w, lb_y + 46], fill=COLOR_YELLOW)
        lb_title = "TOP 10 LEADERBOARD"
        tw = int(draw.textlength(lb_title, font=self.font_lb_title))
        draw.text((lb_x + (lb_w - tw) // 2, lb_y + 11), lb_title, font=self.font_lb_title, fill=COLOR_BG_DARK)

        col_gap = 10
        col_w = (lb_w - 24 - col_gap) // 2
        row_h = 54
        row_start_y = lb_y + 56

        for idx in range(10):
            rank = idx + 1
            col = 0 if idx < 5 else 1
            row = idx if idx < 5 else idx - 5
            rx = lb_x + 12 + col * (col_w + col_gap)
            ry = row_start_y + row * row_h

            row_bg = (22, 48, 88) if row % 2 == 0 else (16, 37, 70)
            if rank == 1:
                row_bg = (74, 52, 16)
            draw.rounded_rectangle([rx, ry, rx + col_w, ry + row_h - 6], radius=8, fill=row_bg)

            if rank <= len(leaderboard):
                name, score = leaderboard[rank - 1]
                rank_color = COLOR_YELLOW if rank <= 3 else COLOR_MUTED
                draw.text((rx + 10, ry + 14), f"{rank:>2}.", font=self.font_lb_rank, fill=rank_color)

                nt_f, nl_f, n_lines, _ = fit_mixed_text(
                    draw, name, self.tamil_font_path, self.latin_font_path, col_w - 92, 28, 17, 13
                )
                draw_mixed_text(draw, (rx + 42, ry + 13), n_lines[0], nt_f, nl_f, COLOR_WHITE)

                sc_text = f"{score}"
                sw = int(draw.textlength(sc_text, font=self.font_lb_score))
                draw.text((rx + col_w - 14 - sw, ry + 13), sc_text, font=self.font_lb_score, fill=COLOR_YELLOW)
            else:
                draw.text((rx + 10, ry + 14), f"{rank:>2}.", font=self.font_lb_rank, fill=(100, 120, 150))
                draw.text((rx + 42, ry + 14), "-", font=self.font_lb_rank, fill=(100, 120, 150))
                draw.text((rx + col_w - 26, ry + 13), "0", font=self.font_lb_score, fill=(100, 120, 150))

        # ---- Footer Progress Bar Track ----
        draw.rectangle([0, 1210, WIDTH, HEIGHT], fill=COLOR_BG_DARK)
        draw.rounded_rectangle([20, 1228, WIDTH - 20, 1258], radius=15, fill=COLOR_BAR_BG, outline=COLOR_NAVY_BORDER, width=1)
        return img

    def overlay_countdown(
        self,
        base_img: Image.Image,
        remaining_ratio: float,
        remaining_secs: int,
        revealed: bool = False,
    ) -> Image.Image:
        """Fast overlay updating only the shrinking bottom progress bar and timer pill."""
        frame = base_img.copy()
        draw = ImageDraw.Draw(frame)

        # Header-right timer badge
        if revealed:
            pill_fill = COLOR_GREEN
            pill_text = "ANS"
            text_color = COLOR_WHITE
        else:
            pill_fill = COLOR_RED if remaining_secs <= 3 else COLOR_YELLOW
            pill_text = f"{max(0, remaining_secs):02d}s"
            text_color = COLOR_WHITE if remaining_secs <= 3 else COLOR_BG_DARK

        draw.rounded_rectangle([572, 65, 700, 108], radius=10, fill=pill_fill)
        pw = int(draw.textlength(pill_text, font=self.font_timer))
        draw.text((572 + (128 - pw) // 2, 70), pill_text, font=self.font_timer, fill=text_color)

        # Bottom shrinking progress bar
        track_x1, track_y1, track_x2, track_y2 = 22, 1230, WIDTH - 22, 1256
        max_bar_w = track_x2 - track_x1
        draw.rounded_rectangle([track_x1, track_y1, track_x2, track_y2], radius=13, fill=COLOR_BAR_BG)

        ratio = max(0.0, min(1.0, remaining_ratio))
        bar_w = int(max_bar_w * ratio)
        if revealed:
            bar_color = COLOR_GREEN
            bar_w = max_bar_w
        elif remaining_secs <= 3:
            bar_color = COLOR_RED
        else:
            bar_color = COLOR_YELLOW

        if bar_w > 6:
            draw.rounded_rectangle([track_x1, track_y1, track_x1 + bar_w, track_y2], radius=13, fill=bar_color)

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
def build_ffmpeg_command(audio_wav_path: Path, test_mode: bool, stream_key: str) -> List[str]:
    """Construct FFmpeg command optimized for 2-core GitHub Actions runners."""
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel", "warning",
        "-thread_queue_size", "64",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{WIDTH}x{HEIGHT}",
        "-r", str(FPS),
        "-i", "pipe:0",
        "-i", str(audio_wav_path),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "stillimage",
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
        cmd += ["-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k", "-f", "flv", rtmp_url]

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
        "--limit",
        type=int,
        default=DEFAULT_QUESTION_LIMIT,
        help=f"Maximum number of fresh MCQs to stream in live mode (default: {DEFAULT_QUESTION_LIMIT}).",
    )
    args = parser.parse_args()
    test_mode = bool(args.test)

    stream_key = os.environ.get("YOUTUBE_STREAM_KEY", "").strip()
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

    renderer = FrameRenderer()
    intro_img = renderer.load_or_generate_slide(SLIDE_INTRO_PATH, is_intro=True)
    outro_img = renderer.load_or_generate_slide(SLIDE_OUTRO_PATH, is_intro=False)

    newly_used_ids: List[str] = []
    frame_counter = 0

    with tempfile.TemporaryDirectory(prefix="tnpsc_live_") as tmpdir:
        audio_wav = Path(tmpdir) / "session_audio.wav"
        build_session_audio_wav(audio_wav, num_questions=total_q)

        cmd = build_ffmpeg_command(audio_wav_path=audio_wav, test_mode=test_mode, stream_key=stream_key)
        logger.info("Starting FFmpeg 9:16 (%dx%d, %s mode)...", WIDTH, HEIGHT, "TEST MP4" if test_mode else "LIVE RTMP")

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

                # 12-second countdown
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

                # 5-second answer reveal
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