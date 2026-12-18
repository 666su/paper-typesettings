"""检查两套样式编译时是否有 warning（尤其是字体缺失回退）。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from config import typst_exe        # noqa: E402
from pipeline import builder        # noqa: E402

proj = ROOT / "_verify"
for j in ("ieee-trans", "cn-core"):
    builder.build(proj, j)
    p = subprocess.run(
        [typst_exe(), "compile", "main.typ", f".paper-typesetter/_w_{j}.pdf"]
        + builder.font_args(),
        cwd=str(proj), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    print("=" * 64)
    print(f"{j}  rc={p.returncode}")
    print("  stdout:", p.stdout.strip() or "(empty)")
    print("  stderr:", p.stderr.strip() or "(empty — 无告警)")
