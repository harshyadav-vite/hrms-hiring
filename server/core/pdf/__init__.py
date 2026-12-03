"""PDF and Office tools (CONTRACTS section 4.24). Owned by U14, then U27.

    render_docx, docx_fields, docx_text, check_docx_safe     (``docx_tools``)
    docx_to_pdf                                              (``convert``: LibreOffice headless)
    merge_pdfs, pdf_text                                     (``pdf_tools``)

Nothing here imports an app. Errors are ``core.errors`` types with the codes ``DOCX_UNSAFE``,
``UNKNOWN_MERGE_FIELD`` and ``PDF_CONVERSION_FAILED``.
"""

from core.pdf.convert import docx_to_pdf
from core.pdf.docx_tools import check_docx_safe, docx_fields, docx_text, render_docx
from core.pdf.pdf_tools import merge_pdfs, pdf_text

__all__ = [
    "check_docx_safe",
    "docx_fields",
    "docx_text",
    "docx_to_pdf",
    "merge_pdfs",
    "pdf_text",
    "render_docx",
]
