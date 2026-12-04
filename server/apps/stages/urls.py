from django.urls import path

from apps.stages import views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("stages", views.StageListCreateView.as_view(), name="stages:stages"),
    path("stages/<uuid:id>", views.StageDetailView.as_view(), name="stages:stage"),
    path(
        "stages/<uuid:id>/deactivate",
        views.StageDeactivateView.as_view(),
        name="stages:stage-deactivate",
    ),
    path(
        "stages/<uuid:id>/activate",
        views.StageActivateView.as_view(),
        name="stages:stage-activate",
    ),
    path("stage-templates", views.TemplateListCreateView.as_view(), name="stages:templates"),
    path("stage-templates/<uuid:id>", views.TemplateDetailView.as_view(), name="stages:template"),
    path(
        "jobs/<uuid:id>/stage-template",
        views.JobStageTemplateView.as_view(),
        name="stages:job-stage-template",
    ),
    path(
        "jobs/<uuid:id>/pipeline-columns",
        views.JobPipelineColumnsView.as_view(),
        name="stages:job-pipeline-columns",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
public_urlpatterns: list = []  # mounted at /api/v1/public/
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
