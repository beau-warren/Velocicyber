"""Private assessment identity and restart-safe session metadata."""

import json

from velocicyber.cautious.identity import MODE, AssessmentIdentity
from velocicyber.cautious.network import AssessmentNetwork, exception_list
from velocicyber.engine.sessions import private_read, private_write
from velocicyber.journal import Journal


def load_identity(session):
    identity = AssessmentIdentity.restore(json.loads(private_read(session.folder / "assessment-identity.json")))
    if (session.metadata.get("assessment_reference") != identity.reference
            or session.metadata.get("assessment_inputs") != identity.inputs()):
        raise ValueError("The saved assessment reference and identity do not match.")
    return identity


def activate(session, scrubber, identity, exceptions=()):
    # Called only after the operator's final confirmation. Do not change original logs.
    identity = AssessmentIdentity.restore(identity.to_dict())
    exceptions = exception_list(list(exceptions))
    AssessmentNetwork.initialize(session, exceptions)
    private_write(session.folder / "assessment-identity.json", json.dumps(identity.to_dict()) + "\n")
    journal = Journal(session, scrubber, reset=True)
    journal.add("assessment identity stored — not yet verified", identity.reference,
                evidence={"assessment": identity.inputs(), "stored_headers": identity.headers()}, pending=False)
    session.save(mode=MODE, assessment_reference=identity.reference, journal_enabled=True,
                 identity_verification="unverified", assessment_inputs=identity.inputs(),
                 title=session.metadata.get("title") or "Assessment " + identity.reference)
    return journal
