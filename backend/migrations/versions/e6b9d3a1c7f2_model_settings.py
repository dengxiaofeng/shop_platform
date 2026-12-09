"""model settings

Revision ID: e6b9d3a1c7f2
Revises: d5a7c2e8f1b3
Create Date: 2026-12-09 11:40:00.000000

新增视觉识别大模型的系统参数：服务商、模型、接口地址、密钥与生成参数。
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e6b9d3a1c7f2'
down_revision = 'd5a7c2e8f1b3'
branch_labels = None
depends_on = None


MODEL_SETTINGS = [
    ("ai.model.enabled", "CAST(0 AS JSON)", "启用模型识别（关闭时识别任务回退演示模式）"),
    ("ai.model.provider", "JSON_QUOTE('openai')", "模型服务商：openai / azure / dashscope / deepseek / ollama / custom"),
    ("ai.model.name", "JSON_QUOTE('gpt-4o')", "模型名称，如 gpt-4o、qwen-vl-max"),
    ("ai.model.base_url", "JSON_QUOTE('https://api.openai.com/v1')", "API Base URL，OpenAI 兼容接口"),
    ("ai.model.api_key", "JSON_QUOTE('')", "API 密钥，仅保存在服务端"),
    ("ai.model.vision", "CAST(1 AS JSON)", "启用图片视觉输入，关闭时仅文本识别"),
    ("ai.model.temperature", "CAST(0.2 AS JSON)", "生成温度 0–2，越高越随机"),
    ("ai.model.max_tokens", "CAST(2048 AS JSON)", "单次生成的最大输出 tokens"),
]


def upgrade():
    conn = op.get_bind()
    for key, value_expr, description in MODEL_SETTINGS:
        conn.execute(
            sa.text(
                "INSERT IGNORE INTO system_configs (config_key, `value`, description) "
                f"VALUES (:key, {value_expr}, :description)"
            ),
            {"key": key, "description": description},
        )


def downgrade():
    conn = op.get_bind()
    keys = [key for key, _, _ in MODEL_SETTINGS]
    conn.execute(
        sa.text("DELETE FROM system_configs WHERE config_key IN :keys").bindparams(
            sa.bindparam("keys", expanding=True)
        ),
        {"keys": keys},
    )
