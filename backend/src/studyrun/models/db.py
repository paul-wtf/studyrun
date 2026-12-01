from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ChapterStatus(enum.StrEnum):
    pending = "pending"
    generating = "generating"
    verifying = "verifying"
    ready = "ready"
    failed = "failed"
    skipped = "skipped"


class ItemKind(enum.StrEnum):
    mc = "mc"
    true_false = "true_false"
    cloze = "cloze"
    free = "free"


class ItemStatus(enum.StrEnum):
    active = "active"
    flagged = "flagged"
    deleted = "deleted"


class FlagReason(enum.StrEnum):
    wrong = "wrong"
    not_in_course = "not_in_course"
    unclear = "unclear"


class AttemptStatus(enum.StrEnum):
    planned = "planned"
    registered = "registered"
    passed = "passed"
    failed = "failed"


class Feature(enum.StrEnum):
    generate = "generate"
    verify = "verify"
    grade = "grade"
    tutor = "tutor"
    exam = "exam"
    exam_build = "exam_build"


class BlueprintStatus(enum.StrEnum):
    pending = "pending"
    ready = "ready"
    failed = "failed"


class ExamTaskSource(enum.StrEnum):
    sample = "sample"
    generated = "generated"


class ExamTaskStatus(enum.StrEnum):
    ready = "ready"
    generating = "generating"
    failed = "failed"


class ExamAnswerStatus(enum.StrEnum):
    submitted = "submitted"
    grading = "grading"
    graded = "graded"
    failed = "failed"


def _enum(cls: type[enum.StrEnum]) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        length=32,
        values_callable=lambda members: [m.value for m in members],
    )


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    earliest_semester: Mapped[str] = mapped_column(String(16), nullable=False)
    recommended_semester: Mapped[int | None] = mapped_column(Integer)
    not_before: Mapped[date | None] = mapped_column(Date)
    pass_mark: Mapped[int] = mapped_column(Integer, nullable=False, default=50, server_default="50")
    sittings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    expected_booklets: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Semester(Base):
    __tablename__ = "semesters"

    label: Mapped[str] = mapped_column(String(16), primary_key=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)


class ExamAttempt(Base):
    __tablename__ = "exam_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sitting: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[AttemptStatus] = mapped_column(
        _enum(AttemptStatus), nullable=False, default=AttemptStatus.planned
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MockExam(Base):
    __tablename__ = "mock_exams"
    __table_args__ = (
        Index(
            "uq_mock_exams_open_subject",
            "subject_id",
            unique=True,
            postgresql_where=text("finished_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entries: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    pass_mark: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[int | None] = mapped_column(Integer)
    passed: Mapped[bool | None] = mapped_column(Boolean)


class Module(Base):
    __tablename__ = "modules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Booklet(Base):
    __tablename__ = "booklets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    module_id: Mapped[int] = mapped_column(
        ForeignKey("modules.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    pdf: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (UniqueConstraint("booklet_id", "index", name="uq_chapters_booklet_index"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    booklet_id: Mapped[int] = mapped_column(
        ForeignKey("booklets.id", ondelete="CASCADE"), nullable=False
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    first_page: Mapped[int] = mapped_column(Integer, nullable=False)
    last_page: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ChapterStatus] = mapped_column(
        _enum(ChapterStatus), nullable=False, default=ChapterStatus.pending
    )
    error: Mapped[str | None] = mapped_column(Text)
    waiting_reason: Mapped[str | None] = mapped_column(Text)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    batch_id: Mapped[str | None] = mapped_column(String(255))
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary: Mapped[str | None] = mapped_column(Text)
    concepts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    introduced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[ItemKind] = mapped_column(_enum(ItemKind), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    source_page: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ItemStatus] = mapped_column(
        _enum(ItemStatus), nullable=False, default=ItemStatus.active
    )
    flag_reason: Mapped[FlagReason | None] = mapped_column(_enum(FlagReason))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ReviewState(Base):
    __tablename__ = "review_states"
    __table_args__ = (Index("ix_review_states_due", "due"),)

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    card: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_review: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewLog(Base):
    __tablename__ = "review_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[int | None] = mapped_column(Integer)
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    entries: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    subject_id: Mapped[int | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Preferences(Base):
    __tablename__ = "preferences"
    __table_args__ = (CheckConstraint("id = 1", name="ck_preferences_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    study_minutes_per_week: Mapped[int] = mapped_column(Integer, nullable=False)
    study_days_per_week: Mapped[int] = mapped_column(Integer, nullable=False)
    course_end: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ApiCall(Base):
    __tablename__ = "api_calls"
    __table_args__ = (Index("ix_api_calls_at", "at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    feature: Mapped[Feature] = mapped_column(_enum(Feature), nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False)
    batch: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)


class ExamBlueprint(Base):
    __tablename__ = "exam_blueprints"
    __table_args__ = (
        Index(
            "uq_exam_blueprints_current_subject",
            "subject_id",
            unique=True,
            postgresql_where=text("replaced_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    exam_pdf: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
    guide_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[BlueprintStatus] = mapped_column(
        _enum(BlueprintStatus), nullable=False, default=BlueprintStatus.pending
    )
    error: Mapped[str | None] = mapped_column(Text)
    waiting_reason: Mapped[str | None] = mapped_column(Text)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    total_points: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    estimated_criteria: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    tasks: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    practice_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExamTask(Base):
    __tablename__ = "exam_tasks"
    __table_args__ = (
        Index("ix_exam_tasks_blueprint_task", "blueprint_id", "task_key", "alternative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("exam_blueprints.id", ondelete="CASCADE"), nullable=False
    )
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    alternative: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[ExamTaskSource] = mapped_column(_enum(ExamTaskSource), nullable=False)
    status: Mapped[ExamTaskStatus] = mapped_column(
        _enum(ExamTaskStatus), nullable=False, default=ExamTaskStatus.ready
    )
    error: Mapped[str | None] = mapped_column(Text)
    waiting_reason: Mapped[str | None] = mapped_column(Text)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    handed_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PracticeExam(Base):
    __tablename__ = "practice_exams"
    __table_args__ = (
        Index(
            "uq_practice_exams_open_subject",
            "subject_id",
            unique=True,
            postgresql_where=text("finished_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("exam_blueprints.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entries: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    pass_mark: Mapped[int] = mapped_column(Integer, nullable=False)
    points: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    max_points: Mapped[Decimal | None] = mapped_column(Numeric(6, 1))
    passed: Mapped[bool | None] = mapped_column(Boolean)


class ExamAnswer(Base):
    __tablename__ = "exam_answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("exam_tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    practice_exam_id: Mapped[int | None] = mapped_column(
        ForeignKey("practice_exams.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str | None] = mapped_column(Text)
    lines: Mapped[list[str] | None] = mapped_column(JSONB)
    status: Mapped[ExamAnswerStatus] = mapped_column(
        _enum(ExamAnswerStatus), nullable=False, default=ExamAnswerStatus.submitted
    )
    error: Mapped[str | None] = mapped_column(Text)
    waiting_reason: Mapped[str | None] = mapped_column(Text)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExamAnswerImage(Base):
    __tablename__ = "exam_answer_images"
    __table_args__ = (
        UniqueConstraint("answer_id", "position", name="uq_exam_answer_images_answer_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    answer_id: Mapped[int] = mapped_column(
        ForeignKey("exam_answers.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    mime: Mapped[str] = mapped_column(String(32), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
