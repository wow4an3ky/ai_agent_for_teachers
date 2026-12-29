"""Проверки блоков песочницы, которым не нужны ни Docker, ни база данных."""

import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from app.sandbox.docker_runner import DockerConfig, build_docker_command
from app.sandbox.process import run_limited
from app.sandbox.results import (
    Limits,
    RunStatus,
    marker,
    outcome_from_result,
    parse_marker,
    strip_marker,
)
from app.sandbox.workspace import build_workspace, materialize, safe_relpath

PY = sys.executable


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


# ---------------------------------------------------------------- результаты
def test_parse_marker_takes_last_valid_and_ignores_garbage():
    token = "abc"
    fake = marker(token) + json.dumps({"tests": [{"outcome": "passed"}]})
    real = marker(token) + json.dumps({"tests": [{"outcome": "failed"}]})
    text = f"noise\n{fake}\nmore\n{real}\n"
    assert parse_marker(text, token)["tests"][0]["outcome"] == "failed"
    assert parse_marker("nothing here", token) is None
    assert parse_marker(marker(token) + "{broken", token) is None
    assert parse_marker(marker("other") + "{}", token) is None


def test_strip_marker_removes_result_line():
    token = "t"
    text = "out\n" + marker(token) + '{"a": 1}\nrest'
    assert "@@RESULT" not in strip_marker(text, token)


def outcome(tests=None, errors=None):
    return outcome_from_result({"tests": tests or [], "collection_errors": errors or []}, 0, 10, "")


def test_status_mapping():
    p, f = {"outcome": "passed"}, {"outcome": "failed"}
    assert outcome([p, p]).status == RunStatus.PASSED
    assert outcome([p, {"outcome": "skipped"}]).status == RunStatus.PASSED
    assert outcome([p, f]).status == RunStatus.FAILED
    assert outcome([{"outcome": "error"}]).status == RunStatus.FAILED
    assert outcome([]).status == RunStatus.NO_TESTS
    assert outcome([p], [{"message": "boom"}]).status == RunStatus.COLLECTION_ERROR


def test_counts():
    o = outcome([{"outcome": "passed"}, {"outcome": "passed"}, {"outcome": "failed"},
                 {"outcome": "error"}, {"outcome": "skipped"}])
    assert (o.passed, o.failed, o.errors, o.skipped, o.total) == (2, 1, 1, 1, 5)


# ---------------------------------------------------------------- ограниченный процесс
def test_run_limited_normal_output():
    r = run_limited([PY, "-c", "print('hello')"], timeout_s=20)
    assert r.exit_code == 0 and r.output.strip() == b"hello"
    assert not r.timed_out and not r.flooded


def test_run_limited_timeout():
    killed = []
    r = run_limited([PY, "-c", "import time; time.sleep(30)"], timeout_s=1,
                    on_kill=lambda: killed.append(1))
    assert r.timed_out and killed == [1]


def test_run_limited_flood_is_stopped_and_memory_stays_small():
    code = "while True:\n    print('x' * 1000)"
    r = run_limited([PY, "-c", code], timeout_s=30, hard_limit_bytes=300_000,
                    head_bytes=1000, tail_bytes=1000)
    assert r.flooded and not r.timed_out
    assert len(r.output) < 5000  # сохранены только начало и конец


def test_run_limited_keeps_tail_with_marker():
    code = "print('a' * 500000); print('FINAL-LINE')"
    r = run_limited([PY, "-c", code], timeout_s=30, head_bytes=1000, tail_bytes=1000)
    assert b"FINAL-LINE" in r.output and not r.flooded


# ---------------------------------------------------------------- команда Docker
def command(**overrides):
    cfg = DockerConfig(image="img:1", **overrides)
    with tempfile.TemporaryDirectory() as ws, tempfile.TemporaryDirectory() as tests:
        return build_docker_command(cfg, Limits(), "acad-run-x", "tok", Path(ws), Path(tests))


def pair(cmd, flag, value):
    return any(cmd[i] == flag and cmd[i + 1] == value for i in range(len(cmd) - 1))


def test_docker_command_has_all_isolation_flags():
    cmd = command()
    assert pair(cmd, "--network", "none")
    assert "--read-only" in cmd and "--rm" in cmd and "--init" in cmd
    assert pair(cmd, "--cap-drop", "ALL")
    assert pair(cmd, "--security-opt", "no-new-privileges")
    assert pair(cmd, "--user", "65534:65534")
    assert pair(cmd, "--pids-limit", "64")
    assert pair(cmd, "--memory", "256m") and pair(cmd, "--memory-swap", "256m")
    assert pair(cmd, "--pull", "never")
    assert pair(cmd, "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m")
    mounts = [cmd[i + 1] for i, c in enumerate(cmd) if c == "--mount"]
    assert len(mounts) == 3 and all(m.endswith(",readonly") for m in mounts)
    assert "--privileged" not in cmd and not any("docker.sock" in c for c in cmd)
    assert cmd[-3:] == ["python", "/runner/run_tests.py", "/tests/test_assignment.py"]
    assert "img:1" in cmd and cmd.index("img:1") < cmd.index("python")


def test_docker_command_runtime_is_optional():
    assert "--runtime" not in command()
    assert pair(command(runtime="runsc"), "--runtime", "runsc")


# ---------------------------------------------------------------- рабочая папка
def test_safe_relpath():
    assert safe_relpath("a/b.py") == "a/b.py"
    assert safe_relpath("a\\b.py") == "a/b.py"
    for bad in ["../x.py", "/etc/x.py", "a/../../x.py", "C:/x.py", ".git/config.py", ""]:
        assert safe_relpath(bad) is None, bad


def test_workspace_plain_files_and_reserved_names_are_dropped():
    ws = build_workspace([
        ("lab1.py", b"x = 1"), ("conftest.py", b"evil"), ("pytest.ini", b"[pytest]"),
        ("sitecustomize.py", b"evil"), ("data.csv", b"1,2"), ("image.png", b"\x89PNG"),
        ("report.docx", b"zip"),
    ])
    assert sorted(ws.files) == ["data.csv", "lab1.py"]
    assert ws.has_python


def test_workspace_zip_strips_common_top_folder_and_blocks_traversal():
    z = make_zip({"project/lab1.py": b"x = 1", "project/util/helpers.py": b"y = 2",
                  "project/conftest.py": b"evil", "../../evil.py": b"evil",
                  "project/.git/hooks.py": b"evil", "project/pic.png": b"\x89PNG"})
    ws = build_workspace([("work.zip", z)])
    assert sorted(ws.files) == ["lab1.py", "util/helpers.py"]
    assert any("unsafe_path" in n for n in ws.notes)


def test_workspace_zip_without_common_folder_keeps_paths():
    ws = build_workspace([("w.zip", make_zip({"lab1.py": b"a", "tests_data/x.txt": b"b"}))])
    assert sorted(ws.files) == ["lab1.py", "tests_data/x.txt"]


def test_workspace_zip_skips_oversized_entries():
    z = make_zip({"big.py": b"a" * (3 * 1024 * 1024), "ok.py": b"x = 1"})
    ws = build_workspace([("w.zip", z)])
    assert sorted(ws.files) == ["ok.py"]


def test_workspace_notebook_becomes_python_with_magics_commented():
    nb = {"cells": [{"cell_type": "markdown", "source": ["# title"]},
                    {"cell_type": "code", "source": ["%matplotlib inline\n", "def f():\n", "    return 1"]}]}
    ws = build_workspace([("lab.ipynb", json.dumps(nb).encode())])
    code = ws.files["lab.py"].decode()
    assert "# %matplotlib inline" in code and "def f():" in code and "title" not in code


def test_workspace_broken_inputs_do_not_raise():
    ws = build_workspace([("bad.zip", b"not a zip"), ("bad.ipynb", b"{nope")])
    assert ws.files == {} and not ws.has_python


def test_materialize_writes_files_and_stays_inside_directory():
    ws = build_workspace([("w.zip", make_zip({"a/b/lab1.py": b"x = 1", "lab2.py": b"y = 2"}))])
    with tempfile.TemporaryDirectory() as d:
        materialize(ws, Path(d))
        assert (Path(d) / "lab2.py").read_bytes() == b"y = 2"
        assert (Path(d) / "a" / "b" / "lab1.py").exists() or (Path(d) / "b" / "lab1.py").exists()
