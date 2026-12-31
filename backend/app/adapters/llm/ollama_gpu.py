"""Ollama residency, memory admission and recovery while a GPU lease is held."""

import logging
import shutil
import subprocess  # nosec B404
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic, sleep
from typing import Any

from app.adapters.llm.gpu_queue import GpuLease
from app.core.config import Settings
from app.modules.llm.provider import LLMError

logger = logging.getLogger(__name__)
MIB = 1024 * 1024
MODEL_MARKER = "ollama:"
TRAINING_MARKER = "training"
_UNCERTAIN = frozenset({"timeout", "connection", "gpu_lease_lost", "invalid_response"})


@dataclass(frozen=True, slots=True)
class ResidentModel:
    name: str
    digest: str
    vram_bytes: int
    context_tokens: int | None


def free_vram(gpu_index: int) -> int | None:
    """Whole-device free memory in MiB, if this process can query the NVIDIA driver."""
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi is None:
        return None
    try:
        # The executable is resolved locally and the flags are fixed.
        output = subprocess.check_output(  # nosec B603
            [
                nvidia_smi,
                "-i",
                str(gpu_index),
                "--query-gpu=memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        free = int(output.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return free if free >= 0 else None


class OllamaGpu:
    def __init__(
        self,
        settings: Settings,
        lease: GpuLease,
        request: Callable[..., dict[str, Any]],
    ) -> None:
        self.settings = settings
        self.lease = lease
        self.request = request
        self._retry_available = True

    def residents(self, deadline: float) -> dict[str, ResidentModel]:
        rows = self.request("GET", "/api/ps", deadline).get("models")
        if not isinstance(rows, list):
            raise LLMError("無法確認 Ollama 常駐模型", code="gpu_state_unknown")
        models = {}
        for row in rows:
            if not isinstance(row, dict):
                raise LLMError("無法確認 Ollama 常駐模型", code="gpu_state_unknown")
            name, digest, vram = row.get("name"), row.get("digest"), row.get("size_vram")
            if (
                not isinstance(name, str)
                or not name
                or name in models
                or not isinstance(digest, str)
                or type(vram) is not int
                or vram < 0
            ):
                raise LLMError("無法確認 Ollama 常駐模型", code="gpu_state_unknown")
            models[name] = ResidentModel(name, digest, vram, row.get("context_length"))
        return models

    def unload(self, names: set[str], deadline: float) -> None:
        for name in sorted(names):
            self.lease.check()
            reply = self.request(
                "POST",
                "/api/generate",
                deadline,
                json={"model": name, "prompt": "", "keep_alive": 0, "stream": False},
            )
            if reply.get("done") is not True or reply.get("done_reason") != "unload":
                raise LLMError("Ollama 沒有確認卸載", code="gpu_recovery_required")
        while names.intersection(self.residents(deadline)):
            sleep(min(0.15, max(0, deadline - monotonic())))

    def reconcile(self, deadline: float) -> None:
        operation = self.lease.interrupted_operation
        if not operation:
            return
        if operation.startswith(MODEL_MARKER):
            self._recover(operation.removeprefix(MODEL_MARKER), deadline, uncertain=True)
            return
        raise LLMError("單 GPU 仍有未確認結束的訓練工作", code="gpu_recovery_required")

    def _recover(self, model: str, deadline: float, *, uncertain: bool) -> None:
        live = self.residents(deadline)
        # A cold request may still be loading even when /api/ps is empty.
        # An unload confirmation alone does not prove that such a request stopped.
        if uncertain and model not in live:
            raise LLMError("尚未證實 Ollama 的中斷請求已結束", code="gpu_recovery_required")
        self.unload({model, *live}, deadline)
        self.lease.mark()

    def _admit(
        self, model: str, digest: str, context: int, model_bytes: int | None, deadline: float
    ) -> None:
        live = self.residents(deadline)
        evict = {
            name
            for name, info in live.items()
            if name != model
            or info.digest != digest
            or (info.context_tokens is not None and info.context_tokens != context)
            or info.vram_bytes == 0
            or info.vram_bytes > self.settings.ollama_gpu_budget_mib * MIB
        }
        if evict:
            self.unload(evict, deadline)
        free = free_vram(self.settings.ollama_gpu_index)
        cold = model not in live or model in evict
        # The model file size is an estimate for a cold load. The runtime report
        # after inference also accounts for the resident context and other buffers.
        reserve = self.settings.ollama_gpu_headroom_mib
        if cold and model_bytes is not None:
            if model_bytes > self.settings.ollama_gpu_budget_mib * MIB:
                raise LLMError("新模型已超過 GPU 顯存額度", code="gpu_vram_budget")
            reserve += (model_bytes + MIB - 1) // MIB
        if free is not None and free < reserve:
            raise LLMError("GPU 可用顯存小於目前模型與保留額度", code="gpu_vram_budget")

    def _check_memory(self, model: str, digest: str, deadline: float) -> None:
        live = self.residents(deadline)
        loaded = live.get(model)
        if (
            len(live) != 1
            or loaded is None
            or loaded.digest != digest
            or loaded.vram_bytes == 0
            or loaded.vram_bytes > self.settings.ollama_gpu_budget_mib * MIB
        ):
            raise LLMError("Ollama 模型常駐狀態超出 GPU 顯存規則", code="gpu_vram_budget")
        free = free_vram(self.settings.ollama_gpu_index)
        if free is not None and free < self.settings.ollama_gpu_headroom_mib:
            raise LLMError("GPU 剩餘顯存低於保留額度", code="gpu_vram_budget")
        logger.info("Ollama GPU resident_bytes=%d free_mib=%s", loaded.vram_bytes, free)

    def chat(
        self, body: dict[str, Any], *, digest: str, model_bytes: int | None, deadline: float
    ) -> dict[str, Any]:
        model = body["model"]
        context = body["options"]["num_ctx"]
        body = {**body, "keep_alive": self.settings.ollama_keep_alive_seconds}
        while True:
            self._admit(model, digest, context, model_bytes, deadline)
            if monotonic() >= deadline:
                raise LLMError("Ollama 在送出前已達時間上限", code="timeout")
            self.lease.mark(MODEL_MARKER + model)
            if monotonic() >= deadline:
                self.lease.mark()
                raise LLMError("Ollama 在送出前已達時間上限", code="timeout")
            try:
                result = self.request("POST", "/api/chat", deadline, json=body)
                if result.get("done") is not True:
                    raise LLMError("Ollama 未確認推理結束", code="invalid_response")
                self._check_memory(model, digest, deadline)
            except LLMError as exc:
                uncertain = exc.code in _UNCERTAIN
                needs_recovery = uncertain or exc.code in {
                    "oom",
                    "gpu_vram_budget",
                    "gpu_state_unknown",
                    "provider_error",
                }
                if not needs_recovery:
                    self.lease.mark()
                    raise
                # Cleanup may finish after the request's deadline, but no retry can start then.
                try:
                    self._recover(
                        model,
                        monotonic() + self.settings.ollama_recovery_seconds,
                        uncertain=uncertain,
                    )
                except LLMError:
                    logger.warning("Ollama GPU 復原尚未完成，已保留復原標記")
                    raise exc from None
                if exc.code != "oom" or not self._retry_available or monotonic() >= deadline:
                    raise
                self._retry_available = False
                logger.info("Ollama OOM，卸載完成後以原設定重試一次")
            else:
                self.lease.mark()
                return result
