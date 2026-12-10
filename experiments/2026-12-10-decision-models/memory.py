# ruff: noqa: S310, S603  (throwaway: local addresses and local programs only)
"""GPU memory of each judge at leaner settings than the accuracy run used."""

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import judges

TEXT = "The file was moved and the tool reported success. " * 60  # about 700 tokens

for name in sys.argv[1:]:
    model, kind = judges.JUDGES[name]
    for size in (4096, 1024):
        before = judges.gpu_used()
        server = subprocess.Popen(
            [str(judges.SERVER), "-m", str(judges.ROOT / model), "--host", "127.0.0.1",
             "--port", str(judges.PORT), "-ngl", "99", "-c", str(size), "-b", str(size),
             "-ub", str(size), "--parallel", "1"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            for _ in range(240):
                try:
                    urllib.request.urlopen(judges.URL + "/health", timeout=2)
                    break
                except OSError:
                    time.sleep(0.5)
            judges.ASK[kind]({"request": "Move the file.", "notes": TEXT}, judges.DONE_QUESTION)
            print(f"{name}: context {size}: {judges.gpu_used() - before} MB GPU", flush=True)
        except (RuntimeError, OSError) as exc:
            print(f"{name}: context {size}: failed: {str(exc)[:200]}", flush=True)
        finally:
            server.terminate()
            server.wait(timeout=30)
            time.sleep(2)
