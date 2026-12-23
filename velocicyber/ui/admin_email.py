"""Local administrator correspondence. Never pass a message to chat or a tool."""

import asyncio
from pathlib import Path

from textual import on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Label, Select, Static, TextArea

from velocicyber.cautious.admin_email import (
    MAX_COMMENT,
    VERDICTS,
    draft_email,
    parse_reply,
    record_reply,
)


class EmailFiles(DirectoryTree):
    def filter_paths(self, paths):
        return [p for p in paths if not p.name.startswith(".") and not p.is_symlink()
                and (p.is_dir() or p.suffix.lower() == ".eml")]


class AdminEmail(ModalScreen):
    DEFAULT_CSS = """
    AdminEmail { align: center middle; background: #000000 80%; }
    AdminEmail > Vertical { width: 96%; max-width: 108; height: 96%; max-height: 38;
        background: #000000; border: solid #00cfff; padding: 0 1; }
    AdminEmail Label { height: auto; width: 100%; color: #39ff14; }
    AdminEmail #mail-scroll { height: 1fr; }
    AdminEmail #mail-file, AdminEmail #mail-review { height: auto; display: none; }
    AdminEmail #mail-file Horizontal, AdminEmail #mail-buttons { height: 3; }
    AdminEmail #mail-path { width: 1fr; }
    AdminEmail EmailFiles { height: 8; }
    AdminEmail TextArea { height: 9; background: #171717; color: #ffffff; }
    AdminEmail #mail-comments { height: 5; }
    AdminEmail #mail-summary, AdminEmail #mail-hint { height: auto; color: #ffda44; }
    AdminEmail #mail-error { height: auto; color: #ff5555; }
    AdminEmail Button { min-width: 8; margin-right: 1; background: #000000; color: #39ff14; }
    """
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel", priority=True)]

    def __init__(self, policy, probe):
        super().__init__(id="admin-email")
        self.policy, self.probe = policy, probe
        self.reply = None

    def compose(self):
        with Vertical():
            yield Label(f"Admin email · {self.policy.identity.reference} · Journal only")
            with VerticalScroll(id="mail-scroll"):
                yield Label(f"VC-{self.probe['id']} · {self.probe['started'][:19]}Z\n"
                            f"{self.probe['target']['origin']}", markup=False)
                yield Select([("Paste reply", "paste"), ("Import .eml", "file"),
                              ("Email draft", "draft")],
                             id="mail-source", value="paste", allow_blank=False, compact=True)
                yield Static("", id="mail-hint", markup=False)
                yield TextArea(id="mail-paste", soft_wrap=True)
                with Vertical(id="mail-file"):
                    with Horizontal():
                        yield Input(placeholder="~/Downloads/reply.eml", id="mail-path")
                        yield Button("Browse", id="mail-browse")
                yield TextArea(draft_email(self.policy.identity, self.probe), read_only=True,
                               soft_wrap=True, id="mail-draft")
                with Vertical(id="mail-review"):
                    yield Static("", id="mail-summary", markup=False)
                    yield Select([(choice, choice) for choice in VERDICTS], prompt="Choose a response",
                                 id="mail-verdict", compact=True)
                    yield Label("Comment · remove sensitive details")
                    yield TextArea(id="mail-comments", soft_wrap=True)
            yield Static("", id="mail-error", markup=False)
            with Horizontal(id="mail-buttons"):
                yield Button("Review reply", id="mail-confirm")
                yield Button("Back", id="mail-back")
                yield Button("Cancel", id="mail-cancel")

    @on(Select.Changed, "#mail-source")
    @on(Button.Pressed, "#mail-back")
    def show_source(self):
        self.reply = None
        source = self.query_one("#mail-source", Select)
        source.display = True
        for widget in ("paste", "file", "draft"):
            self.query_one("#mail-" + widget).display = source.value == widget
        self.query_one("#mail-hint", Static).update({
            "paste": "Paste the administrator's reply, including From, Date and Subject if available.",
            "file": "Select a plain-text .eml up to 1 MiB. Attachments are ignored.",
            "draft": "Check the draft before copying it to your mail app. Send it there.",
        }[source.value])
        self.query_one("#mail-hint").display = True
        self.query_one("#mail-review").display = self.query_one("#mail-back").display = False
        self.query_one("#mail-error", Static).update("")
        self.query_one("#mail-confirm", Button).label = "Copy draft" if source.value == "draft" else "Review reply"
        self.query_one("#mail-scroll").scroll_home(animate=False)

    @on(Button.Pressed, "#mail-browse")
    async def browse(self):
        folder = Path.home() / "Downloads"
        tree = next(iter(self.query(EmailFiles)), None)
        if tree is None:
            tree = EmailFiles(folder if folder.is_dir() else Path.home())
            await self.query_one("#mail-file").mount(tree)
        tree.display = True
        tree.focus()

    @on(DirectoryTree.FileSelected)
    def selected_file(self, event):
        field = self.query_one("#mail-path", Input)
        field.value = str(event.path)
        self.query_one(EmailFiles).display = False
        field.focus()

    @on(Button.Pressed, "#mail-cancel")
    def cancel(self):
        self.dismiss(None)

    def preview(self, reply):
        self.reply = reply
        for widget in ("paste", "file", "source", "hint"):
            self.query_one("#mail-" + widget).display = False
        self.query_one("#mail-review").display = self.query_one("#mail-back").display = True
        statement = "Request ID matches" if reply.reference else "No request ID. Check before linking."
        self.query_one("#mail-summary", Static).update(
            f"From   {reply.sender or 'Unknown'} · {reply.date or 'Date unknown'}\n"
            f"{reply.assessment or 'No assessment ID'} · {statement}\n"
            "Sender unverified. Journal record only."
            + (f"\nExcerpt limited to {MAX_COMMENT} characters." if reply.truncated else ""))
        self.query_one("#mail-comments", TextArea).load_text(reply.comments)
        self.query_one("#mail-confirm", Button).label = "Save to journal" if reply.reference else "Link & save"
        verdict = self.query_one("#mail-verdict", Select)
        verdict.value = reply.verdict or Select.BLANK
        self.query_one("#mail-scroll").scroll_home(animate=False)
        verdict.focus()

    @on(Button.Pressed, "#mail-confirm")
    async def confirm(self):
        error = self.query_one("#mail-error", Static)
        error.update("")
        engine = self.app.engine
        if (self.app.busy or self.app.mode_busy or not engine.assessment
                or engine.session is not self.policy.session):
            error.update("Reopen this assessment when idle.")
            return
        try:
            # Re-read the current exchange before both review and save.
            network = engine.assessment_network()
            network.evidence_probe(self.probe["id"])
            if self.reply is not None:
                verdict = self.query_one("#mail-verdict", Select).value
                comments = self.query_one("#mail-comments", TextArea).text
                saved = record_reply(engine.journal(), network, self.probe["id"], self.reply, verdict, comments)
                self.dismiss("Administrator reply saved to JOURNAL.MD." if saved else "Reply already recorded.")
                return
            source = self.query_one("#mail-source", Select).value
            if source == "draft":
                self.app.copy_to_clipboard(self.query_one("#mail-draft", TextArea).text)
                self.query_one("#mail-hint", Static).update("Copy requested. Check your clipboard before sending.")
                return
            file = source == "file"
            value = (self.query_one("#mail-path", Input).value if file
                     else self.query_one("#mail-paste", TextArea).text)
            reply = await asyncio.to_thread(parse_reply, value, file=file, identity=network.identity,
                                            probe=self.probe, scrubber=engine.scrubber)
            self.preview(reply)
        except (OSError, ValueError, RuntimeError) as exc:
            error.update(str(exc))
