"""Hooks of the masters app into core registries (imported by ``MastersConfig.ready``)."""

from __future__ import annotations

from apps.masters import company_init
from core import registries

# Masters first: later initialisers (and the first people) may refer to departments.
registries.company_initialisers.register("masters", company_init.initialise, order=10)
