"""导入：把 .docx / .tex / .md 转成规范 paper.md（YAML 头 + Markdown）。

两个关键点：
1. **引用要还原**：Pandoc 把 docx 里的 "[@ref1; @ref2]" 文本转成 Markdown 时，
   会为了避免被重新解析成引用而转义成 "\\[@ref1; \\@ref2\\]"。若不还原，
   导入后的引用语法就废了，参考文献无法解析。
2. **尽量抽取元信息**：用 `-s`（standalone）让 Pandoc 输出 YAML 元数据块，
   把 title / author 合并进我们的头部；取不到就留空由用户填写。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import config

# 被转义的引用：\[@a; \@b\]  ->  [@a; @b]
_ESC_CITE = re.compile(r"\\\[([^\[\]]*@[^\[\]]*)\\\]")

_SUPPORTED = {".md", ".markdown", ".docx", ".tex", ".latex"}


def _run_pandoc(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [config.pandoc_exe(), *args],
        cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
        **config.no_window(),   # 不弹黑框（--windowed 打包态必需）
    )


def _unescape_citations(body: str) -> str:
    def repl(m: re.Match) -> str:
        return "[" + m.group(1).replace("\\@", "@") + "]"
    return _ESC_CITE.sub(repl, body)


def _split_head(text: str) -> tuple[dict, str]:
    """拆出 Pandoc 写的 YAML 元数据块。"""
    m = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n", text.lstrip("\ufeff"), re.DOTALL)
    if not m:
        return {}, text
    try:
        import yaml
        data = yaml.safe_load(m.group(1)) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return data, text.lstrip("\ufeff")[m.end():]


def _via_pandoc(src: Path, frm: str, to: str, cwd: Path | None = None,
                extract_media: bool = False) -> tuple[str, dict]:
    """Pandoc 转成 Markdown 文本，返回 (正文, 元数据)。

    注意 _split_head 的返回顺序是 (meta, 正文)，此处要转成 (正文, meta)，
    否则会把元数据 dict 当正文传给正则，抛 "expected string ... got 'dict'"。

    extract_media：docx 里的图片是**内嵌**的，Pandoc 只会写出 media/rIdN.svg
    这样的引用；不配合 --extract-media 把图片真正导出，编译时就会
    "file not found ... media/rIdN.svg"。
    """
    args = [str(src.resolve()), "-f", frm, "-t", to, "-s", "--wrap=none"]
    if extract_media:
        args.append("--extract-media=.")
    r = _run_pandoc(args, cwd or src.parent)
    if r.returncode != 0:
        raise RuntimeError(f"导入失败（pandoc {frm} -> markdown）：\n{r.stderr[:800]}")
    meta, body = _split_head(r.stdout)
    return body, meta


def _normalize_authors(value) -> list[str]:
    """Pandoc 的 author 可能是字符串、字符串列表或含 name 的字典列表。"""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        names = []
        for item in value:
            if isinstance(item, str) and item.strip():
                names.append(item.strip())
            elif isinstance(item, dict) and item.get("name"):
                names.append(str(item["name"]).strip())
        return names
    return []


def _default_meta() -> dict:
    return {
        "title": "",
        "authors": [{"name": "", "affiliation": 1}],
        "affiliations": [
            {"id": 1, "dept": "", "org": "", "city": "", "country": ""}
        ],
        "abstract": "",
        "keywords": [],
    }


def _dump_head(meta: dict) -> str:
    try:
        import yaml
        body = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    except ImportError:
        body = json.dumps(meta, ensure_ascii=False, indent=2)
    return "---\n" + body.rstrip() + "\n---\n\n"


def import_file(src_path, out_md_path):
    """按扩展名把源文件转成 Markdown 写入 out_md_path，并补齐 YAML 头。"""
    src = Path(src_path)
    out = Path(out_md_path)
    suffix = src.suffix.lower()

    if suffix not in _SUPPORTED:
        raise ValueError(f"暂不支持导入 {suffix}，请用 .docx / .tex / .md")

    pandoc_meta: dict = {}

    if suffix in (".md", ".markdown"):
        body = src.read_text(encoding="utf-8", errors="ignore")
        # 已经是规范稿（自带 YAML 头）就直接用，不再套壳
        if body.lstrip("\ufeff").startswith("---"):
            body = _unescape_citations(body)
            out.write_text(body, encoding="utf-8")
            return out
    elif suffix == ".docx":
        # 在目标工程目录里解出内嵌图片，使 media/ 与 paper.md 同级、可被 Typst 解析
        out.parent.mkdir(parents=True, exist_ok=True)
        body, pandoc_meta = _via_pandoc(
            src, "docx", "markdown", cwd=out.parent, extract_media=True
        )
    else:  # .tex / .latex
        body, pandoc_meta = _via_pandoc(src, "latex", "markdown+tex_math_dollars")

    body = _unescape_citations(body)

    # 用 Pandoc 抽到的元信息填充头部模板
    meta = _default_meta()
    if pandoc_meta.get("title"):
        meta["title"] = str(pandoc_meta["title"])
    names = _normalize_authors(pandoc_meta.get("author") or pandoc_meta.get("authors"))
    if names:
        meta["authors"] = [{"name": n, "affiliation": 1} for n in names]

    out.write_text(_dump_head(meta) + body.lstrip("\n"), encoding="utf-8")
    return out
