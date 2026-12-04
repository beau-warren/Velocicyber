"""Private assessment identity and restart-safe session metadata."""

import json

from velocicyber.cautious.identity import ASSESSMENT_MODES, EMERGENCY_MODE, MODE, AssessmentIdentity
from velocicyber.cautious.network import AssessmentNetwork, exception_list
from velocicyber.engine.sessions import private_read, private_write
from velocicyber.journal import Journal


def load_identity(session):
    if session.metadata.get("mode") not in ASSESSMENT_MODES:
        raise ValueError("Assessment setup was interrupted. No actions are allowed; start a new assessment.")
    identity = AssessmentIdentity.restore(json.loads(private_read(session.folder / "assessment-identity.json")))
    if (session.metadata.get("assessment_reference") != identity.reference
            or session.metadata.get("assessment_inputs") != identity.inputs()):
        raise ValueError("The saved assessment reference and identity do not match.")
    return identity


def activate(session, scrubber, identity, exceptions=(), reviewer=None, *, mode=MODE):
    if mode not in ASSESSMENT_MODES:
        raise ValueError("Unknown assessment mode.")
    # Called only after the operator's final confirmation. Do not change original logs.
    identity = AssessmentIdentity.restore(identity.to_dict())
    exceptions = exception_list(list(exceptions))
    # Persist the restrictive intent first. A crash during setup must not resume
    # the previous normal session as though this confirmation never happened.
    session.save(mode=mode + "-pending", assessment_reference=identity.reference,
                 assessment_inputs=identity.inputs(), journal_enabled=True)
    from velocicyber.sentinel.reviewer import save_consent

    save_consent(session, reviewer)
    AssessmentNetwork.initialize(session, exceptions)
    private_write(session.folder / "assessment-identity.json", json.dumps(identity.to_dict()) + "\n")
    journal = Journal(session, scrubber, reset=True)
    journal.add("assessment identity stored — not yet verified", identity.reference,
                evidence={"assessment": identity.inputs(), "stored_headers": identity.headers()}, pending=False)
    if reviewer:
        journal.add("sentinel reviewer consent", "Reviewer: " + reviewer["model"],
                    evidence={"scope_sha256": reviewer["scope_sha256"], "reviewer": reviewer["model"]}, pending=False)
    if mode == EMERGENCY_MODE:
        journal.add("emergency execution policy confirmed",
                    "Operator authorized continuous sequential execution within the saved scope and window. "
                    "CyberSeek observes asynchronously; its verdict is not execution approval.",
                    evidence={"named_exceptions_authorized": exceptions}, pending=False)
    journal.include_assessment_scope()
    session.save(mode=mode, assessment_reference=identity.reference, journal_enabled=True,
                 identity_verification="unverified", assessment_inputs=identity.inputs(),
                 title=session.metadata.get("title") or "Assessment " + identity.reference)
    return journal
