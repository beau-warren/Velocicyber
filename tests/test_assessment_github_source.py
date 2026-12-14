import asyncio
import io
import json
import stat
import subprocess
from types import SimpleNamespace
from zipfile import ZipFile, ZipInfo

import httpx
import pytest
from textual.widgets import Input, TextArea

from velocicyber.cautious import github_source as source
from velocicyber.cautious.identity import EMERGENCY_MODE, MODE, AssessmentIdentity
from velocicyber.cautious.review import ReviewGate
from velocicyber.cautious.runtime import CautiousRuntime
from velocicyber.engine.isolation import isolate
from velocicyber.engine.runner import Engine
from velocicyber.sentinel.reviewer import consent
from velocicyber.state import State
from velocicyber.ui.app import VelocicyberApp
from velocicyber.ui.cautious import AssessmentSetup

REPO = "example-org/production"
SHA = "abcd1234" * 5
TOKEN = "github_pat_fixture"
SIGNED = f"https://codeload.github.com/{REPO}/legacy.zip/{SHA}?token=one-use-fixture"


def zip_bytes(entries):
    result = io.BytesIO()
    with ZipFile(result, "w") as archive:
        for name, body in entries:
            archive.writestr(name, body)
    return result.getvalue()


def fixture_service(request):
    assert request.method == "GET"
    if request.url.host == "api.github.com":
        assert request.headers["authorization"] == "Bearer " + TOKEN
        if request.url.path == f"/repos/{REPO}/commits/HEAD":
            return httpx.Response(200, text=SHA)
        assert request.url.path == f"/repos/{REPO}/zipball/{SHA}"
        return httpx.Response(302, headers={"location": SIGNED})
    assert str(request.url) == SIGNED and "authorization" not in request.headers
    content = zip_bytes([("root/addons/model.py", "original"), ("root/other.txt", "excluded")])
    return httpx.Response(200, content=content)


async def test_optional_source_selection_and_whole_repository(tmp_path, monkeypatch):
    assert source.SourceImport.selected("", "") is None
    with pytest.raises(ValueError, match="owner/repo"):
        source.SourceImport.selected("", "addons")
    selection = source.SourceImport.selected(REPO, "")
    download = source.download_snapshot

    async def fixture_download(repo, token, archive, require_live):
        return await download(repo, token, archive, require_live, transport=httpx.MockTransport(fixture_service))

    monkeypatch.setattr(source, "download_snapshot", fixture_download)
    staged, revision, count = await selection.stage(tmp_path, TOKEN, lambda: None)
    assert revision == SHA and count == 2
    assert (staged / "addons/model.py").is_file() and (staged / "other.txt").is_file()


@pytest.mark.parametrize("status,location", [
    (403, ""), (302, "https://example.org/file?token=secret"),
    (302, SIGNED.replace(REPO, "other/repo")), (302, SIGNED.replace("https:", "http:")),
])
async def test_refuse_denial_and_unexpected_redirect(tmp_path, status, location):
    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.host == "api.github.com"
        if len(calls) == 1 and status == 302:
            return httpx.Response(200, text=SHA)
        return httpx.Response(status, headers={"location": location})

    with pytest.raises(ValueError) as error:
        await source.download_snapshot(REPO, TOKEN, tmp_path / "archive", lambda: None, transport=httpx.MockTransport(handle))
    assert "token=" not in str(error.value) and TOKEN not in str(error.value)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("member", ["root/../escape", "root/.git/config", "root/link"])
async def test_archive_rejects_unsafe_entries(tmp_path, member):
    info = ZipInfo(member)
    if member.endswith("/link"):
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
    archive = tmp_path / "download.zip"
    archive.write_bytes(zip_bytes([(info, "data")]))
    staged = tmp_path / "staged"
    staged.mkdir()
    with pytest.raises(ValueError):
        await source.extract_snapshot(archive, staged, "", lambda: None)
    assert not list(staged.iterdir())


def test_install_refuses_existing_or_replaced_checkout(tmp_path):
    staged = tmp_path / "stage"
    staged.mkdir()
    checkout = tmp_path / "personal"
    checkout.mkdir()
    expected = checkout.stat()
    (checkout / "exists").mkdir()
    with pytest.raises(FileExistsError):
        source.publish_snapshot(staged, checkout, "exists", expected)
    checkout.rename(tmp_path / "original")
    checkout.mkdir()
    with pytest.raises(ValueError, match="changed"):
        source.publish_snapshot(staged, checkout, "new", expected)
    assert staged.exists() and not list(checkout.iterdir())


async def test_mode_form_to_writable_copy_and_receipt(settings, monkeypatch, cautious_ready):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    workspace = app.engine.workspace
    existing = workspace / "notes"
    existing.write_text("preserve")
    downloads = []
    (settings.root / ".env").write_text("GITHUB_SOURCE_TOKEN=" + TOKEN + "\n")
    download = source.download_snapshot

    async def mock_download(repo, token, archive, require_live):
        downloads.append(repo)
        return await download(repo, token, archive, require_live, transport=httpx.MockTransport(fixture_service))

    async def offline_reviewer():
        cautious_ready(app.engine)

    monkeypatch.setattr(source, "download_snapshot", mock_download)
    monkeypatch.setattr(app, "start_required_reviewer", offline_reviewer)
    values = {"company": "Example Company", "contact_email": "operator@example.invalid",
              "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
              "utc_window": "2020-01-01T00:00Z / 2099-01-01T00:00Z"}
    async with app.run_test(size=(110, 48)) as pilot:
        # Mount in offline mode. Use the normal setup path with a mock network.
        app.demo = False
        app.open_assessment_setup()
        await pilot.pause()
        form = app.screen
        for key, value in values.items():
            form.query_one("#assessment-" + key, Input).value = value
        for key, value in [("repo", REPO), ("folder", "addons")]:
            form.query_one("#github-" + key, Input).value = value
        await pilot.click("#assessment-confirm")
        assert REPO in form.query_one("#assessment-preview", TextArea).text
        assert not downloads
        await pilot.pause(0.4)
        await pilot.click("#assessment-confirm")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert downloads == [REPO] and app.engine.cautious
        copied, = workspace.glob("source-production-*")
        assert [file.name for file in copied.iterdir()] == ["model.py"]
        assert (copied / "model.py").read_text() == "original"
        (copied / "model.py").write_text("local edit")
        assert existing.read_text() == "preserve"
        session = app.engine.session
        rows = [json.loads(line) for line in (session.folder / "journal-events.jsonl").read_text().splitlines()]
        receipt, = [row["evidence"] for row in rows if row["kind"] == "source imported"]
        assert receipt["repository"] == REPO and receipt["commit"] == SHA and receipt["files"] == 1
        assert not list(settings.runtime.glob("github-import-*"))
        assert all(TOKEN.encode() not in f.read_bytes() for f in session.folder.rglob("*") if f.is_file())
        app.prepare_assessment_resume()
        await app.workers.wait_for_complete()
        assert downloads == [REPO] and (copied / "model.py").read_text() == "local edit"
        app.demo = True
        app.engine.close()


@pytest.mark.parametrize("mode", [MODE, EMERGENCY_MODE])
async def test_startup_exposes_only_repo_and_folder_in_cautious_mode(settings, cautious_ready, mode):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    async with app.run_test() as pilot:
        form = AssessmentSetup(consent(settings), mode=mode, workspace=app.engine.workspace)
        app.push_screen(form)
        await pilot.pause()
        for selector in ("#github-repo", "#github-folder"):
            assert bool(list(form.query(selector))) == (mode == MODE)
        assert not list(form.query("#github-destination")) and not list(form.query("#github-create"))


async def test_cancellation_during_unpack_leaves_only_staging(tmp_path):
    archive = tmp_path / "archive.zip"
    archive.write_bytes(zip_bytes([("root/data", b"x" * 1024**2)]))
    stage = tmp_path / "staging"
    stage.mkdir()
    task = asyncio.create_task(source.extract_snapshot(archive, stage, "", lambda: None))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not list(tmp_path.glob("source-*"))


@pytest.fixture
def assessment(settings, cautious_ready):
    engine = Engine(settings, State())
    cautious_ready(engine)
    identity = AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Test checkout",
        "utc_window": "2020-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    engine.activate_cautious(identity, [])
    yield engine
    engine.close()


@pytest.mark.parametrize("approved", [True, False])
def test_closed_helper_imports_only_after_approval(assessment, settings, monkeypatch, approved):
    engine = assessment
    calls, reviews = [], []
    (settings.root / ".env").write_text("GITHUB_API=separate-fixture\nGITHUB_SOURCE_TOKEN=" + TOKEN + "\n")
    policy = engine.assessment_network()
    gate = ReviewGate(engine.session, policy.identity, lambda _: None)
    command = ["/usr/local/bin/velocicyber-net", "github-import", "--repo", REPO,
               "--folder", "addons", "--summary", "Copy the authorized modules."]
    gate.current_action = {"id": "fixture", "summary": "Copy the authorized modules.",
                           "call": {"type": "function", "function": {
                               "name": "exec_command", "arguments": json.dumps({"cmd": " ".join(command)})}}}

    def review(event):
        if event["type"] == "cautious.review":
            assert not calls and not list(engine.workspace.iterdir())
            assert TOKEN not in json.dumps(event)
            reviews.append(event)
            gate.decide(event["id"], approved)

    def mock_service(request):
        assert approved and reviews
        calls.append(request.url.host)
        return fixture_service(request)

    download = source.download_snapshot

    async def fake_download(repo, token, archive, require_live):
        return await download(repo, token, archive, require_live, transport=httpx.MockTransport(mock_service))

    monkeypatch.setattr(source, "download_snapshot", fake_download)
    gate.notify = review
    with CautiousRuntime(policy, SimpleNamespace(url="http://127.0.0.1:1/v1"), gate,
                         source_import=engine.import_github_source) as runtime:
        args, env = isolate(command, {}, workspace=engine.workspace, cautious=runtime.mounts)
        assert TOKEN not in str(env)
        result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=20)
    assert len(reviews) == 1 and TOKEN not in result.stdout + result.stderr
    assert not list(settings.runtime.glob("github-import-*"))
    if approved:
        assert result.returncode == 0, result.stderr
        receipt = json.loads(result.stdout)
        assert receipt["commit"] == SHA and receipt["files"] == 1
        dest, = engine.workspace.iterdir()
        assert str(dest) == receipt["destination"] and [f.name for f in dest.iterdir()] == ["model.py"]
        assert (dest / "model.py").read_text() == "original"
        assert "source imported" in (engine.session.folder / "JOURNAL.MD").read_text()
        assert calls == ["api.github.com", "api.github.com", "codeload.github.com"]
    else:
        assert result.returncode and not calls and not list(engine.workspace.iterdir())
    assert all(TOKEN.encode() not in f.read_bytes() for f in engine.session.folder.rglob("*") if f.is_file())


def test_import_requires_separate_source_token_and_live_approved_scope(assessment, settings, monkeypatch):
    def unexpected(*_):
        pytest.fail("Unexpected approval or download")

    monkeypatch.setattr(source, "download_snapshot", unexpected)
    policy = assessment.assessment_network()
    request = {"operation": "github-import", "repo": REPO}
    env = settings.root / ".env"
    env.write_text("GITHUB_API=" + TOKEN + "\n")
    with pytest.raises(ValueError, match="GITHUB_SOURCE_TOKEN"):
        assessment.import_github_source(policy, request, unexpected)
    env.write_text("GITHUB_SOURCE_TOKEN=" + TOKEN + "\n")
    for fields in [{"repo": "https://elsewhere.invalid/test"}, {"folder": "../"},
                   {"url": "https://elsewhere.invalid/"}, {"destination": "/tmp"}]:
        with pytest.raises(ValueError):
            assessment.import_github_source(policy, {**request, **fields}, unexpected)
    with pytest.raises(RuntimeError, match="stopped"):
        assessment.import_github_source(policy, request, lambda *args: policy.cancel())
    assert not list(assessment.workspace.iterdir())
    assessment.session.metadata["mode"] = EMERGENCY_MODE
    with pytest.raises(PermissionError):
        assessment.import_github_source(policy, request, unexpected)


def test_interrupt_during_fetch_preserves_workspace(assessment, settings, monkeypatch):
    policy = assessment.assessment_network()
    (settings.root / ".env").write_text("GITHUB_SOURCE_TOKEN=" + TOKEN + "\n")
    download = source.download_snapshot

    def handle(request):
        policy.cancel()
        return fixture_service(request)

    async def interrupt(repo, token, archive, require_live):
        return await download(repo, token, archive, require_live, transport=httpx.MockTransport(handle))

    monkeypatch.setattr(source, "download_snapshot", interrupt)
    with pytest.raises(RuntimeError, match="stopped"):
        assessment.import_github_source(policy, {"repo": REPO}, lambda *_: None)
    assert not list(assessment.workspace.iterdir()) and not list(settings.runtime.glob("github-import-*"))


async def test_download_failure_preserves_workspace_and_session(settings, cautious_ready, monkeypatch):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    original = app.engine.ensure_session("Existing conversation")
    identity = AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.1", "environment": "Test",
        "utc_window": "2020-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    async def interrupted(repo, token, archive, require_live):
        archive.write_bytes(b"incomplete")
        raise ValueError("Download interrupted")

    (settings.root / ".env").write_text("GITHUB_SOURCE_TOKEN=" + TOKEN + "\n")
    monkeypatch.setattr(source, "download_snapshot", interrupted)
    async with app.run_test() as pilot:
        app.demo = False
        app.mode_confirmed((identity, [], consent(settings), source.SourceImport.selected(REPO, "")))
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not app.engine.cautious and app.engine.session == original
        assert not list(settings.runtime.glob("github-import-*")) and not list(app.engine.workspace.iterdir())
        assert not (original.folder / "assessment-identity.json").exists()
        app.demo = True
        app.engine.close()
