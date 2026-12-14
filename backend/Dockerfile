ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 国内服务器可用腾讯云镜像：PIP_INDEX_URL=http://mirrors.tencentyun.com/pypi/simple
ARG PIP_INDEX_URL=https://pypi.org/simple
ARG PIP_TRUSTED_HOST=
COPY requirements.txt .
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} ${PIP_TRUSTED_HOST:+--trusted-host ${PIP_TRUSTED_HOST}} -r requirements.txt
COPY . .

EXPOSE 5000
# timeout 120s：AI 模型（翻译/识别）单次调用可超过默认 30s，避免 worker 被误杀
CMD ["gunicorn", "-b", "0.0.0.0:5000", "--workers", "2", "--timeout", "120", "--graceful-timeout", "30", "wsgi:app"]
