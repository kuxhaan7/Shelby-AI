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


class Citation(BaseModel):
    source: str
    page: int
    quote: str
    statement: str


class FileLink(BaseModel):
    name: str
    url: str


class ChatResponse(BaseModel):
    reply: str
    model: str
    grounded: bool = True      # True when the answer came from the loaded documents
    abstained: bool = False    # True when the documents did not cover the question
    citations: list[Citation] = Field(default_factory=list)
    files: list[FileLink] = Field(default_factory=list)  # owner only: files the agent attached


class TTSRequest(BaseModel):
    text: str



class WebhookCreateRequest(BaseModel):
    name: str
    skill_name: str
    secret: str | None = None


