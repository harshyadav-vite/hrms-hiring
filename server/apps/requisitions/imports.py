"""Excel import of requisitions (CONTRACTS 4.18, AS-15). Inserts **drafts** only.

Natural key: (department, role title, target joining), compared ignoring case for the title. A
row that already exists in any state, in the file or in the database, is skipped
(`SKIPPED_DUPLICATE`), never updated. Rows are created through ``create_requisition``, so every rule
of the API applies (F01 for replacements, budget order, openings) and the raiser is the person
importing. Nobody is notified and nothing is numbered: the raiser submits each draft.
"""

from __future__ import annotations

from apps.masters import selectors as masters
from apps.requisitions.models import Requisition
from apps.requisitions.services import create_requisition
from apps.requisitions.services._common import LIMITS
from core.errors import ValidationFailed
from core.importer import DuplicateRow, ImportColumn, ImportSpec

# The import reads every text cell as at most 500 characters (core.importer); the form allows more.
IMPORT_TEXT_MAX = 500
JUSTIFICATION_HELP = (
    f"Up to {min(IMPORT_TEXT_MAX, LIMITS['justification'])} characters in an import "
    f"(the form allows {LIMITS['justification']:,})"
)

# Service field name -> import column key, so errors land on the right column.
FIELD_TO_COLUMN = {
    "department": "departmentCode",
    "role_title": "roleTitle",
    "replacing_whom": "replacingWhom",
    "former_employee_name": "formerEmployeeName",
    "former_employee_id": "formerEmployeeId",
    "budget_min": "budgetMin",
    "budget_max": "budgetMax",
    "target_joining": "targetJoining",
}


def _department_codes(ctx) -> list[tuple[str, str]]:
    """(department id, code): the cell holds the code and ``clean_cell`` turns it into the id."""
    return [(str(d.pk), d.code) for d in masters.active_departments(ctx.company)]


def _title(row: dict) -> str:
    return " ".join(str(row.get("roleTitle") or "").split()).lower()


def natural_key(row: dict, ctx) -> tuple:
    return (str(row.get("departmentCode") or ""), _title(row), str(row.get("targetJoining") or ""))


def exists(key: tuple, ctx) -> bool:
    department, title, joining = key
    if not department:
        return False
    qs = Requisition.objects.filter(
        company=ctx.company, department_id=department, role_title__iexact=title
    )
    return (
        qs.filter(target_joining=joining).exists()
        if joining
        else qs.filter(target_joining__isnull=True).exists()
    )


def warn_row(row: dict, ctx) -> dict[str, list[str]]:
    """Former employee details on a row that is not a rehire are dropped on save: say so."""
    if (row.get("reason") or Requisition.REASON_NEW_ROLE) == Requisition.REASON_REHIRE:
        return {}
    message = "Ignored: only a rehire uses this."
    return {
        column: [message]
        for column in ("formerEmployeeName", "formerEmployeeId")
        if row.get(column)
    }


def commit_row(row: dict, ctx, batch):
    data = {
        "department": row.get("departmentCode"),
        "role_title": row.get("roleTitle"),
        "reason": row.get("reason") or Requisition.REASON_NEW_ROLE,
        "openings": row.get("openings") if row.get("openings") is not None else 1,
        "grade": row.get("grade") or "",
        "replacing_whom": row.get("replacingWhom") or "",
        "former_employee_name": row.get("formerEmployeeName") or "",
        "former_employee_id": row.get("formerEmployeeId") or "",
        "justification": row.get("justification") or "",
        "budget_min": row.get("budgetMin"),
        "budget_max": row.get("budgetMax"),
        "target_joining": row.get("targetJoining"),
    }
    if exists(natural_key(row, ctx), ctx):  # a row of an earlier file, or created a moment ago
        raise DuplicateRow
    try:
        return create_requisition(ctx, data, import_batch_id=batch.id)
    except ValidationFailed as exc:
        errors = {FIELD_TO_COLUMN.get(k, k): v for k, v in (exc.field_errors or {}).items()}
        raise ValidationFailed(exc.detail, field_errors=errors) from None


IMPORTS: list[ImportSpec] = [
    ImportSpec(
        entity="requisitions",
        scope="company",
        permission="requisitions.create",
        natural_key=natural_key,
        exists=exists,
        commit_row=commit_row,
        warn_row=warn_row,
        columns=[
            ImportColumn(
                "departmentCode",
                "Department code",
                "relation",
                required=True,
                help="The code of an active department, for example AUD",
                example="AUD",
                choices=lambda ctx: [(pk, code) for pk, code in _department_codes(ctx)],
            ),
            ImportColumn(
                "roleTitle", "Role title", "text", required=True, example="Audit Associate"
            ),
            ImportColumn(
                "reason",
                "Reason",
                "enum",
                help="New role (default), Replacement or Rehire. A replacement also needs grade, "
                "replacing whom and justification. A rehire needs the former employee's name "
                "and ID and a justification.",
                example="New role",
                choices=Requisition.REASON_CHOICES,
            ),
            ImportColumn(
                "openings", "Openings", "number", required=True, help="1 or more", example="2"
            ),
            ImportColumn("grade", "Grade or level", "text", example="L2"),
            ImportColumn("replacingWhom", "Replacing whom", "text", help="Only for a replacement"),
            ImportColumn(
                "formerEmployeeName", "Former employee name", "text", help="Only for a rehire"
            ),
            ImportColumn(
                "formerEmployeeId",
                "Former employee ID",
                "text",
                help="Only for a rehire. Keep this column formatted as text so leading zeros stay.",
                as_text=True,
            ),
            ImportColumn(
                "justification",
                "Justification",
                "text",
                help=JUSTIFICATION_HELP,
                example="New engagement",
            ),
            ImportColumn(
                "budgetMin",
                "Budget from (₹ per year)",
                "number",
                help="Whole rupees per year, no commas needed",
                example="400000",
            ),
            ImportColumn(
                "budgetMax",
                "Budget to (₹ per year)",
                "number",
                help="Not lower than the first budget",
                example="600000",
            ),
            ImportColumn(
                "targetJoining",
                "Target joining date",
                "date",
                help="DD-MM-YYYY",
                example="01-02-2027",
            ),
        ],
    )
]
