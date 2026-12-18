"""验证 Word / LaTeX 导出链路。

修订说明（变异测试驱动）
------------------------
旧版有三处「绿着失败」，均已用变异测试坐实：

1. 导出抛异常时只 `print("[FAIL] ...")`，**退出码仍为 0** —— 自动化里等于通过。
2. `size = out.stat().st_size if out.exists() else 0` —— 文件**根本没生成**时
   打印的是 `[OK] ... -> 0 bytes`，照样算通过。
3. 不删除旧产物：变异测试让 `export_docx` 静默不写任何文件，
   脚本读到的却是**上次遗留的 14546 bytes**，于是报出漂亮的 OK。

现在：导出前先删目标文件 → 导出后要求文件存在且非空 → 任一不满足即非 0 退出。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pipeline import exporter  # noqa: E402

proj = ROOT / "_verify"
outdir = proj / "output"
outdir.mkdir(parents=True, exist_ok=True)

if not (proj / "paper.md").exists():
    print(f"[FAIL] 缺少 {proj / 'paper.md'}，请先运行 tools/verify.py 生成校验工程")
    sys.exit(1)

fails: list[str] = []
rows = (("docx", exporter.export_docx), ("tex", exporter.export_latex))

# 校验工程里的作者：导出后**必须**在产物里找得到。
# 这条断言是为一个真实缺陷加的：稿源的 authors 是「字典列表」
# （- name: / affiliation:），而 Pandoc 只认字符串列表，
# 结果 LaTeX 出了空的 \author{}、Word 的 dc:creator 为空，
# 而当时只校验了「文件非空」，所以一路绿灯放行。
EXPECT_AUTHORS = ("张三", "李四")

for kind, fn in rows:
    for j in ("ieee-trans", "cn-core"):
        out = outdir / f"论文-{j}.{kind}"
        # 先清掉旧产物，否则「这次没导出」会被上次的文件冒充
        if out.exists():
            out.unlink()
        try:
            fn(str(proj), j, out)
        except Exception as e:
            print(f"[FAIL] {kind:5s} {j:11s} -> {type(e).__name__}: {e}")
            fails.append(f"{kind}/{j}")
            continue
        if not out.exists():
            print(f"[FAIL] {kind:5s} {j:11s} -> 未产出文件（函数返回了但没写盘）")
            fails.append(f"{kind}/{j}")
            continue
        size = out.stat().st_size
        if size <= 0:
            print(f"[FAIL] {kind:5s} {j:11s} -> 产出为空文件")
            fails.append(f"{kind}/{j}")
            continue
        print(f"[OK]   {kind:5s} {j:11s} -> {size} bytes")

        # ---- 内容断言：作者必须真的进了产物 ----
        if kind == "tex":
            text = out.read_text(encoding="utf-8", errors="replace")
            head = text.split("\\begin{document}")[0]
            missing = [a for a in EXPECT_AUTHORS if a not in head]
            if missing:
                print(f"[FAIL] {kind:5s} {j:11s} -> 产物作者区缺失：{missing}"
                      f"（\\author 为空？）")
                fails.append(f"{kind}/{j}/author")
            else:
                print(f"[OK]   {kind:5s} {j:11s} -> 作者区含 {'、'.join(EXPECT_AUTHORS)}")
        else:
            import zipfile
            with zipfile.ZipFile(out) as z:
                core = z.read("docProps/core.xml").decode("utf-8", "replace")
                doc = z.read("word/document.xml").decode("utf-8", "replace")
            missing = [a for a in EXPECT_AUTHORS if a not in doc]
            if missing:
                print(f"[FAIL] {kind:5s} {j:11s} -> 正文里缺失作者：{missing}")
                fails.append(f"{kind}/{j}/author")
            else:
                print(f"[OK]   {kind:5s} {j:11s} -> 正文含 {'、'.join(EXPECT_AUTHORS)}")
            # 导出的 Word 里绝不能漏出原始 YAML 键名
            leaked = [k for k in ("affiliations:", "authors:", "keywords:")
                      if k in doc]
            if leaked:
                print(f"[FAIL] {kind:5s} {j:11s} -> YAML 键名漏进正文：{leaked}")
                fails.append(f"{kind}/{j}/yaml-leak")
            if not core.strip():
                print(f"[FAIL] {kind:5s} {j:11s} -> 文档属性为空")
                fails.append(f"{kind}/{j}/core")

print()
if fails:
    print(f"[FAIL] {len(fails)} 项未通过：{fails}")
    sys.exit(1)
print("[PASS] Word / LaTeX 导出链路全部通过")
