"""Запуск внешнего процесса с жёсткими ограничениями времени и объёма вывода."""

import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass

TRUNCATED_MARK = "\n...[вывод обрезан]...\n".encode("utf-8")


@dataclass
class ProcessResult:
    exit_code: int | None
    output: bytes
    timed_out: bool
    flooded: bool
    total_bytes: int


def run_limited(
    cmd: list[str],
    *,
    timeout_s: float,
    hard_limit_bytes: int = 5 * 1024 * 1024,
    head_bytes: int = 100_000,
    tail_bytes: int = 100_000,
    on_kill: Callable[[], None] | None = None,
) -> ProcessResult:
    """Выполняет команду, не накапливая в памяти больше head+tail байт вывода.

    timed_out: превышено время; flooded: вывод превысил hard_limit_bytes (процесс убит).
    on_kill вызывается перед убийством процесса (для Docker: docker kill <имя>).
    """
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
    )
    head, tail = bytearray(), bytearray()
    state = {"total": 0, "flooded": False}

    def kill() -> None:
        if on_kill is not None:
            try:
                on_kill()
            except Exception:
                pass
        try:
            proc.kill()
        except ProcessLookupError:
            pass

    def reader() -> None:
        stream = proc.stdout
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                break
            state["total"] += len(chunk)
            rest = chunk
            if len(head) < head_bytes:
                take = chunk[: head_bytes - len(head)]
                head.extend(take)
                rest = chunk[len(take):]
            if rest:
                tail.extend(rest)
                if len(tail) > tail_bytes:
                    del tail[: len(tail) - tail_bytes]
            if state["total"] > hard_limit_bytes and not state["flooded"]:
                state["flooded"] = True
                kill()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill()
        proc.wait()
    thread.join(timeout=5)

    if state["total"] <= head_bytes + tail_bytes:
        output = bytes(head) + bytes(tail)
    else:
        output = bytes(head) + TRUNCATED_MARK + bytes(tail)
    return ProcessResult(proc.returncode, output, timed_out, state["flooded"], state["total"])
