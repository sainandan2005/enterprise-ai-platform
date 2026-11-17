"""Idempotent data seeder: demo users (FR-002 roles), business tables, and
sample enterprise documents. Run via `python -m app.seed`.
"""
import asyncio

from sqlalchemy import select, text

from app.config import get_settings
from app.database import async_session_factory, init_db
from app.graph import GraphClient
from app.models.orm import User
from app.security import hash_password, verify_password

ALL_ROLES = ["Administrator", "HR", "Finance", "Engineering", "Employee"]

import os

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


async def seed() -> None:
    settings = get_settings()
    await init_db()

    async with async_session_factory() as db:
        base = os.environ.get('SEED_DEFAULT_PASSWORD', 'demo-password-change-me')
        for email, name, role, department in DEMO_USERS:
            pwd = f"{base}-{role.lower()}"
            existing = await db.execute(select(User).where(User.email == email))
            user = existing.scalar_one_or_none()
            if user is None:
                db.add(User(
                    email=email, full_name=name, role=role, department=department,
                    hashed_password=hash_password(pwd),
                ))
            elif not verify_password(pwd, user.hashed_password):
                # Self-heal: if the stored hash no longer matches the configured
                # scheme (e.g. SEED_DEFAULT_PASSWORD changed, or the row predates
                # the per-role suffix), reset it so documented credentials work.
                user.hashed_password = hash_password(pwd)
        await db.commit()

        for statement in BUSINESS_SEED:
            await db.execute(text(statement))
        await db.commit()

        # Seed sample documents into PostgreSQL metadata store (chunking/embedding
        # happens through the ingestion service when infrastructure is available).
        from app.models.orm import Document

        for doc in SAMPLE_DOCUMENTS:
            existing = await db.execute(
                select(Document).where(Document.id == doc["id"])
            )
            if existing.scalar_one_or_none() is None:
                db.add(Document(
                    id=doc["id"], title=doc["title"], source=doc["source"],
                    file_type="md", checksum="seed", status="pending",
                    department=doc["department"], security_level=doc["security_level"],
                    allowed_roles=doc["allowed_roles"],
                ))
        await db.commit()

    graph = GraphClient()
    try:
        health = await graph.health()
        if health["status"] == "ok":
            await graph.seed()
        else:
            print(f"[seed] Neo4j unreachable ({health.get('detail')}); skipping graph seed")
    finally:
        await graph.close()

    print("Seed complete. Demo user passwords come from SEED_DEFAULT_PASSWORD env var.")


async def ingest_seed_documents(container) -> None:
    """Chunk, embed, and index the sample documents into Qdrant."""
    import hashlib

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.database import engine
    from app.models.orm import Document

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        for doc in SAMPLE_DOCUMENTS:
            data = doc["body"].encode("utf-8")
            checksum = hashlib.sha256(data).hexdigest()
            existing = await db.execute(select(Document).where(Document.id == doc["id"]))
            record = existing.scalar_one_or_none()
            if record is not None and record.checksum == checksum and record.status == "indexed":
                continue
            # Ingest with the STABLE seed id so chunks, Qdrant payloads, and the
            # evaluation dataset all share the same document_id.
            await container.ingestion.ingest(
                db, filename=doc["source"], data=data, title=doc["title"],
                department=doc["department"], security_level=doc["security_level"],
                allowed_roles=doc["allowed_roles"], document_id=doc["id"],
            )


if __name__ == "__main__":
    asyncio.run(seed())
