"""Form engine: one JSON schema, validated identically in the browser and on the server.

Public API (CONTRACTS section 7). Pure Python: nothing here imports Django or a model, so the
engine is importable and testable without a database. `validate_answers` returns error *codes*; use
`error_messages` to turn them into English. The shared test vectors in
`shared/form-engine-vectors/` are run by this package's tests and by the client's.
"""

from __future__ import annotations

from .answers import clean_answers, validate_answers, visible_question_ids
from .constants import ANSWER_CODES, SCHEMA_CODES
from .defaults import default_application_schema
from .logic import knockout_flags
from .messages import answer_message, error_messages
from .phone import normalize_phone
from .schema import validate_schema

__all__ = [
    "ANSWER_CODES",
    "SCHEMA_CODES",
    "answer_message",
    "clean_answers",
    "default_application_schema",
    "error_messages",
    "knockout_flags",
    "normalize_phone",
    "validate_answers",
    "validate_schema",
    "visible_question_ids",
]
