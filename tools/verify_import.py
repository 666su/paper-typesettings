"""验证导入链路：.docx / .tex / .md  ->  paper.md  ->  编译成 PDF。

对每种来源都独立建一个工程，导入后立刻用 IEEE 样式编译，确认导入产物是可排版的。

修订说明（变异测试驱动）
------------------------
旧版把三种来源包在 `try/except` 里，异常只 `print("[FAIL] ...")`，
**既不累计失败、也不设退出码**——变异测试让 `import_file` 必抛异常后，
三种来源齐刷刷 FAIL，脚本退出码依然是 **0**（绿着失败）。

另外 `has_head` / `cite_ok` 只打印不判定，等于装饰。
现在：两者都是硬断言，且任一来源失败都会让脚本非 0 退出。
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from config import pandoc_exe          # noqa: E402
from pipeline import builder, importer  # noqa: E402

base = ROOT / "_verify" / "import_test"
if base.exists():
    shutil.rmtree(base)
base.mkdir(parents=True)

sample_md = ROOT / "tests" / "sample.md"
res = str(ROOT / "tests")          # 让 figures/result.svg 能被解析到

# 用样例稿各生成一份 .docx / .tex 作为「外部来源」
src_docx = base / "src.docx"
src_tex = base / "src.tex"
subprocess.run([pandoc_exe(), str(sample_md), "--resource-path", res,
                "-o", str(src_docx)], check=True)
subprocess.run([pandoc_exe(), str(sample_md), "--resource-path", res,
                "-s", "-o", str(src_tex)], check=True)
print(f"生成导入源: {src_docx.name} ({src_docx.stat().st_size}B), "
      f"{src_tex.name} ({src_tex.stat().st_size}B)")

cases = [("docx", src_docx), ("tex", src_tex), ("md", sample_md)]
fails: list[str] = []

for tag, src in cases:
    proj = base / f"proj-{tag}"
    proj.mkdir(parents=True)
    # 导入所需的配套资源
    shutil.copy(ROOT / "tests" / "sample.bib", proj / "ref.bib")
    (proj / "figures").mkdir()
    shutil.copy(ROOT / "tests" / "figures" / "result.svg",
                proj / "figures" / "result.svg")

    try:
        importer.import_file(str(src), proj / "paper.md")
        md = (proj / "paper.md").read_text(encoding="utf-8")
        has_head = md.lstrip("\ufeff").startswith("---")
        cite_ok = "[@ref1; @ref2]" in md
        head_meta, _ = importer._split_head(md)

        # 这两条以前只打印不判定，现在必须为真
        if not has_head:
            fails.append(f"{tag}:YAML头")
            print(f"[FAIL] {tag:5s} 导入产物缺少 YAML 头")
        if not cite_ok:
            fails.append(f"{tag}:引用还原")
            print(f"[FAIL] {tag:5s} 引用未还原为 [@ref1; @ref2]")

        builder.build(proj, "ieee-trans")
        pdf = Path(builder.typst_compile(proj, proj / "out.pdf"))
        size = pdf.stat().st_size
        if size <= 0:
            fails.append(f"{tag}:PDF为空")
            print(f"[FAIL] {tag:5s} 编译出的 PDF 为空")
        else:
            print(f"[OK]   {tag:5s} 导入 -> paper.md {len(md)} 字符, "
                  f"YAML头={has_head}, 引用还原={cite_ok}, "
                  f"title={head_meta.get('title')!r}")
            print(f"       编译 PDF {size} bytes")
    except Exception as e:
        print(f"[FAIL] {tag:5s} -> {type(e).__name__}: {str(e)[:400]}")
        fails.append(tag)

print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过：{fails}")
    sys.exit(1)
print("[PASS] 导入链路（docx / tex / md）全部通过")
