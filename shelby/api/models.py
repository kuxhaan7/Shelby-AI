"""Pydantic request/response models."""

from typing import Any, Literal
from pydantic import BaseModel, Field


class Message(BaseModel):
    role: Literal["user", "assistant"]
    # Either a plain string, or Claude's native content-block list so a turn
    # can carry images alongside text (vision).
    content: str | list[dict[str, Any]]


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)
    stream: bool = False


class ChatResponse(BaseModel):
    reply: str
    model: str


class TTSRequest(BaseModel):
    text: str



class WebhookCreateRequest(BaseModel):
    name: str
    skill_name: str
    secret: str | None = None


