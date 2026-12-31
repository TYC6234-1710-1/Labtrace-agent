import json
import os
from dataclasses import dataclass
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class ChatModel:
    base_url: str
    model: str
    api_key: str

    @classmethod
    def from_env(cls):
        url = os.environ.get("LABTRACE_MODEL_URL", "").strip()
        model = os.environ.get("LABTRACE_MODEL", "").strip()
        if not url and not model:
            return None
        parsed = urlsplit(url)
        if not model or parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.query or parsed.fragment:
            raise ValueError("请同时配置 LABTRACE_MODEL 和有效的 LABTRACE_MODEL_URL。")
        return cls(url.rstrip("/"), model, os.environ.get("LABTRACE_MODEL_KEY", ""))

    def json(self, instructions, payload):
        request = Request(
            self.base_url + "/chat/completions",
            data=json.dumps({
                "model": self.model,
                "messages": [
                    {"role": "system", "content": instructions + " 仅返回指定格式的 JSON 对象。"},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
            }, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"},
        )
        if self.api_key:
            request.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urlopen(request, timeout=35) as response:
                raw = json.loads(response.read(2_000_000))
            content = raw["choices"][0]["message"]["content"].strip()
            if content.startswith("```") and content.endswith("```"):
                content = content.split("\n", 1)[1].rsplit("\n", 1)[0]
            return json.loads(content)
        except (URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ModelError("模型请求失败或返回了无法解析的结果。") from exc
