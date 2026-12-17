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


def goals(context, instructions):
    # Offline Playwright only. The independent live runner has no fixture transport.
    facts = codec.loads(instructions.split("Verified system context\n", 1)[1].splitlines()[0])
    assert {"terms", "paths", "actions", "tools", "previous_choices"} <= facts.keys()
    assert "office" not in facts and "history" not in facts
    q = context["question"]
    count = len(context["parts"])

    def item(kind, *keys, part=None, text=""):
        return dict(kind=kind, keys=list(keys), text=text, parts=part or list(range(1, count + 1)))

    options = []
    destinations = {
        "打开客户询价视图。": "rfqs",
        "打开单票业务视图。": "shipments",
        "打开空运订舱": "work.air-bookings",
        "请打开待询运价的客户询价": "rfqs.source",
        "切换到委托收件箱": "inbox",
    }
    if q in destinations:
        key = "view." + destinations[q]
        assert key in facts["views"]
        actions = [item("open", key)]
    elif q in ("你好", "我可以做什么？", "你能做什么？"):
        chat = conversation(dict(question=q, options=context["options"]))
        actions = [item("talk", text=chat["answer"])]
        options = chat["options"]
    elif q == "客户询价中“待询运价”，“待核对”是什么意思？":
        actions = [
            item("define", "rfq.source", "rfq.review", text="两者的区别是需求是否已经核对。")
        ]
    elif q == "待核对是什么意思？目前有多少这样的询价？哪些需要我今天优先处理？":
        actions = [
            item("define", "rfq.review", part=[1]),
            item("read", "get_enquiries", part=[2, 3]),
        ]
    elif q == "我想了解航空舱位申请的操作方法":
        actions = [item("define", "air.request", text="先确认申请和航司答复的区别。")]
    elif q == "账单复核是什么意思？":
        actions = [item("read", "get_my_tasks")]
    elif q == "只看空运出口":
        actions = [item("read", "read_report")]
    elif q == "我是谁？":
        actions = [item("read", "get_me")]
    elif q == "今天几月几号？":
        actions = [item("read", "get_business_calendar")]
    elif q in (
        "今天有哪些任务需要我跟踪处理？",
        "今天我的工作篮子里压了哪些活儿？",
        "未来三天我有哪些事情需要处理？帮我安排一下优先级。",
        "取消请假假设",
        "安排我未来三天的工作",
    ) or q.startswith("如果我 "):
        actions = [item("read", "get_my_tasks")]
    elif q == "比选有效运价如何在系统中操作？\n向供应商询价在系统中如何操作？":
        assert set(facts["paths"]) >= {"rfq.rates", "rfq.supplier"}
        actions = [
            item("how", "rfq.rates", part=[1], text="核对路线和计费方式后再选价。"),
            item(
                "how",
                "rfq.supplier",
                part=[2],
                text="已登记，邮件回执拟造凭证。",
            ),
        ]
    elif q == "这里的待询运价，需要怎么继续处理？是谁需要负责处理？":
        # Replay the previously incomplete plan, independently of the standard GLM gate.
        assert "get_work_responsibility" in facts["tools"]
        actions = [
            item("how", "rfq.rates", "rfq.supplier", part=[1]),
            item("inspect", "rfq.source", part=[2]),
        ]
    elif q == "第二个为什么看不到？":
        assert facts["previous_choices"] == ["rfq.rates", "rfq.supplier"]
        actions = [item("inspect", "rfq.supplier")]
    elif q == "替我准备后者的草稿，先不要联系。":
        choices = facts["previous_choices"]
        assert choices == ["rfq.rates", "rfq.supplier"]
        actions = [item("prepare", choices[1])]
    elif q == "我想先核对已有合同价。找船东拿价呢？":
        actions = [item("how", "rfq.rates", part=[1], text="确认装载单元匹配。")]
    else:
        raise AssertionError("Unknown offline case")
    return dict(goals=actions, options=options)


def answer(context, schema, instructions=""):
    if schema and "goals" in schema["properties"]:
        return goals(context, instructions)
    if schema and "observations" in context:
        return {
            key: ("复制后请人工核对，系统不会发信。" if key.endswith("_text") else True)
            for key in schema["properties"]
        }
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
