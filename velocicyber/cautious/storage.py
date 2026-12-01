"""Private assessment identity and restart-safe session metadata."""

import json

from velocicyber.cautious.identity import MODE, AssessmentIdentity
from velocicyber.engine.sessions import private_read, private_write
from velocicyber.journal import Journal


def load_identity(session):
    identity = AssessmentIdentity.restore(json.loads(private_read(session.folder / "assessment-identity.json")))
    if session.metadata.get("assessment_reference") != identity.reference:
        raise ValueError("The saved assessment reference and identity do not match.")
    return identity


def activate(session, scrubber, identity):
    # Called only after the operator's final confirmation. Do not change original logs.
    identity = AssessmentIdentity.restore(identity.to_dict())
    private_write(session.folder / "assessment-identity.json", json.dumps(identity.to_dict()) + "\n")
    journal = Journal(session, scrubber, reset=True)
    journal.add("assessment identity stored — not yet verified", identity.reference,
                evidence={"assessment": identity.inputs(), "stored_headers": identity.headers()}, pending=False)
    session.save(mode=MODE, assessment_reference=identity.reference, journal_enabled=True,
                 identity_verification="unverified")
    return journal
