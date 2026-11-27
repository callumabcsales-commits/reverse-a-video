# reverse-a-video

Give it a short-form video (an Instagram reel, for example). You get back:

- an editable **HyperFrames project** that rebuilds the reel's graphics, captions, camera moves and sound effects;
- **side-by-side videos** (the original on the left, the rebuild on the right) and comparison stills;
- a **cleaned voice and sound-effect mix**, at -14 LUFS.

Filmed people, B-roll and screen recordings are left as grey placeholders, because they are footage, not graphics.
Everything laid over them (captions, titles, cards, arrows, emoji, camera moves) is rebuilt.

Rebuilds of other people's videos are for study. Don't publish their footage, music or likeness.

---

## How it works

| Stage | What runs | Where |
|---|---|---|
| 1. Download | Apify's Instagram scraper, through the **Apify connector** in Claude | `input/<name>.mp4` |
| 2. Breakdown | [REA Video](https://github.com/JuneYaooo/rea-video): shots, on-screen text, sound stems, speech. Then **Gemini** describes each shot in words. Local speech recognition times the captions word by word. | `runs/<name>/` |
| 3. Build | **Claude Code**, following `.claude/skills/rav-build/SKILL.md`. It writes a spec for every element of every shot (SHOTS.md) and builds a HyperFrames composition with GSAP. | `runs/<name>/hyperframes/` |
| 4. Check | Render, then compare with the original: side-by-sides, paired stills, and pixel measurements (`rav/motion.py` for speeds, `rav/colours.py` for colours). Fix once, render v2. | `runs/<name>/side-by-side-v*.mp4` |
| 5. Sound | Sound effects from **Epidemic Sound** (Epidemic connector), voice cleaned by **Auphonic**, final mix by `mix.py` (both scripts copied from shorts-studio into `vendor/shorts-studio/`) | `runs/<name>/audio/final.mp4` |

The rule throughout: facts come from the pixels. Gemini describes in words only. Speeds come from `motion.py`,
colours from `colours.py`, and sizes and positions from frames and OCR. Nothing is built that the frames don't show.

---

## Setup (once per Mac, about 20 minutes)

### 1. Tools
```bash
brew install python@3.12 ffmpeg git node gh
```
- Python 3.10 to 3.13. REA's speech and OCR libraries don't support 3.14 yet.
- Node 22 or newer.
- ffmpeg needs the `drawtext` filter. Homebrew's `ffmpeg` has it; `rav.py doctor` checks.
- [Claude Code](https://claude.com/claude-code), signed in.

### 2. Clone and install
```bash
git clone https://github.com/callumabcsales-commits/reverse-a-video.git
cd reverse-a-video
python3 rav.py install
```
`install` does all of this, each piece pinned so every Mac builds the same:

| Piece | Pinned at | Lands in |
|---|---|---|
| REA Video engine (Apache-2.0) + its Python packages | `c11f1bd8fd` | `.engine/`, `.venv/` |
| [motionmaxxing](https://github.com/Tejashmakwana/motionmaxxing) (Apache-2.0): measured eases, `look.py`, `lint.mjs` | `8c8ec0f2a6` | `.claude/skills/motionmaxxing/` (its GSAP replaced with ours) |
| HyperFrames skills: hyperframes, -cli, -registry, media-use, reverse-any-video | CLI `hyperframes@0.9.96` | `~/.claude/skills/` |

Already in this repo, no install needed:

| Piece | Where |
|---|---|
| GSAP 3.15.1 + MotionPath, DrawSVG, SplitText (GSAP Standard licence) | `vendor/gsap/` |
| GSAP skills: core, timeline, plugins, utils, performance (MIT, from greensock/gsap-skills) | `.claude/skills/gsap-*` |
| The build skill (the playbook Claude follows) | `.claude/skills/rav-build/SKILL.md` |
| Camera-move reference cards (depth, tilt, crash zoom, flyovers) | `references/camera/` |
| Sound scripts from shorts-studio: `auphonic.py` (voice clean-up), `mix.py` (final level) + helpers (MIT) | `vendor/shorts-studio/` |

The first breakdown also downloads REA's speech and OCR models (a few hundred MB, once).

### 3. Keys
```bash
cp .env.example .env
```
Fill in `GEMINI_API_KEY` and `AUPHONIC_API_KEY` (or keep the Auphonic key in `~/.shorts-studio/.env`, where shorts-studio keeps it). `.env` is git-ignored. Never paste a key into a chat.

### 4. Connectors in Claude
Connect these at claude.ai, under Settings > Connectors:
- **Apify**: downloads the reel. The Apify run costs about $0.01 and is capped at $0.10 per call. There's no Apify token in `.env`; downloads go through the connector only.
- **Epidemic Sound**: sound effects for the sound pass, licensed under your Epidemic plan.

### 5. Check
```bash
python3 rav.py doctor
```
All lines must say PASS before a run. Each FAIL line prints its fix.

---

## Running a reel

Open Claude Code in this folder and say:

> Rebuild this reel: https://www.instagram.com/reel/XXXX/ — call it `my-reel`.

Claude follows `CLAUDE.md` and the build skill: download, breakdown, build, check, fix once, sound pass. Expect
about 35 to 45 minutes for a 75-second reel with many graphics. The commands it runs, if you want to run them yourself:

```bash
python3 rav.py fetch my-reel "<videoUrl>" --audio "<audioUrl>"   # from the Apify connector's result
python3 rav.py breakdown input/my-reel.mp4 --name my-reel          # REA + Gemini + captions + routes + sound hits
python3 rav.py words my-reel                                       # one frame per spoken word, for caption styling
python3 rav.py init my-reel                                        # scaffold the HyperFrames project
#   ... Claude builds runs/my-reel/hyperframes/index.html with the rav-build skill ...
python3 rav.py check my-reel --tag v1                              # render + side-by-side + stills + compare
python3 rav.py check my-reel --tag v2                              # after one round of fixes
python3 rav.py audio my-reel --tag v2                              # clean voice + Epidemic effects + mix
```

Cheaper shot-by-shot rounds: `python3 rav.py fork <old> <new>` reuses a breakdown, then
`check --range 4.2-12.3` renders only those seconds.

Measuring by hand:
```bash
.venv/bin/python rav/motion.py input/my-reel.mp4 4.2-12.3 --region 0.2,0.3,0.6,0.3 --vs runs/my-reel/hyperframes/renders/rebuild-v1.mp4
.venv/bin/python rav/colours.py input/my-reel.mp4 6.0 --region 0.2,0.3,0.6,0.3 --vs runs/my-reel/hyperframes/renders/rebuild-v1.mp4
```

### What you get, per run
```
runs/my-reel/
  VIDEO.md, effects.md, ROUTES.md        the breakdown: shots, layers, routes
  captions.json, sfx_plan.json           word times and looks; sound hit points
  words/sheet_NN.jpg                     one frame per spoken word
  hyperframes/                           the editable project (open with: npx --yes hyperframes@0.9.96 preview)
    SHOTS.md                             element spec: every element of every shot
    CHECK-v1.md, FLAGS.md, BUILD-NOTES.md
    renders/rebuild-v1.mp4, rebuild-v2.mp4
    assets/sfx/sfx_list.json             each effect: time, what it marks, Epidemic title and id
  side-by-side-v1.mp4, side-by-side-v2.mp4
  audio/final.mp4, audio/sound_log.json  the finished sound
```

---

## The quality bar

What "the same quality" means. These are the checks the build skill runs, so another Mac should land in the same place.

- **Every shot, every element.** SHOTS.md has one row per element per shot, filled before building: route, region,
  angle, inside/texture, outline, glow, sampled colours, measured motion, enter/leave.
- **Numbers from pixels.** Pan and zoom speeds, ease shape and drift come from `motion.py`; fills and edges from
  `colours.py`. Gemini's own numbers are ignored.
- **Text sized by width.** Text is sized to match each word's width on the word sheet, because OCR boxes alone run
  10 to 35% small. The screen wins where a caption's timing disagrees.
- **Depth is real.** Tilted planes use CSS perspective, with a blur that grows toward the far edge. Labels are projected
  onto the plane, not tilted with it.
- **Moves stay moves.** Every pan, push-in and whip is animated over its measured time, with a sideways blur at peak
  speed where the original smears.
- **One fix round.** v1, then a numeric fix list (CHECK-v1.md), then v2. No open-ended polishing.
- **Sound.** Each effect names what moves on screen at its hit. Effects sit about 12 dB under the voice, and the mix
  is -14 LUFS with peaks under -1 dBTP.

Reference result: a blind test on an unseen reel (a 77-second, 53-shot reel) scored 0.85 to 1.0 per built-graphic shot in REA's
compare, and looked one-to-one by eye.

---

## Repo map
```
rav.py                 the command line: install, doctor, fetch, breakdown, words, init, check, audio, ...
rav/                   gemini_pass.py, captions.py, motion.py, colours.py, audio.py, common.py
CLAUDE.md              the pipeline Claude follows
.claude/skills/        rav-build (the build playbook), gsap-* (GSAP craft), motionmaxxing (installed)
references/camera/     camera-move cards
vendor/gsap/           GSAP 3.15.1 + plugins (the only GSAP a project may load)
vendor/shorts-studio/  auphonic.py + mix.py (sound pass), copied from shorts-studio
.env.example           the keys to fill in
input/, runs/          git-ignored: downloads and run outputs (other people's footage never goes in git)
```

## Costs per reel
Apify about $0.01. Gemini a few cents. Auphonic counts against 2 free hours a month. Epidemic effects are covered by
your plan. Claude Code is your own plan. No other paid service is called; the skill asks first before any paid
image or video service.

## Troubleshooting
- `doctor` FAIL on node: `brew reinstall node` (a broken library link is common after macOS updates).
- No sound in a downloaded reel: Instagram often serves the picture without audio. Pass the post's `audioUrl` to
  `rav.py fetch --audio`.
- A reel looks squashed: check `originalWidth` x `originalHeight` from Apify. Some reels really are 4:3.
- The sound pass stops with "No AUPHONIC_API_KEY": add it to `.env`.

## Licences
This repo's own code is MIT (`LICENSE`). Bundled parts keep their own licences: GSAP (GSAP Standard licence), the
GSAP skills (MIT), shorts-studio's sound scripts (MIT) and video-shotcraft's camera cards (Apache-2.0). Installed at
setup: REA Video and motionmaxxing (Apache-2.0) and HyperFrames. Full list: `THIRD-PARTY.md`.
