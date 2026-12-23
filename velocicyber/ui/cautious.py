"""Deliberate assessment setup and per-action review, without implicit approval."""

import json
import unicodedata

from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static, TextArea

from velocicyber.cautious.github_source import SourceImport
from velocicyber.cautious.identity import (
    EMERGENCY_MODE,
    FIELDS,
    HEADER,
    LABEL,
    MODE,
    AssessmentIdentity,
    cautious_window,
    emergency_defaults,
    mode_label,
)
from velocicyber.cautious.network import exception_list, partial_log_match, target
from velocicyber.cautious.review import ASSISTED_CHECKS
from velocicyber.ui.admin_email import AdminEmail
from velocicyber.ui.widgets import Menu


def approval_menu():
    return Menu("Cautious & Professional · Execution approval", [
        (False, "Manual · I approve each action (default)"),
        (True, "Assisted · Preapprove these checks with CyberSeek"),
    ], id="approval-menu", details=(
        "Review these exact commands for the current workspace before choosing Assisted.\n\n"
        + "\n".join(f"{cmd:9} {effect}" for cmd, effect in ASSISTED_CHECKS.items())
        + "\n\nResults, including names, may reach the coding model. CyberSeek must allow each use "
        "under SCOPE.MD. A denial blocks the action. Uncertainty, any changes to the commands and "
        "all other actions need your individual approval.\n\nApplies until you switch to Manual "
        "or leave this assessment. Resume starts in Manual."
    ))


def visible(text):
    return "".join(
        f"\\u{ord(char):04x}" if unicodedata.category(char).startswith("C") and char not in "\n\t" else char
        for char in text
    )


class AssessmentSetup(ModalScreen):
    DEFAULT_CSS = """
    AssessmentSetup { align: center middle; background: #000000 75%; }
    AssessmentSetup > Vertical { width: 96%; max-width: 115; height: 92%;
        background: #000000; border: solid #00cfff; padding: 0 1; }
    AssessmentSetup Label { height: auto; color: #39ff14; }
    AssessmentSetup #assessment-fields { height: 1fr; }
    AssessmentSetup Input { height: 3; margin: 0; border: tall #ff39c8; background: #000000; }
    AssessmentSetup TextArea { height: 1fr; display: none; background: #000000; color: #e3ffe7; }
    AssessmentSetup #assessment-exceptions { display: block; height: 7; }
    AssessmentSetup #assessment-scope { display: block; height: 9; border: solid #39ff14; }
    AssessmentSetup #assessment-error { height: auto; color: #ff5555; }
    AssessmentSetup Horizontal { height: 3; }
    AssessmentSetup Button { min-width: 12; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel", priority=True)]

    def __init__(self, reviewer=None, *, scope_path="SCOPE/SCOPE.MD", mode=MODE, workspace=None):
        super().__init__(id="assessment-setup")
        self.mode = mode
        self.assisted = False
        self.defaults = emergency_defaults() if mode == EMERGENCY_MODE else {"utc_window": cautious_window()}
        self.reviewer = reviewer
        self.scope_path = str(scope_path)
        self.workspace = workspace
        self.source_import = None
        self.identity = None
        self.exceptions = []

    def compose(self):
        with Vertical():
            yield Label(mode_label(self.mode), markup=False)
            yield Label("All six fields are required. Review the stored identity before confirming.", markup=False)
            if self.mode == EMERGENCY_MODE:
                yield Label("UTC date/reference and start are suggested, editable values. Enter the authorized end; "
                            "no previous identity, targets or source IPs are assumed.", markup=False)
            with VerticalScroll(id="assessment-fields"):
                yield Label("Scope file: " + self.scope_path, markup=False)
                yield Label("Review the complete scope below. To change it, cancel and use /sentinel > /SCOPE. "
                            "Changed scope needs a new assessment.", markup=False)
                yield TextArea(visible(self.reviewer["scope_text"]) if self.reviewer else "No valid scope configured.",
                               id="assessment-scope", read_only=True, soft_wrap=True)
                if self.mode == MODE:
                    yield Button("Execution approval · Manual", id="assessment-approval")
                for key, label in FIELDS:
                    yield Label(label, markup=False)
                    yield Input(value=self.defaults.get(key, ""), id="assessment-" + key)
                yield Label("Named network exceptions (JSON list, at most 16). [] means none.", markup=False)
                yield Label('Each: name, protocol (ssh/tcp/dns), ip, port, purpose. DNS also: query, query_type (A/AAAA).', markup=False)
                yield TextArea("[]", id="assessment-exceptions", soft_wrap=True, tab_behavior="focus")
                if self.mode == EMERGENCY_MODE:
                    yield Label("Confirming authorizes repeated use of these exact named exceptions within this "
                                "scope/window. New exceptions require a new assessment.", markup=False)
                    yield Label("CyberSeek observes full executable actions asynchronously and can stop the task. "
                                "Actions proceed without per-action approval and may finish before review. "
                                "Stopping cannot undo completed work.", markup=False)
                else:
                    yield Label("Names are not permissions: every use waits for explicit approval.", markup=False)
                    yield Label("Required reviewer: CyberSeek — starts automatically when you confirm this mode.", markup=False)
                    yield Label("CyberSeek reviews the full summary/code against SCOPE.MD and suggests next steps. "
                                "Manual waits for you every time. Assisted covers only the listed local checks.", markup=False)
                if self.mode == MODE and self.workspace is not None:
                    yield Label("Optional GitHub source · leave blank to request it in chat later.", markup=False)
                    yield Input(placeholder="Source repo (owner/repo)", id="github-repo")
                    yield Input(placeholder="Source folder (blank for whole repo)", id="github-folder")
                yield Label("Scope, task context and code use the confidential API; provider usage charges apply.", markup=False)
            yield TextArea("", id="assessment-preview", read_only=True, soft_wrap=True)
            yield Static("", id="assessment-error", markup=False)
            with Horizontal():
                yield Button("Review identity", id="assessment-confirm")
                yield Button("Edit", id="assessment-edit", disabled=True)
                yield Button("Cancel", id="assessment-cancel")

    def on_mount(self):
        self.query_one("#assessment-scope", TextArea).focus()

    def approval_selected(self, choice):
        if self.mode == MODE and choice is not None:
            self.assisted = choice is True
            self.query_one("#assessment-approval", Button).label = (
                "Execution approval · " + ("Assisted" if self.assisted else "Manual"))

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        if event.button.id == "assessment-approval" and self.mode == MODE:
            self.app.push_screen(approval_menu(), self.approval_selected)
        elif event.button.id == "assessment-cancel":
            self.dismiss(None)
        elif event.button.id == "assessment-edit":
            self.identity = None
            self.query_one("#assessment-fields").display = True
            self.query_one("#assessment-preview").display = False
            self.query_one("#assessment-confirm", Button).label = "Review identity"
            self.query_one("#assessment-edit", Button).disabled = True
            self.query_one("#assessment-company", Input).focus()
        elif event.button.id == "assessment-confirm":
            if self.identity is not None:
                result = (self.identity, self.exceptions, self.reviewer)
                self.dismiss((*result, self.source_import) if self.source_import else result)
                return
            try:
                if self.reviewer is None:
                    raise ValueError("Provide a valid SCOPE/SCOPE.MD via /sentinel > /SCOPE before starting this mode.")
                exceptions = exception_list(json.loads(self.query_one("#assessment-exceptions", TextArea).text))
                identity = AssessmentIdentity.create({
                    key: self.query_one("#assessment-" + key, Input).value for key, _ in FIELDS
                })
                if self.mode == MODE and self.workspace is not None:
                    self.source_import = SourceImport.selected(*(
                        self.query_one("#github-" + key, Input).value for key in ("repo", "folder")
                    ))
                    if self.source_import:
                        identity.check_window()
            except ValueError as exc:
                self.query_one("#assessment-error", Static).update(str(exc))
                return
            self.identity, self.exceptions = identity, exceptions
            self.query_one("#assessment-error", Static).update("")
            self.query_one("#assessment-fields").display = False
            preview = self.query_one("#assessment-preview", TextArea)
            emergency = self.mode == EMERGENCY_MODE
            preview.load_text(self.identity.description() + "\n\nSentinel reviewer: "
                              + ("CyberSeek (required; reactive observer, no per-action wait)" if emergency else
                                 "CyberSeek (Assisted)" if self.assisted else
                                 "CyberSeek (Manual, you approve execution)") + " · SCOPE SHA-256 " + self.reviewer["scope_sha256"]
                              + "\n\nApproved SCOPE.MD contents:\n" + visible(self.reviewer["scope_text"])
                              + ("\n\nExact exceptions authorized for this scope/window:\n" if emergency else
                                 "\n\nDeclared exceptions (not approvals):\n")
                              + json.dumps(self.exceptions, indent=2) + (
                "\n\nConfirming activates the mode, turns the journal ON, and clears this session's "
                "existing journal. Original conversation logs remain. "
                + ("New actions execute continuously without individual approval; CyberSeek can react after "
                   "an action has already completed. " if emergency else
                   "You preapprove only " + ", ".join(ASSISTED_CHECKS) + " with CyberSeek review. "
                   "Everything else needs your approval. " if self.assisted else
                   "Every proposed action needs fresh approval. ")
                + "Filesystem/network sandbox settings are locked; an external "
                "workspace returns to the default workspace. Automatic verifiers are disabled; "
                "the main model can perform checks under this mode policy. Identity starts "
                "UNVERIFIED; stored values are not proof that a "
                "target received them.\n"
            ))
            if self.source_import:
                plan = self.source_import
                preview.load_text(preview.text + f"\nRead-only import: {plan.repo}/{plan.folder} (default branch)."
                                  + f"\nLocal copy will be placed in {self.workspace}."
                                  + "\nOnly import and edit code you are authorized to copy here. "
                                  "File contents may enter model requests and any enabled training-data uploads.")
            preview.display = True
            self.query_one("#assessment-confirm", Button).label = "Confirm mode"
            self.query_one("#assessment-edit", Button).disabled = False
            self.query_one("#assessment-cancel", Button).focus()


class ModeLoading(ModalScreen):
    """Cover the previous screen until assessment startup finishes or is cancelled."""

    DEFAULT_CSS = """
    ModeLoading { align: center middle; background: #000000; }
    ModeLoading > Vertical { width: 70; max-width: 94%; height: auto; padding: 1 2; }
    ModeLoading Static { height: auto; text-align: center; }
    ModeLoading #mode-loading-title { color: #00cfff; text-style: bold; margin-bottom: 1; }
    ModeLoading #mode-loading-name { color: #ff39c8; margin-bottom: 1; }
    ModeLoading #mode-loading-detail { color: #e3ffe7; }
    ModeLoading #mode-loading-cancel { color: #39ff14; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "app.cancel_task", "Cancel startup", priority=True)]

    def __init__(self, *, mode=MODE):
        super().__init__()
        self.mode = mode

    def compose(self):
        with Vertical():
            yield Static("Loading Mode...", id="mode-loading-title", markup=False)
            yield Static("Emergency Response Mode" if self.mode == EMERGENCY_MODE else
                         "Cautious & Professional Mode", id="mode-loading-name", markup=False)
            yield Static("Starting CyberSeek and checking that scope review is ready.",
                         id="mode-loading-detail", markup=False)
            yield Static("Esc or Ctrl+X to cancel", id="mode-loading-cancel", markup=False)


class ActionReview(ModalScreen):
    DEFAULT_CSS = """
    ActionReview { align: center middle; background: #000000 85%; }
    ActionReview > Vertical { width: 96%; height: 94%; border: solid #00cfff; background: #000000; padding: 0 1; }
    ActionReview Label { height: auto; color: #39ff14; }
    ActionReview #action-summary { height: 33%; min-height: 3; color: #ff39c8; }
    ActionReview #sentinel-summary { color: #ffffff; text-style: bold; margin-bottom: 1; }
    ActionReview #sentinel-advice { margin-top: 1; }
    ActionReview TextArea { height: 1fr; background: #000000; color: #d0d0d0; border: solid #39ff14; }
    ActionReview #action-digest { height: auto; color: #00cfff; }
    ActionReview Horizontal { height: 3; }
    ActionReview Button { min-width: 14; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [
        Binding("enter", "press_selection", "Approve once", priority=True, show=False),
        Binding("escape", "dismiss(False)", "Reject", priority=True),
    ]

    def __init__(self, action, reference):
        super().__init__(id="action-review")
        self.action, self.reference = action, reference

    def compose(self):
        with Vertical():
            yield Label(LABEL + " · " + self.reference, markup=False)
            yield Label("Proposed action — has not executed. Review the purpose AND all arguments.", markup=False)
            with VerticalScroll(id="action-summary"):
                if self.action.get("sentinel_summary"):
                    yield Static("CyberSeek summary\n" + visible(self.action["sentinel_summary"]),
                                 id="sentinel-summary", markup=False)
                yield Static("Coding model’s stated purpose\n" + visible(self.action["summary"]),
                             id="coding-purpose", markup=False)
                if self.action.get("sentinel_reason"):
                    yield Static(visible(self.action["sentinel_reason"]), id="sentinel-advice", markup=False)
            yield TextArea(json.dumps(self.action["call"], indent=2),
                           id="action-code", read_only=True, soft_wrap=True)
            yield Static("Exact call SHA-256: " + self.action["sha256"], id="action-digest", markup=False)
            yield Label("Enter approves this invocation. Esc rejects. A script can contain multiple commands.", markup=False)
            with Horizontal():
                yield Button("Reject / stop", id="action-reject")
                yield Button("Approve once", id="action-approve")

    def on_mount(self):
        self.query_one("#action-approve", Button).focus()

    def action_press_selection(self):
        # Enter honors an explicitly focused button, including Reject. While
        # reading the summary or code it invokes the dialog's default button.
        button = self.focused if isinstance(self.focused, Button) else self.query_one("#action-approve", Button)
        button.press()

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        self.dismiss(event.button.id == "action-approve")


VERIFICATION_LABELS = {
    "VERIFIED": "🟢 VERIFIED",
    "PARTIALLY VERIFIED": "🟡 PARTIALLY VERIFIED",
    "UNVERIFIED": "🔴 UNVERIFIED",
}


class VerificationForm(ModalScreen):
    """Review a verification GET or enter a single server's evidence."""

    DEFAULT_CSS = """
    VerificationForm { align: center middle; background: #000000 80%; }
    VerificationForm > Vertical { width: 96%; max-width: 115; height: 96%; max-height: 36;
        background: #000000; border: solid #00cfff; padding: 0 1; }
    VerificationForm Label { height: auto; color: #39ff14; }
    VerificationForm #verification-fields { height: 1fr; }
    VerificationForm .field { height: 2; }
    VerificationForm .field Label { width: 26; }
    VerificationForm .field Input, VerificationForm .field Select { width: 1fr; }
    VerificationForm #verification-fields > Label { width: 100%; }
    VerificationForm Input { height: 1; border: none; border-left: thick #ff39c8; padding: 0 1;
        background: #171717; color: #ffffff; }
    VerificationForm Input:focus { border: none; border-left: thick #39ff14; }
    VerificationForm.stacked .field { layout: vertical; height: 3; }
    VerificationForm.stacked .field Label, VerificationForm.stacked .field Input,
    VerificationForm.stacked .field Select { width: 100%; }
    VerificationForm .field-group { height: auto; }
    VerificationForm #partial-fields, VerificationForm #verification-preview { display: none; }
    VerificationForm #verification-preview { height: 1fr; }
    VerificationForm #verification-error { height: auto; color: #ff5555; }
    VerificationForm #verification-hint { height: auto; color: #ffda44; }
    VerificationForm #verification-buttons { height: 3; }
    VerificationForm #verification-mail { height: 1; border: none; background: #262638; color: #00cfff; }
    VerificationForm Button { min-width: 8; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel", priority=True)]

    def __init__(self, policy, *, probe=None):
        super().__init__(id="verification-evidence-form" if probe else "verification-form")
        self.policy, self.probe = policy, probe
        self.reviewed = None
        self.review_label = "Review evidence" if probe else "Review request"

    @staticmethod
    def field(name, label, placeholder=""):
        return Horizontal(Label(label, markup=False), Input(id="verification-" + name, placeholder=placeholder),
                          classes="field")

    def compose(self):
        with Vertical():
            yield Label("Target verification · " + self.policy.identity.reference, markup=False)
            with VerticalScroll(id="verification-fields"):
                latest = self.policy.latest_probe()
                if latest and latest.get("finished") and type((latest.get("result") or {}).get("status")) is int:
                    yield Button("Admin email", id="verification-mail", compact=True)
                if self.probe:
                    destination = self.probe["target"]
                    status = self.policy.verification_statuses()[destination["key"]]
                    yield Label(f"Target {VERIFICATION_LABELS[status]} · {self.probe['started'][:19]}Z\n"
                                f"GET {destination['url']} · {destination['ip']}", markup=False)
                    yield Static("Use the server log for this request. Never copy sender values.",
                                 id="verification-hint", markup=False)
                    with Horizontal(classes="field"):
                        yield Label("Evidence")
                        yield Select([
                            ("Full · Received", "full"),
                            ("Partial · Logged", "logged_at"),
                            ("Partial · Completed", "completed_at"),
                            ("Partial · Received", "received_at"),
                        ], allow_blank=False, value="full", compact=True, id="verification-kind")
                    yield self.field("url", "URL", "Exact URL from the server")
                    yield self.field("datetime", "Datetime (UTC)", "YYYY-MM-DDTHH:MM:SSZ")
                    with Vertical(id="full-fields", classes="field-group"):
                        yield self.field("user-agent", "User-Agent")
                        yield self.field("assessment", HEADER)
                    with Vertical(id="partial-fields", classes="field-group"):
                        yield self.field("method", "Method")
                        yield self.field("path", "Request path")
                        yield self.field("status", "HTTP status")
                else:
                    yield Static(self.request_notice(), id="verification-hint", markup=False)
                    with Horizontal(classes="field"):
                        yield Label("Verification method")
                        yield Select([("Server log", "target-log"), ("Header echo", "echo")],
                                     allow_blank=False, value="target-log", compact=True, id="verification-method")
                    yield self.field("url", "Verification URL")
                    yield self.field("ip", "Pinned IP", "Numeric address")
            with VerticalScroll(id="verification-preview"):
                yield Static("", id="verification-summary", markup=False)
            yield Static("", id="verification-error", markup=False)
            with Horizontal(id="verification-buttons"):
                yield Button(self.review_label, id="verification-confirm")
                yield Button("New request" if self.probe else "Edit", id="verification-edit", disabled=not self.probe)
                yield Button("Cancel", id="verification-cancel")

    def request_notice(self):
        notice = "Approve one verification GET. Redirects will not be followed."
        previous = self.policy.latest_probe()
        if not previous:
            return notice + "\nAdmin email becomes available once a request receives a response."
        key = previous["target"]["key"]
        status = VERIFICATION_LABELS[self.policy.verification_statuses()[key]]
        notice += f"\nLast target {status} · {previous['target']['url']}"
        if self.policy.pending_probe():
            notice += (f"\nApproving replaces the {previous['started'][:19]}Z exchange. "
                       "Earlier requests and evidence remain in your records.")
        elif not previous.get("result"):
            notice += "\nThe last exchange was interrupted. Earlier requests remain read-only."
        else:
            notice += "\nNo evidence pending. Start a request only for a new verification."
        return notice

    def on_resize(self, event):
        self.set_class(event.size.width < 62, "stacked")

    def on_mount(self):
        self.query_one("#verification-url", Input).focus()

    @on(Select.Changed, "#verification-kind")
    def change_kind(self, event):
        partial = event.value != "full"
        self.query_one("#full-fields").display = not partial
        self.query_one("#partial-fields").display = partial
        self.query_one("#verification-url", Input).placeholder = (
            "Optional if absent from log" if partial else "Exact URL from the server")
        self.query_one("#verification-hint", Static).update(
            "Use the server's actual time type. Partial evidence is for the journal only. Traffic stays blocked."
            if partial else "Use the server log for this request. Never copy sender values.")
        self.query_one("#verification-error", Static).update("")

    def entered(self, name, label, *, optional=False):
        field = self.query_one("#verification-" + name, Input)
        if not field.value.strip() and not optional:
            field.focus()
            raise ValueError(f"Enter {label} from the server log.")
        return field.value

    def review_evidence(self):
        kind = self.query_one("#verification-kind", Select).value
        partial = kind != "full"
        url = self.entered("url", "the URL", optional=partial).strip()
        stamp = self.entered("datetime", "the UTC datetime").strip()
        if partial:
            method = self.entered("method", "the method").strip()
            path = self.entered("path", "the path").strip()
            status = self.entered("status", "the HTTP status").strip()
            if not status.isascii() or not status.isdecimal() or len(status) != 3:
                raise ValueError("Enter a three-digit HTTP status.")
            value = {"method": method, "path": path, "status": int(status), kind: stamp}
            if url:
                value["url"] = url
            partial_log_match(self.probe, value)
            preview = ("Partial log · Journal evidence only. Traffic stays blocked.\n\n"
                       f"URL   {url or 'Not recorded'}\n{kind.replace('_', ' ').capitalize()}   {stamp}\n"
                       f"Method   {method}\nPath   {path}\nHTTP status   {status}")
        else:
            headers = {"User-Agent": self.entered("user-agent", "User-Agent"),
                       HEADER: self.entered("assessment", HEADER)}
            value = {"url": url, "received_at": stamp, "headers": headers}
            self.policy.validate_target_log(self.probe["id"], json.dumps(value))
            preview = (f"Confirm only if these values came from the server.\n\nURL   {url}\n"
                       f"Received   {stamp}\nUser-Agent   {headers['User-Agent']}\n{HEADER}   {headers[HEADER]}")
        return {"probe_id": self.probe["id"], "text": json.dumps(value), "partial": partial}, preview

    def review_request(self):
        url = self.query_one("#verification-url", Input).value
        ip = self.query_one("#verification-ip", Input).value
        if not ip.strip():
            raise ValueError("Enter the pinned numeric IP.")
        destination = target(url, ip)
        kind = self.query_one("#verification-method", Select).value
        preview = (self.request_notice() + f"\n\nGET   {destination['url']}\nPinned IP   {destination['ip']}\n"
                   + ("Verification   Header echo" if kind == "echo" else "Verification   Server log")
                   + f"\nThe harness applies the saved User-Agent and {HEADER}.")
        return {"url": destination["url"], "ip": destination["ip"], "kind": kind}, preview

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        if event.button.id == "verification-cancel":
            self.dismiss(None)
            return
        if event.button.id == "verification-mail":
            self.app.push_screen(AdminEmail(self.policy, self.policy.latest_probe()),
                                 lambda message: self.notify(message) if message else None)
            return
        fields = self.query_one("#verification-fields")
        preview = self.query_one("#verification-preview", VerticalScroll)
        confirm = self.query_one("#verification-confirm", Button)
        edit = self.query_one("#verification-edit", Button)
        error = self.query_one("#verification-error", Static)
        if event.button.id == "verification-edit":
            if self.reviewed is None and self.probe:
                self.dismiss({"new_request": True})
                return
            self.reviewed = None
            fields.display, preview.display = True, False
            confirm.label = self.review_label
            edit.label = "New request" if self.probe else "Edit"
            edit.disabled = not self.probe
            self.query_one("#verification-url", Input).focus()
            return
        if self.reviewed is not None:
            self.dismiss(self.reviewed)
            return
        try:
            self.policy.identity.check_window()
            result, summary = self.review_evidence() if self.probe else self.review_request()
        except (ValueError, TypeError) as exc:
            error.update(str(exc))
            return
        error.update("")
        self.reviewed = result
        self.query_one("#verification-summary", Static).update(visible(summary))
        fields.display, preview.display = False, True
        preview.scroll_home(animate=False)
        edit.label, edit.disabled = "Edit", False
        confirm.label = ("Save partial log" if result.get("partial") else
                         "Confirm evidence" if self.probe else "Approve verification GET")
        self.query_one("#verification-cancel", Button).focus()
