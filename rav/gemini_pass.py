"""The Gemini pass: Gemini (not Claude) watches the video and writes
  (a) review_answers.json in REA's format, so every shot is labelled from the picture, and
  (b) effects.json + effects.md, an effects sheet per shot: its layers, 3D or flat, texture, glow, light,
      colours, camera moves, and how every element enters and leaves.
Runs inside the engine's .venv (it reuses REA's own Gemini client)."""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rav.common import GEMINI_MODEL, load_env, say  # noqa: E402

from rea_video.classify import LABELS  # noqa: E402
from rea_video.gemini import GeminiClient, GeminiError  # noqa: E402
from rea_video.narrative import ROLES  # noqa: E402
from rea_video.review import ASSET_KINDS, IMAGE_SOURCES  # noqa: E402

CHUNK_S = 24.0  # effects clips stay under 30 s so Gemini samples them at 10 frames a second
LAYER_KINDS = ("background", "code_graphic", "3d_object", "textured_image", "filmed_person", "film_clip", "screen_recording",
               "photo", "caption")

REVIEW_PROMPT = """You are reviewing a short vertical video, shot by shot. The shot list below was cut by a tool
(times in seconds). For EVERY shot, judge how its picture was made, from what you see and hear.

Labels (give a probability for each that applies; they must sum to 1):
{labels}
Meanings: live_action = filmed with a camera; code_render = graphics built in code or a motion template
(text, vector shapes, glows, flat or pseudo-3D UI); cg_3d = a real 3D render with lit, shaded objects;
screen_capture = a screen recording; still_motion = a photo or still image panned or zoomed; ai_video = generated
video; film_footage = a clip from a film or TV show; static_hold = a frozen frame.
Many shots stack layers (for example graphics in the top area and a filmed person in a rounded panel below).
Label by what covers most of the frame, and say in "description" exactly which layers are where.

Per shot return: id, label_probs, image_source (one of {sources}), evidence (2-4 short visual facts),
description (what is on screen, each layer and its position, colours, how things move),
embedded_assets (real material inside the picture: kind one of {assets}, description, is_real_material),
narrative (role one of {roles}; point = one sentence on the point the shot makes, without names),
overlay_text (the words added in post: captions, titles, labels; not text that is part of a filmed screen).
Also return top-level "story": {{"summary", "hook", "highlights": [2-4 items]}}.

Shot list (id, start-end, the tool's text read on screen):
{shots}

Return JSON only: {{"shots": [...], "story": {{...}}}}."""

EFFECTS_PROMPT = """This clip is {t0:.2f}s to {t1:.2f}s of a vertical {w}x{h} video (clip time 0 = video time {t0:.2f}s).
Write an effects sheet so a motion designer can rebuild every shot exactly. Describe only what you can see.
Never guess an element that is not on screen, never assume a fact, and never give a speed or angle as a number
(those are measured from the pixels separately); put anything you cannot make out in "unclear".

Shots in this clip (video times):
{shots}
Measured text on screen in this span (video times, bbox = x, y, w, h as fractions of the frame):
{text}

Return one entry for EVERY shot listed above, in order, even short ones. For each shot return:
- id: copied exactly from the list above (e.g. "shot_018"); never renumber
- start: the shot's start in video seconds, as listed
- layers: every visible element, top to bottom. Each layer:
  name; kind (one of {kinds}); region [x, y, w, h] as fractions of the frame;
  depth ("3d" = lit, shaded, has volume or perspective; "flat" = 2D). Look closely at every object's surface:
  a glowing shape with shading across its width, highlights, an inner pattern or a bevel is "3d" even when it is
  a simple outline; a playing card, chip or device with lighting is "3d"; only plain strokes and fills are "flat";
  material (what it looks made of: neon tube, glossy plastic, paper, metal, glass, plain vector);
  texture (surface detail such as dots, pattern, noise, grain, or "none");
  inside (what is drawn or moving inside the shape, named precisely, e.g. "white line drawings of molecules", or "empty");
  outline (the edge line: colour and how thick relative to the shape, e.g. "thin bright white-pink edge on both sides",
           or "none");
  angle (how the element faces the viewer, in words: "flat to the screen", "tipped back, lying nearly flat",
         "turned left"; no degrees);
  The full-frame backdrop is kind "background" (describe its colour, pattern and any vignette or glow);
  captions (one or a few spoken words shown at a time) are kind "caption", one layer per shot, text = the words shown;
  an emoji or emoji-style sticker (e.g. a money bag, fire, a stack of cash drawn in the phone's emoji style) gets
  "emoji" in its name and material = "emoji", whatever its shading;
  glow (colour and strength, or "none"); light (direction, highlights, shadows, or "none");
  colours (hex values you see); text (exact words, or "");
  enter {{"t": video seconds, "how": cut|fade|scale|slide|draw|type|wipe|blur|mask|already_on, "from": where or what size it starts,
          "duration_s", "feel": snappy|smooth|bouncy|linear}};
  during (what it does while on screen: drift, rotate, pulse, follows the camera, nothing);
  leave {{"t", "how", "to", "duration_s"}} (use "stays_past_shot" if it carries into the next shot)
- camera: the move of the whole picture (static|push_in|pull_out|pan|tilt|orbit|track_along|zoom_through), with from/to framing and timing
- transition_in and transition_out: how this shot starts and ends (cut, match cut, zoom through, wipe ...)
- unclear: list of things you could not make out

Return JSON only: {{"shots": [...]}}."""


def _shot_rows(tasks: dict, text_rows: list, t0: float = 0, t1: float = 1e9) -> str:
    rows = []
    for s in tasks["shots"]:
        if s["end"] <= t0 or s["start"] >= t1:
            continue
        said = (s.get("said") or "").replace("\n", " ")[:160]
        rows.append(f'{s["id"]} {s["start"]:.2f}-{s["end"]:.2f} text: "{said}"')
    return "\n".join(rows)


def _text_rows(text_rows: list, t0: float, t1: float) -> str:
    out = []
    for r in text_rows:
        if r["t1"] <= t0 or r["t0"] >= t1:
            continue
        bb = ", ".join(f"{v:.3f}" for v in r.get("bbox", []))
        out.append(f'{r["t0"]:.1f}-{r["t1"]:.1f} "{r["text"]}" bbox [{bb}] {r.get("style_zh") or ""}')
    return "\n".join(out[:120]) or "(none)"


def _clip(video: Path, t0: float, t1: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-i", str(video), "-t", f"{t1 - t0:.3f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", str(out)], check=True)
    return out


def ask(client: GeminiClient, d: Path, part: str, prompt: str, media: list, max_tokens: int = 60000) -> dict:
    """One Gemini call, saved to gemini/<part>.json the moment it returns, so a rerun resumes instead of paying
    again. A spend-cap refusal stops at once (waiting will not clear it); other refusals are retried twice."""
    import hashlib
    cache = d / "gemini" / f"{part}.json"
    sig = hashlib.sha256((client.model + prompt).encode()).hexdigest()[:16]  # a changed prompt or model is a new question
    if cache.exists():
        old = json.loads(cache.read_text())
        if old.get("_prompt_sig") == sig:
            say(f"     {part}: reused from an earlier run")
            return old
    for attempt, wait in enumerate((30, 90, None)):
        try:
            got = client.ask_json(prompt, media, max_tokens=max_tokens)
            break
        except GeminiError as e:
            msg = str(e)
            if "spend" in msg.lower() and "cap" in msg.lower():
                sys.exit(f"error: Gemini refused: the Google project hit its monthly spending cap. Raise the cap in "
                         f"Google AI Studio (billing) or wait, then run the same command again: finished parts are kept.")
            if wait is None or not any(c in msg for c in ("429", "500", "503", "504")):
                raise
            say(f"     {part}: Gemini busy ({msg[:60]}), retrying in {wait} s")
            time.sleep(wait)
    cache.parent.mkdir(exist_ok=True)
    got["_prompt_sig"] = sig
    cache.write_text(json.dumps(got, ensure_ascii=False, indent=1))
    return got


def review(client: GeminiClient, d: Path, tasks: dict, video: Path) -> dict:
    prompt = REVIEW_PROMPT.format(labels=", ".join(LABELS), sources="|".join(IMAGE_SOURCES), assets="|".join(ASSET_KINDS),
                                  roles="|".join(ROLES), shots=_shot_rows(tasks, []))
    media = [(video, "video/mp4")]
    if (d / "storyboard.jpg").exists():
        media.append((d / "storyboard.jpg", "image/jpeg"))
    got = ask(client, d, "review", prompt, media)
    return merge_review(d, got, f"gemini ({client.model})")


def review_prompt(tasks: dict) -> str:
    return REVIEW_PROMPT.format(labels=", ".join(LABELS), sources="|".join(IMAGE_SOURCES), assets="|".join(ASSET_KINDS),
                                roles="|".join(ROLES), shots=_shot_rows(tasks, []))


def merge_review(d: Path, got: dict, by: str) -> dict:
    """A reviewer's {"shots": [...], "story": {...}} into REA's answer template."""
    tpl = d / "review_answers.blank.json"  # `rea-video review` writes the blank template as review_answers.json
    if not tpl.exists():
        tpl.write_text((d / "review_answers.json").read_text())
    blank = json.loads(tpl.read_text())
    by_id = {s.get("id"): s for s in got.get("shots", []) if isinstance(s, dict)}
    for s in blank["shots"]:
        a = by_id.get(s["id"])
        if not a:
            continue
        for k in ("label_probs", "image_source", "evidence", "description", "embedded_assets", "narrative", "overlay_text"):
            if k in a:
                s[k] = a[k]
    blank["by"] = by
    if isinstance(got.get("story"), dict):
        blank["story"] = got["story"]
    answered = sum(1 for s in blank["shots"] if s.get("label_probs"))
    say(f"ok   review: {by} labelled {answered} of {len(blank['shots'])} shots")
    return blank


def chunks_of(tasks: dict) -> list:
    chunks, cur = [], []
    for s in tasks["shots"]:  # whole shots per chunk, about CHUNK_S long
        if cur and s["end"] - cur[0]["start"] > CHUNK_S:
            chunks.append(cur)
            cur = []
        cur.append(s)
    if cur:
        chunks.append(cur)
    return chunks


def text_rows_of(d: Path) -> list:
    f = d / "packaging" / "timeline.json"
    return json.loads(f.read_text()).get("text", []) if f.exists() else []


def effects(client: GeminiClient, d: Path, tasks: dict, video: Path, size: tuple[int, int]) -> dict:
    text_rows = text_rows_of(d)
    chunks = chunks_of(tasks)
    tmp = d / "gemini"
    tmp.mkdir(exist_ok=True)
    sheet = {"model": client.model, "shots": []}
    for i, ch in enumerate(chunks, 1):
        t0, t1 = ch[0]["start"], ch[-1]["end"]
        clip = _clip(video, t0, t1, tmp / f"clip_{i:02d}.mp4")
        prompt = EFFECTS_PROMPT.format(t0=t0, t1=t1, w=size[0], h=size[1], kinds="|".join(LAYER_KINDS),
                                       shots=_shot_rows(tasks, text_rows, t0, t1), text=_text_rows(text_rows, t0, t1))
        got = ask(client, d, f"effects_{i:02d}", prompt, [(clip, "video/mp4")])
        rows = match_ids([s for s in got.get("shots", []) if isinstance(s, dict)], [s["id"] for s in ch],
                         [s["start"] for s in ch], t0)
        sheet["shots"] += rows
        miss = [s["id"] for s in ch if s["id"] not in {r["id"] for r in rows}]
        say(f"{'ok  ' if not miss else 'WARN'} effects {i}/{len(chunks)}: {t0:.1f}-{t1:.1f}s, {len(rows)} of {len(ch)} shots"
            + (f" (missing {', '.join(miss)})" if miss else ""))
    return sheet


def match_ids(rows: list, want: list, starts: list | None = None, t0: float = 0.0) -> list:
    """Gemini's rows -> this chunk's shot ids. Exact ids win; then a row's own `start` (video or clip seconds) goes to the
    shot starting nearest it; then a row numbered inside the clip ("shot_1" when the chunk starts at shot_018) goes to
    the chunk's n-th shot; leftovers fill the remaining ids in order."""
    import re
    out, used = {}, set()
    for r in rows:
        if r.get("id") in want and r["id"] not in out:
            out[r["id"]] = r
            used.add(id(r))
    if starts:
        for r in rows:
            try:
                s = float(r.get("start"))
            except (TypeError, ValueError):
                continue
            if id(r) in used:
                continue
            cands = [(abs(st - x), w) for w, st in zip(want, starts) if w not in out for x in (s, s + t0)]
            if cands and min(cands)[0] < 0.6:
                w = min(cands)[1]
                out[w] = dict(r, id=w, gemini_id=r.get("id"))
                used.add(id(r))
    for r in rows:
        if id(r) in used:
            continue
        m = re.search(r"(\d+)\s*$", str(r.get("id", "")))
        n = int(m.group(1)) if m else 0
        if 1 <= n <= len(want) and want[n - 1] not in out:
            out[want[n - 1]] = dict(r, id=want[n - 1], gemini_id=r.get("id"))
            used.add(id(r))
    free = [w for w in want if w not in out]
    for r in rows:
        if id(r) not in used and free:
            w = free.pop(0)
            out[w] = dict(r, id=w, gemini_id=r.get("id"))
    return [out[w] for w in want if w in out]


def effects_md(sheet: dict, tasks: dict) -> str:
    times = {s["id"]: (s["start"], s["end"]) for s in tasks["shots"]}
    out = [f"# Effects sheet (Gemini {sheet['model']})", "",
           "One section per shot: its layers (top to bottom), camera, transitions, and what Gemini could not make out.", ""]
    for s in sheet["shots"]:
        a, b = times.get(s["id"], (0, 0))
        out.append(f"## {s['id']} {a:.2f}-{b:.2f}s")
        cam = s.get("camera")
        out.append(f"- camera: {json.dumps(cam, ensure_ascii=False) if not isinstance(cam, str) else cam}")
        out.append(f"- in: {s.get('transition_in', '')} · out: {s.get('transition_out', '')}")
        for ly in s.get("layers", []):
            out.append(f"- **{ly.get('name', '?')}** ({ly.get('kind', '?')}, {ly.get('depth', '?')}, {ly.get('material', '')}) region {ly.get('region')}"
                       f" · text \"{ly.get('text', '')}\" · colours {ly.get('colours')} · texture {ly.get('texture')} · inside {ly.get('inside')}"
                       f" · outline {ly.get('outline')} · angle {ly.get('angle')} · glow {ly.get('glow')}"
                       f" · light {ly.get('light')} · enter {json.dumps(ly.get('enter'), ensure_ascii=False)}"
                       f" · during {ly.get('during')} · leave {json.dumps(ly.get('leave'), ensure_ascii=False)}")
        if s.get("unclear"):
            out.append(f"- unclear: {'; '.join(map(str, s['unclear']))}")
        m = s.get("measure")
        if m:
            out.append("- **targets (words; numbers come from rav/motion.py and rav/colours.py):**")
            out += [f"  - {t}" for t in (m.get("targets") or [])]
            for mv in m.get("moves") or []:
                out.append(f"  - move {mv.get('t0')}-{mv.get('t1')}s ({mv.get('ease', '')}): "
                           f"start {json.dumps(mv.get('start'), ensure_ascii=False)} -> end {json.dumps(mv.get('end'), ensure_ascii=False)}")
            for el in m.get("elements") or []:
                out.append(f"  - {el.get('name')}: texture {el.get('texture')}; ambient {json.dumps(el.get('ambient'), ensure_ascii=False)};"
                           f" glow {el.get('glow')}")
            if m.get("unclear"):
                out.append(f"  - unclear: {'; '.join(map(str, m['unclear']))}")
        out.append("")
    return "\n".join(out)


MEASURE_PROMPT = """This clip is {t0:.2f}s to {t1:.2f}s of a vertical {w}x{h} video (clip time 0 = video time {t0:.2f}s).
A motion designer will rebuild these shots and needs depth, angle and the finer touches described.
Rules: describe only what is on screen. Never guess a speed, an angle or any number you cannot read straight off the
picture, never assume a fact, never add an element; a wrong number is worse than none. Speeds and exact angles are
measured from the pixels by a separate tool, so give words for those, not numbers. Put anything you cannot judge in
"unclear". All times are VIDEO seconds.

Shots in this clip:
{shots}

For each shot return:
- id (exactly as listed) and start
- moves: one entry per camera move or angled graphic (including a graphic that just sits tilted). For each, give
  "t0" and "t1" and a "start" and "end" state, each with:
    tilt: how far the graphic plane is tipped, in words from how its parallel lines converge and how squashed it
      looks: "flat to the screen", "slightly tipped back", "clearly tipped back", "nearly lying flat"; tipped
      forward or turned left/right likewise; no degrees;
    framing: what fills the screen, in words with the visible extent (e.g. "whole loop, edges 8% from the sides",
      "tight on the right lobe and the label '3 Headfake', loop cropped by the left edge");
    far_blur: "none", "slight" or "strong" softening toward the far edge;
    scale_note: how big the main element is relative to the frame (e.g. "loop wider than the frame, both ends cut off").
  and "ease": how the move travels (fast start then long settle, linear, slow-in slow-out, overshoot and settle).
- elements: every graphic element on screen in the shot, each with:
    name; texture: what the surface is actually made of, named precisely (e.g. "white line drawings of dopamine
      molecules along the inside of a red neon tube", not "red tube"; "solid white dashes", "soft grain");
    ambient: anything that keeps moving while it is on screen (a pattern flowing along a path, a pulse, drifting
      particles, shimmer, a slow drift): {{"what", "pace" ("barely moving", "slow", "steady", "fast"; no numbers),
      "direction"}}; or null if it is still;
    glow: colour, how far it spreads in px, and whether the surface reads as soft neon or glossy/reflective.
- targets: 2-6 one-line build targets combining the above, in words (e.g. "road plane clearly tipped back, far end
  slightly soft, framed tight on '3 Headfake'", "loop interior: molecule pattern drifting slowly along the path").
- unclear: list.

Return JSON only: {{"shots": [...]}}."""


def parse_ranges(spec: list) -> list:
    out = []
    for r in spec:
        a, b = (float(x) for x in str(r).split("-", 1))
        out.append((min(a, b), max(a, b)))
    return out


def measure(client: GeminiClient, d: Path, tasks: dict, video: Path, size: tuple[int, int], ranges: list) -> None:
    """Top up the brief with depth / angle / texture / ambient-motion measurements for the shots in `ranges` only,
    saved into effects.json (shot["measure"]) and effects.md, so later rounds reuse them."""
    sheet = json.loads((d / "effects.json").read_text())
    by_id = {s["id"]: s for s in sheet["shots"]}
    tmp = d / "gemini"
    tmp.mkdir(exist_ok=True)
    done = 0
    for a, b in ranges:
        ch = [s for s in tasks["shots"] if s["end"] > a + 0.05 and s["start"] < b - 0.05]
        if not ch:
            continue
        t0, t1 = ch[0]["start"], ch[-1]["end"]
        clip = _clip(video, t0, t1, tmp / f"measure_{t0:.1f}-{t1:.1f}.mp4")
        prompt = MEASURE_PROMPT.format(t0=t0, t1=t1, w=size[0], h=size[1], shots=_shot_rows(tasks, [], t0, t1))
        got = ask(client, d, f"measure_{t0:.1f}-{t1:.1f}", prompt, [(clip, "video/mp4")])
        rows = match_ids([s for s in got.get("shots", []) if isinstance(s, dict)], [s["id"] for s in ch],
                         [s["start"] for s in ch], t0)
        for r in rows:
            if r["id"] in by_id:
                by_id[r["id"]]["measure"] = {k: r.get(k) for k in ("moves", "elements", "targets", "unclear")}
                done += 1
        say(f"ok   measured {t0:.1f}-{t1:.1f}s: {len(rows)} of {len(ch)} shots")
    (d / "effects.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1))
    (d / "effects.md").write_text(effects_md(sheet, tasks))
    say(f"ok   effects.json / effects.md now carry measurements for {done} shots")


CLAUDE_BRIEF = """# Claude review brief: {name}

You are the reviewer for this breakdown instead of Gemini. Gemini watched the video; you work from frames you pull
yourself. Answer exactly the questions below and write the JSON files named here. Do not build anything.

Video: `{video}` ({w}x{h}). Shot sheets: `shots/shot_NNN.jpg` (key frames of each shot), `shots/shot_NNN_first.jpg`,
`_last.jpg`, `storyboard.jpg`. Measured text and times: `packaging/timeline.json` (rows are quoted in the questions).
For any shot with movement or a change, pull a 10 fps strip and look at it:
`ffmpeg -v error -ss <start> -t <dur> -i {video} -vf fps=10,scale=240:-2,tile=10x1 -frames:v 1 <out>.jpg`
For colours, sizes and positions, pull a full-size frame (`ffmpeg -ss <t> -i {video} -frames:v 1 f.png`) and measure.
You cannot hear the audio: use each shot's listed on-screen text for what is said.
Work in `claude/` (strips and frames too). Return valid JSON only in each file.

## 1. Review -> `claude/review.json`

{review}

## 2. Effects sheet, one file per part -> `claude/effects_01.json` ... `claude/effects_{n:02d}.json`

Use the shot ids exactly as listed; `start` is video seconds.
{effects}
"""


def claude_brief(d: Path) -> Path:
    """Write CLAUDE-REVIEW.md: the same questions Gemini gets, for Claude to answer from frames."""
    tasks = json.loads((d / "review_tasks.json").read_text())
    b = json.loads((d / "breakdown.json").read_text())
    src = b.get("source", {})
    w, h = int(src.get("width") or 720), int(src.get("height") or 1280)
    video = next((d.parent.parent / "input").glob(f"{d.name}.mp4"), Path(tasks["video"])).resolve()
    rows = text_rows_of(d)
    parts = []
    for i, ch in enumerate(chunks_of(tasks), 1):
        t0, t1 = ch[0]["start"], ch[-1]["end"]
        q = EFFECTS_PROMPT.format(t0=t0, t1=t1, w=w, h=h, kinds="|".join(LAYER_KINDS),
                                  shots=_shot_rows(tasks, rows, t0, t1), text=_text_rows(rows, t0, t1))
        q = q.replace(f"This clip is {t0:.2f}s to {t1:.2f}s of a vertical", f"Part {i}: {t0:.2f}s to {t1:.2f}s of the vertical")
        q = q.replace(f" (clip time 0 = video time {t0:.2f}s)", "")
        parts.append(f"### Part {i:02d} -> `claude/effects_{i:02d}.json`\n\n{q}\n")
    (d / "claude").mkdir(exist_ok=True)
    out = d / "CLAUDE-REVIEW.md"
    out.write_text(CLAUDE_BRIEF.format(name=d.name, video=video, w=w, h=h, review=review_prompt(tasks),
                                       n=len(parts), effects="\n".join(parts)))
    say(f"ok   wrote {out.name}: 1 review + {len(parts)} effects parts for Claude to answer into claude/")
    return out


def claude_merge(d: Path) -> None:
    """Claude's answers (claude/*.json) -> review_answers.json, effects.json, effects.md, like the Gemini pass."""
    tasks = json.loads((d / "review_tasks.json").read_text())
    chunks = chunks_of(tasks)
    need = [d / "claude" / "review.json"] + [d / "claude" / f"effects_{i:02d}.json" for i in range(1, len(chunks) + 1)]
    missing = [p.name for p in need if not p.exists()]
    if missing:
        sys.exit(f"error: Claude's answers are missing: {', '.join(missing)} (see CLAUDE-REVIEW.md)")
    answers = merge_review(d, json.loads(need[0].read_text()), "claude (from frames)")
    (d / "review_answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1))
    sheet = {"model": "claude (from frames)", "shots": []}
    for i, ch in enumerate(chunks, 1):
        got = json.loads(need[i].read_text())
        rows = match_ids([s for s in got.get("shots", []) if isinstance(s, dict)], [s["id"] for s in ch],
                         [s["start"] for s in ch], ch[0]["start"])
        miss = [s["id"] for s in ch if s["id"] not in {r["id"] for r in rows}]
        if miss:
            say(f"WARN effects part {i}: missing {', '.join(miss)}")
        sheet["shots"] += rows
    (d / "effects.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1))
    (d / "effects.md").write_text(effects_md(sheet, tasks))
    say(f"ok   merged Claude's review and effects sheet ({len(sheet['shots'])} shots)")


def main(run: str, mode: str = "gemini") -> None:
    load_env()
    d = Path(run)
    if mode == "claude-brief":
        claude_brief(d)
        return
    if mode == "claude-merge":
        claude_merge(d)
        return
    if mode.startswith("measure:"):  # measure:4.2-6.5,53.8-67.9
        tasks = json.loads((d / "review_tasks.json").read_text())
        src = json.loads((d / "breakdown.json").read_text()).get("source", {})
        video = next((d.parent.parent / "input").glob(f"{d.name}.mp4"), None) or Path(src.get("path") or tasks["video"])
        client = GeminiClient(model=GEMINI_MODEL)
        measure(client, d, tasks, video, (int(src.get("width") or 720), int(src.get("height") or 1280)),
                parse_ranges(mode.split(":", 1)[1].split(",")))
        return
    tasks = json.loads((d / "review_tasks.json").read_text())
    video = Path(tasks["video"]) if Path(tasks["video"]).is_absolute() else (d / tasks["video"]).resolve()
    if not video.exists():
        video = next(d.parent.parent.glob(f"input/{d.name}.mp4"), video)
    b = json.loads((d / "breakdown.json").read_text())
    src = b.get("source", {})
    size = (int(src.get("width") or 720), int(src.get("height") or 1280))
    client = GeminiClient(model=GEMINI_MODEL)
    say(f"     Gemini model: {client.model}")
    answers = review(client, d, tasks, video)
    (d / "review_answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1))
    sheet = effects(client, d, tasks, video, size)
    (d / "effects.json").write_text(json.dumps(sheet, ensure_ascii=False, indent=1))
    (d / "effects.md").write_text(effects_md(sheet, tasks))
    say(f"ok   wrote review_answers.json, effects.json, effects.md ({len(sheet['shots'])} shots)")
    # depth, angle, texture and ambient-motion targets for the whole reel, part by part
    measure(client, d, tasks, video, size, [(ch[0]["start"], ch[-1]["end"]) for ch in chunks_of(tasks)])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "gemini")
