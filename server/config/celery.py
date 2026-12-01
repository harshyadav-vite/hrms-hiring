"""Celery app (CONTRACTS section 4.15). Redis is the broker only (A03).

Windows worker:  celery -A config worker -Q default,heavy,beat --pool=solo
Beat:            celery -A config beat   (DatabaseScheduler; rows come from ``sync_beat_schedules``)
"""

import os

from celery import Celery
from kombu import Queue

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("hrms")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.conf.task_queues = (Queue("default"), Queue("heavy"), Queue("beat"))
app.conf.task_default_queue = "default"
app.autodiscover_tasks()
