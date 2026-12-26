"""Versioned, zero-duplicate Mockstra Bank 5-Level Blueprint Knowledge Base indexer."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ai import AiDocument, AiDocumentChunk, RagSyncJob
from app.utils.errors import ApiError

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
BLUEPRINT_DOC_PATH = REPO_ROOT / "docs" / "MOCKSTRA_BANK_COMPLETE_BLUEPRINT.md"
KB_VERSION = "2026.12.26.2"
KB_UPDATED_DATE = "2026-12-26"

_SECRET_LEAK_GUARD_RE = re.compile(
    r"(?:\bAIza[0-9A-Za-z_-]{20,}\b|\bAQ\.Ab8[0-9A-Za-z._-]{15,}\b|"
    r"\btvly-[0-9A-Za-z_-]{16,}\b|\bx(?:key|smtp)sib-[0-9A-Za-z._-]{12,}\b)"
)

_META_LINE_RE = re.compile(
    r"^\[Meta\s*\|\s*Source:\s*(?P<source>[^|\]]+)\|\s*Module:\s*(?P<module>[^|\]]+)\|"
    r"\s*Section:\s*(?P<section>[^|\]]+)\|\s*KB Version:\s*(?P<version>[^|\]]+)\|"
    r"\s*Updated:\s*(?P<updated>[^\]]+)\]",
    re.MULTILINE,
)


def assert_kb_text_is_secret_free(text_content: str, *, source_name: str) -> None:
    """Prevent accidental ingestion of live credentials or API keys into shared AI KB."""
    if _SECRET_LEAK_GUARD_RE.search(text_content or ""):
        raise ValueError(f"Refusing to ingest shared KB document '{source_name}': detected key-like literal.")


def parse_chunk_metadata(chunk_text: str) -> dict[str, str]:
    """Extract optional structured KB metadata header embedded inside chunk text."""
    match = _META_LINE_RE.search(chunk_text or "")
    if not match:
        return {}
    return {
        "sourceFile": match.group("source").strip(),
        "moduleName": match.group("module").strip(),
        "section": match.group("section").strip(),
        "kbVersion": match.group("version").strip(),
        "updatedAt": match.group("updated").strip(),
    }


def _slugify_module_filename(idx: int, heading: str) -> str:
    clean = re.sub(r"^Level\s+\d+\s*[—-]\s*", "", heading, flags=re.IGNORECASE)
    clean = re.sub(r"^Module\s+\d+\s*:\s*", "", clean, flags=re.IGNORECASE)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", clean).strip("_")[:48]
    return f"Mockstra_Blueprint_{idx:02d}_{slug}.md"


def parse_blueprint_sections(raw_markdown: str) -> list[dict[str, str]]:
    """Split the 5-Level Blueprint Markdown cleanly into module-scoped KB documents."""
    cleaned = (raw_markdown or "").replace("\r\n", "\n").strip()
    if not cleaned:
        return []

    parts = re.split(r"(?m)^(?=## Level\s+[12]\b)", cleaned)
    docs: list[dict[str, str]] = []
    header_preamble = ""
    section_counter = 0

    for part in parts:
        block = part.strip()
        if not block:
            continue
        if not block.startswith("## Level"):
            header_preamble = block
            continue

        section_counter += 1
        first_line = block.splitlines()[0].lstrip("#").strip()
        module_name = re.sub(r"^Level\s+\d+\s*[—-]\s*", "", first_line, flags=re.IGNORECASE).strip()
        filename = _slugify_module_filename(section_counter, first_line)

        subheadings = re.findall(r"(?m)^###\s+(.+)$", block)
        section_summary = "; ".join(sh.strip() for sh in subheadings[:6]) or module_name
        meta_banner = (
            f"[Meta | Source: docs/MOCKSTRA_BANK_COMPLETE_BLUEPRINT.md | "
            f"Module: {module_name} | Section: {section_summary} | "
            f"KB Version: {KB_VERSION} | Updated: {KB_UPDATED_DATE}]"
        )
        body = f"{meta_banner}\n\n{block}"
        if section_counter == 1 and header_preamble:
            body = f"{meta_banner}\n\n{header_preamble}\n\n{block}"

        docs.append(
            {
                "filename": filename,
                "moduleName": module_name,
                "section": section_summary,
                "content": body,
            }
        )
    return docs


def upsert_shared_kb_document(
    session: Session,
    *,
    title: str,
    text_content: str,
    module_name: str,
    section_label: str,
    source_file: str,
    kb_version: str = KB_VERSION,
    use_remote_embeddings: bool = False,
) -> tuple[AiDocument, bool]:
    """Idempotently upsert one shared KB doc, replacing outdated/duplicate copies cleanly."""
    from app.services.rag_service import (
        _hashed_bow_vector,
        chunk_pages,
        clean_extracted_text,
        generate_chunk_embedding,
    )

    assert_kb_text_is_secret_free(text_content, source_name=title)
    normalized = clean_extracted_text(text_content)
    raw = normalized.encode("utf-8")
    sha_hex = hashlib.sha256(raw).hexdigest()

    existing_docs = (
        session.execute(
            select(AiDocument)
            .where(
                AiDocument.customer_id.is_(None),
                AiDocument.original_filename == title,
            )
            .order_by(AiDocument.id.asc())
        )
        .scalars()
        .all()
    )

    if len(existing_docs) == 1 and existing_docs[0].sha256_hex == sha_hex:
        chunk_count = len(
            session.execute(
                select(AiDocumentChunk.id).where(AiDocumentChunk.document_id == existing_docs[0].id)
            ).all()
        )
        if chunk_count > 0:
            return existing_docs[0], False

    # Remove older versions or duplicate shared KB rows cleanly (triggers sync FTS5 delete)
    source_key = f"shared:{title}"
    old_jobs = (
        session.execute(
            select(RagSyncJob).where(
                RagSyncJob.source_type == "knowledge_base",
                RagSyncJob.source_key == source_key,
            )
        )
        .scalars()
        .all()
    )
    for job in old_jobs:
        if job.sha256_hex != sha_hex:
            session.delete(job)

    for old_doc in existing_docs:
        old_chunks = (
            session.execute(
                select(AiDocumentChunk).where(AiDocumentChunk.document_id == old_doc.id)
            )
            .scalars()
            .all()
        )
        for ch in old_chunks:
            session.delete(ch)
        session.flush()
        session.delete(old_doc)
    session.flush()

    meta_header = (
        f"[Meta | Source: {source_file} | Module: {module_name} | Section: {section_label} | "
        f"KB Version: {kb_version} | Updated: {KB_UPDATED_DATE}]"
    )
    # Chunk sub-blocks by ### subsection when helpful so individual modules stay focused
    page_chunks = chunk_pages([(1, normalized)], chunk_size=1400, overlap=160)
    doc = AiDocument(
        customer_id=None,
        conversation_id=None,
        original_filename=title,
        mime_type="text/markdown",
        doc_kind="knowledge_base",
        byte_size=len(raw),
        sha256_hex=sha_hex,
        content_blob=raw,
        extracted_text=normalized,
        page_count=1,
        ingestion_status="processed",
    )
    session.add(doc)
    session.flush()

    for c_idx, page_num, chunk_str in page_chunks:
        chunk_body = (
            chunk_str
            if chunk_str.lstrip().startswith("[Meta |")
            else f"{meta_header}\n{chunk_str}"
        )
        if use_remote_embeddings:
            try:
                vec, embedding_model = generate_chunk_embedding(chunk_body, timeout_seconds=10)
            except ApiError:
                vec, embedding_model = _hashed_bow_vector(chunk_body), "local-hashed-bow-128"
        else:
            vec, embedding_model = _hashed_bow_vector(chunk_body), "local-hashed-bow-128"

        session.add(
            AiDocumentChunk(
                document_id=doc.id,
                customer_id=None,
                chunk_index=c_idx,
                page_number=page_num,
                chunk_text=chunk_body,
                token_count=len(chunk_body.split()),
                embedding_json=json.dumps(vec),
                embedding_model=embedding_model,
            )
        )

    session.commit()
    return doc, True


def sync_blueprint_knowledge_base(
    session: Session,
    *,
    policy_docs: list[tuple[str, str]] | None = None,
    use_remote_embeddings: bool = False,
) -> dict[str, Any]:
    """Synchronize the 5-Level Blueprint and official policy guides into DB1 without duplicates."""
    synced_titles: list[str] = []
    updated_count = 0

    if policy_docs:
        for title, content in policy_docs:
            module_lbl = "Banking Policy" if "Policy" in title else "ATM & Cards Reference"
            _, updated = upsert_shared_kb_document(
                session,
                title=title,
                text_content=content,
                module_name=module_lbl,
                section_label=module_lbl,
                source_file=f"seed:{title}",
                use_remote_embeddings=use_remote_embeddings,
            )
            synced_titles.append(title)
            if updated:
                updated_count += 1

    if BLUEPRINT_DOC_PATH.is_file():
        blueprint_raw = BLUEPRINT_DOC_PATH.read_text(encoding="utf-8")
        sections = parse_blueprint_sections(blueprint_raw)
        valid_blueprint_names = {s["filename"] for s in sections}

        # Purge obsolete Mockstra_Blueprint_*.md rows if section numbering/names changed
        stale_blueprint_docs = (
            session.execute(
                select(AiDocument).where(
                    AiDocument.customer_id.is_(None),
                    AiDocument.original_filename.like("Mockstra_Blueprint_%.md"),
                )
            )
            .scalars()
            .all()
        )
        for stale in stale_blueprint_docs:
            if stale.original_filename not in valid_blueprint_names:
                for ch in (
                    session.execute(
                        select(AiDocumentChunk).where(AiDocumentChunk.document_id == stale.id)
                    )
                    .scalars()
                    .all()
                ):
                    session.delete(ch)
                session.flush()
                session.delete(stale)
        session.commit()

        for sec in sections:
            _, updated = upsert_shared_kb_document(
                session,
                title=sec["filename"],
                text_content=sec["content"],
                module_name=sec["moduleName"],
                section_label=sec["section"],
                source_file="docs/MOCKSTRA_BANK_COMPLETE_BLUEPRINT.md",
                use_remote_embeddings=use_remote_embeddings,
            )
            synced_titles.append(sec["filename"])
            if updated:
                updated_count += 1

    return {
        "kbVersion": KB_VERSION,
        "titles": synced_titles,
        "documentCount": len(synced_titles),
        "updatedCount": updated_count,
    }
