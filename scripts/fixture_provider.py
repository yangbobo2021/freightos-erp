# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local Responses contract for the disposable Playwright server. No outbound requests."""

import json as codec

import httpx


def respond(url, *, json, headers, timeout):
    assert url == "https://api.openai.com/v1/responses"
    assert json["model"] == "offline-browser-fixture" and json["store"] is False
    assert len(json["input"]) == 1 and len(json["input"][0]["content"]) == 1
    context = codec.loads(json["input"][0]["content"][0]["text"])
    if set(context) == {"phrase", "fields"}:
        assert context["phrase"] == "含包装的重量"
        assert context["fields"]["weight"]["unit"] == "kg"
        assert all(set(meta) == {"title", "unit", "type"} for meta in context["fields"].values())
        schema = json["text"]["format"]["schema"]
        assert set(schema["properties"]["field"]["enum"]) == {*context["fields"], "unknown"}
        return completed(url, {"field": "weight"})
    assert set(context) in ({"source"}, {"text"})
    text = next(iter(context.values()))
    if "Portfold journey import" in text:
        raise httpx.ReadTimeout("Simulated offline provider")
    if "Portfold journey export" in text:
        # Misread the stated quantity. The signed attachment has a third value.
        quote = next(line.strip() for line in text.splitlines() if line.startswith("Packages:"))
        assert quote in ("Packages: 11", "Packages: 4")
        return completed(
            url,
            {
                "items": [
                    {"field": "packages", "value": "99", "quote": quote, "certainty": "explicit"}
                ]
            },
        )
    assert "本票装的是彩色样本" in text and "毛重：100 kg" in text
    body = {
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
    return completed(url, body)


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
