"""Final local DeepDoc resource and worker isolation gate."""

import json
import statistics
import subprocess
import time

import httpx
import pytest

from test.conftest import stack_env

pytestmark = pytest.mark.integration


def test_worker_offloads_native_processing_to_bounded_service():
    command = (
        "import importlib.util, os; "
        "assert os.environ['DEEPDOC_URL']; "
        "assert all(importlib.util.find_spec(name) is None "
        "for name in ('onnxruntime','cv2','faster_whisper'))"
    )
    subprocess.run(["docker", "exec", "devrag-stack-task-executor-1", "python", "-c", command], check=True, timeout=15)
    limits = subprocess.check_output([
        "docker", "inspect", "--format", "{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.Config.User}}",
        "devrag-stack-deepdoc-1",
    ], text=True, timeout=15).split()
    memory, cpus, user = limits
    assert 0 < int(memory) <= 3 * 1024**3
    assert 0 < int(cpus) <= 2_000_000_000
    assert user.split(":")[0] not in {"0", "root"}


def test_five_repeat_native_table_quality_and_latency_guard(repo_root):
    token = stack_env().get("DEEPDOC_API_TOKEN", "")
    assert token
    source = (repo_root / "test/fixtures/phase6/table-spanned-original.pdf").read_bytes()
    per_page = []
    with httpx.Client(base_url="http://127.0.0.1:9390", timeout=65) as client:
        for _ in range(5):
            started = time.monotonic()
            response = client.post("/v1/parse", headers={"Authorization": f"Bearer {token}"},
                                   files={"file": ("table.pdf", source)}, data={"options": '{"layout":true}'})
            per_page.append((time.monotonic() - started) / 2)
            assert response.status_code == 200
            tables = [block for block in response.json()["blocks"] if block.get("table")]
            assert len(tables) == 2
            for page, (block, expected) in enumerate(zip(tables, ("9100", "281"), strict=True), 1):
                table = block["table"]
                assert (table["rows"], table["columns"]) == (5, 3)
                header = next(cell for cell in table["cells"] if (cell["row"], cell["column"]) == (0, 0))
                assert header["text"] == "ORCHARD MEASUREMENTS" and header["colspan"] == 3
                numeric = next(cell for cell in table["cells"] if (cell["row"], cell["column"]) == (2, 1))
                assert numeric["text"] == expected and block["boxes"][0]["page"] == page
    # With five observations the nearest-rank p95 is the maximum.
    peak = int(subprocess.check_output(["docker", "exec", "devrag-stack-deepdoc-1", "cat", "/sys/fs/cgroup/memory.peak"], text=True, timeout=15))
    print(json.dumps({"samples_seconds_per_page": per_page, "p50": statistics.median(per_page), "p95": max(per_page),
                      "container_lifetime_peak_mib": peak / 1024**2}))
    assert max(per_page) <= 30
    assert 0 < peak <= 3 * 1024**3
