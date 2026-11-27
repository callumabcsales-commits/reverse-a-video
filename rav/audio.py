"""The sound pass after the build, with shorts-studio's scripts (vendor/shorts-studio): clean the voice (Auphonic), lay a sound effect on every
hit in sfx_plan.json, then mix (shorts-studio mix.py: -14 LUFS, peaks under -1 dBTP). Runs inside the engine's .venv.

    .venv/bin/python rav/audio.py RUN [--tag v2] [--voice FILE] [--reclean]

Effects come from PROJ/assets/sfx/sfx_list.json (Epidemic Sound, fetched by Claude through the Epidemic connector:
{t, role, cause, file, source, epidemic_id, title} per hit). A hit with no Epidemic file falls back to the built-in kit
(PROJ/sfx_files.json, by the hit's type); a hit with neither stays silent. Each effect's loudest moment lands on its
hit, about 12 dB under the voice. Writes RUN/audio/final.mp4 and RUN/audio/sound_log.json."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rav.common import load_env, run, run_dir, say  # noqa: E402

SHORTS = Path(__file__).resolve().parent.parent / "vendor" / "shorts-studio"  # MIT copies, see SOURCE.txt
SR = 48000
UNDER_DB = 12.0  # effects sit this far under the voice


def decode(f: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-map", "a:0", "-ac", "2", "-ar", str(SR), "-f",
                          "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()


def windows_db(x: np.ndarray, win: float) -> np.ndarray:
    """RMS level in dB of every `win`-second window (hop = win / 4)."""
    m = (x ** 2).mean(axis=1)
    n, hop = int(win * SR), max(1, int(win * SR / 4))
    c = np.concatenate([[0], np.cumsum(m)])
    if len(m) < n:
        return np.array([10 * np.log10(m.mean() + 1e-12)])
    return 10 * np.log10((c[n::hop] - c[:-n:hop]) / n + 1e-12)


def peak_time(x: np.ndarray) -> float:
    """Where a clip is loudest (centre of its loudest 50 ms): a whoosh peaks late, a pop at once."""
    env = windows_db(x, 0.05)
    return float(np.argmax(env)) * 0.05 / 4 + 0.025


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--tag", default="v2", help="which render: PROJ/renders/rebuild-TAG.mp4")
    ap.add_argument("--voice", help="voice track (default: the original's separated vocals, RUN/stems/vocals.wav)")
    ap.add_argument("--reclean", action="store_true", help="run Auphonic again (each run uses account credit)")
    a = ap.parse_args()
    d = run_dir(a.run)
    proj, out = d / "hyperframes", d / "audio"
    out.mkdir(exist_ok=True)
    video = proj / "renders" / f"rebuild-{a.tag}.mp4"
    voice = Path(a.voice) if a.voice else d / "stems" / "vocals.wav"

    # 1. voice on the picture, cleaned once by Auphonic
    cut, clean = out / "cut.mp4", out / "cut-clean.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", voice, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "256k", "-shortest", cut])
    if a.reclean or not clean.exists():
        load_env()
        if not os.environ.get("AUPHONIC_API_KEY"):
            sys.exit("No AUPHONIC_API_KEY in .env: add it (never paste it into the chat), then run this again.")
        run([sys.executable, SHORTS / "auphonic.py", cut, "--out", clean, "--title", a.run], cwd=out)
    mix = decode(clean)
    speech = windows_db(mix, 0.4)
    voice_db = float(np.percentile(speech[speech > -60], 90))  # the voice's loud-word level

    # 2. one effect per hit: Epidemic first, then the built-in kit, else silent
    plan = json.loads((d / "sfx_plan.json").read_text())
    lst = proj / "assets" / "sfx" / "sfx_list.json"
    epi = json.loads(lst.read_text()) if lst.exists() else []
    kit_f = proj / "sfx_files.json"
    kit = json.loads(kit_f.read_text()) if kit_f.exists() else {}
    log = []
    for h in plan:
        e = next((e for e in epi if abs(e["t"] - h["t"]) < 0.05), None)
        if e:
            f, row = lst.parent / e["file"], {**e}
        elif kit.get(h["type"], {}).get("file"):
            f = proj / kit[h["type"]]["file"]
            row = {"t": h["t"], "role": h["type"], "file": str(f.relative_to(proj)), "source": "built-in kit",
                   "why": "no Epidemic file listed for this hit"}
        else:
            log.append({"t": h["t"], "role": h["type"], "source": "silent", "why": "no Epidemic file and no kit sound"})
            continue
        x = decode(f)
        gain = 10 ** ((voice_db - UNDER_DB - windows_db(x, 0.4).max()) / 20)
        start = max(0, int((h["t"] - peak_time(x)) * SR))
        seg = x[: max(0, len(mix) - start)] * gain
        mix[start:start + len(seg)] += seg
        log.append({**row, "starts_at": round(start / SR, 3), "gain_db": round(20 * np.log10(gain), 1)})

    # 3. back on the picture, then shorts-studio's final level
    wav, pre, final = out / "voice+sfx.wav", out / "pre-mix.mp4", out / "final.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", str(wav)],
                   input=mix.astype(np.float32).tobytes(), check=True)
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a",
         "aac", "-b:a", "256k", "-shortest", pre])
    run([sys.executable, SHORTS / "mix.py", pre, "--out", final])
    (out / "sound_log.json").write_text(json.dumps(log, indent=1))
    n = {s: sum(r["source"] == s for r in log) for s in ("Epidemic Sound", "built-in kit", "silent")}
    say(f"ok   sound: {len(plan)} hits: {n['Epidemic Sound']} Epidemic, {n['built-in kit']} built-in kit, "
        f"{n['silent']} silent -> {final.relative_to(d.parent.parent)}")


if __name__ == "__main__":
    main()
