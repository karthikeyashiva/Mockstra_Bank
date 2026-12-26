"""Pydantic request validation schemas for AI Assistant, RAG uploads, and Voice."""

from __future__ import annotations

from pydantic import BaseModel, Field


class AiChatPayload(BaseModel):
    conversationId: int | None = Field(default=None, gt=0)
    message: str = Field(min_length=1, max_length=8000)
    attachmentDocumentIds: list[int] = Field(default_factory=list, max_length=10)
    requestAudioResponse: bool = False
    useWebSearch: bool = False
