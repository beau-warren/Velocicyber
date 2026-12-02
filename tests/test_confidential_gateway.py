"""Offline checks for the narrow SDK compatibility adapter and its fail-closed policy."""

import json
import socket
import ssl
import urllib.error
from types import SimpleNamespace

import pytest

from scripts.runtime.api_gateway import POLICY_BINDINGS, policy_dispatcher
from velocicyber.providers.api import ConfidentialGateway


@pytest.fixture
def policy():
    return {
        "status": "active", "model_id": "adverserial/cyberseek",
        "receipt_keys": {"fixture": {"kty": "EC"}},
        **{key: "sha256:fixture-" + key for _, key in POLICY_BINDINGS},
    }


@pytest.fixture
def sdk(policy):
    core = SimpleNamespace(CANONICAL_MODELS=frozenset({"lordx64/cyberglm", "lordx64/cyberkimi"}))

    class GatewayError(Exception):
        pass

    class VerificationFailed(GatewayError):
        pass

    class Dispatcher:
        def __init__(self):
            self.calls = []
            self.error = None
            self.proof = SimpleNamespace(
                model_id=policy["model_id"], dev_mode=False,
                **{field: policy[key] for field, key in POLICY_BINDINGS},
            )

        def proof_for(self, model):
            assert model in core.CANONICAL_MODELS
            self.calls.append(model)
            if self.error:
                raise self.error
            return self.proof

    core.GatewayError = GatewayError
    core.Dispatcher = Dispatcher
    core.VerificationFailed = VerificationFailed
    return core


def test_cyberseek_adapter_preserves_sdk_verification_and_exact_model(policy, sdk):
    dispatcher = policy_dispatcher(sdk, policy)()
    assert dispatcher.proof_for("adverserial/cyberseek") is dispatcher.proof
    assert dispatcher.calls == ["adverserial/cyberseek"]
    assert sdk.CANONICAL_MODELS == {"lordx64/cyberglm", "lordx64/cyberkimi", "adverserial/cyberseek"}
    for model in ("cyberseek", "lordx64/cyberseek", "lordx64/cyberglm", "unknown/model"):
        with pytest.raises(sdk.VerificationFailed, match="No active"):
            dispatcher.proof_for(model)
    assert dispatcher.calls == ["adverserial/cyberseek"]
    dispatcher.error = sdk.VerificationFailed("hardware or receipt verification failed")
    with pytest.raises(sdk.VerificationFailed, match="hardware or receipt"):
        dispatcher.proof_for("adverserial/cyberseek")


@pytest.mark.parametrize("field", [field for field, _ in POLICY_BINDINGS] + ["model_id", "dev_mode"])
def test_wrong_workload_or_dev_proof_is_rejected(policy, sdk, field):
    dispatcher = policy_dispatcher(sdk, policy)()
    setattr(dispatcher.proof, field, True if field == "dev_mode" else "wrong")
    with pytest.raises(sdk.VerificationFailed):
        dispatcher.proof_for("adverserial/cyberseek")


@pytest.mark.parametrize("key,value", [
    ("status", "inactive"), ("receipt_keys", {}), ("model_id", "unknown/model"),
    *[(key, "") for _, key in POLICY_BINDINGS],
])
def test_invalid_policy_does_not_extend_sdk_models(policy, sdk, key, value):
    policy[key] = value
    original = sdk.CANONICAL_MODELS
    with pytest.raises(ValueError, match="complete active"):
        policy_dispatcher(sdk, policy)
    assert sdk.CANONICAL_MODELS == original


def test_old_client_requires_explicit_refresh_before_launch(settings, monkeypatch):
    folder = settings.runtime / "adverserial-confidential"
    (folder / "venv/bin").mkdir(parents=True)
    (folder / "venv/bin/python").touch()
    (folder / "source.json").write_text(json.dumps({"commit": "old"}))
    (settings.root / "config/locks/api-client.lock.json").write_text(json.dumps({"commit": "new"}))
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: pytest.fail("Old client was launched"))
    with pytest.raises(RuntimeError, match="/setup"):
        ConfidentialGateway(settings).start()


@pytest.fixture
def billing_dispatcher(policy, sdk, monkeypatch):
    class Dispatcher(sdk.Dispatcher):
        def __init__(self):
            super().__init__()
            self.billing_errors = []
            self.billing_calls = 0
            self.generations = 0
            self.generation_error = None
            self.payloads = []

        def entitlement(self, api_key, model, max_input_tokens, max_output_tokens, proof):
            self.billing_calls += 1
            if self.billing_errors:
                raise self.billing_errors.pop(0)
            return "fixture-entitlement"

        def completion(self, api_key, payload):
            proof = self.proof_for(payload["model"])
            self.entitlement(api_key, payload["model"], 100, 100, proof)
            self.generations += 1
            self.payloads.append(payload.copy())
            if self.generation_error:
                raise self.generation_error
            return {"content": "fixture response"}

    sdk.Dispatcher = Dispatcher
    dispatcher = policy_dispatcher(sdk, policy)()
    dispatcher.delays = []
    monkeypatch.setattr("scripts.runtime.api_gateway.time.sleep", dispatcher.delays.append)
    return dispatcher


def billing_transport_error(sdk, cause):
    error = sdk.GatewayError("Billing entitlement service is unavailable.")
    error.__cause__ = cause
    return error


@pytest.mark.parametrize("failures", [1, 2])
def test_billing_connection_recovers_before_one_generation(sdk, billing_dispatcher, failures):
    dispatcher = billing_dispatcher
    dispatcher.billing_errors = [billing_transport_error(sdk, urllib.error.URLError(TimeoutError()))
                                 for _ in range(failures)]
    payload = {"model": "adverserial/cyberseek", "messages": [{"role": "user", "content": "fixture"}]}
    assert dispatcher.completion("fixture-key", payload) == {"content": "fixture response"}
    assert dispatcher.billing_calls == failures + 1 and dispatcher.generations == 1
    assert dispatcher.delays == [2, 5][:failures]
    assert dispatcher.calls == ["adverserial/cyberseek"] * (failures + 1)
    assert dispatcher.payloads == [payload]


def test_billing_recovery_exhaustion_never_dispatches(sdk, billing_dispatcher):
    dispatcher = billing_dispatcher
    dispatcher.billing_errors = [billing_transport_error(sdk, ConnectionResetError()) for _ in range(4)]
    with pytest.raises(sdk.GatewayError, match="after 3 attempts.*generation did not start"):
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert dispatcher.billing_calls == 3 and dispatcher.generations == 0
    assert dispatcher.delays == [2, 5]


@pytest.mark.parametrize("cause", [
    urllib.error.HTTPError("https://provider.example", code, "fixture", {}, None) for code in (401, 403, 429, 502, 503)
] + [ssl.SSLCertVerificationError("fixture"), ValueError("invalid entitlement"), PermissionError("fixture"), None])
def test_non_transport_billing_failures_are_not_retried(sdk, billing_dispatcher, cause):
    dispatcher = billing_dispatcher
    error = billing_transport_error(sdk, cause)
    dispatcher.billing_errors = [error]
    with pytest.raises(sdk.GatewayError) as caught:
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert caught.value is error
    assert dispatcher.billing_calls == 1 and dispatcher.generations == 0 and dispatcher.delays == []


def test_authorization_denial_subclasses_are_not_retried(sdk, billing_dispatcher):
    class AuthorizationError(sdk.GatewayError):
        pass
    dispatcher = billing_dispatcher
    error = AuthorizationError("rate limited")
    error.__cause__ = TimeoutError()  # Type/stage, not error wording, determines recovery.
    dispatcher.billing_errors = [error]
    with pytest.raises(AuthorizationError):
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert dispatcher.billing_calls == 1 and dispatcher.delays == [] and dispatcher.generations == 0


def test_network_failure_after_dispatch_is_never_replayed(sdk, billing_dispatcher):
    dispatcher = billing_dispatcher
    dispatcher.generation_error = billing_transport_error(sdk, TimeoutError())
    with pytest.raises(sdk.GatewayError):
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert dispatcher.billing_calls == 1 and dispatcher.generations == 1 and dispatcher.delays == []


def test_changed_proof_during_recovery_stops_before_generation(policy, sdk, billing_dispatcher, monkeypatch):
    dispatcher = billing_dispatcher
    dispatcher.billing_errors = [billing_transport_error(sdk, socket.gaierror())]
    monkeypatch.setattr("scripts.runtime.api_gateway.time.sleep", lambda _: setattr(dispatcher.proof, "runtime_digest", "changed"))
    with pytest.raises(sdk.VerificationFailed, match="differs"):
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert dispatcher.billing_calls == 1 and dispatcher.generations == 0


def test_cancelled_backoff_does_not_dispatch(sdk, billing_dispatcher, monkeypatch):
    dispatcher = billing_dispatcher
    dispatcher.billing_errors = [billing_transport_error(sdk, TimeoutError())]
    def cancelled(_):
        raise KeyboardInterrupt()
    monkeypatch.setattr("scripts.runtime.api_gateway.time.sleep", cancelled)
    with pytest.raises(KeyboardInterrupt):
        dispatcher.completion("fixture-key", {"model": "adverserial/cyberseek"})
    assert dispatcher.billing_calls == 1 and dispatcher.generations == 0
