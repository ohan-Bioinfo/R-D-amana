"""Bridge between the R&D hub and the bacterial-WGS pipeline launcher.

Reuses the already-tested pure logic in the analysis repo's pipeline_ui
(folder scan, name sanitising, run-queue state machine) instead of duplicating
it, and runs analyze_batch.sh one batch at a time in a worker thread.

If the analysis repo / pipeline is not present (e.g. a cloud deploy with no
sequencer), AVAILABLE is False and the hub degrades gracefully: the pipeline
routes report "not available" and the card is shown disabled.

Config via environment:
  ANALYSIS_DIR   (default /home/lab/storage/analysis)
  PIPELINE_UI_DIR(default <ANALYSIS_DIR>/pipeline_ui)
  READS_BASE     (default /home/lab/storage/incoming)
  PIPELINE_DRYRUN(default unset) — pass --dry-run, skip report check (wiring test)
"""
from __future__ import annotations
import os
import queue
import subprocess
import sys
import threading

ANALYSIS_DIR = os.environ.get("ANALYSIS_DIR", "/home/lab/storage/analysis")
PIPELINE_UI_DIR = os.environ.get("PIPELINE_UI_DIR", os.path.join(ANALYSIS_DIR, "pipeline_ui"))
READS_BASE = os.environ.get("READS_BASE", "/home/lab/storage/incoming")
ANALYZE = os.path.join(ANALYSIS_DIR, "analyze_batch.sh")
RESULTS_BASE = os.path.join(ANALYSIS_DIR, "results_batches")
LOG_DIR = os.path.join(ANALYSIS_DIR, "logs")
DRYRUN = bool(os.environ.get("PIPELINE_DRYRUN"))

# Reuse the tested launcher logic from the analysis repo.
try:
    if PIPELINE_UI_DIR not in sys.path:
        sys.path.insert(0, PIPELINE_UI_DIR)
    import launcher as pl  # noqa: E402
    AVAILABLE = os.path.isfile(ANALYZE)
except Exception:  # pragma: no cover - import guard
    pl = None
    AVAILABLE = False

_state = pl.RunState() if AVAILABLE else None
_workq: "queue.Queue" = queue.Queue()
_started = False
_lock = threading.Lock()


def log_path_for(batch):
    return os.path.join(LOG_DIR, "ui_%s.log" % batch)


def _tail(path, n=200):
    try:
        with open(path, "r", errors="replace") as fh:
            return "".join(fh.readlines()[-n:])
    except OSError:
        return ""


def _run(req):
    batch = req["batch"]
    lp = log_path_for(batch)
    cmd = [ANALYZE, "-i", req["folder"], "-n", batch]
    if req.get("threads"):
        cmd += ["-t", str(req["threads"])]
    if DRYRUN:
        cmd.append("--dry-run")
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        with open(lp, "w") as lf:
            lf.write("$ %s\n\n" % " ".join(cmd))
            lf.flush()
            rc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT,
                                  cwd=ANALYSIS_DIR).wait()
    except Exception as exc:  # pragma: no cover - defensive
        _state.finish(ok=False, error="Could not launch pipeline: %s" % exc)
        return
    report = os.path.join(RESULTS_BASE, batch, "report", "%s.html" % batch)
    if DRYRUN:
        _state.finish(ok=(rc == 0),
                      error=None if rc == 0 else "Dry-run exited with code %d" % rc)
    elif rc == 0 and os.path.exists(report):
        _state.finish(ok=True, report_url="/genome/pipeline-report?batch=%s" % batch)
    else:
        _state.finish(ok=False,
                      error="Pipeline exited with code %d (see logs/ui_%s.log)" % (rc, batch))


def _worker():
    while True:
        req = _workq.get()
        try:
            _run(req)
        finally:
            _workq.task_done()


def start():
    """Start the background worker once (called from the hub's main())."""
    global _started
    if not AVAILABLE:
        return
    with _lock:
        if _started:
            return
        threading.Thread(target=_worker, daemon=True).start()
        _started = True


def folders():
    if not AVAILABLE:
        return {"available": False, "base": READS_BASE, "folders": []}
    return {"available": True, "base": READS_BASE,
            "folders": pl.scan_read_folders(READS_BASE)}


def status():
    if not AVAILABLE:
        return {"available": False, "state": "unavailable",
                "error": "Pipeline is not available in this deployment."}
    snap = _state.snapshot()
    batch = snap.get("batch")
    if batch:
        snap["log_tail"] = _tail(log_path_for(batch))
    snap["available"] = True
    snap["dryrun"] = DRYRUN
    return snap


def submit_run(folder, batch_raw, threads=None):
    if not AVAILABLE:
        return 503, {"error": "Pipeline is not available in this deployment."}
    ok, reason = pl.validate_run(folder, READS_BASE)
    if not ok:
        return 400, {"error": reason}
    batch = pl.safe_batch_name(batch_raw)
    abs_folder = pl.resolve_under_base(folder, READS_BASE)
    req = {"folder": abs_folder, "batch": batch, "threads": threads,
           "log_path": log_path_for(batch)}
    position = _state.enqueue(req)
    _workq.put(req)
    return 200, {"accepted": True, "batch": batch, "position": position}


def report_path(batch_raw):
    """Resolve a batch's report file under RESULTS_BASE, or None if it escapes."""
    if not AVAILABLE or not batch_raw:
        return None
    batch = pl.safe_batch_name(batch_raw)
    report = os.path.realpath(os.path.join(RESULTS_BASE, batch, "report", "%s.html" % batch))
    base_real = os.path.realpath(RESULTS_BASE)
    if os.path.commonpath([base_real, report]) != base_real:
        return None
    return report if os.path.isfile(report) else None
