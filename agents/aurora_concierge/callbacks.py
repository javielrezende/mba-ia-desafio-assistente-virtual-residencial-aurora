"""Model callbacks shared by the specialists."""

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse

LATEST_MESSAGE_MARK = "[LATEST resident message — act ONLY on this one] "


def mark_latest_resident_message(callback_context: CallbackContext, llm_request: LlmRequest) -> LlmResponse | None:
    """Label, in place, the resident message of the current turn.

    When a specialist receives a transfer, the ADK hands it the whole history as user-role
    content (its own replies excepted), which the model reads as one long resident turn. An
    old request that fits the specialist's domain (e.g. "which visitors does 302 have?")
    then gets answered instead of the latest one. Marking the current message, without
    duplicating it or moving anything, removes the ambiguity. A turn that is not text (the
    answer to a confirmation) is left untouched.
    """
    user_content = callback_context.user_content
    texts = [part.text for part in (user_content.parts if user_content else []) or [] if part.text]
    if not texts:
        return None
    latest = texts[-1]
    for content in reversed(llm_request.contents):
        if content.role != "user":
            continue
        for part in reversed(content.parts or []):
            if part.text == latest:
                part.text = LATEST_MESSAGE_MARK + latest
                return None
            if part.text and part.text.startswith(LATEST_MESSAGE_MARK):
                return None  # already marked (the request object can be reused)
    return None
