# Slides Directory

Place your **720×1280 (9:16 Vertical)** PNG brand slides in this folder:

- `intro_15s.png` — Displayed for 15 seconds at the beginning of the live stream.
- `outro_15s.png` — Displayed for 15 seconds at the end of the live stream.

### Design tips
- Resolution: **720 × 1280** (9:16 vertical PNG for mobile-first YouTube Live)
- Palette: Dark maroon (`#260D19`), navy blue (`#0F2342`), bright yellow (`#FFD426`), crisp white (`#FFFFFF`)
- Branding: **THAMIZHAN RAJ ACADEMY** (`@thamizhanraj`) — no human faces

> **Fallback behavior:** If either PNG is missing, `stream.py` dynamically generates a branded dark maroon 9:16 title/outro slide in Pillow so `--test` and live runs always succeed.
