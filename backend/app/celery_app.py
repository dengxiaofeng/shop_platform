from celery import Celery

from app.config import Config

celery = Celery(
    "shop_platform",
    broker=Config.CELERY_BROKER_URL,
    backend=Config.CELERY_RESULT_BACKEND,
)
celery.conf.update(
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    beat_schedule={
        # 每 30 秒扫描 scheduled_jobs，按 cron 投递到期任务（含小程序订单同步）
        "dispatch-scheduled-jobs": {
            "task": "app.tasks.dispatch_scheduled_jobs",
            "schedule": 30.0,
        },
    },
)


def bind_flask_app(app) -> None:
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask