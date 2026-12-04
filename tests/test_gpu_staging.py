"""Model staging during the real UI lifecycle, without paid cloud operations."""

import asyncio
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from textual.widgets import OptionList

from velocicyber.providers.lambda_cloud import LambdaClient, LaunchPlan, ModelSpec
from velocicyber.state import GPUStatus
from velocicyber.ui.app import VelocicyberApp

ALTERNATIVE = "example-org/alternative-model"


@pytest.mark.parametrize("status", [GPUStatus.INITIALIZED, GPUStatus.STOPPING])
@pytest.mark.parametrize("provider", ["api", "pi"])
async def test_transition_menu_stages_without_deployment(settings, status, provider, monkeypatch):
    settings.options["LOCAL_MODEL_OPTIONS"] = ALTERNATIVE
    app = VelocicyberApp(settings, demo=True)
    monkeypatch.setattr(app, "gpu_operation", lambda *a, **kw: pytest.fail("Staging must not deploy"))
    async with app.run_test() as pilot:
        app.state.gpu_status = status
        app.state.instance_id = "tracked-instance"
        app.state.active_provider = provider
        app.gpu_busy = True
        app.gpu.spec = object()  # A previous launch's cached model must be invalidated.
        app.menu_selected("local")
        await pilot.pause()
        assert not app.screen.query_one(OptionList).get_option("choice-1").disabled
        assert "Stage a model" in app.screen.heading
        await pilot.press(*"alternative", "enter", *"confirm", "enter")
        assert settings.local_model == ALTERNATIVE
        assert app.state.gpu_status == status and app.state.instance_id == "tracked-instance"
        assert app.state.active_provider == provider and not app.state.model_ready
        assert app.gpu_busy and app.gpu.spec is None and app.gpu._client is None


async def test_upload_locks_open_menu_and_rejects_old_confirmation(settings):
    settings.options["LOCAL_MODEL_OPTIONS"] = ALTERNATIVE
    original = settings.local_model
    app = VelocicyberApp(settings, demo=True)
    async with app.run_test() as pilot:
        app.state.gpu_status = GPUStatus.INITIALIZED
        app.state.instance_id = "tracked-instance"
        app.gpu_busy = True
        app.menu_selected("local")
        await pilot.pause()
        app.state.gpu_status = GPUStatus.RUNNING
        app.state.model_stage = "download"
        app.animate()
        await pilot.pause()
        assert app.screen.query_one(OptionList).get_option("choice-1").disabled
        await pilot.press("escape")
        # A confirmation opened just before the upload began must also be rejected.
        app.review_local_model(ALTERNATIVE)
        await pilot.pause()
        await pilot.press(*"confirm", "enter")
        assert settings.local_model == original
        assert app.state.model_stage == "download" and app.gpu._client is None


@pytest.mark.parametrize("status,tracked,busy,restoring,uncertain", [
    (GPUStatus.STOPPED, False, True, False, False),  # Pending launch approval.
    (GPUStatus.INITIALIZED, True, True, True, False),  # Restoring unverified state.
    (GPUStatus.INITIALIZED, True, True, False, True),  # Uncertain launch response.
    (GPUStatus.INITIALIZED, False, False, False, False),  # No tracked instance.
    (GPUStatus.STOPPED, True, False, False, False),  # Stale resource identity.
])
def test_staging_never_bypasses_unresolved_launch_or_restore(
    settings, status, tracked, busy, restoring, uncertain,
):
    app = VelocicyberApp(settings, demo=True)
    app.state.gpu_status = status
    app.state.instance_id = "tracked-instance" if tracked else ""
    app.gpu_busy, app.restoring_gpu = busy, restoring
    app.state.launch_uncertain = uncertain
    assert not app.can_select_local_model()


async def test_boot_worker_loads_latest_staged_choice(settings, monkeypatch):
    settings.options["LOCAL_MODEL_OPTIONS"] = ALTERNATIVE
    original = settings.local_model
    app = VelocicyberApp(settings, demo=True)
    app.startup_poll_seconds = 0.01
    booted, activate = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    plan = LaunchPlan("gpu_1x_h100", "test-region", 80, 1, 100,
                      ModelSpec(original, "revision", 1024, "", "", 0), time.time())

    def launch(approved_plan, *, approved):
        assert approved and approved_plan is plan and settings.local_model == original
        app.state.instance_id = "approved-instance"
        app.state.instance_type, app.state.total_vram_gib = plan.instance_type, plan.total_vram_gib
        app.state.gpu_status = GPUStatus.INITIALIZED
        app.gpu.spec = plan.model
        loop.call_soon_threadsafe(booted.set)

    def refresh():
        if activate.is_set():
            app.state.gpu_status = GPUStatus.RUNNING
            return "active"
        return "booting"

    async def deploy():
        assert settings.local_model == ALTERNATIVE and app.gpu.spec is None
        assert not app.can_select_local_model()  # Upload is now locked again.

    async def ready():
        app.state.model_ready = True
        app.state.active_provider = "local"
        return True

    monkeypatch.setattr(app.gpu, "plan", lambda memory: plan)
    monkeypatch.setattr(app.gpu, "launch", launch)
    monkeypatch.setattr(app.gpu, "refresh", refresh)
    monkeypatch.setattr(app.gpu, "deploy", AsyncMock(side_effect=deploy))
    monkeypatch.setattr(app.gpu, "check_ready", ready)
    monkeypatch.setattr(app, "push_screen_wait", AsyncMock(return_value=True))
    async with app.run_test():
        app.demo = False
        worker = app.prepare_launch(80)
        await asyncio.wait_for(booted.wait(), 5)
        app.select_local_model(ALTERNATIVE)
        activate.set()
        await asyncio.wait_for(worker.wait(), 5)
        app.gpu.deploy.assert_awaited_once()
        assert app.state.instance_id == "approved-instance" and app.state.total_vram_gib == 80
        assert settings.local_model == ALTERNATIVE and app.state.model_ready
        assert not app.gpu_busy and app.gpu._client is None


async def test_termination_retains_staged_choice_without_relaunch(settings, monkeypatch):
    settings.options["LOCAL_MODEL_OPTIONS"] = ALTERNATIVE
    app = VelocicyberApp(settings, demo=True)
    app.termination_poll_seconds = 0.01
    finish = asyncio.Event()
    calls = []

    def respond(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            assert request.url.path.endswith("/terminate")
            return httpx.Response(200, json={"data": {"terminated_instances": []}})
        return httpx.Response(200, json={"data": {
            "status": "terminated" if finish.is_set() else "terminating",
            "instance_type": {"specs": {"gpus": 1}},
        }})

    app.gpu._client = LambdaClient("fixture", transport=httpx.MockTransport(respond))
    closed = asyncio.Event()
    monkeypatch.setattr(app.gpu, "close_tunnel", AsyncMock(side_effect=closed.set))
    async with app.run_test():
        app.demo = False
        app.state.instance_id = "approved-instance"
        app.state.gpu_status = GPUStatus.RUNNING
        worker = app.gpu_operation("terminate")
        await asyncio.wait_for(closed.wait(), 5)
        assert app.state.gpu_status == GPUStatus.STOPPING
        app.select_local_model(ALTERNATIVE)
        finish.set()
        await asyncio.wait_for(worker.wait(), 5)
        assert settings.local_model == ALTERNATIVE
        assert app.state.gpu_status == GPUStatus.STOPPED and not app.state.instance_id
        assert not app.state.model_ready and app.can_select_local_model()
        assert sum(method == "POST" for method, _ in calls) == 1
