"""``{% load hrms_format %}``: one set of formats for email, .ics, docx merges and PDFs."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django import template

from core import formatting

register = template.Library()


def _blank(value) -> bool:
    return value is None or value == ""


@register.filter(name="date")
def date_filter(value):
    return "" if _blank(value) else formatting.fmt_date(value)


@register.filter(name="date_long")
def date_long_filter(value):
    return "" if _blank(value) else formatting.fmt_date_long(value)


@register.filter(name="time12")
def time12_filter(value):
    return "" if _blank(value) else formatting.fmt_time(value)


@register.filter(name="datetime")
def datetime_filter(value):
    return "" if _blank(value) else formatting.fmt_datetime(value)


@register.filter(name="inr")
def inr_filter(value):
    if _blank(value):
        return ""
    try:
        return formatting.fmt_inr(Decimal(str(value)))
    except InvalidOperation:
        return str(value)
