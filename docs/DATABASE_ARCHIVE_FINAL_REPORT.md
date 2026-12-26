# Mockstra Bank — SPEC-07 Database Archive & Preservation Final Report

> [!IMPORTANT]
> **QUARANTINE & DELETE GATE RESPECTED — ZERO LIVE OR ARCHIVE FILES MOVED/DELETED**
> - Authoritative SQLite databases [mockstra_bank.db](../backend/instance/mockstra_bank.db) (DB1) and [mockstra_admin_security.db](../backend/instance/mockstra_admin_security.db) (DB2) were **never** merged, deleted, reset, overwritten, or recreated.
> - All `49` original files across `backend/instance/` and `backend/instance/backups/` (including all `37` quarantine candidates and all live `-shm`/`-wal` sidecars) remain **100% intact** with unchanged sizes, UTC modified timestamps, and SHA-256 checksums.
> - `2` fresh single-file golden online backups (`mockstra_bank.golden.db` and `mockstra_admin_security.golden.db`) were created and verified in `backend/instance/backups/`, bringing total tracked files in `backend/instance/` to `51`.

---

## 1. Executive Summary

| Check / Artifact | Result | Details |
|---|---|---|
| **Pre & Post Live DB1 Integrity** | **PASS (`ok`)** | `mockstra_bank.db` (`7,753,728` B), UUID `f964d144-3d09-49fa-8d78-faa3a43b60f1`, schema `2026.12.24.3`, `36` user tables, `0` FK violations, SHA-256 **unchanged** (`AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C`) |
| **Pre & Post Live DB2 Integrity** | **PASS (`ok`)** | `mockstra_admin_security.db` (`94,208` B), UUID `b7697a11-70e5-4bfc-b49f-84b76f5672e0`, schema `2026.12.24.3`, `8` user tables, `0` FK violations, SHA-256 **unchanged** (`5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9`) |
| **Read-Only WAL/SHM Tooling Fix** | **FIXED & VERIFIED** | Updated [sqlite_backup.py](../backend/scripts/sqlite_backup.py) (`_open_readonly_sqlite`) to use `?mode=ro&immutable=1` when `-wal` is absent/0 bytes and `?mode=ro` when `-wal` > 0 bytes; prevents deleting or touching `-shm`/`-wal` sidecars |
| **Golden Online Backups Created** | **CREATED & VERIFIED** | [mockstra_bank.golden.db](../backend/instance/backups/mockstra_bank.golden.db) (`008381F8D4ADFB910B2DD22D60F0B1F49C5AE4F008AA1E66BDDDAB69E210E5CF`) and [mockstra_admin_security.golden.db](../backend/instance/backups/mockstra_admin_security.golden.db) (`1A2CD7CEDB7911E77F9AF982DB5D2C214760CBD3AD14F5FD7BC2E1B0D94C3379`), single-file snapshots (`0` stray `-shm`/`-wal` files) |
| **Automated Pytest Verification** | **PASS (`5/5` & `12/12`)** | `test_stabilization.py` (`5 passed in 9.00s`) and `test_stabilization.py + test_authoritative_db_consistency.py` (`12 passed in 30.38s`) after final edit to `sqlite_backup.py` |
| **Isolated Golden Restore Test** | **PASS (VERIFIED)** | Coordinator restored both `mockstra_bank.golden.db` (`ok=True`, `integrity='ok'`, `foreignKeyViolations=0`, `tableCount=36`, `sizeBytes=7753728`, `custs=2`, `txs=7`) and `mockstra_admin_security.golden.db` (`ok=True`, `integrity='ok'`, `foreignKeyViolations=0`, `tableCount=8`, `sizeBytes=94208`, `owns=[('MOWN-B41FEBC53CF16B0E', 'pending_provisioning')]`) into an isolated `TemporaryDirectory` |
| **Post-Integration Full Pytest & DB2 Crypto Check** | **PASS (`105/105`, `ok=True`)** | Full backend `pytest backend/tests -v` (`RUN_LIVE_TAVILY_TEST=1`) passed `105/105` in `227.22s`; read-only `verify_db2_encryption()` on live DB2 returned `ok=True`, `decryptionValidUtf8=True`, `hmacSelfMatch=True`, `customerRecordMatched=True`; live DB1/DB2 SHA-256 unchanged |
| **Quarantine CLI & Dry-Run Verification** | **IMPLEMENTATION COMPLETE (`keep=14`, `candidates=37`)** | Implemented reversible `quarantine` (`--dry-run` default / `--execute`) and `restore-quarantine` in [sqlite_backup.py](../backend/scripts/sqlite_backup.py); verified on `tmp_path` (`test_sqlite_quarantine_dry_run_execute_and_rollback`) and dry-run against `backend/instance/` (`0` files moved without approval) |

---

## 2. Live DB1 & DB2 Strict Read-Only Verification

Executed prior to any backup writes using `C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe` with strict read-only SQLite URI mode (`file:...?mode=ro&immutable=1`, `uri=True`) after confirming both `-wal` sidecar files were `0` bytes (`mockstra_bank.db-wal` = `0` B, `mockstra_admin_security.db-wal` = `0` B).

### 2.1 Header, PRAGMA & Identity Summary

| Metric | DB1 (`backend/instance/mockstra_bank.db`) | DB2 (`backend/instance/mockstra_admin_security.db`) |
|---|---|---|
| **Size (Bytes)** | `7,753,728` | `94,208` |
| **`-wal` / `-shm` Sizes (Bytes)** | `0` / `32,768` | `0` / `32,768` |
| **SQLite Magic / Page Size** | `SQLite format 3\0` / `4096` | `SQLite format 3\0` / `4096` |
| **Header Journal Bytes (`[18:20]`)** | `[2, 2]` (WAL) | `[2, 2]` (WAL) |
| **Header Change Counter (`[24:28]`)** | `14` | `2` |
| **`PRAGMA quick_check;`** | `ok` | `ok` |
| **`PRAGMA integrity_check;`** | `ok` | `ok` |
| **`PRAGMA foreign_key_check;`** | `0` violations (`PRAGMA foreign_keys = ON`) | `0` violations (`PRAGMA foreign_keys = ON`) |
| **`database_instance_uuid`** | `f964d144-3d09-49fa-8d78-faa3a43b60f1` | `b7697a11-70e5-4bfc-b49f-84b76f5672e0` |
| **`environment_name`** | `development` | `development` |
| **`schema_version`** | `2026.12.24.3` | `2026.12.24.3` |
| **`initialized_at`** | `2026-12-24T12:22:40.908783Z` | `2026-12-24T12:22:40.989756Z` |
| **User Tables (`sqlite_%` excluded)** | `36` | `8` |

### 2.2 Complete User Table Row Counts

**DB1 (`mockstra_bank.db` — 36 tables):**

| Table | Rows | Table | Rows | Table | Rows |
|---|---:|---|---:|---|---:|
| `account_number_sequences` | `1` | `card_application_records` | `2` | `email_verification_otps` | `5` |
| `ai_conversations` | `0` | `card_recovery_authorizations` | `0` | `mock_ifsc_sequences` | `1` |
| `ai_document_chunks` | `3` | `card_security_attempts` | `13` | `notifications` | `13` |
| `ai_document_chunks_fts` | `3` | `cards` | `2` | `password_reset_authorizations` | `0` |
| `ai_document_chunks_fts_config` | `1` | `customer_accounts` | `2` | `rag_sync_jobs` | `0` |
| `ai_document_chunks_fts_data` | `5` | `customer_addresses` | `4` | `registration_sessions` | `3` |
| `ai_document_chunks_fts_docsize` | `3` | `customer_balance_enquiries` | `1` | `security_rate_limits` | `3` |
| `ai_document_chunks_fts_idx` | `3` | `customer_documents` | `3` | `support_requests` | `0` |
| `ai_documents` | `2` | `customer_profiles` | `2` | `transaction_denominations` | `7` |
| `ai_messages` | `0` | `customer_recovery_questions` | `6` | `transaction_idempotency` | `7` |
| `audit_logs` | `45` | `customer_signatures` | `2` | `transactions` | `7` |
| `auth_sessions` | `8` | `customers` | `2` | `database_identity` | `1` |

**DB2 (`mockstra_admin_security.db` — 8 tables):**

| Table | Rows | Table | Rows |
|---|---:|---|---:|
| `admin_otp_records` | `0` | `owner_identity` | `1` |
| `admin_rate_limits` | `0` | `owner_recovery_questions` | `3` |
| `database_identity` | `1` | `owner_verification_attempts` | `0` |
| `owner_audit_logs` | `3` | `owner_verification_sessions` | `0` |

### 2.3 Verified Customer Rows & Owner Row (Non-Secret Summary)

- **DB1 Customer Rows (`2` verified active customers):**
  - `id=1`, `customer_code=MCUST000001`, `role=customer`, `is_active=1`, `email_verified=1`, account `4829163750280001`, IFSC `MOCK0000001`, `balance_paise=0`, `account_status=active`.
  - `id=2`, `customer_code=MCUST000002`, `role=customer`, `is_active=1`, `email_verified=1`, account `4829163750280002`, IFSC `MOCK0000002`, `balance_paise=55600000`, `account_status=active`.
- **DB2 Owner Row (`1` record in `owner_identity` + `3` rows in `owner_recovery_questions` + `3` rows in `owner_audit_logs`):**
  - `id=1`, `owner_principal_id=MOWN-B41FEBC53CF16B0E`, `role=OWNER_ADMIN`, `status=pending_provisioning`, `mapped_customer_id=NULL`, `mapped_customer_code=NULL`, `provisioned_at=NULL`, `created_at=2026-12-24T16:39:02.622Z`, `updated_at=2026-12-24T18:14:15.712Z`.
  - Encrypted fields non-empty (`full_name_enc_len=71`, `email_enc_len=83`, `dob_enc_len=55`, `bootstrap_hash_len=97`); `owner_recovery_questions` rows `id=7,8,9` (`question_number=1,2,3`, `failed_attempts=0`, `locked_until=NULL`); `owner_audit_logs` rows `id=1,2,3` (`action=owner_terminal_setup_saved`).

---

## 3. `sqlite_backup.py` WAL / `-shm` Sidecar Investigation & Fix

### 3.1 Observed Behavior Before Fix
Testing on isolated temporary copies of `mockstra_admin_security.db*` (`tempfile.TemporaryDirectory`) confirmed three distinct SQLite behaviors:
1. **Plain `sqlite3.connect(str(path))` (previous `verify_sqlite_database`, `backup_sqlite_database` source, `restore_sqlite_database` source):** Opening an idle WAL-mode database in default read-write mode and closing the connection triggers SQLite's last-connection WAL cleanup and **deletes** both `-shm` and `-wal` sidecars on disk.
2. **URI `?mode=ro` without `immutable=1`:** Prevents `.db` writes and prevents deleting existing `-shm`/`-wal`, **but** on WAL-mode files SQLite still maps `-shm` (updating `-shm` `LastWriteTimeUtc`), and on standalone single-file WAL-header snapshots without sidecars it **creates** new `-shm` (`32,768` B) and `-wal` (`0` B) files on disk.
3. **URI `?mode=ro&immutable=1` when `-wal` is absent or `0` bytes:** Touches zero bytes and zero timestamps on `.db`, `-shm`, and `-wal`, and creates zero sidecar files next to standalone single-file backups.

### 3.2 Implemented Safe Fix in `backend/scripts/sqlite_backup.py`
Added `_open_readonly_sqlite(db_path: Path)` (matching the existing pattern in [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py#L109-L116)):
- Checks `wal_path = Path(f"{db_path}-wal")`; uses `?mode=ro&immutable=1` only when `-wal` is absent or `0` bytes, and `?mode=ro` when `-wal` has `> 0` bytes so live uncheckpointed WAL frames are still included in verification and online backups.
- Preserves `"journalMode": "wal"` in `verify_sqlite_database` when `use_immutable` is true and header bytes `[18:20]` are `b"\x02\x02"`.
- Applied `_open_readonly_sqlite` to `verify_sqlite_database`, `src` in `backup_sqlite_database`, and `src` in `restore_sqlite_database`.

---

## 4. Golden Backup Creation & Full 51-File SHA-256 Manifest

### 4.1 Commands Executed & Results

```powershell
C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py verify --db backend/instance/mockstra_bank.db
C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py verify --db backend/instance/mockstra_admin_security.db
C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py backup --source backend/instance/mockstra_bank.db --dest backend/instance/backups/mockstra_bank.golden.db
C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py backup --source backend/instance/mockstra_admin_security.db --dest backend/instance/backups/mockstra_admin_security.golden.db
```

All four commands exited `0`:
- `mockstra_bank.db` verify: `ok=true`, `integrity="ok"`, `foreignKeyViolations=0`, `journalMode="wal"`, `tableCount=36`, `sizeBytes=7753728`.
- `mockstra_admin_security.db` verify: `ok=true`, `integrity="ok"`, `foreignKeyViolations=0`, `journalMode="wal"`, `tableCount=8`, `sizeBytes=94208`.
- `mockstra_bank.golden.db` backup + verify: `ok=true`, `integrity="ok"`, `foreignKeyViolations=0`, `journalMode="wal"`, `tableCount=36`, `sizeBytes=7753728`.
- `mockstra_admin_security.golden.db` backup + verify: `ok=true`, `integrity="ok"`, `foreignKeyViolations=0`, `journalMode="wal"`, `tableCount=8`, `sizeBytes=94208`.

### 4.2 Pre vs Post Live DB1/DB2 SHA-256 Verification

| File | Pre-Operation SHA-256 | Post-All-Operations SHA-256 | Changed? |
|---|---|---|---|
| `backend/instance/mockstra_bank.db` | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` | **NO (Unchanged)** |
| `backend/instance/mockstra_admin_security.db` | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` | **NO (Unchanged)** |

### 4.3 Complete Inventory of All 51 Files (`49` Original + `2` Golden Backups)

#### A. Active Authoritative Databases & Sidecars (`KEEP IN PLACE` — 6 Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Classification |
|---|---:|---|---|---|
| `mockstra_bank.db` | 7,753,728 | `2026-12-24T17:56:46.2052260Z` | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` | **KEEP** (Active DB1) |
| `mockstra_bank.db-shm` | 32,768 | `2026-12-25T02:21:12.4127189Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **KEEP** (Active DB1 SHM) |
| `mockstra_bank.db-wal` | 0 | `2026-12-24T18:16:26.2547036Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **KEEP** (Active DB1 WAL) |
| `mockstra_admin_security.db` | 94,208 | `2026-12-24T18:14:16.1750717Z` | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` | **KEEP** (Active DB2) |
| `mockstra_admin_security.db-shm` | 32,768 | `2026-12-25T02:26:51.1929426Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **KEEP** (Active DB2 SHM) |
| `mockstra_admin_security.db-wal` | 0 | `2026-12-24T18:16:26.2859327Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **KEEP** (Active DB2 WAL) |

#### B. Fresh Authoritative Golden Online Backups (`KEEP` — 2 New Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Classification |
|---|---:|---|---|---|
| `backups/mockstra_bank.golden.db` | 7,753,728 | `2026-12-25T12:42:12.2077982Z` | `008381F8D4ADFB910B2DD22D60F0B1F49C5AE4F008AA1E66BDDDAB69E210E5CF` | **KEEP** (Golden DB1 Snapshot) |
| `backups/mockstra_admin_security.golden.db` | 94,208 | `2026-12-25T12:42:16.4831675Z` | `1A2CD7CEDB7911E77F9AF982DB5D2C214760CBD3AD14F5FD7BC2E1B0D94C3379` | **KEEP** (Golden DB2 Snapshot) |

#### C. Prior `.verified.db` Snapshot Pair (`KEEP` Until Post-Quarantine Sign-Off — 6 Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Classification |
|---|---:|---|---|---|
| `backups/mockstra_bank.verified.db` | 7,753,728 | `2026-12-24T14:40:36.2448501Z` | `220C427EFB609F4252D0DBA6A28EA559A3685774A48A3F2DA75B1C1BADE8B278` | **KEEP** (Pre-17:56 snapshot) |
| `backups/mockstra_bank.verified.db-shm` | 32,768 | `2026-12-24T14:59:27.8360270Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **KEEP** (Sidecar) |
| `backups/mockstra_bank.verified.db-wal` | 0 | `2026-12-24T14:59:01.0512619Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **KEEP** (Sidecar) |
| `backups/mockstra_admin_security.verified.db` | 94,208 | `2026-12-24T14:40:36.3321598Z` | `2AAAB5E747800CD9EEE4F0563A4A1B1FE56F64BAC8A158F4BEFF595AACDA5BB6` | **KEEP** (Pre-18:14 snapshot) |
| `backups/mockstra_admin_security.verified.db-shm` | 32,768 | `2026-12-24T14:59:28.0356561Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **KEEP** (Sidecar) |
| `backups/mockstra_admin_security.verified.db-wal` | 0 | `2026-12-24T14:59:28.0275740Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **KEEP** (Sidecar) |

#### D. Quarantine Candidates — Root `backend/instance/` (`13` Files — Untouched, Awaiting Explicit Approval)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Classification |
|---|---:|---|---|---|
| `mockstra-browser-test.db` | 5,181,440 | `2026-12-24T06:11:17.8455174Z` | `3FCECE2CC8C559EEA8A4790982485D2BB1C5446355C27B5E081A7C8E74159561` | **QUARANTINE CANDIDATE** (Scratch test DB) |
| `mockstra-browser-test.db-shm` | 32,768 | `2026-12-24T13:08:02.2979188Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra-browser-test.db-wal` | 0 | `2026-12-24T10:19:16.1923021Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.db.backup-20261223-190839` | 7,753,728 | `2026-12-23T13:13:41.4922256Z` | `AE8795C7F44D03EAE84EDBE707BA13EE4AE09089163D6F0A2EF7779214C75F63` | **QUARANTINE CANDIDATE** (Legacy backup) |
| `mockstra_bank.db.backup-20261223-190839-shm` | 32,768 | `2026-12-24T10:19:16.2966090Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.db.backup-20261223-190839-wal` | 0 | `2026-12-24T10:19:16.2956093Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.db.pre-browser-20261223-192845` | 7,753,728 | `2026-12-23T13:46:56.6008885Z` | `15875D5F2B51EC854755FE5A885413E78F8C3BDF789A1AEF2B2CDD576FBA8AD7` | **QUARANTINE CANDIDATE** (Legacy backup) |
| `mockstra_bank.db.pre-browser-20261223-192845-shm` | 32,768 | `2026-12-24T10:19:16.3678567Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.db.pre-browser-20261223-192845-wal` | 0 | `2026-12-24T10:19:16.3668755Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.pre-migration-20261224T122240Z.db` | 7,753,728 | `2026-12-24T12:22:40.8648705Z` | `45AF28249738B4043BEB63E7CCC133E85AF9FEA5974089220CB23813041AEEC5` | **QUARANTINE CANDIDATE** (Duplicate hash) |
| `mockstra_bank.pre-v20261224-2.backup.db` | 7,753,728 | `2026-12-24T08:08:48.1420230Z` | `45AF28249738B4043BEB63E7CCC133E85AF9FEA5974089220CB23813041AEEC5` | **QUARANTINE CANDIDATE** (Duplicate hash) |
| `mockstra_bank.pre-v20261224-2.backup.db-shm` | 32,768 | `2026-12-24T11:53:18.3330991Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `mockstra_bank.pre-v20261224-2.backup.db-wal` | 0 | `2026-12-24T08:25:10.4656894Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |

#### E. Quarantine Candidates — Historical `backend/instance/backups/` (`24` Files — Untouched, Awaiting Explicit Approval)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Classification |
|---|---:|---|---|---|
| `backups/mockstra_admin_security.pre-owner-setup.db` | 94,208 | `2026-12-24T12:27:48.5692185Z` | `A678514690A70DF053214D57086232F11F6B534A55DEA2649927CD23DC3DFB36` | **QUARANTINE CANDIDATE** (Historical DB2) |
| `backups/mockstra_admin_security.pre-owner-setup.db-shm` | 32,768 | `2026-12-24T14:39:14.7073216Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_admin_security.pre-owner-setup.db-wal` | 0 | `2026-12-24T14:39:14.7073216Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db` | 94,208 | `2026-12-24T17:04:37.1090546Z` | `24E6FE501377FA6B8C0D389062014DA1F328E2709817B52BEA4038220C9BAC5F` | **QUARANTINE CANDIDATE** (Historical DB2) |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db-shm` | 32,768 | `2026-12-24T17:04:37.1203063Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db-wal` | 0 | `2026-12-24T17:04:37.1183071Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db` | 94,208 | `2026-12-24T18:10:07.4002629Z` | `3C949BA681701255700E1ABD8C1F2BF8A61E65883E561222105A8CFB1A327366` | **QUARANTINE CANDIDATE** (Historical DB2) |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db-shm` | 32,768 | `2026-12-24T18:16:26.2859327Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db-wal` | 0 | `2026-12-24T18:10:07.4002629Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db` | 7,753,728 | `2026-12-24T11:38:38.6333795Z` | `45AF28249738B4043BEB63E7CCC133E85AF9FEA5974089220CB23813041AEEC5` | **QUARANTINE CANDIDATE** (Duplicate hash) |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db-shm` | 32,768 | `2026-12-24T13:56:29.0588262Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db-wal` | 0 | `2026-12-24T13:08:02.2312048Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-part21-cutover.backup.db` | 7,753,728 | `2026-12-24T12:22:37.7610088Z` | `9E1749110A5246EEB1BFE063E70F62BFB81A0C139CFE7500F0D3F3145C7E9603` | **QUARANTINE CANDIDATE** (Historical DB1) |
| `backups/mockstra_bank.pre-part21-cutover.backup.db-shm` | 32,768 | `2026-12-24T13:56:28.9017583Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-part21-cutover.backup.db-wal` | 0 | `2026-12-24T12:24:47.7644009Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-owner-setup.db` | 7,753,728 | `2026-12-24T12:22:41.1078263Z` | `9682E3357DB1478B6F194C63834312EDDF7B86DC73828475AC451A0A192E80DB` | **QUARANTINE CANDIDATE** (Historical DB1) |
| `backups/mockstra_bank.pre-owner-setup.db-shm` | 32,768 | `2026-12-24T14:39:14.6448262Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-owner-setup.db-wal` | 0 | `2026-12-24T14:39:14.6448262Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db` | 7,753,728 | `2026-12-24T17:54:09.7460919Z` | `220C427EFB609F4252D0DBA6A28EA559A3685774A48A3F2DA75B1C1BADE8B278` | **QUARANTINE CANDIDATE** (Identical to `verified.db`) |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db-shm` | 32,768 | `2026-12-24T17:54:09.7845065Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db-wal` | 0 | `2026-12-24T17:54:09.7835074Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db` | 7,753,728 | `2026-12-24T17:56:43.3288619Z` | `F5B52825EB33E4D3C66C1E0690C4D71D697E4F5EBF06355AD2F2A8C9FA0911F5` | **QUARANTINE CANDIDATE** (Historical DB1) |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db-shm` | 32,768 | `2026-12-24T17:56:43.3483948Z` | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | **QUARANTINE CANDIDATE** (Sidecar) |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db-wal` | 0 | `2026-12-24T17:56:43.3483948Z` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **QUARANTINE CANDIDATE** (Sidecar) |

---

## 5. Restore Verification & Automated Test Results

### 5.1 Automated Pytest Suites (Executed After Final `sqlite_backup.py` Edit)

1. **`C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe -m pytest backend/tests/test_stabilization.py -v`**
   - Result: **5 passed in 9.00s** (exit code `0`).
   - Verified `test_sqlite_backup_restore_and_pre_migration_safety` (online `backup_sqlite_database`, `verify_sqlite_database`, `restore_sqlite_database`, and SQLite persistence across app restart).
2. **`C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe -m pytest backend/tests/test_stabilization.py backend/tests/test_authoritative_db_consistency.py -v`**
   - Result: **12 passed in 30.38s** (exit code `0`).
   - Verified `test_production_blocks_silent_empty_db_creation_and_preserves_uuid_separation`, `test_registration_signin_restart_forgot_password_same_database_and_full_persistence`, `test_owner_encryption_key_rotation_and_rollback_isolated`, and backup/restore round-trips.

### 5.2 Isolated `TemporaryDirectory` Golden Restore Drill (Verified)

- **Status:** **PASS** (executed directly from `mockstra_bank.golden.db` and `mockstra_admin_security.golden.db` into an isolated `tempfile.TemporaryDirectory`, auto-cleaned with zero live DB side effects).
- **Verified DB1 Restore Output:** `RESTORE DB1 ok=True, integrity='ok', foreignKeyViolations=0, tableCount=36, sizeBytes=7753728, custs=2, txs=7, uuid=f964d144-3d09-49fa-8d78-faa3a43b60f1`
- **Verified DB2 Restore Output:** `RESTORE DB2 ok=True, integrity='ok', foreignKeyViolations=0, tableCount=8, sizeBytes=94208, owns=[('MOWN-B41FEBC53CF16B0E', 'pending_provisioning')], uuid=b7697a11-70e5-4bfc-b49f-84b76f5672e0`

### 5.3 Phase 5 Post-Integration Full Suite, Quarantine Tooling & Final Live SHA-256 Guard

- **Full Backend Pytest (`RUN_LIVE_TAVILY_TEST=1`):** `105 passed in 227.22s (0:03:47)` (including `test_stabilization.py` `6/6` with `test_sqlite_quarantine_dry_run_execute_and_rollback` and `test_authoritative_db_consistency.py` `7/7`).
- **Real `backend/instance/` Read-Only Dry-Run (`sqlite_backup.py quarantine --instance-dir backend/instance`):** Exited `0` with `dryRun=true`, `keepCount=14` (`6` active DB1/DB2 + `-shm`/`-wal` + `2` golden + `6` `.verified.db*`), `candidateCount=37`, and active `db1`/`db2` `ok=true` (`0` live files moved).
- **Live DB2 Cryptographic Read-Only Audit (`verify_db2_encryption`):** `ok=True`, `ownerPresent=True`, `ownerPrincipalId='MOWN-B41FEBC53CF16B0E'`, `status='pending_provisioning'`, `integrity='ok'`, `foreignKeyViolations=0`, `decryptionValidUtf8=True`, `hmacSelfMatch=True`, `adminOtpCount=0`, `customerRecordMatched=True`.
- **Final Live Checksums (Post-All-Edits Unchanged):**
  - `backend/instance/mockstra_bank.db`: `7,753,728` B | `AC18B503D61E7E721B6AB589BB30F597D00A0320D2ECBFD62D9FDA38E721694C` (`integrity=ok`, `fk=0`, `36` user tables)
  - `backend/instance/mockstra_admin_security.db`: `94,208` B | `5544DBB69FEC0794AD3370DF2A22B050684C87C23D7E7EDD9F9D703FB34DA6A9` (`integrity=ok`, `fk=0`, `8` user tables)
  - Total tracked files under `backend/instance/`: `51` (`49` original + `2` `.golden.db` snapshots).

---

## 6. Pending Approval & Next Steps

1. **`SPEC-07` Status (`IMPLEMENTATION COMPLETE` / `VERIFIED` Tooling & Backups):** Golden backups, restore drill, reversible quarantine/rollback CLI (`sqlite_backup.py quarantine` + `restore-quarantine`), DB2 crypto verification, and byte-for-byte live DB preservation are complete and verified. All `37` quarantine candidates remain untouched unless you choose to execute reversible quarantine:
   ```powershell
   C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py quarantine --instance-dir backend/instance --execute
   ```
2. **Instant Rollback Command (If Executed Later):**
   ```powershell
   C:\Users\putth\AppData\Local\Programs\Python\Python314\python.exe backend/scripts/sqlite_backup.py restore-quarantine --manifest backend/instance/_archive_pending_approval/MANIFEST_SHA256.json
   ```
