"""轻量运行日志（仿 SnowAir RunLog）：写到 %LocalAppData%\\轻译\\Logs\\QingYi-YYYY-MM-DD.log。"""
from __future__ import annotations

import os
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

_LOCK = threading.Lock()
_CLEANED_ONCE = False


def local_appdata() -> Path:
    """取本机 LocalAppData（登录时系统已解析重定向后的真实路径写入环境变量）。"""
    env = os.environ.get("LOCALAPPDATA")
    return Path(env) if env else (Path.home() / "AppData" / "Local")


def roaming_appdata() -> Path:
    env = os.environ.get("APPDATA")
    return Path(env) if env else (Path.home() / "AppData" / "Roaming")


LOG_DIR = local_appdata() / "轻译" / "Logs"


def _cleanup_old() -> None:
    try:
        cutoff = time.time() - 14 * 86400
        for f in LOG_DIR.glob("QingYi-*.log"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except Exception:
                pass
    except Exception:
        pass


def log(msg: str, level: str = "INFO") -> None:
    global _CLEANED_ONCE
    try:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{level}] {msg}\n"
        with _LOCK:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            if not _CLEANED_ONCE:
                _CLEANED_ONCE = True
                _cleanup_old()
            path = LOG_DIR / f"QingYi-{datetime.now():%Y-%m-%d}.log"
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass


def error(msg: str, exc: BaseException | None = None) -> None:
    if exc is not None:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip()
        log(f"{msg}: {exc}\n{tb}", "ERROR")
    else:
        log(msg, "ERROR")
