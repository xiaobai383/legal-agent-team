# Milestone 3 Secure Document Processing & Redaction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use test-driven-development and execute each task with RED, GREEN, and REFACTOR evidence.

**Goal:** Deliver the complete "upload → parse → OCR → detect → confirm → encrypted-save" loop for legal source documents, tenant/user-isolated and reversible, WITHOUT wiring any agent. The processing core (envelope encryption, Chinese-PII checksum detection, stable placeholder redaction, DB state machine, RLS, cascade delete) is real; OCR, NLP, and MinIO stay behind default-off Feature Flags with Mock defaults so the whole loop runs and tests locally.

**Architecture:** A synchronous DB state machine (`uploaded → parsing → detecting → awaiting_confirmation → confirmed → failed`) drives each document through provider-abstracted stages. Bytes are encrypted client-of-storage side with envelope encryption (master KEK → per-document AES-256-GCM DEK) and persisted through an object-store abstraction (Filesystem default, MinIO optional). Extraction is real for PDF (PyMuPDF), DOCX (python-docx), and plain text; scanned/image input falls back to a Mock OCR provider. Detection is rules + checksum validators (身份证 GB11643, 银行卡 Luhn, 统一社会信用代码 GB32100), with NLP off by default; amounts and dates are intentionally NOT redacted. Redaction produces stable, reversible placeholders. All persistence goes through the existing `database_transaction` GUC context and forced RLS; the document owner may preview original text.

**Tech Stack:** Python 3.12, `cryptography` (AES-256-GCM), PyMuPDF, python-docx, SQLAlchemy 2, Alembic, psycopg 3, FastAPI, pytest, Docker Compose (PostgreSQL 16 for integration; optional MinIO profile). Test venv is built WITHOUT agno.

---

### Task 1: Dependencies, settings, and Feature-Flag contracts

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/app/config.py`
- Create: `backend/tests/test_document_config_contract.py`

- [ ] Write failing tests asserting new production deps (`cryptography`, `PyMuPDF`, `python-docx`) are declared with bounded versions, agno stays dev-only, and `Settings` exposes: `document_master_kek` (SecretStr), `document_storage_backend` (`filesystem`|`minio`, default `filesystem`), `document_storage_root`, MinIO fields, `document_ocr_provider` (default `mock`), `document_nlp_enabled` (default `False`), and size/mime limits.
- [ ] Run `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_document_config_contract.py -q` and record the expected missing-field/dependency failure.
- [ ] Add the settings and bounded dependency declarations; keep secrets defaulted only for development.
- [ ] Rerun the contract test to GREEN.

### Task 2: Envelope encryption core

**Files:**
- Create: `backend/app/documents/__init__.py`
- Create: `backend/app/documents/crypto.py`
- Create: `backend/tests/test_document_crypto.py`

- [ ] Write failing unit tests (no DB): a fresh random DEK per document, AES-256-GCM encrypt/decrypt round-trips arbitrary bytes, the DEK is wrapped by the master KEK and unwrappable, tampering with ciphertext/nonce/tag raises, and two encryptions of identical plaintext differ (unique nonces).
- [ ] Run the focused test and record the expected missing-module failure.
- [ ] Implement `generate_dek()`, `wrap_dek()/unwrap_dek()` (KEK), and `encrypt(plaintext, dek)/decrypt(payload, dek)` returning/consuming a self-describing payload (version, nonce, ciphertext, tag). No plaintext key material persisted.
- [ ] Rerun to GREEN; refactor only while green.

### Task 3: Object storage abstraction

**Files:**
- Create: `backend/app/documents/storage.py`
- Create: `backend/tests/test_document_storage.py`

- [ ] Write failing tests: a `FilesystemObjectStore` writes/reads/deletes opaque blobs under a tenant-scoped key prefix, refuses path traversal in keys, and a `get_object_store(settings)` factory returns filesystem by default and MinIO only when configured. MinIO client construction is import-guarded and skipped when the extra is absent.
- [ ] Run and record the expected missing-module failure.
- [ ] Implement the `ObjectStore` protocol, `FilesystemObjectStore` (default), and a lazily-imported `MinioObjectStore`; keys are `{tenant_id}/{document_id}/{artifact}`.
- [ ] Rerun to GREEN.

### Task 4: Extractors and OCR provider

**Files:**
- Create: `backend/app/documents/extraction.py`
- Create: `backend/tests/test_document_extraction.py`
- Create: `backend/tests/fixtures/` sample pdf/docx/txt

- [ ] Write failing tests: PDF text via PyMuPDF, DOCX via python-docx, plain text passthrough, per-page output with page indexes, mime/extension dispatch, and a `MockOcrProvider` returning deterministic text for image/scanned input. Real extractors run locally; OCR is the default provider.
- [ ] Run and record the expected missing-module failure.
- [ ] Implement an `Extractor` dispatch returning ordered `(page_index, text)`, real PDF/DOCX/text extractors, and a flag-selected OCR provider defaulting to Mock.
- [ ] Rerun to GREEN.

### Task 5: PII detection, validators, and redaction

**Files:**
- Create: `backend/app/documents/validators.py`
- Create: `backend/app/documents/detection.py`
- Create: `backend/app/documents/redaction.py`
- Create: `backend/tests/test_document_validators.py`
- Create: `backend/tests/test_document_detection.py`
- Create: `backend/tests/test_document_redaction.py`

- [ ] Write failing unit tests for checksum validators (身份证 GB11643 mod-11-2, 银行卡 Luhn, 统一社会信用代码 GB32100), rejecting near-miss invalid values; detection over text yielding typed spans (id/bankcard/uscc/phone/email) with offsets and confirming amounts/dates are NOT flagged; and redaction producing stable placeholders (same value → same token within a document) that are reversible for the owner.
- [ ] Run each focused test and record the expected missing-module failure.
- [ ] Implement the validators, a rules+validator detector (NLP path present but off by default), and a redaction engine emitting placeholders like `【身份证_1】` with a value↔token map.
- [ ] Rerun to GREEN; refactor only while green.

### Task 6: Models, migration 0003, RLS, and grants

**Files:**
- Modify: `backend/app/db/models.py`
- Create: `backend/migrations/versions/0003_document_processing.py`
- Create: `backend/tests/test_document_migration_integration.py`

- [ ] Add real-PostgreSQL tests for `upgrade head`/`downgrade base`, four new tables (`documents`, `document_pages`, `document_redactions`, `document_placeholders`), composite `(tenant_id, id)` ownership FKs, forced RLS enable/force state and tenant/user policy predicates, `legal_app` least-privilege grants, and cascade delete removing all child rows.
- [ ] Run against the test PostgreSQL and record the expected missing-table failure.
- [ ] Implement typed UUID/timestamptz models (mirroring `_UUIDTimestampModel`), the reversible migration replicating the 0001/0002 RLS+grant pattern, a `status` state column, and encrypted-blob storage-key columns (never plaintext).
- [ ] Rerun migration/RLS tests to GREEN.

### Task 7: Service state machine, pipeline, and document API

**Files:**
- Create: `backend/app/documents/service.py`
- Create: `backend/app/documents/pipeline.py`
- Create: `backend/app/documents/router.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_document_contract.py`
- Create: `backend/tests/test_document_api_integration.py`

- [ ] Write a no-DB contract test asserting `openapi()["paths"]` contains the document routes with correct security (read = AccessCookie; write = AccessCookie + CsrfCookie + CsrfHeader), plus failing PostgreSQL integration tests for the full loop: upload → synchronous parse/detect → `awaiting_confirmation` with detected spans, owner original-text preview, confirm → encrypted persist → `confirmed`, cross-tenant/user access denied (404), and delete cascading storage + rows.
- [ ] Run both and record the expected missing-route / missing-behavior failures.
- [ ] Implement `DocumentService` (through `database_transaction`, `_get_owned` with lock, `_audit`), the synchronous `pipeline` advancing the state machine with `failed` on error, the router (prefix `/api/v1/documents`, `require_identity` / `require_csrf_identity`, `DocumentNotFoundError`→404, `ValueError`→422), and OpenAPI security wiring in `main.py`.
- [ ] Rerun contract + integration tests to GREEN.

### Task 8: Minimal frontend, compose, docs, and verification

**Files:**
- Create: `frontend/src/api/documents.ts`
- Modify: `frontend/src/views/WorkspaceView.vue` (or nearest equivalent)
- Modify: `docker-compose.yml` (optional MinIO profile), `.env.example`
- Create: `docs/milestones/03-secure-documents.md`

- [ ] Add a minimal but working document panel: upload, poll/refresh status, review detected spans, preview original (owner), confirm, and delete — using the CSRF flow already used by sessions.
- [ ] Add an optional (profile-gated) MinIO service and secret-free env examples; document the master-KEK requirement.
- [ ] Write `03-secure-documents.md` (scope, schema, state machine, Feature Flags, security gates, rollback via `downgrade`).
- [ ] Run the full non-DB unit layer in `.venv`, the PostgreSQL integration layer via `scripts/test-db.ps1`, frontend build, and inspect `git diff` for secrets or unredacted content; commit focused changes with RED/GREEN evidence.
