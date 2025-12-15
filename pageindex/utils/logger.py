"""JSONL 日志记录器

每次 log() 以 JSON Lines 追加写入磁盘，避免 O(m^2) 重写。
仅输出 .jsonl，不兼容旧 .json 格式。
"""

from __future__ import annotations

import json
import os
from datetime import datetime

from .pdf_utils import get_pdf_name


class JsonLogger:
    """JSONL 格式日志记录器。"""

    def __init__(self, file_path):
        pdf_name = get_pdf_name(file_path)
        current_time = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.filename = f"{pdf_name}_{current_time}.jsonl"
        os.makedirs("./logs", exist_ok=True)

    def log(self, level: str, message, **kwargs) -> None:
        entry = {
            "timestamp": datetime.now().isoformat(),
            "level": level,
        }

        if isinstance(message, dict):
            entry.update(message)
            entry.setdefault("message", message.get("message"))
        else:
            entry["message"] = str(message)

        if kwargs:
            entry["extra"] = kwargs

        line = json.dumps(entry, ensure_ascii=False)
        with open(self._filepath(), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def info(self, message, **kwargs):
        self.log("INFO", message, **kwargs)

    def error(self, message, **kwargs):
        self.log("ERROR", message, **kwargs)

    def debug(self, message, **kwargs):
        self.log("DEBUG", message, **kwargs)

    def exception(self, message, **kwargs):
        kwargs["exception"] = True
        self.log("ERROR", message, **kwargs)

    def _filepath(self) -> str:
        return os.path.join("logs", self.filename)
