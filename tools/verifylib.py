"""校验脚本共用的预处理与断言工具。

为什么单独抽一个模块
-------------------
`verify_ui.py` 与 `verify_settings.py` 历史上各写一套「扫源码」的正则，口径不一致：

* 类名提取：一个先剥 CSS 注释、一个不剥；
* apiCall：一个 `([^"]+)`、一个 `([a-z_]+)`；
* 设置键：「源码文本里 in 一下」冒充「默认值里真有这个键」。

同一事实两处维护必然漂移，所以收敛到这里。

⚠️ 「源码文本包含」是**假通过的常见来源**：注释里写个字符串就能骗过检查。
   本模块的做法是——先在**剥掉注释**的代码上做文本匹配，
   而「某结构里有没有某键」这类问题一律**导入模块取真值**，不做文本匹配。
"""
from __future__ import annotations

import re

# CSS: /* ... */ （CSS 没有行注释）
_CSS_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)

# JS: 块注释用同样的写法；行注释**只剥整行**，
# 以免误伤字符串里的 "https://..." 这类内容。
_JS_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)
_JS_LINE = re.compile(r"^[ \t]*//.*$", re.MULTILINE)

# 前端调用后端方法的写法，全项目只此一份口径
API_CALL = re.compile(r'apiCall\(\s*"([^"]+)"')


def strip_css_comments(text: str) -> str:
    return _CSS_BLOCK.sub("", text)


def strip_js_comments(text: str) -> str:
    return _JS_LINE.sub("", _JS_BLOCK.sub("", text))


def leaf_keys(data, prefix: str = "") -> set[str]:
    """把嵌套 dict 摊平成点分键路径集合，如 {"theme.palette", ...}。

    用来回答「默认值里到底有没有这个键」——比在源码里 in 一下可靠得多。
    """
    out: set[str] = set()
    if not isinstance(data, dict):
        return out
    for k, v in data.items():
        path = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            out |= leaf_keys(v, path)
        else:
            out.add(path)
    return out


class Checks:
    """统一「检查 + 汇总 + 退出码」。

    旧脚本反复踩的坑：捕获异常后只 `print("[FAIL] ...")`，
    脚本**退出码仍为 0**——自动化里等于"绿着失败"。这里把退出码收口到一处。
    """

    def __init__(self, title: str = "") -> None:
        self.title = title
        self.fails: list[str] = []

    def chk(self, name: str, cond, detail: str = "") -> bool:
        ok = bool(cond)
        mark = "OK  " if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f"  -> {detail}" if detail and not ok else ""))
        if not ok:
            self.fails.append(name)
        return ok

    def fail(self, name: str, detail: str = "") -> None:
        self.chk(name, False, detail)

    def finish(self) -> int:
        print()
        if self.fails:
            print(f"[FAIL] {len(self.fails)} 项未通过：{self.fails}")
            return 1
        print(f"[PASS] {self.title}全部通过")
        return 0
