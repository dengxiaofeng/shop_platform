from app import create_app
from app.celery_app import bind_flask_app, celery

flask_app = create_app()
bind_flask_app(flask_app)

import app.tasks  # noqa: E402,F401

__all__ = ["celery", "flask_app"]
