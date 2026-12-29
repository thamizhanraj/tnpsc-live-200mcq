@echo off
echo ============================================
echo  TNPSC Live MCQ - Local White Theme Preview
echo ============================================
echo.
python stream.py --test --ratio 16:9
echo.
if exist test_preview.mp4 (
    echo Preview ready: test_preview.mp4
    pause
) else (
    echo Something went wrong. Make sure Python, Pillow, numpy and FFmpeg are installed.
    pause
)
