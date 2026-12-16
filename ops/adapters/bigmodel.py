# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Zhipu standard Chat Completions transport, isolated from coding subscriptions."""

import json

import httpx

URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"


class Rejected(Exception):
    """Expose a fixed reason only. Provider error bodies can contain user content."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def reason(response):
    try:
        code = str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError, RecursionError):
        code = ""
    if code == "1315":
        return "key_type"
    if code == "1113":
        return "balance"
    if response.status_code == 401:
        return "authentication"
    if response.status_code == 403 or code in ("1211", "1212", "1221", "1222", "1311"):
        return "access"
    if response.status_code == 429:
        return "limit"
    if code == "1301":
        return "content"
    if response.status_code == 400:
        return "request"
    return "unavailable"


def payload(model, instructions, text, image, schema, *, bounded=False):
    if schema:
        instructions += (
            "\nReturn one JSON object only, with no markdown. Follow this JSON Schema exactly:\n"
            + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
        )
    content = (
        [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": image}},
        ]
        if image
        else text
    )
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": content},
        ],
        "max_tokens": 4096,
        "stream": False,
        **({"reasoning_effort": "low", "do_sample": False} if bounded else {}),
        **({"response_format": {"type": "json_object"}} if schema else {}),
    }


def usage(data, model):
    info = {"model": model}
    stats = data.get("usage")
    if isinstance(stats, dict):
        info["usage"] = {
            "input_tokens": stats.get("prompt_tokens"),
            "output_tokens": stats.get("completion_tokens"),
            "total_tokens": stats.get("total_tokens"),
            "input_tokens_details": stats.get("prompt_tokens_details"),
        }
    return info


def complete(post, *, key, model, instructions, text, image, schema, observe, pairs, bounded=False):
    if not key or model != "glm-5.3-flash":
        raise Rejected("access")
    response = post(
        URL,
        headers={"Authorization": f"Bearer {key}"},
        json=payload(model, instructions, text, image, schema, bounded=bounded),
        timeout=httpx.Timeout(65, connect=8),
        follow_redirects=False,
        trust_env=False,
    )
    if response.status_code != 200:
        raise Rejected(reason(response))
    data = response.json(object_pairs_hook=pairs)
    if not isinstance(data, dict) or data.get("error"):
        raise Rejected("invalid")
    if not isinstance(data.get("model"), str) or data["model"].lower() != model:
        raise Rejected("wrong_model")
    observe(usage(data, model))
    options = data.get("choices")
    if not isinstance(options, list) or len(options) != 1 or not isinstance(options[0], dict):
        raise Rejected("invalid")
    choice = options[0]
    if choice.get("finish_reason") in ("sensitive", "content_filter"):
        raise Rejected("content")
    if choice.get("finish_reason") != "stop":
        raise Rejected("incomplete")
    message = choice.get("message")
    if (
        not isinstance(message, dict)
        or message.get("role") != "assistant"
        or message.get("tool_calls")
        or message.get("refusal")
        or not isinstance(message.get("content"), str)
    ):
        raise Rejected("invalid")
    return message["content"]
