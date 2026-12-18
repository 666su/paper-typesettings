"""把两套样式各渲染一份预览图，分别存到 _verify/prev-<journal>/ 便于人工核对。"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pipeline import builder, exporter  # noqa: E402

proj = ROOT / "_verify"
for j in ("ieee-trans", "cn-core"):
    builder.build(proj, j)
    pages = builder.preview_pages(proj)
    out = proj / f"prev-{j}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for p in pages:
        shutil.copy(p, out / Path(p).name)
    pdf = exporter.export_pdf(proj, j, proj / "output" / f"论文-{j}.pdf")
    print(f"{j}: {len(pages)} page(s) -> {out}; pdf -> {pdf}")
