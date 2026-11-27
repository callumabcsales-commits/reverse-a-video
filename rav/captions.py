"""One-word captions: words and times from REA's local recogniser (SenseVoice, run on the vocal stem REA
separated), read at word level from the recogniser's token timestamps; the on-screen style measured from the
caption rows REA's OCR found. Writes captions.json. Runs inside the engine's .venv."""
import json
import re
import statistics
import sys
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rav.common import say  # noqa: E402

from rea_video.speech import SR, _stretches, ensure_models, extract_audio  # noqa: E402


def norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower())


def asr_words(vocals: Path) -> list[dict]:
    """[{t0, t1, text}] for every spoken word. A SenseVoice token starting with '▁' starts a new word."""
    import sherpa_onnx

    model, tokens, vad = ensure_models()
    rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model), tokens=str(tokens), num_threads=4,
                                                        use_itn=True, language="en")
    x = extract_audio(str(vocals), SR)
    words = []
    for start, samples in _stretches(x, vad):
        st = rec.create_stream()
        st.accept_waveform(SR, samples)
        rec.decode_stream(st)
        toks, ts = list(st.result.tokens), list(st.result.timestamps)
        end = start + len(samples) / SR
        cur = None
        for tok, t in zip(toks, ts):
            if tok.startswith("<|"):
                continue
            if tok[:1] in (" ", "▁") or cur is None:  # SenseVoice marks a word start with a leading space
                if cur:
                    words.append(cur)
                cur = {"t0": round(start + t, 3), "text": tok.lstrip(" ▁")}
            else:
                cur["text"] += tok
        if cur:
            words.append(cur)
        for i, w in enumerate(words):  # a word lasts until the next word starts (or its stretch ends)
            if "t1" not in w:
                nxt = words[i + 1]["t0"] if i + 1 < len(words) else end
                w["t1"] = round(min(nxt, end), 3)
    return [w for w in words if norm(w["text"])]


def caption_band(rows: list, spoken: set) -> dict:
    """The caption style, from single-word OCR rows whose word was also spoken: their centre height, line height
    and fill. Those rows are the burned-in one-word captions."""
    hits = [r for r in rows if len(r["text"].split()) == 1 and norm(r["text"]) in spoken and r.get("bbox")]
    if not hits:
        return {}
    ys = [r["bbox"][1] + r["bbox"][3] / 2 for r in hits]
    y = statistics.median(ys)
    band = [r for r, yy in zip(hits, ys) if abs(yy - y) < 0.09]  # a reel can move its captions between a few heights
    heights = sorted(round(r["bbox"][1] + r["bbox"][3] / 2, 3) for r in band)
    groups = [[heights[0]]]
    for h in heights[1:]:  # heights closer than 1.2% of the frame are one band
        (groups[-1].append(h) if h - groups[-1][-1] < 0.012 else groups.append([h]))
    bands = [{"y_center": round(statistics.median(g), 4), "rows": len(g)} for g in groups if len(g) >= 2]
    return {"y_center": round(y, 4), "bands": bands, "line_height": round(statistics.median(r["bbox"][3] for r in band), 4),
            "fill": statistics.mode([r.get("style", {}).get("fill", "#ffffff") for r in band]),
            "rows_used": len(band), "_band": band}


class Words(set):
    """A plain English word list (macOS /usr/share/dict/words) that also knows common endings ("things", "made",
    "going", "it's"): the list holds base forms only."""
    def __contains__(self, w) -> bool:
        w = str(w).lower().replace("'", "")
        if set.__contains__(self, w):
            return True
        for end, back in (("s", ""), ("es", ""), ("ies", "y"), ("ed", ""), ("ed", "e"), ("d", ""), ("ing", ""), ("ing", "e"),
                          ("ly", ""), ("er", ""), ("est", ""), ("nt", ""), ("ll", ""), ("re", ""), ("ve", "")):
            if w.endswith(end) and len(w) - len(end) >= 3 and set.__contains__(self, w[: -len(end)] + back):
                return True
        return False


def load_words() -> set:
    f = Path("/usr/share/dict/words")
    return Words(ln.strip().lower() for ln in f.read_text(errors="ignore").splitlines()) if f.exists() else Words()


def screen_text_by_shot(d: Path) -> list:
    """[((start, end), [words])]: the text the effects sheet saw printed in each shot (labels, titles), a second
    source of on-screen spellings where OCR missed them."""
    eff, tasks = d / "effects.json", d / "review_tasks.json"
    if not eff.exists() or not tasks.exists():
        return []
    times = {s["id"]: (s["start"], s["end"]) for s in json.loads(tasks.read_text())["shots"]}
    out = []
    for s in json.loads(eff.read_text()).get("shots", []):
        texts = [x for ly in s.get("layers", []) if ly.get("kind") != "caption" for x in str(ly.get("text") or "").split()]
        if s.get("id") in times and texts:
            out.append((times[s["id"]], texts))
    return out


def yc(r: dict) -> float:
    return round(r["bbox"][1] + r["bbox"][3] / 2, 4)


def look(r: dict) -> dict:
    """Where and how big this word was on screen, from its OCR row: reels change caption size, place and colour from
    shot to shot, so each word carries its own (x, y = centre, h = line height, as fractions; fill)."""
    return {"x": round(r["bbox"][0] + r["bbox"][2] / 2, 4), "y": yc(r), "h": round(r["bbox"][3], 4),
            "fill": r.get("style", {}).get("fill", "#ffffff")}


def main(run: str) -> None:
    d = Path(run)
    words = asr_words(d / "stems" / "vocals.wav")
    rows = json.loads((d / "packaging" / "timeline.json").read_text()).get("text", [])
    style = caption_band(rows, {norm(w["text"]) for w in words})
    band = style.pop("_band", [])
    # 1. the same word seen on screen near the time it was said: its on-screen times, text and height win
    used = set()
    for w in words:
        for i, r in enumerate(band):
            if i not in used and norm(r["text"]) == norm(w["text"]) and abs(r["t0"] - w["t0"]) < 0.6:
                w.update(shown=[r["t0"], r["t1"]], display=r["text"].strip(), **look(r))
                used.add(i)
                break
    dictionary = load_words()
    # 2. a caption on screen at a word's moment that matched nothing: the recogniser misheard it; the screen wins
    single = [r for r in rows if len(r["text"].split()) == 1 and r.get("bbox") and band
              and any(abs(yc(r) - b["y_center"]) < 0.02 for b in style.get("bands", []))]
    taken = {id(band[i]) for i in used}
    for w in words:
        if "shown" in w:
            continue
        near = [r for r in single if id(r) not in taken and abs(r["t0"] - w["t0"]) < 0.35
                and SequenceMatcher(None, norm(r["text"]), norm(w["text"])).ratio() >= 0.5  # a mishearing, not another word
                and (norm(w["text"]) not in dictionary or norm(r["text"]).startswith(norm(w["text"])))]
        if near:
            r = min(near, key=lambda r: abs(r["t0"] - w["t0"]))
            w.update(shown=[r["t0"], r["t1"]], display=r["text"].strip(), **look(r), heard=w["text"], text_from="screen")
            taken.add(id(r))
    # 2b. a word still unmatched that is close in spelling to any text on screen nearby (a label, a title): the
    #     recogniser misheard a word the reel also prints ("rehb," -> "Rehook"); take the spelling, keep the timing
    #     Only for a word that is not a real word (a real word like "step" is never swapped for a label like "Stakes").
    shot_text = screen_text_by_shot(d)
    for w in words:
        if "shown" in w or w.get("text_from") or norm(w["text"]) in dictionary or len(norm(w["text"])) < 3:
            continue
        cands = [x for r in rows if r.get("text") and abs(r["t0"] - w["t0"]) < 0.8 for x in r["text"].split()]
        cands += [x for (a, b), texts in shot_text if a - 0.1 <= w["t0"] <= b + 0.1 for x in texts]
        cands = [x for x in cands if norm(x) and norm(x) != norm(w["text"])
                 and SequenceMatcher(None, norm(x), norm(w["text"])).ratio() >= 0.6]
        if cands:
            best = max(cands, key=lambda x: SequenceMatcher(None, norm(x), norm(w["text"])).ratio())
            tail = w["text"][len(w["text"].rstrip(".,!?;:")):]  # keep the spoken punctuation
            w.update(display=best.strip(".,!?;:'\"“”") + tail, heard=w["text"], text_from="screen_text")
    # 3. every other word sits at the height of the nearest caption seen on screen
    seen = sorted((w["t0"], {k: w[k] for k in ("x", "y", "h", "fill")}) for w in words if "y" in w)
    for w in words:
        w.setdefault("display", w["text"])
        tail = w["text"][len(w["text"].rstrip(".,!?;:")):]  # the screen dropped punctuation the speech has
        if tail and not w["display"].endswith(tail):
            w["display"] = w["display"].rstrip(".,!?;:") + tail
        if "y" not in w and seen:  # not read on screen: take the nearest seen word's place and size, and say so
            w.update(min(seen, key=lambda s: abs(s[0] - w["t0"]))[1], look_from="nearest seen word")
    # 4. final on/off per word: on when it appears, held until the next word appears (no blink between words);
    #    a word before a real pause (> 1.5 s) leaves when it was last seen or said
    for i, w in enumerate(words):
        w["on"] = round(w["shown"][0] if "shown" in w else w["t0"], 3)
    for i, w in enumerate(words):
        nxt = words[i + 1]["on"] if i + 1 < len(words) else None
        end = w["shown"][1] if "shown" in w else w["t1"]
        w["off"] = round(nxt if nxt is not None and nxt - w["on"] <= 1.5 else max(end, w["on"] + 0.25), 3)
        if w["off"] <= w["on"]:
            w["off"] = round(w["on"] + 0.08, 3)
    out = {"source": "REA SenseVoice (local) on stems/vocals.wav, word times from token timestamps; on-screen text, "
                     "times and heights from OCR caption rows where seen",
           "style": style, "words": words}
    (d / "captions.json").write_text(json.dumps(out, indent=1))
    fixed = sum(bool(w.get("text_from")) for w in words)
    say(f"ok   captions: {len(words)} words, {sum('shown' in w for w in words)} matched to on-screen captions "
        f"({fixed} corrected from the screen), heights {[b['y_center'] for b in style.get('bands', [])]}, "
        f"line height={style.get('line_height')}")


if __name__ == "__main__":
    main(sys.argv[1])
