"""Network recovery must not bypass update identity, credentials or file validation."""

import asyncio
import io
import json
import shutil
import ssl
import tarfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from velocicyber.providers import github
from velocicyber.updates.source import REPOSITORY, SourceChecker
from velocicyber.updates.updater import SourceUpdater

OLD, NEW = "a" * 40, "b" * 40


@pytest.fixture(autouse=True)
def instant_retries(monkeypatch):
    monkeypatch.setattr(github, "async_sleep", AsyncMock())
    monkeypatch.setattr(github, "sleep", Mock())


async def test_source_recovers_then_new_install_clears_cached_update(settings):
    receipt = settings.runtime / "source-install.json"
    receipt.write_text(json.dumps({"repository": REPOSITORY, "commit": OLD}))
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) <= 2:
            raise httpx.ConnectTimeout("temporary", request=request)
        if "/compare/" in request.url.path:
            assert dict(request.url.params) == {"per_page": "1", "page": "2"}
            return httpx.Response(200, json={"status": "ahead"})
        assert request.url.path.endswith("/git/ref/heads/main")
        return httpx.Response(200, json={"object": {"sha": NEW}})

    transport = httpx.MockTransport(respond)
    checker = SourceChecker(settings)
    await checker.check(transport=transport)
    assert checker.indicator()[0] == "UPDATE AVAILABLE"
    assert [call.args for call in github.async_sleep.await_args_list] == [(2,), (5,)]
    await checker.check(transport=transport)
    assert len(calls) == 4  # Retries do not introduce periodic checks.
    receipt.write_text(json.dumps({"repository": REPOSITORY, "commit": NEW}))
    checker = SourceChecker(settings)
    assert not checker.result  # The old installation's warning cannot carry over.
    await checker.check(transport=transport)
    assert checker.indicator()[0] == "UP TO DATE" and len(calls) == 5
    assert SourceChecker(settings).indicator()[0] == "UP TO DATE"


@pytest.mark.parametrize("status", [401, 403, 429, 503])
async def test_http_statuses_are_not_retried(status):
    calls = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: calls.append(request) or httpx.Response(status)
    )) as client:
        response = await github.get(client, "https://api.github.com/fixture")
    assert response.status_code == status and len(calls) == 1
    github.async_sleep.assert_not_awaited()


@pytest.mark.parametrize("failure", ["tls", "cancel", "exhausted", "handshake"])
async def test_retry_budget_tls_and_cancellation(failure):
    calls = []

    def respond(request):
        calls.append(request)
        if failure == "cancel":
            raise asyncio.CancelledError
        if failure == "tls":
            raise httpx.ConnectError("TLS failed", request=request) from ssl.SSLCertVerificationError("invalid")
        if failure == "handshake":
            timeout = TimeoutError("handshake timed out")
            timeout.__context__ = ssl.SSLWantReadError("handshake needs more data")
            raise httpx.ConnectTimeout("temporary", request=request) from timeout
        raise httpx.ReadTimeout("offline", request=request)

    error = {"tls": httpx.ConnectError, "cancel": asyncio.CancelledError,
             "exhausted": httpx.ReadTimeout, "handshake": httpx.ConnectTimeout}[failure]
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(error):
            await github.get(client, "https://api.github.com/fixture")
    retries = failure in {"exhausted", "handshake"}
    assert len(calls) == (3 if retries else 1)
    assert github.async_sleep.await_count == (2 if retries else 0)


@pytest.mark.parametrize("exhausted", [False, True])
def test_interrupted_source_archive_restarts_clean_and_keeps_auth_on_api_only(settings, exhausted):
    shutil.copy2(Path(__file__).resolve().parents[1] / "bootstrap.py", settings.root / "bootstrap.py")
    settings.secrets["GITHUB_API"] = "fixture_private_token"
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as tar:
        for name in ("install.sh", "pyproject.toml", "velocicyber/cli.py"):
            info = tarfile.TarInfo("source/" + name)
            info.size = 2
            tar.addfile(info, io.BytesIO(b"ok"))
    calls, messages = [], []
    transfers = 0

    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield b"incomplete bytes that must not prefix the next archive"
            raise httpx.ReadTimeout("dropped signed URL must stay private")

    def respond(request):
        nonlocal transfers
        calls.append(request)
        if request.url.host == "api.github.com":
            assert request.url.path.endswith("/tarball/" + NEW)
            assert request.headers["Authorization"] == "Bearer fixture_private_token"
            return httpx.Response(302, headers={"Location": "https://codeload.github.com/fixture"})
        assert "Authorization" not in request.headers
        transfers += 1
        if transfers == 1 or exhausted:
            return httpx.Response(200, stream=Interrupted())
        return httpx.Response(200, content=payload.getvalue())

    destination = settings.root / "download"
    updater = SourceUpdater(settings, messages.append)
    if exhausted:
        with pytest.raises(httpx.ReadTimeout):
            updater.download(NEW, destination, transport=httpx.MockTransport(respond))
        assert transfers == 3 and not destination.exists()
        assert not destination.with_suffix(".tar.gz").exists()
    else:
        manifest = updater.download(NEW, destination, transport=httpx.MockTransport(respond))
        assert transfers == 2 and len(manifest) == 3
        assert (destination / "velocicyber/cli.py").read_bytes() == b"ok"
        assert destination.with_suffix(".tar.gz").read_bytes() == payload.getvalue()
    assert len(calls) == transfers * 2 and github.sleep.call_count == transfers - 1
    assert all("private" not in message for message in messages)


def test_existing_archive_is_never_overwritten_by_recovery(settings):
    destination = settings.root / "saved-source"
    archive = destination.with_suffix(".tar.gz")
    archive.write_bytes(b"keep existing file")
    with pytest.raises(FileExistsError):
        SourceUpdater(settings).download(NEW, destination, transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"new content")))
    assert archive.read_bytes() == b"keep existing file"
    github.sleep.assert_not_called()
