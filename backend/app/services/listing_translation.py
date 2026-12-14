"""挂售内容 AI 翻译：把中文商品标题/规格/描述翻译为英文（复用系统 ai.model 配置）。"""

from __future__ import annotations

import json
import re
from typing import Any

from app.services.recognition import _post_chat, load_model_settings

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")

TRANSLATION_SYSTEM_PROMPT = (
    "你是 eBay 二手奢侈品 listing 翻译专家，把用户给出的中文商品信息翻译成地道、简洁的英文。"
    '只输出 JSON：{"translations": ["...", ...]}，数组长度与输入 texts 完全一致且顺序一一对应。'
    "品牌名保留拉丁原文；颜色、材质、规格使用 eBay item specifics 常用措辞"
    "（如 米色→Beige，荔枝纹皮革→Pebbled Leather，单手柄翻盖→Single Handle Flap）；"
    "标题类文本风格为电商标题（首字母大写，不用句号），描述类文本为完整英文句子；"
    "不添加解释，不改变原意，不输出中文。"
)


def _extract_translations(payload: dict[str, Any], expected: int) -> list[str]:
    try:
        message = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("模型没有返回翻译内容") from exc
    if isinstance(message, list):
        message = "".join(str(part.get("text") or "") for part in message if isinstance(part, dict))
    try:
        parsed = json.loads(str(message))
    except json.JSONDecodeError as exc:
        raise ValueError("模型翻译结果无法解析") from exc
    rows = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if not isinstance(rows, list) or len(rows) != expected:
        raise ValueError("模型翻译结果数量与输入不一致")
    return [str(row or "").strip() for row in rows]


def translate_texts(texts: list[str]) -> dict[str, str]:
    """批量翻译为英文，返回 {原文: 译文}。AI 未启用或失败时抛 ValueError。"""
    unique = list(dict.fromkeys(str(text or "").strip() for text in texts if str(text or "").strip()))
    if not unique:
        return {}
    settings = load_model_settings()
    if not settings["enabled"] or not settings["base_url"] or not settings["api_key"]:
        raise ValueError("AI 模型未启用或未配置")
    body = {
        "model": settings["name"],
        "temperature": 0.1,
        "max_tokens": settings["max_tokens"],
        # 推理型模型（如 qwen3.x）默认输出思考过程，翻译场景关闭以控制耗时
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": TRANSLATION_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"texts": unique}, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
    }
    # 翻译是挂售模版的增强步骤：限定 45s 内完成或失败，由调用方回退为不含翻译的 HTML，
    # 避免拖死 gunicorn worker（默认 30s）导致整个接口 500
    try:
        response = _post_chat(settings, body, timeout=45, max_attempts=1)
    except ValueError as exc:
        if "400" not in str(exc):
            raise
        body.pop("response_format", None)
        try:
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
        except ValueError as retry_exc:
            if "400" not in str(retry_exc) or "enable_thinking" not in body:
                raise
            body.pop("enable_thinking", None)
            response = _post_chat(settings, body, timeout=45, max_attempts=1)
    translations = _extract_translations(response, len(unique))
    return {
        source: target
        for source, target in zip(unique, translations)
        if target and not _CJK_RE.search(target)
    }
