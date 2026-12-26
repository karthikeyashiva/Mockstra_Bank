"""AI Assistant conversation, message, document, and RAG chunk models."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Nullable, utc_now_iso


class AiConversation(Base):
    __tablename__ = "ai_conversations"
    __table_args__ = (
        CheckConstraint("is_archived IN (0, 1)", name="ck_ai_conv_archived"),
        Index("idx_ai_conversations_customer", "customer_id", "is_archived", "updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    is_archived: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)


class AiMessage(Base):
    __tablename__ = "ai_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'system')", name="ck_ai_msg_role"),
        CheckConstraint(
            "audio_duration_sec IS NULL OR audio_duration_sec >= 0",
            name="ck_ai_msg_audio_dur",
        ),
        Index("idx_ai_messages_conv", "conversation_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    attachments_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    source_references_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    audio_mime_type: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    audio_blob: Mapped[Nullable[bytes]] = mapped_column(LargeBinary, nullable=True)
    audio_duration_sec: Mapped[Nullable[int]] = mapped_column(Integer, nullable=True)
    model_provider: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    model_name: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AiDocument(Base):
    __tablename__ = "ai_documents"
    __table_args__ = (
        CheckConstraint(
            "doc_kind IN ('pdf', 'image', 'text', 'knowledge_base', 'video')",
            name="ck_ai_docs_kind",
        ),
        CheckConstraint("byte_size > 0", name="ck_ai_docs_size"),
        CheckConstraint("length(sha256_hex) = 64", name="ck_ai_docs_sha256"),
        CheckConstraint("page_count >= 1", name="ck_ai_docs_pages"),
        CheckConstraint(
            "ingestion_status IN ('pending', 'processed', 'failed')",
            name="ck_ai_docs_status",
        ),
        Index("idx_ai_documents_owner", "customer_id", "ingestion_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=True
    )
    conversation_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("ai_conversations.id", ondelete="SET NULL"), nullable=True
    )
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    doc_kind: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hex: Mapped[str] = mapped_column(Text, nullable=False)
    content_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ingestion_status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    error_message: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class AiDocumentChunk(Base):
    __tablename__ = "ai_document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_ai_chunk_doc_idx"),
        CheckConstraint("chunk_index >= 0", name="ck_ai_chunks_idx"),
        CheckConstraint("page_number >= 1", name="ck_ai_chunks_page"),
        CheckConstraint("token_count >= 0", name="ck_ai_chunks_tokens"),
        Index("idx_ai_chunks_owner_doc", "customer_id", "document_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ai_documents.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[Nullable[int]] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedding_json: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class RagSyncJob(Base):
    __tablename__ = "rag_sync_jobs"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('knowledge_base', 'document', 'external')",
            name="ck_rag_sync_source",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_rag_sync_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_rag_sync_attempts"),
        CheckConstraint("max_attempts > 0", name="ck_rag_sync_max_attempts"),
        UniqueConstraint("source_type", "source_key", "sha256_hex", name="uq_rag_sync_source_hash"),
        Index("idx_rag_sync_jobs_status", "status", "next_attempt_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_key: Mapped[str] = mapped_column(Text, nullable=False)
    sha256_hex: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Nullable[str]] = mapped_column(Text, nullable=True)
    checkpoint_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso, onupdate=utc_now_iso)
