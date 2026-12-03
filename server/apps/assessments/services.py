"""Create and change a job's test set (plan "Tab 3 - Test set", H05, H10).

Rules in one place:

* ``max_marks`` is required, greater than zero, one decimal at most; ``pass_marks`` is optional,
  between zero and ``max_marks`` (a reference only, it decides nothing).
* Papers: PDF files with a label (Set A, Set B), at most ``MAX_PAPERS``; one optional answer key
  (a second upload replaces it). Both live in ``core.storage``.
* The set is edited in place until the first ``AssessmentResult`` exists. After that any change
  (marks, instructions, a file added or removed) creates ``version_no + 1`` with the files copied,
  and the old version stays exactly as scores were entered against it.
* Every mutation holds the job row lock, so two editors, or an editor and a score entry that
  also takes the lock, cannot interleave.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction

from apps.assessments.models import Assessment, AssessmentFile
from apps.assessments.selectors import current_assessment, has_scores, marks_out
from apps.jobs.models import JobPost
from apps.jobs.scoping import job_permissions
from core import storage
from core.base_models import check_unchanged
from core.errors import Conflict, Forbidden, NotFound, StateNotAllowed, ValidationFailed
from core.events import record_event

PAPER_OWNER = "assessment.paper"
KEY_OWNER = "assessment.answer_key"
FILE_MAX_BYTES = 10 * 1024 * 1024
MAX_PAPERS = 10
LABEL_MAX = 60
INSTRUCTIONS_MAX = 10_000
MARKS_CEILING = Decimal("99999.9")  # Decimal(6, 1)
ONE_DECIMAL = Decimal("0.1")


# --- marks --------------------------------------------------------------------


def parse_marks(value: Any, *, field: str, required: bool) -> Decimal | None:
    """A number with at most one decimal place, as a ``Decimal`` quantised to one place."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValidationFailed(
                "Please correct the highlighted fields.",
                field_errors={field: ["This is required."]},
            )
        return None
    if isinstance(value, bool):
        raise _marks_error(field, "Enter a number.")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise _marks_error(field, "Enter a number.") from None
    if not number.is_finite():
        raise _marks_error(field, "Enter a number.")
    if number.normalize().as_tuple().exponent < -1:
        raise _marks_error(field, "Use at most one decimal place.")
    number = number.quantize(ONE_DECIMAL)
    if number < 0:
        raise _marks_error(field, "Marks cannot be negative.")
    if number > MARKS_CEILING:
        raise _marks_error(field, f"Use {MARKS_CEILING} or fewer.")
    return number


def _marks_error(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(
        "Please correct the highlighted fields.", field_errors={field: [message]}
    )


def clean_test_set(data: dict) -> dict[str, Any]:
    """Validate the editable values of a test set; raises one ``ValidationFailed`` with every
    field error."""
    errors: dict[str, list[str]] = {}
    max_marks = pass_marks = None
    try:
        max_marks = parse_marks(data.get("max_marks"), field="maxMarks", required=True)
        if max_marks is not None and max_marks <= 0:
            errors["maxMarks"] = ["Maximum marks must be greater than zero."]
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    try:
        pass_marks = parse_marks(data.get("pass_marks"), field="passMarks", required=False)
        if pass_marks is not None and max_marks is not None and pass_marks > max_marks:
            errors["passMarks"] = ["The pass mark cannot be more than the maximum marks."]
    except ValidationFailed as exc:
        errors.update(exc.field_errors or {})
    instructions = str(data.get("instructions") or "").replace("\r\n", "\n").strip()
    if len(instructions) > INSTRUCTIONS_MAX:
        errors["instructions"] = [f"Use {INSTRUCTIONS_MAX:,} characters or fewer."]
    if errors:
        raise ValidationFailed("Please correct the highlighted fields.", field_errors=errors)
    return {"max_marks": max_marks, "pass_marks": pass_marks, "instructions": instructions}


def validate_marks(assessment: Assessment, marks: Any, *, attended: bool = True) -> Decimal | None:
    """The marks to store for a candidate against ``assessment`` (for score entry, U26).

    A friendly message for what the database trigger would otherwise reject: more than the maximum,
    negative, more than one decimal, or marks for someone who did not attend. ``None`` means
    "no marks" and is only valid for a no-show (attended is False) or a result still to be filled.
    """
    if not attended:
        if marks not in (None, ""):
            raise _marks_error("marks", "A candidate who did not attend cannot have marks.")
        return None
    value = parse_marks(marks, field="marks", required=False)
    if value is not None and value > assessment.max_marks:
        raise _marks_error("marks", f"Marks cannot be more than {marks_out(assessment.max_marks)}.")
    return value


# --- helpers ------------------------------------------------------------------


def _snapshot(assessment: Assessment | None) -> dict[str, Any]:
    if assessment is None:
        return {}
    return {
        "version_no": assessment.version_no,
        "max_marks": str(assessment.max_marks),
        "pass_marks": None if assessment.pass_marks is None else str(assessment.pass_marks),
        "instructions": assessment.instructions,
    }


def _lock_job(job_id) -> JobPost:
    return JobPost.objects.select_for_update().get(pk=job_id)


def _require(ctx, job: JobPost, key: str) -> None:
    if key not in job_permissions(ctx, job):
        raise Forbidden("You do not have permission to do that on this job.")


def _copy_version(source: Assessment, ctx, **changes) -> Assessment:
    """A new version of ``source`` with its files carried over (the same stored documents)."""
    source.locked = True
    source.updated_by = ctx.actor
    source.save(update_fields=["locked", "updated_by", "updated_at"])
    new = Assessment.objects.create(
        job_post_id=source.job_post_id,
        version_no=source.version_no + 1,
        max_marks=changes.get("max_marks", source.max_marks),
        pass_marks=changes.get("pass_marks", source.pass_marks),
        instructions=changes.get("instructions", source.instructions),
        created_by=ctx.actor,
        updated_by=ctx.actor,
    )
    for item in source.files.select_related("document").order_by("created_at", "id"):
        AssessmentFile.objects.create(
            assessment=new,
            label=item.label,
            kind=item.kind,
            document=item.document,
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
    return new


def _editable(job: JobPost, ctx, request, *, reason: str) -> tuple[Assessment | None, bool]:
    """The version to change. If the current one has scores a new version is made (and returned
    with ``bumped=True``); with no test set yet, ``(None, False)``. Call under the job lock."""
    current = current_assessment(job)
    if current is None or not has_scores(current):
        return current, False
    new = _copy_version(current, ctx)
    record_event(
        event_type="assessments.assessment.versioned",
        company=job.company,
        subject=new,
        request=request,
        payload={
            "version_no": new.version_no,
            "from_version": current.version_no,
            "reason": reason,
        },
    )
    return new, True


# --- the test set -------------------------------------------------------------


def save_test_set(
    *, ctx, job: JobPost, data: dict, expected_updated_at=None, request=None
) -> tuple[Assessment, bool]:
    """Create the test set or change its marks and instructions.

    Returns ``(assessment, versioned)``. Saving values that equal the current ones changes
    nothing (no new version, no event), so a repeated request is harmless.
    """
    _require(ctx, job, "assessments.manage")
    values = clean_test_set(data)
    with transaction.atomic():
        locked_job = _lock_job(job.pk)
        current = current_assessment(locked_job)
        if current is None:
            created = Assessment.objects.create(
                job_post=locked_job,
                version_no=1,
                created_by=ctx.actor,
                updated_by=ctx.actor,
                **values,
            )
            record_event(
                event_type="assessments.assessment.created",
                company=locked_job.company,
                subject=created,
                request=request,
                payload={"before": {}, "after": _snapshot(created)},
            )
            return created, False
        check_unchanged(current, expected_updated_at)
        if all(getattr(current, k) == v for k, v in values.items()):
            return current, False
        before = _snapshot(current)
        target, versioned = _editable(locked_job, ctx, request, reason="marks or instructions")
        assert target is not None
        for key, value in values.items():
            setattr(target, key, value)
        target.updated_by = ctx.actor
        target.save()
        after = _snapshot(target)
        record_event(
            event_type="assessments.assessment.updated",
            company=locked_job.company,
            subject=target,
            request=request,
            payload={
                "before": {k: v for k, v in before.items() if after.get(k) != v},
                "after": {k: v for k, v in after.items() if before.get(k) != v},
            },
        )
        return target, versioned


# --- files --------------------------------------------------------------------


def _clean_label(raw: Any, kind: str) -> str:
    label = re.sub(r"\s+", " ", str(raw or "")).strip()
    if kind == "answer_key" and not label:
        label = "Answer key"
    if not label:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"label": ["Give the paper a label, for example Set A."]},
        )
    if len(label) > LABEL_MAX:
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"label": [f"Use {LABEL_MAX} characters or fewer."]},
        )
    return label


def add_file(
    *, ctx, job: JobPost, upload, label: Any, kind: str, request=None
) -> tuple[Assessment, AssessmentFile, bool]:
    """Attach a PDF paper (labelled) or the answer key to the test set.

    ``(assessment, file, versioned)``. The test set must exist (max marks come first). A second
    answer key replaces the first. Labels are unique among a version's papers (ignoring case).
    """
    if kind not in ("paper", "answer_key"):
        raise ValidationFailed(
            "Please correct the highlighted fields.",
            field_errors={"kind": ["Choose paper or answer key."]},
        )
    _require(ctx, job, "assessments.manage")
    if kind == "answer_key":
        _require(ctx, job, "assessments.answer_key.view")
    if upload is None:
        raise ValidationFailed("Choose a PDF file.", field_errors={"file": ["Choose a PDF file."]})
    clean_label = _clean_label(label, kind)
    owner = PAPER_OWNER if kind == "paper" else KEY_OWNER
    data = upload.read(FILE_MAX_BYTES + 1)
    with transaction.atomic():
        locked_job = _lock_job(job.pk)
        current = current_assessment(locked_job)
        if current is None:
            raise StateNotAllowed("Set the maximum marks first, then add the papers.")
        # Checks that need no write come before the new version is made.
        siblings = list(current.files.all())
        if kind == "paper":
            papers = [f for f in siblings if f.kind == "paper"]
            if len(papers) >= MAX_PAPERS:
                raise Conflict(f"A test set can have at most {MAX_PAPERS} papers.")
            if any(f.label.casefold() == clean_label.casefold() for f in papers):
                raise ValidationFailed(
                    "Please correct the highlighted fields.",
                    field_errors={"label": [f"There is already a paper called {clean_label}."]},
                )
        document = storage.put_file(
            data=data,
            # The answer key is stored under a fixed name: its own name could hint at its content,
            # and the upload event (read by people without the key) records the file name.
            filename="answer-key.pdf" if kind == "answer_key" else (upload.name or "paper.pdf"),
            allowed={"pdf"},
            max_bytes=FILE_MAX_BYTES,
            owner_type=owner,
            company=locked_job.company,
            kind=kind,
            actor=ctx.actor,
            request=request,
        )
        target, versioned = _editable(locked_job, ctx, request, reason=f"{kind} added")
        assert target is not None
        if kind == "answer_key":
            for old in target.files.filter(kind="answer_key"):
                _remove_row(old, ctx, job=locked_job, request=request)
        item = AssessmentFile.objects.create(
            assessment=target,
            label=clean_label,
            kind=kind,
            document=document,
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
        storage.attach(
            [document.pk], owner_type=owner, owner_id=item.pk, company=locked_job.company
        )
        record_event(
            event_type="assessments.file.added",
            company=locked_job.company,
            subject=target,
            request=request,
            payload=_file_event_payload(
                kind, clean_label, document.original_filename, target.version_no
            ),
        )
        return target, item, versioned


def _file_event_payload(kind: str, label: str, filename: str, version_no: int) -> dict:
    """What a file event records. The answer key's label and file name stay out of events: the
    event log is read by people who may not see the key (L7)."""
    if kind == "answer_key":
        return {"kind": kind, "kind_label": "answer key", "label": "", "version_no": version_no}
    payload = {"kind": kind, "kind_label": "paper", "label": label, "version_no": version_no}
    if filename:
        payload["filename"] = filename
    return payload


def _remove_row(item: AssessmentFile, ctx, *, job: JobPost, request) -> None:
    payload = _file_event_payload(item.kind, item.label, "", item.assessment.version_no)
    item.delete()
    record_event(
        event_type="assessments.file.removed",
        company=job.company,
        subject=item.assessment,
        request=request,
        payload=payload,
    )


def remove_file(*, ctx, job: JobPost, file_id, request=None) -> tuple[Assessment, bool]:
    """Remove a paper or the answer key. On a scored set this creates the next version without it
    (the old version keeps its file)."""
    _require(ctx, job, "assessments.manage")
    with transaction.atomic():
        locked_job = _lock_job(job.pk)
        current = current_assessment(locked_job)
        item = current.files.filter(pk=file_id).first() if current else None
        if item is None:
            raise NotFound("We could not find that file.")
        if item.kind == "answer_key":
            _require(ctx, job, "assessments.answer_key.view")
        label, kind = item.label, item.kind
        target, versioned = _editable(locked_job, ctx, request, reason=f"{kind} removed")
        assert target is not None
        if versioned:  # the same file in the new version
            item = target.files.get(label=label, kind=kind)
        _remove_row(item, ctx, job=locked_job, request=request)
        return target, versioned


# --- cloning ------------------------------------------------------------------


def clone_test_set(*, source_job: JobPost, new_job: JobPost, ctx) -> None:
    """Job clone hook: the new job starts with version 1 of the source's latest test set."""
    source = current_assessment(source_job)
    if source is None or Assessment.objects.filter(job_post=new_job).exists():
        return
    with transaction.atomic():
        new = Assessment.objects.create(
            job_post=new_job,
            version_no=1,
            max_marks=source.max_marks,
            pass_marks=source.pass_marks,
            instructions=source.instructions,
            created_by=ctx.actor,
            updated_by=ctx.actor,
        )
        for item in source.files.select_related("document").order_by("created_at", "id"):
            AssessmentFile.objects.create(
                assessment=new,
                label=item.label,
                kind=item.kind,
                document=item.document,
                created_by=ctx.actor,
                updated_by=ctx.actor,
            )
        record_event(
            event_type="assessments.assessment.cloned",
            company=new_job.company,
            subject=new,
            payload={"source_job": str(source_job.pk), "version_no": 1},
        )
