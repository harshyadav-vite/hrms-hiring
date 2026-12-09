from django.urls import path

from apps.offers import letter_views, public_views, views

company_urlpatterns: list = [  # mounted at /api/v1/c/<slug:company>/
    path("offer-templates", views.TemplateListCreateView.as_view(), name="offers:templates"),
    path(
        "offer-templates/fields", views.TemplateFieldsView.as_view(), name="offers:template-fields"
    ),
    path("offer-templates/<uuid:id>", views.TemplateDetailView.as_view(), name="offers:template"),
    path(
        "offer-templates/<uuid:id>/check",
        views.TemplateCheckView.as_view(),
        name="offers:template-check",
    ),
    path(
        "offer-templates/<uuid:id>/preview",
        views.TemplatePreviewView.as_view(),
        name="offers:template-preview",
    ),
    path(
        "jobs/<uuid:job_id>/offer-template",
        views.JobOfferTemplateView.as_view(),
        name="offers:job-template",
    ),
    path(
        "applications/<uuid:id>/offer-letter/preview",
        letter_views.PreviewView.as_view(),
        name="offers:letter-preview",
    ),
    path(
        "applications/<uuid:id>/offer-letter/release",
        letter_views.ReleaseView.as_view(),
        name="offers:letter-release",
    ),
    path(
        "applications/<uuid:id>/offer-letters",
        letter_views.LettersView.as_view(),
        name="offers:letters",
    ),
    path(
        "offer-letters/<uuid:id>/revise",
        letter_views.ReviseView.as_view(),
        name="offers:letter-revise",
    ),
    path(
        "offer-letters/<uuid:id>/withdraw",
        letter_views.WithdrawView.as_view(),
        name="offers:letter-withdraw",
    ),
    path(
        "applications/<uuid:id>/hiring-record.pdf",
        letter_views.HiringRecordView.as_view(),
        name="offers:hiring-record",
    ),
]
global_urlpatterns: list = []  # mounted at /api/v1/
# mounted at /api/v1/public/: the candidate's own letter, never a template
public_urlpatterns: list = [
    path(
        "applications/<str:token>/offer",
        public_views.OfferSectionView.as_view(),
        name="offers:public-section",
    ),
    path(
        "applications/<str:token>/offer/pdf",
        public_views.OfferPdfView.as_view(),
        name="offers:public-pdf",
    ),
    path(
        "applications/<str:token>/offer/accept",
        public_views.AcceptView.as_view(),
        name="offers:public-accept",
    ),
    path(
        "applications/<str:token>/offer/decline",
        public_views.DeclineView.as_view(),
        name="offers:public-decline",
    ),
]
dev_urlpatterns: list = []  # mounted at /api/v1/dev/ (dev and e2e only)
