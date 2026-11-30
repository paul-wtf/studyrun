"""course fit

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("subjects", sa.Column("expected_booklets", sa.Integer(), nullable=True))
    op.add_column("preferences", sa.Column("course_end", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("preferences", "course_end")
    op.drop_column("subjects", "expected_booklets")
