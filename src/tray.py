"""系统托盘：点 X 收进托盘，而不是直接退出。

为什么这么做
------------
用户原话：「我编辑半天，不小心给窗口叉掉了，可倒霉了」。
所以关闭按钮**不退出**，只把窗口隐藏到托盘；真退出走托盘右键菜单。
同时配合自动保存兜底——就算真退出了也丢不了内容。

⚠️ pywebview 的关闭事件语义**极易搞反**，这里钉死（已对源码核实）
--------------------------------------------------------------
`window.events.closing` 的所有处理函数返回值，由 `webview.event.Event.set()`
汇总成：

    false_values = [v for v in return_values if v is False]
    return len(false_values) != 0          # 有任何一个返回 False → 返回 True

而 GUI 层（platforms/winforms.py）：

    should_cancel = self.closing.set()     # True 表示取消关闭
    if should_cancel:
        args.Cancel = True

**结论：处理函数返回 `False` 表示「取消关闭」（窗口不关），
返回 `True` 或 None 表示「放行关闭」。与直觉相反。**

另一个坑：`window.destroy()` 内部走的是 `i.Close()`，
**会再次触发 closing 事件**。所以真退出前必须先置 `quitting` 标志，
否则会被自己的处理器拦下来，导致「点退出没反应」。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("paper-typesetter.tray")


def _fallback_image():
    """图标文件缺失时的兜底图标，免得托盘直接不可用。"""
    from PIL import Image

    return Image.new("RGBA", (64, 64), (59, 130, 246, 255))


class Tray:
    """托盘控制器。

    pystray 或 Pillow 不可用时**优雅降级**：on_closing 会放行关闭，
    程序仍能正常用，只是没有「缩到托盘」这个行为。
    """

    def __init__(self, window: Any, title: str, icon_path: Path | None = None):
        self.window = window
        self.title = title
        self.icon_path = icon_path
        self.quitting = False
        self._icon: Any = None
        self._notified = False

    # ------------------------------------------------------------ 关闭拦截
    def on_closing(self) -> bool:
        """返回 False = 取消关闭（改为隐藏）；返回 True = 放行关闭。"""
        if self.quitting:
            return True

        if self._icon is None:
            # 没有托盘图标还拦截的话，窗口会「关不掉也找不回」——必须放行。
            log.info("无托盘图标，放行关闭")
            return True

        try:
            self.window.hide()
        except Exception:
            log.exception("隐藏到托盘失败，放行关闭")
            return True

        self._notify_once()
        return False

    def _notify_once(self) -> None:
        """第一次缩到托盘时提示一次，免得用户以为程序没了。"""
        if self._notified or self._icon is None:
            return
        try:
            self._icon.notify("程序仍在后台运行，双击托盘图标可恢复窗口。", self.title)
            self._notified = True
        except Exception:
            # 通知失败无所谓，不影响托盘本身
            pass

    # ------------------------------------------------------------ 托盘动作
    def _show(self, icon: Any = None, item: Any = None) -> None:
        try:
            self.window.show()
        except Exception:
            log.exception("恢复窗口失败")

    def _quit(self, icon: Any = None, item: Any = None) -> None:
        self.quitting = True   # 必须先置位，否则 destroy 触发的 closing 会被拦下
        try:
            self.window.destroy()
        except Exception:
            log.exception("销毁窗口失败")
        finally:
            self._stop_icon()

    def _stop_icon(self) -> None:
        if self._icon is None:
            return
        try:
            self._icon.stop()
        except Exception:
            pass

    # ------------------------------------------------------------ 启动
    def start(self) -> bool:
        """创建并启动托盘图标（后台线程）。返回是否成功。"""
        try:
            import pystray
            from pystray import MenuItem as Item
        except ImportError:
            log.warning("未安装 pystray，跳过托盘（关闭按钮将直接退出）")
            return False

        try:
            from PIL import Image

            if self.icon_path and Path(self.icon_path).exists():
                image = Image.open(self.icon_path)
            else:
                log.warning("找不到图标 %s，使用兜底图标", self.icon_path)
                image = _fallback_image()
        except Exception:
            log.exception("加载托盘图标失败")
            return False

        try:
            menu = pystray.Menu(
                Item("显示主窗口", self._show, default=True),   # 双击托盘即触发
                pystray.Menu.SEPARATOR,
                Item("退出", self._quit),
            )
            self._icon = pystray.Icon("paper-typesetter", image, self.title, menu)
            # pystray 的 run() 会阻塞并自带消息循环，必须另起线程；
            # daemon=True 保证主程序退出时不会被它吊住。
            self._icon.run_detached()
            return True
        except Exception:
            log.exception("启动托盘失败")
            self._icon = None
            return False
