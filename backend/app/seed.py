"""Idempotent data seeder: demo users (FR-002 roles), business tables, the
demo Neo4j graph, and sample enterprise documents. Run via `python -m app.seed`.

Re-running is safe: existing users keep their passwords, the graph is merged
without deleting existing data, and sample documents are only re-indexed when
their content changed or their vectors are missing. Sample-document indexing is
best-effort: when Qdrant or the embedding service is unavailable the seeder
prints a clear skip message and leaves the documents pending for the next run.
"""
import asyncio
import hashlib
import os
import secrets

from sqlalchemy import select, text

from app.config import get_settings
from app.database import async_session_factory, init_db
from app.graph import GraphClient
from app.models.orm import Document, User
from app.security import hash_password

ALL_ROLES = ["Administrator", "HR", "Finance", "Engineering", "Employee"]

DEVELOPMENT_ENV = "development"

DEMO_USERS = [
    # Password is read from SEED_DEFAULT_PASSWORD so demo creds are never hardcoded.
    # Set SEED_DEFAULT_PASSWORD in .env before first run; a per-role suffix is appended
    # (e.g. the admin account uses <base>-admin) so accounts do not share a password.

    ("admin@corp.local", "Alice Chen", "Administrator", "Engineering"),
    ("hr@corp.local", "Erin Walsh", "HR", "HR"),
    ("finance@corp.local", "Carol Diaz", "Finance", "Finance"),
    ("eng@corp.local", "Bob Kumar", "Engineering", "Engineering"),
    ("employee@corp.local", "Dan Smith", "Employee", "HR"),
]

BUSINESS_SEED = [
    "INSERT INTO departments (name, country, budget) VALUES "
    "('Engineering', 'US', 4200000.00), ('Finance', 'US', 900000.00), "
    "('HR', 'UK', 650000.00) ON CONFLICT (name) DO NOTHING",
    "INSERT INTO employees (full_name, email, role, department_id, manager_id, country) VALUES "
    "('Alice Chen', 'admin@corp.local', 'VP Engineering', 1, NULL, 'US'), "
    "('Bob Kumar', 'eng@corp.local', 'Senior Engineer', 1, 1, 'US'), "
    "('Carol Diaz', 'finance@corp.local', 'Finance Lead', 2, NULL, 'US'), "
    "('Dan Smith', 'employee@corp.local', 'HR Specialist', 3, 5, 'UK'), "
    "('Erin Walsh', 'hr@corp.local', 'HR Manager', 3, NULL, 'UK') "
    "ON CONFLICT (email) DO NOTHING",
    "INSERT INTO projects (name, department_id, budget, status) VALUES "
    "('RAG Platform', 1, 850000.00, 'active'), "
    "('Q2 Financial Close', 2, 60000.00, 'completed') ON CONFLICT (name) DO NOTHING",
    "INSERT INTO revenue (quarter, year, department_id, amount) VALUES "
    "('Q1', 2025, 1, 1250000.00), ('Q2', 2025, 1, 1480000.00), "
    "('Q1', 2025, 2, 300000.00), ('Q2', 2025, 2, 340000.00), "
    "('Q2', 2025, 3, 120000.00) ON CONFLICT (quarter, year, department_id) DO NOTHING",
    "INSERT INTO leave_balances (employee_id, annual_days, used_days) VALUES "
    "(1, 25, 6), (2, 20, 11), (3, 20, 4), (4, 20, 9), (5, 25, 2) "
    "ON CONFLICT (employee_id) DO NOTHING",
]

SAMPLE_DOCUMENTS = [
    {
        "id": "seed-hr-handbook",
        "title": "HR Handbook",
        "allowed_roles": ALL_ROLES,
        "security_level": "Internal",
        "department": "HR",
        "source": "hr-handbook.md",
        "body": """# HR Handbook

## Leave Policy

Every full-time employee receives 20 annual leave days per calendar year, accrued
at 1.66 days per month. Employees with the title Manager or above receive 25 days.
Unused days may be carried over, up to a maximum of 5 days, into Q1 of the next year.

Parental leave is 16 weeks fully paid for the primary caregiver and 6 weeks for
the secondary caregiver. Sick leave does not count against the annual balance.

## Remote Work

Employees may work remotely up to two days per week. Fully remote arrangements
require Director approval and a quarterly review. Home-office stipend: $400/year.

## Benefits

Health, dental and vision coverage begin on day one. The company matches 401(k)
contributions up to 4% of base salary. Life insurance is 2x base salary.
""",
    },
    {
        "id": "seed-fin-expenses",
        "title": "Finance Expense Policy",
        "allowed_roles": ["Administrator", "Finance"],
        "security_level": "Confidential",
        "department": "Finance",
        "source": "finance-expense-policy.md",
        "body": """# Finance Expense Policy

## Team Events

Team event expenses are capped at $75 per person per quarter. Amounts above the
cap require VP approval in advance and must be booked under cost center CC-1042.

## Vendor Payments

Standard payment terms on vendor invoices are net 30 days from receipt of a
valid invoice. Early-payment discounts of 2% may be taken when cash flow allows.

## Travel

Domestic flights are economy class. International flights over 6 hours may be
premium economy. Hotels are capped at $220 per night in tier-1 cities and
$160 elsewhere. Meals reimburse up to $65 per day with receipts.
""",
    },
    {
        "id": "seed-eng-standards",
        "title": "Engineering Standards",
        "allowed_roles": ["Administrator", "Engineering"],
        "security_level": "Internal",
        "department": "Engineering",
        "source": "engineering-standards.md",
        "body": """# Engineering Standards

## Code Review

Every pull request requires approval from at least one code owner before merging.
Changes touching authentication, payments, or data deletion require two approvals.
CI must be green: unit tests, integration tests, and lint.

## Environments

We run three environments: development, staging, and production. Deployments to
production happen Tuesday and Thursday via the release train. Hotfixes follow the
incident-change process with post-deploy verification.

## Services

Services must expose /health, emit structured JSON logs with correlation IDs,
and document their public API in OpenAPI. Secrets come from the vault, never code.
""",
    },
    {
        "id": "seed-security-policy",
        "title": "Security Policy",
        "allowed_roles": ALL_ROLES,
        "security_level": "Internal",
        "department": "Engineering",
        "source": "security-policy.md",
        "body": """# Security Policy

## Incident Response

Security incidents must be reported to the security team within 1 hour of
discovery. Severity-1 incidents page the on-call security engineer immediately.
Post-incident reviews are due within 5 business days.

## Access Reviews

Access reviews run quarterly. Managers must recertify every direct report's
access within 10 business days. Privileged access requires re-approval every
6 months.

## Data Classification

Data is classified as Public, Internal, Confidential, or Restricted. Restricted
data may only be stored in approved regions and must be encrypted at rest.
""",
    },
    {
        "id": "seed-travel-policy",
        "title": "Travel Policy",
        "allowed_roles": ALL_ROLES,
        "security_level": "Internal",
        "department": "Finance",
        "source": "travel-policy.md",
        "body": """# Travel Policy

## Booking

Domestic travel should be booked at least 14 days in advance. International
travel requires 30 days advance booking and Director approval. Rail is preferred
for trips under 4 hours.

## Per Diem

The per diem is $80 per day in the US and $110 per day internationally. Receipts
are required for all expenses above $25.

## Loyalty Programs

Personal loyalty points may be kept. Upgrades paid with personal funds are not
reimbursed.
""",
    },
    {
        "id": "seed-support-playbook",
        "title": "Support Playbook",
        "allowed_roles": ALL_ROLES,
        "security_level": "Internal",
        "department": "Engineering",
        "source": "support-playbook.md",
        "body": """# Support Playbook

## Severity Levels

P1 incidents require a first response within 15 minutes and updates every 30
minutes. P2 incidents require a first response within 2 hours. P3 requests are
handled within 2 business days.

## Escalation

If a P1 is not resolved within 4 hours, escalate to the engineering manager and
the incident commander. Customer-facing outages also require a status page post
within 1 hour.

## On-call

On-call rotations run weekly and hand off on Monday at 10:00. Pager fatigue
guidelines cap pages at 2 per on-call shift.
""",
    },
    {
        "id": "seed-data-retention",
        "title": "Data Retention Policy",
        "allowed_roles": ["Administrator", "Finance", "Engineering"],
        "security_level": "Confidential",
        "department": "Engineering",
        "source": "data-retention-policy.md",
        "body": """# Data Retention Policy

## Retention Periods

Application logs are retained for 90 days. Audit logs are retained for 7 years.
Customer records are deleted 30 days after contract termination.

## Deletion Requests

Deletion requests must be completed within 30 days. Backups are purged on a
35-day rotation, so deleted data leaves backups within 65 days.

## Legal Holds

Legal holds suspend all deletion for affected records until the hold is lifted
by the legal team.
""",
    },
    {
        "id": "seed-it-runbook",
        "title": "IT Runbook",
        "allowed_roles": ALL_ROLES,
        "security_level": "Public",
        "department": "Engineering",
        "source": "it-runbook.md",
        "body": """# IT Runbook

## VPN Access

To get VPN access, file a ticket with the IT service desk under category
"Network Access". IT provisions access within one business day after manager
approval. Contractors receive time-boxed access matching their engagement.

## Laptop Replacement

Laptops are replaced on a 3-year cycle. File a ticket for malfunctioning
hardware; loaners are available same-day from the IT desk on floor 4.

## Passwords

Passwords rotate every 90 days. Use the company password manager for all
work credentials. MFA is mandatory on email, VPN, and code repositories.
""",
    },
]


def resolve_seed_password(app_env: str, configured: str | None) -> tuple[str, bool]:
    """Resolve the demo-password base and whether it was generated.

    Returns ``(base, generated)``. A configured value always wins. Without one,
    development gets a random one-time password (printed by ``seed``); every
    other environment refuses to invent credentials.
    """
    base = (configured or "").strip()
    if base:
        return base, False
    if app_env == DEVELOPMENT_ENV:
        return secrets.token_urlsafe(12), True
    raise RuntimeError(
        "SEED_DEFAULT_PASSWORD must be set when APP_ENV is not "
        f"{DEVELOPMENT_ENV!r} (APP_ENV={app_env!r}); refusing to create demo "
        "accounts with a known default password."
    )


def configured_seed_password() -> str | None:
    """Read SEED_DEFAULT_PASSWORD from the environment or the same .env files
    Settings uses, without hardcoding a fallback."""
    env_value = os.environ.get("SEED_DEFAULT_PASSWORD")
    if env_value and env_value.strip():
        return env_value
    try:
        from dotenv import dotenv_values
    except ImportError:  # pragma: no cover - python-dotenv ships with pydantic-settings
        return None
    values: dict[str, str | None] = {}
    for path in (".env", "../.env"):
        try:
            values.update(dotenv_values(path))
        except Exception:  # noqa: BLE001 - a missing/unreadable file is not fatal
            continue
    configured = values.get("SEED_DEFAULT_PASSWORD")
    return configured if configured and configured.strip() else None


async def seed_users(db, base_password: str) -> list[str]:
    """Create missing demo users; never modify an existing account or password."""
    emails = [email for email, _, _, _ in DEMO_USERS]
    existing = await db.execute(select(User.email).where(User.email.in_(emails)))
    existing_emails = set(existing.scalars().all())
    created: list[str] = []
    for email, name, role, department in DEMO_USERS:
        if email in existing_emails:
            continue
        db.add(User(
            email=email,
            full_name=name,
            role=role,
            department=department,
            hashed_password=hash_password(f"{base_password}-{role.lower()}"),
        ))
        created.append(email)
    await db.commit()
    return created


async def seed_business_data(db) -> None:
    """Insert baseline structured business rows (idempotent ON CONFLICT DO NOTHING)."""
    for statement in BUSINESS_SEED:
        await db.execute(text(statement))
    await db.commit()


def _sample_document_bytes(doc: dict) -> bytes:
    return doc["body"].encode("utf-8")


async def seed_documents(db) -> int:
    """Insert metadata stubs for sample documents that do not exist yet.

    Stubs carry the real checksum/size and status ``pending``; actual indexing
    happens in ``ingest_seed_documents``. Existing rows are left untouched.
    """
    inserted = 0
    for doc in SAMPLE_DOCUMENTS:
        existing = await db.execute(select(Document.id).where(Document.id == doc["id"]))
        if existing.scalar_one_or_none() is not None:
            continue
        data = _sample_document_bytes(doc)
        db.add(Document(
            id=doc["id"],
            title=doc["title"],
            source=doc["source"],
            file_type="md",
            checksum=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
            status="pending",
            department=doc["department"],
            security_level=doc["security_level"],
            allowed_roles=doc["allowed_roles"],
        ))
        inserted += 1
    await db.commit()
    return inserted


async def ingest_seed_documents(container, db=None) -> dict[str, int]:
    """Chunk, embed, and index SAMPLE_DOCUMENTS into Qdrant.

    Idempotent: a document is skipped only when its DB checksum matches the
    source body, its status is indexed, and Qdrant actually holds points for
    it. If vectors are missing (fresh Qdrant volume) the document is re-indexed
    in place. Returns counts of ``indexed`` and ``skipped`` documents.
    """
    from app.database import async_session_factory

    indexed = 0
    skipped = 0

    async def _run(session) -> None:
        nonlocal indexed, skipped
        for doc in SAMPLE_DOCUMENTS:
            data = _sample_document_bytes(doc)
            checksum = hashlib.sha256(data).hexdigest()
            existing = await session.execute(select(Document).where(Document.id == doc["id"]))
            record = existing.scalar_one_or_none()
            if record is not None and record.checksum == checksum and record.status == "indexed":
                diag = await container.vector_store.verify_diagnostics(document_id=doc["id"])
                if diag.get("points"):
                    skipped += 1
                    continue
            # Ingest with the STABLE seed id so chunks, Qdrant payloads, and the
            # evaluation dataset all share the same document_id. Existing stub
            # rows are updated in place (never duplicated).
            await container.ingestion.ingest(
                session,
                filename=doc["source"],
                data=data,
                title=doc["title"],
                department=doc["department"],
                security_level=doc["security_level"],
                allowed_roles=doc["allowed_roles"],
                document_id=doc["id"],
            )
            indexed += 1

    if db is not None:
        await _run(db)
    else:
        async with async_session_factory() as session:
            await _run(session)
    return {"indexed": indexed, "skipped": skipped}


async def seed() -> None:
    settings = get_settings()
    base, generated = resolve_seed_password(settings.app_env, configured_seed_password())
    await init_db()

    async with async_session_factory() as db:
        created_users = await seed_users(db, base)
        await seed_business_data(db)
        inserted_docs = await seed_documents(db)

    # Graph seeding is a MERGE; it never deletes existing nodes or relationships.
    graph_seeded = False
    graph = GraphClient()
    try:
        health = await graph.health()
        if health["status"] == "ok":
            await graph.seed()
            graph_seeded = True
        else:
            print(f"[seed] Neo4j unreachable ({health.get('detail')}); skipping graph seed")
    finally:
        await graph.close()

    # Index sample documents when Qdrant and the embedding service are reachable.
    # This is intentionally best-effort so the backend can still boot without AI
    # infrastructure; pending documents are retried on the next seed run.
    indexing: dict[str, int] | None = None
    indexing_error: str | None = None
    try:
        from app.services import Container

        container = Container()
        try:
            await container.startup()
            indexing = await ingest_seed_documents(container)
        finally:
            await container.shutdown()
    except Exception as exc:  # noqa: BLE001 - seed must not block backend startup
        indexing_error = str(exc)
        print(f"[seed] Document indexing skipped: {exc}")

    if created_users:
        print(
            f"[seed] Created {len(created_users)} demo user(s): {', '.join(created_users)}; "
            "passwords are '<SEED_DEFAULT_PASSWORD>-<role-lower>'."
        )
    else:
        print("[seed] Demo users already present; existing passwords were left unchanged.")
    if inserted_docs:
        print(f"[seed] Inserted {inserted_docs} sample document record(s).")
    if graph_seeded:
        print("[seed] Neo4j demo graph merged; existing graph data preserved.")
    if indexing is not None:
        print(
            f"[seed] Sample documents indexed: {indexing['indexed']}, "
            f"already up to date: {indexing['skipped']}."
        )
    elif indexing_error:
        print("[seed] Sample documents are still pending; re-run `python -m app.seed` "
              "once Qdrant and the embedding service are available.")
    if generated:
        if created_users:
            print("[seed] SEED_DEFAULT_PASSWORD was not set; generated a one-time "
                  "development password for the new demo accounts:")
            print(f"       {base}")
            print("       Set SEED_DEFAULT_PASSWORD for stable demo credentials.")
        else:
            print("[seed] SEED_DEFAULT_PASSWORD was not set; existing demo accounts "
                  "were left unchanged.")
    print("Seed complete.")


if __name__ == "__main__":
    asyncio.run(seed())
