"""Celery application configuration."""
from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "tracker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.webhook_tasks",
        "app.tasks.analysis_tasks",
        "app.tasks.sync_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,  # Ack only after the task completes
    worker_prefetch_multiplier=1,  # Fair distribution
    task_routes={
        "app.tasks.webhook_tasks.*": {"queue": "webhooks"},
        "app.tasks.analysis_tasks.*": {"queue": "analysis"},
        "app.tasks.sync_tasks.*": {"queue": "sync"},
    },
    beat_schedule={
        "reconcile-all-monitored-repositories": {
            "task": "app.tasks.sync_tasks.sync_all_repositories",
            "schedule": settings.SYNC_INTERVAL_MINUTES * 60.0,
        },
        "sync-official-program-websites": {
            "task": "app.tasks.sync_tasks.sync_official_websites",
            "schedule": settings.WEBSITE_SYNC_INTERVAL_HOURS * 3600.0,
        },
    },
)
