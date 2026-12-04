"""Offline Qwen4 checkpoint, Lambda planning, deployment and menu checks."""

import ast
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from textual.widgets import Input, Static

from velocicyber.config import Settings
from velocicyber.engine.context import ContextBudget
from velocicyber.models.catalog import model_catalog
from velocicyber.models.gpu_profiles import CYBER_FROST_35B_REPO
from velocicyber.models.startup import model_details
from velocicyber.providers.lambda_cloud import GPUManager
from velocicyber.state import GPUStatus, State
from velocicyber.ui.app import VelocicyberApp

ROOT = Path(__file__).resolve().parents[1]
# Public shard sizes at a628c9747c18d4f775df1af466fae1ee09383387; no weight payloads.
SHARD_BYTES = (3840087952, 3840087968, 3840087968, 3840087968, 3840087968, 3840087968, 3840087968, 3840087968, 3840087976, 3840087976, 3657863056, 3758097088, 3221226048, 3221226048, 3221226041, 3221226043, 3221291715, 3221226045, 3238003399, 3223389030, 3225420506, 3221226045, 3221242569, 3221226045, 3222274745, 3221226045, 3292529649, 3223323340, 3221291735, 3221242570, 3990681339, 3983571639, 1775812052)


@pytest.fixture
def frost(settings, monkeypatch):
    import huggingface_hub

    settings.local_model = CYBER_FROST_35B_REPO
    settings.options.update(LAMBDA_SSH_KEY_NAME="fixture", SSH_PRIVATE_KEY="fake-key")
    (settings.root / "fake-key").write_text("fixture")
    lock = json.loads((ROOT / "config/locks/serving.lock.json").read_text())
    pin = lock["model_images"][CYBER_FROST_35B_REPO]
    files = settings.root / "metadata"
    files.mkdir()
    weights = [SimpleNamespace(
        rfilename=f"model-{i:05d}-of-00033.safetensors", size=size,
        lfs=SimpleNamespace(sha256=f"{i:064x}"),
    ) for i, size in enumerate(SHARD_BYTES, 1)]
    for name in pin["metadata_sha256"]:
        (files / name).write_text("{}" if name.endswith(".json") else "# inert test fixture\n")
    (files / "config.json").write_text(json.dumps({
        "architectures": ["Qwen4MoeForConditionalGeneration"], "model_type": "qwen4_moe",
        "text_config": {"num_attention_heads": 16, "max_position_embeddings": 1048576,
                        "mamba_ssm_dtype": "float32", "dtype": "bfloat16"},
    }))
    (files / "model.safetensors.index.json").write_text(json.dumps({
        "weight_map": {f"tensor{i}": f.rfilename for i, f in enumerate(weights)},
    }))
    pin["metadata_sha256"] = {name: hashlib.sha256((files / name).read_bytes()).hexdigest()
                              for name in pin["metadata_sha256"]}
    (settings.root / "config/locks/serving.lock.json").write_text(json.dumps(lock))
    script = settings.root / "scripts/runtime/serve_model.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes((ROOT / "scripts/runtime/serve_model.py").read_bytes())
    info = SimpleNamespace(sha=pin["reviewed_model_revision"], siblings=weights + [
        SimpleNamespace(rfilename=name, size=(files / name).stat().st_size, lfs=None)
        for name in pin["metadata_sha256"]
    ] + [SimpleNamespace(rfilename="unreviewed.py", size=10, lfs=None)])
    calls = []

    def model_info(repo, **kw):
        calls.append(kw)
        assert kw["revision"] == pin["reviewed_model_revision"]
        return info

    monkeypatch.setattr(huggingface_hub, "HfApi", lambda **kw: SimpleNamespace(model_info=model_info))
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda repo, name, **kw: str(files / name))
    manager = GPUManager(settings, State())
    manager.fixture_info, manager.fixture_calls = info, calls
    return manager


def test_inspection_keeps_all_indexed_weights_and_caps_engine_context(frost):
    before = (frost.settings.root / "metadata/config.json").read_bytes()
    spec = frost.inspect_model()
    assert spec.architecture == "qwen4_moe" and spec.backend == "vllm"
    assert spec.revision == "a628c9747c18d4f775df1af466fae1ee09383387" and spec.weight_bytes == 113646722472
    assert spec.required_gib == 144 and spec.context_window == 65536
    assert spec.tool_parser == "qwen4" and spec.reasoning_parser == "qwen4"
    weights = [f for f in spec.download_files if f["filename"].endswith(".safetensors")]
    assert len(weights) == 33 and sum(f["size"] for f in weights) == spec.weight_bytes
    assert "unreviewed.py" not in {f["filename"] for f in spec.download_files}
    assert len(spec.download_files) == 44
    assert all(f["sha256"] for f in spec.download_files)
    assert all("/" not in f["filename"] for f in spec.download_files)
    assert (frost.settings.root / "metadata/config.json").read_bytes() == before
    frost.settings.options["VLLM_IMAGE"] = "unvalidated-image"
    assert "@sha256:" in frost.serving_image(spec)
    catalog = model_catalog(spec.repo, ContextBudget(spec.context_window), "instructions")
    assert catalog["models"][0]["context_window"] == 65536


@pytest.mark.parametrize("memory", [24, 40, 48, 80])
def test_small_gpu_rejected_before_requesting_lambda(frost, memory):
    with pytest.raises(ValueError, match="too small"):
        frost.plan(memory)
    assert frost._client is None


def offer(*, family="B200", ram=224, disk=1024, count=1):
    return {
        "instance_type": {
            "name": f"gpu_{count}x_{family.lower()}", "gpu_description": f"{family} 180GB",
            "architecture": "x86_64", "price_cents_per_hour": 100,
            "specs": {"gpus": count, "memory_gib": ram, "storage_gib": disk},
        },
        "regions_with_capacity_available": [{"name": "test-region"}],
    }


@pytest.mark.parametrize("count,memory", [(1, 180), (2, 360)])
def test_single_and_cluster_plans_require_explicit_launch_approval(frost, count, memory):
    frost._client = SimpleNamespace(catalog=lambda: {"offer": offer(count=count)})
    plan = frost.plan(memory)
    assert plan.gpu_count == count and plan.total_vram_gib == memory
    with pytest.raises(PermissionError):
        frost.launch(plan)
    assert not frost.state.instance_id


@pytest.mark.parametrize("row", [offer(family="A100"), offer(ram=128), offer(disk=128), offer(family="H100")])
def test_incompatible_instance_is_not_offered(frost, row):
    frost._client = SimpleNamespace(catalog=lambda: {"offer": row})
    with pytest.raises(ValueError, match="192 GiB host RAM and 256 GiB disk"):
        frost.plan(180)


def test_architecture_change_stops_planning_before_lambda(frost):
    config = frost.settings.root / "metadata/config.json"
    config.write_text(json.dumps({"model_type": "different"}))
    with pytest.raises(ValueError, match="architecture changed"):
        frost.plan(180)
    assert frost._client is None


async def test_deployment_carries_manifest_and_correct_vllm_arguments(frost, monkeypatch):
    frost.settings.options["LOCAL_MODEL_CONTEXT_WINDOWS"] = json.dumps({CYBER_FROST_35B_REPO: 1048576})
    frost.state.gpu_status = GPUStatus.RUNNING
    frost.state.instance_type = "gpu_1x_b200"
    frost.state.instance_ip = "192.0.2.1"
    frost.state.gpu_count, frost.state.total_vram_gib = 1, 180
    captured = {}

    class Process:
        returncode = 0

        def __init__(self):
            self.stdin = self
            self.stdout, self.stderr = asyncio.StreamReader(), asyncio.StreamReader()
            self.stdout.feed_eof()
            self.stderr.feed_eof()

        def write(self, program):
            tree = ast.parse(program)
            captured.update(json.loads(ast.literal_eval(tree.body[-1].value.args[0].args[0])))

        async def drain(self): pass
        def close(self): pass
        async def wait(self): return 0

    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=Process()))
    monkeypatch.setattr(frost, "connect", AsyncMock())
    await asyncio.wait_for(frost.deploy(), timeout=15)
    assert captured["context_window"] == 65536 and captured["max_num_seqs"] == 1
    assert captured["weight_bytes"] == 113646722472
    assert len([f for f in captured["download_files"] if f["filename"].endswith(".safetensors")]) == 33
    module_spec = importlib.util.spec_from_file_location("frost_serve", ROOT / "scripts/runtime/serve_model.py")
    serving = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(serving)
    commands = []
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: frost.settings.root))
    monkeypatch.setattr(serving.subprocess, "run", lambda args, **kw:
                        commands.append(args) or SimpleNamespace(returncode=0, stdout="true\n"))
    monkeypatch.setattr(serving, "download_safetensors", lambda *a: None)
    serving.serve(captured)
    launch = commands[-1]
    for flag, value in {
        "--tensor-parallel-size": "1", "--max-model-len": "65536",
        "--max-num-seqs": "1", "--dtype": "bfloat16",
        "--tool-call-parser": "qwen4",
        "--reasoning-parser": "qwen4", "--served-model-name": CYBER_FROST_35B_REPO,
    }.items():
        assert launch[launch.index(flag) + 1] == value
    assert "--language-model-only" in launch and "HF_HUB_OFFLINE=1" in launch
    assert "--speculative-config" not in launch and "--trust-remote-code" in launch
    assert launch[launch.index("--tokenizer-mode") + 1] == "qwen4"
    assert launch[launch.index("--kv-cache-dtype") + 1] == "nvfp4"
    assert launch[launch.index("--gpu-memory-utilization") + 1] == "0.85"
    assert launch[launch.index("--code-revision") + 1] == captured["revision"]
    assert launch[launch.index("--tokenizer-revision") + 1] == captured["revision"]
    assert "--env-file" not in launch and "HF_TOKEN=" in launch
    assert "VLLM_USE_RUST_FRONTEND=1" in launch
    assert "--privileged" not in launch and "--network" not in launch
    assert "127.0.0.1:8000:8000" in launch
    preflight = next(cmd[-1] for cmd in commands if "-c" in cmd)
    assert "Qwen4MoeForConditionalGeneration" in preflight
    assert "get_tool_parser('qwen4')" in preflight and "inkling" not in preflight
    assert frost._client is None and not frost.state.model_ready


@pytest.mark.parametrize("failure", ["", "tool", "result"])
async def test_ready_requires_a_valid_coding_tool_response(frost, monkeypatch, failure):
    requests = []
    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": CYBER_FROST_35B_REPO, "max_model_len": 65536}]})
        body = json.loads(request.content)
        requests.append(body)
        assert body["reasoning_effort"] == "none" and body["max_tokens"] == 256
        is_result = body["messages"][-1]["role"] == "tool"
        message = {"content": "" if failure == "result" and is_result else "OK"}
        if "tools" in body and failure != "tool":
            message = {"tool_calls": [{"type": "function", "function": {
                "name": "readiness_probe", "arguments": '{"value":"OK"}',
            }}]}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw:
                        client(**kw, transport=httpx.MockTransport(handler)))
    frost.tunnel = SimpleNamespace(returncode=None)
    frost.state.gpu_status = GPUStatus.RUNNING
    if not failure:
        assert await frost.check_ready()
        assert frost.state.active_provider == "local" and len(requests) == 3
    else:
        with pytest.raises(RuntimeError, match="coding-tool parser check failed|tool-result follow-up returned no text"):
            await frost.check_ready()
        assert not frost.state.model_ready


async def test_menu_details_and_confirmation_are_offline(settings):
    configured = Settings.load(ROOT)
    assert CYBER_FROST_35B_REPO in configured.gpu_model_choices and not configured.local_model
    assert CYBER_FROST_35B_REPO not in configured.pi_model_choices
    settings.local_model = ""
    settings.options["LOCAL_MODEL_OPTIONS"] = CYBER_FROST_35B_REPO
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test() as pilot:
        app.menu_selected("local")
        await pilot.pause()
        app.screen.query_one(Input).value = "Cyber-Frost-35B"
        await pilot.press("enter")
        assert app.screen.id == "local-model-choice" and not settings.local_model
        app.screen.query_one(Input).value = "more details"
        await pilot.press("enter")
        assert app.screen.id == "local-model-details"
        details = app.screen.query_one("#model-details-body Static", Static).render()
        assert "180 GB (B200)" in str(details) and "Projected" in str(details)
        assert "64K" in str(details) and "113.65 GB" in str(details)
        app.screen.query_one(Input).value = "confirm"
        await pilot.press("enter")
        assert settings.local_model == CYBER_FROST_35B_REPO and app.state.gpu_status == GPUStatus.STOPPED
        assert app.gpu._client is None and not app.state.model_ready
    assert "1M context" in model_details(CYBER_FROST_35B_REPO)
    assert "not enabled" in model_details(CYBER_FROST_35B_REPO)


@pytest.mark.parametrize("filename", ["tokenization_qwen4.py", "encoding_qwen4.py", "processing_qwen4.py",
                                    "tokenizer_config.json", "processor_config.json"])
def test_changed_publisher_code_or_config_blocks_before_lambda(frost, filename):
    (frost.settings.root / "metadata" / filename).write_text("changed bytes")
    with pytest.raises(ValueError, match="checksum mismatch"):
        frost.plan(180)
    assert frost._client is None and frost.spec is None


@pytest.mark.parametrize("filename", ["tiktoken.model", "tokenization_qwen4.py", "model.safetensors.index.json"])
def test_missing_required_files_block_before_lambda(frost, filename):
    frost.fixture_info.siblings = [f for f in frost.fixture_info.siblings if f.rfilename != filename]
    with pytest.raises(ValueError, match="incomplete"):
        frost.plan(180)
    assert frost._client is None


def test_hub_cannot_substitute_an_unreviewed_revision(frost):
    frost.fixture_info.sha = "b" * 40
    with pytest.raises(ValueError, match="revision does not match"):
        frost.plan(180)
    assert frost._client is None


@pytest.mark.parametrize("field,value", [("reviewed_model_revision", "main"), ("metadata_sha256", {})])
def test_missing_pin_stops_before_launch(frost, field, value):
    path = frost.settings.root / "config/locks/serving.lock.json"
    lock = json.loads(path.read_text())
    lock["model_images"][CYBER_FROST_35B_REPO][field] = value
    path.write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="requires"):
        frost.plan(180)
    assert frost._client is None


def test_indexed_shard_omission_blocks_before_lambda(frost):
    frost.fixture_info.siblings.pop(0)
    with pytest.raises(ValueError, match="shard index"):
        frost.plan(180)
    assert frost._client is None


def test_mutable_runtime_image_is_rejected(frost):
    spec = frost.inspect_model()
    path = frost.settings.root / "config/locks/serving.lock.json"
    lock = json.loads(path.read_text())
    lock["model_images"][CYBER_FROST_35B_REPO]["image"] = "vllm/vllm-openai:qwen4"
    path.write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="pinned official"):
        frost.serving_image(spec)
