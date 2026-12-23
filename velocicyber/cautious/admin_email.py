"""Operator correspondence for the assessment journal. No mail transport or network grants."""

import hashlib
import os
import re
import stat
import unicodedata
from dataclasses import dataclass
from datetime import timezone
from email import policy
from email.errors import MessageError
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlsplit

MAX_EMAIL = 1024 * 1024
MAX_PASTE = 64 * 1024
MAX_COMMENT = 1600
KIND = "Administrator reply"
VERDICTS = ("Confirmed", "Inconclusive", "Denied")


def draft_email(identity, probe):
    """Include the request reference but omit request headers and URL query values."""
    target = probe["target"]
    path = urlsplit(target["url"]).path or "/"
    return (
        f"Subject: Request receipt | {identity.reference} | VC-{probe['id']}\n\n"
        "Hello,\n\nPlease check your records for this request.\n\n"
        f"Company: {identity.company}\nAssessment: {identity.reference}\n"
        f"Verification reference: VC-{probe['id']}\nEnvironment: {identity.environment}\n"
        f"Target: {target['origin']}\nDeclared source IP(s): {identity.source_ips}\n"
        f"Started (UTC): {probe['started']}\nFinished (UTC): {probe['finished']}\n"
        f"Request: GET {path}\n\n"
        "Please keep the subject and start your reply with one of these words.\n"
        "Confirmed — matching request observed\n"
        "Inconclusive — insufficient logging information\n"
        "Denied — request does not match\n\n"
        "Please include any relevant comments and omit secrets. This is a request for "
        "confirmation of receipt only.\n\nThank you."
    )


def read_eml(name):
    path = Path(name.strip()).expanduser()
    if path.suffix.lower() != ".eml":
        raise ValueError("Choose a .eml file.")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Choose a regular .eml file without links.")
            data = stream.read(MAX_EMAIL + 1)
    except OSError:
        raise ValueError("Cannot open this .eml file. Check its path and permissions.") from None
    if len(data) > MAX_EMAIL:
        raise ValueError("File exceeds 1 MiB. Paste the reply text instead.")
    return data


def clean(text):
    return "".join(c for c in text if c in "\n\t" or not unicodedata.category(c).startswith("C")).strip()


def message_fields(data, file):
    message = BytesParser(policy=policy.default).parsebytes(data)
    if any(len(message.get_all(key, [])) > 1 for key in ("From", "Date", "Subject")):
        raise ValueError("Ambiguous email headers. Paste just the administrator's reply.")
    if file and not message.keys():
        raise ValueError("No email headers found. Paste the response as text.")
    sender = message.get("From")
    address = ""
    if sender:
        if len(sender.addresses) != 1 or sender.defects:
            raise ValueError("Cannot identify a single sender. Paste just the reply text.")
        address = clean(sender.addresses[0].addr_spec)
    date = message.get("Date")
    stamp = ""
    if date and date.datetime:
        when = date.datetime
        stamp = when.astimezone(timezone.utc).isoformat() if when.tzinfo else f"{when} (zone unknown)"
    part = message.get_body(preferencelist=("plain",))
    if part is None or part.get_filename() or part.is_attachment():
        raise ValueError("No plain-text reply found. Paste the visible reply instead.")
    # Copied header blocks often lack a MIME charset. Preserve UTF-8 punctuation.
    body = (part.get_content() if part.get_content_charset()
            else part.get_payload(decode=True).decode("utf-8"))
    return address[:254], stamp, str(message.get("Subject", "")), body


@dataclass(frozen=True)
class Reply:
    source: str
    digest: str
    sender: str
    date: str
    assessment: str
    reference: str
    verdict: str
    comments: str
    truncated: bool


def parse_reply(value, *, file, identity, probe, scrubber):
    if file:
        data = read_eml(value)
    else:
        data = value.encode()
        if len(data) > MAX_PASTE:
            raise ValueError("Paste up to 64 KiB of reply text.")
    sender = date = subject = ""
    body = value
    if file or re.match(rb"(?i)^(?:From|Date|Subject|To|Received):", data.lstrip()):
        try:
            sender, date, subject, body = message_fields(data.lstrip(), file)
        except (MessageError, LookupError, TypeError, AttributeError, RecursionError, OverflowError, UnicodeError):
            raise ValueError("Cannot decode this email. Paste the visible reply instead.") from None

    # Ignore quoted history and forwarded evidence. Never infer a positive
    # response from prose, the subject line, or the choices in our request.
    lines = []
    for line in clean(body).splitlines():
        if re.match(r"(?i)^\s*(?:>|On .+ wrote:|[- ]*Original Message[- ]*$|From:|--$)", line):
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    if not text:
        raise ValueError("Enter the administrator's own reply above any quoted history.")
    refs = subject + "\n" + text
    assessments = set(re.findall(r"\bSEC-\d{8}\b", refs.upper()))
    references = set(re.findall(r"\bvc-[\da-f]{32}\b", refs.lower()))
    if assessments - {identity.reference} or references - {"vc-" + probe["id"]}:
        raise ValueError("This reply references a different assessment or request.")
    decisions = re.findall(r"(?im)^(?:Verdict:\s*)?(Confirmed|Denied|Inconclusive)\s*(?:[.:\-–—]|$)", text)
    verdict = decisions[0].capitalize() if len(decisions) == 1 and re.match(
        r"(?i)^(?:Verdict:\s*)?" + decisions[0] + r"\b", text
    ) else ""
    return Reply(
        "EML" if file else "Paste", hashlib.sha256(data).hexdigest(), sender, date,
        identity.reference if assessments else "", "VC-" + probe["id"] if references else "",
        verdict, scrubber.text(text[:MAX_COMMENT]), len(text) > MAX_COMMENT,
    )


def record_reply(journal, network, probe_id, reply, verdict, comments):
    """Attach once to the current exchange, without writing the network policy."""
    if journal.session is not network.session or verdict not in VERDICTS:
        raise ValueError("Check the active assessment and choose a response.")
    network.evidence_probe(probe_id)
    if (reply.assessment and reply.assessment != network.identity.reference
            or reply.reference and reply.reference != "VC-" + probe_id):
        raise ValueError("This reply belongs to a different request.")
    comments = clean(comments)
    if len(comments) > MAX_COMMENT:
        raise ValueError(f"Limit the journal comment to {MAX_COMMENT} characters.")
    with journal.lock:
        for row in journal.records():
            if row["kind"] == KIND and row.get("evidence", {}).get("reply_sha256") == reply.digest:
                return False
        journal.add(KIND, f"{verdict} · Receipt only. Technical verification unchanged.",
                    evidence={
                        "probe_id": probe_id, "source": reply.source, "reply_sha256": reply.digest,
                        "reported_sender": reply.sender or None, "reported_date": reply.date or None,
                        "assessment_in_reply": reply.assessment or None,
                        "reference_in_reply": reply.reference or None, "operator_verdict": verdict,
                        "suggested_verdict": reply.verdict or None,
                        "comments": journal.scrubber.text(comments), "excerpt_truncated": reply.truncated,
                    }, pending=False)
        return True
