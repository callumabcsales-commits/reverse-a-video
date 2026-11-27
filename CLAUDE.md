# reverse-a-video (v1): instructions for Claude Code

Rebuild a short video's graphics, captions and sound as an editable HyperFrames project, checked against the original.
Engine: REA Video (Apache-2.0) pinned in `.engine`, its own `.venv`. Breakdown format: VIDEO.md.
Gemini (key in `.env`, never print it) reviews the shots and writes the effects sheet; Claude builds.

## Pipeline
0. `python3 rav.py doctor` must be all PASS before a run.
1. **Get the MP4 with the Apify plugin** (no yt-dlp). Call the Apify MCP `call-actor` with actor
   `apify/instagram-scraper`, input `{"directUrls": ["<post url>"], "resultsType": "posts", "resultsLimit": 1}`,
   `callOptions: {"maxTotalChargeUsd": 0.1}`; read the dataset with `get-dataset-items`
   (`fields: "videoUrl,audioUrl,videoDuration,originalWidth,originalHeight"`), then
   `python3 rav.py fetch <name> "<videoUrl>" --audio "<audioUrl>"`: it saves `input/<name>.mp4` and joins the sound
   when Instagram serves the picture without it (common). The file's own size (`originalWidth`x`originalHeight`, e.g.
   4:3) is the reel's real shape; `dimensions*` is only how the app displays it.
   Other platforms: search the Apify store for that platform's scraper first.
2. `python3 rav.py breakdown input/<name>.mp4 --name <name>`: REA decompose (shots, OCR, packaging, stems, local
   speech), Gemini review into `review_answers.json` + apply-review, Gemini effects sheet (`effects.md`), one-word
   captions (`captions.json`), routes (`ROUTES.md`), sound hit points (`sfx_plan.json`). About 5-10 min.
   **Without Gemini:** add `--reviewer claude`. REA runs, then the breakdown stops and writes `runs/<name>/CLAUDE-REVIEW.md`
   (the same questions Gemini gets). Answer it yourself from frames into `runs/<name>/claude/*.json`, then run
   `python3 rav.py finish <name>` (merges the answers, captions, routes, sound plan).
3. `python3 rav.py init <name>`, then build with `.claude/skills/rav-build/SKILL.md` (motion mode eases by default).
4. `python3 rav.py check <name> --tag v1 [--range a-b ...] [--motion]`, fix once, `--tag v2`.
5. Sound pass (full reel, after v2): Epidemic sound effects per hit through the Epidemic connector into
   `runs/<name>/hyperframes/assets/sfx/` + `sfx_list.json`, then `python3 rav.py audio <name> --tag v2` (Auphonic voice
   clean, effects ~12 dB under the voice, `vendor/shorts-studio/mix.py` to -14 LUFS). Details in the skill, step 11.

**Shot-range rounds** (cheap): `python3 rav.py fork <old> <new>` reuses a breakdown with no new analysis;
`python3 rav.py measure <new> --range a-b ...` asks Gemini to describe depth, angle, texture and ambient motion (in
words, no numbers) on those shots only and saves it into the brief; build only those shots; `check --range a-b ...`
gives short side-by-sides and target stills. Full-reel rebuild only once the ranges pass.
**Motion numbers come from pixels, not Gemini:** `.venv/bin/python rav/motion.py <video> a-b [--region x,y,w,h]
[--vs <rebuild.mp4>]` (camera pan and zoom, move timing and ease shape, ambient px/s; OpenCV, under a second per shot).
**Colours come from pixels too:** `.venv/bin/python rav/colours.py <video> <t> --region x,y,w,h [--vs <rebuild.mp4>]`.

## Rules
- Build only what the breakdown or frames show; never invent an element; flag what is unclear (`FLAGS.md`).
- Ask the user before any paid image or video service. Apify and Gemini calls are allowed (cents per run).
- Runs go in `runs/` (git-ignored). Don't load `breakdown.json` into context; read VIDEO.md and its map.
- Rebuilds of other people's videos are for study; don't publish their footage, music or likeness.
