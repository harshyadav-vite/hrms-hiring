from django.urls import path

from apps.requisitions import views

company_urlpatterns = [  # mounted at /api/v1/c/<slug:company>/
    path("requisitions", views.RequisitionListCreateView.as_view(), name="requisitions"),
    path("requisitions/export", views.RequisitionsExport.as_view(), name="requisitions-export"),
    path(
        "requisitions/bulk/approve",
        views.RequisitionBulkApproveView.as_view(),
        name="requisitions-bulk-approve",
    ),
    path(
        "requisitions/bulk/return",
        views.RequisitionBulkReturnView.as_view(),
        name="requisitions-bulk-return",
    ),
    path(
        "requisitions/<uuid:id>", views.RequisitionDetailView.as_view(), name="requisition-detail"
    ),
    path(
        "requisitions/<uuid:id>/submit",
        views.RequisitionSubmitView.as_view(),
        name="requisition-submit",
    ),
    path(
        "requisitions/<uuid:id>/approve",
        views.RequisitionApproveView.as_view(),
        name="requisition-approve",
    ),
    path(
        "requisitions/<uuid:id>/return",
        views.RequisitionReturnView.as_view(),
        name="requisition-return",
    ),
    path(
        "requisitions/<uuid:id>/close",
        views.RequisitionCloseView.as_view(),
        name="requisition-close",
    ),
    path(
        "requisitions/<uuid:id>/history",
        views.RequisitionHistoryView.as_view(),
        name="requisition-history",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
