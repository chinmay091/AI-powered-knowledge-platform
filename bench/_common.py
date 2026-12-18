"""Shared helpers for the benchmark scripts: Django setup, environment record, percentiles."""
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "bench" / "data"
RESULTS = REPO / "bench" / "results"


def setup_django():
    sys.path.insert(0, str(REPO / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.pop("PROMETHEUS_MULTIPROC_DIR", None)  # scripts are single-process
    import django
    django.setup()


def commit_hash() -> str:
    """Read HEAD from .git directly (the container has no git binary)."""
    git = REPO / ".git"
    head = (git / "HEAD").read_text().strip()
    if not head.startswith("ref: "):
        return head[:7]
    ref = head[5:]
    if (git / ref).exists():
        return (git / ref).read_text().strip()[:7]
    for line in (git / "packed-refs").read_text().splitlines():
        if line.endswith(ref):
            return line.split()[0][:7]
    return "unknown"


def machine() -> dict:
    info = {"python": platform.python_version(), "platform": platform.platform(), "cpus": os.cpu_count()}
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text()
        info["cpu"] = next(l.split(":", 1)[1].strip() for l in cpuinfo.splitlines() if l.startswith("model name"))
        meminfo = Path("/proc/meminfo").read_text()
        kb = int(next(l.split()[1] for l in meminfo.splitlines() if l.startswith("MemTotal")))
        info["memory_gb"] = round(kb / 1024 / 1024, 1)
    except (OSError, StopIteration):
        pass
    return info


def summarize(values_ms: list) -> dict:
    import numpy as np
    arr = np.asarray(values_ms, dtype=float)
    return {
        "n": int(arr.size),
        "mean": round(float(arr.mean()), 2),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "p99": round(float(np.percentile(arr, 99)), 2),
    }


def write_result(name: str, data: dict) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    record = {
        "benchmark": name,
        "commit": commit_hash(),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "machine": machine(),
        **data,
    }
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps(record, indent=2))
    print(f"wrote {path.relative_to(REPO)}")
    return path
