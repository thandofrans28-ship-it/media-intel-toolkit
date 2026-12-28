"""AI-usage planner and benchmark: how much model input a library needs, before and after optimisation.

Nothing here calls a model. It counts what each workflow would send, from what the pipeline already stored,
so the comparison is reproducible and costs nothing to run.

Token rules (sources checked 18 Dec 2026):
- Video sent whole to a multimodal model: 263 tokens per second (Gemini API "Understand and count tokens",
  static processing). Frames are sampled at 1 fps.
- An image no larger than 384 px on both sides: 258 tokens; larger images are tiled into 768 px tiles of
  258 tokens each (same page).
- Text: about 4 characters per token. This is an estimate, not a tokenizer count; it is stated as such.

The "pack" is the compact hand-off an agent gets instead of the video: transcript (with corrections), the
on-screen text with repeated lines removed, scene count and timings, and only the keyframes the text can't
replace. Passes A-E then work from the pack and from search, not from the video.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import intel as I

VIDEO_TOK_PER_S = 263
IMG_SMALL_TOK = 258
CHARS_PER_TOK = 4.0
OUT_TOK_PER_EXTRACTION = 800  # a structured JSON record per video; an assumption, kept fixed for both arms

# USD per million tokens (input, output). Claude prices from Anthropic's published table (cached 2026-11-03).
# OmniRoute's own models are unknown here, so these stand in for "routine" and "strong" tiers.
PRICES = {"routine": (0.10, 0.50), "strong": (2.00, 10.00)}


def text_tokens(s: str) -> int:
    return math.ceil(len(s) / CHARS_PER_TOK)


def image_tokens(w: int, h: int) -> int:
    if w <= 384 and h <= 384:
        return IMG_SMALL_TOK
    return IMG_SMALL_TOK * math.ceil(w / 768) * math.ceil(h / 768)


def _read(p: Path, default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def pack(store: Path, h: str, item: dict, max_frames: int = 4, thin_words: int = 30, cover_scenes: int = 6) -> dict:
    """Build the compact hand-off for one video. Frames are added only where text can't carry the content:
    when speech is thin (a silent tutorial, a screen recording), or a frame's on-screen text has a link or code."""
    d = store / h
    meta = _read(d / "meta.json", {}) or {}
    segs = I._segments(store, h)
    transcript = " ".join(s["text"].strip() for s in segs)
    seen, ocr_lines = set(), []
    for fr in I._ocr(store, h):
        for ln in fr["lines"]:
            key = ln["text"].lower().replace(" ", "")
            if len(key) >= 4 and key not in seen and ln.get("conf", 1) >= 0.6:
                seen.add(key)
                ocr_lines.append(f'{fr["t"]:.1f}s {ln["text"]}')
    kfs = _read(d / "keyframes.json", []) or []
    cuts = (_read(d / "scenes.json", {}) or {}).get("cuts_s", [])
    words = len(transcript.split())
    frames = []
    if words < thin_words:
        step = max(1, len(kfs) // max_frames) if kfs else 1
        frames = [{"t": k["t"], "why": "speech is thin", "res": "small"} for k in kfs[::step][:max_frames]]
    for fr in I._ocr(store, h):
        txt = " ".join(x["text"] for x in fr["lines"]).lower()
        if any(s in txt for s in ("http", "github", ".com", "npm ", "pip ", "```", "def ", "import ")):
            if len(frames) < max_frames and all(abs(f["t"] - fr["t"]) > 1 for f in frames):
                frames.append({"t": fr["t"], "why": "link or code on screen", "res": "high"})
    # adaptive sampling: a scene with no on-screen text gets one small frame (258 tokens), up to cover_scenes
    if cover_scenes and kfs:
        bounds = [0.0] + cuts + [meta.get("duration_s") or 1e9]
        texty = [fr["t"] for fr in I._ocr(store, h) if fr["lines"]] + [f["t"] for f in frames]
        added = 0
        for a, b in zip(bounds, bounds[1:]):
            if added >= cover_scenes:
                break
            if any(a <= t < b for t in texty):
                continue
            k = next((k for k in kfs if a <= k["t"] < b), None)
            if k:
                frames.append({"t": k["t"], "why": "scene with no on-screen text", "res": "small"})
                added += 1
    names = [c.get("name") for c in item.get("copies", []) if c.get("name")][:1]
    return {"md5": h, "name": names[0] if names else None, "duration_s": meta.get("duration_s"),
            "language": (_read(d / "transcript.json", {}) or {}).get("language"),
            "scenes": len(cuts) + 1, "transcript": transcript, "on_screen": ocr_lines, "frames": frames}


def pack_tokens(p: dict, w: int = 1080, h: int = 1920) -> dict:
    txt = p["transcript"] + "\n" + "\n".join(p["on_screen"])
    t_text = text_tokens(txt) + 60  # header fields
    t_img = sum(IMG_SMALL_TOK if f["res"] == "small" else image_tokens(w, h) for f in p["frames"])
    return {"text": t_text, "images": t_img, "total": t_text + t_img}


def _cost(tin: int, tout: int, tier: str) -> float:
    pi, po = PRICES[tier]
    return tin / 1e6 * pi + tout / 1e6 * po


def benchmark(items: dict, store: Path, passes: int = 5, models: int = 2, verify_share: float = 0.1,
              already_analysed: set | None = None, cover_scenes: int = 6) -> dict:
    """Compare three workflows on the same items.

    naive: every uploaded copy sent whole, once per analysis pass, to each of `models` models.
    whole-once: each unique video sent whole once to one model (a fair, simpler baseline).
    optimised: one structured extraction per unique, not-yet-analysed video from its pack on the routine tier,
               passes answered from the extraction and search, plus a strong-tier check on `verify_share` of items.
    Costs for naive and whole-once use the strong tier, so the model-routing saving is shown separately.
    """
    already_analysed = already_analysed or set()
    vids = {h: it for h, it in items.items() if it.get("mime", "").startswith("video/") and (store / h / "meta.json").exists()}
    rows, A, B, C = [], dict(calls=0, tin=0, tout=0), dict(calls=0, tin=0, tout=0), dict(calls=0, tin=0, tout=0)
    cov_scenes = cov_hit = 0
    cov_f_scenes = cov_f_hit = 0  # only videos whose frames were extracted
    missed = {"short_shot_under_1_5s": 0, "outro_last_4s": 0, "other": 0}
    for h, it in sorted(vids.items()):
        meta = _read(store / h / "meta.json", {})
        dur = meta.get("duration_s") or 0
        uploads = max(1, sum(1 for c in it.get("copies", []) if c.get("kind") == "drive")) or 1
        whole = math.ceil(dur * VIDEO_TOK_PER_S)
        A["calls"] += uploads * passes * models
        A["tin"] += whole * uploads * passes * models
        A["tout"] += OUT_TOK_PER_EXTRACTION * uploads * passes * models
        B["calls"] += 1
        B["tin"] += whole
        B["tout"] += OUT_TOK_PER_EXTRACTION
        p = pack(store, h, it, cover_scenes=cover_scenes)
        pt = pack_tokens(p, meta.get("width") or 1080, meta.get("height") or 1920)
        if h not in already_analysed:
            C["calls"] += 1
            C["tin"] += pt["total"]
            C["tout"] += OUT_TOK_PER_EXTRACTION
        # visual coverage: share of scenes whose content reaches the pack as on-screen text or a frame
        cuts = [0.0] + (_read(store / h / "scenes.json", {}) or {}).get("cuts_s", []) + [dur]
        ocr_t = [fr["t"] for fr in I._ocr(store, h) if fr["lines"]] + [f["t"] for f in p["frames"]]
        has_frames = (store / h / "keyframes.json").exists()
        for a, b in zip(cuts, cuts[1:]):
            hit = any(a <= t < b for t in ocr_t)
            cov_scenes += 1
            cov_hit += hit
            if has_frames:
                cov_f_scenes += 1
                cov_f_hit += hit
                if not hit:
                    missed["short_shot_under_1_5s" if b - a < 1.5 else "outro_last_4s" if a >= dur - 4 else "other"] += 1
        rows.append({"md5": h, "duration_s": dur, "uploads": uploads, "whole_tokens": whole,
                     "pack_text_tokens": pt["text"], "pack_image_tokens": pt["images"], "pack_frames": len(p["frames"])})
    ver = math.ceil(len(vids) * verify_share)
    avg_pack = (C["tin"] / C["calls"]) if C["calls"] else 0
    V = dict(calls=ver, tin=math.ceil(avg_pack * ver), tout=OUT_TOK_PER_EXTRACTION * ver)
    res = {
        "videos": len(vids),
        "uploads": sum(r["uploads"] for r in rows),
        "audio_hours": round(sum(r["duration_s"] for r in rows) / 3600, 2),
        "naive": {**A, "usd": round(_cost(A["tin"], A["tout"], "strong"), 2)},
        "whole_once": {**B, "usd": round(_cost(B["tin"], B["tout"], "strong"), 2)},
        "optimised": {"extract": {**C, "usd": round(_cost(C["tin"], C["tout"], "routine"), 4)},
                      "verify": {**V, "usd": round(_cost(V["tin"], V["tout"], "strong"), 4)}},
        "optimised_same_tier_usd": round(_cost(C["tin"], C["tout"], "strong") + _cost(V["tin"], V["tout"], "strong"), 4),
        "visual_coverage": {"scenes": cov_scenes, "with_text_or_frame": cov_hit,
                            "share": round(cov_hit / cov_scenes, 3) if cov_scenes else None,
                            "videos_with_frames": sum(1 for r in rows if (store / r["md5"] / "keyframes.json").exists()),
                            "share_where_frames_exist": round(cov_f_hit / cov_f_scenes, 3) if cov_f_scenes else None,
                            "missed_where_frames_exist": missed},
        "assumptions": {"passes": passes, "models": models, "verify_share": verify_share,
                        "video_tok_per_s": VIDEO_TOK_PER_S, "chars_per_tok": CHARS_PER_TOK,
                        "out_tok_per_extraction": OUT_TOK_PER_EXTRACTION, "prices_usd_per_mtok": PRICES},
    }
    o_tin = C["tin"] + V["tin"]
    o_calls = C["calls"] + V["calls"]
    res["optimised"]["total"] = {"calls": o_calls, "tin": o_tin,
                                 "usd": round(res["optimised"]["extract"]["usd"] + res["optimised"]["verify"]["usd"], 4)}
    for base in ("naive", "whole_once"):
        b = res[base]
        res[f"saving_vs_{base}"] = {
            "input_tokens_pct": round(100 * (1 - o_tin / b["tin"]), 1) if b["tin"] else None,
            "calls_pct": round(100 * (1 - o_calls / b["calls"]), 1) if b["calls"] else None,
            "usd_pct": round(100 * (1 - res["optimised"]["total"]["usd"] / b["usd"]), 2) if b["usd"] else None,
        }
    return {"summary": res, "rows": rows}
