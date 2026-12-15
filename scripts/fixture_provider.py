# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local provider contracts for the disposable Playwright server. No outbound requests."""

import json as codec

import httpx


def conversation(context):
    assert set(context) == {"question", "options"}
    if context["question"] in (
        "今天有哪些任务需要我跟踪处理？",
        "今天我的工作篮子里压了哪些活儿？",
    ):
        assert "mine_due_all" in context["options"]
        return dict(kind="agenda", answer="", options=["mine_due_all"])
    assert "bills" in context["options"] and "volume" in context["options"]
    if context["question"] == "你好":
        return dict(
            kind="welcome",
            answer="你好！我是港序助手。这是离线测试回复。",
            options=["priorities", "volume"],
        )
    if context["question"] == "我可以做什么？":
        return dict(
            kind="welcome",
            answer="可以核对今天的待办、按运输方式查看票量，或查看账单。",
            options=["priorities", "volume", "bills"],
        )
    if context["question"] == "你能做什么？":
        raise httpx.ReadTimeout("Simulated timeout")
    raise AssertionError("Unexpected simulated question")


def respond(url, *, json, headers, timeout, **transport):
    if url == "https://open.bigmodel.cn/api/paas/v4/chat/completions":
        assert headers == {"Authorization": "Bearer local-glm-fixture"}
        assert transport == dict(trust_env=False, follow_redirects=False)
        assert json["model"] == "glm-5.3-flash" and json["stream"] is False
        assert json["response_format"] == {"type": "json_object"}
        system, user = json["messages"]
        assert system["role"] == "system" and user["role"] == "user"
        schema = codec.loads(system["content"].splitlines()[-1])
        body = answer(codec.loads(user["content"]), schema)
        return httpx.Response(
            200,
            json={
                "model": json["model"],
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": codec.dumps(body, ensure_ascii=False),
                        },
                    }
                ],
                "usage": {"prompt_tokens": 15, "completion_tokens": 6, "total_tokens": 21},
            },
        )
    assert url == "https://api.openai.com/v1/responses"
    assert json["model"] == "offline-browser-fixture" and json["store"] is False
    assert len(json["input"]) == 1 and len(json["input"][0]["content"]) == 1
    context = codec.loads(json["input"][0]["content"][0]["text"])
    schema = json["text"]["format"]["schema"]
    return completed(url, answer(context, schema))


def answer(context, schema):
    if set(context) == {"question", "options"}:
        return conversation(context)
    if set(context) == {"phrase", "fields"}:
        assert context["phrase"] == "含包装的重量"
        assert context["fields"]["weight"]["unit"] == "kg"
        assert all(set(meta) == {"title", "unit", "type"} for meta in context["fields"].values())
        assert set(schema["properties"]["field"]["enum"]) == {*context["fields"], "unknown"}
        return {"field": "weight"}
    assert set(context) in ({"source"}, {"text"})
    assert schema["required"] == ["items"]
    text = next(iter(context.values()))
    if "Portfold journey import" in text:
        raise httpx.ReadTimeout("Simulated offline provider")
    if "Portfold journey export" in text:
        # Misread the stated quantity. The signed attachment has a third value.
        quote = next(line.strip() for line in text.splitlines() if line.startswith("Packages:"))
        assert quote in ("Packages: 11", "Packages: 4")
        return {
            "items": [{"field": "packages", "value": "99", "quote": quote, "certainty": "explicit"}]
        }
    assert "本票装的是彩色样本" in text and "毛重：100 kg" in text
    return {
        "items": [
            {"field": "mode", "value": "air", "quote": "空运出口", "certainty": "explicit"},
            {"field": "weight", "value": "98", "quote": "毛重：100 kg", "certainty": "explicit"},
            {
                "field": "goods",
                "value": "彩色样本",
                "quote": "本票装的是彩色样本",
                "certainty": "explicit",
            },
            {"field": "volume", "value": "0.8", "quote": "体积：0.8 CBM", "certainty": "uncertain"},
            {
                "field": "shipper",
                "value": "Unsubstantiated value",
                "quote": "No such company",
                "certainty": "explicit",
            },
        ]
    }


def completed(url, body):
    return httpx.Response(
        200,
        request=httpx.Request("POST", url),
        json={
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": codec.dumps(body, ensure_ascii=False)}
                    ],
                }
            ],
        },
    )
