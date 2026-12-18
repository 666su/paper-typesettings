"""抽取两套样式 PDF 的文本，用于核对图注/表题/编号/参考文献是否正确。

输出写入 _verify/pdftext.txt（UTF-8），避免 Windows 控制台 GBK 编码崩溃。
"""
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
out = ROOT / "_verify" / "output"
lines: list[str] = []

for j in ("ieee-trans", "cn-core"):
    pdf = out / f"论文-{j}.pdf"
    lines.append("=" * 72)
    lines.append(f"### {j}  ({pdf.name}, {pdf.stat().st_size} bytes)")
    lines.append("=" * 72)
    reader = PdfReader(str(pdf))
    for i, page in enumerate(reader.pages, 1):
        lines.append(f"----- page {i} -----")
        lines.append(page.extract_text() or "(no text)")
    lines.append("")

dest = ROOT / "_verify" / "pdftext.txt"
dest.write_text("\n".join(lines), encoding="utf-8")
print(f"wrote {dest} ({dest.stat().st_size} bytes)")
