from datetime import UTC, datetime

from fsrs import Card, State

from studyrun.models.db import (
    Booklet,
    Chapter,
    ChapterStatus,
    Item,
    ItemKind,
    ItemStatus,
    Module,
    ReviewState,
    Subject,
)
from studyrun.planning.effort import (
    Effort,
    default_expected_booklets,
    estimate_basis,
    subject_effort,
)

NOW = datetime(2026, 11, 24, 9, tzinfo=UTC)


async def make_subject(session, name="Fach", expected=None):
    subject = Subject(
        name=name,
        duration_minutes=90,
        earliest_semester="3a",
        sittings=[],
        expected_booklets=expected,
    )
    session.add(subject)
    await session.flush()
    return subject


async def make_booklet(session, subject):
    module = Module(name="Modul", position=0, subject_id=subject.id if subject else None)
    session.add(module)
    await session.flush()
    booklet = Booklet(module_id=module.id, filename="b.pdf", pdf=b"", page_count=40)
    session.add(booklet)
    await session.flush()
    return booklet


async def make_chapter(session, booklet, index, status, pages=(1, 10)):
    chapter = Chapter(
        booklet_id=booklet.id,
        index=index,
        title=f"Kapitel {index}",
        first_page=pages[0],
        last_page=pages[1],
        status=status,
    )
    session.add(chapter)
    await session.flush()
    return chapter


async def make_item(session, chapter, state=None, status=ItemStatus.active):
    item = Item(chapter_id=chapter.id, kind=ItemKind.mc, payload={}, source_page=1, status=status)
    session.add(item)
    await session.flush()
    if state is not None:
        card = Card(state=state, step=None if state == State.Review else 0, due=NOW)
        session.add(ReviewState(item_id=item.id, card=card.to_dict(), due=NOW))
        await session.flush()
    return item


async def effort(session, subject):
    return await subject_effort(session, subject, await estimate_basis(session))


def complete(items, booklets=1):
    return Effort(items=items, booklets=booklets, missing_booklets=0, estimated_items=0)


async def test_counts_unseen_and_learning_items(db_session):
    subject = await make_subject(db_session)
    booklet = await make_booklet(db_session, subject)
    ready = await make_chapter(db_session, booklet, 0, ChapterStatus.ready)
    for state in (None, None, State.Learning, State.Relearning, State.Review):
        await make_item(db_session, ready, state)
    await make_item(db_session, ready, None, ItemStatus.deleted)
    await make_item(db_session, ready, None, ItemStatus.flagged)

    assert await effort(db_session, subject) == complete(4)


async def test_unready_chapters_estimate_two_items_per_page(db_session):
    subject = await make_subject(db_session)
    booklet = await make_booklet(db_session, subject)
    await make_chapter(db_session, booklet, 0, ChapterStatus.pending, (1, 5))
    await make_chapter(db_session, booklet, 1, ChapterStatus.generating, (6, 6))
    await make_chapter(db_session, booklet, 2, ChapterStatus.verifying, (7, 8))
    await make_chapter(db_session, booklet, 3, ChapterStatus.failed, (9, 11))
    await make_chapter(db_session, booklet, 4, ChapterStatus.skipped, (12, 40))

    assert await effort(db_session, subject) == complete(2 * (5 + 1 + 2 + 3))


async def test_skipped_chapters_and_other_subjects_are_excluded(db_session):
    subject = await make_subject(db_session)
    other = await make_subject(db_session, "Anderes Fach")
    booklet = await make_booklet(db_session, subject)
    skipped = await make_chapter(db_session, booklet, 0, ChapterStatus.skipped)
    await make_item(db_session, skipped)
    ready = await make_chapter(db_session, booklet, 1, ChapterStatus.ready)
    await make_item(db_session, ready)
    foreign = await make_chapter(
        db_session, await make_booklet(db_session, other), 0, ChapterStatus.ready
    )
    await make_item(db_session, foreign)
    await make_chapter(db_session, await make_booklet(db_session, None), 0, ChapterStatus.pending)

    assert await effort(db_session, subject) == complete(1)


async def test_learned_material_has_no_effort(db_session):
    subject = await make_subject(db_session)
    booklet = await make_booklet(db_session, subject)
    ready = await make_chapter(db_session, booklet, 0, ChapterStatus.ready)
    await make_item(db_session, ready, State.Review)

    assert await effort(db_session, subject) == complete(0)


async def test_subject_without_booklet_expects_the_fallback(db_session):
    subject = await make_subject(db_session)
    estimate = Effort(items=600, booklets=0, missing_booklets=3, estimated_items=600)
    assert await effort(db_session, subject) == estimate
    db_session.add(Module(name="Leer", position=0, subject_id=subject.id))
    await db_session.flush()
    assert await effort(db_session, subject) == estimate


async def test_estimate_uses_the_mean_of_finished_booklets(db_session):
    with_material = await make_subject(db_session, "Mit Heften")
    without = await make_subject(db_session, "Ohne Hefte")
    first = await make_booklet(db_session, with_material)
    ready = await make_chapter(db_session, first, 0, ChapterStatus.ready)
    for _ in range(3):
        await make_item(db_session, ready)
    await make_item(db_session, ready, None, ItemStatus.deleted)
    await make_chapter(db_session, first, 1, ChapterStatus.skipped)
    second = await make_booklet(db_session, with_material)
    learned = await make_chapter(db_session, second, 0, ChapterStatus.ready)
    for state in (None, None, None, State.Review, State.Review):
        await make_item(db_session, learned, state)
    unfinished = await make_booklet(db_session, with_material)
    busy = await make_chapter(db_session, unfinished, 0, ChapterStatus.ready)
    for _ in range(20):
        await make_item(db_session, busy)
    await make_chapter(db_session, unfinished, 1, ChapterStatus.pending, (11, 12))
    await make_chapter(
        db_session, await make_booklet(db_session, with_material), 0, ChapterStatus.skipped
    )

    basis = await estimate_basis(db_session)
    assert basis.items_per_booklet == 4
    assert basis.default_expected == 4
    assert basis.expected(without.id, None) == 4
    assert basis.expected(with_material.id, None) == 4
    assert await effort(db_session, without) == Effort(
        items=16, booklets=0, missing_booklets=4, estimated_items=16
    )
    assert await effort(db_session, with_material) == complete(3 + 3 + 20 + 2 * 2, booklets=4)


async def test_finished_booklets_without_active_items_do_not_count(db_session):
    subject = await make_subject(db_session)
    empty = await make_chapter(
        db_session, await make_booklet(db_session, subject), 0, ChapterStatus.ready
    )
    await make_item(db_session, empty, None, ItemStatus.deleted)
    assert (await estimate_basis(db_session)).items_per_booklet == 200

    full = await make_chapter(
        db_session, await make_booklet(db_session, subject), 0, ChapterStatus.ready
    )
    for _ in range(4):
        await make_item(db_session, full)
    assert (await estimate_basis(db_session)).items_per_booklet == 4


async def test_expected_booklets_beyond_the_uploaded_ones_are_estimated(db_session):
    partial = await make_subject(db_session, "Teilweise", expected=3)
    booklet = await make_booklet(db_session, partial)
    ready = await make_chapter(db_session, booklet, 0, ChapterStatus.ready)
    await make_item(db_session, ready)
    await make_item(db_session, ready)
    unset = await make_subject(db_session, "Ohne Angabe")
    await make_chapter(db_session, await make_booklet(db_session, unset), 0, ChapterStatus.skipped)
    fewer = await make_subject(db_session, "Weniger", expected=1)
    for _ in range(2):
        await make_chapter(
            db_session, await make_booklet(db_session, fewer), 0, ChapterStatus.skipped
        )

    basis = await estimate_basis(db_session)
    assert basis.expected(partial.id, 3) == 3
    assert basis.expected(fewer.id, 1) == 1
    assert await effort(db_session, partial) == Effort(
        items=6, booklets=1, missing_booklets=2, estimated_items=4
    )
    assert await effort(db_session, unset) == complete(0)
    assert await effort(db_session, fewer) == complete(0, booklets=2)


def test_default_expected_booklets():
    assert default_expected_booklets([]) == 3
    assert default_expected_booklets([0, 0]) == 3
    assert default_expected_booklets([5]) == 5
    assert default_expected_booklets([1, 2]) == 2
    assert default_expected_booklets([1, 1, 2]) == 1
    assert default_expected_booklets([2, 3, 3, 3]) == 3
