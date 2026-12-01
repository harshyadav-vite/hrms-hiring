from .base import *  # noqa: F403

INSTALLED_APPS = [*INSTALLED_APPS, "core.tests"]  # noqa: F405  (test-only models)

ENVIRONMENT = "test"
IS_PROD = False
DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
MAIL_TRANSPORT = "locmem"
LOG_FILE_DIR = ""  # tests never write log files
BROWSER_ORIGIN_GUARD = False
COOKIE_ORIGIN_CHECK = False  # tests that cover the check switch it on
