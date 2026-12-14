"""Immutable operator-supplied assessment identity, kept in private session storage."""

import ipaddress
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

MODE = "cautious-professional"
LABEL = "CAUTIOUS & PROFESSIONAL"
EMERGENCY_MODE = "emergency-response"
EMERGENCY_LABEL = "EMERGENCY RESPONSE"
ASSESSMENT_MODES = frozenset({MODE, EMERGENCY_MODE})
ASSESSMENT_STATES = ASSESSMENT_MODES | {mode + "-pending" for mode in ASSESSMENT_MODES}


def mode_label(mode):
    return EMERGENCY_LABEL if str(mode).removesuffix("-pending") == EMERGENCY_MODE else LABEL


def cautious_window(now=None):
    start = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    end = start + timedelta(weeks=2)
    return f"{start:%Y-%m-%dT%H:%M:%SZ} / {end:%Y-%m-%dT%H:%M:%SZ}"


def emergency_defaults(now=None):
    """Suggest facts about now, never infer an authorization end or a prior identity."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {"reference": now.strftime("SEC-%Y%m%d"),
            "utc_window": now.strftime("%Y-%m-%dT%H:%M:%SZ") + " / "}

HEADER = "X-Velocicyber-Assessment"
FIELDS = (
    ("company", "Company name"),
    ("contact_email", "Contact email"),
    ("reference", "Assessment reference (SEC-YYYYMMDD)"),
    ("source_ips", "Source IP(s), separated by commas"),
    ("environment", "Duplicate environment name"),
    ("utc_window", "UTC window (YYYY-MM-DDTHH:MMZ / YYYY-MM-DDTHH:MMZ)"),
)


def clean_field(value, label, limit=512):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required.")
    value = value.strip()
    if len(value) > limit or any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError(f"{label} must be at most {limit} characters without control characters.")
    return value


def utc_instant(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?Z", value):
        raise ValueError("Use UTC timestamps ending in Z for the assessment window.")
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise ValueError("Use YYYY-MM-DDTHH:MMZ for each end of the UTC window.") from None
    return result.astimezone(timezone.utc)


@dataclass(frozen=True)
class AssessmentIdentity:
    company: str
    contact_email: str
    reference: str
    source_ips: str
    environment: str
    utc_window: str
    user_agent: str
    header_value: str

    @classmethod
    def create(cls, values):
        data = {key: clean_field(values.get(key), label) for key, label in FIELDS}
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", data["contact_email"]):
            raise ValueError("Enter a complete contact email address.")
        if not re.fullmatch(r"SEC-\d{8}", data["reference"]):
            raise ValueError("Assessment reference must use SEC-YYYYMMDD.")
        try:
            datetime.strptime(data["reference"][4:], "%Y%m%d")
        except ValueError:
            raise ValueError("The assessment reference must contain a valid calendar date.") from None
        addresses = [part.strip() for part in data["source_ips"].split(",")]
        if not 1 <= len(addresses) <= 32:
            raise ValueError("Enter between one and 32 source IP addresses.")
        try:
            for address in addresses:
                ipaddress.ip_address(address)
        except ValueError:
            raise ValueError("Source IP(s) must be literal IPv4 or IPv6 addresses, separated by commas.") from None
        # Preserve the entered values, including IPv6 notation; never substitute a nickname.
        window = [part.strip() for part in data["utc_window"].split("/")]
        if len(window) != 2:
            raise ValueError("Separate the UTC start and end with ' / '.")
        start, end = map(utc_instant, window)
        if end <= start:
            raise ValueError("The UTC window must end after it starts.")
        # Encode UTF-8 and separators for safe HTTP field values, preserving all six inputs.
        header_value = quote(json.dumps(data, ensure_ascii=False, separators=(",", ":")), safe="")
        user_agent = "Velocicyber-Assessment/1.0 " + " ".join(
            key + "=" + quote(data[key], safe="") for key, _ in FIELDS
        )
        if len(user_agent) + len(header_value) > 7000:
            raise ValueError("The encoded assessment identity is too long for HTTP headers; shorten the text fields.")
        return cls(**data, user_agent=user_agent, header_value=header_value)

    @classmethod
    def restore(cls, value):
        if not isinstance(value, dict):
            raise ValueError("Saved assessment identity is missing.")
        original = cls.create(value)
        if original.to_dict() != value:
            raise ValueError("Saved assessment identity is incomplete or has changed; do not resume it.")
        return original

    def to_dict(self):
        return asdict(self)

    def inputs(self):
        return {key: getattr(self, key) for key, _ in FIELDS}

    def headers(self):
        return {"User-Agent": self.user_agent, HEADER: self.header_value}

    def check_window(self, now=None):
        start, end = map(utc_instant, (part.strip() for part in self.utc_window.split("/")))
        now = now or datetime.now(timezone.utc)
        if not start <= now < end:
            raise ValueError("The assessment UTC window is not active. Start a new assessment with an authorized window.")

    def description(self):
        return "\n".join(label + ": " + getattr(self, key) for key, label in FIELDS) + (
            "\n\nStored User-Agent: " + self.user_agent
            + "\nStored " + HEADER + ": " + self.header_value
            + "\n\nSource IPs are declarations; these headers do not change the network's actual egress IP."
        )
