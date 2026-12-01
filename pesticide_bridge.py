"""Stdlib bridge: lets the stdlib-only server.py reach the pandas-backed
pesticide checker that lives in microbiology/.venv.

server.py imports this module (as it already imports pipeline_bridge) and calls
check()/approve()/batches(); each shells out to `check.py` under the venv and
relays its JSON. No third-party imports here — the server interpreter is plain
/usr/bin/python3.
"""
from __future__ import annotations
import json
import os
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
VENV_PY = REPO / "microbiology" / ".venv" / "bin" / "python"
CHECK = REPO / "chemistry" / "pesticide_check" / "scripts" / "check.py"
BATCHES = REPO / "chemistry" / "pesticide_check" / "batches"


def _run(args: list[str]) -> tuple[int, dict]:
    try:
        proc = subprocess.run([str(VENV_PY), str(CHECK), *args],
                              capture_output=True, text=True, timeout=300)
    except Exception as e:
        return 500, {"error": f"bridge could not run checker: {e}"}
    if proc.returncode not in (0, 1):  # 0 = ok, 1 = structured error; else a crash
        return 500, {"error": f"checker crashed (exit {proc.returncode}): {proc.stderr[-500:]}"}
    try:
        data = json.loads(proc.stdout)
    except Exception:
        return 500, {"error": f"checker returned non-JSON: {proc.stdout[:200]} {proc.stderr[-300:]}"}
    return (400 if "error" in data else 200), data


def check(xlsx_bytes: bytes, filename: str) -> tuple[int, dict]:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as fh:
            fh.write(xlsx_bytes)
            tmp = fh.name
        return _run(["check", tmp])
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def approve(payload: dict) -> tuple[int, dict]:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".json", mode="w", encoding="utf-8", delete=False) as fh:
            json.dump(payload, fh, ensure_ascii=False)
            tmp = fh.name
        return _run(["approve", tmp])
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def batches() -> list[dict]:
    out: list[dict] = []
    if not BATCHES.exists():
        return out
    for d in sorted(BATCHES.iterdir(), reverse=True):
        vf = d / "verdicts.json"
        if not vf.exists():
            continue
        try:
            data = json.loads(vf.read_text(encoding="utf-8"))
            out.append({"batch_id": data["batch_id"], "summary": data["summary"],
                        "approved": (d / "audit.json").exists()})
        except Exception:
            continue
    return out
