from app.services.recognition import _aspect_prompt_labels, parse_recognition_payload


def test_parse_recognition_payload_keeps_visible_facts_and_drops_unknowns():
    text = """```json
    {
      "title": "香奈儿 经典手袋 黑色",
      "brand": "Chanel",
      "category": "手袋",
      "series": "UNKNOWN",
      "model_name": "UNKNOWN",
      "article_no": "未知",
      "appearance": {
        "primary_color": {"value": "黑色", "basis": "visual"},
        "secondary_color": {"value": "金色", "basis": "inference"},
        "material": {"value": "UNKNOWN", "basis": "visual"},
        "size_mark": {"value": "25cm", "basis": "visual"}
      },
      "condition_grade": "近全新",
      "defects": [
        {"item": "四角磨损", "status": "观察到", "detail": "底角磨白"},
        {"item": "表面划痕", "status": "未见", "detail": null}
      ],
      "brand_evidence": {"logo_visible": true, "features": "扣件可见双 C"},
      "authenticity": "正品",
      "description": "UNKNOWN",
      "confidence": {"title": 0.93, "brand": 1.4, "color": 0.2}
    }
    ```"""
    parsed = parse_recognition_payload(text, evidence_image_id=7)
    fields = parsed["fields"]
    assert fields["title"]["value"] == "香奈儿 经典手袋 黑色"
    assert fields["title"]["confidence"] == 0.93
    assert fields["title"]["evidence_image_id"] == 7
    assert fields["brand"]["value"] == "Chanel"
    assert fields["brand"]["confidence"] is None
    assert fields["series"]["value"] is None
    assert fields["series"]["confidence"] == 0.2
    assert fields["color"]["value"] == "黑色"
    assert fields["color"]["source"] == "vision"
    assert fields["secondary_color"]["value"] == "金色"
    assert fields["secondary_color"]["source"] == "inference"
    assert fields["material"]["value"] is None
    assert fields["size_mark"]["value"] == "25cm"
    assert fields["condition_grade"]["value"] == "A"
    assert fields["defects"]["value"] == "四角磨损：底角磨白"
    assert fields["logo_visible"]["value"] == "可见"
    assert fields["description"]["value"]
    assert "Chanel" in fields["description"]["value"] or "香奈儿" in fields["description"]["value"]
    assert "图片展示" not in fields["description"]["value"]
    assert parsed["authenticity"] == "UNKNOWN"
    assert parsed["defects"][0] == {"item": "四角磨损", "status": "观察到", "detail": "底角磨白"}
    assert parsed["defects"][1]["status"] == "未见"
    assert all(item["status"] == "未检查" for item in parsed["defects"][2:])
    assert len(parsed["defects"]) == 10


def test_parse_recognition_payload_rewrites_image_caption_description():
    text = """{
      "title": "爱马仕 H 扣皮带",
      "brand": "Hermès",
      "category": "腰带",
      "series": "Constance",
      "model_name": "H Buckle Belt",
      "appearance": {
        "primary_color": {"value": "棕色", "basis": "visual"},
        "material": {"value": "皮革", "basis": "visual"},
        "structure": {"value": "针扣式", "basis": "visual"}
      },
      "condition_grade": "S",
      "defects": [{"item": "四角磨损", "status": "未见", "detail": null}],
      "description": "图片展示了一条卷曲放置的棕色皮革腰带，配有金色的H形金属扣头。",
      "confidence": {"title": 0.9}
    }"""
    parsed = parse_recognition_payload(text)
    description = parsed["fields"]["description"]["value"]
    assert description
    assert "图片展示" not in description
    assert "Hermès" in description or "爱马仕" in description
    assert "棕色" in description or "皮革" in description


def test_parse_recognition_payload_does_not_invent_a_title():
    parsed = parse_recognition_payload('{"brand":"Hermes","condition_grade":"95新","authenticity":"正品"}')
    assert parsed["fields"]["title"]["value"] is None
    assert parsed["fields"]["brand"]["value"] == "Hermes"
    assert parsed["fields"]["condition_grade"]["value"] is None
    assert parsed["authenticity"] == "UNKNOWN"
    assert all(item["status"] == "未检查" for item in parsed["defects"])


def test_parse_recognition_payload_keeps_only_requested_extra_aspects():
    text = """{
      "title": "Gucci Marmont 手袋",
      "extra_aspects": {
        "Bag Width": "25 cm",
        "Handle Style": "Top Handle",
        "Outer Material": "UNKNOWN",
        "Made In": ""
      }
    }"""
    parsed = parse_recognition_payload(
        text,
        aspects=["Bag Width", "Handle Style", "Outer Material", "Made In"],
    )
    # 只保留当前类目存在的属性，UNKNOWN 与空值不写入
    assert parsed["extra_aspects"] == {"Bag Width": "25 cm", "Handle Style": "Top Handle"}


def test_parse_recognition_payload_drops_aspects_when_category_missing():
    parsed = parse_recognition_payload('{"title":"香奈儿","extra_aspects":{"Bag Width":"25 cm"}}')
    assert parsed["extra_aspects"] == {}


def test_parse_recognition_payload_snaps_values_to_ebay_options():
    text = """{
      "extra_aspects": {
        "Closure": "抽绳",
        "Pattern": "绗缝",
        "Department": "women",
        "Bag Width": "约 30 厘米"
      }
    }"""
    aspects = [
        {"name": "Closure", "name_zh": "闭合方式", "values": [
            {"value": "Drawstring", "value_zh": "抽绳"},
            {"value": "Zipper", "value_zh": "拉链"},
        ]},
        {"name": "Pattern", "name_zh": "图案", "values": [
            {"value": "Quilted", "value_zh": "绗缝"},
            {"value": "Solid", "value_zh": "纯色"},
        ]},
        {"name": "Department", "name_zh": "适用人群", "values": [
            {"value": "Women", "value_zh": "女士"},
            {"value": "Men", "value_zh": "男士"},
        ]},
        {"name": "Bag Width", "name_zh": "包宽度", "values": []},
    ]
    parsed = parse_recognition_payload(text, aspects=aspects)
    # 中文/大小写/自由文本都对齐到 eBay 枚举值，无可选值时保留原文
    assert parsed["extra_aspects"] == {
        "Closure": "Drawstring",
        "Pattern": "Quilted",
        "Department": "Women",
        "Bag Width": "约 30 厘米",
    }


def test_parse_recognition_payload_accepts_chinese_aspect_keys():
    parsed = parse_recognition_payload(
        '{"extra_aspects":{"闭合方式":"Drawstring"}}',
        aspects=[{"name": "Closure", "name_zh": "闭合方式", "values": []}],
    )
    assert parsed["extra_aspects"] == {"Closure": "Drawstring"}


def test_parse_recognition_payload_drops_unmatched_text_for_enum_aspects():
    # 模型常把整段描述误填给 Size 等枚举属性：对不上枚举时丢弃，不写入
    text = '{"extra_aspects":{"Size":"软身结构，配皮穿链肩带，正面金属字母Logo"}}'
    parsed = parse_recognition_payload(
        text,
        aspects=[{"name": "Size", "name_zh": "尺寸", "values": [
            {"value": "Small", "value_zh": "小号"},
            {"value": "Medium", "value_zh": "中号"},
        ]}],
    )
    assert parsed["extra_aspects"] == {}


def test_parse_recognition_payload_keeps_raw_text_when_aspect_has_no_options():
    # 属性本身没有枚举值（可自定义填写，如包宽度）时保留模型原文
    parsed = parse_recognition_payload(
        '{"extra_aspects":{"Bag Width":"约 30 厘米"}}',
        aspects=[{"name": "Bag Width", "name_zh": "包宽度", "values": []}],
    )
    assert parsed["extra_aspects"] == {"Bag Width": "约 30 厘米"}


def test_parse_recognition_payload_separates_platform_prefixed_fields():
    parsed = parse_recognition_payload(
        '{"extra_aspects":{"fen95:123":"黑色","fen95:quality":"50",'
        '"wechat_mp:condition":"9.5","wechat_mp:spec:颜色":"黑色"}}',
        aspects=[
            {"name": "fen95:123", "name_zh": "95分颜色", "values": ["黑色", "白色"]},
            {"name": "fen95:quality", "name_zh": "95分成色", "values": [{"value": "50", "value_zh": "偶尔使用"}]},
            {"name": "wechat_mp:condition", "values": ["9.8", "9.5"]},
            {"name": "wechat_mp:spec:颜色"},
        ],
    )
    assert parsed["extra_aspects"] == {
        "fen95:123": "黑色",
        "fen95:quality": "50",
        "wechat_mp:condition": "9.5",
        "wechat_mp:spec:颜色": "黑色",
    }


def test_platform_free_text_requires_chinese_and_localizes_size_units():
    parsed = parse_recognition_payload(
        '{"extra_aspects":{"fen95:parts":"Dust bag","wechat_mp:spec:颜色":"Black",'
        '"wechat_mp:spec:尺寸":"25 cm","fen95:123":"黑色皮革"}}',
        aspects=[
            {"name": "fen95:parts"},
            {"name": "wechat_mp:spec:颜色"},
            {"name": "wechat_mp:spec:尺寸"},
            {"name": "fen95:123"},
        ],
    )
    assert parsed["extra_aspects"] == {
        "wechat_mp:spec:尺寸": "25 厘米",
        "fen95:123": "黑色皮革",
    }


def test_aspect_prompt_labels_include_size_grade_hint():
    labels = _aspect_prompt_labels([
        {"name": "Size", "name_zh": "尺寸", "values": [
            {"value": "Small", "value_zh": "小号"},
            {"value": "Medium", "value_zh": "中号"},
        ]},
        {"name": "Bag Width", "name_zh": "包宽度", "values": []},
    ])
    # Size 补充尺寸等级判断依据，避免模型因无法精确测量而返回 UNKNOWN
    assert "尺寸等级" in labels[0]
    assert "可选值：Small（小号）、Medium（中号）" in labels[0]
    assert "厘米" in labels[1]
    # 未知属性不加提示
    assert _aspect_prompt_labels([{"name": "Made In", "name_zh": "产地", "values": []}]) == ["Made In（产地）"]
