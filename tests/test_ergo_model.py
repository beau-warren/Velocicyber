"""Offline Ergo deployment contracts; no real weights or paid resources."""

import ast
import asyncio
import importlib.util
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from textual.widgets import Input, Static

from velocicyber.config import API_MODELS, DEFAULT_API_MODEL, Settings
from velocicyber.engine.context import ContextBudget
from velocicyber.models.catalog import model_catalog
from velocicyber.models.gpu_profiles import ERGO_REPO
from velocicyber.providers.lambda_cloud import GPUManager
from velocicyber.state import GPUStatus, State
from velocicyber.ui.app import VelocicyberApp

ROOT = Path(__file__).resolve().parents[1]
WEIGHT_BYTES = 626_061_868_552


@pytest.fixture
def ergo(settings, monkeypatch):
    import huggingface_hub

    settings.local_model = ERGO_REPO
    settings.options.update(LAMBDA_SSH_KEY_NAME="fixture", SSH_PRIVATE_KEY="fake-key")
    (settings.root / "fake-key").write_text("fixture")
    for name in ("config/locks/serving.lock.json", "scripts/runtime/serve_model.py"):
        path = settings.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    (settings.root / "config.json").write_text(
        json.dumps(
            {
                "architectures": ["ErgoForCausalLM"],
                "model_type": "ergo",
                "max_position_embeddings": 1048576,
                "num_attention_heads": 64,
                "quantization_config": {"quant_method": "mxfp4"},
            }
        )
    )
    (settings.root / "model.safetensors.index.json").write_text(
        json.dumps(
            {
                "weight_map": {
                    "a": "model-00001-of-00002.safetensors",
                    "b": "model-00002-of-00002.safetensors",
                },
            }
        )
    )
    sizes = {
        "model-00001-of-00002.safetensors": WEIGHT_BYTES // 2,
        "model-00002-of-00002.safetensors": WEIGHT_BYTES // 2,
        "config.json": 400,
        "model.safetensors.index.json": 200,
        "generation_config.json": 200,
        "chat_template.jinja": 1000,
        "tokenizer.json": 1000,
        "tokenizer_config.json": 100,
        "tokenizer.model": 1000,
        "assets/benchmarks.png": 100,
        "Amazon_Ergo_Public_Summary_of_Training_Content.pdf": 100,
    }
    info = SimpleNamespace(
        sha="a" * 40,
        siblings=[
            SimpleNamespace(rfilename=name, size=size, lfs=SimpleNamespace(sha256="b" * 64))
            for name, size in sizes.items()
        ],
    )
    monkeypatch.setattr(
        huggingface_hub, "HfApi", lambda **kw: SimpleNamespace(model_info=lambda *a, **kw: info)
    )
    monkeypatch.setattr(
        huggingface_hub,
        "hf_hub_download",
        lambda repo, filename, **kw: str(settings.root / filename),
    )
    return GPUManager(settings, State()), info


def test_cyberseek_default_and_explicit_api_override(tmp_path):
    assert DEFAULT_API_MODEL == "adverserial/cyberseek" and next(iter(API_MODELS)) == "cyberseek"
    assert (
        Settings(root=tmp_path, local_model="", dataset_repo="").api_profile[1] == DEFAULT_API_MODEL
    )
    assert Settings.load(tmp_path).api_profile[1] == DEFAULT_API_MODEL
    assert Settings.load(ROOT).api_profile[1] == DEFAULT_API_MODEL
    (tmp_path / "Modules.txt").write_text("API_MODEL=lordx64/cyberglm\n")
    assert Settings.load(tmp_path).api_model == "lordx64/cyberglm"


def test_ergo_manifest_and_context(ergo):
    manager, _ = ergo
    spec = manager.inspect_model()
    assert spec.weight_bytes == WEIGHT_BYTES and spec.required_gib == 1024
    assert spec.tool_parser == spec.reasoning_parser == "ergo"
    assert spec.context_window == manager.settings.local_context_window() == 65536
    assert (
        model_catalog(spec.repo, ContextBudget(spec.context_window), "instructions")["models"][0][
            "context_window"
        ]
        == 65536
    )
    assert "@sha256:" in manager.serving_image(spec)
    names = {f["filename"] for f in spec.download_files}
    assert "tokenizer.model" in names and "chat_template.jinja" in names
    assert not any("/" in name or name.endswith(".pdf") for name in names)


@pytest.mark.parametrize(
    "missing",
    [
        "tokenizer.model",
        "chat_template.jinja",
        "model.safetensors.index.json",
        "model-00002-of-00002.safetensors",
    ],
)
def test_incomplete_checkpoint_stops_before_capacity_request(ergo, missing):
    manager, info = ergo
    info.siblings = [file for file in info.siblings if file.rfilename != missing]
    with pytest.raises(ValueError, match="checkpoint"):
        manager.plan(1440)
    assert manager._client is None


@pytest.mark.parametrize("change", ["architecture", "quantization", "context", "checksum"])
def test_changed_checkpoint_stops_before_launch(ergo, change):
    manager, info = ergo
    path = manager.settings.root / "config.json"
    config = json.loads(path.read_text())
    if change == "architecture":
        config["architectures"] = ["OtherForCausalLM"]
    if change == "quantization":
        config["quantization_config"]["quant_method"] = "mxfp8"
    if change == "context":
        config["max_position_embeddings"] = 8192
    if change == "checksum":
        info.siblings[0].lfs.sha256 = ""
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError):
        manager.plan(1440)
    assert manager._client is None


@pytest.mark.parametrize("memory", [80, 180, 360, 640, 720])
def test_small_instances_rejected_before_capacity_request(ergo, memory):
    manager, _ = ergo
    with pytest.raises(ValueError, match="too small"):
        manager.plan(memory)
    assert manager._client is None


@pytest.mark.parametrize(
    "family,ram,disk,allowed",
    [
        ("B200", 2900, 22528, True),
        ("A100", 2900, 22528, False),
        ("B200", 512, 22528, False),
        ("B200", 2900, 1024, False),
    ],
)
def test_ergo_capacity_and_launch_consent(ergo, family, ram, disk, allowed):
    manager, _ = ergo
    offer = {
        "instance_type": {
            "name": "gpu_8x_" + family.lower(),
            "gpu_description": f"{family} 180GB",
            "architecture": "x86_64",
            "price_cents_per_hour": 6152,
            "specs": {"gpus": 8, "memory_gib": ram, "storage_gib": disk},
        },
        "regions_with_capacity_available": [{"name": "test-region"}],
    }
    manager._client = SimpleNamespace(catalog=lambda: {"offer": offer})
    if allowed:
        plan = manager.plan(1440)
        assert plan.gpu_count == 8 and plan.hourly_cents == 6152
        with pytest.raises(PermissionError):
            manager.launch(plan)
    else:
        with pytest.raises(ValueError, match="No available"):
            manager.plan(1440)
    assert not manager.state.instance_id
    manager.state.instance_type, manager.state.gpu_count = "gpu_4x_b200", 4
    with pytest.raises(ValueError, match="incompatible"):
        manager.validate_loaded_hardware(manager.spec)


async def test_remote_launch_is_pinned_and_uses_ergo_runtime(ergo, monkeypatch):
    manager, _ = ergo
    manager.state.gpu_status = GPUStatus.RUNNING
    manager.state.instance_type, manager.state.instance_ip = "gpu_8x_b200", "192.0.2.1"
    manager.state.gpu_count, manager.state.total_vram_gib = 8, 1440
    captured = {}

    class Process:
        returncode = 0

        def __init__(self):
            self.stdin = self
            self.stdout, self.stderr = asyncio.StreamReader(), asyncio.StreamReader()
            self.stdout.feed_eof()
            self.stderr.feed_eof()

        def write(self, program):
            captured.update(
                json.loads(ast.literal_eval(ast.parse(program).body[-1].value.args[0].args[0]))
            )

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait(self):
            return 0

    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=Process()))
    monkeypatch.setattr(manager, "connect", AsyncMock())
    await manager.deploy()
    module_spec = importlib.util.spec_from_file_location(
        "ergo_serve", ROOT / "scripts/runtime/serve_model.py"
    )
    serving = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(serving)
    commands = []
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: manager.settings.root))
    monkeypatch.setattr(
        serving.subprocess,
        "run",
        lambda args, **kw: commands.append(args) or SimpleNamespace(returncode=0, stdout="true\n"),
    )
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=2000 * 2**30))
    serving.serve(captured)
    launch = commands[-1]
    assert launch[launch.index("--entrypoint") + 1] == "vllm"
    assert launch[launch.index(captured["image"]) + 1 :][:2] == ["serve", ERGO_REPO]
    for flag, value in (
        ("--tensor-parallel-size", "8"),
        ("--max-model-len", "65536"),
        ("--max-num-seqs", "1"),
        ("--tool-call-parser", "ergo"),
        ("--reasoning-parser", "ergo"),
    ):
        assert launch[launch.index(flag) + 1] == value
    assert "--enable-expert-parallel" in launch and "VLLM_USE_RUST_FRONTEND=1" in launch
    assert "--speculative-config" not in launch and "--trust-remote-code" not in launch
    assert "--privileged" not in launch and "--network" not in launch
    assert "HF_HUB_OFFLINE=1" in launch and "127.0.0.1:8000:8000" in launch
    assert any("get_tool_parser('ergo')" in arg for cmd in commands for arg in cmd)
    path = manager.settings.root / "config/locks/serving.lock.json"
    lock = json.loads(path.read_text())
    lock["model_images"][ERGO_REPO]["image"] = "vllm/vllm-openai:latest"
    path.write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="pinned official"):
        manager.serving_image(manager.spec)


@pytest.mark.parametrize("failure", ["", "text", "tool", "followup"])
async def test_readiness_preserves_reasoning_and_requires_tool_roundtrip(
    ergo, monkeypatch, failure
):
    manager, _ = ergo
    requests = []

    def respond(request):
        if request.url.path == "/health":
            return httpx.Response(200)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": ERGO_REPO, "max_model_len": 65536}]})
        body = json.loads(request.content)
        requests.append(body)
        assert body["max_tokens"] == 2048 and body["temperature"] == 1.0 and body["top_p"] == 0.99
        assert "chat_template_kwargs" not in body and "reasoning_effort" not in body
        message = {"content": "OK", "reasoning": "Readiness marker."}
        if (failure == "text" and len(requests) == 1) or (
            failure == "followup" and len(body["messages"]) == 3
        ):
            message["content"] = ""
        if "tools" in body and failure != "tool":
            message = {
                "tool_calls": [
                    {
                        "id": "probe",
                        "type": "function",
                        "function": {
                            "name": "readiness_probe",
                            "arguments": '{"value":"OK"}',
                        },
                    }
                ]
            }
        if len(body["messages"]) == 3:
            assert body["messages"][2]["tool_call_id"] == "probe"
        return httpx.Response(200, json={"choices": [{"message": message}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(**kw, transport=httpx.MockTransport(respond))
    )
    manager.tunnel = SimpleNamespace(returncode=None)
    manager.state.gpu_status = GPUStatus.RUNNING
    if failure:
        with pytest.raises(RuntimeError, match="no text|parser check failed"):
            await manager.check_ready()
        assert not manager.state.model_ready
    else:
        assert await manager.check_ready() and len(requests) == 3


async def test_ergo_menu_matches_existing_confirmation_flow(settings):
    assert ERGO_REPO in Settings.load(ROOT).gpu_model_choices
    settings.options["LOCAL_MODEL_OPTIONS"] = ERGO_REPO
    settings.local_model = ""
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test() as pilot:
        app.menu_selected("local")
        await pilot.pause()
        app.screen.query_one(Input).value = "ergo"
        await pilot.press("enter")
        assert app.screen.id == "local-model-choice"
        app.screen.query_one(Input).value = "more details"
        await pilot.press("enter")
        text = str(app.screen.query_one("#model-details-body Static", Static).render())
        for detail in (
            "1440 GB",
            "8× B200",
            "64K",
            "626.06 GB",
            "1536 GiB disk",
            "1–3 hours",
            "61.52/hour",
        ):
            assert detail in text
        await pilot.press("escape")
        assert not settings.local_model and app.gpu._client is None
