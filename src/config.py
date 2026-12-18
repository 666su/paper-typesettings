"""全局配置与路径解析。

同时兼容两种运行方式：
  * 开发态：直接 python src/main.py
  * 打包态：PyInstaller 生成的 论文排版.exe（onedir / onefile）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "论文排版"
APP_VERSION = "0.1.0"

# --------------------------------------------------------------------------
# 期刊注册表
# --------------------------------------------------------------------------
# 每条包含：
#   label    显示名（下拉里搜的就是它）
#   template 模板文件名（须存在于 templates/）
#   func     模板导出的函数名
#   note     一句话说明
#   levels   收录/级别**标签**（用于筛选；一本刊可有多个）
#   alias    额外搜索词（简称、全称、拼音首字母等），提升可搜性
#   verified 版式是否已与官方模板核对过（诚实标注，见各模板头部注释）
#
# ⚠️ 关于「中科院一区 / 北大核心 / SCI」：它们是期刊的**收录级别标签**，
#    不是排版样式。所以这里把它们放进 levels 供筛选，而版式仍由 template 决定。
#
# ⚠️ 诚实原则：verified=False 的条目表示「按母版/公开规范派生，未逐像素核对」。
#    界面上会如实显示，绝不假装精确。
JOURNALS: dict[str, dict] = {
    # ---------------- 通用母版（保留，向后兼容） ----------------
    "ieee-trans": {
        "label": "IEEE Trans（通用）",
        "template": "ieee-trans.typ",
        "func": "ieee-trans",
        "note": "IEEE 期刊/Transactions 双栏样式（数字制引用）",
        "levels": ["SCI", "EI", "IEEE"],
        "alias": "ieee transactions 电气电子工程师学会 双栏",
        "verified": True,
    },
    "cn-core": {
        "label": "中文核心（通用）",
        "template": "cn-core.typ",
        "func": "cn-core",
        "note": "中文核心期刊通用母版（GB/T 7714 顺序编码制）",
        "levels": ["中文核心", "通用"],
        "alias": "中文 核心 国标 gb7714 通用母版",
        "verified": True,
    },
    # ---------------- 具体中文期刊 ----------------
    "cjc": {
        "label": "计算机学报",
        "template": "cjc.typ",
        "func": "cjc",
        "note": "CCF A 类中文旗舰刊；单栏、GB/T 7714、中英文对照",
        "levels": ["CCF-A", "北大核心", "EI", "中文核心"],
        "alias": "cjc 计算机学报 Chinese Journal of Computers jsjxb",
        "verified": False,
    },
    "dzxb": {
        "label": "电子学报",
        "template": "dzxb.typ",
        "func": "dzxb",
        "note": "中国电子学会主办、EI 收录；双栏排版",
        "levels": ["北大核心", "EI", "中文核心", "CSCD"],
        "alias": "dzxb 电子学报 Acta Electronica Sinica dianzixuebao",
        "verified": False,
    },
    "txxb": {
        "label": "通信学报",
        "template": "txxb.typ",
        "func": "txxb",
        "note": "中国通信学会主办、EI 收录；A4 单栏",
        "levels": ["北大核心", "EI", "中文核心", "CSCD"],
        "alias": "txxb 通信学报 Journal on Communications tongxin xuebao",
        "verified": False,
    },
    # ---------------- 具体英文期刊 ----------------
    "ieee-awpl": {
        "label": "IEEE AWPL",
        "template": "ieee-awpl.typ",
        "func": "ieee-awpl",
        "note": "IEEE 天线与无线传播快报；双栏、Letters 体例",
        "levels": ["SCI", "EI", "IEEE"],
        "alias": "awpl antennas wireless propagation letters 天线 快报",
        "verified": False,
    },
}

DEFAULT_JOURNAL = "ieee-trans"

# 下拉筛选用的级别标签（顺序即界面显示顺序）
LEVELS = ("SCI", "EI", "北大核心", "中文核心", "CSCD", "CCF-A", "IEEE", "通用", "自定义")


def journal_index() -> list[dict]:
    """给前端的期刊列表：含级别、别名、是否已核对版式。

    前端用它渲染「可搜索下拉」，所以这里把搜索需要的信息一次给全，
    避免前端再维护一份数据而跟后端漂移。
    """
    out = []
    for key, val in JOURNALS.items():
        out.append({
            "id": key,
            "label": val.get("label", key),
            "desc": val.get("note", ""),
            "levels": list(val.get("levels", []) or []),
            "alias": val.get("alias", ""),
            "verified": bool(val.get("verified", False)),
            "template": val.get("template", ""),
        })
    # 自定义期刊（用户导入投稿要求生成的）：合并进同一个下拉
    for c in custom_journals():
        out.append({
            "id": c.get("id"),
            "label": c.get("label", c.get("id", "")),
            "desc": c.get("note", ""),
            "levels": list(c.get("levels", []) or []),
            "alias": c.get("alias", ""),
            "verified": bool(c.get("verified", False)),
            "template": c.get("template", ""),
            "custom": True,
            "base": c.get("base", ""),
        })
    return out


def known_journal_ids() -> set[str]:
    """当前已知的全部期刊 id（内置 + 自定义）。"""
    ids = set(JOURNALS)
    try:
        ids |= {c.get("id") for c in custom_journals() if c.get("id")}
    except Exception:  # noqa: BLE001
        pass
    return ids


def is_known_journal(journal_id) -> bool:
    """期刊 id 必须存在于注册表（内置或自定义），否则拒绝进入构建链。

    构建时 journal_id 会被拼进 main.typ 的 #import 语句。若允许任意
    字符串（例如经 js_api 传入），就可能注入 Typst 代码或构造路径穿越。
    """
    return isinstance(journal_id, str) and journal_id in known_journal_ids()


# --------------------------------------------------------------------------
# 路径
# --------------------------------------------------------------------------
def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """打包后资源的解包目录（onefile 为 _MEIPASS；onedir 为 exe 同级）。"""
    if _frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def exe_dir() -> Path:
    """exe 所在目录（用户数据与输出放这里；开发态为项目根）。"""
    if _frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def source_root() -> Path:
    return Path(__file__).resolve().parent.parent


def resource(*parts: str) -> Path:
    """按优先级查找随应用分发的资源：解包目录 → exe 同级 → 源码目录。

    最后一项 source_root()/"src" 是为了**开发态**：UI 实际位于 src/ui/，
    而 templates/ 与 assets/ 位于项目根。少了这一项，`python src/main.py`
    时 ui_dir() 会指向不存在的 <root>/ui，界面直接加载不出来。
    （打包态不受影响：--add-data "src\\ui;ui" 把它放到 _MEIPASS/ui。）
    """
    for base in (bundle_root(), exe_dir(), source_root(), source_root() / "src"):
        p = base.joinpath(*parts)
        if p.exists():
            return p
    return bundle_root().joinpath(*parts)


def find_exe(name: str) -> str | None:
    """查找随包分发的外部可执行文件（typst / pandoc），回退到 PATH。"""
    exe = f"{name}.exe" if os.name == "nt" else name
    for base in (exe_dir(), bundle_root(), source_root()):
        cand = base.joinpath("bin", exe)
        if cand.exists():
            return str(cand)
    return shutil.which(name)


def no_window() -> dict:
    """返回让控制台子进程**不弹黑框**的 subprocess 参数。

    为什么需要（用户实测反馈）
    -------------------------
    程序用 --windowed 打包（无控制台）。这种 GUI 程序每 spawn 一个控制台
    子进程（typst / pandoc），Windows 都会**新建一个控制台窗口**——
    表现就是「每点一次按钮，黑框一闪而过」。

    修法：传 CREATE_NO_WINDOW，并用 STARTF_USESHOWWINDOW + SW_HIDE 兜底。
    两个平台差异都要处理：非 Windows 直接返回空 dict。

    注意：**不要**给 explorer 这类 GUI 程序加这个（那是要显示窗口的）。
    """
    if os.name != "nt":
        return {}
    kwargs: dict = {}
    try:
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    except Exception:  # noqa: BLE001
        pass
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE  # 0
        kwargs["startupinfo"] = si
    except Exception:  # noqa: BLE001
        pass
    return kwargs


def app_root() -> Path:
    """应用根目录（模板、assets、bin 所在处）。开发态即项目根。"""
    return exe_dir()


def pandoc_exe() -> str:
    """pandoc 可执行文件路径；缺失时抛出可读错误。"""
    p = find_exe("pandoc")
    if not p:
        raise FileNotFoundError(
            "找不到 pandoc.exe。请确认 bin\\pandoc.exe 存在，"
            "或运行 build.bat 自动下载依赖。"
        )
    return p


def typst_exe() -> str:
    """typst 可执行文件路径；缺失时抛出可读错误。"""
    p = find_exe("typst")
    if not p:
        raise FileNotFoundError(
            "找不到 typst.exe。请确认 bin\\typst.exe 存在，"
            "或运行 build.bat 自动下载依赖。"
        )
    return p


def fonts_dir() -> Path | None:
    """随包分发的字体目录（没有可用字体文件时返回 None）。"""
    for base in (exe_dir(), bundle_root(), source_root()):
        d = base / "fonts"
        if d.is_dir() and (any(d.glob("*.ttf")) or any(d.glob("*.otf"))):
            return d
    return None


def templates_dir() -> Path:
    return resource("templates")


def custom_templates_dir() -> Path:
    r"""用户自定义期刊模板目录（便携优先，退回 %APPDATA%）。

    与 settings.json 同一策略：exe 同级可写则放 exe 同级（拷走目录即带走），
    否则退回 %APPDATA%\论文排版\custom-templates\。自定义期刊的
    <id>.typ 与 <id>.json 都放这里，**不**写进打包目录。
    """
    portable = exe_dir() / "custom-templates"
    try:
        portable.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.NamedTemporaryFile(dir=str(portable), prefix=".wtest", delete=True):
            return portable
    except OSError:
        pass
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_NAME / "custom-templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def custom_journals() -> list[dict]:
    """读取用户自定义期刊注册表（custom-templates/*.json）。

    ⚠️ 延迟 import custom_journal：custom_journal 依赖本模块的路径函数，
    模块级互相 import 会循环依赖；函数内 import 是安全的。
    """
    import custom_journal
    return custom_journal.load_all()


def ui_dir() -> Path:
    return resource("ui")


def icon_path() -> Path | None:
    """应用图标 assets/app.ico（托盘与窗口共用）。

    复用 resource() 的回退链，开发态命中 <root>/assets/app.ico，
    打包态命中 _MEIPASS/assets/app.ico。文件缺失时返回 None——
    调用方必须容错，不能让「少个图标」把程序卡死。
    """
    p = resource("assets", "app.ico")
    return p if p.exists() else None


def workspace_dir() -> Path:
    """默认论文工程目录（放在 exe 同级，方便双击即用）。"""
    d = exe_dir() / "我的论文"
    d.mkdir(parents=True, exist_ok=True)
    return d
