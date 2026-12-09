"""Celery 任务的应用上下文辅助。

worker 子进程不一定经过 bind_flask_app（例如直接消费队列），
需要在任务内显式创建并压入 Flask 应用上下文。
"""

from flask import has_app_context

_worker_app = None


def push_app_context():
    if has_app_context():
        return None
    global _worker_app
    if _worker_app is None:
        from app import create_app

        _worker_app = create_app()
    ctx = _worker_app.app_context()
    ctx.push()
    return ctx
