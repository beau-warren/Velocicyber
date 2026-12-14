import asyncio
import io
import json
import stat
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile, ZipInfo

import httpx
import pytest
from textual.widgets import Input, TextArea

from velocicyber.cautious import github_source as source
from velocicyber.cautious.identity import EMERGENCY_MODE
from velocicyber.sentinel.reviewer import consent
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


def test_token_form_and_optional_import(tmp_path):
    url = urlsplit(source.creation_url(REPO))
    assert url.netloc == "github.com"
    query = parse_qs(url.query)
    assert query["target_name"] == ["example-org"] and query["contents"] == ["read"]
    assert source.SourceImport.selected("", "", "") is None
    for repo, folder, dest in [("", "addons", ""), ("https://example.org/a/b", "", ""),
                               (REPO, "../", ""), (REPO, "", ".git/hooks")]:
        with pytest.raises(ValueError):
            source.SourceImport.selected(repo, folder, dest)
    (tmp_path / "alias").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        source.SourceImport.selected(REPO, "", "alias").checkout(tmp_path)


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
        await source.download_snapshot(REPO, TOKEN, tmp_path / "archive", transport=httpx.MockTransport(handle))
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
        await source.extract_snapshot(archive, staged, "")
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
    personal = workspace / "personal"
    personal.mkdir()
    existing = personal / "notes"
    existing.write_text("preserve")
    prompted = []
    download = source.download_snapshot

    async def mock_download(repo, token, archive):
        return await download(repo, token, archive, transport=httpx.MockTransport(fixture_service))

    async def offline_reviewer():
        cautious_ready(app.engine)

    monkeypatch.setattr(app, "read_import_token", lambda: prompted.append(True) or TOKEN)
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
        for key, value in [("repo", REPO), ("folder", "addons"), ("destination", "personal")]:
            form.query_one("#github-" + key, Input).value = value
        await pilot.click("#assessment-confirm")
        assert REPO in form.query_one("#assessment-preview", TextArea).text
        assert not prompted
        await pilot.pause(0.4)
        await pilot.click("#assessment-confirm")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert prompted == [True] and app.engine.cautious
        copied, = personal.glob("source-production-*")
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
        assert prompted == [True] and (copied / "model.py").read_text() == "local edit"
        app.demo = True
        app.engine.close()


async def test_emergency_form_omits_import(settings, cautious_ready):
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    async with app.run_test() as pilot:
        form = AssessmentSetup(consent(settings), mode=EMERGENCY_MODE, workspace=app.engine.workspace)
        app.push_screen(form)
        await pilot.pause()
        assert not list(form.query("#github-repo"))


async def test_cancellation_during_unpack_leaves_only_staging(tmp_path):
    archive = tmp_path / "archive.zip"
    archive.write_bytes(zip_bytes([("root/data", b"x" * 1024**2)]))
    stage = tmp_path / "staging"
    stage.mkdir()
    task = asyncio.create_task(source.extract_snapshot(archive, stage, ""))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not list(tmp_path.glob("source-*"))


async def test_download_failure_preserves_workspace_and_session(settings, cautious_ready, monkeypatch):
    from velocicyber.cautious.identity import AssessmentIdentity

    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    original = app.engine.ensure_session("Existing conversation")
    identity = AssessmentIdentity.create({
        "company": "Example Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.1", "environment": "Test",
        "utc_window": "2020-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    async def interrupted(repo, token, archive):
        archive.write_bytes(b"incomplete")
        raise ValueError("Download interrupted")

    monkeypatch.setattr(app, "read_import_token", lambda: TOKEN)
    monkeypatch.setattr(source, "download_snapshot", interrupted)
    async with app.run_test() as pilot:
        app.demo = False
        app.mode_confirmed((identity, [], consent(settings), source.SourceImport.selected(REPO, "", "")))
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not app.engine.cautious and app.engine.session == original
        assert not list(settings.runtime.glob("github-import-*")) and not list(app.engine.workspace.iterdir())
        assert not (original.folder / "assessment-identity.json").exists()
        app.demo = True
        app.engine.close()
