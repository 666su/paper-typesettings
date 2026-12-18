"""UI 契约校验：前端 JS 引用的 id / class 是否真的存在于 HTML / CSS。

为什么需要这个脚本
------------------
改界面时最容易犯、也最难靠肉眼发现的错，就是「类名/ID 对不上」：
JS 生成 `.journal-btn`，CSS 却写 `button.journal`；JS 造 `div.page`，
CSS 却写 `img.page`。这类错误**不会报任何异常**，只是样式静默失效。

（本项目历史上真的出现过这两处，所以固化成一个脚本防止回归。）

修订说明（变异测试驱动）
------------------------
* CSS 注释里为解释历史坑会提到旧类名，不剥注释既误报、也可能让本该失败的
  检查因注释里有同名类而误通过 —— 现统一走 `verifylib.strip_css_comments`。
* 「settings 默认值含 `dir`」原先是在 settings.py **源码文本**里 `in` 一下。
  变异测试把 `DEFAULTS` 里真实的 `dir` 键改名后，因为源码第 223 行还有
  `.get("dir")` 字样，该检查**依然报 OK** —— 典型的假通过。
  现改为**导入模块、摊平嵌套结构、检查真实键路径**。
* 删掉定义了却从未使用的 `tpl_ids`（死代码，模板 id 检查形同虚设）。

用 python tools/verify_ui.py 复跑。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from verifylib import API_CALL, Checks, leaf_keys, strip_css_comments

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "src" / "ui"
sys.path.insert(0, str(ROOT / "src"))

html = (UI / "index.html").read_text(encoding="utf-8")
js = (UI / "app.js").read_text(encoding="utf-8")
css = (UI / "style.css").read_text(encoding="utf-8")

# 剥掉 CSS 注释后再做类名提取：注释里为了解释历史坑会提到旧类名，
# 不剥既会造成误报，也会让「本该失败」的检查因注释里有同名类而误通过。
css_code = strip_css_comments(css)

c = Checks("UI 契约校验")

# ---------------------------------------------------------------- id 检查
html_ids = set(re.findall(r'\bid="([^"]+)"', html))
# JS 里用 $("x") 或 getElementById("x") 取的元素
js_ids = set(re.findall(r'\$\("([^"]+)"\)', js))
js_ids |= set(re.findall(r'getElementById\("([^"]+)"\)', js))

# JS **运行时动态创建**的 id（如翻译进度条/报告）不属于静态 HTML，
# 不应要求它们出现在 index.html 里。识别方式：该 id 同时被 JS 赋值创建。
# 变异测试意义：若把创建语句删掉，这个 id 会重新落回 missing_ids —— 报错是对的。
created_ids = set(re.findall(r'\.id\s*=\s*"([^"]+)"', js))
created_ids |= set(re.findall(r'createElement\([^)]*\)[\s\S]{0,200}?\.id\s*=\s*"([^"]+)"', js))
js_ids -= created_ids

missing_ids = sorted(js_ids - html_ids)
c.chk("JS 引用的 id 全部存在于 index.html", not missing_ids,
      "缺失: " + ", ".join(missing_ids))
print(f"       （JS 引用 {len(js_ids)} 个 id，HTML 定义 {len(html_ids)} 个）")

# ------------------------------------------------------------- class 检查
# CSS 里定义过的类（基于剥注释后的代码）
css_classes = set(re.findall(r'\.([A-Za-z][\w-]*)', css_code))

# JS 里通过 className / classList 用到的类
js_classes: set[str] = set()
for m in re.findall(r'className\s*=\s*"([^"]+)"', js):
    js_classes |= {x for x in m.split() if x}
for m in re.findall(r'classList\.(?:add|remove|toggle)\(\s*"([^"]+)"', js):
    js_classes.add(m)
for m in re.findall(r'b\.className\s*=\s*"([^"]+)"', js):
    js_classes |= {x for x in m.split() if x}

missing_cls = sorted(x for x in js_classes if x not in css_classes)
c.chk("JS 用到的 class 全部在 style.css 中有定义", not missing_cls,
      "未定义: " + ", ".join(missing_cls))

# HTML 里的类（排除纯结构性的）
html_classes: set[str] = set()
for m in re.findall(r'class="([^"]+)"', html):
    html_classes |= {x for x in m.split() if x}
missing_html_cls = sorted(x for x in html_classes if x not in css_classes)
c.chk("HTML 用到的 class 全部在 style.css 中有定义", not missing_html_cls,
      "未定义: " + ", ".join(missing_html_cls))

# ------------------------------------------------------- 已知错配回归保护
c.chk("不存在遗留的 button.journal 旧类名（应为 .journal-btn）",
      "button.journal" not in css_code)
c.chk("不存在遗留的 .page-label（JS 实际用 .page-tag）",
      ".page-label" not in css_code)

# ------------------------------------------------------------ 后端 API 对齐
main_py = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
api_methods = set(re.findall(r'^\s{4}def (\w+)\(self', main_py, re.M))
called = set(API_CALL.findall(js))
missing_api = sorted(called - api_methods)
c.chk("前端 apiCall 的方法后端都已实现", not missing_api,
      "缺失: " + ", ".join(missing_api))
print(f"       （前端调用 {len(called)} 个方法，后端 Api 有 {len(api_methods)} 个）")

# ------------------------------------------------------------ 设置键对齐
# 关键：**导入模块取真值**，不再拿源码文本糊弄
import settings as settings_mod  # noqa: E402

keys = leaf_keys(settings_mod.DEFAULTS)
for key in ("theme.palette", "theme.mode", "theme.accent", "theme.ui_scale",
            "editor.autosave_seconds", "preview.ppi", "preview.auto_refresh",
            "fonts.dir"):
    c.chk(f"settings.DEFAULTS 含键 `{key}`", key in keys)

sys.exit(c.finish())
