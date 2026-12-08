from flask import g, jsonify


def ok(data=None, message="ok", status=200):
    return jsonify(
        {
            "code": 0,
            "message": message,
            "data": data,
            "request_id": getattr(g, "request_id", None),
        }
    ), status


def fail(message, code, status, data=None):
    return jsonify(
        {
            "code": code,
            "message": message,
            "data": data,
            "request_id": getattr(g, "request_id", None),
        }
    ), status


def accepted(job_id):
    return ok({"job_id": job_id}, message="accepted", status=202)
