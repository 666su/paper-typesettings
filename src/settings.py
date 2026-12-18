"""应用设置：读写 settings.json（默认 exe 同级，便携；不可写时退回 %APPDATA%）。

设计要点
--------
* **便携**：设置默认放 exe 同级，拷走整个目录就带走配置。
* **容错**：文件损坏 / 字段缺失 / 类型不对 / 数值越界，一律回退默认值——
  绝不因为设置文件的问题让程序起不来。用户手改坏了也要能开。
* **原子写**：先写同目录的 .tmp 再 os.replace，避免写一半崩溃留下坏文件。
* **单一来源**：界面主题、字号、ppi、自动保存间隔全部从这里出，
  后端（main.py）与前端（app.js）都不各自维护一份默认值。

注意：config.py **不能** import 本模块（会造成循环依赖），
所以这里单向 import config 取路径。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import config

# --- 可选项（前端设置面板按这些 key 渲染下拉/色块） ---
PALETTES = ("neutral", "sepia", "warm", "cool", "contrast")
MODES = ("light", "dark")
ACCENTS = ("blue", "teal", "violet", "orange", "magenta")

# --- 数值范围（clamp 用，防止手改出 --ppi 99999 这种事） ---
UI_SCALE_RANGE = (0.80, 1.40)
PPI_RANGE = (72, 300)
AUTOSAVE_RANGE = (0, 3600)

DEFAULTS: dict[str, Any] = {
    "version": 1,
    "theme": {
        "palette": "neutral",   # 基底配色
        "mode": "light",        # 明/暗（「夜间模式」开关就是切这个）
        "accent": "blue",       # 强调色
        "ui_scale": 1.0,        # 功能区文字大小倍率
    },
    "editor": {
        "autosave_seconds": 60,  # 0 = 关闭自动保存
    },
    "preview": {
        "ppi": 110,
        "auto_refresh": False,   # 默认关闭：打字时反复重编译会卡，需要一键可开
    },
    "fonts": {
        "dir": "",               # 用户自备字体目录（空 = 用随包 fonts/）
    },
    "document": {
        # 文档强调色：每类元素单独设色，默认全黑（不手动开就不变色）
        "colors": {
            "heading": "#000000",
            "section_number": "#000000",
            "link": "#000000",
            "caption": "#000000",
            "equation_number": "#000000",
        },
    },
    "journal": "ieee-trans",
}


# --------------------------------------------------------------------- 工具
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if x != x:  # NaN
        return default
    return max(lo, min(hi, x))


def _hex(v: Any, default: str) -> str:
    return v if isinstance(v, str) and _HEX.match(v) else default


def _fill(data: Any, defaults: dict) -> dict:
    """按默认值结构补齐缺失字段，类型不符则丢弃用户值。

    bool 要单独判：Python 里 isinstance(True, int) 为真，
    不特判的话 {"auto_refresh": 1} 会被当成合法布尔值放过。
    """
    src = data if isinstance(data, dict) else {}
    out: dict[str, Any] = {}
    for k, dv in defaults.items():
        v = src.get(k)
        if isinstance(dv, dict):
            out[k] = _fill(v, dv)
        elif isinstance(dv, bool):
            out[k] = v if isinstance(v, bool) else dv
        elif isinstance(dv, (int, float)):
            try:
                out[k] = float(v) if isinstance(dv, float) else int(v)
            except (TypeError, ValueError):
                out[k] = dv
        else:
            out[k] = v if isinstance(v, str) else dv
    return out


def _normalize(d: dict) -> dict:
    """枚举纠错 + 数值 clamp。任何一步都不能抛异常。"""
    th = d["theme"]
    th["palette"] = th["palette"] if th["palette"] in PALETTES else "neutral"
    th["mode"] = th["mode"] if th["mode"] in MODES else "light"
    th["accent"] = th["accent"] if th["accent"] in ACCENTS else "blue"
    th["ui_scale"] = round(_clamp(th["ui_scale"], *UI_SCALE_RANGE, 1.0), 2)

    d["editor"]["autosave_seconds"] = int(
        _clamp(d["editor"]["autosave_seconds"], *AUTOSAVE_RANGE, 60))
    d["preview"]["ppi"] = int(_clamp(d["preview"]["ppi"], *PPI_RANGE, 110))
    d["preview"]["auto_refresh"] = bool(d["preview"]["auto_refresh"])

    d["fonts"]["dir"] = str(d["fonts"]["dir"] or "")

    # 自定义期刊也允许作为设置值（下拉里会列出），不要误回退到默认刊
    custom_ids = {c.get("id") for c in config.custom_journals()}
    if d["journal"] not in config.JOURNALS and d["journal"] not in custom_ids:
        d["journal"] = config.DEFAULT_JOURNAL

    cols = d["document"]["colors"]
    for k, dv in DEFAULTS["document"]["colors"].items():
        cols[k] = _hex(cols.get(k), dv)
    return d


# --------------------------------------------------------------------- 路径
def _dir_writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(d), prefix=".wtest", delete=True):
            return True
    except OSError:
        return False


def _appdata_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / config.APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d / "settings.json"


def path() -> Path:
    """设置文件位置：优先 exe 同级（便携），不可写则退回 %APPDATA%。"""
    portable_dir = config.exe_dir()
    portable = portable_dir / "settings.json"
    if portable.exists() or _dir_writable(portable_dir):
        return portable
    return _appdata_path()


# --------------------------------------------------------------------- 读写
_cache: dict | None = None


def _read(p: Path) -> dict:
    if not p.exists():
        return copy.deepcopy(DEFAULTS)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # 文件损坏：备份一份再回默认值，不覆盖用户原文件之外的东西
        try:
            p.replace(p.with_suffix(".json.bad"))
        except OSError:
            pass
        return copy.deepcopy(DEFAULTS)
    return _normalize(_fill(raw, DEFAULTS))


def get() -> dict:
    """取当前设置（带缓存）。"""
    global _cache
    if _cache is None:
        _cache = _read(path())
    return copy.deepcopy(_cache)


def save(data: dict) -> dict:
    """原子写入并刷新缓存。"""
    global _cache
    norm = _normalize(_fill(data, DEFAULTS))
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    _cache = norm
    return copy.deepcopy(_cache)


def update(patch: dict) -> dict:
    """深合并式局部更新：只覆盖 patch 里出现的键。"""
    cur = get()

    def merge(dst: dict, src: dict) -> dict:
        for k, v in (src or {}).items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            elif k in dst:
                dst[k] = v
        return dst

    return save(merge(cur, patch or {}))


def reset() -> dict:
    """恢复默认设置。"""
    return save(copy.deepcopy(DEFAULTS))


def font_dir() -> Path | None:
    """用户自备字体目录（存在且有字体文件才返回）。"""
    raw = (get().get("fonts") or {}).get("dir") or ""
    if not raw:
        return None
    d = Path(raw)
    if d.is_dir() and (any(d.glob("*.ttf")) or any(d.glob("*.otf"))):
        return d
    return None
