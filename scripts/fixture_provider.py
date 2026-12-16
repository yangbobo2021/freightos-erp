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
        body = answer(codec.loads(user["content"]), schema, system["content"])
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
    return completed(url, answer(context, schema, json["instructions"]))


def contextual(context, schema, system):
    assert set(context) == {"question", "options"}
    facts = codec.loads(system.split("Verified system context\n")[1].splitlines()[0])
    assert set(facts["tools"]) == set(schema["properties"]["tools"]["items"]["enum"])
    assert facts["now"].startswith(facts["today"]) and facts["weekday"] and facts["zone"]
    assert facts["user"] == "self"
    assert not {"name", "office", "history", "selected"} & set(facts)
    question = context["question"]
    if "topics" in facts:
        assert set(facts["topics"]) == set(schema["properties"]["topics"]["items"]["enum"])
        assert "explain_business" in facts["tools"]
        # Exercise both the correct plan and a valid response with an inapplicable read.
        if question == "账单复核是什么意思？":
            return dict(tools=["get_my_tasks"], topics=[], answer="", options=[])
        if question == "我想了解航空舱位申请的操作方法":
            assert "air.request" in facts["topics"] and "get_enquiries" not in facts["tools"]
            return dict(tools=["explain_business"], topics=["air.request"], answer="", options=[])
        tools = ["explain_business"]
        if "有多少" in question:
            tools.append("get_enquiries")
        return dict(tools=tools, topics=list(facts["topics"]), answer="", options=[])
    if question in ("你好", "我可以做什么？", "你能做什么？"):
        reply = conversation(context)
        return dict(tools=[], answer=reply["answer"], options=reply["options"])
    if question == "今天几月几号？":
        assert "my_open_work" not in facts
        tool = "get_business_calendar"
    elif question == "我是谁？":
        tool = "get_me"
    elif question in (
        "今天有哪些任务需要我跟踪处理？",
        "今天我的工作篮子里压了哪些活儿？",
        "未来三天我有哪些事情需要处理？帮我安排一下优先级。",
        "取消请假假设",
        "安排我未来三天的工作",
    ) or question.startswith("如果我 "):
        if question.startswith("如果我 "):
            assert facts["previous_plan"]["through"] and facts["constraints"]["away"]
        tool = "get_my_tasks"
    else:
        raise AssertionError("Unexpected contextual prompt")
    assert tool in facts["tools"]
    return dict(tools=[tool], answer="", options=[])


def answer(context, schema, instructions=""):
    if schema and "tools" in schema["properties"]:
        return contextual(context, schema, instructions)
    if set(context) == {"counts", "options"}:
        assert set(context["counts"]) == set(context["options"])
        assert all(type(v) is int and v > 0 for v in context["counts"].values())
        key = "away" if context["counts"].get("away") else next(iter(context["counts"]))
        return dict(focus=[key], reason="先与责任人核对时限和交接凭据。")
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
