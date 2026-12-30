"""Add event_id to click_events for idempotent stream processing

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("click_events", sa.Column("event_id", sa.String(length=64), nullable=True))
    op.execute("UPDATE click_events SET event_id = 'legacy-' || id WHERE event_id IS NULL")
    op.alter_column("click_events", "event_id", nullable=False)
    op.create_index("ix_click_events_event_id", "click_events", ["event_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_click_events_event_id", table_name="click_events")
    op.drop_column("click_events", "event_id")
