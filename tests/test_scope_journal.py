"""Assessment scope evidence stays complete, private and stable across recovery."""

import hashlib
import json

import pytest
from markdown_it import MarkdownIt

from velocicyber.cautious.identity import AssessmentIdentity
from velocicyber.engine.runner import Engine
from velocicyber.journal import encoded
from velocicyber.sentinel.reviewer import restore_consent
from velocicyber.state import State


def assessment(settings, cautious_ready, scope):
    folder = settings.root / "SCOPE"
    folder.mkdir(exist_ok=True)
    (folder / "SCOPE.MD").write_text(scope)
    engine = Engine(settings, State())
    cautious_ready(engine)
    identity = AssessmentIdentity.create({
        "company": "Example Assessment", "contact_email": "operator@example.invalid",
        "reference": "SEC-20261201", "source_ips": "192.0.2.7", "environment": "Duplicate QA",
        "utc_window": "2026-01-01T00:00Z / 2099-01-01T00:00Z",
    })
    engine.activate_cautious(identity, [])
    return engine


@pytest.mark.parametrize("line_ending", ["\n", "\r\n"])
def test_complete_scope_is_readable_in_journal_without_active_markup_or_summary_tokens(settings, cautious_ready, line_ending):
    scope = "# Approved scope\nOnly inspect the workspace.\n" + "Retain this scope rule.\n" * 180
    scope += "```\n<script>example</script>\n![remote](https://example.invalid/image)\n```````\n\x1b[0m\u202e\n"
    scope = scope.replace("\n", line_ending)
    assert 3000 < len(scope.encode()) <= 6000
    engine = assessment(settings, cautious_ready, scope)
    try:
        journal = engine.journal()
        rows = list(journal.records())
        entry = next(row for row in rows if row["kind"] == "assessment scope snapshot")
        checksum = hashlib.sha256(scope.encode()).hexdigest()
        assert (engine.session.folder / "assessment-scope.md").read_bytes() == scope.encode()
        assert restore_consent(engine)["scope_text"] == scope
        assert entry["evidence"]["scope_text"] == scope
        assert entry["evidence"]["scope_sha256"] == checksum
        assert entry["evidence"]["assessment"] == engine.session.metadata["assessment_inputs"]
        text = journal.path.read_text()
        assert checksum in text and "assessment-scope.md" in text
        assert "\x1b" not in text and "\u202e" not in text
        document = MarkdownIt()
        fences = [token for token in document.parse(text) if token.type == "fence"]
        assert len(fences) == 1 and "Retain this scope rule.\n" * 180 in fences[0].content.replace("\\u000d", "")
        assert "\\u001b" in fences[0].content and "\\u202e" in fences[0].content.replace("\\u000d", "")
        html = document.render(text)
        assert "<script>" not in html and "<img" not in html
        assert journal.summary_batch() == []
        journal.begin({"task": "A small check"})
        assert scope not in encoded(journal.summary_batch())
        assert "Approved scope" not in encoded(journal.summary_batch())
        for path in (journal.path, journal.events, engine.session.folder / "assessment-scope.md"):
            assert path.stat().st_mode & 0o777 == 0o600
    finally:
        engine.close()


def test_resume_appends_missing_approved_scope_once_and_preserves_existing_records(settings, cautious_ready):
    scope = "Only read approved.txt inside the workspace.\n"
    engine = assessment(settings, cautious_ready, scope)
    try:
        session = engine.session
        journal = engine.journal()
        journal.add("previous result", "An earlier assessment action is retained.", pending=False)
        old = [row for row in journal.records() if row["kind"] != "assessment scope snapshot"]
        # Model an assessment created before scope sections existed.
        journal.events.write_text("".join(encoded(row) + "\n" for row in old))
        journal.path.write_text("Incomplete Markdown after interruption")
        originals = {name: (session.folder / name).read_bytes()
                     for name in ("assessment-identity.json", "assessment-scope.md")}
        (settings.root / "SCOPE/SCOPE.MD").write_text("A later draft must not rewrite the prior approved scope.")
        sid = session.metadata["id"]
        for _ in range(2):
            engine.close()
            engine.resume_session(sid)
            reopened = engine.journal()
            rows = list(reopened.records())
            assert rows[:len(old)] == old
            scopes = [row for row in rows if row["kind"] == "assessment scope snapshot"]
            assert len(scopes) == 1 and scopes[0]["evidence"]["scope_text"] == scope
            assert "An earlier assessment action is retained." in reopened.path.read_text()
            assert "A later draft" not in reopened.path.read_text()
            assert all((session.folder / name).read_bytes() == body for name, body in originals.items())
            assert reopened.summary_batch() == []
    finally:
        engine.close()


@pytest.mark.parametrize("damage", ["snapshot", "missing_snapshot", "journal"])
def test_inconsistent_scope_evidence_is_not_silently_accepted(settings, cautious_ready, damage):
    engine = assessment(settings, cautious_ready, "Only read approved.txt.\n")
    try:
        journal = engine.journal()
        snapshot = engine.session.folder / "assessment-scope.md"
        if damage == "snapshot":
            snapshot.write_text("Different authorization")
        elif damage == "missing_snapshot":
            snapshot.unlink()
        else:
            rows = list(journal.records())
            next(row for row in rows if row["kind"] == "assessment scope snapshot")["evidence"]["scope_text"] = "Different authorization"
            journal.events.write_text("".join(json.dumps(row) + "\n" for row in rows))
        before = journal.events.read_bytes()
        engine._journal = None
        with pytest.raises((ValueError, OSError)):
            engine.journal()
        assert journal.events.read_bytes() == before
    finally:
        engine.close()
