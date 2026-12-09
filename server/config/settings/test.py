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
# Tests run inside one rolled-back transaction per test: counters must roll back with it, or they
# would leak between tests. The tests of the separate connection switch this back on themselves.
RATELIMIT_DB_ALIAS = "default"
LOG_FILE_DIR = ""  # tests never write log files
BROWSER_ORIGIN_GUARD = False
COOKIE_ORIGIN_CHECK = False  # tests that cover the check switch it on
