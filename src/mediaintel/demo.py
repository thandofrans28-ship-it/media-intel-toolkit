"""Synthetic demo media, made locally so the toolkit can be shown and tested without anyone's real videos.

Video: FFmpeg test patterns with burned-in captions (so OCR has text to read) and hard cuts (so shot
detection has something to find). Speech: espeak-ng if installed, otherwise a tone. Everything produced
here is original and free to redistribute with the toolkit.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

SCRIPTS = [
    ("solar_explainer", ["SOLAR PANEL BASICS", "github.com/example/solar-sim", "INVERTER CHECKLIST"],
     "A solar panel makes direct current. An inverter turns it into alternating current for the house. "
     "Check the inverter rating before you add more panels."),
    ("website_tips", ["HERO SECTION", "REDUCED MOTION", "BOOK NOW"],
     "Use a scroll driven hero video with a still image fallback when reduced motion is on. "
     "Put the book now button where the thumb can reach it."),
]


def _run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def make(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    have_tts = shutil.which("espeak-ng") is not None
    made = []
    for name, captions, speech in SCRIPTS:
        seg_files = []
        for i, cap in enumerate(captions):
            src = ["testsrc2", "smptebars", "color=c=0x1d3557"][i % 3]
            seg = out / f".{name}_{i}.mp4"
            _run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", (f"{src}:size=720x1280:rate=30:duration=4" if src.startswith("color") else f"{src}=size=720x1280:rate=30:duration=4"),
                  "-vf", f"drawbox=x=0:y=520:w=720:h=200:color=black@0.85:t=fill,"
                         f"drawtext=text='{cap}':fontcolor=white:fontsize=44:x=(w-text_w)/2:y=600",
                  "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", str(seg)])
            seg_files.append(seg)
        lst = out / f".{name}.txt"
        lst.write_text("".join(f"file '{p.name}'\n" for p in seg_files))
        silent = out / f".{name}_v.mp4"
        _run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)])
        wav = out / f".{name}.wav"
        if have_tts:
            _run(["espeak-ng", "-s", "150", "-w", str(wav), speech])
        else:
            _run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12", str(wav)])
        final = out / f"{name}.mp4"
        _run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(silent), "-i", str(wav), "-c:v", "copy", "-c:a", "aac",
              "-af", "apad", "-shortest", str(final)])
        for p in seg_files + [lst, silent, wav]:
            p.unlink(missing_ok=True)
        made.append(final)
    dup = out / "copies" / "solar_explainer (1).mp4"  # same bytes, new name: must not be processed twice
    dup.parent.mkdir(exist_ok=True)
    shutil.copyfile(made[0], dup)
    made.append(dup)
    return made
