from .base import *  # noqa: F403

DEBUG = True
INSTALLED_APPS = [*INSTALLED_APPS, "drf_spectacular"]  # noqa: F405  (OpenAPI is dev only, C16)
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {"TITLE": "HRMS Hiring API", "VERSION": "0.1.0"}
