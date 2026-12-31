from time import monotonic
from types import SimpleNamespace

import pytest

from app.adapters.llm import ollama_gpu
from app.adapters.llm.ollama_gpu import MIB, OllamaGpu
from app.modules.llm.provider import LLMError

MODEL = "model:4b"
DIGEST = "ab" * 32
BODY = {"model": MODEL, "options": {"num_ctx": 8192}}


def _resident(name: str = MODEL, *, size: int = 4000) -> dict:
    return {"name": name, "digest": DIGEST, "size_vram": size * MIB, "context_length": 8192}


class FakeRuntime:
    def __init__(self, *, residents: list[dict] | None = None, errors: list[str] = ()) -> None:
        self.live = {row["name"]: row for row in residents or []}
        self.errors = list(errors)
        self.chats = []
        self.unloads = []
        self.confirm_unload = True

    def __call__(self, method: str, path: str, deadline: float, **kwargs) -> dict:
        if path == "/api/ps":
            return {"models": list(self.live.values())}
        assert method == "POST"
        body = kwargs["json"]
        if path == "/api/generate":
            assert body["keep_alive"] == 0
            self.unloads.append(body["model"])
            if self.confirm_unload:
                self.live.pop(body["model"], None)
            return {"done": self.confirm_unload, "done_reason": "unload"}
        assert path == "/api/chat"
        self.chats.append(body)
        if self.errors:
            raise LLMError("synthetic failure", code=self.errors.pop(0))
        self.live.setdefault(MODEL, _resident())
        return {"done": True}


@pytest.fixture(autouse=True)
def enough_vram(monkeypatch):
    monkeypatch.setattr(ollama_gpu, "free_vram", lambda index: 9000)


def _manager(runtime: FakeRuntime, interrupted: str = "") -> tuple[OllamaGpu, list[str]]:
    settings = SimpleNamespace(
        ollama_gpu_index=0,
        ollama_gpu_budget_mib=12288,
        ollama_gpu_headroom_mib=1024,
        ollama_keep_alive_seconds=300,
        ollama_recovery_seconds=1,
    )
    marks: list[str] = []
    lease = SimpleNamespace(
        mark=lambda value="": marks.append(value),
        check=lambda: None,
        interrupted_operation=interrupted,
    )
    return OllamaGpu(settings, lease, runtime), marks


def _chat(gpu: OllamaGpu) -> dict:
    return gpu.chat(BODY, digest=DIGEST, model_bytes=3500 * MIB, deadline=monotonic() + 3)


def test_evicts_other_model_and_keeps_same_profile_warm() -> None:
    runtime = FakeRuntime(residents=[_resident("other:9b")])
    gpu, marks = _manager(runtime)
    assert _chat(gpu)["done"]
    assert _chat(gpu)["done"]
    assert runtime.unloads == ["other:9b"]
    assert len(runtime.chats) == 2
    assert marks == [f"ollama:{MODEL}", "", f"ollama:{MODEL}", ""]


def test_oom_retries_one_time_only_with_same_body_after_unload() -> None:
    runtime = FakeRuntime(residents=[_resident()], errors=["oom"])
    gpu, marks = _manager(runtime)
    assert _chat(gpu)["done"]
    assert runtime.chats[0] == runtime.chats[1]
    runtime.errors = ["oom"]
    with pytest.raises(LLMError) as exc:
        _chat(gpu)
    assert exc.value.code == "oom"
    assert runtime.unloads == [MODEL, MODEL]
    assert len(runtime.chats) == 3
    assert marks[-1] == ""


def test_unconfirmed_unload_keeps_marker_and_skips_retry() -> None:
    runtime = FakeRuntime(residents=[_resident()], errors=["oom"])
    runtime.confirm_unload = False
    gpu, marks = _manager(runtime)
    with pytest.raises(LLMError) as exc:
        _chat(gpu)
    assert exc.value.code == "oom"
    assert len(runtime.chats) == 1
    assert marks == [f"ollama:{MODEL}"]


def test_cold_timeout_is_never_retried_or_assumed_idle() -> None:
    runtime = FakeRuntime(errors=["timeout"])
    gpu, marks = _manager(runtime)
    with pytest.raises(LLMError) as exc:
        _chat(gpu)
    assert exc.value.code == "timeout"
    assert len(runtime.chats) == 1
    assert marks == [f"ollama:{MODEL}"]
    recovery, _ = _manager(runtime, interrupted=marks[0])
    with pytest.raises(LLMError) as exc:
        recovery.reconcile(monotonic() + 1)
    assert exc.value.code == "gpu_recovery_required"


def test_orphaned_resident_model_is_unloaded_before_reuse() -> None:
    runtime = FakeRuntime(residents=[_resident()])
    gpu, marks = _manager(runtime, interrupted=f"ollama:{MODEL}")
    gpu.reconcile(monotonic() + 1)
    assert runtime.unloads == [MODEL]
    assert marks == [""]


def test_interrupted_training_is_never_recovered_by_unloading_ollama() -> None:
    runtime = FakeRuntime()
    gpu, marks = _manager(runtime, interrupted="training")
    with pytest.raises(LLMError) as exc:
        gpu.reconcile(monotonic() + 1)
    assert exc.value.code == "gpu_recovery_required"
    assert not marks


def test_admission_refuses_cold_load_when_host_memory_is_short(monkeypatch) -> None:
    monkeypatch.setattr(ollama_gpu, "free_vram", lambda index: 4100)
    runtime = FakeRuntime()
    gpu, marks = _manager(runtime)
    with pytest.raises(LLMError) as exc:
        _chat(gpu)
    assert exc.value.code == "gpu_vram_budget"
    assert not marks
    assert not runtime.chats


def test_oversized_gpu_residency_is_unloaded_before_reply(monkeypatch) -> None:
    runtime = FakeRuntime()
    handle = runtime.__call__

    def oversized(method: str, path: str, deadline: float, **kwargs) -> dict:
        payload = handle(method, path, deadline, **kwargs)
        if path == "/api/chat":
            runtime.live[MODEL] = _resident(size=12600)
        return payload

    gpu, marks = _manager(runtime)
    monkeypatch.setattr(gpu, "request", oversized)
    with pytest.raises(LLMError) as exc:
        _chat(gpu)
    assert exc.value.code == "gpu_vram_budget"
    assert runtime.unloads == [MODEL]
    assert marks[-1] == ""
