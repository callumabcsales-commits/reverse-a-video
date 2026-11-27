---
name: rav-build
description: Build the HyperFrames rebuild of a reverse-a-video breakdown (runs/<name>) — graphics-heavy reels and talking-head reels alike — from its shot list, effects sheet, pixel measures (motion.py, colours.py), captions and routes, then render, check against the original, fix once and render again. Use after `python3 rav.py breakdown`, for "build the rebuild", "rebuild runs/<name>", "do the blind test", a shot-range round, or any v1/v2 test run, even when the user only says "rebuild this reel". Takes a motion mode: eases (default), off, or on.
---

# Build a rebuild from a breakdown

You turn one breakdown folder into an editable HyperFrames project that matches the original's graphics, captions
and sound: same layout, colours, depth, angles, motion and timing. The breakdown is the brief. You are copying what is
there, not directing a new film.

`RUN` = `runs/<name>`, `PROJ` = `RUN/hyperframes`, `MM` = `.claude/skills/motionmaxxing`, `CAM` = `references/camera`,
`PY` = `.venv/bin/python` (the engine's Python, with OpenCV). `HF` = `npx --yes hyperframes@0.9.96` (always pinned and
always `--yes`: a bare `npx hyperframes` inside the project fails).

## The one rule
**Build only what the breakdown or the frames show. Never invent an element.** No disc, wipe, glitch, glow, label or
zoom the original does not show at that moment. If something is unclear (the effects sheet lists it under `unclear`, or
the frames contradict the sheet), build the closest thing the evidence supports and write it in `PROJ/FLAGS.md` with
shot, time and what is unclear. A missing element is better than an invented one; an element left out because nobody
listed it is the other failure, which the element spec (step 3) exists to stop.

## Inputs, and who is trusted for what
Each source is good at one thing. Past rebuilds went wrong when one source was trusted for another's job (Gemini's
guessed speeds and tilt degrees bent a whole round out of shape), so take each kind of fact from its owner:

| Fact | Owner |
|---|---|
| What is on screen, where, framing, tilt | **Frames**: `RUN/shots/shot_NNN.jpg` (contact sheet), `_first`/`_last`, `RUN/storyboard.jpg`; full size: `ffmpeg -ss <t> -i <original> -frames:v 1 f.png`. Frames win every conflict. |
| Shot list, cut times, text rows (time, bbox, fill), sound hits | **REA**: `RUN/VIDEO.md` first, then only the files its map points to (never load `breakdown.json` whole); `RUN/packaging/timeline.json`; `RUN/sfx_plan.json`. |
| Speeds, move start/end, ease shape, ambient movement | **`PY rav/motion.py <original> <a-b> [--region x,y,w,h]`**: camera pan px/s and direction, zoom %/s, each move's window and whether it starts fast and settles, ambient px/s inside the region with the camera removed. Under a second, no AI. |
| Colours (fills, outlines, glows, backgrounds) | **`PY rav/colours.py <original> <t> --region x,y,w,h`**: the region's main colours as hex with their share, brightest first. Your eye drifts toward saturated, cartoon colours; the sampler doesn't. |
| What each element is: material, texture, what's inside, outline, glow, angle, what keeps moving | **Gemini**, `RUN/effects.md`, in words. It describes; it does not measure. Ignore any number in it (older sheets have tilt degrees and "1 lap every 5 s"), and don't build a claim the frames don't show. Shots without targets: `python3 rav.py measure <name> --range <a-b>`. |
| Words, word times, caption heights | `RUN/captions.json`; routes in `RUN/ROUTES.md`. |
| Starting values for depth | `CAM/README.md` and its cards (perspective distance, tilt range, perspective origin, blur). |

## Routes
- `hyperframes`: HTML/CSS/SVG + GSAP. This includes every flat graphic shown on an angle (see Depth).
- `3d_layer`: only a real 3D object with its own lighting and shading (a lit device, a solid bevelled object). In motion
  mode on, `MM/runtime/hero3d`; otherwise the HyperFrames three adapter. A flat graphic seen on a tilt (a loop, a road,
  a card of tiles) is not a 3D object: build it 2.5D.
- `image_surface` (photo-real objects code cannot match: a photoreal brain, a slot machine): **generate image** route.
  Never call a paid image service without the user's yes. Until then, use a stand-in cropped from the original
  frame (`ffmpeg -ss <t> -i <original> -vf crop=w:h:x:y -frames:v 1 PROJ/assets/standin-<what>.png`), cut out on a dark
  ground where possible, with `data-standin="crop from original"` on its element, and list it in FLAGS.md as
  "generate image: <what> (stand-in: crop from original at <t>s)".
- `film this` (a filmed person) and `source this` (film clips, screen recordings, photos, B-roll): do not rebuild.
  Leave the exact region as a placeholder, only for the time the original shows it: `<div class="placeholder clip"
  data-label="film this" ...>` (the scaffold styles it). Graphics over it still get built, and so does anything done
  *to* the footage (see Talking-head reels).
- **Graphics inside someone else's UI** (a motion graphic shown in a YouTube card, phone or app window): rebuild the
  graphic itself when it is the reel's own (same style, colours and type as the rest of the reel); placeholder only
  for the third-party chrome (channel name, avatar, buttons, counts). When unsure, rebuild it and flag it.
- **Emoji** are images, not text: crop each from the original (`image_surface` stand-in). Emoji typed as text make
  the renderer embed the 183 MB colour-emoji font.
- `captions`: step 5.

## Talking-head reels
Many reels are mostly a person talking, with lighter graphics, and we usually don't have their footage. The rebuild
is then the edit around the person, which is most of what makes such a reel feel the way it does:
- **The person** is a `film this` placeholder at the exact region and times, so the layout reads right. Placeholders
  carry a faint grid so `motion.py` can measure the moves you put on them; give them `background-color` only, never
  the `background` shorthand, which wipes the grid.
- **What the edit does to the footage is built on the placeholder**: punch-ins and zoom-outs, reframes, shakes, split
  screens, cuts on the beat. Measure them with `motion.py` on the original (a punch-in shows as a zoom %/s with a
  start and end) and animate the placeholder the same way, so the timing and energy survive.
- **Everything laid over it is built**: captions, titles, lower thirds, emoji, arrows, highlight boxes, progress bars,
  cards, screenshots-as-cards (a `source this` placeholder inside a built frame), sound effects.
- **B-roll** is a `source this` placeholder for its exact time, with its cut and any move on it.
Fewer graphics doesn't mean less to check: in these reels caption style, timing and the punch-in rhythm carry the
look, so the spec rows below matter as much as they do for a graphic.

## Craft rules
- **Depth is 2.5D.** A flat graphic on a tilted plane: parent `perspective` (start from CAM values, e.g. 1000-1600 px,
  origin where the eye is), the graphic in a plane with `rotateX`/`rotateY` set so its shape matches the frame (judge
  by how squashed it is and how fast its lines converge), and a blur that grows toward the far edge (a blurred copy of
  the plane masked in with a linear-gradient `mask-image` from the far edge). Lines that recede get thinner and dashes
  shorter toward the far end. Camera moves animate the plane (or a camera wrapper): translate/scale/rotate between the
  start and end framing. Depth blur is atmosphere only: never blur text to hide softness; soft text in a 3D layer
  means render it at 2-4x and scale down (CAM `aesthetic-rules.md`).
- **Labels and pins on a tilted plane stand upright** (billboards), in a flat layer that shares the camera; place each
  at its anchor point projected through the plane's tilt (CSS rotateX `a`, perspective `p`, origin at the plane centre:
  `s = p / (p - y sin a)`, screen `x s, y cos a s`), so they stay on the plane when the tilt changes.
- **Ambient motion is a loop, not an entrance.** Whatever keeps moving (a pattern flowing along a path, a pulse,
  drifting particles, shimmer) runs continuously while the element is on screen, at the px/s `motion.py` measures on
  that element in the original (set the loop's period from it) and the direction the frames show. Use finite repeats
  sized to the element's time on screen; it must be seek-safe.
- **The look is the spec row, all of it.** Draw the named texture and what's inside (molecule drawings, not dashes),
  the outline (a thin bright edge is often what makes a shape read), the glow (soft neon spreading the frame's px, not
  glossy highlights), at the sampled colours.
- **Every move the original makes, as a move**, over its measured time: camera travel, push-ins, pans, fly-ins, drifts,
  draw-ons. Never a hard cut, a static hold or a crossfade instead. Match each move's start, end, speed and ease shape
  from `motion.py`; look at start and end frames for framing. Pull a strip of frames only when the numbers leave a
  question. Draw-ons (DrawSVG) at the original's speed, not ahead of it. A fast pan or whip in the original usually
  smears sideways at peak speed: look at the peak frame, and if it is smeared add a blur along the move's direction
  only, rising to the peak and gone as it settles (a sharp rebuild at 2,800 px/s reads as a slide, not a whip).
- Positions and sizes from frames and bbox data; labels at the size and brightness the frames show; text revealed word
  by word wherever the original does it.
- GSAP craft: read `.claude/skills/gsap-core`, `gsap-timeline`, `gsap-plugins`, `gsap-utils`, `gsap-performance` before
  animating. DrawSVG for draw-ons, MotionPath for paths and camera travel, SplitText for word reveals. GSAP scales an SVG
  group around its own bounding box unless you pass `svgOrigin`; DrawSVG on a dashed stroke erases the dashes (draw a
  mask instead).

## Steps
1. **Read** VIDEO.md, effects.md, ROUTES.md, captions.json, sfx_plan.json; look at storyboard.jpg and the shot sheets.
   Run `python3 rav.py words <name>` and look at `RUN/words/sheet_NN.jpg` (one frame per spoken word): it shows how the
   on-screen text changes style, size and place word by word, which the shot sheets are too coarse to show.
2. **Scaffold**: `python3 rav.py init <name>` (original's size and length, vendored GSAP + plugins, placeholder style).
   Never load GSAP from the web or add a second copy. Keep template or generator files in `PROJ/src/`, not `PROJ` root.
   Fonts: measure the type on full frames. Inter is bundled with HyperFrames; for any other face put its woff2 in
   `PROJ/fonts/` and declare `@font-face`. Write `PROJ/BRIEF.md` (the run, the motion mode, the shot range if any).
3. **Element spec** `PROJ/SHOTS.md`, before any building. One section per shot in REA's shot list (every shot, even
   half-second ones: a missed shot is a missed beat), and in it one row per element you see on its contact sheet,
   whether or not effects.md lists it:

   | element | route | region | angle | inside / texture | outline | glow | colours (sampled) | motion (measured) | enter / leave |
   |---|---|---|---|---|---|---|---|---|---|
   | figure-eight loop | hyperframes | 0.2,0.28,0.6,0.22 | flat, facing camera | white molecule drawings | thin white-pink edge, both sides | red, soft, ~20 px | #a8363a fill, #efa5a4 edge | interior drifts 49 px/s; camera zoom 2 %/s | draws on 0.6 s, stays |

   Fill `colours` with `colours.py` and `motion` with `motion.py` on that shot; fill the rest from the frames, using
   effects.md's words as a checklist of what to look for. Add a line per shot for the camera (static, or the measured
   move). This table is the brief: building from a general impression of a shot is what dropped outlines, flattened
   angles and lost movement before.
4. **Build** `PROJ/index.html` (sub-compositions per shot group are fine; follow `/hyperframes`), row by row.
5. **Captions**: build from `captions.json`: per word, text `display`, from `on` to `off`, centred at `x * W`, `y * H`,
   fill `fill`. Its `h` is only a first guess at size: OCR boxes run tight, and sizing from them left most text 10-35%
   too small on the first blind test. Size each text by **width**: the font size at which the word or line is as wide as on
   the word sheet or a full frame. After a font swap, check the vertical centre too (condensed faces like DIN sit high
   in their line box). Timing: keep `on`/`off`, except where the word sheet shows a different word on screen at that
   moment; then the screen wins and you move that word's `on` to when the sheet shows it.
   Each word carries its own place and size because many reels change caption style shot to shot; `style` is only the
   reel's most common look. Words marked `look_from: "nearest seen word"` were not read on screen: check them on the
   word sheets and correct size, place, font or accumulation into lines from the frame. Weight, font and tracking
   measured on full frames. Above every other layer. Leave a word out only where the original shows no caption at
   that moment (e.g. a title card saying the words); flag it.
6. **Sound kit**: `python3 rav.py sfx RUN/hyperframes` fetches the built-in kit (`sfx_files.json`). It is only the
   fallback for step 11; no `<audio>` in the composition, the sound pass replaces the render's sound.
7. **Check**: `HF check` (fix errors; blank-stretch warnings where footage was are expected).
8. **Render and compare**: `python3 rav.py check <name> --tag v1 [--range a-b ...] [--motion]` writes side-by-sides and
   `RUN/targets-v1.jpg` + `.md` (original | rebuild at each move's start and end; small tiles on a full-reel run). Go through SHOTS.md row by row:
   - is the element there at the right times (or deliberately flagged)?
   - shape, angle, framing, far blur, texture, outline: by eye on the paired stills;
   - colours: `colours.py <original> <t> --region ... --vs PROJ/renders/rebuild-v1.mp4`;
   - motion: `motion.py <original> <a-b> --region ... --vs PROJ/renders/rebuild-v1.mp4` (side by side).
   Write `PROJ/CHECK-v1.md`, one line per miss as a fix instruction with the numbers ("tip the plane back more: the
   original's loop is half as tall", "loop interior flows at 90 px/s, original 49 px/s: halve it", "tube fill
   #bf363e, original #a8363a: darken", "add the white edge"), never just "doesn't match".
9. **Fix once**: apply CHECK-v1.md in one pass, then the same check with `--tag v2`. No further passes.
10. **Write `PROJ/BUILD-NOTES.md`**: what was built per route, stand-ins and placeholders, which spec rows are met and
    which are not (from v2), FLAGS summary, tool results, start and end time of your work.
11. **Sound pass** (full-reel builds, after v2). For every hit in `sfx_plan.json`, look at the original's frames just
    before, at and after it and name what moves on screen then (shorts-studio's `sfx(t, role, cause)`: a whip, a photo
    swap, a word slamming in, a card landing). REA's hit type ("ding") is a guess; the frame decides. Search the
    Epidemic Sound connector's sound effects for that action (`SearchSoundEffects`, short clips), download a WAV
    (`DownloadSoundEffect`) into `PROJ/assets/sfx/<t>-<role>.wav`, and list each in `PROJ/assets/sfx/sfx_list.json`:
    `{t, role, cause, file, source: "Epidemic Sound", epidemic_id, title}`. Use the built-in kit only where Epidemic
    has nothing that fits (leave the hit out of the list and say why in BUILD-NOTES). Then
    `python3 rav.py audio <name> --tag v2`: Auphonic cleans the voice once (key `AUPHONIC_API_KEY` in `.env`; it stops
    if the key is missing), each effect's loudest moment lands on its hit about 12 dB under the voice, and
    `mix.py` (vendor/shorts-studio) brings it to -14 LUFS. Out: `RUN/audio/final.mp4` and `sound_log.json`. No music.

## Shot-range rounds
When the brief names shots or time ranges, build only those shots (the rest of the timeline stays empty), and check
with `--range` for each range. A full-reel rebuild comes only after the ranges pass.

## Motion mode (state it in BRIEF.md)
**eases** (default): HyperFrames craft plus motionmaxxing's measured eases for settle, nothing else from motionmaxxing.
Copy `MM/runtime/motion.js` into `PROJ/runtime/` (not its `vendor/` GSAP) and load it after GSAP; use
`ease: Motion.ease.softLand` (landings and settles), `snapSettle` (hero entries), `whip` (big moves), `accelExit`
(exits), `glide` (camera travel), unless `motion.py` shows another shape (an even speed stays linear). Do not call
`Motion.film()`, do not use hero3d, and do not apply motionmaxxing's idea, brand or "never ship" rules.

**off**: HyperFrames craft only. Do not open anything in `MM`.

**on**: eases mode plus `MM/runtime/hero3d` for `3d_layer` objects only (real lit 3D objects), all in one hero3d scene
on one canvas (`createHero3D`, seek-safe `renderAt(t)`), drawn from the HyperFrames timeline by a tween on a proxy
(`tl.to(proxy, {t: D, duration: D, ease: "none", onUpdate: () => h.renderAt(proxy.t)}, 0)`); register the timeline only
after the hero is ready. Read `MM/references/world.md` for light and material. `rav.py check --motion` also runs
`MM/scripts/look.py` and `lint.mjs`; lint G5 C7/P1 findings that match the original's layout are expected.

## Done
The asked-for shots (or the whole duration) are built, SHOTS.md has a row for every element of every shot, both
renders and their side-by-sides and target sheets exist, CHECK-v1.md, FLAGS.md and BUILD-NOTES.md are written, on a
full reel `RUN/audio/final.mp4` exists with every hit in `sound_log.json`, and no paid service was called beyond the
user's own Auphonic and Epidemic accounts.
