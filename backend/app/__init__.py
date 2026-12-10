import uuid

from flask import Flask, g, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from app.common.response import fail
from app.config import Config
from app.extensions import db, migrate

_HTTP_CODES = {
    400: 42200,
    401: 40100,
    403: 40300,
    404: 40400,
    405: 40500,
    409: 40900,
    422: 42200,
    429: 42900,
}


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.json.ensure_ascii = False

    db.init_app(app)
    migrate.init_app(app, db)
    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    from app import models  # noqa: F401
    from app.api import register_blueprints
    from app.commands import register_commands

    register_blueprints(app)
    register_commands(app)
    _register_hooks(app)
    _register_errors(app)
    _log_product_media_storage(app)
    return app


def _log_product_media_storage(app: Flask) -> None:
    with app.app_context():
        try:
            from app.services.product_media_storage import cos_is_configured, default_storage_driver

            app.logger.info(
                "商品图存储 driver=%s cos_configured=%s",
                default_storage_driver(),
                cos_is_configured(),
            )
        except Exception as exc:
            app.logger.warning("商品图存储配置未就绪: %s", exc)


def _register_hooks(app: Flask) -> None:
    from app.services.tracing import persist_api_trace, start_request_trace

    @app.before_request
    def begin_request():
        incoming = request.headers.get("X-Request-Id", "")
        g.request_id = incoming.strip() or uuid.uuid4().hex
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            g.idempotency_key = request.headers.get("Idempotency-Key")
        start_request_trace()

    @app.after_request
    def stamp_request_id(response):
        persist_api_trace(response)
        response.headers["X-Request-Id"] = getattr(g, "request_id", "")
        return response


def _register_errors(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def handle_http(err: HTTPException):
        status = err.code or 500
        if status == 404:
            return fail("接口不存在", _HTTP_CODES.get(status, status * 100), status)
        return fail(err.description or "请求错误", _HTTP_CODES.get(status, status * 100), status)

    @app.errorhandler(Exception)
    def handle_exception(err: Exception):
        if isinstance(err, HTTPException):
            return handle_http(err)
        app.logger.exception("unhandled error")
        db.session.rollback()
        return fail("服务器内部错误", 50000, 500)
