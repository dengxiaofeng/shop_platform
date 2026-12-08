from celery import Celery

from app.config import Config

celery = Celery(
    "shop_platform",
    broker=Config.CELERY_BROKER_URL,
    backend=Config.CELERY_RESULT_BACKEND,
)
celery.conf.update(timezone="Asia/Shanghai", enable_utc=True, task_track_started=True)


def bind_flask_app(app) -> None:
    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask