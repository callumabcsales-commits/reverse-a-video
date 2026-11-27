# Third-party parts

The pipeline's own code (`rav.py`, `rav/`, `.claude/skills/rav-build/`) is MIT, see `LICENSE`. These parts come from
others and keep their own licences.

## Included in this repo

| Part | Where | From | Licence |
|---|---|---|---|
| GSAP 3.15.1 + DrawSVG, MotionPath, SplitText | `vendor/gsap/` | npm `gsap` | [GSAP Standard no-charge licence](https://gsap.com/standard-license) |
| GSAP agent skills | `.claude/skills/gsap-*` | GreenSock's official GSAP skills | MIT, `.claude/skills/GSAP-SKILLS-LICENSE` |
| Sound scripts: `auphonic.py`, `mix.py`, `_sync.py`, `_media.py` | `vendor/shorts-studio/` | shorts-studio skill (Claude Video Studio contributors) | MIT, `vendor/shorts-studio/LICENSE` |
| Camera reference cards | `references/camera/` | [video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) skill | Apache-2.0, `references/camera/LICENSE`; sources in `references/camera/ATTRIBUTION.md` |

Changes: the GSAP files and sound scripts are unchanged copies. The camera cards are an unchanged subset of
video-shotcraft's cards; `references/camera/README.md` is ours.

## Installed by `rav.py setup`, not included

| Part | Licence |
|---|---|
| [REA Video](https://github.com/JuneYaooo/rea-video) engine and its Python packages | Apache-2.0 |
| [motionmaxxing](https://github.com/Tejashmakwana/motionmaxxing) | Apache-2.0 |
| HyperFrames CLI and skills | their own licence |

Outside services you bring your own account for: Google Gemini, Auphonic, Epidemic Sound.
