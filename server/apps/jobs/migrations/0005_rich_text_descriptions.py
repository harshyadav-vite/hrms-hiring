"""Job descriptions, responsibilities and requirements become sanitised HTML (unit U47).

Until now these three fields held plain text. The editor (unit U48) writes HTML, so every existing
non-empty value is turned into escaped paragraphs: ``<`` ``>`` ``&`` are escaped, a blank line
starts a new ``<p>``, a single line break becomes ``<br>``. Nothing else in the data changes.

* Idempotent: a value that already looks like HTML (starts with ``<p>``, ``<h3>``, ``<h4>``,
  ``<ul>`` or ``<ol>``, as editor output always does) is only passed through the sanitiser again, so running the step twice, or over rows the editor already wrote, changes nothing.
* ``bulk_update`` only touches the three columns, so ``updated_at`` stays as it was and a builder
  that is open keeps a valid copy. Runs in batches of 500 rows, in primary-key order.
* Reverse: HTML back to plain text (paragraphs separated by a blank line, ``<br>`` and list items
  by a line break). Formatting that plain text cannot hold (bold, headings, links) is lost on
  reverse; the text is not.
* Review trail: ``JobReview`` keeps no copy of these texts, so there is no snapshot to convert. The
  append-only event log keeps the before/after values it was written with and is left alone.
"""

import re

from django.db import migrations

BATCH = 500
FIELDS = ("description", "responsibilities", "requirements")


def _rows(JobPost):
    last = None
    while True:
        qs = JobPost.objects.order_by("pk")
        if last is not None:
            qs = qs.filter(pk__gt=last)
        batch = list(qs[:BATCH])
        if not batch:
            return
        yield batch
        last = batch[-1].pk


def _convert(JobPost, change):
    changed_total = 0
    for batch in _rows(JobPost):
        dirty = []
        for job in batch:
            touched = False
            for field in FIELDS:
                value = getattr(job, field) or ""
                if not value.strip():
                    continue
                new = change(value)
                if new != value:
                    setattr(job, field, new)
                    touched = True
            if touched:
                dirty.append(job)
        if dirty:
            JobPost.objects.bulk_update(dirty, list(FIELDS))
            changed_total += len(dirty)
    return changed_total


# The two steps import the *live* sanitiser (``core.html_sanitizer``) on purpose: a data step that
# turns text into "clean" HTML must use today's idea of clean, and ``text_to_html`` / ``html_to_text``
# are small and stable. If that module is ever reworked, re-run this file's tests.
_BLOCK_START = re.compile(r"\s*<(?:p|h3|h4|ul|ol)>")  # how editor output always begins


def to_html(apps, schema_editor):
    from core.html_sanitizer import sanitize_job_text, text_to_html

    def change(value: str) -> str:
        if _BLOCK_START.match(value):  # already rich text: only make sure it is clean
            return sanitize_job_text(value)
        return text_to_html(value)

    return _convert(apps.get_model("jobs", "JobPost"), change)


def to_text(apps, schema_editor):
    from core.html_sanitizer import html_to_text

    def change(value: str) -> str:
        return html_to_text(value) if value.lstrip().startswith("<") else value

    return _convert(apps.get_model("jobs", "JobPost"), change)


class Migration(migrations.Migration):
    dependencies = [("jobs", "0004_requisition_optional")]
    operations = [migrations.RunPython(to_html, to_text)]
