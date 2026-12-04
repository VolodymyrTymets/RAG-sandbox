"""Initial schema: the `vector` extension and the tables of the current models.

Revision ID: 0001_init
Revises: (none)

RAG-1.3 squashed the earlier `0001_init`, `0002_seed_history` and `0003_drop_unused` into this one when pgvector
replaced PostGIS (ADR-109). Columns keep the physical order the old head had. A database stamped with an old head
cannot upgrade; recreate it (docs/RUNBOOK.md, "Resetting the database").

This file is frozen: it names every table and column itself and imports nothing from `app`, so a later change
to a model cannot change what this revision builds. Any schema change is a new revision.

Rollback: `alembic downgrade base` drops the seven tables (their indexes and foreign keys go with them) and the
`AccountRoleType` and `FileType` enum types. It leaves the `vector` extension installed, because other objects
in the database may depend on it. The rows in the dropped tables are gone for good, so dump a database that
holds data before downgrading it.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_init"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `timestamp(3) without time zone`, as Prisma's DateTime is created.
TIMESTAMP_3 = postgresql.TIMESTAMP(precision=3)

# The types are created and dropped by the SQL below, so the columns must not try to.
account_role_type = postgresql.ENUM(
    "CUSTOMER", "ADMIN", name="AccountRoleType", create_type=False
)


def id_column() -> sa.Column[str]:
    return sa.Column("id", sa.Text(), nullable=False)


def deleted_column() -> sa.Column[bool]:
    return sa.Column(
        "deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False
    )


def created_at_column() -> sa.Column[datetime]:
    return sa.Column(
        "createdAt",
        TIMESTAMP_3,
        server_default=sa.text("CURRENT_TIMESTAMP"),
        nullable=False,
    )


def updated_at_column() -> sa.Column[datetime]:
    return sa.Column("updatedAt", TIMESTAMP_3, nullable=True)


def foreign_key(
    table: str, column: str, target: str, *, on_delete: str
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=f"{table}_{column}_fkey",
        ondelete=on_delete,
        onupdate="CASCADE",
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE TYPE \"AccountRoleType\" AS ENUM ('CUSTOMER', 'ADMIN')")
    op.execute("CREATE TYPE \"FileType\" AS ENUM ('IMG', 'VIDEO')")

    op.create_table(
        "AccountRole",
        id_column(),
        sa.Column("type", account_role_type, nullable=False),
        deleted_column(),
        sa.PrimaryKeyConstraint("id", name="AccountRole_pkey"),
    )
    op.create_index("AccountRole_type_key", "AccountRole", ["type"], unique=True)
    op.create_index("AccountRole_type_deleted_idx", "AccountRole", ["type", "deleted"])

    op.create_table(
        "Account",
        id_column(),
        created_at_column(),
        updated_at_column(),
        deleted_column(),
        sa.Column("lastLoginAt", TIMESTAMP_3, nullable=False),
        sa.Column("lastAccountRoleId", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="Account_pkey"),
        foreign_key(
            "Account", "lastAccountRoleId", "AccountRole", on_delete="SET NULL"
        ),
    )
    op.create_index("Account_createdAt_idx", "Account", [sa.text('"createdAt" DESC')])

    op.create_table(
        "AccountOnRole",
        sa.Column("roleId", sa.Text(), nullable=False),
        sa.Column("accountId", sa.Text(), nullable=False),
        deleted_column(),
        sa.PrimaryKeyConstraint("roleId", "accountId", name="AccountOnRole_pkey"),
        foreign_key("AccountOnRole", "roleId", "AccountRole", on_delete="RESTRICT"),
        foreign_key("AccountOnRole", "accountId", "Account", on_delete="RESTRICT"),
    )
    op.create_index("AccountOnRole_deleted_idx", "AccountOnRole", ["deleted"])

    op.create_table(
        "AccountIdentity",
        id_column(),
        sa.Column("accountId", sa.Text(), nullable=False),
        sa.Column("hash", sa.Text(), nullable=True),
        sa.Column("salt", sa.Text(), nullable=True),
        # sha256 of the refresh token, never the token (rule P5).
        sa.Column("refreshToken", sa.Text(), nullable=True),
        deleted_column(),
        sa.PrimaryKeyConstraint("id", name="AccountIdentity_pkey"),
        foreign_key("AccountIdentity", "accountId", "Account", on_delete="RESTRICT"),
    )
    op.create_index(
        "AccountIdentity_accountId_key", "AccountIdentity", ["accountId"], unique=True
    )
    op.create_index("AccountIdentity_deleted_idx", "AccountIdentity", ["deleted"])

    op.create_table(
        "File",
        id_column(),
        created_at_column(),
        updated_at_column(),
        deleted_column(),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("mimeType", sa.Text(), nullable=True),
        sa.Column("size", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("createdById", sa.Text(), nullable=False),
        # The bytes live in Postgres (ADR-0009).
        sa.Column("content", sa.LargeBinary(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="File_pkey"),
        foreign_key("File", "createdById", "Account", on_delete="RESTRICT"),
    )
    op.create_index(
        "File_createdAt_mimeType_idx",
        "File",
        [sa.text('"createdAt" DESC'), "mimeType"],
    )

    op.create_table(
        "AccountProfile",
        id_column(),
        sa.Column("accountId", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("phoneNumber", sa.Text(), nullable=True),
        sa.Column(
            "isPhoneVerified",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("firstName", sa.Text(), nullable=True),
        sa.Column("lastName", sa.Text(), nullable=True),
        sa.Column("middleName", sa.Text(), nullable=True),
        # The Node column is spelled "dataOfBirth"; the name stays for schema parity (ADR-0004).
        sa.Column("dataOfBirth", sa.Text(), nullable=True),
        deleted_column(),
        sa.Column("avatarId", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="AccountProfile_pkey"),
        foreign_key("AccountProfile", "accountId", "Account", on_delete="RESTRICT"),
        foreign_key("AccountProfile", "avatarId", "File", on_delete="SET NULL"),
    )
    op.create_index(
        "AccountProfile_accountId_key", "AccountProfile", ["accountId"], unique=True
    )
    op.create_index(
        "AccountProfile_email_key", "AccountProfile", ["email"], unique=True
    )
    op.create_index("AccountProfile_deleted_idx", "AccountProfile", ["deleted"])

    op.create_table(
        "SeedHistory",
        id_column(),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "successful", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("result", sa.Text(), nullable=True),
        created_at_column(),
        sa.PrimaryKeyConstraint("id", name="SeedHistory_pkey"),
    )
    op.create_index("SeedHistory_name_key", "SeedHistory", ["name"], unique=True)


def downgrade() -> None:
    # Reverse order of creation; a table's indexes and foreign keys go with it.
    for table in (
        "SeedHistory",
        "AccountProfile",
        "File",
        "AccountIdentity",
        "AccountOnRole",
        "Account",
        "AccountRole",
    ):
        op.drop_table(table)

    op.execute('DROP TYPE "FileType"')
    op.execute('DROP TYPE "AccountRoleType"')
    # The vector extension is left in place (see the module docstring).
