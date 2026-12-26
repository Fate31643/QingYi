"""配置与本机历史存储（仿 SnowAir 布局）：

- 用户设置 config.json：默认 %AppData%\\轻译\\config.json；exe 同目录已存在 config.json 时走便携模式读写它。
- 本机数据 local.json：始终放 %AppData%\\轻译\\local.json（与 config 分离，不随同步盘/便携配置走），
  保存翻译历史等本机状态。
- 缓存：%LocalAppData%\\轻译\\Cache；日志：%LocalAppData%\\轻译\\Logs（runlog.py）；
  离线 OCR 插件释放目录：%AppData%\\轻译\\plugin。
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import threading
import time
from pathlib import Path

from runlog import local_appdata, roaming_appdata, log as runlog, error as runlog_error

APP_DIR_NAME = "轻译"


def base_dir() -> Path:
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def compute_paths(base: Path, roaming_base: Path, local_base: Path) -> dict:
    """纯函数计算路径布局（便于测试；不创建任何目录）。"""
    roaming_root = roaming_base / APP_DIR_NAME
    local_root = local_base / APP_DIR_NAME
    portable_cfg = base / "config.json"
    portable = portable_cfg.is_file()
    config_file = portable_cfg if portable else (roaming_root / "config.json")
    return {
        "portable": portable,
        "roaming_root": roaming_root,
        "local_root": local_root,
        "config_file": config_file,
        "local_file": roaming_root / "local.json",
        "cache_dir": local_root / "Cache",
        "plugin_dir": roaming_root / "plugin",
    }


BASE_DIR = base_dir()
_PATHS = compute_paths(BASE_DIR, roaming_appdata(), local_appdata())
PORTABLE = _PATHS["portable"]
ROAMING_ROOT = _PATHS["roaming_root"]
LOCAL_ROOT = _PATHS["local_root"]
CONFIG_FILE: Path = _PATHS["config_file"]
LOCAL_FILE: Path = _PATHS["local_file"]
CACHE_DIR: Path = _PATHS["cache_dir"]
PLUGIN_DIR: Path = _PATHS["plugin_dir"]

# 兼容旧引用名：DATA_DIR 现在指向配置文件所在目录（不再存历史与界面缓存）
DATA_DIR = CONFIG_FILE.parent
HISTORY_FILE = LOCAL_FILE


def _migrate_legacy() -> None:
    """把旧版「程序目录 data\\」里的 config.json / history.json 迁移到新位置（只复制不删旧文件）。"""
    old_dir = BASE_DIR / "data"
    try:
        old_cfg = old_dir / "config.json"
        if not PORTABLE and old_cfg.is_file() and not CONFIG_FILE.exists():
            CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(old_cfg), str(CONFIG_FILE))
            runlog(f"已迁移旧配置 {old_cfg} -> {CONFIG_FILE}")
        old_hist = old_dir / "history.json"
        if old_hist.is_file() and not LOCAL_FILE.exists():
            raw = json.loads(old_hist.read_text(encoding="utf-8-sig"))
            sessions = raw.get("sessions") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            LOCAL_FILE.parent.mkdir(parents=True, exist_ok=True)
            LOCAL_FILE.write_text(json.dumps({"history": {"sessions": sessions or []}}, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
            runlog(f"已迁移旧翻译历史 {old_hist} -> {LOCAL_FILE}")
    except Exception as e:
        runlog_error("迁移旧数据失败", e)


DEFAULT_PROMPT = "你是专业翻译引擎。只输出译文，不解释、不加引号、不添加原文没有的内容。"

DEFAULT_CONFIG = {
    "version": 1,
    "theme": "system",                 # system / light / dark
    "default_provider": "microsoft",   # microsoft / llm / baidu
    "source_lang": "auto",
    "target_lang": "auto",             # auto = 中英互译（中文→英文，其他→中文）
    "tray_click": "screenshot",        # settings / quick / selection_toggle / screenshot / none
    "baidu": {"appid": "", "secret": ""},
    "llm": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "system_prompt": DEFAULT_PROMPT,
        "preset": "deepseek",
    },
    "selection": {"enabled": True, "drag": True, "double_click": True},
    "hotkeys": {
        "screenshot": "F1",
        "quick_translate": "Alt+C",
        "screenshot_translate": "Alt+X",
        "screenshot_ocr": "Alt+S",
        "selection_toggle": "Alt+Q",
    },
    "quick": {"pinned": False, "history_open": False, "width": 380, "height": 520},
    "auto_start": False,
}

LLM_PRESETS = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"),
    "openai": ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    "qwen": ("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "zhipu": ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    "kimi": ("Kimi", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "siliconflow": ("硅基流动", "https://api.siliconflow.cn/v1", "Qwen/Qwen2.5-7B-Instruct"),
}


def _merge(dst: dict, src: dict) -> dict:
    out = copy.deepcopy(dst)
    for k, v in (src or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _atomic_write_json(path: Path, payload: dict, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=indent), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass


class Config:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.last_error = ""
        self._err_cb = None
        self.load()

    def set_error_callback(self, cb) -> None:
        self._err_cb = cb

    def load(self) -> None:
        with self._lock:
            try:
                raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
                if isinstance(raw, dict):
                    self.data = _merge(DEFAULT_CONFIG, raw)
                else:
                    self.data = copy.deepcopy(DEFAULT_CONFIG)
            except FileNotFoundError:
                self.data = copy.deepcopy(DEFAULT_CONFIG)
            except Exception as e:
                runlog_error(f"读取配置失败 {CONFIG_FILE}，使用默认配置", e)
                self.data = copy.deepcopy(DEFAULT_CONFIG)
            if self.data.get("default_provider") not in ("microsoft", "llm", "baidu"):
                self.data["default_provider"] = "microsoft"
            if self.data.get("tray_click") not in ("settings", "quick", "selection_toggle", "screenshot", "none"):
                self.data["tray_click"] = "screenshot"

    def save(self) -> bool:
        with self._lock:
            try:
                _atomic_write_json(CONFIG_FILE, self.data, indent=2)
                self.last_error = ""
                return True
            except Exception as e:
                self.last_error = str(e)
                runlog_error(f"配置写入失败 {CONFIG_FILE}", e)
                cb = self._err_cb
                if cb is not None:
                    try:
                        cb(self.last_error)
                    except Exception:
                        pass
                return False

    def get(self, path: str, default=None):
        cur = self.data
        for part in path.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, path: str, value, save: bool = True) -> bool:
        with self._lock:
            parts = path.split(".")
            cur = self.data
            for p in parts[:-1]:
                if not isinstance(cur.get(p), dict):
                    cur[p] = {}
                cur = cur[p]
            cur[parts[-1]] = value
            if save:
                return self.save()
            return True

    def update(self, mapping: dict, save: bool = True) -> bool:
        with self._lock:
            for k, v in mapping.items():
                self.set(k, v, save=False)
            if save:
                return self.save()
            return True


class History:
    """翻译历史：存 local.json 的 history 节，按会话保存，最新在前，最多 100 条会话。"""

    MAX_SESSIONS = 100

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.sessions: list[dict] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            try:
                raw = json.loads(LOCAL_FILE.read_text(encoding="utf-8-sig"))
                h = raw.get("history") if isinstance(raw, dict) else None
                ss = h.get("sessions") if isinstance(h, dict) else (h if isinstance(h, list) else None)
                if isinstance(ss, list):
                    self.sessions = [s for s in ss if isinstance(s, dict) and s.get("id")]
                else:
                    self.sessions = []
            except FileNotFoundError:
                self.sessions = []
            except Exception as e:
                runlog_error("读取本机历史 local.json 失败", e)
                self.sessions = []

    def save(self) -> bool:
        with self._lock:
            try:
                doc = {}
                try:
                    existing = json.loads(LOCAL_FILE.read_text(encoding="utf-8-sig"))
                    if isinstance(existing, dict):
                        doc = existing
                except Exception:
                    pass
                doc["history"] = {"sessions": self.sessions}
                _atomic_write_json(LOCAL_FILE, doc, indent=None)
                return True
            except Exception as e:
                runlog_error("本机历史写入失败", e)
                return False

    @staticmethod
    def new_session() -> dict:
        return {
            "id": "%X%X" % (int(time.time() * 1000), id(object()) & 0xFFFF),
            "title": "",
            "ts": int(time.time() * 1000),
            "messages": [],
        }

    def add_session(self, session: dict, front: bool = True) -> None:
        with self._lock:
            self.sessions = [s for s in self.sessions if s.get("id") != session["id"]]
            if front:
                self.sessions.insert(0, session)
            else:
                self.sessions.append(session)
            del self.sessions[self.MAX_SESSIONS:]
            self.save()

    def delete_session(self, sid: str) -> None:
        with self._lock:
            self.sessions = [s for s in self.sessions if s.get("id") != sid]
            self.save()

    def clear(self) -> None:
        with self._lock:
            self.sessions = []
            self.save()

    def get(self, sid: str) -> dict | None:
        for s in self.sessions:
            if s.get("id") == sid:
                return s
        return None


def reset_config() -> tuple[bool, str]:
    """重置用户配置（不动 local.json 翻译历史）；先备份 config.json.bak，再写入默认配置。

    便携模式下必须保留 config.json 文件本身，否则下次启动会掉回 %AppData%。
    """
    try:
        if CONFIG_FILE.exists():
            bak = CONFIG_FILE.with_name("config.json.bak")
            shutil.copy2(str(CONFIG_FILE), str(bak))
        _atomic_write_json(CONFIG_FILE, copy.deepcopy(DEFAULT_CONFIG), indent=2)
        CONFIG.load()
        runlog(f"配置已重置为默认值：{CONFIG_FILE}")
        return True, ""
    except Exception as e:
        runlog_error("重置配置失败", e)
        return False, str(e)


_migrate_legacy()
CONFIG = Config()
HISTORY = History()
