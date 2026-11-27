#!/usr/bin/env python3
"""reverse-a-video (v1): break a video down with REA Video, have Gemini review it and write an effects sheet,
time one-word captions, route every layer, and check a HyperFrames rebuild against the original.

    python3 rav.py install
    python3 rav.py fetch NAME VIDEO_URL [--audio AUDIO_URL]    # save the Apify videoUrl to input/NAME.mp4 (+ its sound)
    python3 rav.py doctor                                      # check tools, keys, GSAP and skills
    python3 rav.py breakdown input/<name>.mp4 [--name NAME]   # REA + Gemini + captions + routes + sound plan
    python3 rav.py breakdown input/<name>.mp4 --reviewer claude  # no Gemini: Claude answers CLAUDE-REVIEW.md, then
    python3 rav.py finish NAME                                 #   merge it, captions, routes, sound plan
    python3 rav.py words NAME                                 # one frame per spoken word, on contact sheets
    python3 rav.py init NAME                                  # scaffold the project (size, length, vendored GSAP)
    python3 rav.py sfx runs/NAME/hyperframes                  # fetch the sound effects into the project
    python3 rav.py check NAME [--tag v1] [--motion]            # render, compare, side by side (+ look.py / lint.mjs)
    python3 rav.py audio NAME [--tag v2] [--voice FILE]       # after the build: clean voice, Epidemic effects, mix
    python3 rav.py fork OLD NEW                                # new run from OLD's breakdown, no new analysis
    python3 rav.py measure NAME --range 53.8-67.9 ...          # Gemini depth/angle/texture/ambient targets for some shots
    python3 rav.py check NAME --tag v1 --range 53.8-67.9 ...   # shot-range round: short side-by-sides + target stills

The build itself (runs/NAME/hyperframes) is done by Claude Code with .claude/skills/rav-build/SKILL.md."""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

from rav.common import (ENGINE, ENGINE_PIN, ENGINE_REPO, HF, MOTIONMAXXING, ROOT, RUNS, VENV, die, load_env, rea, run,
                        run_dir, say)

PY = VENV / "bin" / "python"
GOOD_PY = ("python3.12", "python3.13", "python3.11", "python3.10")


# ---------- install ----------
def install(_):
    for tool in ("ffmpeg", "ffprobe", "git", "node", "npx"):
        if not shutil.which(tool):
            die(f"{tool} is missing")
    if not PY.exists():
        py = next((shutil.which(p) for p in GOOD_PY if shutil.which(p)), None) or die("need Python 3.10-3.13")
        run([py, "-m", "venv", VENV])
    if not (ENGINE / ".git").exists():
        run(["git", "clone", "--quiet", ENGINE_REPO, ENGINE])
    run(["git", "-C", ENGINE, "fetch", "--quiet", "origin"], check=False)
    run(["git", "-C", ENGINE, "checkout", "--quiet", ENGINE_PIN])
    run([PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-e", f"{ENGINE}[ocr,asr]"])
    if run([PY, "-m", "pip", "show", "opencv-python"], check=False, capture=True).returncode == 0:  # keep one OpenCV
        run([PY, "-m", "pip", "uninstall", "-q", "-y", "opencv-python"])
        run([PY, "-m", "pip", "install", "-q", "--force-reinstall", "--no-deps", "opencv-python-headless>=4.8,<5"])
    rea("--help", capture=True)
    say(f"ok   engine at {ENGINE_PIN[:10]} in .engine, environment in .venv")
    # motionmaxxing (motion eases, look.py, lint.mjs), pinned, with its GSAP swapped for ours so there is one version
    if not (MOTIONMAXXING / ".git").exists():
        run(["git", "clone", "--quiet", MM_REPO, MOTIONMAXXING])
    run(["git", "-C", MOTIONMAXXING, "fetch", "--quiet", "origin"], check=False)
    run(["git", "-C", MOTIONMAXXING, "checkout", "--quiet", "--force", MM_PIN])
    shutil.copy(ROOT / "vendor" / "gsap" / "gsap.min.js", MOTIONMAXXING / "runtime" / "vendor" / "gsap.min.js")
    say(f"ok   motionmaxxing at {MM_PIN[:10]} in .claude/skills/motionmaxxing (GSAP from vendor/gsap)")
    # HyperFrames skills the build reads (user level, ~/.claude/skills), from the pinned CLI
    run(["npx", "--yes", HF, "skills", "update", *HF_SKILLS], cwd=ROOT, check=False)


MM_REPO = "https://github.com/Tejashmakwana/motionmaxxing"
MM_PIN = "8c8ec0f2a6f6c9a0da15cd24f7b1298ab298368c"
# hyperframes-core, -animation, -keyframes, -creative and -audio were retired upstream (folded into hyperframes and media-use)
HF_SKILLS = ("hyperframes", "hyperframes-cli", "hyperframes-registry", "media-use", "reverse-any-video")
SHORTS_STUDIO = ROOT / "vendor" / "shorts-studio"


# ---------- doctor ----------
GSAP_FILES = ("gsap", "MotionPathPlugin", "DrawSVGPlugin", "SplitText")
GSAP_SKILLS = ("gsap-core", "gsap-timeline", "gsap-plugins", "gsap-utils", "gsap-performance")


def _gsap_version(f: Path) -> str:
    import re
    m = re.search(r"\b(?:GSAP|\w+Plugin|SplitText)\s+(\d+\.\d+\.\d+)", f.read_text(errors="ignore")[:400]) if f.exists() else None
    return m.group(1) if m else ""


def doctor(_):
    load_env()
    import os
    fails = 0

    def line(ok, what, detail, fix=""):
        nonlocal fails
        fails += 0 if ok else 1
        say(f"{'PASS' if ok else 'FAIL'}  {what:<22} {detail}" + ("" if ok else f"\n      fix: {fix}"))

    # REA engine
    head = run(["git", "-C", ENGINE, "rev-parse", "HEAD"], check=False, capture=True).stdout.strip() if (ENGINE / ".git").exists() else ""
    starts = (VENV / "bin" / "rea-video").exists() and rea("--help", check=False, capture=True).returncode == 0
    line(head == ENGINE_PIN and starts, "REA engine + pin", f"{head[:10] or 'missing'} (want {ENGINE_PIN[:10]}), "
         f"{'starts' if starts else 'does not start'}", "python3 rav.py install")
    # node
    r = run(["node", "-v"], check=False, capture=True) if shutil.which("node") else None
    ver = (r.stdout.strip() if r and r.returncode == 0 else "")
    ok = ver.startswith("v") and int(ver[1:].split(".")[0]) >= 22
    line(ok, "node 22+", ver or ((r.stderr or "").strip().splitlines() or ["not found"])[0][:110],
         "brew reinstall node (a broken library link) or install Node 22+")
    # HyperFrames CLI
    r = run(["npx", "--yes", HF, "--version"], check=False, capture=True, cwd=ROOT) if ok else None
    hv = r.stdout.strip().splitlines()[-1] if r and r.returncode == 0 and r.stdout.strip() else ""
    line(bool(hv), "hyperframes CLI", f"{HF} -> {hv or 'did not run'}", "fix node first, then: npx --yes " + HF + " --version")
    # ffmpeg with drawtext
    ff = shutil.which("ffmpeg")
    has_dt = bool(ff) and " drawtext " in run([ff, "-hide_banner", "-filters"], check=False, capture=True).stdout
    line(has_dt, "ffmpeg with drawtext", f"{ff or 'not found'}{'' if has_dt else ' (no drawtext filter)'}",
         "brew install ffmpeg-full and put /opt/homebrew/opt/ffmpeg-full/bin first on PATH (look.py needs drawtext)")
    # Gemini key: present and accepted (listing models costs nothing)
    key = os.getenv("GEMINI_API_KEY", "")
    gok, gdetail = False, "GEMINI_API_KEY not set"
    if key:
        import urllib.request
        try:
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                         headers={"x-goog-api-key": key})
            urllib.request.urlopen(req, timeout=20)
            gok, gdetail = True, "set in .env, accepted by Google"
        except Exception as e:
            gdetail = f"set in .env, refused: {str(e)[:80]}"
    line(gok, "Gemini key", gdetail, "put GEMINI_API_KEY=... in .env (Google AI Studio > API keys)")
    # Apify: downloads go through the Apify connector in Claude by design; a token in .env is not used
    line(True, "Apify", "use the Apify connector (CLAUDE.md step 1)" +
         ("; note: APIFY_TOKEN in .env is ignored" if os.getenv("APIFY_TOKEN") else ""))
    # GSAP: core + 3 plugins on one version, and motionmaxxing on the same one
    vend = ROOT / "vendor" / "gsap"
    vers = {f: _gsap_version(vend / f"{f}.min.js") for f in GSAP_FILES}
    mm = _gsap_version(MOTIONMAXXING / "runtime" / "vendor" / "gsap.min.js")
    core = vers["gsap"]
    same = bool(core) and all(v == core for v in vers.values()) and mm == core
    ge = bool(core) and tuple(map(int, core.split("."))) >= (3, 13, 0)
    line(same and ge, "GSAP core + plugins", ", ".join(f"{k} {v or 'missing'}" for k, v in vers.items()) + f", motionmaxxing {mm or 'missing'}",
         "vendor gsap 3.13+ dist/ files into vendor/gsap/ and copy gsap.min.js over motionmaxxing's runtime/vendor copy")
    # skills
    skills = ROOT / ".claude" / "skills"
    missing = [s for s in GSAP_SKILLS if not (skills / s / "SKILL.md").exists()]
    line(not missing, "GSAP skills (5)", "all present" if not missing else f"missing: {', '.join(missing)}",
         "copy them from github.com/greensock/gsap-skills/skills into .claude/skills")
    # HyperFrames skills (user level)
    home = Path.home() / ".claude" / "skills"
    hf_missing = [s for s in HF_SKILLS if not (home / s / "SKILL.md").exists()]
    line(not hf_missing, f"HyperFrames skills ({len(HF_SKILLS)})", "all present" if not hf_missing
         else f"missing: {', '.join(hf_missing)}", "npx --yes " + HF + " skills update " + " ".join(hf_missing))
    mmh = run(["git", "-C", MOTIONMAXXING, "rev-parse", "HEAD"], check=False, capture=True).stdout.strip() if (MOTIONMAXXING / ".git").exists() else ""
    line(mmh == MM_PIN, "motionmaxxing pin", f"{mmh[:10] or 'missing'} (want {MM_PIN[:10]})", "python3 rav.py install")
    # sound pass: shorts-studio scripts + Auphonic key (the Epidemic connector is checked in Claude, not here)
    sok = all((SHORTS_STUDIO / f).exists() for f in ("auphonic.py", "mix.py", "_sync.py", "_media.py"))
    line(sok, "sound scripts", "vendor/shorts-studio" if sok else "missing", "git checkout vendor/shorts-studio")
    line(bool(os.getenv("AUPHONIC_API_KEY")), "Auphonic key", "set in .env" if os.getenv("AUPHONIC_API_KEY") else
         "AUPHONIC_API_KEY not set", "put AUPHONIC_API_KEY=... in .env (auphonic.com > Account > API Access)")
    say(f"\n{'all checks pass' if not fails else f'{fails} check(s) failed'}")
    sys.exit(1 if fails else 0)


# ---------- breakdown ----------
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def route(d: Path) -> None:
    """Per layer, where it gets built: HyperFrames code, a 3D layer or image surface, or 'film this'."""
    sheet = json.loads((d / "effects.json").read_text())
    b = json.loads((d / "breakdown.json").read_text())
    label = {s.get("id"): s.get("verdict") for s in b.get("shots", [])}
    rows, counts = [], {}
    for s in sheet["shots"]:
        for ly in s.get("layers", []):
            k, depth = ly.get("kind"), ly.get("depth")
            if "emoji" in f"{ly.get('name', '')} {ly.get('material', '')}".lower() or EMOJI.search(str(ly.get("text") or "")):
                r = "image_surface (emoji: crop from the original; never emoji text, its font is 183 MB)"
            elif k == "caption":
                r = "captions"
            elif k == "background":
                r = "hyperframes"
            elif k == "code_graphic" and depth != "3d":
                r = "hyperframes"
            elif k in ("code_graphic", "3d_object"):
                r = "3d_layer"
            elif k == "textured_image":
                r = "image_surface (ask before any paid image service)"
            elif k in ("filmed_person",):
                r = "film this"
            else:  # film_clip, screen_recording, photo: someone else's material or yours to capture
                r = "source this (not rebuilt)"
            counts[r] = counts.get(r, 0) + 1
            rows.append({"shot": s["id"], "shot_label": label.get(s["id"]), "layer": ly.get("name"), "kind": k,
                         "depth": depth, "route": r})
    (d / "routes.json").write_text(json.dumps(rows, indent=1))
    md = ["# Routes", "", "| shot | layer | kind | depth | route |", "|---|---|---|---|---|"]
    md += [f"| {r['shot']} | {r['layer']} | {r['kind']} | {r['depth']} | {r['route']} |" for r in rows]
    (d / "ROUTES.md").write_text("\n".join(md) + "\n")
    say("ok   routes: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items(), key=lambda x: -x[1])))


def sound_plan(d: Path) -> None:
    hits = json.loads((d / "packaging" / "timeline.json").read_text()).get("sfx", [])
    plan = [{"t": h["t"], "type": h.get("type") or "hit", "confidence": h.get("confidence"), "on": h.get("on")} for h in hits]
    (d / "sfx_plan.json").write_text(json.dumps(plan, indent=1))
    say(f"ok   sound plan: {len(plan)} hit points ({', '.join(sorted({p['type'] for p in plan}))})")


def breakdown(a):
    load_env()
    video = Path(a.video).resolve()
    if not video.exists():
        die(f"{video} not found (download it with the Apify plugin first; see CLAUDE.md)")
    name = a.name or video.stem
    d = RUNS / name
    d.mkdir(parents=True, exist_ok=True)
    t = time.time()
    log = {}
    if not (d / "breakdown.json").exists():
        say("     REA decompose (shots, OCR, packaging, stems, local speech recognition)")
        rea("decompose", video, "-o", d, "--lang", "en", "--ocr-lang", "en", "--no-vlm")
    log["rea_s"] = round(time.time() - t)
    rea("review", d, capture=True)
    if a.reviewer == "claude":  # Claude answers the same questions from frames; `rav.py finish` picks it up from there
        run([PY, ROOT / "rav" / "gemini_pass.py", d, "claude-brief"])
        (d / "timing.json").write_text(json.dumps(log, indent=1))
        say(f"ok   REA done ({log['rea_s']} s). Next: answer runs/{name}/CLAUDE-REVIEW.md into runs/{name}/claude/, "
            f"then python3 rav.py finish {name}")
        return
    t1 = time.time()
    run([PY, ROOT / "rav" / "gemini_pass.py", d])
    log["gemini_s"] = round(time.time() - t1)
    after_review(d, "gemini")
    log["total_s"] = round(time.time() - t)
    (d / "timing.json").write_text(json.dumps(log, indent=1))
    say(f"ok   breakdown ready in runs/{name} ({log['total_s']} s). Next: build runs/{name}/hyperframes "
        f"with .claude/skills/rav-build/SKILL.md")


def after_review(d: Path, by: str) -> None:
    rea("apply-review", d, "--by", by, "--lang", "en", capture=True)
    rea("videomd", d, "--check", capture=True)
    run([PY, ROOT / "rav" / "captions.py", d])
    route(d)
    sound_plan(d)


def finish(a):
    """After Claude answered CLAUDE-REVIEW.md: merge its answers, then captions, routes and the sound plan."""
    d = run_dir(a.run)
    run([PY, ROOT / "rav" / "gemini_pass.py", d, "claude-merge"])
    after_review(d, "claude")
    say(f"ok   breakdown ready in runs/{a.run}. Next: build runs/{a.run}/hyperframes with .claude/skills/rav-build/SKILL.md")


# ---------- scaffold ----------
PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <!-- GSAP {gv}, vendored (never from the web): core + MotionPath, DrawSVG, SplitText -->
    <script src="vendor/gsap/gsap.min.js"></script>
    <script src="vendor/gsap/MotionPathPlugin.min.js"></script>
    <script src="vendor/gsap/DrawSVGPlugin.min.js"></script>
    <script src="vendor/gsap/SplitText.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: #000; }}
      #root {{ position: relative; width: 100%; height: 100%; overflow: hidden; }}
      /* placeholder for material we do not rebuild: the label is CSS content, not page text */
      /* a faint grid so rav/motion.py can see zooms and pans applied to a placeholder (a flat fill has nothing to track) */
      .placeholder {{ position: absolute; border: 1px dashed rgba(255,255,255,.14); border-radius: 22px;
        background-image: linear-gradient(rgba(255,255,255,.06) 1px, transparent 1px),
          linear-gradient(90deg, rgba(255,255,255,.06) 1px, transparent 1px); background-size: 48px 48px; }}
      .placeholder::after {{ content: attr(data-label); position: absolute; left: 12px; top: 10px;
        font: 600 14px/1 Inter, sans-serif; color: rgba(255,255,255,.28); }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{dur}" data-width="{w}" data-height="{h}">
    </div>
    <script>
      gsap.registerPlugin(MotionPathPlugin, DrawSVGPlugin, SplitText);
      const tl = gsap.timeline({{ paused: true }});
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""


def init(a):
    """Scaffold runs/NAME/hyperframes at the original's size and length, with the vendored GSAP."""
    d = run_dir(a.run)
    proj = d / "hyperframes"
    if proj.exists():
        die(f"{proj} already exists")
    run(["npx", "--yes", HF, "init", "hyperframes", "--non-interactive", "--example=blank", "--skill=general-video"],
        cwd=d, capture=True)
    src = json.loads((d / "breakdown.json").read_text())["source"]
    w, h, dur = int(src.get("width") or 720), int(src.get("height") or 1280), round(float(src.get("duration") or 10), 3)
    shutil.copytree(ROOT / "vendor" / "gsap", proj / "vendor" / "gsap")
    gv = (ROOT / "vendor" / "gsap" / "VERSION").read_text().strip()
    (proj / "index.html").write_text(PAGE.format(w=w, h=h, dur=dur, gv=gv))
    say(f"ok   {proj.relative_to(ROOT)}: {w}x{h}, {dur} s, GSAP {gv} vendored")


# ---------- sound effects into the project ----------
def sfx(a):
    proj = Path(a.project).resolve()
    plan = json.loads((proj.parent / "sfx_plan.json").read_text())
    got = {}
    for typ in sorted({p["type"] for p in plan}):
        r = run(["npx", "--yes", HF, "media-use", "resolve", "--type", "sfx", "--intent", typ, "--project", "."],
                cwd=proj, check=False, capture=True)
        line = next((ln for ln in (r.stdout or "").splitlines() if "→" in ln and ".media/" in ln), "")
        path = line.split("→")[-1].split("(")[0].strip() if line else ""
        dur = 0.0
        if path:  # the clip's real length, so each <audio> gets a data-duration that fits it
            p = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", proj / path],
                    check=False, capture=True)
            dur = round(float(p.stdout.strip() or 0), 3)
        got[typ] = {"file": path, "duration": dur}
        say(f"{'ok  ' if path else 'miss'} sfx '{typ}': {path or (r.stderr or r.stdout or '')[-160:]} ({dur} s)")
    (proj / "sfx_files.json").write_text(json.dumps(got, indent=1))


# ---------- check ----------
def check(a):
    d = run_dir(a.run)
    proj = d / "hyperframes"
    src = json.loads((d / "breakdown.json").read_text())["source"]
    original = Path(src.get("path") or src.get("file"))
    if not original.is_absolute():
        original = (ROOT / "input" / original.name)
    tag = a.tag
    out = proj / "renders" / f"rebuild-{tag}.mp4"
    t = time.time()
    run(["npx", "--yes", HF, "check"], cwd=proj, check=False)
    run(["npx", "--yes", HF, "render", "--fps", "24000/1001", "-o", out], cwd=proj)
    render_s = round(time.time() - t)
    if a.range:  # shot-range round: short side-by-sides and target stills for those shots only
        check_ranges(d, original, out, tag, [tuple(map(float, r.split("-", 1))) for r in a.range])
        say(f"ok   render {render_s} s -> {out.relative_to(ROOT)}")
        return
    cmp_dir = d / f"compare-{tag}"
    rea("compare", original, out, "--breakdown", d / "breakdown.json", "-o", cmp_dir, check=False)
    sbs = d / f"side-by-side-{tag}.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", original, "-i", out, "-filter_complex",
         "[0:v]fps=24000/1001,scale=-2:1280,setsar=1[a];[1:v]scale=-2:1280,setsar=1[b];[a][b]hstack=inputs=2[v]",
         "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-c:a", "aac", sbs])
    check_ranges(d, original, out, tag, [(0, 1e9)], clips=False, h=320)  # target stills for the whole reel
    if a.motion:
        run([sys.executable, MOTIONMAXXING / "scripts" / "look.py", out, "--out", d / f"look-{tag}", "--expect",
             str(round(float(src.get("duration") or 0), 1))], check=False)
        run(["node", MOTIONMAXXING / "scripts" / "lint.mjs", proj / "index.html"], check=False)
    say(f"ok   render {render_s} s -> {out.relative_to(ROOT)}; side by side -> {sbs.relative_to(ROOT)}; "
        f"compare -> {cmp_dir.relative_to(ROOT)}")


def audio(a):
    """After the build: Auphonic cleans the voice, the sound effects go on every hit, shorts-studio mixes it."""
    run([PY, ROOT / "rav" / "audio.py", a.run, "--tag", a.tag] + (["--voice", a.voice] if a.voice else [])
        + (["--reclean"] if a.reclean else []))


FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def _label(text: str, y: str = "16", size: int = 22) -> str:
    t = text if text.startswith("%{") else text.replace("\\", "").replace("'", "’").replace("%", " pct")
    t = t.replace(":", "\\:")[:90]
    return (f"drawtext=fontfile='{FONT}':text='{t}':x=(w-text_w)/2:y={y}:fontsize={size}:fontcolor=white:"
            f"box=1:boxcolor=black@0.75:boxborderw=8")


def check_ranges(d: Path, original: Path, render: Path, tag: str, ranges: list, clips: bool = True, h: int = 640) -> None:
    """Per range: a short side-by-side clip. Then, for every measured move in those ranges, the original and the
    rebuild at the move's start and end next to each other, labelled with the measured target (targets-<tag>.jpg + .md)."""
    for a0, a1 in (ranges if clips else []):
        clip = d / f"side-by-side-{tag}-{a0:g}-{a1:g}.mp4"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a0}", "-t", f"{a1 - a0}", "-i", original, "-ss", f"{a0}", "-t",
             f"{a1 - a0}", "-i", render, "-filter_complex",
             f"[0:v]fps=24000/1001,scale=-2:960,setsar=1,{_label('ORIGINAL')}[a];[1:v]scale=-2:960,setsar=1,"
             f"{_label('REBUILD ' + tag)}[b];[a][b]hstack=inputs=2,{_label('%{pts:hms}', 'h-40')}[v]".replace(
                 "%{pts\\:hms}", "%{pts\\:hms}"),
             "-map", "[v]", "-an", "-c:v", "libx264", "-crf", "21", "-preset", "veryfast", clip], check=False)
    sheet = json.loads((d / "effects.json").read_text())
    shots = {s["id"]: s for s in json.loads((d / "review_tasks.json").read_text())["shots"]}
    work = d / f"targets-{tag}"
    work.mkdir(exist_ok=True)
    md, tiles = [f"# Targets check {tag}", "", "Original (left) and rebuild (right) at each measured move's start and end.", ""], []
    for s in sheet["shots"]:
        m, sh = s.get("measure") or {}, shots.get(s["id"], {})
        if not m or not any(sh.get("start", 1e9) < a1 - 0.05 and sh.get("end", -1) > a0 + 0.05 for a0, a1 in ranges):
            continue
        md.append(f"## {s['id']} {sh.get('start')}-{sh.get('end')}s")
        md += [f"- target: {t}" for t in m.get("targets") or []]
        md += [f"- element {e.get('name')}: texture {e.get('texture')}; ambient {e.get('ambient')}" for e in m.get("elements") or []]
        for mv in m.get("moves") or []:
            for which in ("start", "end"):
                try:
                    tt = float(mv.get("t0" if which == "start" else "t1"))
                except (TypeError, ValueError):
                    continue
                tt = min(max(tt, sh["start"] + 0.15), sh["end"] - 0.15)  # shot bounds sit on the cut: stay inside
                st = mv.get(which) or {}
                txt = f"{tt:.2f}s {which}: tilt {st.get('tilt', st.get('tilt_x_deg'))}, blur {st.get('far_blur', st.get('far_blur_px'))}"
                png = work / f"{s['id']}_{which}_{tt:.2f}.png"
                run(["ffmpeg", "-v", "error", "-y", "-ss", f"{tt}", "-i", original, "-ss", f"{tt}", "-i", render,
                     "-filter_complex", f"[0:v]scale=-2:{h},setsar=1[a];[1:v]scale=-2:{h},setsar=1[b];[a][b]hstack,"
                     f"{_label(txt, '8', 18)},{_label(str(st.get('framing', ''))[:80], 'h-34', 16)}",
                     "-frames:v", "1", png], check=False)
                if png.exists():
                    tiles.append(png)
                md.append(f"- {which} {tt:.2f}s: target {json.dumps(st, ensure_ascii=False)} -> `{png.relative_to(d)}`")
        md.append("")
    (d / f"targets-{tag}.md").write_text("\n".join(md))
    if tiles:
        cols = 3
        lst = work / "list.txt"
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in tiles))
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-vf",
             f"tile={cols}x{-(-len(tiles) // cols)}", "-frames:v", "1", d / f"targets-{tag}.jpg"], check=False)
    say(f"ok   ranges: {len(ranges) if clips else 0} side-by-side clips; targets: {len(tiles)} start/end pairs -> "
        f"targets-{tag}.md, targets-{tag}.jpg")


def words(a):
    """One frame of the original per spoken word (just after it appears), labelled with its time and text, 6x5 per
    sheet in runs/NAME/words/. Reels whose text changes size, font and place every few words are specced from these."""
    d = run_dir(a.run)
    src = json.loads((d / "breakdown.json").read_text())["source"]
    original = ROOT / "input" / Path(src.get("path") or src.get("file")).name
    ws = json.loads((d / "captions.json").read_text())["words"]
    out = d / "words"
    out.mkdir(exist_ok=True)
    frames = []
    for i, w in enumerate(ws):
        f = out / f"w{i:03d}.jpg"
        tag = f"{w['on']:.2f}s {w.get('display', w['text'])}"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{w['on'] + 0.05:.3f}", "-i", original, "-frames:v", "1", "-vf",
             f"scale=-2:400,{_label(tag, 'h-30', 16)}", f], check=False)
        if f.exists():
            frames.append(f)
    for n in range(0, len(frames), 30):
        lst = out / "list.txt"
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in frames[n:n + 30]))
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-vf", "tile=6x5", "-frames:v", "1",
             out / f"sheet_{n // 30 + 1:02d}.jpg"], check=False)
    for f in frames:
        f.unlink()
    say(f"ok   {len(frames)} words on {-(-len(frames) // 30)} sheets -> {out.relative_to(ROOT)}/sheet_NN.jpg")


def measure_cmd(a):
    d = run_dir(a.run)
    load_env()
    run([PY, ROOT / "rav" / "gemini_pass.py", d, "measure:" + ",".join(a.range)])


def fork(a):
    """Start a new run from an existing breakdown (REA, Gemini brief, captions, routes): no new analysis, no build."""
    src, dst = run_dir(a.src), RUNS / a.new
    if dst.exists():
        die(f"{dst} already exists")
    skip = {"hyperframes", "ref", "src"}
    shutil.copytree(src, dst, ignore=lambda folder, names: [n for n in names if folder == str(src) and (
        n in skip or n.startswith(("side-by-side", "compare-", "look-", "targets-", "timing")))])
    vin = ROOT / "input" / f"{a.src}.mp4"
    if vin.exists():
        shutil.copy2(vin, ROOT / "input" / f"{a.new}.mp4")
    say(f"ok   runs/{a.new} starts from runs/{a.src}'s breakdown (no build)")


def fetch(a):
    """Save the post's video (Apify `videoUrl`) to input/NAME.mp4. Instagram often serves the picture without sound
    (a DASH video-only track); then the separate `audioUrl` is downloaded and joined to it, because captions, speech
    and sound hits all need the audio."""
    import subprocess
    import urllib.request

    out = ROOT / "input" / f"{a.name}.mp4"
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_suffix(".video.mp4")
    urllib.request.urlretrieve(a.video, tmp)
    probe = lambda f, kind: subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries",
                                            "stream=index", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.strip()
    if probe(tmp, "a"):
        tmp.replace(out)
    else:
        if not a.audio:
            die("the video has no sound: pass --audio with the post's audioUrl")
        aud = out.with_suffix(".audio.mp4")
        urllib.request.urlretrieve(a.audio, aud)
        run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-i", aud, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264",
             "-crf", "18", "-preset", "veryfast", "-c:a", "aac", "-shortest", out])
        tmp.unlink(); aud.unlink()
    wh = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0:s=x", str(out)], capture_output=True, text=True).stdout.strip()
    say(f"ok   {out.relative_to(ROOT)}: {wh}, sound {'yes' if probe(out, 'a') else 'NO'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("install").set_defaults(fn=install)
    sub.add_parser("doctor", help="check every tool, key and pinned file the pipeline needs").set_defaults(fn=doctor)
    p = sub.add_parser("fetch", help="save an Apify videoUrl (and its audioUrl when the video has no sound) to input/")
    p.add_argument("name")
    p.add_argument("video")
    p.add_argument("--audio")
    p.set_defaults(fn=fetch)
    p = sub.add_parser("breakdown")
    p.add_argument("video")
    p.add_argument("--name")
    p.add_argument("--reviewer", choices=("gemini", "claude"), default="gemini",
                   help="who reviews the shots and writes the effects sheet (claude: answer CLAUDE-REVIEW.md, then `finish`)")
    p.set_defaults(fn=breakdown)
    p = sub.add_parser("finish", help="after a --reviewer claude breakdown: merge Claude's answers, captions, routes, sound")
    p.add_argument("run", help="run name under runs/")
    p.set_defaults(fn=finish)
    p = sub.add_parser("measure", help="ask Gemini for depth/angle/texture/ambient targets on some shots, saved into the brief")
    p.add_argument("run")
    p.add_argument("--range", action="append", required=True, help="seconds, e.g. 53.8-67.9 (repeatable)")
    p.set_defaults(fn=measure_cmd)
    p = sub.add_parser("fork", help="start a new run from an existing run's breakdown (no new analysis)")
    p.add_argument("src")
    p.add_argument("new")
    p.set_defaults(fn=fork)
    p = sub.add_parser("words", help="one frame of the original per spoken word, on contact sheets")
    p.add_argument("run")
    p.set_defaults(fn=words)
    p = sub.add_parser("init", help="scaffold runs/NAME/hyperframes at the original's size with vendored GSAP")
    p.add_argument("run", help="run name under runs/")
    p.set_defaults(fn=init)
    p = sub.add_parser("sfx")
    p.add_argument("project")
    p.set_defaults(fn=sfx)
    p = sub.add_parser("check")
    p.add_argument("run", help="run name under runs/")
    p.add_argument("--tag", default="v1")
    p.add_argument("--motion", action="store_true", help="also run motionmaxxing's look.py and lint.mjs")
    p.add_argument("--range", action="append", help="check only these seconds, e.g. 53.8-67.9 (repeatable): short "
                   "side-by-sides plus measured-target stills, no full compare")
    p.set_defaults(fn=check)
    p = sub.add_parser("audio", help="after the build: clean the voice (Auphonic), add the effects, mix to -14 LUFS")
    p.add_argument("run", help="run name under runs/")
    p.add_argument("--tag", default="v2", help="which render to put the sound on")
    p.add_argument("--voice", help="voice track (default: the original's separated vocals)")
    p.add_argument("--reclean", action="store_true", help="run Auphonic again (uses account credit)")
    p.set_defaults(fn=audio)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
