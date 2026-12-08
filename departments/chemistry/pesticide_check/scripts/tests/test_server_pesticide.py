"""Task 6 tests — server API routes for the pesticide checker.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_server_pesticide.py
"""
import sys, os, json, base64, tempfile, threading, urllib.request
from pathlib import Path
REPO = next(a for a in Path(__file__).resolve().parents if (a / "server.py").exists())
sys.path.insert(0, str(REPO))
import openpyxl
from http.server import ThreadingHTTPServer
import server

HEADERS = ["Sample ID", "Sample Name", "Detected Pesticide Name", "Concentration (ppm)"]
ROWS = [
    ["cit-1", "Orange", "2.4-D", "0.5"],
    ["", "", "Abamectin", "0.5"],
    ["egg-1", "Eggs", "2.4-D", "ND"],
    ["unk-1", "Orange", "Zzzunknownpesticide", "0.5"],
    ["cit-2", "Lemon", "2.4-D", "2.0"],
]


def _xlsx_bytes():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"
        wb = openpyxl.Workbook(); ws = wb.active
        ws.append(HEADERS)
        for r in ROWS:
            ws.append(r)
        wb.save(p)
        return p.read_bytes()


def _serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def test_check_route():
    srv, port = _serve()
    try:
        body = json.dumps({"filename": "s.xlsx",
                           "xlsx_base64": base64.b64encode(_xlsx_bytes()).decode()}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pesticide/check",
                                     data=body, method="POST")
        data = json.loads(urllib.request.urlopen(req, timeout=120).read())
        assert data["summary"]["needs_review"] == 1, data
    finally:
        srv.shutdown()


def test_learn_route():
    srv, port = _serve()
    try:
        body = json.dumps({"mappings": []}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pesticide/learn",
                                     data=body, method="POST")
        data = json.loads(urllib.request.urlopen(req, timeout=60).read())
        assert data.get("ok") is True
    finally:
        srv.shutdown()


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
