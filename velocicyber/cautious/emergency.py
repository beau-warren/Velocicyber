"""Continuous assessment execution with a durable intent log and reactive sentinel."""

import json

from velocicyber.cautious.identity import EMERGENCY_MODE
from velocicyber.cautious.review import INSTRUCTIONS as CAUTIOUS_INSTRUCTIONS
from velocicyber.cautious.review import ReviewGate, ReviewStopped
from velocicyber.models.gpu_profiles import (
    CYBER_FROST_35B_REPO,
    ERGO_REPO,
    MOG_SEC_REPO,
    SAGE_REPO,
)
from velocicyber.models.pi_profiles import PI_MODEL_REPO
from velocicyber.sentinel.reviewer import current_policy

# Explicit reviewed choices, never guess architecture from a user-defined name.
# MOG is a deliberate dense-model exception, not an MoE classification.
MODELS = frozenset({CYBER_FROST_35B_REPO, ERGO_REPO, MOG_SEC_REPO, SAGE_REPO, PI_MODEL_REPO})

INSTRUCTIONS = (
    "\nEMERGENCY RESPONSE: Carry out the user's authorized incident-response task in "
    "continuous sequential steps. Include a concise plain-language purpose and intended "
    "effects beside each complete tool call, then inspect its result before the next call. "
    "Do not wait for per-action approval. CyberSeek observes executable actions asynchronously "
    "and may stop the task; a positive verdict is not permission to expand the task or scope. "
    "No parallel tools, subagents, detached/background jobs or sandbox escalation. "
    "Ask the user when necessary facts or authorization are missing; never invent them. "
    "After interruption, inspect actual effects before retrying; do not replay uncertain work.\n"
    + "Networking is isolated."
    + CAUTIOUS_INSTRUCTIONS.split("Networking is isolated.", 1)[1].split("DNS/TCP/SSH", 1)[0]
    + "DNS/TCP/SSH can only use the exact named exceptions authorized during setup, via "
    "velocicyber-net dns|tunnel --exception NAME --summary 'Explain this use'. "
    "Never propose new exception JSON or bypass the broker. HTTP requests to already verified "
    "targets and listed exception uses proceed without per-use prompts and are journaled. "
    "Unverified targets remain blocked; the operator must use /Modes > Verify target. "
    "The sandbox, identity, approved SCOPE.MD and UTC window remain mandatory.\n"
)


def validate_model(engine):
    if engine.state.active_provider not in {"local", "pi"} or engine.selected_model not in MODELS:
        raise ValueError("Emergency Response needs an eligible local/cloud coding model. Select MOG, "
                         "Cyber-Frost-35B, SAGE, Ergo or Qwen3.5-35B-A3B IQK via /local & cloud models. "
                         "CyberSeek is the scope sentinel, not the coding model in this mode.")


class EmergencyGate(ReviewGate):
    """Record and release sequential actions under the operator's setup consent."""

    def __init__(self, session, identity, notify, *, record=None):
        if session.metadata.get("mode") != EMERGENCY_MODE or not current_policy(
            session.metadata.get("sentinel_review"), mode=EMERGENCY_MODE
        ):
            raise ReviewStopped("Continuous execution requires explicit Emergency Response setup consent.")

        def event(value):
            if value["type"] == "cautious.review":
                value = {**value, "type": "emergency.action.staged"}
            elif value["type"] == "cautious.review.closed":
                return
            notify(value)

        super().__init__(session, identity, event, record=record)

    def _stage(self, call, summary, *, network=False):
        if network:
            details = json.loads(call["function"]["arguments"])["request"]
            if details.get("operation") not in {"http", "dns", "tunnel"} or details.get("new_entry"):
                raise ReviewStopped("Emergency Response cannot authorize new network exceptions during execution. "
                                    "Start a new assessment to approve the exact use case.")
        action_id = super()._stage(call, summary, network=network)
        if not self.decide(action_id, True, actor="operator-mode-policy",
                           reason="Continuous execution authorized during Emergency Response setup; "
                                  "reactive observation is not a prior review or human per-action approval."):
            raise ReviewStopped("Assessment stopped before this action could be released.")
        return action_id
