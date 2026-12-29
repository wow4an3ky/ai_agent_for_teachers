"""Настоящие запуски в Docker. Пропускаются, если Docker или образ недоступны.

Образ:  docker build -t academic-sandbox:latest docker/sandbox
Только эти тесты:  pytest -m docker        Без них:  pytest -m "not docker"
"""

import subprocess
import time

import pytest

from app.sandbox.docker_runner import DockerConfig, DockerRunner
from app.sandbox.results import Limits, RunStatus
from app.sandbox.workspace import Workspace, materialize

IMAGE = "academic-sandbox:latest"


def _ready() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True,
                              timeout=20).returncode == 0
    except Exception:
        return False


pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not _ready(), reason=f"нет Docker или образа {IMAGE}"),
]


def run(tmp_path, solution: str, tests: str, limits: Limits | None = None):
    work, tdir = tmp_path / "ws", tmp_path / "tests"
    materialize(Workspace(files={"lab1.py": solution.encode()}), work)
    tdir.mkdir()
    (tdir / "test_assignment.py").write_text(tests, encoding="utf-8")
    runner = DockerRunner(DockerConfig(image=IMAGE))
    return runner.run_pytest(work, tdir, limits or Limits(timeout_s=20, memory_mb=128))


def no_leftover_containers() -> bool:
    for _ in range(10):
        out = subprocess.run(["docker", "ps", "-q", "--filter", "label=academic-sandbox=1"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        if not out:
            return True
        time.sleep(1)
    return False


def test_correct_solution_passes(tmp_path):
    o = run(tmp_path, "def add(a, b):\n    return a + b\n",
            "from lab1 import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    assert o.status == RunStatus.PASSED and (o.passed, o.total) == (1, 1)


def test_wrong_solution_fails_with_message(tmp_path):
    o = run(tmp_path, "def add(a, b):\n    return a - b\n",
            "from lab1 import add\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    assert o.status == RunStatus.FAILED and o.failed == 1
    assert "assert" in o.tests[0]["message"]


def test_syntax_error_in_solution_is_collection_error(tmp_path):
    o = run(tmp_path, "def add(:\n", "from lab1 import add\n\ndef test_a():\n    assert add\n")
    assert o.status == RunStatus.COLLECTION_ERROR


def test_missing_function_is_collection_error(tmp_path):
    o = run(tmp_path, "x = 1\n", "from lab1 import add\n\ndef test_a():\n    assert add\n")
    assert o.status == RunStatus.COLLECTION_ERROR


def test_infinite_loop_is_stopped_by_timeout(tmp_path):
    o = run(tmp_path, "def spin():\n    while True:\n        pass\n",
            "from lab1 import spin\n\ndef test_a():\n    spin()\n",
            Limits(timeout_s=4, memory_mb=128))
    assert o.status == RunStatus.TIMEOUT
    assert no_leftover_containers()


def test_no_network(tmp_path):
    o = run(tmp_path, "x = 1\n",
            "import socket\nimport pytest\n\ndef test_net():\n    with pytest.raises(OSError):\n"
            "        socket.create_connection(('1.1.1.1', 53), timeout=3)\n")
    assert o.status == RunStatus.PASSED


def test_filesystem_is_read_only_and_user_is_unprivileged(tmp_path):
    o = run(tmp_path, "x = 1\n",
            "import os\nimport pytest\n\n"
            "def test_work_is_readonly():\n    with pytest.raises(OSError):\n"
            "        open('/work/x.txt', 'w')\n\n"
            "def test_tests_dir_is_readonly():\n    with pytest.raises(OSError):\n"
            "        open('/tests/test_assignment.py', 'w')\n\n"
            "def test_root_fs_is_readonly():\n    with pytest.raises(OSError):\n"
            "        open('/etc/evil', 'w')\n\n"
            "def test_not_root():\n    assert os.getuid() == 65534\n")
    assert o.status == RunStatus.PASSED and o.passed == 4


def test_memory_bomb_is_stopped(tmp_path):
    o = run(tmp_path, "x = 1\n",
            "def test_mem():\n    data = bytearray(b'x') * (1024 ** 3)\n    assert data\n",
            Limits(timeout_s=20, memory_mb=128))
    assert o.status in (RunStatus.OOM_OR_KILLED, RunStatus.FAILED)
    assert no_leftover_containers()


def test_fork_bomb_is_limited_by_pids(tmp_path):
    src = (
        "import os, time\nimport pytest\n\n"
        "def test_fork():\n"
        "    with pytest.raises(BlockingIOError):\n"
        "        for _ in range(500):\n"
        "            if os.fork() == 0:\n"
        "                time.sleep(20)\n"
        "                os._exit(0)\n"
    )
    o = run(tmp_path, "x = 1\n", src, Limits(timeout_s=20, memory_mb=128, pids=32))
    assert o.status == RunStatus.PASSED
    assert no_leftover_containers()
