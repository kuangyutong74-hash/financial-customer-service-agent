"""通过 Python 标准库调用 DeepSeek Chat Completions，无需安装 SDK。"""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.db import PROJECT_ROOT


DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


def read_local_config(path):
    """仅读取本项目需要的两项配置；不执行文件内容，不修改进程环境。"""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise ModelError("无法读取项目 .env，请检查文件权限和 UTF-8 编码。") from None
    values = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key not in ("DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


class ModelError(RuntimeError):
    """可展示给用户的错误，不包含密钥、请求头或服务端原始响应。"""


class DeepSeekClient:
    def __init__(self):
        local_config = read_local_config(DEFAULT_ENV_FILE)
        self.api_key = os.environ.get("DEEPSEEK_API_KEY", local_config.get("DEEPSEEK_API_KEY", "")).strip()
        self.model = os.environ.get("DEEPSEEK_MODEL", local_config.get("DEEPSEEK_MODEL", "deepseek-v4-flash")).strip()
        if not self.api_key:
            raise ModelError("尚未配置 DEEPSEEK_API_KEY，请在项目 .env 或本地环境变量中设置后启动。")
        if not self.model:
            raise ModelError("DEEPSEEK_MODEL 不能为空。")

    def complete(self, messages, tools):
        payload = {
            "model": self.model, "messages": messages, "tools": tools,
            "thinking": {"type": "disabled"}, "stream": False, "max_tokens": 1600,
        }
        request = Request(
            "https://api.deepseek.com/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.api_key},
            method="POST",
        )
        try:
            with urlopen(request, timeout=45) as response:
                result = json.load(response)
        except HTTPError as error:
            messages_by_status = {
                401: "API 密钥无效，请检查本地配置。", 402: "模型账户余额不足。",
                429: "模型请求过于频繁，请稍后重试。",
            }
            raise ModelError(messages_by_status.get(error.code, f"模型服务返回 HTTP {error.code}。")) from None
        except (URLError, TimeoutError, OSError):
            raise ModelError("模型网络请求失败或超时，请检查网络后重试。") from None
        except (ValueError, UnicodeError):
            raise ModelError("模型服务返回了无法解析的数据。") from None
        if (not isinstance(result, dict) or not isinstance(result.get("choices"), list)
                or not result["choices"] or not isinstance(result["choices"][0], dict)
                or not isinstance(result["choices"][0].get("message"), dict)):
            raise ModelError("模型响应缺少有效消息。")
        if result["choices"][0].get("finish_reason") == "length":
            raise ModelError("模型输出被截断，本轮未执行截断内容中的工具。")
        return result
