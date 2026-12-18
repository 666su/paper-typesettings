"""稿源构建：paper.md + ref.bib  ->  main.typ / body.typ / meta.json

产物布局（项目根）：
    main.typ                    换刊只改这一行的 #import
    body.typ                    Pandoc 由 Markdown 生成的 Typst 正文
    ref.bib                     用户维护的 BibTeX
    .paper-typesetter/          meta.json、模板副本、预览图、临时文件
    output/                     导出的 PDF / Word / LaTeX

为什么 body.typ 放项目根而不是 .paper-typesetter/：
    Typst 解析相对路径是**相对于该 .typ 文件自身所在目录**的。若 body.typ 放在
    子目录，Pandoc 生成的 image("figures/x.png") 会被解析成
    .paper-typesetter/figures/x.png 从而找不到图。放根目录后，图片、ref.bib
    等所有相对路径都与用户的手写 Typst 工程一致。

引用处理：
    不再自己做哨兵替换——Pandoc 的 Markdown 阅读器原生识别 [@key] / [@k1; @k2]，
    并在 typst writer 下输出 #cite(<key>) / #cite(<k1>, <k2>)，这正是我们要的。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from config import (fonts_dir, no_window, pandoc_exe, templates_dir,
                      typst_exe, custom_templates_dir)

WORK_DIRNAME = ".paper-typesetter"

# YAML 头（兼容 CRLF）
_FRONT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n", re.DOTALL)

# 需要拷进工程的模板。
#
# ⚠️ 这里**不能写死文件名列表**：本列表原先硬编码为 ("ieee-trans.typ",
# "cn-core.typ")，后来新增了 cjc / dzxb / txxb / ieee-awpl 四本刊却忘了同步，
# 结果用户点这几本刊就报 "file not found ... cjc.typ"（实测踩到）。
# 现改为从 config.JOURNALS 动态推导 —— 注册表是单一来源，加刊即自动生效。
def _all_templates() -> list[str]:
    """注册表 + 自定义期刊引用的全部模板文件名（去重、保序）。"""
    import config

    names: list[str] = []
    for j in config.JOURNALS.values():
        t = j.get("template")
        if t and t not in names:
            names.append(t)
    for c in config.custom_journals():
        t = c.get("template")
        if t and t not in names:
            names.append(t)
    return names


# --------------------------------------------------------------------- 工具
def _run(cmd: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    """统一用 UTF-8 解码子进程输出。

    注意：中文 Windows 的默认 locale 是 GBK，而 typst/pandoc 输出 UTF-8，
    若用 text=True 而不指定 encoding 会抛 UnicodeDecodeError，
    把真正的编译错误吞掉。
    """
    # config.no_window()：--windowed 打包态下，若不给 CREATE_NO_WINDOW，
    # 每 spawn 一次 typst/pandoc，Windows 就弹一个控制台黑框（用户实测反馈）。
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
        **no_window(),
    )


def font_args() -> list[str]:
    """构造 --font-path 参数：**用户自备字体目录优先**，随包 fonts/ 兜底。

    Typst 支持传多个 --font-path，都传即可（不会互相覆盖）。
    延迟 import settings 是为了避免 config <-> settings 循环依赖。
    """
    import settings

    args: list[str] = []
    seen: set[str] = set()
    for d in (settings.font_dir(), fonts_dir()):
        if d and str(d) not in seen:
            seen.add(str(d))
            args += ["--font-path", str(d)]
    return args


def _fail(prefix: str, proc: subprocess.CompletedProcess) -> RuntimeError:
    detail = (proc.stderr or proc.stdout or "").strip()
    return RuntimeError(f"{prefix}\n{detail[:2000]}")


# ------------------------------------------------------------- front matter
class FrontMatterError(ValueError):
    """YAML 元信息写错了。

    单独一个异常类型，是为了让上层把它当成**用户输入错误**来友好提示，
    而不是甩一坨 PyYAML 的 traceback 给用户 —— 用户看到
    "yaml.parser.ParserError ... expected <block end>" 只会一头雾水。
    """

    def __init__(self, message: str, line: int = 0, column: int = 0,
                 snippet: str = "") -> None:
        super().__init__(message)
        self.line = line
        self.column = column
        self.snippet = snippet


def _scan_front_matter_problems(text: str) -> list[tuple[int, str, str]]:
    r"""逐行扫描头部，列出**所有**可疑写法。

    为什么要扫全部而不是只报第一个（用户实测踩到）
    --------------------------------------------
    用户输入 \`- name:你是什么\` 同时犯了两个错：① 列表项没挂在 authors: 下
    ② 冒号后缺空格。旧实现只报第一个，用户照提示加了 authors: 之后**还是错的**，
    得反复试错。现在一次把问题列全。

    返回 [(行号(相对头部), 该行内容, 问题描述), ...]
    """
    problems: list[tuple[int, str, str]] = []
    for i, ln in enumerate(text.splitlines(), 1):
        t = ln.strip()
        if not t or t.startswith("#"):
            continue

        # A) 各种「横线」当列表符号：只有半角 "-" 才是合法列表项
        first = t[0]
        if first in ("\u2013", "\u2014", "\uff0d", "\u00b7", "\u2212"):
            name = {"\u2013": "短横线 –", "\u2014": "长横线 —",
                    "\uff0d": "全角减号 －", "\u00b7": "中点 ·",
                    "\u2212": "数学减号 −"}.get(first, "非半角横线")
            problems.append((i, t, "行首用了%s，YAML 只认半角连字符「-」" % name))
            # 不要 continue：这一行可能**还**缺空格，两个问题都要报
            # （用户实测：只报一个会导致改完还是错的）

        # B) 中文全角冒号 —— 但**引号内**的冒号是合法的值，不能误报
        #    （如 title: "你好：世界"）
        if "：" in t:
            # 去掉引号包裹的内容后再判断
            outside = t
            for q in ('"', "'"):
                while outside.count(q) >= 2:
                    a = outside.find(q)
                    b = outside.find(q, a + 1)
                    outside = outside[:a] + outside[b + 1:]
            if "：" in outside:
                problems.append((i, t, "用了中文全角冒号「：」，YAML 只认英文半角「:」"))
                # 同样不 continue：可能同时还有别的问题

        # C) 冒号后缺空格（合法列表项要把 "- " 去掉再查）
        body = t
        if body.startswith("- "):
            body = body[2:].lstrip()
        j = body.find(":")
        if j > 0:
            after = body[j + 1:]
            if after and not after.startswith(" ") and not after.startswith("\t") \
                    and not after.startswith("//"):
                problems.append((i, t, "冒号「:」后面少了空格（应写成「键: 值」）"))

        # D) 顶层列表项：这一项没有归属到任何字段头上。
        #
        #    判定方式（按**缩进**找宿主，而不是只看上一行）：
        #    一个 "- " 项合法的前提，是它上面存在一个**缩进比它小**的字段头
        #    （以 ":" 结尾的行）。这样两类正确写法都能通过：
        #        authors:
        #          - name: 张三          <- 宿主 authors: 缩进 0 < 2
        #            affiliation: 1
        #          - name: 李四          <- 中间隔着 affiliation:，仍能找到 authors:
        #        authors:
        #        - name: 张三            <- YAML 允许「不缩进的序列」，缩进相等也合法
        #
        #    ⚠️ 旧实现只回看上一行，导致**第二个及以后的作者/单位必然被误报**
        #    （"  - name: 李四" 的上一行是 "    affiliation: 1"，既不是字段头
        #    也不是列表项）。任何 >= 2 位作者或 >= 2 个单位的论文都排不了版，
        #    tests/sample.md 自己就会失败。这是必须修掉的假阳性。
        if t.startswith("- "):
            indent = len(ln) - len(ln.lstrip(" "))
            owner = ""
            for k in range(i - 2, -1, -1):
                prev_raw = text.splitlines()[k]
                prev = prev_raw.strip()
                if not prev or prev.startswith("#"):
                    continue
                prev_indent = len(prev_raw) - len(prev_raw.lstrip(" "))
                # 缩进更深 = 属于上一个列表项的续行，跳过
                if prev_indent > indent:
                    continue
                # 同缩进的**兄弟列表项**不是宿主，但说明我们确实在序列里：
                # 继续向上找真正的字段头（否则第二个作者必被误报）。
                if prev.startswith("- ") and prev_indent == indent:
                    continue
                owner = prev
                break
            is_field_head = owner.endswith(":") or owner.endswith("：")
            if not is_field_head:
                problems.append(
                    (i, t, "这是顶层列表项，应挂在 authors: 或 affiliations: 下面"))

    # E) TAB 缩进
    for i, ln in enumerate(text.splitlines(), 1):
        if ln[:len(ln) - len(ln.lstrip())].count("\t") or "\t" in ln:
            problems.append((i, ln.strip(), "用了制表符（TAB）缩进，YAML 只允许空格"))

    # 去重（同一行可能命中多条，保留第一条即可）
    # 去重：同一行的**相同描述**只留一条，但允许同一行有多个不同问题
    seen: set[tuple[int, str]] = set()
    out: list[tuple[int, str, str]] = []
    for ln_no, content, desc in problems:
        key = (ln_no, desc)
        if key in seen:
            continue
        seen.add(key)
        out.append((ln_no, content, desc))
    return sorted(out, key=lambda x: x[0])


# 正确的 authors 写法示例（提示里统一引用，避免各处写法不一致）
_AUTHORS_EXAMPLE = (
    "    authors:\n"
    "      - name: 张三\n"
    "        affiliation: 1"
)


def _explain_yaml_error(text: str, err: Exception,
                        line_offset: int = 0) -> tuple[str, int, int]:
    """把 PyYAML 的报错翻译成「哪里错、怎么改」。

    先做一次**全量扫描**（见 _scan_front_matter_problems），把该头部里所有
    可识别的问题一次列全；扫描不到再退回 PyYAML 的定位信息。
    """
    lines = text.splitlines()
    offset_note = line_offset

    # ---- 优先：全量扫描 ----
    problems = _scan_front_matter_problems(text)
    if problems:
        head_line = problems[0][0]
        # PyYAML 的定位仅作为补充信息
        mk = getattr(err, "problem_mark", None)
        mark_line = (mk.line + 1) if mk is not None else 0
        problem = getattr(err, "problem", "") or str(err).splitlines()[0]

        parts = ["论文头部（--- 与 --- 之间）格式有误。"]
        parts.append("")
        if len(problems) == 1:
            parts.append("发现 1 处问题：")
        else:
            parts.append("发现 %d 处问题（都已列出，改完即可）：" % len(problems))
        parts.append("")
        for n, (ln_no, content, desc) in enumerate(problems, 1):
            shown = ln_no + offset_note
            parts.append("%d) 第 %d 行：%s" % (n, shown, desc))
            parts.append("   该行内容：%s" % content)
            parts.append("")

        parts.append("正确写法示例：")
        parts.append(_AUTHORS_EXAMPLE)
        parts.append("")
        parts.append("（YAML 的三条硬性规则：冒号必须是英文半角且后面跟一个空格；")
        parts.append("  只能用空格缩进、不能用 TAB；列表项「- 」要挂在字段下面。）")

        shown_head = head_line + offset_note if head_line else 0
        return "\n".join(parts), shown_head, 0

    # ---- 退回：按 PyYAML 的定位给提示 ----
    import re as _re
    line = column = 0
    mk = getattr(err, "problem_mark", None)
    if mk is not None:
        line, column = mk.line + 1, mk.column + 1
    problem = getattr(err, "problem", "") or str(err).splitlines()[0]

    hint = ""
    if "quoted" in problem or "quoted" in str(err):
        hint = "第 %d 行有一个引号没有闭合，请检查双引号或单引号是否成对。" % line
    if not hint:
        hint = ("请检查该行的缩进与冒号。YAML 的三条硬性规则：\n"
                "  * 冒号必须是英文半角且后面跟一个空格；\n"
                "  * 只能用空格缩进，不能混用 TAB；\n"
                "  * 列表项「- 」要挂在字段（如 authors:）下面。")

    snippet = lines[line - 1] if 1 <= line <= len(lines) else ""
    if line_offset and hint:
        hint = _re.sub(r"第 (\d+) 行",
                       lambda m: "第 %d 行" % (int(m.group(1)) + line_offset), hint)
    shown_line = line + line_offset if line else 0
    msg = ("论文头部（--- 与 --- 之间）格式有误。"
           "\n\n出错位置：第 %d 行，第 %d 列"
           "\n该行内容：%s"
           "\n\n原因：%s"
           "\n\n%s" % (shown_line, column, snippet or "(空)", problem, hint))
    return msg, shown_line, column
def _yaml_load(text: str, line_offset: int = 0) -> dict:
    try:
        import yaml  # PyYAML
    except ImportError:
        try:
            data = json.loads(text or "{}")
        except ValueError as e:
            raise FrontMatterError(
                "头部不是合法 JSON（当前环境缺少 PyYAML）：%s" % e) from e
        return data if isinstance(data, dict) else {}

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        msg, ln, col = _explain_yaml_error(text, e, line_offset)
        raise FrontMatterError(msg, line=ln, column=col) from e

    # ---- 解析成功也要复查：有些写法 PyYAML **不报错**却产出坏数据 ----
    # 实测：把列表符号写成 en-dash「– name: 张三」时，PyYAML 会把整行当成
    # 一个键 "– name"，于是 authors 里没有 name 字段 —— 静默产出错误结构。
    # 这种「解析成功但是错的」比直接报错危险得多，必须拦下。
    problems = _scan_front_matter_problems(text)
    if problems:
        ln_no, content, desc = problems[0]
        shown = ln_no + line_offset
        raise FrontMatterError(
            "论文头部（--- 与 --- 之间）有写法问题（YAML 虽能解析，但结果不对）。\n\n"
            "第 %d 行：%s\n"
            "该行内容：%s\n\n"
            "正确写法示例：\n%s"
            % (shown, desc, content, _AUTHORS_EXAMPLE), line=shown)

    return data if isinstance(data, dict) else {}


def split_front_matter(md_text: str) -> tuple[dict, str]:
    md_text = md_text.lstrip("\ufeff")
    m = _FRONT.match(md_text)
    if not m:
        return {}, md_text

    raw = m.group(1)
    meta = _yaml_load(raw, line_offset=1)   # 头部内容从文件第 2 行开始

    # ---- 静默丢失检测（实测踩到的真问题）--------------------------------
    # 若头部**有内容**却解析不出任何键，说明写法有问题。最典型的是用了
    # 中文全角冒号「：」—— YAML 会把整个头部当成一个普通字符串，于是
    # title 被悄无声息地丢掉、排版出去是空标题，用户完全不知道发生了什么。
    # 这种「静默成功」比直接报错危险得多，必须显式拦下。
    if not meta and raw.strip():
        # 形态 A：整份头部被当成「一个含冒号的字符串」
        #   title:你好   ->  PyYAML 不报错，把它当成值 "title:你好"，
        #   于是 meta 为空、title 被静默丢弃（实测踩到）。
        for i2, ln in enumerate(raw.splitlines(), 1):
            t = ln.strip()
            if not t or t.startswith("#") or t.startswith("- "):
                continue
            j = t.find(":")
            if j > 0 and t[j + 1:j + 2] not in ("", " ", "\t") and not t[j + 1:].startswith("//"):
                raise FrontMatterError(
                    "论文头部格式有误：第 %d 行的冒号「:」后面**少了空格**。\n\n"
                    "该行内容：%s\n\n"
                    "YAML 要求写成「键: 值」，冒号后必须有一个空格。\n"
                    "改成：\n"
                    "    %s\n\n"
                    "（\"title:你好\" 是错的，\"title: 你好\" 才对。\n"
                    " 这条也适用于 name / email / affiliation 等所有字段。）"
                    % (i2 + 1, t, t[:j + 1] + " " + t[j + 1:]),
                    line=i2 + 1)

        for i2, ln in enumerate(raw.splitlines(), 1):
            if "：" in ln and not ln.lstrip().startswith("#"):
                raise FrontMatterError(
                    "论文头部格式有误：第 %d 行用了中文全角冒号「：」，"
                    "YAML 只认英文半角冒号「:」。\n\n"
                    "该行内容：%s\n\n"
                    "改成英文冒号即可，例如：\n"
                    "    title: 你好\n\n"
                    "（若确实要用中文冒号，请把整行值用引号括起来：\n"
                    "    title: \"你好：世界\"）" % (i2 + 1, ln), line=i2 + 1)
        raise FrontMatterError(
            "论文头部（--- 与 --- 之间）有内容，但没能解析出任何字段。\n\n"
            "头部内容：\n%s\n\n"
            "每个字段要写成 键: 值 的形式（英文半角冒号 + 空格），例如：\n"
            "    title: 论文标题\n"
            "    authors:\n"
            "      - name: 张三\n"
            "        affiliation: 1"
            % raw.strip()[:400])

    return meta, md_text[m.end():]

# ------------------------------------------------------------------- build
def build(project_dir: str | Path, journal_id: str,
          md_path: str | Path | None = None) -> Path:
    """生成 main.typ / body.typ，返回 main.typ 路径。

    md_path：稿源路径，默认 paper.md。译文导出（决策 10）传
    paper.<lang>.md —— 同一期刊样式渲染两种语言，paper.md 不被触碰。
    """
    proj = Path(project_dir).resolve()
    md_path = Path(md_path) if md_path else proj / "paper.md"
    if not md_path.is_file():
        raise FileNotFoundError(f"找不到稿源文件：{md_path}")
    # journal_id 会被拼进 main.typ 的 #import 语句：必须限定为注册表里的已知 id，
    # 否则任意字符串可注入 Typst 代码 / 构造路径穿越。
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(journal_id or "")) \
            or not config_is_known_journal(journal_id):
        raise ValueError(f"未知或非法的期刊 id：{journal_id!r}")

    work = proj / WORK_DIRNAME
    (work / "templates").mkdir(parents=True, exist_ok=True)

    # 1) 同步模板副本（让工程自包含，模板升级后自动覆盖）
    #    注意：派生刊（如 cjc.typ）内部会 #import "cn-core.typ"，
    #    所以**母版也要一并拷贝**，否则派生刊编译时找不到被导入的母版。
    #    这里直接拷贝 templates/ 下所有 .typ，最稳且不会漏。
    tdir = templates_dir()
    cdir = custom_templates_dir()
    for src in sorted(tdir.glob("*.typ")):
        shutil.copy2(src, work / "templates" / src.name)
    # 自定义期刊模板（custom-templates/）同样拷入：工程自包含编译，
    # 不依赖 exe 目录里还留没留着模板。
    if cdir.is_dir():
        for src in sorted(cdir.glob("*.typ")):
            shutil.copy2(src, work / "templates" / src.name)
    # 注册表里引用但目录中缺失的模板，要明确报错（而不是等 typst 报 file not found）
    missing = [t for t in _all_templates()
               if not (tdir / t).exists() and not (cdir / t).exists()]
    if missing:
        raise FileNotFoundError(
            "以下模板不存在：%s\n"
            "（若刚新增期刊，请确认 templates/<刊名>.typ 已创建；\n"
            "若是自定义期刊，请确认它没有在外部被删除）" % ", ".join(missing))

    # 2) 拆分元信息
    meta, body_md = split_front_matter(md_path.read_text(encoding="utf-8"))
    (work / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 3) 正文 Markdown -> Typst（引用由 Pandoc 原生转成 #cite(<key>)）
    (work / "body.md").write_text(body_md, encoding="utf-8")
    proc = _run([
        pandoc_exe(), str(work / "body.md"),
        "-f", "markdown+tex_math_dollars+pipe_tables+footnotes",
        "-t", "typst",
        "-o", str(work / "body.typ"),
    ], cwd=proj, timeout=180)
    if proc.returncode != 0:
        raise _fail("Markdown 转换失败（pandoc）：", proc)

    # 4) 参考文献追加在正文之后（body.typ 在项目根，故直接写 ref.bib）
    body_typ = (work / "body.typ").read_text(encoding="utf-8")
    if (proj / "ref.bib").exists():
        body_typ += '\n#bibliography("ref.bib")\n'
    (proj / "body.typ").write_text(body_typ, encoding="utf-8")

    # 5) main.typ —— 换刊只改这一行 #import
    (proj / "main.typ").write_text(
        f'#import "{WORK_DIRNAME}/templates/{journal_id}.typ": {journal_id}\n'
        f'#show: {journal_id}.with(meta: json("{WORK_DIRNAME}/meta.json"))\n'
        f'#include "body.typ"\n',
        encoding="utf-8",
    )
    return proj / "main.typ"


def config_is_known_journal(journal_id) -> bool:
    """延迟调用 config.is_known_journal（避免模块级循环 import 的写法差异）。"""
    import config
    return config.is_known_journal(journal_id)


# ---------------------------------------------------------------- 编译/预览
def typst_compile(project_dir: str | Path, out_path: str | Path,
                  fmt: str = "pdf") -> str:
    """编译 main.typ 到 out_path。

    先编译到工程内的临时文件再拷出，避免 Typst 的 --root 限制导致
    无法写入工程外目录（例如用户选择导出到桌面）。
    """
    proj = Path(project_dir).resolve()
    main = proj / "main.typ"
    if not main.exists():
        raise FileNotFoundError(f"缺少 {main}，请先调用 build()")

    work = proj / WORK_DIRNAME
    work.mkdir(parents=True, exist_ok=True)
    tmp = work / f"_tmp_out.{fmt}"

    cmd = [typst_exe(), "compile", main.name, str(tmp), "--format", fmt]
    cmd += font_args()
    proc = _run(cmd, cwd=proj, timeout=300)
    if proc.returncode != 0:
        raise _fail("Typst 编译失败：", proc)

    out = Path(out_path)
    if not out.is_absolute():
        out = proj / out
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(tmp, out)
    return str(out)


def preview_pages(project_dir: str | Path, ppi: int = 110) -> list[str]:
    """把 main.typ 渲染成分页 PNG，返回按页序排列的路径列表。"""
    proj = Path(project_dir).resolve()
    main = proj / "main.typ"
    if not main.exists():
        raise FileNotFoundError(f"缺少 {main}，请先调用 build()")

    outdir = proj / WORK_DIRNAME / "preview"
    if outdir.exists():
        shutil.rmtree(outdir, ignore_errors=True)
    outdir.mkdir(parents=True, exist_ok=True)

    cmd = [
        typst_exe(), "compile", main.name,
        str(outdir / "page-{p}.png"),
        "--format", "png", "--ppi", str(ppi),
    ]
    cmd += font_args()
    proc = _run(cmd, cwd=proj, timeout=300)
    if proc.returncode != 0:
        raise _fail("Typst 预览渲染失败：", proc)

    def page_no(p: Path) -> int:
        m = re.search(r"(\d+)", p.stem)
        return int(m.group(1)) if m else 0

    return [str(p) for p in sorted(outdir.glob("page-*.png"), key=page_no)]

# ============================================================ 可选中文字预览
# 现状：预览是 --ppi 渲染的 PNG，**图片上的文字选不中**，所以「选中翻译」挂不上。
# 方案（动工前已实测，见 docs/translate-design.md 第 3 节）：
#     typst -> PDF -> PyMuPDF -> 内联 SVG
#
# 为什么不用 typst 自带的 --format svg：
#     实测它把文字转成纯矢量路径（<text> 节点数为 0），**照样选不中**。
# 为什么不用 --format html：
#     报错 "html export is only available when --features html"，官方标注
#     "under active development and incomplete"，不能作为依赖。
#
# 字体保真：PyMuPDF 生成的 SVG 用 font-family="SimHei" 引用**本机系统字体**，
# 换台没装该字体的机器预览就会变形。实测可从 PDF 提取**字体子集**并内联
# （SimHei 15 KB / SimSun 83 KB，均为合法 TTF 签名），故这里一律内联。
#
# PyMuPDF 是**可选依赖**（AGPL-3.0，不能捆绑进 MIT 主项目）：
#     未安装时 has_svg_preview() 为 False，调用方自动降级为 PNG 预览。

_FONT_PREFIX = re.compile(r"^[A-Z]{6}\+")


def _pymupdf():
    """延迟导入 PyMuPDF。未安装时返回 None（调用方据此降级）。"""
    try:
        import fitz  # noqa: F401
        return fitz
    except Exception:  # noqa: BLE001
        return None


def has_svg_preview() -> bool:
    """是否具备「可选中文字预览」能力（需要 PyMuPDF）。"""
    return _pymupdf() is not None


def svg_preview_reason() -> str:
    """不支持时的可读原因，供界面提示。"""
    if has_svg_preview():
        return ""
    return ("未安装 PyMuPDF，预览为 PNG 位图（文字无法选中）。"
            "如需在预览里选中文字翻译，请执行：pip install PyMuPDF")


def _font_css(doc) -> str:
    """把 PDF 内嵌字体子集转成 @font-face CSS（base64 内联）。

    PyMuPDF 1.23 的 doc.extract_font(xref) 返回 **4 个值**
    (name, ext, type, content)，不是常见文档里的 3 个——按 3 个解包会抛
    "too many values to unpack"（实测踩到的坑）。
    """
    import base64

    faces: dict[str, str] = {}
    for page in doc:
        try:
            fonts = page.get_fonts(full=True)
        except Exception:  # noqa: BLE001
            continue
        for f in fonts:
            xref, ext, base = f[0], f[1], f[3]
            # 去掉子集前缀 ABCDEF+ 得到 SVG 里引用的 font-family 名
            family = _FONT_PREFIX.sub("", base or "")
            if not family or family in faces:
                continue
            try:
                got = doc.extract_font(xref)
            except Exception:  # noqa: BLE001
                continue
            if not got or len(got) < 4:
                continue
            fext, data = got[1], got[-1]
            if not isinstance(data, (bytes, bytearray)) or len(data) < 32:
                continue
            # 只内联 TrueType/OpenType；CID 等格式浏览器无法直接吃
            head = bytes(data[:4])
            if head not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf"):
                continue
            fmt = "opentype" if head == b"OTTO" else "truetype"
            b64 = base64.b64encode(bytes(data)).decode("ascii")
            # 注：数学字形 NewCMMath 在 PDF 里是 CID 格式（非 TTF/OTF 签名），
            # 浏览器无法用 @font-face 内联，故被上面的签名检查跳过。
            # 渲染时若该字形缺失，公式可能显示为方块——这是**已知边界**，
            # 见 docs/translate-design.md 待验证项 #5。此处不强行内联，
            # 以免写入非法字体数据导致整页 SVG 渲染失败（更糟）。
            faces[family] = (
                "@font-face{font-family:'%s';src:url(data:font/%s;base64,%s)"
                " format('%s');font-weight:normal;font-style:normal;}"
                % (family.replace("'", ""), "otf" if fmt == "opentype" else "ttf",
                   b64, fmt)
            )
    return "<style>" + "".join(faces.values()) + "</style>" if faces else ""


def preview_font_gaps(pages: list[dict]) -> list[str]:
    """列出未被内联字体覆盖的字形族（供界面/校验提示，不静默）。

    已知：PDF 里的数学字形常为 CID 格式，无法内联。返回非空表示
    预览可能存在字形回退（公式显示为方块），应提示用户。
    """
    if not pages:
        return []
    svg = pages[0].get("svg", "")
    used = set(re.findall(r'font-family="([^"]+)"', svg))
    declared = set(re.findall(r"@font-face\{font-family:'([^']+)'", svg))
    return sorted(used - declared)


def _inject_style(svg: str, css: str) -> str:
    """把 @font-face 插到 <svg ...> 开标签之后。"""
    if not css:
        return svg
    i = svg.find(">")
    if i < 0:
        return svg
    return svg[: i + 1] + css + svg[i + 1:]


def preview_svg_pages(project_dir: str | Path) -> list[dict]:
    """把 main.typ 渲染成**文字可选中**的内联 SVG。

    返回 [{"svg": str, "width": str, "height": str, "page": int}, ...]。
    SVG 是矢量的，故不需要 --ppi；任意缩放都清晰。
    """
    fitz = _pymupdf()
    if fitz is None:
        raise RuntimeError(svg_preview_reason())

    proj = Path(project_dir).resolve()
    main = proj / "main.typ"
    if not main.exists():
        raise FileNotFoundError(f"缺少 {main}，请先调用 build()")

    work = proj / WORK_DIRNAME
    work.mkdir(parents=True, exist_ok=True)
    pdf = work / "_preview.pdf"

    cmd = [typst_exe(), "compile", main.name, str(pdf), "--format", "pdf"]
    cmd += font_args()
    proc = _run(cmd, cwd=proj, timeout=300)
    if proc.returncode != 0:
        raise _fail("Typst 预览编译失败：", proc)

    doc = fitz.open(str(pdf))
    try:
        css = _font_css(doc)
        pages: list[dict] = []
        for i, page in enumerate(doc):
            # text_as_path=False 是**关键**：保留 <text> 才能选中文字
            svg = page.get_svg_image(text_as_path=False)
            pages.append({
                "svg": _inject_style(svg, css),
                "width": "%.2fpt" % page.rect.width,
                "height": "%.2fpt" % page.rect.height,
                "page": i + 1,
            })
        return pages
    finally:
        doc.close()
