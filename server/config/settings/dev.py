from .base import *  # noqa: F403

DEBUG = True
AUTH_COOKIE_SECURE = False
INSTALLED_APPS = [*INSTALLED_APPS, "drf_spectacular"]  # noqa: F405  (OpenAPI is dev only, C16)
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "HRMS Hiring API",
    "VERSION": APP_VERSION,  # noqa: F405 (from base)
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}
