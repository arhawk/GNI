"""Monthly judgment ledger for deterministic follow-up verification.

Revision ID: 20261129_0011
Revises: 20261126_0010
Create Date: 2026-11-29
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision: str = "20261129_0011"
down_revision: Union[str, None] = "20261126_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("report_judgment_ledger"):
        op.create_table(
            "report_judgment_ledger",
            sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
            sa.Column("report_type", sa.String(16), nullable=False),
            sa.Column("period", sa.String(64), nullable=False),
            sa.Column("judgment_id", sa.String(64), nullable=False),
            sa.Column("claim", sa.Text(), nullable=False),
            sa.Column("information_type", sa.String(32), nullable=False, server_default="forecast"),
            sa.Column("signal_state", sa.String(32), nullable=True),
            sa.Column("expected_window", sa.String(128), nullable=True),
            sa.Column("subject_kind", sa.String(16), nullable=True),
            sa.Column("subject_id", sa.String(128), nullable=True),
            sa.Column("expected_direction", sa.String(16), nullable=True),
            sa.Column("baseline_value", sa.Integer(), nullable=True),
            sa.Column("baseline_prev", sa.Integer(), nullable=True),
            sa.Column("issued_period_end", sa.String(10), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("verified_period", sa.String(64), nullable=True),
            sa.Column("verdict_note", sa.Text(), nullable=True),
            sa.Column("error_reason", sa.Text(), nullable=True),
            sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint("report_type", "period", "judgment_id", name="uq_report_judgment_ledger"),
        )
        op.create_index("ix_report_judgment_ledger_period", "report_judgment_ledger", ["report_type", "period"])
        op.create_index("ix_report_judgment_ledger_due", "report_judgment_ledger", ["report_type", "status", "issued_period_end"])


def downgrade() -> None:
    if _has_table("report_judgment_ledger"):
        op.drop_index("ix_report_judgment_ledger_due", table_name="report_judgment_ledger")
        op.drop_index("ix_report_judgment_ledger_period", table_name="report_judgment_ledger")
        op.drop_table("report_judgment_ledger")
