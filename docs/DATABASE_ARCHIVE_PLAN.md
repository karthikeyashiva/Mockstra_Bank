# Mockstra Bank — Safe Database Archive Plan (`MB-04`)

> [!IMPORTANT]
> **NO WRITES EXECUTED — AWAITING EXPLICIT USER APPROVAL**
> Per `MB-04` safety controls, **zero files** inside `backend/instance/` or `backend/instance/backups/` have been moved, renamed, overwritten, modified, or deleted.
> All inspections, SHA-256 checksums, binary header inspections, and SQLite PRAGMA verifications in this plan were executed strictly **read-only**.
> **No file move or deletion will run until the user gives explicit approval.**

---

## 1. Executive Summary & Critical Safety Findings

- **Inventory Scope:** `49` total files observed across `backend/instance/` (`19` files) and `backend/instance/backups/` (`30` files).
- **Active Authoritative Databases (Configured in `backend/.env`):**
  - **DB1 (Customer Banking):** `backend/instance/mockstra_bank.db` (`7,753,728` bytes, `36` user tables, UUID `f964d144-3d09-49fa-8d78-faa3a43b60f1`)
  - **DB2 (Owner & Admin Security):** `backend/instance/mockstra_admin_security.db` (`94,208` bytes, `8` user tables, UUID `b7697a11-70e5-4bfc-b49f-84b76f5672e0`)
- **Read-Only Tooling Guard (`sqlite_backup.py` Check):**
  - Inspection of [sqlite_backup.py](../backend/scripts/sqlite_backup.py) (`verify_sqlite_database`, line 20) confirmed that it calls `sqlite3.connect(str(path), timeout=10.0)` **without** `?mode=ro` URI mode, which can touch `-shm`/`-wal` sidecars on WAL-mode files.
  - Therefore, all pre-approval verification checks below used Python `open(..., 'rb')` for SHA-256 hashing/header reads and `sqlite3.connect('file:...?mode=ro&immutable=1', uri=True)` (after verifying every `-wal` file is `0` bytes), producing **0 changed files** and **0 added files** across all `49` instance files.
- **Important Golden-Backup Currency Warning:**
  - `backups/mockstra_bank.verified.db` (mtime `2026-12-24T14:40:36.244850Z`, SHA-256 `220c427e...`) and `backups/mockstra_admin_security.verified.db` (mtime `2026-12-24T14:40:36.332160Z`, SHA-256 `2aaab5e7...`) pass all SQLite integrity checks, **but they predate later updates** on live `mockstra_bank.db` (`2026-12-24T17:56:46.205226Z`, SHA-256 `ac18b503...`) and `mockstra_admin_security.db` (`2026-12-24T18:14:16.175072Z`, SHA-256 `5544dbb6...`).
  - **Action Required Before Quarantine:** Phase 1 **must** create fresh golden online backups of the active DBs (`mockstra_bank.golden.db` and `mockstra_admin_security.golden.db`) **before** moving older snapshots into `_archive_pending_approval/`.
- **Zero Code/Config Dependency Confirmed:** Searching `backend/`, `frontend/`, and `backend/.env` confirmed zero application code or `.env` configuration depends on `mockstra-browser-test.db*` or any historical timestamped backup file.

---

## 2. Read-Only SQLite Integrity & Header Verification

Executed on `2026-12-25` using `file:<abs_path>?mode=ro&immutable=1` (with `PRAGMA foreign_keys = ON;`) alongside binary header inspection (`bytes[18:20]`):

| Database File | `quick_check` | `integrity_check` | `foreign_key_check` | Header Journal Mode (`b[18:20]`) | Change Counter (`b[24:28]`) | Tables | `database_instance_uuid` | `schema_version` |
|---|---|---|---|---|---|---|---|---|
| `backend/instance/mockstra_bank.db` | `ok` | `ok` | `0` violations | `wal` (`2, 2`) | `14` | `36` | `f964d144-3d09-49fa-8d78-faa3a43b60f1` | `2026.12.24.3` |
| `backend/instance/mockstra_admin_security.db` | `ok` | `ok` | `0` violations | `wal` (`2, 2`) | `2` | `8` | `b7697a11-70e5-4bfc-b49f-84b76f5672e0` | `2026.12.24.3` |
| `backend/instance/backups/mockstra_bank.verified.db` | `ok` | `ok` | `0` violations | `wal` (`2, 2`) | `1` | `36` | `f964d144-3d09-49fa-8d78-faa3a43b60f1` | `2026.12.24.3` |
| `backend/instance/backups/mockstra_admin_security.verified.db` | `ok` | `ok` | `0` violations | `wal` (`2, 2`) | `1` | `8` | `b7697a11-70e5-4bfc-b49f-84b76f5672e0` | `2026.12.24.3` |

> **Note:** Under `?mode=ro&immutable=1`, `PRAGMA journal_mode;` reports `delete` because SQLite bypasses WAL/SHM handling in immutable mode; binary header bytes `18` and `19` (`2, 2`) verify WAL configuration, and all `-wal` files in `backend/instance/` are `0` bytes (all committed pages reside in the main `.db` files). Post-check SHA-256 verification confirmed `0` changed files and `0` added files across all `49` entries.

---

## 3. Complete File Inventory & SHA-256 Checksums (All 49 Files)

### 3.1 Active Authoritative Databases & Sidecars (`KEEP IN PLACE` — 6 Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Action |
|---|---:|---|---|---|
| `mockstra_bank.db` | 7,753,728 | `2026-12-24T17:56:46.205226Z` | `ac18b503d61e7e721b6ab589bb30f597d00a0320d2ecbfd62d9fda38e721694c` | **KEEP** (Active DB1) |
| `mockstra_bank.db-shm` | 32,768 | `2026-12-25T02:21:12.412719Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | **KEEP** (Active DB1 SHM) |
| `mockstra_bank.db-wal` | 0 | `2026-12-24T18:16:26.254704Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | **KEEP** (Active DB1 WAL) |
| `mockstra_admin_security.db` | 94,208 | `2026-12-24T18:14:16.175072Z` | `5544dbb69fec0794ad3370df2a22b050684c87c23d7e7edd9f9d703fb34da6a9` | **KEEP** (Active DB2) |
| `mockstra_admin_security.db-shm` | 32,768 | `2026-12-25T02:26:51.192943Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | **KEEP** (Active DB2 SHM) |
| `mockstra_admin_security.db-wal` | 0 | `2026-12-24T18:16:26.285933Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | **KEEP** (Active DB2 WAL) |

### 3.2 Existing `.verified.db` Backup Pair (`KEEP` Until Replaced by Fresh Golden Backups — 6 Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Action |
|---|---:|---|---|---|
| `backups/mockstra_bank.verified.db` | 7,753,728 | `2026-12-24T14:40:36.244850Z` | `220c427efb609f4252d0dba6a28ea559a3685774a48a3f2da75b1c1bade8b278` | **KEEP** (pre-17:56 snapshot; refresh via `sqlite_backup.py backup`) |
| `backups/mockstra_bank.verified.db-shm` | 32,768 | `2026-12-24T14:59:27.836027Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | **KEEP** (with `.verified.db` or quarantine after golden refresh) |
| `backups/mockstra_bank.verified.db-wal` | 0 | `2026-12-24T14:59:01.051262Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | **KEEP** (with `.verified.db` or quarantine after golden refresh) |
| `backups/mockstra_admin_security.verified.db` | 94,208 | `2026-12-24T14:40:36.332160Z` | `2aaab5e747800cd9eee4f0563a4a1b1fe56f64bac8a158f4beff595aacda5bb6` | **KEEP** (pre-18:14 snapshot; refresh via `sqlite_backup.py backup`) |
| `backups/mockstra_admin_security.verified.db-shm` | 32,768 | `2026-12-24T14:59:28.035656Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | **KEEP** (with `.verified.db` or quarantine after golden refresh) |
| `backups/mockstra_admin_security.verified.db-wal` | 0 | `2026-12-24T14:59:28.027574Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | **KEEP** (with `.verified.db` or quarantine after golden refresh) |

### 3.3 Quarantine Candidates — Root `backend/instance/` Scratch & Stale Backups (`13` Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Notes / Action |
|---|---:|---|---|---|
| `mockstra-browser-test.db` | 5,181,440 | `2026-12-24T06:11:17.845517Z` | `3fcece2cc8c559eea8a4790982485d2bb1c5446355c27b5e081a7c8e74159561` | Stale scratch test DB -> **QUARANTINE** |
| `mockstra-browser-test.db-shm` | 32,768 | `2026-12-24T13:08:02.297919Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Scratch DB sidecar -> **QUARANTINE** |
| `mockstra-browser-test.db-wal` | 0 | `2026-12-24T10:19:16.192302Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Scratch DB sidecar -> **QUARANTINE** |
| `mockstra_bank.db.backup-20261223-190839` | 7,753,728 | `2026-12-23T13:13:41.492226Z` | `ae8795c7f44d03eae84edbe707ba13ee4ae09089163d6f0a2ef7779214c75f63` | Legacy root backup -> **QUARANTINE** |
| `mockstra_bank.db.backup-20261223-190839-shm` | 32,768 | `2026-12-24T10:19:16.296609Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Legacy backup sidecar -> **QUARANTINE** |
| `mockstra_bank.db.backup-20261223-190839-wal` | 0 | `2026-12-24T10:19:16.295609Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Legacy backup sidecar -> **QUARANTINE** |
| `mockstra_bank.db.pre-browser-20261223-192845` | 7,753,728 | `2026-12-23T13:46:56.600888Z` | `15875d5f2b51ec854755fe5a885413e78f8c3bdf789a1aef2b2cdd576fba8ad7` | Legacy root backup -> **QUARANTINE** |
| `mockstra_bank.db.pre-browser-20261223-192845-shm` | 32,768 | `2026-12-24T10:19:16.367857Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Legacy backup sidecar -> **QUARANTINE** |
| `mockstra_bank.db.pre-browser-20261223-192845-wal` | 0 | `2026-12-24T10:19:16.366875Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Legacy backup sidecar -> **QUARANTINE** |
| `mockstra_bank.pre-migration-20261224T122240Z.db` | 7,753,728 | `2026-12-24T12:22:40.864871Z` | `45af28249738b4043beb63e7ccc133e85af9fea5974089220cb23813041aeec5` | Identical SHA-256 to `pre-v20261224-2` & `pre-cutover` -> **QUARANTINE** |
| `mockstra_bank.pre-v20261224-2.backup.db` | 7,753,728 | `2026-12-24T08:08:48.142023Z` | `45af28249738b4043beb63e7ccc133e85af9fea5974089220cb23813041aeec5` | Duplicate pre-cutover snapshot -> **QUARANTINE** |
| `mockstra_bank.pre-v20261224-2.backup.db-shm` | 32,768 | `2026-12-24T11:53:18.333099Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Duplicate snapshot sidecar -> **QUARANTINE** |
| `mockstra_bank.pre-v20261224-2.backup.db-wal` | 0 | `2026-12-24T08:25:10.465689Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Duplicate snapshot sidecar -> **QUARANTINE** |

### 3.4 Quarantine Candidates — Historical `backend/instance/backups/` Snapshots (`24` Files)

| Relative Path (under `backend/instance/`) | Size (Bytes) | Modified (UTC) | SHA-256 | Notes / Action |
|---|---:|---|---|---|
| `backups/mockstra_admin_security.pre-owner-setup.db` | 94,208 | `2026-12-24T12:27:48.569218Z` | `a678514690a70df053214d57086232f11f6b534a55dea2649927cd23dc3dfb36` | Pre-owner-setup DB2 -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-owner-setup.db-shm` | 32,768 | `2026-12-24T14:39:14.707322Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-owner-setup.db-wal` | 0 | `2026-12-24T14:39:14.707322Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db` | 94,208 | `2026-12-24T17:04:37.109055Z` | `24e6fe501377fa6b8c0d389062014da1f328e2709817b52bea4038220c9bac5f` | Intermediate DB2 snapshot -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db-shm` | 32,768 | `2026-12-24T17:04:37.120306Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db-wal` | 0 | `2026-12-24T17:04:37.118307Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db` | 94,208 | `2026-12-24T18:10:07.400263Z` | `3c949ba681701255700e1abd8c1f2bf8a61e65883e561222105a8cfb1a327366` | Pre-rotation DB2 snapshot -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db-shm` | 32,768 | `2026-12-24T18:16:26.285933Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db-wal` | 0 | `2026-12-24T18:10:07.400263Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db` | 7,753,728 | `2026-12-24T11:38:38.633379Z` | `45af28249738b4043beb63e7ccc133e85af9fea5974089220cb23813041aeec5` | Pre-cutover DB1 (duplicate hash) -> **QUARANTINE** |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db-shm` | 32,768 | `2026-12-24T13:56:29.058826Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-cutover-20261224.backup.db-wal` | 0 | `2026-12-24T13:08:02.231205Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-part21-cutover.backup.db` | 7,753,728 | `2026-12-24T12:22:37.761009Z` | `9e1749110a5246eeb1bfe063e70f62bfb81a0c139cfe7500f0d3f3145c7e9603` | Pre-part21 cutover DB1 -> **QUARANTINE** |
| `backups/mockstra_bank.pre-part21-cutover.backup.db-shm` | 32,768 | `2026-12-24T13:56:28.901758Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-part21-cutover.backup.db-wal` | 0 | `2026-12-24T12:24:47.764401Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-owner-setup.db` | 7,753,728 | `2026-12-24T12:22:41.107826Z` | `9682e3357db1478b6f194c63834312eddf7b86dc73828475ac451a0a192e80db` | Pre-owner-setup DB1 -> **QUARANTINE** |
| `backups/mockstra_bank.pre-owner-setup.db-shm` | 32,768 | `2026-12-24T14:39:14.644826Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-owner-setup.db-wal` | 0 | `2026-12-24T14:39:14.644826Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db` | 7,753,728 | `2026-12-24T17:54:09.746092Z` | `220c427efb609f4252d0dba6a28ea559a3685774a48a3f2da75b1c1bade8b278` | Identical SHA-256 to `mockstra_bank.verified.db` -> **QUARANTINE** |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db-shm` | 32,768 | `2026-12-24T17:54:09.784507Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-name-update-20261224T175409Z.backup.db-wal` | 0 | `2026-12-24T17:54:09.783507Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db` | 7,753,728 | `2026-12-24T17:56:43.328862Z` | `f5b52825eb33e4d3c66c1e0690c4d71d697e4f5ebf06355ad2f2a8c9fa0911f5` | Pre-final-name-update DB1 -> **QUARANTINE** |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db-shm` | 32,768 | `2026-12-24T17:56:43.348395Z` | `fd4c9fda9cd3f9ae7c962b0ddf37232294d55580e1aa165aa06129b8549389eb` | Sidecar -> **QUARANTINE** |
| `backups/mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db-wal` | 0 | `2026-12-24T17:56:43.348395Z` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | Sidecar -> **QUARANTINE** |

---

## 4. Application & Configuration Dependency Verification

Read-only searches across `backend/`, `frontend/` (excluding `node_modules/`, `dist/`, `__pycache__/`, `.pytest_cache/`, `instance/`), and `backend/.env` confirmed:

1. **`backend/.env`:** Configures only `SQLITE_DB_PATH=C:\Users\putth\Desktop\MOCKSTAR_BANK\backend\instance\mockstra_bank.db`, `SQLITE_CUSTOMER_DB_PATH=C:\Users\putth\Desktop\MOCKSTAR_BANK\backend\instance\mockstra_bank.db`, and `SQLITE_ADMIN_DB_PATH=C:\Users\putth\Desktop\MOCKSTAR_BANK\backend\instance\mockstra_admin_security.db`. Contains **0** references to `mockstra-browser-test`, `backups/`, `verified.db`, or any historical backup name.
2. **Backend & Frontend Source Code:** Zero runtime imports, API endpoints, Vite configurations, or SQLite connections reference `mockstra-browser-test.db*` or any of the historical backup files. Only three non-runtime references exist in source/tests:
   - [extensions.py](../backend/app/extensions.py#L73): migration backup filename generator pattern (`{db_file.stem}.pre-migration-{stamp}{db_file.suffix}`).
   - [test_authoritative_db_consistency.py](../backend/tests/test_authoritative_db_consistency.py#L502): explanatory test comment (`# Build legacy DB1 matching mockstra_bank.db's exact pre-cutover schema differences`).
   - [test_browser_e2e_pw.py](../backend/tests/test_browser_e2e_pw.py#L124-L125): sentinel assertion confirming E2E temp DBs never collide with `mockstra_bank.db` or `mockstra_admin_security.db`.
3. **Documentation & Maintenance Tool Mentions:** [DEPLOYMENT.md](./DEPLOYMENT.md), [SECURITY_REMEDIATION.md](./SECURITY_REMEDIATION.md), and [PENDING_SCOPE_PROPOSALS.md](./PENDING_SCOPE_PROPOSALS.md) reference historical filenames descriptively only. [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py) accepts explicit `--db` and `--backup` paths and contains zero hardcoded references to scratch or historical backup files.

> [!NOTE]
> **Post-Key-Rotation Backup Hygiene:** If `OWNER_ENCRYPTION_KEY` is rotated per [SECURITY_REMEDIATION.md](./SECURITY_REMEDIATION.md) using [rotate_owner_encryption_key.py](../backend/scripts/rotate_owner_encryption_key.py), `mockstra_admin_security.db` will receive re-encrypted Owner PII + updated HMACs (changing its SHA-256), and a verified pre-rotation backup (`*.pre-key-rotation-<UTC>.db`) will be created. All pre-rotation DB2 snapshots remain encrypted under the previous key; once post-rotation health is verified, capture a fresh golden DB2 backup under the new key and quarantine/purge snapshots encrypted with the retired key.

---

## 5. Reversible Archive & Cleanup SOP (Execute ONLY After User Approval)

### Phase 1 — Fresh Golden Snapshot + Reversible Quarantine (`_archive_pending_approval/`)

> **Pre-condition:** Stop any running Flask/Waitress process or SQLite browser holding locks on `backend/instance/*.db`.

```powershell
# 1. Verify active DB1 & DB2 and create fresh single-file golden backups first
cd backend
python scripts/sqlite_backup.py verify --db instance/mockstra_bank.db
python scripts/sqlite_backup.py verify --db instance/mockstra_admin_security.db
python scripts/sqlite_backup.py backup --source instance/mockstra_bank.db --dest instance/backups/mockstra_bank.golden.db
python scripts/sqlite_backup.py backup --source instance/mockstra_admin_security.db --dest instance/backups/mockstra_admin_security.golden.db

# 2. Create reversible quarantine directories preserving original subdirectory layout
$ArchiveRoot = "instance/_archive_pending_approval"
New-Item -ItemType Directory -Force -Path "$ArchiveRoot/instance_root", "$ArchiveRoot/backups" | Out-Null

# 3. Record SHA-256 manifest of quarantine candidates BEFORE moving
$RootPatterns = @(
    "mockstra-browser-test.db*",
    "mockstra_bank.db.backup-20261223-190839*",
    "mockstra_bank.db.pre-browser-20261223-192845*",
    "mockstra_bank.pre-migration-20261224T122240Z.db",
    "mockstra_bank.pre-v20261224-2.backup.db*"
)
$BackupPatterns = @(
    "mockstra_admin_security.pre-owner-setup.db*",
    "mockstra_admin_security.pre-pending-fix-20261224T170437Z.backup.db*",
    "mockstra_admin_security.pre-rotation-20261224T181007Z.backup.db*",
    "mockstra_bank.pre-cutover-20261224.backup.db*",
    "mockstra_bank.pre-part21-cutover.backup.db*",
    "mockstra_bank.pre-owner-setup.db*",
    "mockstra_bank.pre-name-update-20261224T175409Z.backup.db*",
    "mockstra_bank.pre-final-name-update-20261224T175643Z.backup.db*"
)

$Manifest = @()
foreach ($pat in $RootPatterns) {
    Get-ChildItem -Path "instance/$pat" -File | ForEach-Object {
        $h = (Get-FileHash -Algorithm SHA256 -Path $_.FullName).Hash.ToLowerInvariant()
        $Manifest += [PSCustomObject]@{ Source = $_.FullName; Dest = (Join-Path (Resolve-Path "$ArchiveRoot/instance_root") $_.Name); Size = $_.Length; Sha256 = $h }
        Move-Item -Path $_.FullName -Destination "$ArchiveRoot/instance_root/"
    }
}
foreach ($pat in $BackupPatterns) {
    Get-ChildItem -Path "instance/backups/$pat" -File | ForEach-Object {
        $h = (Get-FileHash -Algorithm SHA256 -Path $_.FullName).Hash.ToLowerInvariant()
        $Manifest += [PSCustomObject]@{ Source = $_.FullName; Dest = (Join-Path (Resolve-Path "$ArchiveRoot/backups") $_.Name); Size = $_.Length; Sha256 = $h }
        Move-Item -Path $_.FullName -Destination "$ArchiveRoot/backups/"
    }
}
$Manifest | ConvertTo-Json -Depth 3 | Set-Content -Encoding UTF8 "$ArchiveRoot/MANIFEST_SHA256.json"

# 4. Post-quarantine verification on active DBs and backend test suite
python scripts/sqlite_backup.py verify --db instance/mockstra_bank.db
python scripts/sqlite_backup.py verify --db instance/mockstra_admin_security.db
python -m pytest -v
```

### Phase 2 — Permanent Purge (Requires Separate Second User Approval)

Only after confirming the live app boots cleanly, user/admin login works, and `pytest` passes:
- Keep `instance/mockstra_bank.db`, `instance/mockstra_admin_security.db`, and the fresh golden backup pair (`instance/backups/mockstra_bank.golden.db` & `instance/backups/mockstra_admin_security.golden.db`, plus `.verified.db` if retained).
- Permanently remove `instance/_archive_pending_approval/` only after explicit user sign-off:

```powershell
# Execute ONLY after second explicit approval
Remove-Item -Recurse -Force "backend/instance/_archive_pending_approval"
```

---

## 6. Two-Phase Rollback Plan

1. **Instant Phase-1 Quarantine Rollback (Zero Data Risk):**
   Because Phase 1 only moves non-active files to `backend/instance/_archive_pending_approval/` and records `MANIFEST_SHA256.json`, every archived file can be restored to its exact original path and verified by SHA-256:

```powershell
cd backend
$Manifest = Get-Content -Raw "instance/_archive_pending_approval/MANIFEST_SHA256.json" | ConvertFrom-Json
foreach ($entry in $Manifest) {
    if (Test-Path $entry.Dest) {
        Move-Item -Path $entry.Dest -Destination $entry.Source -Force
    }
}
```

2. **Active Database Recovery (If Live DB1 or DB2 Ever Needs Restoration):**
   Stop Waitress/Flask, restore from the Phase-1 golden backups (or `*.verified.db` if intentional pre-17:56/18:14 rollback is desired) via `sqlite_backup.py restore` (which saves a `*.pre-restore-<UTC>.db` safety backup automatically):

```powershell
cd backend
python scripts/sqlite_backup.py restore --backup instance/backups/mockstra_bank.golden.db --target instance/mockstra_bank.db
python scripts/sqlite_backup.py restore --backup instance/backups/mockstra_admin_security.golden.db --target instance/mockstra_admin_security.db
```

---

## 7. Approval Gate

- **Current Status:** **PENDING USER APPROVAL** — zero files inside `backend/instance/` or `backend/instance/backups/` have been moved, edited, or deleted.
- **Next Step:** Review this inventory and confirm approval before executing Phase 1 quarantine (`_archive_pending_approval/`).
