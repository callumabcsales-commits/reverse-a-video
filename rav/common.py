"""Paths, the .env file and the engine call, shared by every step."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
ENGINE = ROOT / ".engine"
ENGINE_REPO = "https://github.com/JuneYaooo/rea-video"
ENGINE_PIN = "c11f1bd8fd3edd26a40e8f45be828be685417700"
RUNS = ROOT / "runs"
HF = "hyperframes@0.9.96"  # pinned HyperFrames CLI (run with npx --yes, never bare npx inside a project)
MOTIONMAXXING = ROOT / ".claude" / "skills" / "motionmaxxing"
GEMINI_MODEL = os.getenv("RAV_GEMINI_MODEL", "gemini-pro-latest")


def load_env() -> None:
    """KEY=value lines from .env, then ~/.shorts-studio/.env (where shorts-studio keeps the Auphonic key), into the
    environment (existing variables win). Values are never printed."""
    for f in (ROOT / ".env", Path.home() / ".shorts-studio" / ".env"):
        if f.exists():
            _read_env(f)


def _read_env(f: Path) -> None:
    for line in f.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v and not os.environ.get(k.strip()):  # a blank line in .env never hides a real key further on
                os.environ[k.strip()] = v


def say(msg: str) -> None:
    print(msg, flush=True)


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, cwd=None, check=True, capture=False, env=None):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, text=True, capture_output=capture, env=env)
    if check and r.returncode != 0:
        if capture:
            print((r.stdout or "")[-2000:], (r.stderr or "")[-2000:], file=sys.stderr)
        die(f"command failed ({r.returncode}): {' '.join(map(str, cmd))[:200]}")
    return r


def rea(*args, **kw):
    """The REA Video engine from its own .venv, with English reports."""
    env = dict(os.environ, REA_VIDEO_HOME=str(ENGINE / "home"))
    return run([VENV / "bin" / "rea-video", *args], env=env, **kw)


def run_dir(name: str) -> Path:
    d = RUNS / name
    if not (d / "breakdown.json").exists():
        die(f"{d} has no breakdown.json: run `rav breakdown` first")
    return d
