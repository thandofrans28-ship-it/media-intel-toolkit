"""Process one media file through every stage, skipping stages already done with the same version and params."""
from __future__ import annotations

import importlib.util
import json
import shutil
import time
from pathlib import Path

from . import stages as S
from .registry import Registry, md5_file

HAVE_OCR = importlib.util.find_spec("rapidocr_onnxruntime") is not None
HAVE_ASR = importlib.util.find_spec("faster_whisper") is not None


def _timed(fn, *a):
    t = time.time()
    outs, m = fn(*a)
    return outs, {**(m or {}), "wall_s": round(time.time() - t, 2)}


def process(reg: Registry, md5: str, src: Path, store: Path, cache: Path, opts: dict) -> dict:
    """Returns a small report. Each failed stage is recorded and the others still run."""
    it = reg.items[md5]
    out = store / md5
    c = cache / md5
    out.mkdir(parents=True, exist_ok=True)
    c.mkdir(parents=True, exist_ok=True)
    rep = {"md5": md5}
    t0 = time.time()

    def step(name, fn, *a, params=None):
        params = params or {}
        if reg.stage_done(md5, name, S.VERSIONS[name], params) and not opts.get("force"):
            rep[name] = "skipped"
            return True
        try:
            outs, m = _timed(fn, *a)
            reg.set_stage(md5, name, "done", S.VERSIONS[name], params, outs, m)
            rep[name] = "done"
            return True
        except Exception as e:  # record and continue
            reg.set_stage(md5, name, "failed", S.VERSIONS[name], params, note=f"{type(e).__name__}: {e}"[:400])
            rep[name] = f"failed: {type(e).__name__}: {str(e)[:160]}"
            return False
        finally:
            reg.save()

    def verify():
        got = md5_file(src)
        if got != md5:
            raise ValueError(f"content hash {got} != expected {md5}")
        return [], {"ok": True}

    if not step("verify", verify):
        return rep
    step("probe", S.probe, src, out)
    if reg.is_video(md5) and (out / "meta.json").exists():
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        if meta.get("has_audio"):
            step("audio", S.audio, src, out, c)
        p = S.DEFAULTS["scenes"]
        step("scenes", S.scenes, src, out, p["threshold"], params=p)
        cuts = json.loads((out / "scenes.json").read_text(encoding="utf-8"))["cuts_s"] if (out / "scenes.json").exists() else []
        kp = S.DEFAULTS["keyframes"]
        step("keyframes", S.keyframes, src, out, meta["duration_s"], cuts, kp, meta.get("platform_id"), params=kp)
        title = next((x.get("name") or Path(x.get("path", "")).name for x in it["copies"]), md5)
        cp = dict(S.DEFAULTS["contact"], keyframes=S.VERSIONS["keyframes"] + str(sorted(kp.items())))
        step("contact", S.contact, out, f"{title}  md5 {md5}", S.DEFAULTS["contact"], params=cp)
        if HAVE_OCR and opts.get("ocr", True) and (out / "keyframes.json").exists():
            step("ocr", S.ocr, out, S.DEFAULTS["ocr"], params=S.DEFAULTS["ocr"])
        if meta.get("has_audio") and HAVE_ASR and opts.get("transcribe", True):
            tp = dict(S.DEFAULTS["transcribe"], **opts.get("transcribe_params", {}))
            wav = c / "audio16k.wav"
            if not wav.exists():
                S.audio(src, out, c)
            step("transcribe", S.transcribe, wav, out, tp, params=tp)
    it["stages"].pop("summary", None)
    step("summary", S.summary, it, out)
    shutil.rmtree(c, ignore_errors=True)
    rep["wall_s"] = round(time.time() - t0, 2)
    return rep
