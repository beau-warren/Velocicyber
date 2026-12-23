"""Offline administration only. All request exchanges are stubbed."""

import hashlib
from email.message import EmailMessage

import pytest
from textual.widgets import Button, Input, Select, Static, TextArea

from velocicyber.cautious.admin_email import (
    KIND,
    MAX_EMAIL,
    draft_email,
    parse_reply,
    record_reply,
)
from velocicyber.cautious.identity import AssessmentIdentity
from velocicyber.cautious.network import AssessmentNetwork
from velocicyber.ui.admin_email import AdminEmail, EmailFiles
from velocicyber.ui.app import VelocicyberApp
from velocicyber.ui.cautious import VerificationForm

URL = "https://sample.invalid/check?token=omitme"
IP = "192.0.2.34"


@pytest.fixture
def assessment(settings, cautious_ready, monkeypatch):
    monkeypatch.setattr(AssessmentNetwork, "_send", lambda *a, **kw: {"status": 200})
    app = VelocicyberApp(settings, demo=True)
    cautious_ready(app.engine)
    identity = AssessmentIdentity.create({
        "company": "Example Assessment Company", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "QA duplicate",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    app.engine.activate_cautious(identity, [])
    network = app.engine.assessment_network()
    network.probe(URL, IP, "target-log")
    yield app, network
    app.engine.close()


def eml(tmp_path, network, *, html=False):
    mail = EmailMessage()
    mail["From"] = "Administrator <reviewer@example.invalid>"
    mail["Subject"] = "Re: Request receipt | SEC-20261201 | VC-" + network.latest_probe()["id"]
    mail["Date"] = "Wed, 23 Dec 2026 14:20:00 -0500"
    if not html:
        mail.set_content("Denied — different record.\nNo match.\n\nOn Monday, they wrote:\n> Confirmed")
    mail.add_alternative("<b>Confirmed</b>", subtype="html")
    mail.add_attachment(b"private-attachment", maintype="text", subtype="plain", filename="memo.txt")
    path = tmp_path / "response.EML"
    path.write_bytes(mail.as_bytes())
    return path


def parse(assessment, value, file=False):
    app, network = assessment
    return parse_reply(str(value), file=file, identity=network.identity, probe=network.latest_probe(),
                       scrubber=app.engine.scrubber)


def test_reply_fields_and_missing_references(assessment):
    app, network = assessment
    draft = draft_email(network.identity, network.latest_probe())
    assert network.identity.reference in draft and "VC-" + network.latest_probe()["id"] in draft
    assert "GET /check" in draft and "omitme" not in draft and "User-Agent" not in draft
    text = ("From: Reviewer <reviewer@example.invalid>\nDate: Wed, 23 Dec 2026 13:00:00 +0000\n"
            + draft.splitlines()[0] + "\n\nConfirmed — café\npassword=examplevalue\n> Denied")
    result = parse(assessment, text)
    assert result.assessment == network.identity.reference and result.verdict == "Confirmed"
    assert result.reference and result.sender == "reviewer@example.invalid" and "13:00" in result.date
    assert "examplevalue" not in result.comments and "Denied" not in result.comments
    assert "Confirmed — café" in result.comments
    ambiguous = parse(assessment, "I think so.\nOn Wed, Foo wrote:\n> Confirmed")
    assert not any([ambiguous.verdict, ambiguous.reference, ambiguous.sender, ambiguous.date])
    assert not parse(assessment, "Confirmed\nDenied").verdict
    with pytest.raises(ValueError, match="different"):
        parse(assessment, "SEC-20261111\nConfirmed")
    with pytest.raises(ValueError, match="different"):
        parse(assessment, "VC-" + "f" * 32)
    with pytest.raises(ValueError):
        parse(assessment, "> Confirmed")
    with pytest.raises(ValueError):
        parse(assessment, "")
    assert not app.engine.journal().pending


def test_email_file_rejects_links_large_and_html_only_inputs(assessment, tmp_path):
    path = eml(tmp_path, assessment[1], html=True)
    with pytest.raises(ValueError, match="plain-text"):
        parse(assessment, path, file=True)
    link = tmp_path / "linked.eml"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        parse(assessment, link, file=True)
    with pytest.raises(ValueError):
        parse(assessment, tmp_path / "not-mail.txt", file=True)
    path.write_bytes(b"x" * (MAX_EMAIL + 1))
    with pytest.raises(ValueError, match="1 MiB"):
        parse(assessment, path, file=True)
    path.write_text("no headers")
    with pytest.raises(ValueError, match="headers"):
        parse(assessment, path, file=True)


def test_reply_does_not_grant_access_and_is_deduplicated_after_resume(assessment):
    app, network = assessment
    probe_id = network.latest_probe()["id"]
    before = network.path.read_bytes()
    reply = parse(assessment, "Confirmed.\nObserved only")
    args = (probe_id, reply, reply.verdict, reply.comments)
    assert record_reply(app.engine.journal(), network, *args)
    assert network.path.read_bytes() == before
    assert not app.engine.journal().pending
    app.engine.close()
    app.engine.resume_session(network.session.metadata["id"])
    restored = app.engine.assessment_network()
    journal = app.engine.journal()
    assert not record_reply(journal, restored, *args)
    assert journal.path.read_text().count(KIND) == 1
    with pytest.raises(PermissionError, match="UNVERIFIED"):
        restored.http({"operation": "http", "url": URL, "connect_ip": IP, "method": "GET",
                       "summary": "Read the offline test record."}, lambda *_: pytest.fail("unexpected approval"))
    restored.probe(URL, IP, "target-log")
    with pytest.raises(ValueError, match="no longer current"):
        record_reply(journal, restored, *args)


@pytest.mark.parametrize("file", [False, True])
async def test_admin_email_workflow(assessment, tmp_path, monkeypatch, file):
    app, network = assessment
    journal = app.engine.journal()
    path = eml(tmp_path, network)
    before = network.path.read_bytes()
    monkeypatch.setenv("HOME", str(tmp_path))
    copied = []
    monkeypatch.setattr(app, "copy_to_clipboard", copied.append)
    async with app.run_test(size=(80, 24)) as pilot:
        app.mode_selected("verify")
        await pilot.pause()
        await pilot.click("#verification-mail")
        await pilot.pause()
        form = app.screen
        assert isinstance(form, AdminEmail)
        source = form.query_one("#mail-source", Select)
        if file:
            source.value = "file"
            await pilot.pause()
            await pilot.click("#mail-browse")
            await pilot.pause()
            assert form.query_one(EmailFiles).display
            form.query_one("#mail-path", Input).value = str(path)
        else:
            source.value = "draft"
            await pilot.pause()
            await pilot.click("#mail-confirm")
            await pilot.pause(0.4)
            assert copied == [draft_email(network.identity, network.latest_probe())]
            source.value = "paste"
            await pilot.pause()
            form.query_one("#mail-paste", TextArea).load_text("Observed this request.\n> Confirmed")
        await pilot.click("#mail-confirm")
        await pilot.pause(0.4)
        assert form.reply and KIND not in journal.path.read_text()
        choice = form.query_one("#mail-verdict", Select)
        if file:
            assert choice.value == "Denied" and form.reply.date == "2026-12-23T19:20:00+00:00"
            assert form.reply.sender == "reviewer@example.invalid"
            assert "Confirmed" not in form.reply.comments and "private-attachment" not in form.reply.comments
        else:
            assert choice.value is Select.BLANK
            assert str(form.query_one("#mail-confirm", Button).label) == "Link & save"
            await pilot.click("#mail-confirm")
            await pilot.pause(0.4)
            assert "choose a response" in form.query_one("#mail-error", Static).render().plain
            choice.value = "Confirmed"
        form.query_one("#mail-comments", TextArea).load_text("Reviewed note.")
        await pilot.click("#mail-confirm")
        await pilot.pause()
        assert isinstance(app.screen, VerificationForm)
        rows = [r for r in journal.records() if r["kind"] == KIND]
        assert len(rows) == 1 and "Reviewed note." in journal.path.read_text()
        evidence = rows[0]["evidence"]
        assert evidence["operator_verdict"] == ("Denied" if file else "Confirmed")
        if file:
            assert evidence["reply_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert network.path.read_bytes() == before and not journal.pending


async def test_cancel_admin_review_and_preserve_in_progress_form(assessment):
    app, _ = assessment
    async with app.run_test(size=(80, 24)) as pilot:
        app.mode_selected("verify")
        await pilot.pause()
        parent = app.screen
        parent.query_one("#verification-url", Input).value = URL
        await pilot.click("#verification-mail")
        await pilot.pause()
        app.screen.query_one("#mail-paste", TextArea).load_text("Inconclusive")
        await pilot.click("#mail-confirm")
        await pilot.pause()
        await pilot.click("#mail-back")
        await pilot.pause()
        assert app.screen.query_one("#mail-paste", TextArea).text == "Inconclusive"
        await pilot.press("escape")
        assert app.screen is parent and parent.query_one("#verification-url", Input).value == URL
        assert KIND not in app.engine.journal().path.read_text()
