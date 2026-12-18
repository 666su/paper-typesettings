"""模拟 PyInstaller 冻结态，验证 config 的资源解析真的指向 dist 内的文件。

要点：把 config.__file__ 篡改成 <dist>/.../_internal/config.py，使
source_root() 落在 dist 根（那里没有 templates/assets/bin），从而**强制**
走 bundle_root()(_MEIPASS) 分支。否则源码目录会把缺失的项"兜"过去，
测试就变成了自欺欺人。

（不往 dist 里写任何文件，改的是已导入模块的 __file__ 全局变量。）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = (ROOT / "dist" / "论文排版").resolve()
INTERNAL = DIST / "_internal"

if not (DIST / "论文排版.exe").exists():
    print("[SKIP] 未找到 dist/论文排版/论文排版.exe，请先运行 build.bat 打包")
    print("       本次**没有验证任何东西**，因此以退出码 2 结束——")
    print("       「跳过」不等于「通过」，自动化里不能把它当绿灯。")
    sys.exit(2)

# ---- 模拟冻结环境（必须在 import config 之前设置 sys.frozen / _MEIPASS）----
sys.frozen = True
sys._MEIPASS = str(INTERNAL)
sys.executable = str(DIST / "论文排版.exe")

sys.path.insert(0, str(ROOT / "src"))
import config as cfg  # noqa: E402

# 让 source_root() 落在 _internal 里 -> 源码目录不再作为兜底
cfg.__file__ = str(INTERNAL / "config.py")

checks: list[tuple[str, bool, str]] = []


def chk(name: str, cond, extra: str = "") -> None:
    checks.append((name, bool(cond), extra))


chk("bundle_root() == _internal", cfg.bundle_root() == INTERNAL, str(cfg.bundle_root()))
chk("exe_dir() == dist", cfg.exe_dir() == DIST, str(cfg.exe_dir()))
chk("source_root() == dist（确保未走源码兜底）",
    cfg.source_root() == DIST, str(cfg.source_root()))

ui = cfg.ui_dir()
chk("ui_dir() == _internal/ui", ui == INTERNAL / "ui", str(ui))
for name in ("index.html", "app.js", "style.css"):
    chk(f"UI 文件 {name}", (ui / name).exists(), str(ui / name))

tpl = cfg.templates_dir()
chk("templates_dir() == _internal/templates", tpl == INTERNAL / "templates", str(tpl))
for key, val in cfg.JOURNALS.items():
    chk(f"期刊模板 {val['template']}", (tpl / val["template"]).exists(), str(tpl / val["template"]))

for tool in ("typst", "pandoc"):
    got = cfg.find_exe(tool)
    want = INTERNAL / "bin" / f"{tool}.exe"
    chk(f"find_exe({tool!r}) 命中 _internal/bin", got and Path(got) == want, str(got))

for name in ("ieee.csl", "gb-7714-2015-numeric.csl"):
    p = cfg.resource("assets", "csl", name)
    chk(f"CSL {name}", p.exists(), str(p))

failed = [c for c in checks if not c[1]]
for name, good, extra in checks:
    print(f"  [{'OK' if good else 'FAIL'}] {name}" + (f"  -> {extra}" if extra and not good else ""))

if failed:
    print(f"\n[FAIL] {len(failed)}/{len(checks)} 项未命中——打包态资源解析有问题")
    sys.exit(1)
print(f"\n[PASS] 打包态资源解析全部命中（{len(checks)}/{len(checks)}）")
