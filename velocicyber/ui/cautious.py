"""Deliberate assessment setup and per-action review, without implicit approval."""

import json

from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, TextArea

from velocicyber.cautious.identity import FIELDS, LABEL, AssessmentIdentity


class AssessmentSetup(ModalScreen):
    DEFAULT_CSS = """
    AssessmentSetup { align: center middle; background: #000000 75%; }
    AssessmentSetup > Vertical { width: 96%; max-width: 115; height: 92%;
        background: #000000; border: solid #00cfff; padding: 0 1; }
    AssessmentSetup Label { height: auto; color: #39ff14; }
    AssessmentSetup #assessment-fields { height: 1fr; }
    AssessmentSetup Input { height: 3; margin: 0; border: tall #ff39c8; background: #000000; }
    AssessmentSetup TextArea { height: 1fr; display: none; background: #000000; color: #e3ffe7; }
    AssessmentSetup #assessment-error { height: auto; color: #ff5555; }
    AssessmentSetup Horizontal { height: 3; }
    AssessmentSetup Button { min-width: 12; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel", priority=True)]

    def __init__(self):
        super().__init__(id="assessment-setup")
        self.identity = None

    def compose(self):
        with Vertical():
            yield Label(LABEL, markup=False)
            yield Label("All six fields are required. Review the stored identity before confirming.", markup=False)
            with VerticalScroll(id="assessment-fields"):
                for key, label in FIELDS:
                    yield Label(label, markup=False)
                    yield Input(id="assessment-" + key)
            yield TextArea("", id="assessment-preview", read_only=True, soft_wrap=True)
            yield Static("", id="assessment-error", markup=False)
            with Horizontal():
                yield Button("Review identity", id="assessment-confirm")
                yield Button("Edit", id="assessment-edit", disabled=True)
                yield Button("Cancel", id="assessment-cancel")

    def on_mount(self):
        self.query_one("#assessment-company", Input).focus()

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        if event.button.id == "assessment-cancel":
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
                self.dismiss(self.identity)
                return
            try:
                self.identity = AssessmentIdentity.create({
                    key: self.query_one("#assessment-" + key, Input).value for key, _ in FIELDS
                })
            except ValueError as exc:
                self.query_one("#assessment-error", Static).update(str(exc))
                return
            self.query_one("#assessment-error", Static).update("")
            self.query_one("#assessment-fields").display = False
            preview = self.query_one("#assessment-preview", TextArea)
            preview.load_text(self.identity.description() + (
                "\n\nConfirming activates the mode, turns the journal ON, and clears this session's "
                "existing journal. Original conversation logs remain. Every proposed action needs "
                "fresh approval. Identity starts UNVERIFIED; stored values are not proof that a "
                "target received them.\n"
            ))
            preview.display = True
            self.query_one("#assessment-confirm", Button).label = "Confirm mode"
            self.query_one("#assessment-edit", Button).disabled = False
            self.query_one("#assessment-cancel", Button).focus()


class ActionReview(ModalScreen):
    DEFAULT_CSS = """
    ActionReview { align: center middle; background: #000000 85%; }
    ActionReview > Vertical { width: 96%; height: 94%; border: solid #00cfff; background: #000000; padding: 0 1; }
    ActionReview Label { height: auto; color: #39ff14; }
    ActionReview #action-summary { height: auto; max-height: 30%; color: #ff39c8; }
    ActionReview TextArea { height: 1fr; background: #000000; color: #d0d0d0; border: solid #39ff14; }
    ActionReview #action-digest { height: auto; color: #00cfff; }
    ActionReview Horizontal { height: 3; }
    ActionReview Button { min-width: 14; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [Binding("escape", "dismiss(False)", "Reject", priority=True)]

    def __init__(self, action, reference):
        super().__init__(id="action-review")
        self.action, self.reference = action, reference

    def compose(self):
        with Vertical():
            yield Label(LABEL + " · " + self.reference, markup=False)
            yield Label("Proposed action — has not executed. Review the purpose AND all arguments.", markup=False)
            with VerticalScroll(id="action-summary"):
                yield Static(self.action["summary"], markup=False)
            yield TextArea(json.dumps(self.action["call"], indent=2, ensure_ascii=False),
                           id="action-code", read_only=True, soft_wrap=True)
            yield Static("Exact call SHA-256: " + self.action["sha256"], id="action-digest", markup=False)
            yield Label("Approve only this invocation; scripts may contain multiple commands. Esc rejects.", markup=False)
            with Horizontal():
                yield Button("Reject / stop", id="action-reject")
                yield Button("Approve once", id="action-approve")

    def on_mount(self):
        self.query_one("#action-reject", Button).focus()

    @on(Button.Pressed)
    def pressed(self, event):
        event.stop()
        self.dismiss(event.button.id == "action-approve")
