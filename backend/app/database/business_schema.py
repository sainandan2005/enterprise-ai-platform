"""Structured business schema — the authoritative source of truth (SAD section 30).

Creates departments, employees, projects, revenue and leave-balance tables in
PostgreSQL and exposes a schema description for the Text-to-SQL tool.
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

DDL_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS departments (
        id SERIAL PRIMARY KEY,
        name VARCHAR(120) UNIQUE NOT NULL,
        country VARCHAR(60) NOT NULL,
        budget NUMERIC(14, 2) DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS employees (
        id SERIAL PRIMARY KEY,
        full_name VARCHAR(160) NOT NULL,
        email VARCHAR(160) UNIQUE NOT NULL,
        role VARCHAR(60) NOT NULL,
        department_id INTEGER REFERENCES departments(id),
        manager_id INTEGER REFERENCES employees(id),
        country VARCHAR(60) NOT NULL,
        hired_on DATE NOT NULL DEFAULT CURRENT_DATE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS projects (
        id SERIAL PRIMARY KEY,
        name VARCHAR(160) UNIQUE NOT NULL,
        department_id INTEGER REFERENCES departments(id),
        budget NUMERIC(14, 2) DEFAULT 0,
        status VARCHAR(40) NOT NULL DEFAULT 'active'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS revenue (
        id SERIAL PRIMARY KEY,
        quarter VARCHAR(8) NOT NULL,
        year INTEGER NOT NULL,
        department_id INTEGER REFERENCES departments(id),
        amount NUMERIC(16, 2) NOT NULL,
        UNIQUE (quarter, year, department_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS leave_balances (
        id SERIAL PRIMARY KEY,
        employee_id INTEGER UNIQUE REFERENCES employees(id),
        annual_days INTEGER NOT NULL DEFAULT 20,
        used_days INTEGER NOT NULL DEFAULT 0
    )
    """,
]

SCHEMA_DESCRIPTION = """
Table: departments (id, name, country, budget)
Table: employees (id, full_name, email, role, department_id -> departments.id,
                  manager_id -> employees.id, country, hired_on)
Table: projects (id, name, department_id -> departments.id, budget, status)
Table: revenue (id, quarter like 'Q2', year, department_id -> departments.id, amount)
Table: leave_balances (id, employee_id -> employees.id, annual_days, used_days)
""".strip()


async def create_business_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for statement in DDL_STATEMENTS:
            await conn.execute(text(statement))
