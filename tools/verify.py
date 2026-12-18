"""自检脚本：把 tests/ 的样例稿跑通全链路（两套样式 → 编译 → PDF/预览）。

用法（在 PaperTypesetter 目录下）：
    python tools/verify.py
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import config                     # noqa: E402
from pipeline import builder, exporter   # noqa: E402


def prepare_project() -> Path:
    """把 tests/ 的样例复制成一个可用项目 _verify/。"""
    proj = ROOT / "_verify"
    if proj.exists():
        shutil.rmtree(proj)
    proj.mkdir(parents=True)
    (proj / "figures").mkdir()
    shutil.copy(ROOT / "tests" / "sample.md", proj / "paper.md")
    shutil.copy(ROOT / "tests" / "sample.bib", proj / "ref.bib")
    shutil.copy(ROOT / "tests" / "figures" / "result.svg", proj / "figures" / "result.svg")
    return proj


from contextlib import contextmanager


@contextmanager
def _temp_project(proj: Path, name: str):
    """复制一份 _verify 工程做实验，用完**必定**删除。

    这两个回归检查原先把临时工程留在仓库里（_verify_title_only /
    _verify_int_kw），既会被误当成真实项目，也让 git status 长期是脏的。
    """
    import shutil as _sh

    tmp = proj.parent / name
    if tmp.exists():
        _sh.rmtree(tmp)
    _sh.copytree(proj, tmp, ignore=_sh.ignore_patterns("output", ".paper-typesetter"))
    try:
        yield tmp
    finally:
        _sh.rmtree(tmp, ignore_errors=True)


def check_title_fallback(proj: Path) -> int:
    """只有 title、没有 title_cn 时，中文期刊也必须排出大标题。

    回归来源（用户实测）：稿源头部通常只写一个 title，而中文母版把
    **最大字号的主标题**绑定在 title_cn 上。缺省为空串时，第 1 页最
    醒目的标题位就是**空白**（用户原话「我的标题呢」），title 反而只
    出现在下方的小号英文标题位。修法是 title_cn 缺省退回 title，
    同时避免同一行标题在同一页重复渲染两次。
    """
    import re
    from pipeline import builder as _b

    with _temp_project(proj, "_verify_title_only") as tmp:
        md = (tmp / "paper.md").read_text(encoding="utf-8")
        # 删掉 title_cn 行，模拟「用户只写了 title」
        md = re.sub(r"(?m)^title_cn:.*\n", "", md, count=1)
        assert "title_cn" not in md.split("\n---")[0], "没能移除 title_cn"
        (tmp / "paper.md").write_text(md, encoding="utf-8")

        meta, _ = _b.split_front_matter(md)
        want = meta.get("title", "")
        if not want:
            print("  [FAIL] 夹具本身没有 title，无法校验")
            return 1

        try:
            _b.build(str(tmp), "cn-core")
            pages = _b.preview_pages(str(tmp))
        except Exception as e:
            print("  [FAIL] 无 title_cn 时编译失败: %s" % e)
            return 1

        # 取第 1 页里「主标题字号」的所有行，拼起来与 title 比对。
        #
        # 不能直接用 page.get_text().count(title)：长标题会被排版成多行，
        # 换行符插在中间，子串匹配必然为 0（第一版就是这么误报的）。
        # 去掉**全部空白**后比较，既能容忍换行，又能发现重复渲染
        # （重复的话拼接结果会是两遍，长度和内容都对不上）。
        # 中文母版 title-size 默认 16pt、英文副标题 12pt，取 14pt 作分界。
        import fitz

        def _squash(s: str) -> str:
            return "".join(s.split())

        pdf = tmp / "out.pdf"
        try:
            exporter.export_pdf(str(tmp), "cn-core", pdf)
            with fitz.open(pdf) as d:
                big = []
                for b in d[0].get_text("dict")["blocks"]:
                    if b.get("type") != 0:
                        continue
                    for line in b["lines"]:
                        size = max((s["size"] for s in line["spans"]), default=0)
                        if size >= 14:
                            big.append("".join(s["text"] for s in line["spans"]))
        except Exception as e:
            print("  [FAIL] 无 title_cn 时导出失败: %s" % e)
            return 1

        got = _squash("".join(big))
        if not got:
            print("  [FAIL] 无 title_cn 时第 1 页主标题位是**空白**：%r" % want)
            return 1
        if got != _squash(want):
            print("  [FAIL] 无 title_cn 时主标题位内容不符/重复渲染"
                  "\n         期望: %r\n         实际: %r" % (_squash(want), got))
            return 1
        print("  [OK] 无 title_cn 时退回 title 且只渲染 1 次：%r（%d 页）" % (want, len(pages)))
        return 0


def check_int_keywords(proj: Path) -> int:
    """keywords 写成整数数组（[123456]）时，两套模板都必须能编译。

    回归来源：Typst 的 join 要求元素同为字符串，
    (123456, 789).join(", ") 直接抛 "cannot join integer with string"
    让**整篇**编译失败——用户只是把关键词写成裸数字就导不出 PDF。
    单个整数侥幸能过（join 单元素退化），所以必须用**两个**整数才能触发。
    模板已改用 map(str) 兜底。
    """
    import re
    from pipeline import builder as _b

    with _temp_project(proj, "_verify_int_kw") as tmp:
        md = (tmp / "paper.md").read_text(encoding="utf-8")
        head, sep, body = md.partition("\n---\n")
        new_head, n = re.subn(r"(?m)^keywords:.*$", "keywords: [123456, 789]", head, count=1)
        if n != 1:
            print("  [FAIL] 夹具里没找到 keywords: 行")
            return 1
        (tmp / "paper.md").write_text(new_head + sep + body, encoding="utf-8")

        bad = 0
        for j in ("ieee-trans", "cn-core"):
            try:
                _b.build(str(tmp), j)
                pdf = tmp / "output" / ("intkw-%s.pdf" % j)
                exporter.export_pdf(str(tmp), j, pdf)
            except Exception as e:
                msg = str(e).replace("\n", " ")[:150]
                print("  [FAIL] 整数关键词下 %s 编译失败: %s" % (j, msg))
                bad += 1
                continue
            print("  [OK] 整数关键词下 %s 编译通过" % j)
        return bad


def main() -> int:
    proj = prepare_project()
    print("项目目录: %s\n" % proj)
    failed = 0
    for j in ("ieee-trans", "cn-core"):
        print(f"===== {j} =====")
        try:
            main_typ = builder.build(str(proj), j)
            print(f"  [OK] 生成 {main_typ.name}")
        except Exception as e:
            print(f"  [FAIL] build: {e}")
            failed += 1
            continue

        try:
            pages = builder.preview_pages(str(proj))
            print(f"  [OK] 预览页数 = {len(pages)}")
        except Exception as e:
            print(f"  [FAIL] preview: {e}")
            failed += 1

        try:
            pdf = proj / "output" / f"论文-{j}.pdf"
            exporter.export_pdf(str(proj), j, pdf)
            print(f"  [OK] PDF {pdf.stat().st_size} bytes -> {pdf}")
        except Exception as e:
            print(f"  [FAIL] export_pdf: {e}")
            failed += 1
        print()

    print("===== 中文刊：缺 title_cn 时的标题回退 =====")
    failed += check_title_fallback(proj)
    print()

    print("===== 整数关键词（keywords: [123456, 789]）不得炸编译 =====")
    failed += check_int_keywords(proj)
    print()

    print("结果:", "全部通过" if failed == 0 else f"{failed} 项失败")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
