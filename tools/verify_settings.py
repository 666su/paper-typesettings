"""设置 / 主题链路的契约校验。

这个脚本专门防一类很难靠肉眼发现的 bug：
  * app.js 里 apiCall("xxx") 调了后端**不存在**的方法（运行时才炸，且只在那个按钮上炸）
  * app.js 里 $("some-id") 取的 ID 在 index.html 里**不存在**（静默拿到 null）
  * 强调色 key 前后端各写一份、改一边忘另一边（选了没反应）
  * CSS 里少定义了主题变量（切主题时某个角落不变色）

不启动 GUI 也能跑，适合每次改完 UI 立刻回归。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "ui"
sys.path.insert(0, str(ROOT / "src"))

from verifylib import API_CALL, strip_js_comments  # noqa: E402

import main  # noqa: E402
import settings  # noqa: E402

fails: list[str] = []


def chk(name: str, ok: bool, extra: str = "") -> None:
    print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f"  -> {extra}" if extra and not ok else ""))
    if not ok:
        fails.append(name)


html = (UI / "index.html").read_text(encoding="utf-8")
css = (UI / "style.css").read_text(encoding="utf-8")
js = (UI / "app.js").read_text(encoding="utf-8")

# 扫「枚举定义」时必须在**剥掉注释**的代码上做，否则注释里出现的
# `foo: { color: ...` 会被当成一个真实枚举项，造成"前后端不一致"的误报。
js_code = strip_js_comments(js)

api = main.Api()
# Api 的公开方法（不含下划线开头的内部方法）
backend = {n for n in dir(api) if not n.startswith("_") and callable(getattr(api, n))}

# ---------------------------------------------------------------- 1. API 契约
called = set(API_CALL.findall(js))
print("=== 1. 前端调用 vs 后端方法 ===")
missing = sorted(called - backend)
chk(f"app.js 调用的 {len(called)} 个 API 后端全都有", not missing, f"缺失: {missing}")

# ---------------------------------------------------------------- 2. 元素 ID
# ⚠️ 与 verify_ui.py 保持一致的口径：JS **运行时动态创建**的 id（如翻译进度条、
#    翻译报告）不属于静态 HTML，不应要求出现在 index.html 里。
#    本项目吃过「同一事实两处维护必然漂移」的亏，所以这里显式复用同一规则。
ids_in_html = set(re.findall(r'id="([^"]+)"', html))
ids_used = set(re.findall(r'\$\("([^"]+)"\)', js))
ids_created = set(re.findall(r'\.id\s*=\s*"([^"]+)"', js))
ids_used -= ids_created
ghost = sorted(ids_used - ids_in_html)
print("\n=== 2. app.js 取的 DOM ID ===")
chk(f"app.js 引用的 {len(ids_used)} 个 ID 在 index.html 里都存在", not ghost, f"不存在: {ghost}")

# ---------------------------------------------------------------- 3. 强调色
js_accents = set(re.findall(r'^\s*([a-z]+):\s*\{\s*color:', js_code, re.M))
print("\n=== 3. 强调色枚举 ===")
chk("前端 ACCENTS 与后端 settings.ACCENTS 完全一致",
    js_accents == set(settings.ACCENTS),
    f"前端={sorted(js_accents)} 后端={sorted(settings.ACCENTS)}")

# ---------------------------------------------------------------- 4. 配色预设
js_palettes = set(re.findall(r'^\s*([a-z]+):\s*"[^"]+",?\s*$', js_code, re.M))
css_palettes = set(re.findall(r':root\[data-palette="([a-z]+)"\]', css))
print("\n=== 4. 配色预设 ===")
chk("前端 PALETTE_LABELS 覆盖后端 PALETTES",
    set(settings.PALETTES) <= js_palettes, f"缺少: {sorted(set(settings.PALETTES) - js_palettes)}")
chk("每套配色在 CSS 里都有 data-palette 规则",
    set(settings.PALETTES) <= css_palettes, f"缺少: {sorted(set(settings.PALETTES) - css_palettes)}")

# ---------------------------------------------------------------- 5. 主题变量
print("\n=== 5. CSS 主题变量 ===")
for var in ("--bg", "--panel", "--text", "--muted", "--border", "--accent", "--ui-scale"):
    chk(f"CSS 定义了 {var}", var + ":" in css)
chk("CSS 有暗色模式规则", ':root[data-mode="dark"]' in css)
chk("字号用 rem（否则功能区字号调不动）",
    "font-size: calc(16px * var(--ui-scale" in css)

# ---------------------------------------------------------------- 6. 类名一致
print("\n=== 6. JS 生成的类名 CSS 里有对应样式（原先 .journal-btn / .page 就对不上）===")
for cls in ("journal-btn", "page-tag", "error-box", "swatch", "switch"):
    chk(f".{cls} 在 CSS 中有定义", f".{cls}" in css)

# ---------------------------------------------------------------- 7. 设置自身
print("\n=== 7. 设置模块 ===")
d = settings.get()
chk("默认主题为浅色", d["theme"]["mode"] == "light")
chk("默认强调色在枚举内", d["theme"]["accent"] in settings.ACCENTS)
chk("默认期刊在 JOURNALS 内", d["journal"] in __import__("config").JOURNALS)
chk("文档强调色默认全黑",
    all(v == "#000000" for v in d["document"]["colors"].values()),
    str(d["document"]["colors"]))
chk("预览自动刷新默认关闭", d["preview"]["auto_refresh"] is False)

print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过：{fails}")
    sys.exit(1)
print("[PASS] 设置 / 主题链路契约全部通过")
