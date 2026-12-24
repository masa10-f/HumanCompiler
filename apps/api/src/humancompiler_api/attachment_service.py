# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""
Images attached to context notes: upload, signed URLs and cleanup.

Shared by the web API (``routers/note_attachments``) and the agent API
(``routers/agent_attachments``). Both check that the project, goal or task is
the caller's before calling ``create_attachment``; every read here filters by
``NoteAttachment.user_id``, which only this module sets, from the
authenticated caller.

Life of an attachment:

1. Upload stores the preview and thumbnail and inserts the row, detached
   (``detached_at`` set): nothing refers to it yet.
2. The note write that adds ``<img data-attachment-id>`` attaches it
   (``models._sync_note_attachments``); a write that removes the reference
   detaches it again.
3. ``sweep_attachments`` deletes the files and the row of an attachment that
   has been detached for ``DETACH_GRACE``, or whose note is gone. The grace
   period keeps the image through an undo, a save from a stale browser tab,
   and the time between ``humancompiler attach`` and pasting the reference.

A figure of an agent run (``create_run_figure``) belongs to the run and has no
note until the user puts the run's result in one. It is kept with the run.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement
from sqlmodel import Session, and_, col, func, select

from humancompiler_api import proposal_service
from humancompiler_api.attachment_images import (
    ImageRejected,
    ImageTooLarge,
    ProcessedImage,
    process_upload,
)
from humancompiler_api.attachment_storage import (
    WEBP_CONTENT_TYPE,
    AttachmentStorage,
    AttachmentStorageError,
    storage_unavailable,
)
from humancompiler_api.config import settings
from humancompiler_api.models import (
    AttachmentSource,
    AttachmentUrlItem,
    AttachmentUrlResponse,
    AttachmentUrlsResponse,
    AttachmentUsageResponse,
    ContextNote,
    NoteAttachment,
    NoteAttachmentResponse,
    User,
    WeeklyNote,
)
from humancompiler_api.note_attachment_refs import (
    attachment_markdown,
    normalize_caption,
)
from humancompiler_api.proposal_payloads import NoteTarget

logger = logging.getLogger(__name__)

# How long a signed URL opens an image.
URL_TTL_SECONDS = 600
# How long an attachment no note refers to is kept.
DETACH_GRACE = timedelta(days=7)
# Attachments the cleanup looks at in one query, and how many such queries one
# run makes at most.
SWEEP_BATCH = 200
SWEEP_MAX_BATCHES = 25
# How long an upload counts towards its note's image limit before the note
# refers to it. The editor saves the reference seconds after the upload.
PENDING_WINDOW = timedelta(hours=1)

AttachmentVariant = Literal["full", "thumb"]

ATTACHMENT_GUIDE = (
    "The image must be PNG, JPEG or WebP, at most 300 KB and 1600 px on its "
    "long edge, and not animated: shrink it before uploading (the "
    "humancompiler CLI's attach command does). It is stored as a WebP preview "
    "with a thumbnail, without EXIF; the original is not kept. To show it, put "
    "the returned markdown, ![caption](attachment:<id>), in the note of the "
    "same user. An attachment no note refers to is deleted after 7 days."
)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")


def _attachment_id(attachment: NoteAttachment) -> UUID:
    if attachment.id is None:
        raise RuntimeError("Attachment has no id")
    return attachment.id


def attachment_response(
    attachment: NoteAttachment, *, reused: bool = False
) -> NoteAttachmentResponse:
    return NoteAttachmentResponse(
        id=_attachment_id(attachment),
        note_id=attachment.note_id,
        caption=attachment.caption,
        width=attachment.width,
        height=attachment.height,
        byte_size=attachment.byte_size,
        thumb_byte_size=attachment.thumb_byte_size,
        sha256=attachment.sha256,
        source=attachment.source,
        created_at=attachment.created_at or datetime.now(UTC),
        markdown=attachment_markdown(_attachment_id(attachment), attachment.caption),
        reused=reused,
    )


def _used_bytes(session: Session, user_id: UUID) -> tuple[int, int]:
    """Bytes and number of the user's stored attachments, detached ones too."""
    used, count = session.exec(
        select(
            func.coalesce(
                func.sum(NoteAttachment.byte_size + NoteAttachment.thumb_byte_size), 0
            ),
            func.count(),
        ).where(NoteAttachment.user_id == user_id)
    ).one()
    return int(used), int(count)


def attachment_usage(session: Session, user_id: UUID) -> AttachmentUsageResponse:
    used, count = _used_bytes(session, user_id)
    return AttachmentUsageResponse(
        used_bytes=used,
        limit_bytes=settings.attachment_user_quota_bytes,
        count=count,
    )


def _require_caption(caption: str) -> None:
    if not caption:
        raise _unprocessable(
            "caption is required: say what the image shows, for readers who "
            "cannot see it"
        )


def _process(data: bytes) -> ProcessedImage:
    try:
        return process_upload(data)
    except ImageTooLarge as error:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(error)) from None
    except ImageRejected as error:
        raise _unprocessable(str(error)) from None


def _lock_user(session: Session, user_id: UUID) -> None:
    """Make the user's uploads run one after the other.

    The checks an upload makes then still hold when its row is inserted: two
    uploads at the same moment cannot both take the last of the quota.
    FOR NO KEY UPDATE, so inserts that reference the user do not wait."""
    session.exec(
        select(col(User.id)).where(User.id == user_id).with_for_update(key_share=True)
    ).first()


def _store(
    session: Session,
    storage: AttachmentStorage,
    user_id: UUID,
    image: ProcessedImage,
    caption: str,
    source: AttachmentSource | None,
    stored_keys: list[str],
    *,
    note_id: UUID | None = None,
    run_id: UUID | None = None,
) -> NoteAttachment:
    """Check the quota, store the files and return the new, detached row.

    The row is not added to the session. Each stored key is added to
    ``stored_keys`` for the caller to delete if it cannot save the row."""
    used, _ = _used_bytes(session, user_id)
    new_bytes = len(image.preview) + len(image.thumb)
    if used + new_bytes > settings.attachment_user_quota_bytes:
        raise _unprocessable(
            "The storage for attached images is full "
            f"({settings.attachment_user_quota_bytes // (1024 * 1024)} MB). "
            "Remove images from notes; they are deleted 7 days later"
        )

    attachment_id = uuid4()
    prefix = f"{user_id}/{attachment_id}"
    attachment = NoteAttachment(
        id=attachment_id,
        user_id=user_id,
        note_id=note_id,
        run_id=run_id,
        bucket=storage.bucket,
        object_key=f"{prefix}/preview.webp",
        thumb_object_key=f"{prefix}/thumb.webp",
        byte_size=len(image.preview),
        thumb_byte_size=len(image.thumb),
        width=image.width,
        height=image.height,
        sha256=image.sha256,
        caption=caption,
        source=(source.model_dump(exclude_none=True) or None) if source else None,
        detached_at=datetime.now(UTC),
    )
    for key, body in (
        (attachment.object_key, image.preview),
        (attachment.thumb_object_key, image.thumb),
    ):
        storage.put(key, body, WEBP_CONTENT_TYPE)
        stored_keys.append(key)
    return attachment


def _item_notes(target: NoteTarget) -> Any:
    """The ids of the item's overview and log: an image may be shown in either."""
    notes = select(ContextNote.id)
    if target.project_id is not None:
        return notes.where(ContextNote.project_id == target.project_id)
    if target.goal_id is not None:
        return notes.where(ContextNote.goal_id == target.goal_id)
    return notes.where(ContextNote.task_id == target.task_id)


def shown_images(session: Session, target: NoteTarget) -> int:
    """How many images count towards the item's limit.

    Those its notes show, and uploads so recent that the note may not have been
    saved with them yet: without those, uploading many images before the first
    save would pass the limit. The limit is for the overview and the log
    together, which one page shows."""
    return session.exec(
        select(func.count())
        .select_from(NoteAttachment)
        .where(
            col(NoteAttachment.note_id).in_(_item_notes(target)),
            col(NoteAttachment.detached_at).is_(None)
            | (col(NoteAttachment.created_at) > datetime.now(UTC) - PENDING_WINDOW),
        )
    ).one()


def create_attachment(
    session: Session,
    storage: AttachmentStorage,
    user_id: UUID,
    target: NoteTarget,
    data: bytes,
    caption: str,
    source: AttachmentSource | None,
    *,
    require_caption: bool,
) -> tuple[NoteAttachment, bool]:
    """Attach an image to the notes of ``target``, which must be the user's.

    Returns the attachment and whether it was already there: the same image
    (same stored bytes) attached to the same item is not stored twice, and
    takes ``caption`` if that is not empty. The item's overview holds the
    attachment (and is created if the item has none) until a note refers to
    it; a write that puts the reference in the item's log moves it there (see
    ``models._sync_note_attachments``). No note's content is changed; the
    caller puts the reference in one.

    413 for too many bytes; 422 for anything else wrong with the image or the
    caption, for an item with too many images and for a full quota; 503 when
    the object store fails."""
    caption = normalize_caption(caption)
    if require_caption:
        _require_caption(caption)
    image = _process(data)

    stored_keys: list[str] = []
    try:
        _lock_user(session, user_id)
        note = proposal_service.lock_note(session, target)
        if note is None:
            note = proposal_service.create_note(session, user_id, target)
        item_notes = _item_notes(target)

        # Locked, so the cleanup job cannot delete it while it is handed out
        # (and if the job got there first, the row is gone and a new one is
        # stored).
        existing = session.exec(
            select(NoteAttachment)
            .where(
                col(NoteAttachment.note_id).in_(item_notes),
                NoteAttachment.user_id == user_id,
                NoteAttachment.sha256 == image.sha256,
            )
            .with_for_update()
        ).first()
        if existing is not None:
            if existing.detached_at is not None:
                # Start the grace period again: the caller is about to use it.
                existing.detached_at = datetime.now(UTC)
            if caption:
                # The caller says what the image shows now, and gets that back
                # in the reference. Sent without a caption (the web editor),
                # the image keeps the one it has. As for any attachment, the
                # next save of the note sets the caption from the note's text.
                existing.caption = caption
            session.add(existing)
            session.commit()
            session.refresh(existing)
            return existing, True

        shown = shown_images(session, target)
        if shown >= settings.attachment_max_per_note:
            raise _unprocessable(
                f"The note already has {settings.attachment_max_per_note} images, "
                "the most one note can show"
            )
        attachment = _store(
            session,
            storage,
            user_id,
            image,
            caption,
            source,
            stored_keys,
            note_id=note.id,
        )
        session.add(attachment)
        session.commit()
    except AttachmentStorageError as error:
        session.rollback()
        _delete_quietly(storage, stored_keys)
        raise storage_unavailable(error) from None
    except Exception:
        session.rollback()
        _delete_quietly(storage, stored_keys)
        raise
    session.refresh(attachment)
    return attachment, False


def create_run_figure(
    session: Session,
    storage: AttachmentStorage,
    user_id: UUID,
    run_id: UUID,
    data: bytes,
    caption: str,
    source: AttachmentSource | None,
) -> tuple[NoteAttachment, bool]:
    """Store a figure of an agent run, which must be the user's.

    No note is made or changed: the figure belongs to the run alone until the
    user puts the result in a note. Returns the figure and whether the run
    already had the same image, which then takes the new caption. The limits
    and errors are those of ``create_attachment``."""
    caption = normalize_caption(caption)
    _require_caption(caption)
    image = _process(data)

    stored_keys: list[str] = []
    try:
        _lock_user(session, user_id)
        figures = session.exec(
            select(NoteAttachment).where(
                NoteAttachment.run_id == run_id, NoteAttachment.user_id == user_id
            )
        ).all()
        existing = next((row for row in figures if row.sha256 == image.sha256), None)
        if existing is not None:
            existing.caption = caption
            session.add(existing)
            session.commit()
            session.refresh(existing)
            return existing, True
        if len(figures) >= settings.attachment_max_per_note:
            raise _unprocessable(
                f"The run already has {settings.attachment_max_per_note} images, "
                "the most one run can have"
            )
        attachment = _store(
            session,
            storage,
            user_id,
            image,
            caption,
            source,
            stored_keys,
            run_id=run_id,
        )
        session.add(attachment)
        session.commit()
    except AttachmentStorageError as error:
        session.rollback()
        _delete_quietly(storage, stored_keys)
        raise storage_unavailable(error) from None
    except Exception:
        session.rollback()
        _delete_quietly(storage, stored_keys)
        raise
    session.refresh(attachment)
    return attachment, False


def _delete_quietly(storage: AttachmentStorage, keys: list[str]) -> None:
    """Delete objects whose row was not saved; a failure leaves them orphaned."""
    if not keys:
        return
    try:
        storage.delete(keys)
    except AttachmentStorageError:
        logger.warning("Could not delete %s after a failed upload", keys)


def get_attachment(
    session: Session, user_id: UUID, attachment_id: UUID
) -> NoteAttachment:
    """The user's attachment; another user's and a missing one both give 404."""
    attachment = session.exec(
        select(NoteAttachment).where(
            NoteAttachment.id == attachment_id, NoteAttachment.user_id == user_id
        )
    ).first()
    if attachment is None:
        raise _not_found()
    return attachment


def _expires_at() -> datetime:
    return datetime.now(UTC) + timedelta(seconds=URL_TTL_SECONDS)


def signed_urls(
    session: Session, storage: AttachmentStorage, user_id: UUID, ids: list[UUID]
) -> AttachmentUrlsResponse:
    """Signed thumbnail and preview URLs for those of ``ids`` that are the user's.

    The rest (unknown, deleted, another user's, in another bucket) are left
    out, so an id says nothing to someone who does not own it."""
    expires_at = _expires_at()
    if not ids:
        return AttachmentUrlsResponse(items=[], expires_at=expires_at)
    attachments = session.exec(
        select(NoteAttachment).where(
            NoteAttachment.user_id == user_id,
            col(NoteAttachment.id).in_(set(ids)),
            NoteAttachment.bucket == storage.bucket,
        )
    ).all()
    keys = [
        key
        for attachment in attachments
        for key in (attachment.object_key, attachment.thumb_object_key)
    ]
    try:
        urls = storage.signed_urls(keys, URL_TTL_SECONDS)
    except AttachmentStorageError as error:
        raise storage_unavailable(error) from None
    items = [
        AttachmentUrlItem(
            id=_attachment_id(attachment),
            url=urls[attachment.object_key],
            thumb_url=urls[attachment.thumb_object_key],
            width=attachment.width,
            height=attachment.height,
            caption=attachment.caption,
        )
        for attachment in attachments
        if attachment.object_key in urls and attachment.thumb_object_key in urls
    ]
    return AttachmentUrlsResponse(items=items, expires_at=expires_at)


def signed_url(
    session: Session,
    storage: AttachmentStorage,
    user_id: UUID,
    attachment_id: UUID,
    variant: AttachmentVariant,
) -> AttachmentUrlResponse:
    """A signed URL of the user's attachment (404 if it is not theirs)."""
    attachment = get_attachment(session, user_id, attachment_id)
    key = attachment.object_key if variant == "full" else attachment.thumb_object_key
    expires_at = _expires_at()
    if attachment.bucket != storage.bucket:
        raise _not_found()
    try:
        urls = storage.signed_urls([key], URL_TTL_SECONDS)
    except AttachmentStorageError as error:
        raise storage_unavailable(error) from None
    if key not in urls:
        raise _not_found()
    return AttachmentUrlResponse(url=urls[key], expires_at=expires_at)


def _names(content: Any, attachment: NoteAttachment) -> ColumnElement[bool]:
    """True where a note's content holds the attachment's id, in either case."""
    named: ColumnElement[bool] = func.lower(content).contains(
        str(attachment.id), autoescape=True
    )
    return named


def _referring_note_id(session: Session, attachment: NoteAttachment) -> UUID | None:
    """A project, goal or task note of the same user that names the attachment."""
    return session.exec(
        select(ContextNote.id)
        .where(
            ContextNote.user_id == attachment.user_id,
            _names(ContextNote.content, attachment),
        )
        .limit(1)
    ).first()


def _named_in_weekly_note(session: Session, attachment: NoteAttachment) -> bool:
    """Whether a weekly note of the same user names the attachment.

    A weekly note cannot have attachments of its own, but its editor shows an
    image copied into it from another note."""
    found = session.exec(
        select(WeeklyNote.id)
        .where(
            WeeklyNote.user_id == attachment.user_id,
            _names(WeeklyNote.content, attachment),
        )
        .limit(1)
    ).first()
    return found is not None


def _sweepable(storage: AttachmentStorage, now: datetime) -> ColumnElement[bool]:
    """Attachments the cleanup may delete: the note is gone, or the grace
    period since the note last referred to them has passed. A figure of an
    agent run is kept for as long as the run exists, in a note or not."""
    return and_(
        NoteAttachment.bucket == storage.bucket,
        col(NoteAttachment.run_id).is_(None),
        col(NoteAttachment.note_id).is_(None)
        | (col(NoteAttachment.detached_at) < now - DETACH_GRACE),
    )


def sweep_attachments(
    session: Session, storage: AttachmentStorage, now: datetime | None = None
) -> int:
    """Delete attachments nothing refers to any more; return how many.

    Candidates are attachments whose note is gone and those detached for
    longer than ``DETACH_GRACE``. One that some note of the same user still
    names (an image copied to another note, or a note written without the
    reference sync) is attached to that note instead, and one that a weekly
    note shows is kept. The files are deleted before the row, so a failed
    delete is tried again on the next run.

    Each candidate is locked and checked again before anything is deleted, so
    a note write or a repeated upload that brings the image back at the same
    moment either comes first, and the image is kept, or waits and then finds
    the attachment gone. It never ends with a kept row whose files are
    deleted.

    An attachment this run could not delete or decided to keep is left out of
    its later queries, so rows that keep failing do not hold up the rest."""
    now = now or datetime.now(UTC)
    deleted = 0
    left: set[UUID] = set()
    for _ in range(SWEEP_MAX_BATCHES):
        query = select(col(NoteAttachment.id)).where(_sweepable(storage, now))
        if left:
            query = query.where(col(NoteAttachment.id).not_in(left))
        candidate_ids = session.exec(
            query.order_by(col(NoteAttachment.created_at)).limit(SWEEP_BATCH)
        ).all()
        # End the read transaction: each candidate gets its own.
        session.rollback()
        for candidate_id in candidate_ids:
            if _sweep_one(session, storage, candidate_id, now):
                deleted += 1
            else:
                left.add(candidate_id)
        if len(candidate_ids) < SWEEP_BATCH:
            break
    return deleted


def _sweep_one(
    session: Session, storage: AttachmentStorage, candidate_id: UUID, now: datetime
) -> bool:
    """Delete one candidate if it is still one; return whether it was deleted."""
    attachment = session.exec(
        select(NoteAttachment)
        .where(NoteAttachment.id == candidate_id, _sweepable(storage, now))
        # Skipped when a write holds it: that write is using the image.
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).first()
    if attachment is None:
        session.rollback()
        return False
    note_id = _referring_note_id(session, attachment)
    if note_id is not None:
        attachment.note_id = note_id
        attachment.detached_at = None
        session.add(attachment)
        session.commit()
        return False
    if _named_in_weekly_note(session, attachment):
        # Kept for as long as the weekly note shows it; looked at again after
        # another grace period, or on the next run if its own note is gone.
        attachment.detached_at = now
        session.add(attachment)
        session.commit()
        return False
    try:
        storage.delete([attachment.object_key, attachment.thumb_object_key])
    except AttachmentStorageError:
        logger.warning(
            "Could not delete the files of attachment %s; will retry", candidate_id
        )
        session.rollback()
        return False
    session.delete(attachment)
    session.commit()
    return True
