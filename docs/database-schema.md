# Mockstra Bank — SQLite Database Schema Specification

- **Engine:** SQLite ONLY (tested on SQLite `3.50.4` with `FTS5` enabled)
- **Required Pragmas (every connection):**
  - `PRAGMA foreign_keys = ON;`
  - `PRAGMA journal_mode = WAL;`
  - `PRAGMA synchronous = NORMAL;`
  - `PRAGMA busy_timeout = 10000;`
  - `PRAGMA temp_store = MEMORY;`
- **Monetary Representation:** Integer `paise` everywhere (`₹100.50` = `10050`). Never `REAL`/`FLOAT`.
- **Timestamps:** ISO-8601 UTC text (`YYYY-MM-DDTHH:MM:SS.fffZ`).
- **Source DDL:** [schema.sql](file:///c:/Users/putth/Desktop/MOCKSTAR_BANK/backend/app/database/schema.sql)

---

## 1. Entity Relationship Overview

```mermaid
erDiagram
    customers ||--|| customer_profiles : has
    customers ||--o{ customer_addresses : has
    customers ||--o{ customer_documents : uploads
    customers ||--o| customer_signatures : signs
    customers ||--o{ customer_recovery_questions : configures
    customers ||--o{ customer_accounts : owns
    customers ||--o{ auth_sessions : opens
    customers ||--o{ cards : holds
    customers ||--o{ notifications : receives
    customers ||--o{ audit_logs : logs
    customers ||--o{ ai_conversations : starts
    customers ||--o{ ai_documents : uploads

    customer_accounts ||--o{ cards : links
    customer_accounts ||--o{ transactions : records
    customer_accounts ||--o{ customer_balance_enquiries : audits
    customer_accounts ||--o{ card_application_records : funds

    cards ||--o{ card_security_attempts : tracks
    transactions ||--o{ transaction_denominations : breaks_down
    transactions ||--o| transaction_idempotency : deduplicates

    registration_sessions ||--o{ email_verification_otps : requests
    ai_conversations ||--o{ ai_messages : contains
    ai_documents ||--o{ ai_document_chunks : chunks
```

---

## 2. Complete Table Catalog (23 Required + 4 Justified Supporting = 27 Tables)

### Required Tables (Module 19)

| # | Table | Purpose | Key Constraints |
|---|---|---|---|
| 1 | `customers` | Core identity, role, email, password hash, verification status | `UNIQUE(customer_code)`, `UNIQUE(email)`, lowercase email check, `role IN ('customer','admin','operator')` |
| 2 | `customer_profiles` | First/middle/last name, gender, DOB, optional mobile | `PK/FK(customer_id)`, `gender IN ('Male','Female','Prefer not to say / Not specified')` |
| 3 | `customer_addresses` | Current & permanent addresses | `UNIQUE(customer_id, address_type)` |
| 4 | `customer_documents` | Binary `BLOB` storage for profile photos, PDFs, signature uploads, KYC docs | `doc_category` check, `byte_size > 0`, `sha256_hex` length check |
| 5 | `customer_signatures` | Typed, drawn, or uploaded signature persistence | `UNIQUE(customer_id)`, `signature_type IN ('type','draw','upload')` |
| 6 | `customer_recovery_questions` | 3 salted-hashed recovery Q&As | `UNIQUE(customer_id, question_number)`, `question_number IN (1,2,3)` |
| 7 | `customer_accounts` | Primary savings account w/ unique 16-digit Acct# & 11-char Mock IFSC | `UNIQUE(account_number)`, `UNIQUE(mock_ifsc_code)`, `balance_paise >= 0`, `GLOB` format checks |
| 8 | `account_number_sequences` | Atomic counter for `482916375028` + `0001..9999` | `last_value BETWEEN 0 AND max_value`, `max_value = 9999` |
| 9 | `mock_ifsc_sequences` | Atomic counter for `MOCK` + `0` + `000001..999999` | `last_value BETWEEN 0 AND max_value`, `max_value = 999999` |
| 10 | `email_verification_otps` | Salted hashed 6-digit OTPs, attempts, cooldown, expiry, SMTP status | `status`, `purpose`, `delivery_status` checks; rate-limit indexes |
| 11 | `registration_sessions` | Pre-registration server draft (no plaintext password/PIN/recovery answers) + temporary BLOBs | `UNIQUE(session_token_hash)` |
| 12 | `cards` | Fictional `9000...` cards across 4 categories w/ salted PIN hash & 3-strike lock | `UNIQUE(card_uid)`, `UNIQUE(card_number_hash)`, `status IN ('active','deactivated','blocked_pin')` |
| 13 | `card_security_attempts` | Audit log of ATM PIN attempts, resets, blocks, reactivations | FK to `cards` & `customers` |
| 14 | `card_application_records` | Card application workflow (`draft` → `reviewed` → `approved`/`rejected`) | `UNIQUE(application_uid)`, no plaintext PIN |
| 15 | `transactions` | Append-only financial ledger (`amount_paise > 0`, before/after balances) | `UNIQUE(transaction_uid)`, `BEFORE DELETE` & `BEFORE UPDATE` immutability triggers |
| 16 | `transaction_denominations` | Exact cash note breakdown linked to a transaction | `denomination_paise IN (200000,50000,20000,10000,5000,2000,1000,500,100)`, `line_total_paise = denomination_paise * note_count` |
| 17 | `transaction_idempotency` | Duplicate-submission protection per customer + endpoint + key | `UNIQUE(customer_id, endpoint, idempotency_key)` |
| 18 | `notifications` | Persistent bell notifications for all 13 event types | `is_read IN (0,1)`, index `(customer_id, is_read, created_at)` |
| 19 | `audit_logs` | Security & compliance event stream (no secrets) | `actor_type IN ('customer','admin','operator','system')` |
| 20 | `ai_conversations` | Per-customer AI Assistant chat threads | FK `customers` |
| 21 | `ai_messages` | Messages, attachment metadata, source refs, optional audio `BLOB` | `role IN ('user','assistant','system')` |
| 22 | `ai_documents` | Uploaded PDF/image & global knowledge-base docs (`customer_id NULL`) | `ingestion_status IN ('pending','processed','failed')` |
| 23 | `ai_document_chunks` | Chunked document text, page number, optional `embedding_json` | `UNIQUE(document_id, chunk_index)` |

### Justified Supporting Tables

| # | Table | Justification |
|---|---|---|
| 24 | `auth_sessions` | Revocable server-side auth sessions & CSRF digests (required for session invalidation on password reset and secure logout) |
| 25 | `security_rate_limits` | Persistent rate limiting & lockout buckets without Redis (SQLite ONLY rule) |
| 26 | `ai_document_chunks_fts` | SQLite FTS5 external-content virtual table kept in sync via triggers for RAG retrieval |
| 27 | `customer_balance_enquiries` | Records ATM Balance Enquiry audit events without mutating the `transactions` ledger (Module 11) |

---

## 3. Ledger Immutability Rules

- `trg_transactions_no_delete`: aborts any `DELETE` on `transactions`.
- `trg_transactions_immutable_fields`: aborts any `UPDATE` modifying `transaction_uid`, `account_id`, `customer_id`, `card_id`, `tx_type`, `direction`, `amount_paise`, `balance_before_paise`, `balance_after_paise`, `value_date`, `created_at`, or reverting a `reversed` row back to `completed`. The only permissible update is marking `status = 'reversed'` when inserting a linked `reversal` transaction row.
- Check constraint `CHECK ((direction = 'credit' AND balance_after_paise = balance_before_paise + amount_paise) OR (direction = 'debit' AND balance_after_paise = balance_before_paise - amount_paise))` mathematically guarantees row-level balance integrity.
