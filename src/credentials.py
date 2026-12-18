"""API 凭据与翻译偏好：读写 credentials.json。

为什么单独一个文件、单独一个位置（决策 6）
------------------------------------------
设置（settings.json）是**便携**的：放在 exe 同级，拷走整个目录就带走配置。
但凭据**绝不能便携**——便携目录会被整个压缩包发出去，Key 就跟着泄了
（而本项目要**打包分发 + 开源分享**）。

所以：
    settings.json     -> exe 同级（便携）
    credentials.json  -> %APPDATA%\\论文排版\\（仅本机，绝不随项目/仓库分发）

设计沿用 settings.py 的既有做法：
  * 容错：文件损坏 / 字段缺失 / 类型不对，一律回退默认值，绝不抛异常；
  * 原子写：先写 .tmp 再 os.replace；
  * 范围钳制：并发数、超时等数值都在安全区间内。

⚠️ 本文件产生的 credentials.json **必须**在 .gitignore 里（已加入）。
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

import config

# ------------------------------------------------------------ 厂商预设
# ⚠️ 只收录**已核对官方文档**的条目（见 docs/translate-design.md 待验证项 #2）。
# 未核实的厂商一律不写死，走「自定义」入口——预设写错会让开源用户第一步就失败。
# 其余兼容服务只要填 base_url + model 即可使用，不受此表限制。
PROVIDERS: dict[str, dict[str, str]] = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "note": "官方文档核对：base_url (OpenAI) = https://api.deepseek.com",
    },
    "dashscope": {
        "label": "通义千问（阿里云百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "note": "官方文档核对：兼容模式 base_url（华北2·北京）",
    },
    "custom": {
        "label": "自定义（任意 OpenAI 兼容服务）",
        "base_url": "",
        "model": "",
        "note": "自行填写 base_url（到 /v1 为止）与模型名；任何兼容服务均可",
    },
}

# 数值安全区间
WORKERS_RANGE = (1, 16)
TIMEOUT_RANGE = (10, 600)
RETRIES_RANGE = (0, 5)

DEFAULT_CREDENTIALS: dict[str, Any] = {
    "version": 1,
    "endpoints": [],          # [{"label","base_url","model","api_key","timeout"}]
    "active_provider": "deepseek",
    "translate": {
        "max_workers": 4,     # 分段并发上限
        "retries": 2,         # 单段重试次数
        "timeout": 120,       # 单请求超时（秒）
        "review_model": "",   # 多模型分工：审校用模型（空 = 不启用）
    },
}


def _clamp_int(v: Any, lo: int, hi: int, default: int) -> int:
    try:
        x = int(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _str(v: Any, default: str = "") -> str:
    return v if isinstance(v, str) else default


def _normalize(d: Any) -> dict:
    """补齐/纠错。任何情况下都不抛异常。"""
    src = d if isinstance(d, dict) else {}
    out = copy.deepcopy(DEFAULT_CREDENTIALS)

    eps = src.get("endpoints")
    clean: list[dict] = []
    if isinstance(eps, list):
        for e in eps:
            if not isinstance(e, dict):
                continue
            base = _str(e.get("base_url")).strip()
            model = _str(e.get("model")).strip()
            if not base or not model:
                continue   # 缺 base_url 或 model 的条目无意义，丢弃
            parts = urllib.parse.urlsplit(base)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                continue   # 只接受 http(s) 地址，避免 file:// 等被当成 API 端点
            clean.append({
                "label": _str(e.get("label")).strip() or model,
                "base_url": base,
                "model": model,
                "api_key": _str(e.get("api_key")).strip(),
                "timeout": _clamp_int(e.get("timeout"), *TIMEOUT_RANGE, 120),
            })
    out["endpoints"] = clean

    prov = _str(src.get("active_provider"), "deepseek")
    out["active_provider"] = prov if prov in PROVIDERS else "deepseek"

    tr = src.get("translate")
    tr = tr if isinstance(tr, dict) else {}
    out["translate"] = {
        "max_workers": _clamp_int(tr.get("max_workers"), *WORKERS_RANGE, 4),
        "retries": _clamp_int(tr.get("retries"), *RETRIES_RANGE, 2),
        "timeout": _clamp_int(tr.get("timeout"), *TIMEOUT_RANGE, 120),
        "review_model": _str(tr.get("review_model")).strip(),
    }
    return out


# ------------------------------------------------------------------ 路径
def path() -> Path:
    """凭据文件位置：**始终**在 %APPDATA%，绝不放进便携目录。"""
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / config.APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d / "credentials.json"


def appdata_dir() -> Path:
    """%APPDATA%\\论文排版\\（全局术语表也放这里）。"""
    p = path().parent
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ 读写
_cache: dict | None = None


def _read(p: Path) -> dict:
    if not p.exists():
        return copy.deepcopy(DEFAULT_CREDENTIALS)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # 损坏时备份，绝不因为凭据文件坏了让程序起不来
        try:
            p.replace(p.with_suffix(".json.bad"))
        except OSError:
            pass
        return copy.deepcopy(DEFAULT_CREDENTIALS)
    return _normalize(raw)


def get() -> dict:
    global _cache
    if _cache is None:
        _cache = _read(path())
    return copy.deepcopy(_cache)


def save(data: dict) -> dict:
    """原子写入。调用方传完整结构（或含 endpoints / translate 的部分）。"""
    global _cache
    norm = _normalize(data)
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    _cache = norm
    return copy.deepcopy(_cache)


def update(patch: dict) -> dict:
    """深合并式局部更新。"""
    cur = get()

    def merge(dst: dict, src: dict) -> dict:
        for k, v in (src or {}).items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            elif k in dst:
                dst[k] = v
        return dst

    return save(merge(cur, patch or {}))


# ------------------------------------------------------------------ 便捷
def endpoints() -> list[dict]:
    return get().get("endpoints") or []


def mask_key(key: str) -> str:
    """脱敏显示用：只留头尾，供界面显示「已保存」而不回传明文。"""
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return key[:4] + "*" * (len(key) - 8) + key[-4:]


def public_view() -> dict:
    """给前端的视图：**不含明文 Key**，只给脱敏串与是否已配置。"""
    d = get()
    eps = []
    for e in d.get("endpoints") or []:
        eps.append({
            "label": e.get("label", ""),
            "base_url": e.get("base_url", ""),
            "model": e.get("model", ""),
            "key_masked": mask_key(e.get("api_key", "")),
            "has_key": bool(e.get("api_key")),
            "timeout": e.get("timeout", 120),
        })
    return {
        "path": str(path()),
        "active_provider": d.get("active_provider", "deepseek"),
        "endpoints": eps,
        "translate": d.get("translate", {}),
        "providers": {
            k: {"label": v["label"], "base_url": v["base_url"],
                "model": v["model"], "note": v["note"]}
            for k, v in PROVIDERS.items()
        },
        "ranges": {
            "workers": list(WORKERS_RANGE),
            "timeout": list(TIMEOUT_RANGE),
            "retries": list(RETRIES_RANGE),
        },
    }


def build_pool(cfg: dict | None = None):
    """从凭据构造 KeyPool（延迟 import，避免与 pipeline 循环依赖）。"""
    from pipeline.translator import KeyPool, LlmEndpoint

    d = cfg or get()
    eps = [
        LlmEndpoint(
            base_url=e["base_url"], model=e["model"],
            api_key=e.get("api_key", ""), label=e.get("label") or e["model"],
            timeout=int(e.get("timeout", 120)),
        )
        for e in (d.get("endpoints") or [])
        if e.get("base_url") and e.get("model")
    ]
    if not eps:
        raise ValueError("尚未配置任何 API（请在设置里添加服务商与 Key）")
    return KeyPool(eps)
