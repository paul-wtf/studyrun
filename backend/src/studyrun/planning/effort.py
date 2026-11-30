from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from fsrs import State
from sqlalchemy import Integer, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studyrun.models.db import (
    Booklet,
    Chapter,
    ChapterStatus,
    Item,
    ItemStatus,
    Module,
    ReviewState,
    Subject,
)

ITEMS_PER_PAGE = 2
FALLBACK_ITEMS_PER_BOOKLET = 200
FALLBACK_EXPECTED_BOOKLETS = 3


def default_expected_booklets(counts: Iterable[int]) -> int:
    present = [c for c in counts if c > 0]
    if not present:
        return FALLBACK_EXPECTED_BOOKLETS
    return max(1, math.floor(sum(present) / len(present) + 0.5))


@dataclass(frozen=True)
class EstimateBasis:
    booklets: dict[int, int]
    default_expected: int
    items_per_booklet: float

    def expected(self, subject_id: int, expected_booklets: int | None) -> int:
        if expected_booklets is not None:
            return expected_booklets
        return self.booklets.get(subject_id) or self.default_expected

    def missing(self, subject_id: int, expected_booklets: int | None) -> int:
        uploaded = self.booklets.get(subject_id, 0)
        return max(0, self.expected(subject_id, expected_booklets) - uploaded)


async def _booklet_counts(session: AsyncSession) -> dict[int, int]:
    rows = await session.execute(
        select(Module.subject_id, func.count(Booklet.id))
        .join(Booklet, Booklet.module_id == Module.id)
        .group_by(Module.subject_id)
    )
    return {subject_id: count for subject_id, count in rows if subject_id is not None}


async def _items_per_booklet(session: AsyncSession) -> float:
    finished = (
        select(Chapter.booklet_id)
        .group_by(Chapter.booklet_id)
        .having(
            func.bool_and(Chapter.status.in_([ChapterStatus.ready, ChapterStatus.skipped])),
            func.bool_or(Chapter.status == ChapterStatus.ready),
        )
    )
    rows = await session.execute(
        select(Chapter.booklet_id, func.count(Item.id))
        .outerjoin(
            Item,
            (Item.chapter_id == Chapter.id)
            & (Item.status == ItemStatus.active)
            & (Chapter.status == ChapterStatus.ready),
        )
        .where(Chapter.booklet_id.in_(finished))
        .group_by(Chapter.booklet_id)
    )
    counts = [count for _, count in rows if count > 0]
    return sum(counts) / len(counts) if counts else FALLBACK_ITEMS_PER_BOOKLET


async def estimate_basis(session: AsyncSession) -> EstimateBasis:
    booklets = await _booklet_counts(session)
    return EstimateBasis(
        booklets=booklets,
        default_expected=default_expected_booklets(booklets.values()),
        items_per_booklet=await _items_per_booklet(session),
    )


async def subjects_with_items(session: AsyncSession) -> set[int]:
    rows = await session.scalars(
        select(Module.subject_id)
        .distinct()
        .join(Booklet, Booklet.module_id == Module.id)
        .join(Chapter, Chapter.booklet_id == Booklet.id)
        .join(Item, Item.chapter_id == Chapter.id)
        .where(Item.status == ItemStatus.active, Chapter.status == ChapterStatus.ready)
    )
    return {subject_id for subject_id in rows if subject_id is not None}


@dataclass(frozen=True)
class Effort:
    items: int
    booklets: int
    missing_booklets: int
    estimated_items: int


async def subject_effort(session: AsyncSession, subject: Subject, basis: EstimateBasis) -> Effort:
    state = ReviewState.card["state"].astext.cast(Integer)
    unlearned = await session.scalar(
        select(func.count(Item.id))
        .join(Chapter, Chapter.id == Item.chapter_id)
        .join(Booklet, Booklet.id == Chapter.booklet_id)
        .join(Module, Module.id == Booklet.module_id)
        .outerjoin(ReviewState, ReviewState.item_id == Item.id)
        .where(
            Module.subject_id == subject.id,
            Item.status == ItemStatus.active,
            Chapter.status == ChapterStatus.ready,
            or_(
                ReviewState.item_id.is_(None),
                state.in_([State.Learning.value, State.Relearning.value]),
            ),
        )
    )
    pages = await session.scalar(
        select(func.coalesce(func.sum(Chapter.last_page - Chapter.first_page + 1), 0))
        .join(Booklet, Booklet.id == Chapter.booklet_id)
        .join(Module, Module.id == Booklet.module_id)
        .where(
            Module.subject_id == subject.id,
            Chapter.status.not_in([ChapterStatus.ready, ChapterStatus.skipped]),
        )
    )
    missing = basis.missing(subject.id, subject.expected_booklets)
    estimated = round(missing * basis.items_per_booklet)
    return Effort(
        items=(unlearned or 0) + ITEMS_PER_PAGE * int(pages or 0) + estimated,
        booklets=basis.booklets.get(subject.id, 0),
        missing_booklets=missing,
        estimated_items=estimated,
    )
