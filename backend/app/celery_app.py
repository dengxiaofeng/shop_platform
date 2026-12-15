from celery import Celery
from celery.signals import worker_process_init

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


@worker_process_init.connect
def _reset_worker_db_pool(**_kwargs) -> None:
    """prefork 子进程不继承父进程创建的数据库连接池，避免跨进程共享 socket（MySQL 2006）。"""
    from app.tasks import context as task_context

    app = getattr(task_context, "_worker_app", None)
    if app is None:
        return
    try:
        from app.extensions import db

        with app.app_context():
            db.engine.dispose()
    except Exception:  # noqa: BLE001 - 重置失败不影响任务执行
        pass
    task_context._worker_app = None