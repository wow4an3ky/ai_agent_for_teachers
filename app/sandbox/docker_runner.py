"""Запуск тестов в одноразовом Docker-контейнере с жёсткими ограничениями."""

import secrets
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.sandbox.process import run_limited
from app.sandbox.results import (
    Limits,
    RunOutcome,
    RunStatus,
    outcome_from_result,
    parse_marker,
    strip_marker,
)

RUNNER_DIR = Path(__file__).parent / "container"
STARTUP_GRACE_S = 5
OUTPUT_TAIL_CHARS = 20_000
LABEL = "academic-sandbox=1"


@dataclass
class DockerConfig:
    image: str = "academic-sandbox:latest"
    docker_bin: str = "docker"
    runtime: str = ""  # например, "runsc" для gVisor


def _mount(source: Path, target: str) -> list[str]:
    src = str(source.resolve())
    if "," in src:
        raise ValueError("Путь к папке не должен содержать запятую")
    return ["--mount", f"type=bind,source={src},target={target},readonly"]


def build_docker_command(
    cfg: DockerConfig, limits: Limits, name: str, token: str,
    workspace_dir: Path, tests_dir: Path,
) -> list[str]:
    cmd = [
        cfg.docker_bin, "run", "--rm", "--init", "--name", name, "--label", LABEL,
        "--pull", "never",
        "--network", "none",
        "--read-only",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "65534:65534",
        "--pids-limit", str(limits.pids),
        "--memory", f"{limits.memory_mb}m",
        "--memory-swap", f"{limits.memory_mb}m",
        "--cpus", str(limits.cpus),
        "--ulimit", "nofile=256:256",
        "--ulimit", "core=0",
        "--ulimit", "fsize=10485760:10485760",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
    ]
    if cfg.runtime:
        cmd += ["--runtime", cfg.runtime]
    cmd += _mount(workspace_dir, "/work")
    cmd += _mount(tests_dir, "/tests")
    cmd += _mount(RUNNER_DIR, "/runner")
    cmd += [
        "-w", "/work",
        "-e", f"RUN_TOKEN={token}",
        "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-e", "PYTHONUNBUFFERED=1",
        "-e", "PYTHONHASHSEED=0",
        "-e", "PYTHONPATH=/work",
        "-e", "HOME=/tmp",
        cfg.image,
        "python", "/runner/run_tests.py", "/tests/test_assignment.py",
    ]
    return cmd


class DockerRunner:
    def __init__(self, config: DockerConfig | None = None):
        self.config = config or DockerConfig()

    def _kill_container(self, name: str) -> None:
        for args in (["kill", name], ["rm", "-f", name]):
            try:
                subprocess.run([self.config.docker_bin, *args], capture_output=True, timeout=20)
            except Exception:
                pass

    def run_pytest(self, workspace_dir: Path, tests_dir: Path, limits: Limits) -> RunOutcome:
        token = secrets.token_hex(8)
        name = f"acad-run-{uuid.uuid4().hex[:12]}"
        cmd = build_docker_command(self.config, limits, name, token, workspace_dir, tests_dir)
        started = time.monotonic()
        try:
            res = run_limited(
                cmd,
                timeout_s=limits.timeout_s + STARTUP_GRACE_S,
                hard_limit_bytes=limits.max_output_bytes,
                on_kill=lambda: self._kill_container(name),
            )
        except FileNotFoundError:
            return RunOutcome(RunStatus.RUNNER_ERROR, output_tail="docker не найден в PATH")
        duration_ms = int((time.monotonic() - started) * 1000)
        text = res.output.decode("utf-8", "replace")
        tail = strip_marker(text, token)[-OUTPUT_TAIL_CHARS:]

        if res.timed_out:
            return RunOutcome(RunStatus.TIMEOUT, res.exit_code, duration_ms, output_tail=tail)
        if res.flooded:
            return RunOutcome(RunStatus.OUTPUT_LIMIT, res.exit_code, duration_ms, output_tail=tail)
        parsed = parse_marker(text, token)
        if parsed is not None:
            return outcome_from_result(parsed, res.exit_code, duration_ms, tail)
        if res.exit_code == 137:
            return RunOutcome(RunStatus.OOM_OR_KILLED, res.exit_code, duration_ms, output_tail=tail)
        return RunOutcome(RunStatus.RUNNER_ERROR, res.exit_code, duration_ms, output_tail=tail)

    def health(self) -> dict:
        info = {"docker_available": False, "image_present": False,
                "image": self.config.image, "runtime": self.config.runtime or None, "detail": None}
        try:
            ver = subprocess.run(
                [self.config.docker_bin, "version", "--format", "{{.Server.Version}}"],
                capture_output=True, text=True, timeout=15,
            )
            info["docker_available"] = ver.returncode == 0
            if ver.returncode != 0:
                info["detail"] = "Docker не отвечает: запустите Docker Desktop"
                return info
            img = subprocess.run(
                [self.config.docker_bin, "image", "inspect", self.config.image],
                capture_output=True, timeout=15,
            )
            info["image_present"] = img.returncode == 0
            if img.returncode != 0:
                info["detail"] = (
                    f"Образ {self.config.image} не найден. Соберите: "
                    "docker build -t academic-sandbox:latest docker/sandbox"
                )
        except FileNotFoundError:
            info["detail"] = "Команда docker не найдена"
        except subprocess.TimeoutExpired:
            info["detail"] = "Docker не ответил вовремя"
        return info
