"""Deterministic processing stages. Each returns (outputs, metrics) and raises on failure.

All heavy work is FFmpeg/ffprobe or faster-whisper on CPU. No AI model sees the media here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

VERSIONS = {
    "verify": "1", "probe": "2", "audio": "1", "scenes": "1",
    "keyframes": "3", "contact": "1", "transcribe": "2", "summary": "1", "ocr": "1"}

DEFAULTS = {
    "ocr": {"engine": "rapidocr-onnxruntime", "min_conf": 0.6},
    "scenes": {"threshold": 0.30},
    "keyframes": {"min_gap_s": 1.5, "max_gap_s": 5.0, "max_frames": 24, "width": 480, "skip_outro_s": 4.0,
                  "min_shot_s": 0.5},
    "contact": {"cols": 4, "thumb_w": 320},
    "transcribe": {"model": "base", "compute_type": "int8", "vad": True, "beam_size": 1, "window_s": 120,
                   "adaptive": True, "language": None, "language_floor": 0.8},
}


def run(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True)


def fmt_ts(t: float) -> str:
    m, s = divmod(max(t, 0.0), 60)
    return f"{int(m):02d}:{s:05.2f}"


# ---------------------------------------------------------------- probe
def probe(src: Path, out: Path) -> tuple[list[str], dict]:
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(src)])
    info = json.loads(r.stdout)
    (out / "probe.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    fmt = info.get("format", {})
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
    rate = v.get("avg_frame_rate", "0/1").split("/")
    fps = round(float(rate[0]) / float(rate[1]), 2) if len(rate) == 2 and float(rate[1] or 0) else None
    meta = {
        "duration_s": float(fmt.get("duration", 0) or 0),
        "width": v.get("width"), "height": v.get("height"), "fps": fps,
        "vcodec": v.get("codec_name"), "acodec": a.get("codec_name"),
        "has_audio": bool(a), "bitrate": int(fmt.get("bit_rate", 0) or 0),
        "tags": {k: fmt.get("tags", {}).get(k) for k in ("creation_time", "encoder", "comment") if fmt.get("tags", {}).get(k)},
    }
    # TikTok downloads carry the platform video id in the comment tag ("vid:..."): a second identity
    # that survives re-encoding, so the same clip can be matched even when its bytes differ.
    vid = re.search(r"vid:(\w+)", meta["tags"].get("comment", "") or "")
    meta["platform_id"] = f"tiktok:{vid.group(1)}" if vid else None
    (out / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return ["probe.json", "meta.json"], meta


# ---------------------------------------------------------------- audio
def audio(src: Path, out: Path, cache: Path) -> tuple[list[str], dict]:
    wav = cache / "audio16k.wav"
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", str(wav)])
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", r.stderr)
    peak = re.search(r"max_volume: (-?[\d.]+) dB", r.stderr)
    m = {"mean_db": float(mean.group(1)) if mean else None, "peak_db": float(peak.group(1)) if peak else None,
         "wav_bytes": wav.stat().st_size}
    (out / "audio.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
    return ["audio.json"], m


# ---------------------------------------------------------------- scenes
def scenes(src: Path, out: Path, threshold: float) -> tuple[list[str], dict]:
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "info", "-i", str(src), "-an", "-vf",
         f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
        capture_output=True, text=True, timeout=900)
    times = [float(x) for x in re.findall(r"pts_time:([\d.]+)", r.stderr)]
    (out / "scenes.json").write_text(json.dumps({"threshold": threshold, "cuts_s": times}, indent=1), encoding="utf-8")
    return ["scenes.json"], {"cuts": len(times)}


def pick_times(duration: float, cuts: list[float], min_gap: float, max_gap: float, max_frames: int,
               min_shot: float = 0.5) -> list[float]:
    """Adaptive keyframes: first frame of every shot, plus fillers in long shots, under a cap.
    When the cap bites, shot starts win over fillers, so every shot keeps a frame before any long shot
    gets a second one. min_gap is kept for older callers and no longer used. A shot counts when it lasts at least min_shot, measured from its own cut to the next,
    so a real shot after a quick flash is no longer skipped (version 3; version 2 measured from the last
    chosen frame and thinned shots and fillers evenly, dropping whole shots)."""
    pts = [0.5 if duration > 1 else 0.0]
    cs = sorted(c for c in cuts if 0 < c < duration - 0.3)
    for c, nxt in zip(cs, cs[1:] + [duration]):
        if nxt - c >= min_shot and c + 0.15 - pts[-1] >= 0.3:
            pts.append(c + 0.15)  # just after the cut, past any transition frame
    if len(pts) > max_frames:  # more shots than frames: keep an even spread of shots, always the first
        step = len(pts) / max_frames
        return [round(pts[int(i * step)], 2) for i in range(max_frames)]
    fillers = []
    bounds = pts + [duration]
    for a, b in zip(bounds, bounds[1:]):
        n = int((b - a) // max_gap)
        fillers += [a + (b - a) * k / (n + 1) for k in range(1, n + 1)]
    room = max_frames - len(pts)
    if len(fillers) > room:
        step = len(fillers) / room if room else 0
        fillers = [fillers[int(i * step)] for i in range(room)] if room else []
    return [round(t, 2) for t in sorted(pts + fillers)]


def keyframes(src: Path, out: Path, duration: float, cuts: list[float], p: dict,
              platform_id: str | None = None) -> tuple[list[str], dict]:
    kdir = out / "keyframes"
    if kdir.exists():  # replace frames from an older parameter set
        for f in kdir.glob("*.jpg"):
            f.unlink()
    kdir.mkdir(exist_ok=True)
    usable = duration
    if platform_id and platform_id.startswith("tiktok:") and duration > p["skip_outro_s"] + 3:
        usable = duration - p["skip_outro_s"]  # TikTok downloads end in a branded outro card
    times = pick_times(usable, [c for c in cuts if c < usable], p["min_gap_s"], p["max_gap_s"], p["max_frames"],
                       p.get("min_shot_s", 0.5))
    files = []
    for i, t in enumerate(times):
        f = kdir / f"k{i:02d}_{t:07.2f}.jpg"
        run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", str(t), "-i", str(src), "-frames:v", "1",
             "-vf", f"scale={p['width']}:-2", "-q:v", "4", str(f)])
        if f.exists():
            files.append({"t": t, "file": f"keyframes/{f.name}"})
    (out / "keyframes.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
    return ["keyframes.json"] + [x["file"] for x in files], {"frames": len(files)}


def contact(out: Path, title: str, p: dict) -> tuple[list[str], dict]:
    from PIL import Image, ImageDraw

    frames = json.loads((out / "keyframes.json").read_text(encoding="utf-8"))
    if not frames:
        return [], {"frames": 0}
    ims = [Image.open(out / f["file"]).convert("RGB") for f in frames]
    tw = p["thumb_w"]
    th = max(int(im.height * tw / im.width) for im in ims)
    cols = min(p["cols"], len(ims))
    rows = -(-len(ims) // cols)
    head = 28
    sheet = Image.new("RGB", (cols * tw, head + rows * (th + 18)), "white")
    d = ImageDraw.Draw(sheet)
    d.text((6, 8), title[:120], fill="black")
    for i, (im, f) in enumerate(zip(ims, frames)):
        x, y = (i % cols) * tw, head + (i // cols) * (th + 18)
        im = im.resize((tw, int(im.height * tw / im.width)))
        sheet.paste(im, (x, y))
        d.text((x + 4, y + th + 2), fmt_ts(f["t"]), fill="black")
    sheet.save(out / "contact.jpg", quality=80)
    return ["contact.jpg"], {"bytes": (out / "contact.jpg").stat().st_size}


# ---------------------------------------------------------------- transcribe
_MODEL = {}

# MemAvailable (before start) needed per model, CPU int8, 1 thread, 120 s windows. From runs on a ~1 GB worker
# (BENCHMARKS.md): tiny always completed with 297-380 MB available; base was killed at 421 MB resident with
# ~376 MB available. 'small' was never measured: its figure is an estimate. Override: MI_FORCE_MODEL.
MODEL_NEED_MB = {"tiny": 280, "base": 600, "small": 1200}


def mem_available_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


def choose_model(preferred: str, available_mb: int | None) -> tuple[str | None, str]:
    """Largest model not above `preferred` that fits in available memory. None if even tiny won't fit."""
    order = ["tiny", "base", "small"]
    if available_mb is None:
        return preferred, "memory unknown: using preferred model"
    cands = order[: order.index(preferred) + 1] if preferred in order else order
    for m in reversed(cands):
        if available_mb >= MODEL_NEED_MB[m]:
            why = "fits" if m == preferred else f"{preferred} needs ~{MODEL_NEED_MB[preferred]} MB, {available_mb} MB free"
            return m, why
    return None, f"only {available_mb} MB free; tiny needs ~{MODEL_NEED_MB['tiny']} MB"


def transcribe(wav: Path, out: Path, p: dict) -> tuple[list[str], dict]:
    """Windowed transcription so memory stays flat on long files. If the detected language of a window is
    unlikely (p < language_floor) the window is redone with the file's main language forced: this fixed a
    tiny-model drift into Greek on an English video in testing."""
    import numpy as np
    from faster_whisper import WhisperModel

    if os.environ.get("MI_FORCE_MODEL"):
        model_name, why = os.environ["MI_FORCE_MODEL"], "forced by MI_FORCE_MODEL"
    elif p.get("adaptive", True) and any(k[0] == p["model"] for k in _MODEL):
        model_name, why = p["model"], "already loaded in this process"
    elif p.get("adaptive", True):
        model_name, why = choose_model(p["model"], mem_available_mb())
        if model_name and any(k[0] == model_name for k in _MODEL):
            why += " (already loaded)"
    else:
        model_name, why = p["model"], "fixed"
    if model_name is None:
        raise MemoryError(why)
    model_ref = os.environ.get("MI_WHISPER_MODEL_DIR") or model_name
    key = (model_ref, p["compute_type"])
    if key not in _MODEL:
        _MODEL[key] = WhisperModel(model_ref, device="cpu", compute_type=p["compute_type"],
                                   cpu_threads=int(os.environ.get("MI_THREADS", "1")))
    m = _MODEL[key]
    import wave
    with wave.open(str(wav), "rb") as w:  # 16 kHz mono PCM WAV written by audio()
        raw = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    W = int(p.get("window_s", 120) * 16000)
    segs, langs, redone = [], {}, []
    for off in range(0, len(raw), W):
        x = raw[off:off + W].astype(np.float32) / 32768.0
        s, info = m.transcribe(x, beam_size=p["beam_size"], vad_filter=p["vad"], condition_on_previous_text=False,
                               language=p.get("language"))
        s = list(s)
        main = max(langs, key=langs.get) if langs else None
        if p.get("language") is None and main and info.language != main and info.language_probability < p.get("language_floor", 0.8):
            s, info2 = m.transcribe(x, beam_size=p["beam_size"], vad_filter=p["vad"], condition_on_previous_text=False, language=main)
            s = list(s)
            redone.append({"window_start_s": off / 16000, "detected": info.language, "p": round(info.language_probability, 2), "forced": main})
        else:
            langs[info.language] = langs.get(info.language, 0) + len(x) / 16000
        segs += [{"start": round(q.start + off / 16000, 2), "end": round(q.end + off / 16000, 2), "text": q.text.strip(),
                  "avg_logprob": round(q.avg_logprob, 3), "no_speech_prob": round(q.no_speech_prob, 3)} for q in s]
    lang = max(langs, key=langs.get) if langs else None
    res = {"model": model_name, "model_choice": why, "language": lang, "languages_by_s": langs, "redone_windows": redone,
           "duration_s": round(len(raw) / 16000, 2), "speech_s": round(sum(s["end"] - s["start"] for s in segs), 2),
           "segments": segs}
    (out / "transcript.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "transcript.txt").write_text("\n".join(f"[{fmt_ts(s['start'])}] {s['text']}" for s in segs), encoding="utf-8")
    return ["transcript.json", "transcript.txt"], {"segments": len(segs), "language": lang, "model": model_name,
                                                     "redone_windows": len(redone)}


# ---------------------------------------------------------------- summary
def ocr(out: Path, params: dict) -> tuple[list[str], dict]:
    """On-screen text from the kept keyframes (CPU, ~0.5 s a frame). Catches repo names, handles and
    captions that speech misses. Needs the optional rapidocr-onnxruntime package."""
    from rapidocr_onnxruntime import RapidOCR  # optional dependency, imported only when the stage runs
    kf = json.loads((out / "keyframes.json").read_text(encoding="utf-8"))
    eng = RapidOCR()
    frames = []
    for k in kf:
        res, _ = eng(str(out / k["file"]))
        lines = [{"text": r[1], "conf": round(float(r[2]), 2)} for r in (res or []) if float(r[2]) >= params["min_conf"]]
        frames.append({"t": k["t"], "lines": lines})
    (out / "ocr.json").write_text(json.dumps(frames, indent=1, ensure_ascii=False), encoding="utf-8")
    return ["ocr.json"], {"frames": len(frames), "lines": sum(len(f["lines"]) for f in frames)}


def ocr_digest(out: Path, max_lines: int = 40) -> list[tuple[float, str]]:
    """Unique on-screen lines in first-seen order, case/space-insensitive."""
    f = out / "ocr.json"
    if not f.exists():
        return []
    seen, res = set(), []
    for fr in json.loads(f.read_text(encoding="utf-8")):
        for ln in fr["lines"]:
            key = "".join(ln["text"].lower().split())
            if len(key) > 2 and key not in seen:
                seen.add(key)
                res.append((fr["t"], ln["text"]))
    return res[:max_lines]


def summary(item: dict, out: Path) -> tuple[list[str], dict]:
    """Deterministic, source-linked card. AI notes are added later, separately, and labelled."""
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8")) if (out / "meta.json").exists() else {}
    tr = json.loads((out / "transcript.json").read_text(encoding="utf-8")) if (out / "transcript.json").exists() else None
    cuts = json.loads((out / "scenes.json").read_text(encoding="utf-8"))["cuts_s"] if (out / "scenes.json").exists() else []
    kf = json.loads((out / "keyframes.json").read_text(encoding="utf-8")) if (out / "keyframes.json").exists() else []
    L = [f"# Media card {item['md5']}", "",
         "## Source", ""]
    for c in item["copies"]:
        if c.get("kind") == "drive":
            dup = " (duplicate copy)" if c.get("duplicate_of") else ""
            L.append(f"- Drive: `{c['name']}` id `{c['drive_id']}` uploaded {c.get('created_utc','?')}{dup}")
        else:
            L.append(f"- Local: `{c.get('path')}`")
    L += ["", "## Technical metadata", ""]
    if meta and "format" in meta and "duration_s" not in meta:
        L.append(f"- Image {meta['width']}x{meta['height']} {meta['format']}, {meta['bytes']} bytes")
    elif meta:
        L.append(f"- {meta.get('duration_s',0):.1f} s, {meta.get('width')}x{meta.get('height')} @ {meta.get('fps')} fps, "
                 f"{meta.get('vcodec')}/{meta.get('acodec') or 'no audio'}, {meta.get('bitrate',0)//1000} kb/s")
    if meta.get("platform_id"):
        L.append(f"- Platform id from file tags: `{meta['platform_id']}`")
    if not item.get("mime", "").startswith("video/"):
        cuts = kf = None
    if cuts is not None and (out / "scenes.json").exists():
        L.append(f"- Shot changes detected: {len(cuts)}; keyframes kept: {len(kf)} (see contact.jpg)")
    elif cuts is not None:
        L.append("- Frames not extracted yet (shot detection and keyframes pending)")
    L += ["", "## Timestamped transcript (machine, unreviewed)", ""]
    if not item.get("mime", "").startswith("video/"):
        L.append("Not applicable (image).")
    elif tr and tr["segments"]:
        lp = f" (p={tr['language_prob']})" if tr.get("language_prob") is not None else ""
        L.append(f"Language {tr.get('language') or 'not recorded'}{lp}, model faster-whisper {tr['model']}.")
        if tr.get("redone_windows"):
            L.append(f"{len(tr['redone_windows'])} window(s) redone with the main language forced.")
        if tr["model"] != DEFAULTS["transcribe"]["model"]:
            L.append(f"Lower-accuracy {tr['model']} model, used because the worker had about 1 GB of memory; "
                     "names and jargon may be misheard. Redo with the base model when a bigger machine is free.")
        L.append("")
        from mediaintel.intel import _segments  # corrections applied, original file untouched
        if (out / "corrections.json").exists():
            regs = json.loads((out / "corrections.json").read_text(encoding="utf-8"))["regions"]
            L.append("Corrected regions (original kept in transcript.json): " + "; ".join(
                f"{r['region'][0]:.0f}-{r['region'][1]:.0f}s by {r['how']['model']} ({r['why']})" for r in regs))
            L.append("")
        L += [f"- [{s['start']:.1f}s] {s['text']}" for s in _segments(out.parent, out.name)]
    elif tr:
        L.append("No speech detected (music or silence only).")
    else:
        L.append("Not transcribed yet.")
    od = ocr_digest(out)
    if od:
        L += ["", "## On-screen text (OCR of keyframes, unreviewed)", ""]
        L += [f"- [{t:.1f}s] {x}" for t, x in od]
    L += ["", "## Analyst notes", ""]
    nf = out / "notes.json"
    if nf.exists():
        n = json.loads(nf.read_text(encoding="utf-8"))
        L.append(f"Written by {n['by']} on {n['at']}, based on: {', '.join(n['based_on'])}. "
                 "Nobody watched the full video for these notes unless 'full video' is listed.")
        L.append("")
        L += [f"- {x}" for x in n["notes"]]
        if n.get("relevant_to"):
            L += ["", "Relevant to: " + ", ".join(n["relevant_to"])]
    else:
        L.append("None yet. Notes added later must say what they were based on (transcript, keyframes, or full video).")
    L.append("")
    (out / "card.md").write_text("\n".join(L), encoding="utf-8")
    return ["card.md"], {}
