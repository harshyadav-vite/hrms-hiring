"""Hooks of the stages app into core registries (imported by ``StagesConfig.ready``)."""

from __future__ import annotations

from apps.stages import company_init
from core import registries

registries.company_initialisers.register("stages", company_init.initialise, order=20)
