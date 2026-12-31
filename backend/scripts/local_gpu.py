"""Run a GPU training process under the same lease as the Ollama workers."""

import argparse
import subprocess  # nosec B404
from time import monotonic
from typing import Any

import httpx

from app.adapters.llm.gpu_queue import GpuLease, gpu_queue
from app.adapters.llm.ollama_gpu import TRAINING_MARKER, OllamaGpu, free_vram
from app.adapters.llm.ollama_provider import _request
from app.core.config import get_settings
from app.modules.llm.provider import LLMError


def _train(command: list[str], lease: GpuLease, timeout_seconds: int) -> int:
    lease.mark(TRAINING_MARKER)
    deadline = monotonic() + timeout_seconds
    try:
        # Arguments come from the operator CLI and are passed directly to the process.
        child = subprocess.Popen(command)  # nosec B603
    except OSError:
        lease.mark()
        raise
    try:
        while True:
            lease.check()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise LLMError("GPU 訓練程序已達時間上限", code="gpu_training_timeout")
            try:
                return child.wait(timeout=min(1, remaining))
            except subprocess.TimeoutExpired:
                continue
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        # If the child is still alive or Redis ownership was lost, keep the marker.
        lease.mark()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    train = commands.add_parser("train")
    train.add_argument("--timeout-seconds", type=int, default=14400)
    train.add_argument("command", nargs=argparse.REMAINDER)
    commands.add_parser("acknowledge-reset")
    args = parser.parse_args()
    if args.action == "train":
        command = args.command[1:] if args.command and args.command[0] == "--" else args.command
        if not command or args.timeout_seconds < 1:
            parser.error("train 需要子程序命令與正數 --timeout-seconds")

    settings = get_settings()
    wait_deadline = monotonic() + settings.ollama_queue_wait_seconds
    extra = args.timeout_seconds if args.action == "train" else 0
    try:
        with (
            httpx.Client(base_url=settings.ollama_base_url, trust_env=False) as client,
            gpu_queue(settings) as queue,
            queue.acquire(
                wait_deadline=wait_deadline,
                lease_deadline=wait_deadline + settings.ollama_recovery_seconds + extra + 10,
            ) as lease,
        ):

            def runtime(method: str, path: str, deadline: float, **kwargs: Any) -> dict[str, Any]:
                return _request(client, method, path, deadline, **kwargs)

            gpu = OllamaGpu(settings, lease, runtime)
            deadline = monotonic() + settings.ollama_recovery_seconds
            if args.action == "acknowledge-reset":
                if gpu.residents(deadline):
                    raise LLMError(
                        "Ollama 仍有常駐模型，請先確認 runtime 已重啟", code="gpu_recovery_required"
                    )
                lease.mark()
                print("已清除單 GPU 復原標記")
                return 0
            gpu.reconcile(deadline)
            gpu.unload(set(gpu.residents(deadline)), deadline)
            free = free_vram(settings.ollama_gpu_index)
            if free is not None and free < settings.ollama_gpu_headroom_mib:
                raise LLMError("GPU 剩餘顯存低於保留額度", code="gpu_vram_budget")
            return _train(command, lease, args.timeout_seconds)
    except (LLMError, OSError, subprocess.SubprocessError) as exc:
        print(exc)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
