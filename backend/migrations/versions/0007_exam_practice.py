"""exam blueprints, exam tasks, answers and practice exams

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, length=32)


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "exam_blueprints",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("exam_pdf", sa.LargeBinary(), nullable=False),
        sa.Column("guide_pdf", sa.LargeBinary(), nullable=True),
        sa.Column("status", _enum("blueprintstatus", "pending", "ready", "failed"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("waiting_reason", sa.Text(), nullable=True),
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("total_points", sa.Numeric(6, 1), nullable=True),
        sa.Column("estimated_criteria", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "tasks", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        _created_at(),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("practice_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exam_blueprints_subject_id", "exam_blueprints", ["subject_id"])
    op.create_index(
        "uq_exam_blueprints_current_subject",
        "exam_blueprints",
        ["subject_id"],
        unique=True,
        postgresql_where=sa.text("replaced_at IS NULL"),
    )

    op.create_table(
        "exam_tasks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("blueprint_id", sa.Integer(), nullable=False),
        sa.Column("task_key", sa.String(length=64), nullable=False),
        sa.Column("alternative", sa.String(length=64), nullable=False),
        sa.Column("source", _enum("examtasksource", "sample", "generated"), nullable=False),
        sa.Column(
            "status", _enum("examtaskstatus", "ready", "generating", "failed"), nullable=False
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("waiting_reason", sa.Text(), nullable=True),
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("handed_out_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.ForeignKeyConstraint(["blueprint_id"], ["exam_blueprints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_exam_tasks_blueprint_task", "exam_tasks", ["blueprint_id", "task_key", "alternative"]
    )

    op.create_table(
        "practice_exams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("blueprint_id", sa.Integer(), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("entries", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("pass_mark", sa.Integer(), nullable=False),
        sa.Column("points", sa.Numeric(6, 1), nullable=True),
        sa.Column("max_points", sa.Numeric(6, 1), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["blueprint_id"], ["exam_blueprints.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_practice_exams_subject_id", "practice_exams", ["subject_id"])
    op.create_index("ix_practice_exams_blueprint_id", "practice_exams", ["blueprint_id"])
    op.create_index(
        "uq_practice_exams_open_subject",
        "practice_exams",
        ["subject_id"],
        unique=True,
        postgresql_where=sa.text("finished_at IS NULL"),
    )

    op.create_table(
        "exam_answers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("practice_exam_id", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("lines", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "status",
            _enum("examanswerstatus", "submitted", "grading", "graded", "failed"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("waiting_reason", sa.Text(), nullable=True),
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        _created_at(),
        sa.Column("graded_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["task_id"], ["exam_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["practice_exam_id"], ["practice_exams.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exam_answers_task_id", "exam_answers", ["task_id"])
    op.create_index("ix_exam_answers_practice_exam_id", "exam_answers", ["practice_exam_id"])

    op.create_table(
        "exam_answer_images",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("answer_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("mime", sa.String(length=32), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["answer_id"], ["exam_answers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("answer_id", "position", name="uq_exam_answer_images_answer_position"),
    )


def downgrade() -> None:
    op.execute("UPDATE api_calls SET feature = 'grade' WHERE feature = 'exam'")
    op.execute("UPDATE api_calls SET feature = 'generate' WHERE feature = 'exam_build'")
    op.drop_table("exam_answer_images")
    op.drop_index("ix_exam_answers_practice_exam_id", table_name="exam_answers")
    op.drop_index("ix_exam_answers_task_id", table_name="exam_answers")
    op.drop_table("exam_answers")
    op.drop_index("uq_practice_exams_open_subject", table_name="practice_exams")
    op.drop_index("ix_practice_exams_blueprint_id", table_name="practice_exams")
    op.drop_index("ix_practice_exams_subject_id", table_name="practice_exams")
    op.drop_table("practice_exams")
    op.drop_index("ix_exam_tasks_blueprint_task", table_name="exam_tasks")
    op.drop_table("exam_tasks")
    op.drop_index("uq_exam_blueprints_current_subject", table_name="exam_blueprints")
    op.drop_index("ix_exam_blueprints_subject_id", table_name="exam_blueprints")
    op.drop_table("exam_blueprints")
