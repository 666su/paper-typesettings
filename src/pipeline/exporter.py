"""导出：PDF（typst）/ Word（docx）/ LaTeX（tex）。"""
import json
import subprocess
import tempfile
from pathlib import Path

import config
from . import builder

_CSL = {
    "ieee-trans": "ieee.csl",
    "cn-core": "gb-7714-2015-numeric.csl",
}


def _pandoc(args, cwd):
    return subprocess.run(
        [config.pandoc_exe(), *args],
        cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
        **config.no_window(),   # 不弹黑框（--windowed 打包态必需）
    )


def _csl_path(journal_id):
    # 用 resource() 查找：打包后 assets 位于 _internal/，exe_dir() 下没有。
    name = _CSL.get(journal_id, "ieee.csl")
    # 自定义期刊：按其识别的参考文献样式选 CSL（gb -> 国标，其余 -> IEEE）
    if journal_id not in _CSL:
        try:
            for c in config.custom_journals():
                if c.get("id") == journal_id:
                    bib = (c.get("style") or {}).get("bib_style", "")
                    name = "gb-7714-2015-numeric.csl" if str(bib).startswith("gb") else "ieee.csl"
                    break
        except Exception:
            pass
    p = config.resource("assets", "csl", name)
    return str(p) if p.exists() else None


def _author_names(meta: dict) -> list[str]:
    """把稿源的 authors 结构压成 Pandoc 认得的「字符串列表」。

    为什么必须转换（实测踩到，用户反馈「Word 里没有作者」）：
      Pandoc 只把 author: ["张三", "李四"] 这种**字符串列表**当作者。
      而本项目的稿源是按 Typst 模板的需要写的字典列表::

          authors:
            - name: "张三"
              affiliation: 1

      Pandoc 遇到字典列表会退化成 author: true —— 于是 LaTeX 导出成
      空的 \author{}、Word 的 dc:creator 为空、正文里作者整块消失。
      单位编号用 Pandoc 的上标语法 ^1^ 带上，使导出的作者行与
      Typst PDF 里的上标编号一致。
    """
    out: list[str] = []
    if not isinstance(meta, dict):
        return out
    for a in (meta.get("authors") or []):
        if isinstance(a, str):
            name, aff = a.strip(), None
        elif isinstance(a, dict):
            name = str(a.get("name") or "").strip()
            aff = a.get("affiliation")
        else:
            continue
        if not name:
            continue
        if aff not in ("", None):
            name = "%s^%s^" % (name, aff)
        out.append(name)
    return out


def _meta_file(proj: Path, tmpdir, md_path: Path | None = None) -> str | None:
    """由稿源的 YAML 头生成 Pandoc 的 --metadata-file（默认读 paper.md）。

    只放 Pandoc **认得**的字段，并把值规整成它期望的类型：

    * author   -> 字符串列表（见 _author_names）
    * keywords -> 字符串列表。稿源里常写成 keywords: [123456]，
      那是一个**整数数组**，Pandoc 会把它当数字，LaTeX 的 pdfkeywords
      与 Word 的关键字属性随之丢失。
    * title / abstract -> 去空白后的字符串

    头部本身有语法错误时不在这里报错 —— builder.build() 会给出带行号的
    中文提示，这里只安静地跳过，避免把用户引到 Pandoc 的英文堆栈上。
    """
    src = Path(md_path) if md_path else Path(proj) / "paper.md"
    if not src.exists():
        return None
    try:
        meta, _ = builder.split_front_matter(src.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(meta, dict) or not meta:
        return None

    out: dict = {}
    title = str(meta.get("title") or "").strip()
    if title:
        out["title"] = title
    names = _author_names(meta)
    if names:
        out["author"] = names
    abstract = str(meta.get("abstract") or "").strip()
    if abstract:
        out["abstract"] = abstract
    kws = [str(k).strip() for k in (meta.get("keywords") or [])]
    kws = [k for k in kws if k]
    if kws:
        out["keywords"] = kws

    if not out:
        return None
    p = Path(tmpdir) / "pandoc-meta.json"
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return str(p)

def export_pdf(project_dir, journal_id, out_path, md_path=None):
    """编译指定期刊样式的 PDF（md_path 默认 paper.md，译文导出时传入译文）。"""
    builder.build(project_dir, journal_id, md_path=md_path)
    return builder.typst_compile(project_dir, str(out_path), fmt="pdf")


def export_docx(project_dir, journal_id, out_path, md_path=None):
    """用 pandoc 出 Word（兜底），带 citeproc 解析引用。"""
    proj = Path(project_dir)
    md = Path(md_path) if md_path else proj / "paper.md"
    args = [str(md), "-f", "markdown+tex_math_dollars", "-t", "docx",
            "--resource-path", str(proj)]
    bib = proj / "ref.bib"
    csl = _csl_path(journal_id)
    if bib.exists():
        args += ["--bibliography", str(bib)]
        if csl:
            args += ["--csl", csl]
        args += ["--citeproc"]
    args += ["-o", str(out_path)]
    # 作者/关键词这些稿源字段 Pandoc 不会自己认出来，必须显式桥接
    with tempfile.TemporaryDirectory() as td:
        mf = _meta_file(proj, td, md_path=md)
        if mf:
            args += ["--metadata-file", mf]
        r = _pandoc(args, proj)
    if r.returncode != 0:
        raise RuntimeError("Word 导出失败：\n" + r.stderr)
    return out_path


def export_latex(project_dir, journal_id, out_path, md_path=None):
    """用 pandoc 出 LaTeX（兜底），带 citeproc 解析引用。

    必须带 --csl，否则换刊时 LaTeX 的参考文献样式不会跟着变——
    表现为两套样式导出完全相同的 .tex（曾实测两文件同为 7397 字节）。
    """
    proj = Path(project_dir)
    md = Path(md_path) if md_path else proj / "paper.md"
    args = [str(md), "-f", "markdown+tex_math_dollars", "-t", "latex",
            "--standalone", "--resource-path", str(proj)]
    bib = proj / "ref.bib"
    csl = _csl_path(journal_id)
    if bib.exists():
        args += ["--bibliography", str(bib)]
        if csl:
            args += ["--csl", csl]
        args += ["--citeproc"]
    args += ["-o", str(out_path)]
    # 同 export_docx：作者/关键词要显式桥接，否则 \author{} 是空的
    with tempfile.TemporaryDirectory() as td:
        mf = _meta_file(proj, td, md_path=md)
        if mf:
            args += ["--metadata-file", mf]
        r = _pandoc(args, proj)
    if r.returncode != 0:
        raise RuntimeError("LaTeX 导出失败：\n" + r.stderr)
    return out_path
