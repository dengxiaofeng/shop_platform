"""定时任务调度的 Celery 任务：扫描到期任务并执行。"""

from app.celery_app import celery
from app.services.scheduler import dispatch_due_jobs, execute_scheduled_job
from app.tasks.context import push_app_context


@celery.task(name="app.tasks.dispatch_scheduled_jobs")
def dispatch_scheduled_jobs():
    """beat 每 30 秒调用：把到期的 scheduled_jobs 投递到队列。"""
    ctx = push_app_context()
    try:
        return dispatch_due_jobs()
    finally:
        if ctx is not None:
            ctx.pop()


@celery.task(name="app.tasks.run_scheduled_job")
def run_scheduled_job(job_id, log_id):
    """执行一条已创建的调度日志（cron 或手动触发共用）。"""
    ctx = push_app_context()
    try:
        return execute_scheduled_job(job_id, log_id)
    finally:
        if ctx is not None:
            ctx.pop()
