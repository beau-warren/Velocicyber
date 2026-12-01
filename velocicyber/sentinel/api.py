"""CyberSeek reviews through the same verified confidential transport as coding."""

import json

import httpx

from velocicyber.providers.transport import validate_inference_url


class CyberSeekClient:
    last_prompt = None
    timings = None

    def __init__(self, settings, url):
        if settings is None or not url:
            raise ValueError("Start CyberSeek through /sentinel before requesting a review.")
        self.settings = settings
        self.url = validate_inference_url(url).rstrip("/")

    async def review(self, messages):
        return await self.review_action(messages)

    async def review_action(self, messages):
        self.last_prompt, self.timings = messages, None
        async with httpx.AsyncClient(timeout=180, trust_env=False, follow_redirects=False) as client:
            async with client.stream("POST", self.url + "/chat/completions", headers={
                "Authorization": "Bearer " + self.settings.require_secret("ADVERSARIAL_API"),
            }, json={"model": "adverserial/cyberseek", "messages": messages,
                     "max_tokens": 2048, "stream": False, "temperature": 0}) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 1024 * 1024:
                        raise ValueError("CyberSeek review exceeded the response size limit.")
        result = json.loads(body)
        choices = result.get("choices") or []
        if len(choices) != 1 or choices[0].get("finish_reason") != "stop":
            raise ValueError("CyberSeek did not return a complete review.")
        message = choices[0].get("message") or {}
        if message.get("tool_calls") or message.get("function_call"):
            raise ValueError("A sentinel review cannot execute tools.")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("CyberSeek returned no review text.")
        self.timings = {"usage": result.get("usage")}
        return content
