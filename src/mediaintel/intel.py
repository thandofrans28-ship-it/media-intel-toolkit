"""Turning processed media into searchable, checkable intelligence.

- search index: SQLite FTS5 over transcript segments, OCR lines and analyst notes, each row keeps md5 + timestamp
- resources: a curated, de-duplicated list (resources.json) matched against speech and on-screen text,
  with aliases for the ways speech recognition mishears names ("Cloud Code" for Claude Code)
- quality: finds common transcript defects (language drift, repetition loops, near-empty speech)
- reconcile: matches outputs made earlier by other agents (Claude Code, Gemini, Codex, laptop scripts)
  to registry items by hash, file name, platform id or transcript text, without trusting file names alone
- status: one ladder per item, from Indexed to Independently verified

Nothing here calls a network service or a model; it only reads what the pipeline already stored.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

LADDER = ["Indexed", "Frames extracted", "Transcribed", "Technically analysed", "Resources validated",
          "Implementation mapped", "Implemented", "Independently verified"]


def _segments(store: Path, h: str) -> list[dict]:
    """Transcript segments with recorded corrections applied. The original transcript.json is never edited;
    corrections.json holds region replacements, each with its own provenance."""
    f = store / h / "transcript.json"
    if not f.exists():
        return []
    segs = json.loads(f.read_text(encoding="utf-8"))["segments"]
    cf = store / h / "corrections.json"
    if cf.exists():
        for c in json.loads(cf.read_text(encoding="utf-8")).get("regions", []):
            a, b = c["region"]
            segs = [s for s in segs if s["end"] <= a or s["start"] >= b] + c["segments"]
        segs.sort(key=lambda s: s["start"])
    return segs


def add_region_correction(store: Path, h: str, fix: dict, why: str) -> dict:
    """Record a re-transcribed region (e.g. tiny with language forced) without touching the original."""
    cf = store / h / "corrections.json"
    data = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {"md5": h, "regions": []}
    data["regions"] = [r for r in data["regions"] if r["region"] != fix["region"]]
    data["regions"].append({"region": fix["region"], "why": why,
                            "how": {k: fix.get(k) for k in ("model", "language_forced", "window_s", "seconds", "peak_rss_mb")},
                            "segments": fix["segments"]})
    cf.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return data


def _ocr(store: Path, h: str) -> list[dict]:
    f = store / h / "ocr.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


# ---------------------------------------------------------------- search

SCHEMA = "CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(md5 UNINDEXED, t UNINDEXED, source UNINDEXED, text, tokenize='trigram')"


def index_rows(store: Path, h: str):
    """Every searchable row for one item: transcript segments (with corrections), OCR frames, analyst notes.
    The full build and the incremental update both use this, so they can't drift apart."""
    for s in _segments(store, h):
        yield (h, s["start"], "speech", s["text"])
    for fr in _ocr(store, h):
        txt = " | ".join(x["text"] for x in fr["lines"])
        if txt:
            yield (h, fr["t"], "ocr", txt)
    nf = store / h / "notes.json"
    if nf.exists():
        for x in json.loads(nf.read_text(encoding="utf-8")).get("notes", []):
            yield (h, None, "notes", x)


def build_index(reg_items: dict, store: Path, db: Path) -> dict:
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute(SCHEMA)
    n = {"speech": 0, "ocr": 0, "notes": 0}
    for h in reg_items:
        for row in index_rows(store, h):
            con.execute("INSERT INTO docs VALUES (?,?,?,?)", row)
            n[row[2]] += 1
    con.commit()
    con.close()
    return n


def search(db: Path, query: str, limit: int = 15) -> list[tuple]:
    con = sqlite3.connect(db)
    # trigram index: substring matching, so OCR text with lost spaces ("INVERTERCHECKLIST") still matches
    # "inverter". Each word is quoted (no FTS syntax surprises); words under 3 characters can't be matched.
    words = [w for w in re.findall(r"[\w.+#/-]+", query) if len(w) >= 3]
    if not words:
        return []
    q = " ".join('"' + w.replace('"', '') + '"' for w in words)
    rows = con.execute("SELECT md5, t, source, snippet(docs, 3, '[', ']', '…', 48), bm25(docs) AS r "
                       "FROM docs WHERE docs MATCH ? ORDER BY r LIMIT ?", (q, limit)).fetchall()
    con.close()
    return rows


# ---------------------------------------------------------------- resources

def _alias_res(aliases: list[str]) -> list[re.Pattern]:
    return [re.compile(r"(?<![\w])" + re.escape(a.lower()).replace(r"\ ", r"[\s\-_.]*") + r"(?![\w])") for a in aliases]


def match_resources(reg_items: dict, store: Path, resources: list[dict]) -> dict:
    """Mentions of each resource with md5 + timestamp + snippet. Speech and OCR are kept apart, because
    on-screen text is usually the exact spelling and speech is often a mishearing."""
    pats = {r["id"]: _alias_res(r["aliases"]) for r in resources}
    found = {r["id"]: [] for r in resources}
    for h in reg_items:
        docs = [("speech", s["start"], s["text"]) for s in _segments(store, h)]
        docs += [("ocr", fr["t"], " | ".join(x["text"] for x in fr["lines"])) for fr in _ocr(store, h)]
        for rid, ps in pats.items():
            for src, t, txt in docs:
                low = txt.lower()
                if any(p.search(low) for p in ps):
                    found[rid].append({"md5": h, "t": t, "source": src, "snippet": txt[:160]})
    return found


def resource_report(resources: list[dict], found: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    reg = []
    for r in resources:
        m = found.get(r["id"], [])
        vids = sorted({x["md5"] for x in m})
        reg.append({**r, "mentioned_in": len(vids), "mentions": m})
    reg.sort(key=lambda r: (-r["mentioned_in"], r["name"].lower()))
    (out_dir / "resource_registry.json").write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding="utf-8")
    L = ["---", "title: Resource registry from the Drive video library", "type: registry",
         "source: media-pipeline transcripts + keyframe OCR", "status: OBSERVED", "---", "",
         "# Resource registry", "",
         "Built by `mi.py resources` from `intel/resources.json`. *Mentions* are counted automatically from speech",
         "and on-screen text; *Checked* says whether the claim was compared with the official source, and when.",
         "Creator claims are listed separately from what the official source says.", "",
         "| Resource | Kind | Videos | Checked | Licence | Projects | Next action |", "|---|---|---|---|---|---|---|"]
    for r in reg:
        v = r.get("verification", {})
        L.append(f"| {r['name']} | {r['kind']} | {r['mentioned_in']} | {v.get('status', 'not checked')} "
                 f"{v.get('checked', '')} | {r.get('licence') or r.get('cost') or '?'} | {', '.join(r.get('projects', []))} | "
                 f"{r.get('next_action', '')} |")
    L += ["", "## Details", ""]
    for r in reg:
        L += [f"### {r['name']}", ""]
        for k, lab in [("official_source", "Official source"), ("what", "What it is (official)"),
                       ("creator_claims", "Creator claims (not checked unless stated)"),
                       ("verified_facts", "Checked against the official source"), ("limitations", "Limits and risks"),
                       ("requirements", "Install and hardware"), ("cost", "Cost / licence"),
                       ("benefit", "Benefit for Frans"), ("complexity", "Complexity")]:
            if r.get(k):
                val = r[k] if isinstance(r[k], str) else "; ".join(r[k])
                L.append(f"- **{lab}:** {val}")
        ev = sorted({(x["md5"][:8], round(x["t"] or 0)) for x in r["mentions"]})[:6]
        if ev:
            L.append("- **Evidence:** " + ", ".join(f"`{a}` at {b}s" for a, b in ev))
        L.append("")
    (out_dir / "RESOURCES.md").write_text("\n".join(L), encoding="utf-8")


_HINT = re.compile(r"(?:github\.com/[\w.-]+/[\w.-]+|huggingface\.co/[\w.-]+(?:/[\w.-]+)?|\b[\w-]+\.(?:dev|ai|io|app|so)\b)", re.I)


def ocr_hints(reg_items: dict, store: Path) -> list[dict]:
    """Repo and site names read off the screen. OCR spelling is usually exact where speech is not,
    but a hint is only a lead: check the address before linking or installing anything."""
    seen = {}
    for h in reg_items:
        for fr in _ocr(store, h):
            for ln in fr["lines"]:
                for m in _HINT.findall(ln["text"].replace(" ", "")):
                    k = m.lower().rstrip(".")
                    if "tiktok" not in k:
                        seen.setdefault(k, []).append((h, fr["t"]))
    return [{"hint": k, "videos": len({h for h, _ in v}), "first": f"{v[0][0][:8]}@{v[0][1]}s"}
            for k, v in sorted(seen.items(), key=lambda kv: (-len(kv[1]), kv[0]))]


# Mishearings seen in these transcripts -> official spelling. Evidence for each: the official page in
# resources.json, or the same video's on-screen text. Applied only as suggestions, never to the transcript.
ASR_FIXES = {
    "remoshing": "Remotion", "cacoro": "Kokoro", "cocaro": "Kokoro", "polyhaving": "Poly Haven", "poly having": "Poly Haven",
    "miximo": "Mixamo", "sprite forage": "Sprite Forge", "a step 1.5": "ACE-Step 1.5", "g-snap": "GSAP",
    "hicksfield": "Higgsfield", "hixfield": "Higgsfield", "higgs field": "Higgsfield", "grenola": "Granola", "b-heave": "Beehiiv",
    "a.h. refs": "Ahrefs", "cloud code": "Claude Code", "cloud desktop": "Claude Desktop", "clod": "Claude",
    "stigman": "Stickman", "pokog": "Pocock", "sculpta": "Sculta", "goodo": "Godot", "cling": "Kling",
    "integrality": "Antigravity", "anti-gravity": "Antigravity", "chagy beauty": "ChatGPT", "chat gbt": "ChatGPT",
    "codecs": "Codex", "astero": "Astra", "21st.gov": "21st.dev",
}


def name_suggestions(reg_items: dict, store: Path) -> list[dict]:
    rows = []
    pats = {k: re.compile(r"(?<![\w])" + re.escape(k) + r"(?![\w])", re.I) for k in ASR_FIXES}
    for h in reg_items:
        ocr_text = " ".join(x["text"].lower() for fr in _ocr(store, h) for x in fr["lines"])
        for s in _segments(store, h):
            for k, p in pats.items():
                if p.search(s["text"]):
                    canon = ASR_FIXES[k]
                    on_screen = "".join(canon.lower().split()) in "".join(ocr_text.split())
                    rows.append({"md5": h, "t": s["start"], "heard": k, "suggested": canon,
                                 "evidence": "same name on screen in this video" if on_screen else "official name in resources.json"})
    return rows


# ---------------------------------------------------------------- quality

_LATIN = re.compile(r"[A-Za-z]")
_LETTER = re.compile(r"[^\W\d_]")


def quality(reg_items: dict, store: Path) -> list[dict]:
    """Defects worth a re-run: speech in another script than the detected language (tiny model drifts),
    the same line repeated (decoder loop), or very little speech for a long talking video."""
    rows = []
    for h in reg_items:
        f = store / h / "transcript.json"
        if not f.exists():
            continue
        tr = json.loads(f.read_text(encoding="utf-8"))
        segs = _segments(store, h)
        if not segs:
            continue
        lang = tr.get("language")
        drift = []
        if lang == "en":
            for s in segs:
                letters = _LETTER.findall(s["text"])
                if len(letters) >= 12 and sum(bool(_LATIN.match(c)) for c in letters) / len(letters) < 0.5:
                    drift.append(s["start"])
        loops, run = [], 1
        for a, b in zip(segs, segs[1:]):
            run = run + 1 if a["text"].strip().lower() == b["text"].strip().lower() and b["text"].strip() else 1
            if run == 3:
                loops.append(b["start"])
        words = sum(len(s["text"].split()) for s in segs)
        span = max(1.0, segs[-1]["end"] - segs[0]["start"])
        issues = []
        if drift:
            issues.append(f"script drift from {drift[0]:.0f}s ({len(drift)} segments)")
        if loops:
            issues.append(f"repeated line at {loops[0]:.0f}s")
        if span > 60 and words / span < 0.6:
            issues.append(f"sparse speech ({words / span:.2f} words/s)")
        if issues:
            rows.append({"md5": h, "model": tr.get("model"), "language": lang, "issues": "; ".join(issues),
                         "action": "re-transcribe with base (or larger) and language forced to the detected one"})
    return rows


# ---------------------------------------------------------------- reconcile

_TS = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{3})")
_MD5 = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
_TIKTOK = re.compile(r"(?<![0-9a-z])v[0-9a-z]{30,34}(?![0-9a-z])")


def _text_of(p: Path) -> str:
    raw = p.read_text(encoding="utf-8", errors="ignore")
    if p.suffix.lower() == ".json":
        try:
            d = json.loads(raw)
            if isinstance(d, dict) and "segments" in d:
                return " ".join(s.get("text", "") for s in d["segments"])
            if isinstance(d, dict) and "text" in d:
                return str(d["text"])
        except json.JSONDecodeError:
            pass
    if p.suffix.lower() in (".srt", ".vtt"):
        raw = "\n".join(x for x in raw.splitlines() if x.strip() and not _TS.search(x) and not x.strip().isdigit()
                        and x.strip() != "WEBVTT")
    return raw


def _shingles(text: str, k: int = 3) -> set:
    w = re.findall(r"[a-z0-9']+", text.lower())
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))}


def reconcile(reg_items: dict, store: Path, dirs: list[Path]) -> list[dict]:
    """Match earlier outputs to items. Order of trust: md5 in the path, then platform id, then the Drive
    file name, then transcript text overlap (3-word shingles, Jaccard). A file-name match with no text
    agreement is reported as 'name only' so nobody reuses a mislabelled output by accident."""
    ours = {h: _shingles(" ".join(s["text"] for s in _segments(store, h))) for h in reg_items}
    by_pid, by_name = {}, {}
    for h, it in reg_items.items():
        mf = store / h / "meta.json"
        pid = json.loads(mf.read_text(encoding="utf-8")).get("platform_id") if mf.exists() else None
        if pid:
            by_pid[pid.split(":")[-1]] = h
        for c in it.get("copies", []):
            if c.get("name"):
                by_name[Path(c["name"]).stem.lower()] = h
    rows = []
    for d in dirs:
        for p in sorted(Path(d).rglob("*")):
            if not p.is_file() or p.suffix.lower() not in (".json", ".txt", ".srt", ".vtt", ".md"):
                continue
            path_s = str(p).lower()
            cand, how = None, None
            m = _MD5.search(path_s)
            if m and m.group(0) in reg_items:
                cand, how = m.group(0), "md5 in path"
            text = _text_of(p)
            if not cand:
                for pid in _TIKTOK.findall(path_s + " " + text[:2000].lower()):
                    if pid in by_pid:
                        cand, how = by_pid[pid], "platform id"
                        break
            if not cand:
                for stem, h in by_name.items():
                    if stem in path_s:
                        cand, how = h, "drive file name"
                        break
            sh = _shingles(text)
            best, score = None, 0.0
            if sh:
                for h, o in ours.items():
                    if o:
                        j = len(sh & o) / len(sh | o)
                        if j > score:
                            best, score = h, j
            if cand and ours.get(cand) and sh:
                agree = len(sh & ours[cand]) / len(sh | ours[cand])
                verdict = "confirmed by text" if agree >= 0.2 else ("name only" if agree < 0.05 else "weak text agreement")
                rows.append({"file": str(p), "md5": cand, "method": how, "text_jaccard": round(agree, 2), "verdict": verdict})
            elif cand:
                rows.append({"file": str(p), "md5": cand, "method": how, "text_jaccard": None, "verdict": "no text to compare"})
            elif best and score >= 0.2:
                rows.append({"file": str(p), "md5": best, "method": "transcript text", "text_jaccard": round(score, 2),
                             "verdict": "matched by text only"})
            else:
                rows.append({"file": str(p), "md5": None, "method": None, "text_jaccard": round(score, 2) if best else None,
                             "verdict": "unmatched"})
    return rows


# ---------------------------------------------------------------- status ladder

def ladder(it: dict, store: Path, res_by_item: dict, resources: dict) -> dict:
    """Each rung is checked on its own; 'level' is the highest rung reached with every rung below it."""
    st = it["stages"]
    ok = lambda s: st.get(s, {}).get("status") in ("done", "reused")  # noqa: E731
    vid = it.get("mime", "").startswith("video/")
    rids = res_by_item.get(it["md5"], set())
    rs = [resources[r] for r in rids]
    nf = store / it["md5"] / "notes.json"
    notes = json.loads(nf.read_text(encoding="utf-8")) if nf.exists() else {}
    flags = {
        "Indexed": True,
        "Frames extracted": ok("keyframes") if vid else ok("probe"),
        "Transcribed": ok("transcribe") if vid else True,
        "Technically analysed": ok("probe") and (ok("scenes") if vid else True),
        "Resources validated": bool(rs) and all(r.get("verification", {}).get("status") in ("verified", "rejected") for r in rs),
        "Implementation mapped": any(r.get("projects") for r in rs),
        "Implemented": any(r.get("implemented") for r in rs),
        "Independently verified": "full video" in notes.get("based_on", []),
    }
    level = "Indexed"
    for rung in LADDER:
        if not flags[rung]:
            break
        level = rung
    return {"level": level, **flags}


def write_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        if not rows:
            fh.write("")
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- incremental index, relevance, tasks

def update_index(store: Path, db: Path, md5s: list[str]) -> int:
    """Replace only these items' rows. Creates the index if missing. Old items are not re-read."""
    con = sqlite3.connect(db)
    con.execute(SCHEMA)
    n = 0
    for h in md5s:
        con.execute("DELETE FROM docs WHERE md5 = ?", (h,))
        for row in index_rows(store, h):
            con.execute("INSERT INTO docs VALUES (?,?,?,?)", row)
            n += 1
    con.commit()
    con.close()
    return n


def classify(store: Path, h: str, projects: dict) -> list[dict]:
    """projects: {name: [keywords]}. Scores by keyword hits in speech + on-screen text; returns matches with
    the first evidence timestamp. Keyword lists are the user's own config, so results stay explainable."""
    docs = [(s["start"], s["text"].lower()) for s in _segments(store, h)]
    docs += [(fr["t"], " ".join(x["text"] for x in fr["lines"]).lower()) for fr in _ocr(store, h)]
    res = []
    for name, kws in projects.items():
        hits = [(t, k) for t, txt in docs for k in kws if re.search(r"(?<!\w)" + re.escape(k.lower()) + r"(?!\w)", txt)]
        if hits:
            res.append({"project": name, "score": len(hits), "first_t": min(t for t, _ in hits),
                        "keywords": sorted({k for _, k in hits})})
    return sorted(res, key=lambda r: -r["score"])


def tasks_for(h: str, found: dict, resources: dict, relevance: list[dict]) -> list[dict]:
    """One task per resource mentioned in this item that has a next action and maps to a project the item is
    relevant to (or to any project if no relevance config). Tasks are suggestions for a person to accept."""
    rel = {r["project"] for r in relevance}
    out = []
    for rid, ms in found.items():
        mine = [m for m in ms if m["md5"] == h]
        r = resources.get(rid, {})
        if not mine or not r.get("next_action") or r.get("verification", {}).get("status") == "rejected":
            continue
        projs = [p for p in r.get("projects", []) if not rel or any(x.lower() in p.lower() for x in rel)]
        if r.get("projects") and not projs and rel:
            continue
        out.append({"md5": h, "resource": r.get("name", rid), "evidence_t": mine[0]["t"], "projects": projs or r.get("projects", []),
                    "action": r["next_action"], "status": "suggested"})
    return out


def ask(db: Path, store: Path, question: str, sources: int = 5, per_source: int = 3) -> list[dict]:
    """Source-linked answer without a model: the passages that best match, grouped by video, each with its
    timestamp. An agent can quote these, or pass only these to a model instead of whole transcripts."""
    rows = search(db, question, 60)
    by: dict[str, dict] = {}
    for rank, (h, t, src, snip, score) in enumerate(rows):
        g = by.setdefault(h, {"md5": h, "score": 0.0, "passages": []})
        g["score"] += 1.0 / (1 + rank)
        if len(g["passages"]) < per_source:
            g["passages"].append({"t": t, "source": src, "text": snip})
    out = sorted(by.values(), key=lambda g: -g["score"])[:sources]
    for g in out:
        card = store / g["md5"] / "card.md"
        g["title"] = card.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip() if card.exists() else g["md5"][:8]
        g["score"] = round(g["score"], 3)
    return out
