"""The website's chat: answers come from the loaded documents only, with page citations.

Every message takes one of three fixed paths, decided by plain rules, not by a model:

  greeting or "what can you do?"  -> a fixed reply (nothing to get wrong)
  image only                      -> a fixed reply saying images aren't supported here
  an attempt to override the rules -> a fixed refusal (see guardrails.injection_reason)
  anything else                   -> search the documents, answer from them with checked
                                     citations, or say "I don't have that in the loaded documents"

Personal details (emails, phone numbers, card numbers...) are removed from the text before it is
searched, sent to a model or cached.

This path has no tools, no memory and no web search, and it never opens the owner's stores.
Which documents it may search is passed in by the caller from the user's role.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .guardrails import injection_reason, redact_pii
from .prompts import ABSTAIN_HINT, BLOCKED_REPLY, IMAGE_REPLY, PII_NOTE, SMALL_TALK_REPLY
from .rag.citations import answer

MAX_QUESTION_CHARS = 2000   # longer input is cut: the search can't use more than this anyway
FOLLOW_UP_WORDS = 4         # a message this short is read together with the previous question

_SMALL_TALK = re.compile(
    r"(hi|hello|hey|yo|hiya|good (morning|afternoon|evening)|thanks|thank you|thx|help|"
    r"who are you|what are you|what can you do|what do you do|how are you|"
    r"(hi|hello|hey) (there|shelby))"
)


@dataclass(frozen=True)
class PublicReply:
    text: str
    kind: str                       # "small_talk", "image", "blocked", "answer", "abstained" or "agent"
    model: str = "none"             # the model that wrote the answer, if one was called
    citations: list[dict] = field(default_factory=list)
    pii_redacted: int = 0           # how many personal details were removed from the question
    cost_usd: float = 0.0
    cache_hit: bool = False
    files: list[dict] = field(default_factory=list)  # downloads the owner's agent attached

    @property
    def grounded(self) -> bool:
        return self.kind in ("answer", "abstained")

    @property
    def abstained(self) -> bool:
        return self.kind == "abstained"


def _user_turns(messages: list[dict]) -> list[tuple[str, bool]]:
    """For each user message: its text, and whether it carried an image."""
    turns = []
    for message in messages:
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            turns.append((content.strip(), False))
            continue
        blocks = content if isinstance(content, list) else []
        text = " ".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        has_image = any(isinstance(b, dict) and b.get("type") == "image" for b in blocks)
        turns.append((text.strip(), has_image))
    return turns


def _is_small_talk(text: str) -> bool:
    return _SMALL_TALK.fullmatch(re.sub(r"[^a-z ]+", "", text.lower()).strip()) is not None


def build_query(turns: list[tuple[str, bool]]) -> str:
    """The text to search for: the latest question, joined to the one before it if it is very short."""
    latest = turns[-1][0]
    if len(latest.split()) <= FOLLOW_UP_WORDS and len(turns) > 1 and turns[-2][0]:
        latest = f"{turns[-2][0]} {latest}"
    return latest[:MAX_QUESTION_CHARS]


def respond(messages: list[dict], visibility: list[str] | tuple[str, ...] = ("public",)) -> PublicReply:
    """Reply to the latest user message, searching only the documents in `visibility`."""
    turns = _user_turns(messages)
    if not turns:
        return PublicReply(SMALL_TALK_REPLY, kind="small_talk")

    text, has_image = turns[-1]
    if not text:
        return PublicReply(IMAGE_REPLY if has_image else SMALL_TALK_REPLY,
                           kind="image" if has_image else "small_talk")
    if _is_small_talk(text):
        return PublicReply(SMALL_TALK_REPLY, kind="small_talk")

    query = build_query(turns)  # the latest question, plus the one before it if it was a short follow-up
    if injection_reason(query):
        return PublicReply(BLOCKED_REPLY, kind="blocked")
    query, found = redact_pii(query)
    pii = sum(found.values())
    note = PII_NOTE if pii else ""

    result = answer(query, visibility=list(visibility))
    llm_info = result.get("llm") or {}
    common = dict(model=llm_info.get("model", "none"), pii_redacted=pii,
                  cost_usd=llm_info.get("cost_usd", 0.0), cache_hit=llm_info.get("cache_hit", False))
    if result["abstained"]:
        return PublicReply(result["answer"] + ABSTAIN_HINT + note, kind="abstained", **common)
    return PublicReply(result["answer"] + note, kind="answer", citations=result["citations"], **common)
