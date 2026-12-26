"""翻译服务：语种/方向判定、微软免费引擎、百度翻译开放平台与大模型 API。"""
from __future__ import annotations

import hashlib
import http.cookiejar
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

from config import CONFIG

# ---------------------------------------------------------------- 语种
LANGS: list[tuple[str, str]] = [
    ("auto", "自动检测"),
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁体中文"),
    ("en", "英语"),
    ("ja", "日语"),
    ("ko", "韩语"),
    ("ru", "俄语"),
    ("fr", "法语"),
    ("de", "德语"),
    ("es", "西班牙语"),
    ("pt", "葡萄牙语"),
    ("it", "意大利语"),
    ("ar", "阿拉伯语"),
    ("th", "泰语"),
    ("vi", "越南语"),
    ("id", "印尼语"),
    ("ms", "马来语"),
    ("tr", "土耳其语"),
    ("nl", "荷兰语"),
    ("pl", "波兰语"),
    ("uk", "乌克兰语"),
    ("fa", "波斯语"),
    ("hi", "印地语"),
]
LANG_LABEL = dict(LANGS)
TARGET_LANGS = [("auto", "自动（中英互译）")] + [(c, n) for c, n in LANGS if c != "auto"]

PROVIDERS: dict[str, tuple[str, str]] = {
    "microsoft": ("微软翻译", "免费 · 无需密钥"),
    "llm": ("大模型 API", "OpenAI 兼容接口"),
    "baidu": ("百度翻译开放平台", "使用你的 AppID / 密钥"),
}
PROVIDER_ORDER = ["microsoft", "llm", "baidu"]
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def provider_label(p: str) -> str:
    return PROVIDERS.get(p, (p, ""))[0]


def lang_name(code: str) -> str:
    if not code or code == "auto":
        return "自动检测"
    return LANG_LABEL.get(code, code)


def is_chinese(lang: str) -> bool:
    return bool(lang) and lang.lower().startswith("zh")


def base_code(lang: str) -> str:
    if not lang:
        return ""
    low = lang.lower()
    if low in ("zh-cn", "zh", "zh-hans", "zh_hans"):
        return "zh"
    if low in ("zh-tw", "zh-hant", "zh_hant", "zh-hk"):
        return "zh_hant"
    return low


# ---------------------------------------------------------------- 文字脚本判定
def _is_latin_accent(c: str) -> bool:
    o = ord(c)
    return (0x00C0 <= o <= 0x024F or 0x1E00 <= o <= 0x1EFF) and c.isalpha()


def count_scripts(text: str) -> dict:
    s = {"kana": 0, "hangul": 0, "han": 0, "cyr": 0, "lat": 0}
    for c in text:
        o = ord(c)
        if 0x3040 <= o <= 0x30FF:
            s["kana"] += 1
        elif 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF:
            s["hangul"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF:
            s["han"] += 1
        elif 0x0400 <= o <= 0x04FF:
            s["cyr"] += 1
        elif ("A" <= c <= "Z") or ("a" <= c <= "z"):
            s["lat"] += 1
    return s


def _letters(s: dict) -> int:
    return s["kana"] + s["hangul"] + s["han"] + s["cyr"] + s["lat"]


_EN_WORDS = set(
    """the an and are is was were be been being have has had do does did you your yours we our
    ours they their theirs he him his she her hers it its this that these those there here what
    which who whom whose where when why how to of in on at by for with from about as into like
    through after over between out against during without before under around among not or but
    if then than so because while just can could will would should may might must shall all any
    each every some such only also very too more most much many please thanks thank hello hi
    goodbye welcome sorry yes ok okay my good morning afternoon evening night day today tomorrow
    yesterday friend friends love need want know think make take get see say tell ask help work
    home time world life people man woman child one two three new use used using find found give
    give back after first well also way even because these those""".split()
)
_OTHER_LATIN = set(
    """hola que como estas estoy eres el la los las de del y en un una por para con se su sus lo al
    fue son pero mas muy este esta esto ese esa porque cuando donde quien tambien bien gracias
    buenos dias buenas tardes noches amigo amiga tengo tienes tiene vamos les des du et est sont
    pour dans qui sur pas au aux ce cette ces avec vous nous je tu il elle mais ou comment allez
    bonjour merci tres mon ton mes tes ses leur leurs etre avoir fait faire plus moins aussi comme
    tout tous toutes suis sommes der die das und ist ich nicht ein eine einen einem mit fur auf
    von zu den dem sich es als auch wie wir ihr sie er im bei nach aus um unter vor durch gegen
    werden wird wurde sind sein haben hat habe hast kann sehr gut danke bitte guten tag abend
    nacht hallo nur noch schon mal hier dort dieser diese dieses mein meine dein deine kein keine
    oder aber denn weil wenn geht ihnen uma uns umas os nao com em no na nos nas da dos foi ser
    estar sao coisa coisas boas muito muita obrigado obrigada ola bom boa tarde noite tudo nada
    tambem ja quando onde qual quais isso aquilo entao estou ik jij het een niet van dat zijn op
    te voor met maar ook aan dan geen kan moet wil hebben heeft worden wordt ben bent waren gaat
    gaan kom komen goedemorgen dank bedankt hoe wat waar wanneer waarom ciao sono come stai bene
    grazie buongiorno buonasera""".split()
)


def looks_like_english_latin(text: str) -> bool:
    for c in text:
        if _is_latin_accent(c) or c in "\u00bf\u00a1":
            return False
    en = other = 0
    for w in re.findall(r"[A-Za-z]+", text.lower()):
        if len(w) < 2:
            continue
        is_en = w in _EN_WORDS
        if is_en:
            en += 1
        elif w in _OTHER_LATIN:
            other += 1
    return en >= 1 and en > other


def detect_lang(text: str, latin_as_english: bool = False) -> str:
    s = count_scripts(text)
    n = _letters(s)
    if n <= 0:
        return ""
    if s["kana"] > 0:
        return "ja"
    if s["hangul"] > 0:
        return "ko"
    if s["cyr"] > 0 and s["cyr"] > s["lat"]:
        return "ru"
    if s["han"] * 2 >= n:
        return "zh-CN"
    if s["lat"] > 0:
        if latin_as_english or looks_like_english_latin(text):
            return "en"
        return ""
    return "zh-CN"


def lang_share(lang: str, text: str) -> float:
    s = count_scripts(text)
    n = _letters(s)
    if n <= 0:
        return 0.0
    if is_chinese(lang):
        return s["han"] / n
    if lang == "ja":
        return (s["kana"] + s["han"]) / n
    if lang == "ko":
        return s["hangul"] / n
    if lang == "ru":
        return s["cyr"] / n
    return s["lat"] / n


def is_zh_script_pair(src: str, tgt: str) -> bool:
    s, t = base_code(src), base_code(tgt)
    return s in ("zh", "zh_hant") and t in ("zh", "zh_hant") and s != t


def resolve_direction(src: str, tgt: str, text: str, assume_latin_english: bool = False,
                      keep_target: bool = False) -> tuple[str, str]:
    src = src or "auto"
    tgt = tgt or "auto"
    if src.lower() == "auto":
        d = detect_lang(text, assume_latin_english)
        if d:
            src = d
    else:
        if _letters(count_scripts(text)) >= 8 and lang_share(src, text) < 0.15:
            d = detect_lang(text, assume_latin_english)
            if d:
                src = d
    if tgt.lower() == "auto":
        if is_chinese(src):
            tgt = "en"
        else:
            tgt = "zh-CN"
    if not src or src.lower() == "auto":
        return "auto", tgt
    if not keep_target and src.lower() == tgt.lower() and lang_share(tgt, text) >= 0.85:
        tgt = "en" if is_chinese(tgt) else "zh-CN"
    return src, tgt


# ---------------------------------------------------------------- 结果与请求
@dataclass
class TResult:
    ok: bool = False
    text: str = ""
    provider: str = ""
    detected: str = ""
    error: str = ""
    partial: bool = False


@dataclass
class TRequest:
    text: str
    source: str = "auto"
    target: str = "auto"
    lock_target: bool = False
    provider: str = "microsoft"
    extra: dict = field(default_factory=dict)


class HttpResp:
    __slots__ = ("ok", "status", "body", "final_url", "error")

    def __init__(self, ok=False, status=0, body="", final_url="", error=""):
        self.ok = ok
        self.status = status
        self.body = body
        self.final_url = final_url
        self.error = error


def _friendly_net_error(e: Exception) -> str:
    msg = str(e)
    if isinstance(e, urllib.error.URLError):
        reason = e.reason
        msg = str(reason)
    low = msg.lower()
    if "timed out" in low or "timeout" in low:
        return "网络请求超时"
    if "refused" in low or "10061" in low:
        return "连接被拒绝"
    if "ssl" in low or "certificate" in low:
        return "SSL 证书校验失败"
    if "name or service" in low or "getaddrinfo" in low or "11001" in low:
        return "域名解析失败，请检查网络"
    if "tunnel" in low or "proxy" in low:
        return "代理连接失败"
    return f"网络请求失败：{msg[:80]}"


def _make_opener(host: str):
    cj = http.cookiejar.CookieJar()
    handlers: list = [urllib.request.HTTPCookieProcessor(cj)]
    if host in ("127.0.0.1", "localhost", "::1"):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def http_request(url: str, data: bytes | None = None, headers: dict | None = None,
                 timeout: float = 16.0, method: str | None = None) -> HttpResp:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
        opener = _make_opener(host)
        h = {"User-Agent": UA, "Accept": "*/*"}
        if headers:
            h.update(headers)
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            return HttpResp(True, r.status, raw.decode("utf-8", "replace"), r.geturl(), "")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return HttpResp(False, e.code, body, url, f"HTTP {e.code}")
    except Exception as e:
        return HttpResp(False, 0, "", url, _friendly_net_error(e))


# ---------------------------------------------------------------- 微软（Bing 翻译网页接口）
_bing_lock = threading.Lock()
_bing_creds: dict = {}
_bing_cj: http.cookiejar.CookieJar | None = None


def _bing_lang(lang: str, source: bool = False) -> str:
    if not lang or lang == "auto":
        return "auto-detect" if source else "zh-Hans"
    if lang == "zh-CN":
        return "zh-Hans"
    if lang == "zh-TW":
        return "zh-Hant"
    return lang


def _bing_fetch_creds(base: str) -> tuple[dict | None, str]:
    global _bing_cj
    _bing_cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_bing_cj))
    req = urllib.request.Request(
        base + "/translator",
        headers={
            "User-Agent": UA,
            "Accept": "application/json,text/plain,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        with opener.open(req, timeout=16) as r:
            web = r.read().decode("utf-8", "replace")
            final = r.geturl()
    except Exception as e:
        return None, _friendly_net_error(e)
    m = re.search(r'params_AbusePreventionHelper\s*=\s*\[\s*(\d+)\s*,\s*"([^"]+)"', web)
    ig = re.search(r'IG\s*:\s*"([^"]+)"', web)
    iid = re.search(r'data-iid\s*=\s*"([^"]+)"', web) or re.search(r'IID\s*:\s*"([^"]+)"', web)
    if not (m and ig and iid):
        return None, "无法解析 Bing 页面凭证（页面结构可能已变更）"
    pr = urllib.parse.urlparse(final)
    host = f"{pr.scheme}://{pr.netloc}"
    return {
        "host": host,
        "key": m.group(1),
        "token": m.group(2),
        "ig": ig.group(1),
        "iid": iid.group(1),
        "cj": _bing_cj,
        "ts": time.time(),
    }, ""


def _bing_translate_once(text: str, src: str, tgt: str, creds: dict) -> TResult:
    r = TResult(provider="microsoft")
    host = creds["host"]
    body = urllib.parse.urlencode({
        "text": text,
        "fromLang": _bing_lang(src, True),
        "to": _bing_lang(tgt),
        "token": creds["token"],
        "key": creds["key"],
    }).encode("utf-8")
    url = f"{host}/ttranslatev3?IG={urllib.parse.quote(creds['ig'])}&IID={urllib.parse.quote(creds['iid'])}"
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(creds["cj"]))
    req = urllib.request.Request(url, data=body, headers={
        "User-Agent": UA,
        "Accept": "application/json,text/plain,*/*;q=0.8",
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": host + "/translator",
        "Origin": host,
    })
    try:
        with opener.open(req, timeout=16) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except Exception as e:
        r.error = _friendly_net_error(e)
        return r
    if not raw.strip():
        r.error = "Bing 返回空响应（凭证可能过期）"
        return r
    try:
        arr = json.loads(raw)
        if not isinstance(arr, list) or not arr:
            r.error = "Bing 返回格式异常"
            return r
        obj = arr[0]
        if isinstance(obj, dict) and "statusCode" in obj:
            r.error = obj.get("errorMessage") or f"Bing 翻译失败（{obj.get('statusCode')}）"
            return r
        det = obj.get("detectedLanguage") or {}
        r.detected = str(det.get("language", ""))
        trans = obj.get("translations") or []
        if trans:
            r.text = str(trans[0].get("text", ""))
        r.ok = bool(r.text)
        if not r.ok:
            r.error = "Bing 返回空结果"
    except Exception:
        r.error = "Bing 返回格式异常"
    return r


def translate_microsoft(text: str, src: str, tgt: str) -> TResult:
    last = TResult(provider="microsoft", error="Bing 翻译失败")
    with _bing_lock:
        cached = dict(_bing_creds) if _bing_creds else None
    for base in ("https://cn.bing.com", "https://www.bing.com"):
        creds = cached
        if not creds:
            creds, err = _bing_fetch_creds(base)
            if not creds:
                last.error = err
                continue
            with _bing_lock:
                _bing_creds.clear()
                _bing_creds.update(creds)
        res = _bing_translate_once(text, src, tgt, creds)
        if res.ok:
            return res
        last = res
        with _bing_lock:
            _bing_creds.clear()
        cached = None
    return last


def split_text_chunks(text: str, max_chars: int) -> list[tuple[str, str]]:
    """长文本切块：优先换行，其次句末标点，最后硬切。返回 [(chunk, 结尾分隔符)]。"""
    out: list[tuple[str, str]] = []
    start = 0
    n = len(text)
    while start < n:
        if n - start <= max_chars:
            out.append((text[start:], ""))
            break
        limit = start + max_chars
        nl = text.rfind("\n", start, limit)
        if nl != -1 and nl >= start + max_chars // 4:
            out.append((text[start:nl], "\n"))
            start = nl + 1
            continue
        cut = -1
        for i in range(limit, start + max_chars // 4, -1):
            if text[i - 1] in "。！？；.!?;":
                cut = i
                break
        if cut == -1:
            cut = limit
        out.append((text[start:cut], ""))
        start = cut
    return out


def _strip_model_wrapper(text: str) -> str:
    t = text or ""
    if "</think>" in t:
        t = t.split("</think>", 1)[1]
    t = t.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*?)\n```$", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    return t


# ---------------------------------------------------------------- 百度翻译开放平台
_BAIDU_URL = "https://fanyi-api.baidu.com/api/trans/vip/translate"
_BAIDU_ERR = {
    "52001": "请求超时，请重试",
    "52002": "系统错误，请重试",
    "52003": "未授权用户，请检查 AppID 是否正确",
    "54000": "必填参数为空",
    "54001": "签名错误，请检查密钥是否正确",
    "54003": "访问频率受限，请降低调用频率",
    "54004": "账户余额不足",
    "54005": "长 query 请求频繁，请稍后重试",
    "58000": "客户端 IP 非法，请检查开放平台 IP 白名单设置",
    "58001": "译文语言方向不支持",
    "58002": "服务当前已关闭，请在百度翻译开放平台开启",
    "90107": "认证未通过或未生效",
}


def _baidu_lang(lang: str) -> str:
    if not lang or lang == "auto":
        return "auto"
    return {
        "zh-CN": "zh", "zh-TW": "cht", "ja": "jp", "ko": "kor", "fr": "fra", "es": "spa",
        "en": "en", "ru": "ru", "de": "de", "pt": "pt", "it": "it", "ar": "ar", "th": "th",
        "vi": "vi", "id": "id", "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk",
        "fa": "fa", "hi": "hi",
    }.get(lang, lang)


def translate_baidu(text: str, src: str, tgt: str, appid: str, secret: str) -> TResult:
    r = TResult(provider="baidu")
    appid = (appid or "").strip()
    secret = (secret or "").strip()
    if not appid or not secret:
        r.error = "未填写百度翻译开放平台 AppID / 密钥，请在「设置 → 翻译服务」中配置"
        return r
    out = ""
    for chunk, sep in split_text_chunks(text, 1800):
        salt = uuid.uuid4().hex[:16]
        sign = hashlib.md5((appid + chunk + salt + secret).encode("utf-8")).hexdigest()
        body = urllib.parse.urlencode({
            "q": chunk, "from": _baidu_lang(src), "to": _baidu_lang(tgt),
            "appid": appid, "salt": salt, "sign": sign,
        }).encode("utf-8")
        resp = http_request(_BAIDU_URL, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
        }, timeout=20)
        if not resp.ok:
            r.error = ("百度翻译请求失败：" + resp.error) if resp.error else f"百度翻译请求失败（HTTP {resp.status}）"
            return r
        try:
            j = json.loads(resp.body)
        except Exception:
            r.error = "百度翻译返回格式异常"
            return r
        if j.get("error_code"):
            code = str(j.get("error_code"))
            r.error = f"百度翻译：{_BAIDU_ERR.get(code, j.get('error_msg') or '未知错误')}（{code}）"
            return r
        items = j.get("trans_result") or []
        piece = "\n".join(str(it.get("dst", "")) for it in items)
        if not piece:
            r.error = "百度翻译返回空结果"
            return r
        if not r.detected and j.get("from"):
            r.detected = str(j.get("from"))
        out += piece + sep
    r.text = out
    r.ok = bool(out.strip())
    return r


# ---------------------------------------------------------------- 大模型 API（OpenAI 兼容）
def _llm_url(base_url: str) -> str:
    u = (base_url or "").strip().rstrip("/")
    if not u:
        return ""
    if u.endswith("/chat/completions"):
        return u
    return u + "/chat/completions"


def translate_llm(text: str, src: str, tgt: str, cfg: dict) -> TResult:
    r = TResult(provider="llm")
    base_url = (cfg.get("base_url") or "").strip()
    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    system_prompt = (cfg.get("system_prompt") or "").strip()
    if not base_url:
        r.error = "未填写大模型 API 地址（Base URL），请在「设置 → 翻译服务」中配置"
        return r
    if not model:
        r.error = "未填写大模型名称（Model）"
        return r
    url = _llm_url(base_url)
    tgt_name = lang_name(tgt)
    if src and src != "auto":
        head = f"将以下{lang_name(src)}文本翻译成{tgt_name}。"
    else:
        head = f"将以下文本翻译成{tgt_name}。"
    if "\n" in text:
        head += "保持原有分行与顺序，一行对一行。"
    head += "只输出译文，不要输出原文、解释、引号或 Markdown 代码块。"
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": head + "\n\n" + text})
    payload = json.dumps({
        "model": model, "messages": messages, "temperature": 0.2, "stream": False,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    resp = http_request(url, data=payload, headers=headers, timeout=60)
    if not resp.ok:
        msg = resp.error
        # 尽量从错误体里拿可读信息
        try:
            j = json.loads(resp.body)
            e = j.get("error")
            if isinstance(e, dict) and e.get("message"):
                msg = str(e["message"])
            elif isinstance(e, str):
                msg = e
            elif j.get("message"):
                msg = str(j["message"])
        except Exception:
            pass
        if resp.status == 401:
            msg = "API Key 无效或未授权：" + msg
        elif resp.status == 404:
            msg = "接口地址或模型不存在（HTTP 404）：" + msg
        r.error = "大模型 API 请求失败：" + msg
        return r
    try:
        j = json.loads(resp.body)
    except Exception:
        r.error = "大模型返回格式异常（非 JSON）"
        return r
    if isinstance(j, dict) and j.get("error"):
        e = j["error"]
        r.error = "大模型返回错误：" + (str(e.get("message")) if isinstance(e, dict) else str(e))
        return r
    try:
        content = j["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        content = _strip_model_wrapper(str(content or ""))
    except Exception:
        r.error = "大模型返回格式异常（缺少 choices[0].message.content）"
        return r
    r.text = content
    r.ok = bool(content.strip())
    if not r.ok:
        r.error = "大模型返回空结果"
    return r


# ---------------------------------------------------------------- 简体/繁体 字形转换
def map_zh_script(text: str, to_traditional: bool) -> str:
    if not text:
        return text
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.LCMapStringEx.restype = ctypes.c_int
        k32.LCMapStringEx.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_int,
            ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ]
        flags = 0x04000000 if to_traditional else 0x02000000
        n = k32.LCMapStringEx("zh-CN", flags, text, len(text), None, 0, None, None, None)
        if n <= 0:
            return text
        buf = ctypes.create_unicode_buffer(n + 1)
        n2 = k32.LCMapStringEx("zh-CN", flags, text, len(text), buf, n + 1, None, None, None)
        return buf.value if n2 > 0 else text
    except Exception:
        return text


# ---------------------------------------------------------------- 方向处理与回退链
def _letters_of(text: str) -> int:
    return _letters(count_scripts(text))


def translation_missing_chinese(source: str, translated: str, target: str) -> bool:
    if not is_chinese(target):
        return False
    if _letters(count_scripts(source)) == 0:
        return False
    return count_scripts(translated)["han"] == 0


def effective_direction(req: TRequest) -> tuple[str, str]:
    return resolve_direction(req.source, req.target, req.text, keep_target=req.lock_target)


def build_chain(preferred: str, src: str, tgt: str) -> list[str]:
    pref = preferred if preferred in PROVIDERS else "microsoft"
    if pref in ("baidu", "llm"):
        return [pref]
    return ["microsoft"]


def translate_once(req: TRequest, provider: str, src: str, tgt: str) -> TResult:
    cfg = CONFIG.data
    text = req.text
    if provider == "microsoft":
        return translate_microsoft(text, src, tgt)
    if provider == "baidu":
        b = cfg.get("baidu", {})
        return translate_baidu(text, src, tgt, b.get("appid", ""), b.get("secret", ""))
    if provider == "llm":
        return translate_llm(text, src, tgt, cfg.get("llm", {}))
    return TResult(provider=provider, error=f"未知翻译服务：{provider}")


def _chinese_heavy(text: str) -> bool:
    """中英混排时判断是否该按「中→外」翻：中文行占多，或汉字数达到拉丁字母的一半。"""
    s = count_scripts(text)
    han, lat = s["han"], s["lat"]
    if han <= 0:
        return False
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) > 1:
        zh_lines = sum(1 for l in lines if any("\u4e00" <= ch <= "\u9fff" for ch in l))
        other = len(lines) - zh_lines
        if zh_lines and zh_lines != other:
            return zh_lines > other
    return han >= lat * 0.5


def translate_text(req: TRequest) -> TResult:
    """完整翻译入口：定向 → 同语种处理 → 服务链（可在线程中调用）。"""
    raw_text = req.text
    text = raw_text.strip()
    if not text:
        return TResult(ok=True, text="", provider=req.provider)
    src, tgt = effective_direction(req)
    if (req.source or "auto") == "auto" and (req.target or "auto") == "auto":
        if src != "zh-CN" and _chinese_heavy(text):
            src, tgt = "zh-CN", "en"
    # 同语种：用户明确指定了与原文相同的目标语 → 原样返回
    if src != "auto" and src.lower() == tgt.lower():
        if not is_zh_script_pair(src, tgt):
            r = TResult(ok=True, text=raw_text, provider="—", detected=src)
            return r
    chain = build_chain(req.provider, src, tgt)
    last = TResult(provider=chain[0] if chain else req.provider, error="没有可用的翻译服务")
    for p in chain:
        res = translate_once(req, p, src, tgt)
        if res.ok and translation_missing_chinese(text, res.text, tgt):
            res.ok = False
            res.error = "翻译结果未包含目标文字"
        if res.ok:
            res.detected = res.detected or src
            return res
        last = res
    if not last.error:
        last.error = "翻译失败"
    return last


def translate_plain(text: str, source: str = "auto", target: str = "auto",
                    lock_target: bool = False) -> TResult:
    provider = CONFIG.get("default_provider", "microsoft")
    return translate_text(TRequest(text=text, source=source, target=target,
                                   lock_target=lock_target, provider=provider))


def test_provider(provider: str) -> TResult:
    """设置页「测试」：用固定短句验证服务是否可用。"""
    if provider == "baidu":
        b = CONFIG.get("baidu", {})
        return translate_baidu("Hello, world!", "en", "zh-CN", b.get("appid", ""), b.get("secret", ""))
    if provider == "llm":
        return translate_llm("Hello, world!", "en", "zh-CN", CONFIG.get("llm", {}))
    return translate_text(TRequest(text="Hello, world!", source="en", target="zh-CN",
                                   lock_target=True, provider=provider))
