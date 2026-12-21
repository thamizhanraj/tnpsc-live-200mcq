#!/usr/bin/env python3
"""
THAMIZHAN RAJ ACADEMY (@thamizhanraj) - TNPSC Live 200 MCQ streamer.

Renders 1280x720 @ 24 fps frames with Pillow, pipes them (plus 48 kHz stereo audio)
into FFmpeg, and either streams to YouTube over RTMP or writes test_preview.mp4.

    python stream.py --test     # 3 questions -> test_preview.mp4, dummy leaderboard
    python stream.py            # 200 fresh questions -> YouTube Live (needs secrets)

Environment (normal mode):
    YOUTUBE_STREAM_KEY   required, RTMP stream key
    YOUTUBE_VIDEO_ID     optional, live video id used by pytchat (chat is skipped if unset)
    CHAT_GRACE_SECONDS   optional, extra seconds after the countdown in which a chat
                         comment still counts (viewer latency allowance, default 4)
"""

import argparse
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import wave
from collections import namedtuple
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, features

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent
FONT_PATH = BASE_DIR / "assets" / "fonts" / "NotoSansTamil-Bold.ttf"
TICK_PATH = BASE_DIR / "assets" / "sounds" / "tick_tock.wav"
CHIME_PATH = BASE_DIR / "assets" / "sounds" / "chime.wav"
INTRO_PATH = BASE_DIR / "assets" / "slides" / "intro_15s.png"
OUTRO_PATH = BASE_DIR / "assets" / "slides" / "outro_15s.png"
MASTER_PATH = BASE_DIR / "questions" / "master_questions.json"
USED_PATH = BASE_DIR / "used_questions.json"
TEST_OUTPUT = BASE_DIR / "test_preview.mp4"

RTMP_BASE = "rtmp://a.rtmp.youtube.com/live2"

W, H, FPS = 1280, 720, 24
AUDIO_RATE = 48000
SAMPLES_PER_FRAME = AUDIO_RATE // FPS  # 2000 - exact at 24 fps

INTRO_SECONDS = 15
OUTRO_SECONDS = 15
COUNTDOWN_SECONDS = 12
REVEAL_SECONDS = 5
QUESTION_COUNT = 200
TEST_QUESTION_COUNT = 3
CHAT_GRACE_SECONDS = float(os.environ.get("CHAT_GRACE_SECONDS", "4"))  # must stay < REVEAL_SECONDS
BASE_POINTS = 10
MAX_SPEED_BONUS = 10

BRAND = "THAMIZHAN RAJ ACADEMY"
HANDLE = "@thamizhanraj"

# Palette
MAROON = (38, 13, 25)          # #260D19
NAVY = (16, 36, 84)
NAVY_LIGHT = (28, 62, 132)
NAVY_DARK = (14, 24, 52)
YELLOW = (255, 214, 10)
WHITE = (255, 255, 255)
GREEN = (28, 165, 78)
RED = (226, 58, 58)
GREY = (160, 152, 166)

# Layout
HEADER_H = 70
LEFT_X0, LEFT_X1 = 24, 868
CHIP_Y0, CHIP_Y1 = 82, 118
Q_BOX = (LEFT_X0, 126, LEFT_X1, 306)
OPT_Y0, OPT_H, OPT_GAP = 318, 72, 8
LB_BOX = (892, 82, 1256, 630)
LB_ROW_Y0, LB_ROW_H = 136, 46
BAR_X0, BAR_X1, BAR_Y0, BAR_Y1 = 24, 1160, 650, 702
TIMER_BOX = (1176, 650, 1256, 702)

LETTERS = ["A", "B", "C", "D"]
ANSWER_RE = re.compile(r"^\s*[\(\[]?\s*([ABCDabcd])\s*[\)\].:!]*\s*$")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# Fonts & text helpers
# --------------------------------------------------------------------------- #
class FontCache:
    """Loads NotoSansTamil-Bold at any size, with the RAQM engine for correct Tamil shaping."""

    def __init__(self):
        self.cache = {}
        self.path = self._find_font()
        self.engine = ImageFont.Layout.BASIC
        if features.check("raqm"):
            self.engine = ImageFont.Layout.RAQM
        elif self.path:
            log("WARNING: Pillow has no RAQM support - Tamil vowel signs may render incorrectly. "
                "Install libraqm0 + libfribidi0 (apt) and a recent Pillow wheel.")

    @staticmethod
    def _find_font():
        candidates = [
            FONT_PATH,
            Path("/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansTamilUI-Bold.ttf"),
            Path("/usr/share/fonts/truetype/lohit-tamil/Lohit-Tamil.ttf"),
        ]
        for c in candidates:
            if c.exists():
                if c != FONT_PATH:
                    log(f"Using fallback font {c}")
                return c
        log(f"WARNING: {FONT_PATH} not found - Tamil text will NOT render correctly. "
            "See assets/fonts/README.md.")
        return None

    def get(self, size):
        size = int(size)
        if size not in self.cache:
            if self.path:
                self.cache[size] = ImageFont.truetype(str(self.path), size, layout_engine=self.engine)
            else:
                self.cache[size] = ImageFont.load_default(size)
        return self.cache[size]


def _split_graphemes(word):
    """Split into rough grapheme clusters (base char + combining marks) for emergency breaking."""
    clusters = []
    for ch in word:
        if clusters and (unicodedata.category(ch).startswith("M") or ch in "\u200c\u200d"):
            clusters[-1] += ch
        else:
            clusters.append(ch)
    return clusters


def wrap_text(text, font, max_w):
    """Greedy word-wrap measured in pixels. Over-long words are broken by grapheme cluster."""
    lines, current = [], ""
    for word in text.split():
        trial = word if not current else current + " " + word
        if font.getlength(trial) <= max_w:
            current = trial
            continue
        if current:
            lines.append(current)
            current = ""
        if font.getlength(word) <= max_w:
            current = word
            continue
        piece = ""
        for cluster in _split_graphemes(word):
            if piece and font.getlength(piece + cluster) > max_w:
                lines.append(piece)
                piece = cluster
            else:
                piece += cluster
        current = piece
    if current:
        lines.append(current)
    return lines or [""]


def ellipsize(text, font, max_w):
    if font.getlength(text) <= max_w:
        return text
    clusters = _split_graphemes(text)
    while clusters and font.getlength("".join(clusters) + "...") > max_w:
        clusters.pop()
    return "".join(clusters) + "..."


def fit_text(fonts, text, max_w, max_h, start, minimum, line_factor=1.4):
    """Largest font size whose wrapped text fits inside max_w x max_h."""
    for size in range(start, minimum - 1, -2):
        font = fonts.get(size)
        lines = wrap_text(text, font, max_w)
        lh = int(size * line_factor)
        if len(lines) * lh <= max_h:
            return font, lines, lh
    font = fonts.get(minimum)
    lh = int(minimum * line_factor)
    lines = wrap_text(text, font, max_w)
    max_lines = max(1, max_h // lh)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = ellipsize(lines[-1] + " ...", font, max_w)
    return font, lines, lh


def draw_block(draw, lines, font, lh, x, box_top, box_h, fill, center_x=None):
    """Draw wrapped lines vertically centred inside a box (left-aligned or centred)."""
    total = len(lines) * lh
    y = box_top + (box_h - total) / 2
    for i, line in enumerate(lines):
        cy = y + (i + 0.5) * lh
        if center_x is not None:
            draw.text((center_x, cy), line, font=font, fill=fill, anchor="mm")
        else:
            draw.text((x, cy), line, font=font, fill=fill, anchor="lm")


def clean_name(name):
    """Strip emoji / unsupported scripts so leaderboard names never show tofu boxes."""
    out = []
    for ch in str(name or ""):
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if cp >= 0x1F000 or cat in ("So", "Cs", "Cn", "Cc"):
            continue
        if cat == "Cf" and ch not in "\u200c\u200d":
            continue
        if cp < 0x250 or 0x0B80 <= cp <= 0x0BFF or 0x2000 <= cp <= 0x206F:
            out.append(ch)
    cleaned = " ".join("".join(out).split())
    return cleaned or "Viewer"


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
class Renderer:
    def __init__(self):
        self.fonts = FontCache()
        self.bg = self._make_background()

    # -- static background: header, leaderboard frame, progress track -------- #
    def _make_background(self):
        img = Image.new("RGB", (W, H), MAROON)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, W, HEADER_H), fill=NAVY)
        d.rectangle((0, HEADER_H, W, HEADER_H + 4), fill=YELLOW)
        d.text((30, HEADER_H // 2), BRAND, font=self.fonts.get(38), fill=YELLOW, anchor="lm")

        # LIVE pill + handle on the right of the header
        handle_font = self.fonts.get(26)
        hw = handle_font.getlength(HANDLE)
        d.text((W - 24, HEADER_H // 2), HANDLE, font=handle_font, fill=WHITE, anchor="rm")
        px1 = W - 24 - hw - 24
        px0 = px1 - 96
        d.rounded_rectangle((px0, 20, px1, 50), 15, fill=RED)
        d.ellipse((px0 + 12, 29, px0 + 24, 41), fill=WHITE)
        d.text((px0 + 32, 35), "LIVE", font=self.fonts.get(20), fill=WHITE, anchor="lm")

        # Leaderboard panel frame + title
        d.rounded_rectangle(LB_BOX, 18, fill=NAVY, outline=YELLOW, width=3)
        d.text(((LB_BOX[0] + LB_BOX[2]) // 2, 108), "TOP 10 LEADERBOARD",
               font=self.fonts.get(26), fill=YELLOW, anchor="mm")

        # Progress bar track
        d.rounded_rectangle((BAR_X0, BAR_Y0, BAR_X1, BAR_Y1), 14, fill=NAVY_DARK, outline=NAVY_LIGHT, width=3)
        return img

    # -- per-question layer (question + options), cached per phase ----------- #
    def question_layer(self, q, idx, total, reveal):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        fonts = self.fonts

        # Subject chip + counter
        chip_font = fonts.get(24)
        subject = ellipsize(q["subject"], chip_font, 520)
        cw = chip_font.getlength(subject) + 36
        d.rounded_rectangle((LEFT_X0, CHIP_Y0, LEFT_X0 + cw, CHIP_Y1), 18, fill=YELLOW)
        d.text((LEFT_X0 + 18, (CHIP_Y0 + CHIP_Y1) / 2), subject, font=chip_font, fill=MAROON, anchor="lm")
        d.text((LEFT_X1, (CHIP_Y0 + CHIP_Y1) / 2), f"Q {idx} / {total}",
               font=fonts.get(26), fill=WHITE, anchor="rm")

        # Question panel
        d.rounded_rectangle(Q_BOX, 20, fill=NAVY, outline=NAVY_LIGHT, width=3)
        pad = 24
        font, lines, lh = fit_text(fonts, q["question"], (Q_BOX[2] - Q_BOX[0]) - 2 * pad,
                                   (Q_BOX[3] - Q_BOX[1]) - 20, 42, 22)
        draw_block(d, lines, font, lh, Q_BOX[0] + pad, Q_BOX[1], Q_BOX[3] - Q_BOX[1], WHITE)

        # Options
        correct = q["answer"]
        for i, letter in enumerate(LETTERS):
            y0 = OPT_Y0 + i * (OPT_H + OPT_GAP)
            y1 = y0 + OPT_H
            is_correct = reveal and letter == correct
            dimmed = reveal and not is_correct
            fill = GREEN if is_correct else (NAVY_DARK if dimmed else NAVY_LIGHT)
            outline = YELLOW if is_correct else (NAVY if dimmed else WHITE)
            d.rounded_rectangle((LEFT_X0, y0, LEFT_X1, y1), 16, fill=fill, outline=outline,
                                width=5 if is_correct else 2)
            # letter badge
            bx, by = LEFT_X0 + 14, y0 + 10
            d.ellipse((bx, by, bx + 52, by + 52), fill=YELLOW if not dimmed else GREY)
            d.text((bx + 26, by + 26), letter, font=fonts.get(32), fill=MAROON, anchor="mm")
            # option text
            tx = LEFT_X0 + 82
            font, lines, lh = fit_text(fonts, q["options"][i], LEFT_X1 - tx - 16, OPT_H - 8, 32, 20, 1.3)
            draw_block(d, lines, font, lh, tx, y0, OPT_H, GREY if dimmed else WHITE)
        return img

    # -- per-second composition: leaderboard + timer/bar-state --------------- #
    def compose_base(self, layer, rows, secs_left=None, reveal_letter=None, reveal_text=None):
        img = layer.copy()
        d = ImageDraw.Draw(img)
        fonts = self.fonts

        x0, x1 = LB_BOX[0] + 14, LB_BOX[2] - 14
        name_font = fonts.get(24)
        score_font = fonts.get(24)
        for i in range(10):
            y0 = LB_ROW_Y0 + i * LB_ROW_H
            y1 = y0 + LB_ROW_H - 5
            cy = (y0 + y1) / 2
            d.rounded_rectangle((x0, y0, x1, y1), 10, fill=NAVY_LIGHT if i % 2 == 0 else NAVY_DARK)
            medal = [(255, 200, 0), (200, 205, 215), (205, 127, 50)]
            badge = medal[i] if i < 3 else (90, 100, 140)
            d.ellipse((x0 + 6, cy - 16, x0 + 38, cy + 16), fill=badge)
            d.text((x0 + 22, cy), str(i + 1), font=fonts.get(22),
                   fill=MAROON if i < 3 else WHITE, anchor="mm")
            if i < len(rows):
                name, score = rows[i]
                sw = score_font.getlength(str(score))
                d.text((x1 - 12, cy), str(score), font=score_font, fill=YELLOW, anchor="rm")
                name = ellipsize(name, name_font, (x1 - 12 - sw) - (x0 + 52) - 10)
                d.text((x0 + 50, cy), name, font=name_font, fill=WHITE, anchor="lm")
            else:
                d.text((x0 + 50, cy), "- - -", font=name_font, fill=GREY, anchor="lm")

        hint_font, hint_lines, _ = fit_text(fonts, "A / B / C / D என கமெண்ட் செய்யுங்கள்",
                                            LB_BOX[2] - LB_BOX[0] - 24, 24, 20, 14, 1.2)
        d.text(((LB_BOX[0] + LB_BOX[2]) / 2, 614), hint_lines[0], font=hint_font, fill=WHITE, anchor="mm")

        if reveal_letter:
            # Answer-reveal state: full green bar with correct answer text
            d.rounded_rectangle((BAR_X0 + 4, BAR_Y0 + 4, BAR_X1 - 4, BAR_Y1 - 4), 11, fill=GREEN)
            label = f"சரியான விடை: {reveal_letter}) {reveal_text}"
            font, lines, _ = fit_text(fonts, label, BAR_X1 - BAR_X0 - 40, BAR_Y1 - BAR_Y0 - 10, 28, 16, 1.2)
            d.text(((BAR_X0 + BAR_X1) / 2, (BAR_Y0 + BAR_Y1) / 2), lines[0], font=font, fill=WHITE, anchor="mm")
            d.rounded_rectangle(TIMER_BOX, 14, fill=YELLOW)
            d.text(((TIMER_BOX[0] + TIMER_BOX[2]) / 2, (TIMER_BOX[1] + TIMER_BOX[3]) / 2), reveal_letter,
                   font=fonts.get(40), fill=MAROON, anchor="mm")
        else:
            urgent = secs_left is not None and secs_left <= 3
            d.rounded_rectangle(TIMER_BOX, 14, fill=RED if urgent else YELLOW)
            d.text(((TIMER_BOX[0] + TIMER_BOX[2]) / 2, (TIMER_BOX[1] + TIMER_BOX[3]) / 2), str(secs_left),
                   font=fonts.get(40), fill=WHITE if urgent else MAROON, anchor="mm")
        return img

    @staticmethod
    def bar_frame(base, frac):
        """Draw the shrinking progress bar fill onto a copy of the base image."""
        img = base.copy()
        inner = BAR_X1 - BAR_X0 - 8
        w = int(inner * max(0.0, min(1.0, frac)))
        if w > 0:
            d = ImageDraw.Draw(img)
            colour = YELLOW if frac > 0.25 else RED
            box = (BAR_X0 + 4, BAR_Y0 + 4, BAR_X0 + 4 + w, BAR_Y1 - 4)
            if w >= 24:
                d.rounded_rectangle(box, 11, fill=colour)
            else:
                d.rectangle(box, fill=colour)
        return img

    # -- intro / outro slides ------------------------------------------------ #
    def load_slide(self, path, kind):
        if path.exists():
            try:
                img = Image.open(path).convert("RGB")
                return ImageOps.fit(img, (W, H), Image.LANCZOS)
            except Exception as exc:  # noqa: BLE001
                log(f"WARNING: could not read {path.name} ({exc}); using generated slide")
        else:
            log(f"{path.name} missing - using generated {kind} slide")
        return self._generated_slide(kind)

    def _generated_slide(self, kind):
        img = Image.new("RGB", (W, H), MAROON)
        d = ImageDraw.Draw(img)
        d.rectangle((0, 250, W, 470), fill=NAVY)
        d.rectangle((0, 250, W, 256), fill=YELLOW)
        d.rectangle((0, 464, W, 470), fill=YELLOW)
        d.text((W / 2, 335), BRAND, font=self.fonts.get(78), fill=YELLOW, anchor="mm")
        d.text((W / 2, 415), HANDLE, font=self.fonts.get(36), fill=WHITE, anchor="mm")
        if kind == "intro":
            lines = ["TNPSC தினசரி நேரலை வினாடி வினா", "200 MCQ  |  LIVE QUIZ"]
        else:
            lines = ["பார்த்ததற்கு நன்றி! நாளை சந்திப்போம்", "LIKE  |  SHARE  |  SUBSCRIBE"]
        d.text((W / 2, 150), lines[0], font=self.fonts.get(46), fill=WHITE, anchor="mm")
        d.text((W / 2, 560), lines[1], font=self.fonts.get(40), fill=YELLOW, anchor="mm")
        return img


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
def load_wav(path):
    """Load a PCM WAV as int16 stereo @ 48 kHz, shape (N, 2). Returns None on any problem."""
    if not path.exists():
        log(f"{path.name} missing - using silent audio")
        return None
    try:
        with wave.open(str(path), "rb") as w:
            ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
        if sw == 1:
            data = (np.frombuffer(raw, dtype=np.uint8).astype(np.int16) - 128) << 8
        elif sw == 2:
            data = np.frombuffer(raw, dtype="<i2").astype(np.int16)
        elif sw == 3:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v & 0x800000, v - 0x1000000, v)
            data = (v >> 8).astype(np.int16)
        elif sw == 4:
            data = (np.frombuffer(raw, dtype="<i4") >> 16).astype(np.int16)
        else:
            raise ValueError(f"unsupported sample width {sw}")
        data = data[: (len(data) // ch) * ch].reshape(-1, ch).astype(np.float32)
        data = np.repeat(data, 2, axis=1) if ch == 1 else data[:, :2]
        if sr != AUDIO_RATE and len(data) > 1:
            new_len = int(len(data) * AUDIO_RATE / sr)
            x_old = np.linspace(0.0, 1.0, len(data))
            x_new = np.linspace(0.0, 1.0, new_len)
            data = np.stack([np.interp(x_new, x_old, data[:, c]) for c in range(2)], axis=1)
        if len(data) == 0:
            raise ValueError("empty file")
        return np.clip(data, -32768, 32767).astype(np.int16)
    except Exception as exc:  # noqa: BLE001
        log(f"WARNING: could not read {path.name} ({exc}) - using silent audio")
        return None


def segment_audio(clip, seconds, loop):
    """Return interleaved int16 samples exactly `seconds` long (looped/trimmed/padded/silent)."""
    total = seconds * AUDIO_RATE
    out = np.zeros((total, 2), dtype=np.int16)
    if clip is not None:
        if loop:
            reps = int(math.ceil(total / len(clip)))
            out[:] = np.tile(clip, (reps, 1))[:total]
        else:
            n = min(total, len(clip))
            out[:n] = clip[:n]
    return out.reshape(-1)


def audio_chunk(samples, frame_idx):
    start = frame_idx * SAMPLES_PER_FRAME * 2
    return samples[start:start + SAMPLES_PER_FRAME * 2].tobytes()


# --------------------------------------------------------------------------- #
# FFmpeg encoder (raw video on stdin, raw audio on an extra pipe)
# --------------------------------------------------------------------------- #
class Encoder:
    def __init__(self, test_mode, stream_key=None):
        self.realtime = not test_mode
        self.frames = 0
        self.t0 = None
        r, w = os.pipe()
        try:  # bigger pipe buffer (Linux only) to smooth bursts
            import fcntl
            fcntl.fcntl(w, 1031, 1 << 20)  # F_SETPIPE_SZ
        except Exception:  # noqa: BLE001
            pass

        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
            # Tiny probe sizes: both inputs are raw with fully-known parameters, and long probing
            # would deadlock (FFmpeg waits on audio while we are blocked writing video).
            "-probesize", "32", "-analyzeduration", "0", "-thread_queue_size", "512",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-framerate", str(FPS), "-i", "pipe:0",
            "-probesize", "32", "-analyzeduration", "0", "-thread_queue_size", "512",
            "-f", "s16le", "-ar", str(AUDIO_RATE), "-ac", "2", "-i", f"pipe:{r}",
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-threads", "2",
            "-r", str(FPS), "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-sc_threshold", "0",
            "-b:v", "2500k", "-maxrate", "2500k", "-bufsize", "5000k",
            "-c:a", "aac", "-b:a", "128k", "-ar", str(AUDIO_RATE), "-ac", "2",
        ]
        if test_mode:
            cmd += ["-f", "mp4", "-movflags", "+faststart", str(TEST_OUTPUT)]
            log(f"Output: {TEST_OUTPUT.name} (test mode, not real-time)")
        else:
            cmd += ["-f", "flv", "-flvflags", "no_duration_filesize", f"{RTMP_BASE}/{stream_key}"]
            log("Output: YouTube RTMP (real-time)")

        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, pass_fds=(r,))
        os.close(r)
        self.audio = os.fdopen(w, "wb", buffering=0)

    def write(self, video_bytes, audio_bytes):
        if self.realtime:
            if self.t0 is None:
                self.t0 = time.monotonic()
            delay = self.t0 + self.frames / FPS - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        self.audio.write(audio_bytes)
        self.proc.stdin.write(video_bytes)
        self.frames += 1

    def close(self):
        for stream in (self.proc.stdin, self.audio):
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        return self.proc.returncode


# --------------------------------------------------------------------------- #
# Live-chat scoring
# --------------------------------------------------------------------------- #
Window = namedtuple("Window", "qid answer start end")


class Scorer:
    """Thread-safe answer window tracking + Top 10 leaderboard."""

    def __init__(self):
        self.lock = threading.Lock()
        self.scores = {}      # user_id -> {"name": str, "score": int}
        self.answered = set()  # (qid, user_id)
        self.windows = []

    def open_window(self, qid, answer, start_epoch):
        with self.lock:
            self.windows.append(Window(qid, answer, start_epoch,
                                       start_epoch + COUNTDOWN_SECONDS + CHAT_GRACE_SECONDS))
            self.windows = self.windows[-3:]

    def handle(self, user_id, name, text, ts):
        m = ANSWER_RE.match(text or "")
        if not m:
            return
        choice = m.group(1).upper()
        if ts is None:
            ts = time.time()
        elif ts > 1e11:  # milliseconds
            ts /= 1000.0
        with self.lock:
            win = next((w for w in reversed(self.windows) if w.start <= ts <= w.end), None)
            if win is None:
                return
            key = (win.qid, user_id)
            if key in self.answered:
                return  # duplicate answer from the same user
            self.answered.add(key)
            if choice != win.answer:
                return
            remaining = max(0.0, win.start + COUNTDOWN_SECONDS - ts)
            points = BASE_POINTS + int(MAX_SPEED_BONUS * min(1.0, remaining / COUNTDOWN_SECONDS))
            entry = self.scores.setdefault(user_id, {"name": clean_name(name), "score": 0})
            entry["name"] = clean_name(name)
            entry["score"] += points

    def preload(self, rows):
        with self.lock:
            for i, (name, score) in enumerate(rows):
                self.scores[f"dummy{i}"] = {"name": name, "score": score}

    def top10(self):
        with self.lock:
            rows = [(v["name"], v["score"]) for v in self.scores.values()]
        rows.sort(key=lambda r: (-r[1], r[0].lower()))
        return rows[:10]


class ChatListener(threading.Thread):
    """Background pytchat reader that reconnects forever instead of crashing."""

    def __init__(self, video_id, scorer, stop_event):
        super().__init__(name="chat-listener", daemon=True)
        self.video_id = video_id
        self.scorer = scorer
        self.stop_event = stop_event

    def run(self):
        try:
            import pytchat
        except Exception as exc:  # noqa: BLE001
            log(f"pytchat unavailable ({exc}) - live chat disabled")
            return
        backoff = 5
        while not self.stop_event.is_set():
            chat = None
            try:
                chat = pytchat.create(video_id=self.video_id, interruptable=False)
                log("Chat connected")
                backoff = 5
                while chat.is_alive() and not self.stop_event.is_set():
                    for item in chat.get().sync_items():
                        try:
                            author = item.author
                            self.scorer.handle(getattr(author, "channelId", None) or getattr(author, "name", "?"),
                                               getattr(author, "name", "Viewer"),
                                               item.message,
                                               getattr(item, "timestamp", None))
                        except Exception as exc:  # noqa: BLE001
                            log(f"chat item skipped: {exc}")
                    self.stop_event.wait(1.0)
                if not self.stop_event.is_set():
                    log("Chat stream not alive - reconnecting")
            except Exception as exc:  # noqa: BLE001
                log(f"Chat error: {exc!r} - retrying in {backoff}s")
            finally:
                if chat is not None:
                    try:
                        chat.terminate()
                    except Exception:  # noqa: BLE001
                        pass
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 60)


DUMMY_LEADERBOARD = [
    ("அருண்குமார்", 480), ("கவிதா", 455), ("ராஜேஷ் கண்ணன்", 430), ("ஸ்ரீதேவி", 395),
    ("முருகன்", 360), ("பிரியதர்ஷினி", 340), ("சுரேஷ் பாபு", 315), ("லக்ஷ்மி நாராயணன்", 290),
    ("வெற்றிவேல்", 250), ("தமிழ்ச்செல்வி", 210),
]


# --------------------------------------------------------------------------- #
# Questions
# --------------------------------------------------------------------------- #
def load_json_list(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else default
    except FileNotFoundError:
        return default


def validate_questions(raw):
    good, seen = [], set()
    for q in raw:
        try:
            ok = (isinstance(q["options"], list) and len(q["options"]) == 4
                  and str(q["answer"]).strip().upper() in LETTERS
                  and str(q["question"]).strip() and q["id"] not in seen)
        except (KeyError, TypeError):
            ok = False
        if not ok:
            log(f"Skipping invalid/duplicate question: {str(q)[:80]}")
            continue
        seen.add(q["id"])
        good.append({
            "id": q["id"],
            "subject": str(q.get("subject", "")).strip(),
            "question": str(q["question"]).strip(),
            "options": [str(o).strip() for o in q["options"]],
            "answer": str(q["answer"]).strip().upper(),
            "source": q.get("source", ""),
        })
    return good


def select_questions(all_q, used_ids, count, test_mode):
    import random
    if test_mode:
        return random.sample(all_q, min(TEST_QUESTION_COUNT, len(all_q))), used_ids
    fresh = [q for q in all_q if q["id"] not in used_ids]
    if not fresh:
        log("All questions have been used - starting a new cycle (used list reset).")
        used_ids = set()
        fresh = list(all_q)
    if len(fresh) < count:
        log(f"WARNING: only {len(fresh)} fresh questions available (wanted {count}). "
            "Add more to questions/master_questions.json.")
    return random.sample(fresh, min(count, len(fresh))), used_ids


def save_used(used_ids):
    tmp = USED_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(sorted(used_ids, key=lambda x: (str(type(x)), x)), fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, USED_PATH)
    log(f"Saved {len(used_ids)} used question IDs")


# --------------------------------------------------------------------------- #
# Show
# --------------------------------------------------------------------------- #
def play_still(enc, image, seconds, samples):
    data = image.tobytes()
    for i in range(seconds * FPS):
        enc.write(data, audio_chunk(samples, i))


def run_show(enc, renderer, questions, scorer, asked, test_mode):
    silent_intro = segment_audio(None, INTRO_SECONDS, False)
    silent_outro = segment_audio(None, OUTRO_SECONDS, False)
    tick = segment_audio(load_wav(TICK_PATH), COUNTDOWN_SECONDS, loop=True)
    chime = segment_audio(load_wav(CHIME_PATH), REVEAL_SECONDS, loop=False)

    log(f"Intro ({INTRO_SECONDS}s)")
    play_still(enc, renderer.load_slide(INTRO_PATH, "intro"), INTRO_SECONDS, silent_intro)

    total = len(questions)
    for idx, q in enumerate(questions, 1):
        log(f"Q {idx}/{total} (id={q['id']})")
        asked.append(q["id"])

        # ---- 12 s countdown ----
        scorer.open_window(q["id"], q["answer"], time.time())
        layer = renderer.question_layer(q, idx, total, reveal=False)
        for s in range(COUNTDOWN_SECONDS):
            base = renderer.compose_base(layer, scorer.top10(), secs_left=COUNTDOWN_SECONDS - s)
            for k in range(FPS):
                frame_no = s * FPS + k
                frac = 1.0 - frame_no / (COUNTDOWN_SECONDS * FPS)
                frame = renderer.bar_frame(base, frac)
                enc.write(frame.tobytes(), audio_chunk(tick, frame_no))

        # ---- 5 s answer reveal ----
        layer = renderer.question_layer(q, idx, total, reveal=True)
        letter = q["answer"]
        text = q["options"][LETTERS.index(letter)]
        for s in range(REVEAL_SECONDS):
            base = renderer.compose_base(layer, scorer.top10(), reveal_letter=letter, reveal_text=text)
            data = base.tobytes()
            for k in range(FPS):
                enc.write(data, audio_chunk(chime, s * FPS + k))

    log(f"Outro ({OUTRO_SECONDS}s)")
    play_still(enc, renderer.load_slide(OUTRO_PATH, "outro"), OUTRO_SECONDS, silent_outro)


def _raise_interrupt(signum, frame):  # noqa: ARG001
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description="THAMIZHAN RAJ ACADEMY - TNPSC live MCQ streamer")
    parser.add_argument("--test", action="store_true",
                        help="3 questions, write test_preview.mp4, dummy leaderboard, no chat, "
                             "used_questions.json untouched")
    parser.add_argument("--count", type=int, default=QUESTION_COUNT,
                        help=f"questions in a normal run (default {QUESTION_COUNT})")
    args = parser.parse_args()
    test_mode = args.test
    signal.signal(signal.SIGTERM, _raise_interrupt)

    stream_key = os.environ.get("YOUTUBE_STREAM_KEY", "").strip()
    video_id = os.environ.get("YOUTUBE_VIDEO_ID", "").strip()
    if not test_mode and not stream_key:
        log("ERROR: YOUTUBE_STREAM_KEY is not set.")
        return 2

    all_q = validate_questions(load_json_list(MASTER_PATH, []))
    if not all_q:
        log("ERROR: no valid questions in questions/master_questions.json")
        return 2
    used_ids = set(load_json_list(USED_PATH, []))
    questions, used_ids = select_questions(all_q, used_ids, args.count, test_mode)
    log(f"Mode: {'TEST' if test_mode else 'LIVE'} | {len(questions)} questions")

    renderer = Renderer()
    scorer = Scorer()
    stop_chat = threading.Event()
    if test_mode:
        scorer.preload(DUMMY_LEADERBOARD)
    elif video_id:
        ChatListener(video_id, scorer, stop_chat).start()
    else:
        log("YOUTUBE_VIDEO_ID not set - live chat leaderboard disabled")

    enc = Encoder(test_mode, stream_key)
    asked, exit_code = [], 0
    try:
        run_show(enc, renderer, questions, scorer, asked, test_mode)
    except (BrokenPipeError, OSError) as exc:
        log(f"ERROR: FFmpeg pipe closed unexpectedly: {exc}")
        exit_code = 1
    except KeyboardInterrupt:
        log("Interrupted - shutting down")
        exit_code = 130
    finally:
        stop_chat.set()
        rc = enc.close()
        if rc not in (0, None) and exit_code == 0:
            log(f"ERROR: FFmpeg exited with code {rc}")
            exit_code = 1
        if not test_mode:
            save_used(used_ids | set(asked))
    if exit_code == 0:
        log(f"Done: {TEST_OUTPUT.name} written" if test_mode else "Stream finished")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
