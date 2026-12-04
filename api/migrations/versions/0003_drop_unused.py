"""Drop the tables and columns of the removed starter modules (RAG-1.1, ADR-107).

Revision ID: 0003_drop_unused
Revises: 0002_seed_history

Drops `NotificationRecipient`, `Notification` and `DeletedHistory`, and the sign-in code and password-reset columns of
`AccountIdentity` with the unique index on the reset-token hash. Nothing reads or writes them any more.

Frozen like `0001_init`: it names the tables and columns itself and imports nothing from `app`.

Rollback: `alembic downgrade 0002_seed_history` creates the tables, columns and index again, empty. The rows and values that
the upgrade dropped are gone for good, so dump a database that holds data before upgrading it. The recreated columns sit at
the end of `AccountIdentity`, not in their first position.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_drop_unused"
down_revision: str | None = "0002_seed_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `timestamp(3) without time zone`, as in 0001_init.
TIMESTAMP_3 = postgresql.TIMESTAMP(precision=3)

IDENTITY_COLUMNS = (
    ("otpHash", sa.Text()),
    ("otpSalt", sa.Text()),
    ("otpExpiresAt", TIMESTAMP_3),
    ("resetTokenExpiresAt", TIMESTAMP_3),
    ("resetTokenHash", sa.Text()),
)


def upgrade() -> None:
    # The table with the foreign keys goes first.
    op.drop_table("NotificationRecipient")
    op.drop_table("Notification")
    op.drop_table("DeletedHistory")
    op.drop_index("AccountIdentity_resetTokenHash_key", table_name="AccountIdentity")
    for name, _ in IDENTITY_COLUMNS:
        op.drop_column("AccountIdentity", name)


def downgrade() -> None:
    for name, type_ in IDENTITY_COLUMNS:
        op.add_column("AccountIdentity", sa.Column(name, type_, nullable=True))
    op.create_index(
        "AccountIdentity_resetTokenHash_key",
        "AccountIdentity",
        ["resetTokenHash"],
        unique=True,
    )

    op.create_table(
        "Notification",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "createdAt",
            TIMESTAMP_3,
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("updatedAt", TIMESTAMP_3, nullable=True),
        sa.Column(
            "deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="Notification_pkey"),
    )
    op.create_table(
        "NotificationRecipient",
        sa.Column("notificationId", sa.Text(), nullable=False),
        sa.Column("accountId", sa.Text(), nullable=False),
        sa.Column(
            "deleted", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.PrimaryKeyConstraint(
            "notificationId", "accountId", name="NotificationRecipient_pkey"
        ),
        sa.ForeignKeyConstraint(
            ["notificationId"],
            ["Notification.id"],
            name="NotificationRecipient_notificationId_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["accountId"],
            ["Account.id"],
            name="NotificationRecipient_accountId_fkey",
            ondelete="RESTRICT",
            onupdate="CASCADE",
        ),
    )
    op.create_table(
        "DeletedHistory",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("relationId", sa.Text(), nullable=False),
        sa.Column("deletedAt", sa.Boolean(), nullable=False),
        sa.Column("deletedBy", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="DeletedHistory_pkey"),
    )
    op.create_index("DeletedHistory_relationId_idx", "DeletedHistory", ["relationId"])
