"""The workstation profile is local, optional and independent from Lambda."""

import struct
import subprocess
from unittest.mock import AsyncMock

import pytest
from textual.widgets import Static

from velocicyber.config import Settings
from velocicyber.models.pi_profiles import P6000_MODEL
from velocicyber.providers import p6000
from velocicyber.providers.lambda_cloud import GPUManager
from velocicyber.providers.pi import PiModelManager
from velocicyber.state import GPUStatus, State
from velocicyber.ui.app import VelocicyberApp

DEVICES = """Available devices:
  CUDA0: Quadro P6000 (24000 MiB, 21000 MiB free)
  Vulkan0: NVIDIA RTX A6000 (48000 MiB, 45000 MiB free)
  Vulkan1: Quadro P6000 (24822 MiB, 22606 MiB free)
"""


@pytest.fixture
def gguf(settings):
    path = settings.root / "local model.gguf"
    key = b"general.architecture"
    path.write_bytes(
        b"GGUF" + struct.pack("<IQQQ", 3, 0, 1, len(key)) + key + struct.pack("<IQ", 8, 5) + b"llama"
    )
    return path


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(p6000.shutil, "which", lambda name: "/usr/bin/llama-server")
    result = subprocess.CompletedProcess([], 0, DEVICES)
    monkeypatch.setattr(p6000.subprocess, "run", lambda *a, **kw: result)
    return result


def test_private_registration_and_pinned_file(settings, gguf, server):
    assert P6000_MODEL not in settings.model_choices
    (settings.root / "Modules.txt").write_text("AUTO_UPDATE_HARNESS=ON\n")
    with pytest.raises(ValueError, match="checksum"):
        p6000.register(settings, gguf, "0" * 64)
    assert "P6000" not in (settings.root / "Modules.txt").read_text()
    digest = p6000.register(settings, gguf, p6000.checksum(gguf))
    saved = Settings.load(settings.root)
    assert saved.options["AUTO_UPDATE_HARNESS"] == "ON"
    assert saved.options["P6000_SHA256"] == digest
    assert (settings.root / "Modules.txt").stat().st_mode & 0o777 == 0o600
    assert saved.pi_model == P6000_MODEL and P6000_MODEL not in saved.gpu_model_choices
    assert P6000_MODEL in saved.model_choices
    manager = GPUManager(saved, State())
    with pytest.raises(ValueError, match="Lambda"):
        manager.inspect_model(P6000_MODEL)
    assert manager._client is None
    gguf.write_bytes(gguf.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="GGUF changed"):
        p6000.launch(saved, 18001)


def test_only_vulkan_p6000_and_loopback(settings, gguf, server, monkeypatch):
    monkeypatch.setenv("GITHUB_API", "synthetic")
    monkeypatch.setenv("LLAMA_ARG_HOST", "0.0.0.0")
    p6000.register(settings, gguf)
    saved = Settings.load(settings.root)
    command, env = p6000.launch(saved, 18001)
    assert "GITHUB_API" not in env and "LLAMA_ARG_HOST" not in env
    assert env["LLAMA_API_KEY"] == saved.pi_key and saved.pi_key not in repr(saved)
    assert saved.pi_key not in command and saved.pi_key != settings.pi_key
    for flag, value in {
        "--model": str(gguf), "--host": "127.0.0.1", "--port": "18001",
        "--alias": P6000_MODEL, "--device": "Vulkan1", "--gpu-layers": "all",
        "--ctx-size": "8192", "--parallel": "1",
    }.items():
        assert command[command.index(flag) + 1] == value
    assert "--offline" in command and "--no-webui" in command
    server.stdout = DEVICES.replace("22606", "1024")
    with pytest.raises(RuntimeError, match="memory"):
        p6000.launch(saved, 18001)
    server.stdout = DEVICES.split("Vulkan1")[0]
    with pytest.raises(RuntimeError, match="unavailable"):
        p6000.launch(saved, 18001)
    with pytest.raises(ValueError, match="loopback"):
        PiModelManager(saved, State(pi_url="http://example.com:80/v1")).endpoint()


def test_missing_runtime_and_invalid_files(settings, monkeypatch, gguf):
    monkeypatch.setattr(p6000.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="Install"):
        p6000.probe(settings.runtime)
    with pytest.raises(ValueError, match="Register"):
        p6000.model_file(None)
    split = gguf.rename(gguf.with_name("model-00001-of-00002.gguf"))
    with pytest.raises(ValueError, match="single-file"):
        p6000.model_file(split)
    gguf.write_bytes(b"not a model")
    with pytest.raises(ValueError, match="header"):
        p6000.model_file(gguf)


async def test_p6000_missing_model_does_not_request_download_or_change_provider(settings):
    settings.options["P6000_ENABLED"] = "ON"
    app = VelocicyberApp(settings)
    app.pi.start = AsyncMock()
    async with app.run_test() as pilot:
        app.select_local_model(P6000_MODEL)
        await pilot.pause()
        app.pi.start.assert_not_awaited()
        assert not app.conversation and app.state.active_provider == "api"
        assert "Register a GGUF" in app.query_one("#home-notice", Static).render().plain


async def test_p6000_picker_and_stop(settings):
    settings.options["P6000_ENABLED"] = "ON"
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test(size=(110, 38)) as pilot:
        app.menu_selected("local")
        await pilot.pause()
        await pilot.press("enter")
        assert "Vulkan" in app.screen.heading
        await pilot.press(*"more", "enter")
        assert "8192" in app.screen.details
        await pilot.press("enter", "enter")
        await app.workers.wait_for_complete()
        assert app.state.pi_ready and app.engine.selected_model == P6000_MODEL
        assert app.engine.context_budget().window == 8192
        assert app.gpu._client is None and app.state.gpu_status == GPUStatus.STOPPED
        dashboard = str(app.query_one("#dashboard", Static).render())
        assert "P6000: Ready" in dashboard and "Pi CPU" not in dashboard
        app.select_local_model("pi-stop")
        await app.workers.wait_for_complete()
        assert not app.state.pi_ready
