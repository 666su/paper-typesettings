"""⚠️ 已废弃：本文件与 tools/verify.py 功能重复，保留作向后兼容。

运行 `python verify.py` 会自动委托给 `tools/verify.py`。新代码请直接使用
`python tools/verify.py`。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "tools" / "verify.py"

print("⚠️ 正在委托给 tools/verify.py …")
if not TARGET.exists():
    print(f"[ERROR] 未找到 {TARGET}，无法继续")
    sys.exit(1)

# 直接使用同一解释器执行 tools/verify.py，保持工作目录不变
sys.argv = [str(TARGET), *sys.argv[1:]]
import runpy
raise SystemExit(runpy.run_path(str(TARGET), run_name="__main__"))
