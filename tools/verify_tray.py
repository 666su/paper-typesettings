"""托盘与关闭行为校验。

为什么单独写这个脚本
--------------------
「点 X 收进托盘」整条链路依赖一个**反直觉**的约定：pywebview 的
`events.closing` 处理函数**返回 False 才表示「取消关闭」**。

我第一次读源码时就理解反了（以为 return True 是取消）。这类约定
一旦被「顺手改对」改坏，表现是「点 X 直接退出、托盘白做」——
而且不会报任何错误。

所以这里做两件事：
  1. 拿**真实的 pywebview Event 类**跑一遍，把返回值语义钉死；
  2. 顺带断言 winforms 侧仍然是 `should_cancel -> args.Cancel = True`
     这个配对——两边任一方改了，测试立刻红。

用法：python tools/verify_tray.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

fails: list[str] = []


def chk(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'OK  ' if cond else 'FAIL'}] {name}" + (f"  -> {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


# ============================================================ 1. 语义钉死
print("\n[1] pywebview closing 事件语义（反直觉，重点保护）")

import webview  # noqa: E402
from webview.event import Event  # noqa: E402


class _FakeWin:
    pass


def _set_with(fn):
    ev = Event(_FakeWin(), True)   # should_lock=True，与 window.py 里一致
    ev += fn
    return ev.set()


# Event.set() 返回 True  =>  winforms 里 should_cancel=True => args.Cancel=True => 取消关闭
chk("处理函数返回 False  => set() 为 True（= 取消关闭，留住窗口）",
    _set_with(lambda: False) is True)
chk("处理函数返回 True   => set() 为 False（= 放行关闭）",
    _set_with(lambda: True) is False)
chk("处理函数不返回值    => set() 为 False（= 放行关闭）",
    _set_with(lambda: None) is False)

# 源码级断言：pywebview 升级后若改动任一侧，这里会立刻失败
ev_src = (Path(webview.__file__).parent / "event.py").read_text(encoding="utf-8")
wf_src = (Path(webview.__file__).parent / "platforms" / "winforms.py").read_text(encoding="utf-8")
chk("event.py 仍是 `return len(false_values) != 0`",
    "return len(false_values) != 0" in ev_src,
    "pywebview 可能改了语义，需重新核对 tray.py")
chk("winforms.py 仍是 `should_cancel = self.closing.set()`",
    "should_cancel = self.closing.set()" in wf_src)
chk("winforms.py 仍是取消时置 args.Cancel = True",
    "args.Cancel = True" in wf_src)

# ============================================================ 2. 托盘行为
print("\n[2] Tray.on_closing 行为")

from tray import Tray  # noqa: E402


class FakeWindow:
    def __init__(self):
        self.hidden = 0
        self.shown = 0
        self.destroyed = 0

    def hide(self):
        self.hidden += 1

    def show(self):
        self.shown += 1

    def destroy(self):
        self.destroyed += 1


class BadWindow(FakeWindow):
    """hide() 一定失败，用来验证兜底放行；并记录是否**真的**调到了 hide()。"""

    def __init__(self):
        super().__init__()
        self.hide_calls = 0

    def hide(self):
        self.hide_calls += 1
        raise OSError("模拟隐藏失败")


class FakeIcon:
    """假托盘图标，只记账，绝不真的去建系统托盘。"""

    def __init__(self):
        self.notified = 0
        self.stopped = 0

    def notify(self, *a, **k):
        self.notified += 1

    def stop(self):
        self.stopped += 1


def make_tray(window, with_icon=True):
    """⚠️ 必须显式装 `_icon`，否则测的根本不是主路径。

    旧版写的是 `Tray(w, "论文排版", None)` 且从未 `start()`，于是 `_icon` 恒为
    `None`，一路命中 tray.py 里「无托盘图标 -> 放行关闭」的降级分支。后果有三：

    1. 「未退出时返回 False」这条主路径断言**必然失败**；
    2. 「隐藏失败时仍返回 True」看起来通过，其实**根本没走到 `hide()`**——
       它是被前面的降级分支提前 return 掉的（假通过）；
    3. 「窗口未被销毁」「_show 能恢复窗口」在错误前提下平凡为真。

    变异测试实测：`无 _icon` -> 返回 True / hide 调用 0 次；
    `有 _icon` -> 返回 False / hide 调用 1 次。
    """
    t = Tray(window, "论文排版", None)
    if with_icon:
        t._icon = FakeIcon()
    return t


print("  -- 主路径：有托盘图标（真实使用路径）--")
w = FakeWindow()
t = make_tray(w, with_icon=True)

chk("未退出时：返回 False（取消关闭）", t.on_closing() is False)
chk("未退出时：窗口被隐藏", w.hidden == 1, f"hidden={w.hidden}")
chk("未退出时：窗口未被销毁", w.destroyed == 0, f"destroyed={w.destroyed}")
chk("首次缩进托盘提示一次", t._icon.notified == 1, f"notified={t._icon.notified}")

t.on_closing()
chk("再次关闭不重复提示", t._icon.notified == 1, f"notified={t._icon.notified}")

# 显示/隐藏
t._show()
chk("托盘「显示主窗口」能恢复窗口", w.shown == 1, f"shown={w.shown}")

# 真退出：quitting=True 后必须放行，否则「点退出没反应」
t.quitting = True
chk("已退出时：返回 True（放行关闭）", t.on_closing() is True)

print("  -- 降级路径：没有托盘图标 --")
w2 = FakeWindow()
t2 = make_tray(w2, with_icon=False)
chk("无图标时返回 True（放行）——否则窗口会藏起来又找不回", t2.on_closing() is True)
chk("无图标时不隐藏窗口", w2.hidden == 0, f"hidden={w2.hidden}")

print("  -- 隐藏失败 --")
bw = BadWindow()
tb = make_tray(bw, with_icon=True)   # 必须带图标，否则走不到 hide()
chk("隐藏失败时仍返回 True（避免窗口关不掉）", tb.on_closing() is True)
chk("隐藏失败时**确实**调用过 hide()（证明测到了目标代码）",
    bw.hide_calls == 1, f"hide_calls={bw.hide_calls}")

print("  -- 真退出链路（先置 quitting 再 destroy）--")
w3 = FakeWindow()
t3 = make_tray(w3, with_icon=True)
t3._quit()
chk("_quit 置位 quitting（否则 destroy 触发的 closing 会被自己拦下）", t3.quitting is True)
chk("_quit 销毁窗口", w3.destroyed == 1, f"destroyed={w3.destroyed}")
chk("_quit 停掉托盘图标", t3._icon.stopped == 1, f"stopped={t3._icon.stopped}")

# ============================================================ 3. 图标
print("\n[3] 图标资源")

import config  # noqa: E402

icon = config.icon_path()
chk("config.icon_path() 能找到 assets/app.ico", icon is not None and icon.exists(),
    f"返回 {icon}")
if icon:
    from PIL import Image
    im = Image.open(icon)
    sizes = set(im.info.get("sizes", []))
    chk("ico 含 16x16（托盘必须）", (16, 16) in sizes, f"实际 {sorted(sizes)}")
    chk("ico 含 256x256（exe 属性页）", (256, 256) in sizes)
    chk("ico 至少 5 个尺寸", len(sizes) >= 5, f"实际 {len(sizes)}")

# ============================================================ 4. 构建配置
print("\n[4] 打包配置（托盘能否进包）")

bat = (ROOT / "build.bat").read_text(encoding="utf-8", errors="replace")
# 去掉 REM 注释行再判断，否则注释里提到 PIL 会误报
bat_code = "\n".join(l for l in bat.splitlines() if not l.strip().upper().startswith("REM"))
chk("build.bat 不再排除 PIL（否则 pystray 静默失效）",
    "--exclude-module PIL" not in bat_code)
chk("build.bat 显式声明 pystray._win32 隐藏导入",
    "--hidden-import pystray._win32" in bat_code)
chk("build.bat 指定了 exe 图标",
    '--icon "assets\\app.ico"' in bat_code or "--icon" in bat_code)
chk("build.bat 打包前会生成图标",
    "make_icon.py" in bat_code)

req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
chk("requirements 含 pystray", "pystray" in req)
chk("requirements 含 pillow", "pillow" in req.lower())

# ============================================================ 结果
print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过")
    sys.exit(1)
print("[PASS] 托盘与关闭行为校验全部通过")
