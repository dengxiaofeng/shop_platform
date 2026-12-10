from app.celery_app import celery
from app.tasks import orders, publishing, scheduler  # noqa: E402,F401 - 注册订单同步、挂售与定时调度任务


@celery.task(name="app.tasks.ping")
def ping():
    return "pong"
