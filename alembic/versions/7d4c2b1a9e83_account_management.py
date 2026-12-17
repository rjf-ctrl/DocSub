"""account management and hospital identity

Revision ID: 7d4c2b1a9e83
Revises: 39896fd15fca
Create Date: 2026-12-17
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7d4c2b1a9e83"
down_revision: str | Sequence[str] | None = "39896fd15fca"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("PRAGMA foreign_keys=OFF"))
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "must_change_password",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    table_names = sa.inspect(bind).get_table_names()
    if "hospitals" not in table_names:
        op.create_table(
            "desk_settings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("hospital_id", sa.String(length=36), nullable=False),
            sa.Column("hospital_name", sa.String(length=200), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("id = 1", name="ck_desk_settings_single_row"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("hospital_id", name="uq_desk_settings_hospital_id"),
        )

    if "hospitals" in table_names:
        op.create_table(
            "doctor_state",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("selected_hospital_id", sa.String(length=64), nullable=True),
            sa.CheckConstraint("id = 1", name="ck_doctor_state_single_row"),
            sa.ForeignKeyConstraint(
                ["selected_hospital_id"],
                ["hospitals.id"],
                name="fk_doctor_state_selected_hospital",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id"),
        )

    user_count = bind.scalar(sa.text("SELECT COUNT(*) FROM users"))
    if user_count and "hospitals" not in table_names:
        bind.execute(
            sa.text(
                """
                INSERT INTO desk_settings
                    (id, hospital_id, hospital_name, created_at)
                VALUES (:id, :hospital_id, :hospital_name, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": 1,
                "hospital_id": os.environ.get("DOCSUB_HOSPITAL_ID", "dev-hospital"),
                "hospital_name": os.environ.get("DOCSUB_HOSPITAL_NAME", "Dev Hospital"),
            },
        )
    bind.execute(sa.text("PRAGMA foreign_keys=ON"))


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("PRAGMA foreign_keys=OFF"))
    table_names = sa.inspect(bind).get_table_names()
    if "doctor_state" in table_names:
        op.drop_table("doctor_state")
    if "desk_settings" in table_names:
        op.drop_table("desk_settings")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("must_change_password")
    bind.execute(sa.text("PRAGMA foreign_keys=ON"))
