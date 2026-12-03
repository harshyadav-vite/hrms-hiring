"""Requisition workflow services: one module per action (create, update, submit, approve,
return, close). Views, bulk actions and the Excel import all go through these."""

from apps.requisitions.services.approve_requisition import approve_requisition
from apps.requisitions.services.close_requisition import close_requisition
from apps.requisitions.services.create_requisition import create_requisition
from apps.requisitions.services.return_requisition import return_requisition
from apps.requisitions.services.submit_requisition import submit_requisition
from apps.requisitions.services.update_requisition import RequisitionLocked, update_requisition

__all__ = [
    "RequisitionLocked",
    "approve_requisition",
    "close_requisition",
    "create_requisition",
    "return_requisition",
    "submit_requisition",
    "update_requisition",
]
