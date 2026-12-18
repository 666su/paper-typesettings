r"""自定义期刊：导入投稿要求 → 自动识别排版参数 → 生成可复用模板。

功能（对应需求：用户想投某本刊，把它的《投稿须知》文件/文字导入，
软件自动识别排版要求，生成属于该刊的排版模板，以自定义名字保存并复用）：

  1. detect_style(text)        规则启发式识别排版参数（中文 + 英文关键词）
  2. generate_template(...)    按识别参数生成一个 .typ 薄封装（委托给母版）
  3. save / load_all / delete  模板与本刊元数据落盘在用户模板目录
  4. extract_text_file(path)   从 txt/md/docx/pdf/tex 抽取投稿要求文本

诚实边界
--------
* 「自动识别」是**规则启发式**：期刊要求千差万别，规则只能覆盖常见参数
  （纸张/页边距/栏数/字号/行距/字体/参考文献样式/图题表题用词等）。
* 识别结果在界面上**可编辑**，识别不到的参数保留母版默认值——
  绝不假装精确（与 JOURNALS 里 verified 标注同一原则）。
* 生成的是**薄封装模板**：委托 cn-core / ieee-trans 两个已核对母版，
  只覆盖识别出的参数；换刊时正文仍一字不动。

模板存储位置
------------
默认 exe 同级 custom-templates/（便携，拷走目录即带走）；该目录不可写时
退回 %APPDATA%\论文排版\custom-templates\（与 settings.json 同一策略）。
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import config

USER_DIRNAME = "custom-templates"

# --------------------------------------------------------------------------
# 参数规格：前端表单按这个渲染，生成模板也按这个映射到 Typst 字面量
# --------------------------------------------------------------------------
PARAM_SPEC: dict[str, dict] = {
    "base": {
        "label": "基础母版", "type": "select",
        "options": ["cn-core", "ieee-trans"],
        "option_labels": {"cn-core": "中文母版（中文摘要/关键词）",
                          "ieee-trans": "IEEE 英文母版（西文双栏）"},
        "default": "cn-core",
    },
    "paper": {
        "label": "纸张", "type": "select",
        "options": ["a4", "us-letter"],
        "option_labels": {"a4": "A4", "us-letter": "US Letter"},
        "default": "a4",
    },
    "margin_cm": {"label": "页边距 (cm)", "type": "number", "default": 2.5},
    "columns": {"label": "栏数", "type": "select",
                "options": ["1", "2"], "default": 1},
    "body_size": {"label": "正文字号 (pt)", "type": "number", "default": 10.5},
    "leading": {"label": "行距（倍数/em）", "type": "number", "default": 1.4},
    "title_size": {"label": "主标题字号 (pt)", "type": "number", "default": 16},
    "caption_size": {"label": "题注字号 (pt)", "type": "number", "default": 9},
    "bib_style": {
        "label": "参考文献样式", "type": "select",
        "options": ["gb-7714-2015-numeric", "ieee", "apa"],
        "option_labels": {"gb-7714-2015-numeric": "GB/T 7714（顺序编码制）",
                          "ieee": "IEEE（数字制）", "apa": "APA（著者-出版年）"},
        "default": "gb-7714-2015-numeric",
    },
    "bib_title": {"label": "参考文献标题", "type": "text", "default": "参考文献"},
    "figure_word": {"label": "图注用词", "type": "text", "default": "图"},
    "table_word": {"label": "表题用词", "type": "text", "default": "表"},
    "heading_numbering": {"label": "标题编号样式", "type": "text", "default": "1.1.1"},
    "abstract_word": {"label": "摘要用词（英文）", "type": "text", "default": "Abstract"},
    "keywords_word": {"label": "关键词用词（英文）", "type": "text", "default": "Index Terms"},
    "body_font": {"label": "正文字体（逗号分隔）", "type": "text", "default": ""},
    "latin_font": {"label": "西文字体（逗号分隔）", "type": "text", "default": ""},
    "heading_font": {"label": "标题字体（逗号分隔）", "type": "text", "default": ""},
}

# 界面参数 id → 母版 style 键名（UI 用带下划线的 id，母版用连字符键名）
_STYLE_KEY = {
    "paper": "paper", "margin_cm": "margin", "columns": "columns",
    "body_size": "body-size", "leading": "leading",
    "title_size": "title-size", "caption_size": "caption-size",
    "bib_style": "bib-style", "bib_title": "bib-title",
    "figure_word": "figure-word", "table_word": "table-word",
    "heading_numbering": "heading-numbering",
    "abstract_word": "abstract-word", "keywords_word": "keywords-word",
    "body_font": "body-font", "latin_font": "latin-font",
    "heading_font": "heading-font",
}

# 母版只读其中一部分参数；生成时把「该母版不读的键」剔除，保持模板干净
_BASE_READS: dict[str, set[str]] = {
    "cn-core": {"margin_cm", "columns", "body_size", "leading", "title_size",
                "caption_size", "bib_style", "bib_title", "figure_word",
                "table_word", "heading_numbering", "body_font", "latin_font",
                "heading_font"},
    "ieee-trans": {"paper", "margin_cm", "columns", "body_size", "leading",
                   "title_size", "bib_style", "bib_title", "figure_word",
                   "table_word", "abstract_word", "keywords_word", "body_font",
                   "latin_font"},
}

# 中文字号 → pt（投稿要求里常写「正文五号」「标题黑体三号」）
CN_SIZE = {
    "初号": 42, "小初": 36, "一号": 26, "小一": 24, "二号": 22, "小二": 18,
    "三号": 16, "小三": 15, "四号": 14, "小四": 12, "五号": 10.5, "小五": 9,
    "六号": 7.5, "小六": 6.5, "七号": 5.5,
}

# 常见字体（Typst 里以 tuple 给出优先级：先系统必装，再开源兜底）
FONT_SPECS: dict[str, tuple[str, ...]] = {
    "song": ("SimSun", "Source Han Serif SC", "Noto Serif CJK SC"),
    "hei": ("SimHei", "Source Han Sans SC", "Noto Sans CJK SC"),
    "kai": ("KaiTi", "Kaiti SC", "STKaiti"),
    "fang": ("FangSong", "FangSong_GB2312", "STFangsong"),
    "times": ("Times New Roman", "TeX Gyre Termes", "Libertinus Serif"),
    "arial": ("Arial", "Helvetica", "Liberation Sans"),
}


def param_spec() -> dict:
    return PARAM_SPEC


# ------------------------------------------------------------------ 路径
def user_templates_dir() -> Path:
    """用户自定义模板目录（便携优先，退回 %APPDATA%）。"""
    return config.custom_templates_dir()


def _meta_path(journal_id: str) -> Path:
    return user_templates_dir() / (journal_id + ".json")


def _typ_path(journal_id: str) -> Path:
    return user_templates_dir() / (journal_id + ".typ")


# --------------------------------------------------------------- 工具
def _cn_ratio(text: str) -> float:
    """中文字符占比（用于判断「中文期刊 vs 英文期刊」）。"""
    total = sum(1 for ch in text if ch.isalnum())
    if not total:
        return 0.0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk / total


def _find_size(text: str, near: str, default: float) -> float:
    """在 near 关键词**之后**的一小段里找字号：先中文字号，再 pt/磅。

    只向后看 24 个字符，避免「正文：宋体五号…一级标题黑体四号」里把
    标题字号误当成正文字号（曾实测误识成 14pt）。返回命中值，
    没找到返回 default。near 是正则表达式。
    """
    for m in re.finditer(near, text, re.I):
        ctx = text[m.end(): m.end() + 24]
        for cn in sorted(CN_SIZE, key=len, reverse=True):
            if cn in ctx:
                return float(CN_SIZE[cn])
        mm = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅)", ctx, re.I)
        if mm:
            return float(mm.group(1))
    return default


def _find_margin_cm(text: str, default: float) -> float:
    """页边距：优先「页边距 … cm/mm」，再找 margin … in/cm。"""
    pats = [
        r"页边距[^。；\n]{0,24}",
        r"边距[^。；\n]{0,24}",
        r"margin[^.;\n]{0,30}",
    ]
    for pat in pats:
        for m in re.finditer(pat, text, re.I):
            ctx = m.group(0)
            mm = re.search(r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米|in|inch)", ctx, re.I)
            if mm:
                val = float(mm.group(1))
                unit = mm.group(2).lower()
                if unit in ("mm", "毫米"):
                    val /= 10.0
                if unit in ("in", "inch"):
                    val *= 2.54
                return round(val, 2)
    return default


def _find_leading(text: str, body_size: float, default: float) -> float:
    """行距：1.5 倍 → 1.5em；22 磅 → pt/正文字号 em。"""
    pat = (r"行距[^。；\n]{0,20}|行间距[^。；\n]{0,20}|"
           r"line\s?spacing[^.;\n]{0,30}|leading[^.;\n]{0,30}")
    for m in re.finditer(pat, text, re.I):
        ctx = m.group(0)
        mm = re.search(r"(\d+(?:\.\d+)?)\s*倍", ctx)
        if mm:
            return float(mm.group(1))
        mp = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅)", ctx, re.I)
        if mp and body_size:
            return round(float(mp.group(1)) / body_size, 2)
    return default


def _find_columns(text: str, default: int) -> int:
    low = text.lower()
    two = re.search(
        r"双栏|两栏|分两栏|双\s?栏|two[\s-]*column|double[\s-]*column|2[\s-]*column", low)
    one = re.search(
        r"单栏|单\s?栏|single[\s-]*column|one[\s-]*column|1[\s-]*column", low)
    if two and (not one or two.start() < one.start()):
        return 2
    if one:
        return 1
    return default


def _find_bib_style(text: str) -> str:
    """参考文献样式：国标 > (著者-出版年 vs IEEE 数次数) > 语言默认。

    数次数是为了处理「IEEE 投稿须知里顺带举例 APA」这类文本——
    IEEE 出现几十次而 APA 只出现一次时，不应误判成 APA。
    """
    low = text.lower()
    if re.search(r"gb[/\s]?t?\s?7714|gb7714|国标|顺序编码", low):
        return "gb-7714-2015-numeric"
    if re.search(r"著者[-—]出版年|author[\s-]year", low):
        return "apa"
    n_ieee = len(re.findall(r"ieee", low))
    n_apa = len(re.findall(r"\bapa\b|author[\s-]year", low))
    if n_apa > n_ieee:
        return "apa"
    if re.search(r"ieee|数字制", low):
        return "ieee"
    return "gb-7714-2015-numeric" if _cn_ratio(text) > 0.12 else "ieee"


_FONT_ORDER: list[tuple[str, tuple[str, ...]]] = [
    ("楷体", FONT_SPECS["kai"]),
    ("仿宋", FONT_SPECS["fang"]),
    ("黑体", FONT_SPECS["hei"]),
    ("宋体", FONT_SPECS["song"]),
    ("times new roman", FONT_SPECS["times"]),
    ("arial", FONT_SPECS["arial"]),
]


def _font_near(text: str, near: str) -> tuple[str, ...] | None:
    """在 near 关键词附近找字体名（正文说宋体、标题说黑体要分开取）。

    取上下文里**最先出现**的字体：避免「正文：宋体五号…标题黑体四号」
    的 +40 字窗口里先撞上黑体而把正文误判成黑体。
    """
    low = text.lower()
    for m in re.finditer(near, low):
        ctx = low[m.start(): m.end() + 40]
        best: tuple[str, ...] | None = None
        best_pos = 10 ** 9
        for name, fonts in _FONT_ORDER:
            pos = ctx.find(name)
            if 0 <= pos < best_pos:
                best = fonts
                best_pos = pos
        if best is not None:
            return best
    return None


def _find_latin_font(text: str) -> tuple[str, ...] | None:
    """全文范围找西文字体（Times New Roman / Arial）。"""
    low = text.lower()
    if "times new roman" in low:
        return FONT_SPECS["times"]
    if "arial" in low:
        return FONT_SPECS["arial"]
    return None


# ------------------------------------------------------------ 识别主入口
def detect_style(text: str) -> tuple[dict, list[str]]:
    """从投稿要求文字识别排版参数。返回 (style, hits)。

    style 的键与 PARAM_SPEC 一一对应，全部填上（识别不到用默认值），
    前端表单直接用它渲染；hits 是人类可读的识别摘要。
    """
    text = text or ""
    is_cn = _cn_ratio(text) > 0.12 or any(
        k in text for k in ("摘要", "关键词", "中图分类", "参考文献",
                            "学报", "期刊", "编辑部"))
    base = "cn-core" if is_cn else "ieee-trans"
    hits: list[str] = []
    style: dict[str, Any] = {}

    for k, s in PARAM_SPEC.items():
        style[k] = s["default"]

    style["base"] = base
    hits.append("基础母版：" + ("中文母版" if is_cn else "IEEE 英文母版"))

    # 纸张
    low = text.lower()
    if re.search(r"\ba4\b|a4纸|210\s*mm|16开|大16开", low):
        style["paper"] = "a4"
        hits.append("纸张：A4")
    elif re.search(r"us[\s-]?letter|letter\s*size|8\.5\s*[×x]\s*11|8\.5\s*in", low):
        style["paper"] = "us-letter"
        hits.append("纸张：US Letter")

    # 页边距
    style["margin_cm"] = _find_margin_cm(
        text, float(PARAM_SPEC["margin_cm"]["default"]))
    if style["margin_cm"] != float(PARAM_SPEC["margin_cm"]["default"]):
        hits.append("页边距：%.2f cm" % style["margin_cm"])

    # 栏数
    style["columns"] = _find_columns(text, 1 if is_cn else 2)
    hits.append("栏数：%s 栏" % style["columns"])

    # 正文/标题字号
    default_body = 10.5 if is_cn else 10.0
    default_title = 16.0 if is_cn else 24.0
    body = _find_size(text, r"正文|正文字号|全文|body|font\s?size", default_body)
    style["body_size"] = body
    hits.append("正文字号：%s pt" % body)
    style["title_size"] = _find_size(text, r"标题|题目|标题字号|title", default_title)
    hits.append("主标题字号：%s pt" % style["title_size"])

    # 行距
    style["leading"] = _find_leading(text, body, 1.4 if is_cn else 1.2)
    hits.append("行距：%s 倍" % style["leading"])

    # 参考文献样式
    style["bib_style"] = _find_bib_style(text)
    hits.append("参考文献：%s" % {
        "gb-7714-2015-numeric": "GB/T 7714 顺序编码制",
        "ieee": "IEEE 数字制", "apa": "APA 著者-出版年",
    }[style["bib_style"]])

    # 图题/表题用词与标题
    style["figure_word"] = "图" if is_cn else "Fig."
    style["table_word"] = "表" if is_cn else "TABLE"
    style["bib_title"] = "参考文献" if is_cn else "References"
    style["abstract_word"] = "Abstract"
    style["keywords_word"] = "Index Terms"

    # 字体：正文/标题分开找（「正文宋体、标题黑体」不能混着取）
    bf = _font_near(text, r"正文|正文字号|全文|正文格式|body|font\s?size")
    if bf:
        style["body_font"] = ", ".join(bf)
        hits.append("正文字体：" + style["body_font"])
    lf = _find_latin_font(text)
    if lf:
        style["latin_font"] = ", ".join(lf)
        hits.append("西文字体：" + style["latin_font"])
    # 英文期刊：正文通常就是西文字体（Times New Roman），识别到就显式写上
    if not bf and base == "ieee-trans" and lf:
        style["body_font"] = ", ".join(lf)
    hf = _font_near(text, r"标题|题目|标题字体|title")
    if hf:
        style["heading_font"] = ", ".join(hf)
        hits.append("标题字体：" + style["heading_font"])

    if len(hits) <= 1:
        hits.append("未识别到更多明确参数，其余项用默认值（可在下方修改）。")

    return style, hits


# ------------------------------------------------------------ 模板生成
def _emit_literal(key: str, val: Any) -> str | None:
    """把参数值转成 Typst 字面量；返回 None 表示该键不应输出。"""
    if key in ("body_font", "latin_font", "heading_font"):
        fonts = [f.strip() for f in str(val).split(",") if f.strip()]
        if not fonts:
            return None
        return "(" + ", ".join('"%s"' % f for f in fonts) + ")"
    if val is None or str(val) == "":
        return None
    if key == "margin_cm":
        return "%gcm" % float(val)
    if key in ("body_size", "title_size", "caption_size"):
        return "%gpt" % float(val)
    if key == "leading":
        return "%gem" % float(val)
    if key == "columns":
        return str(int(val))
    return '"%s"' % str(val)


def generate_template(journal_id: str, name: str, style: dict) -> str:
    """生成一个薄封装 .typ：委托母版，只传该母版认得的参数。"""
    base = str(style.get("base") or "cn-core")
    if base not in _BASE_READS:
        base = "cn-core"

    reads = _BASE_READS[base]
    lines = []
    for k in ("base", "paper", "margin_cm", "columns", "body_size", "leading",
              "title_size", "caption_size", "bib_style", "bib_title",
              "figure_word", "table_word", "heading_numbering",
              "abstract_word", "keywords_word", "body_font", "latin_font",
              "heading_font"):
        if k not in reads:
            continue
        lit = _emit_literal(k, style.get(k))
        if lit is not None:
            lines.append('    "%s": %s,' % (_STYLE_KEY.get(k, k), lit))

    block = "\n".join(lines) if lines else "    // 全部使用母版默认参数"

    return f"""\
// ============================================================================
// 自定义期刊模板：《{name}》
// 由「导入投稿要求 → 自动识别」生成于 {time.strftime("%Y-%m-%d %H:%M")}
// 基础母版：{base}。换刊时正文不动，只切样式。
// ============================================================================
#import "{base}.typ": {base}

#let {journal_id}(
  meta: none,
  doc,
) = {{
  // 被 show 规则消费的文档参数是**位置参数**（见 cjc.typ 顶部注释）。
  show: {base}.with(
    meta: meta,
    style: (
{block}
    ),
  )
  doc
}}
"""


def make_journal_id(name: str, existing: set[str]) -> str:
    """生成合法 Typst 标识符形式的期刊 id：custom_<slug>[_N]。"""
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name or "").strip("_").lower()
    if not slug:
        slug = "journal"
    if slug[0].isdigit():
        slug = "j_" + slug
    base = "custom_" + slug
    jid = base
    n = 1
    while jid in existing:
        n += 1
        jid = "%s_%d" % (base, n)
    return jid


# ------------------------------------------------------------ 存储
def save(name: str, style: dict, source_text: str = "",
         source_name: str = "") -> tuple[str, Path]:
    """保存自定义期刊：写 <id>.typ + <id>.json。返回 (journal_id, 模板路径)。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("请先填写期刊名称")
    if len(name) > 40:
        raise ValueError("期刊名称过长（最多 40 字）")

    d = user_templates_dir()
    d.mkdir(parents=True, exist_ok=True)
    existing = {p.stem for p in d.glob("*.json")}
    jid = make_journal_id(name, existing)

    # 保留调用方给的识别/编辑结果，只补齐缺失键的默认值
    style = {k: v for k, v in (style or {}).items()}
    for k, s in PARAM_SPEC.items():
        if k not in style:
            style[k] = s["default"]

    typ_text = generate_template(jid, name, style)
    _typ_path(jid).write_text(typ_text, encoding="utf-8")

    meta = {
        "id": jid,
        "label": name,
        "template": jid + ".typ",
        "func": jid,
        "note": "自定义期刊（投稿要求自动识别生成）",
        "levels": ["自定义"],
        "alias": "%s 自定义 期刊" % name,
        "verified": False,
        "custom": True,
        "base": str(style.get("base") or "cn-core"),
        "style": style,
        "source_name": source_name or "",
        "source": (source_text or "")[:300],
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _meta_path(jid).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return jid, _typ_path(jid)


def load_all() -> list[dict]:
    """读取全部自定义期刊元数据（损坏文件跳过，绝不因此卡死）。"""
    d = user_templates_dir()
    out: list[dict] = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            meta = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict) or not meta.get("id"):
            continue
        meta.setdefault("template", meta["id"] + ".typ")
        meta.setdefault("func", meta["id"])
        meta.setdefault("custom", True)
        out.append(meta)
    return out


def delete(journal_id: str) -> bool:
    """删除自定义期刊（.typ + .json）。返回是否删掉了东西。"""
    if not isinstance(journal_id, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,80}", journal_id):
        return False   # 只允许注册表生成的 id 形态，防止路径穿越删除任意文件
    removed = False
    for p in (_typ_path(journal_id), _meta_path(journal_id)):
        try:
            if p.exists():
                p.unlink()
                removed = True
        except OSError:
            pass
    return removed


# ------------------------------------------------------------ 文件抽取
def extract_text_file(path) -> tuple[str, str]:
    """从投稿要求文件抽取纯文本。返回 (text, 文件名)。

    支持 .txt / .md / .docx / .tex（Pandoc 抽取）与 .pdf（PyMuPDF 可选）。
    """
    p = Path(path)
    if not p.exists():
        raise ValueError("文件不存在：%s" % p)
    suffix = p.suffix.lower()
    name = p.name

    if suffix in (".txt", ".md", ".markdown"):
        return p.read_text(encoding="utf-8", errors="ignore"), name

    if suffix in (".docx", ".tex", ".latex"):
        frm = "docx" if suffix == ".docx" else "latex"
        try:
            r = subprocess.run(
                [config.pandoc_exe(), str(p.resolve()), "-f", frm, "-t", "plain",
                 "--wrap=none"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120, **config.no_window(),
            )
        except FileNotFoundError:
            raise ValueError("缺少 pandoc.exe，无法抽取该文件，请改用 .txt 或直接粘贴文字")
        if r.returncode != 0:
            raise ValueError("抽取文本失败：\n%s" % r.stderr[:500])
        return r.stdout, name

    if suffix == ".pdf":
        try:
            import fitz  # PyMuPDF（可选增强依赖）
        except ImportError:
            raise ValueError("PDF 抽取需要 PyMuPDF。请先把 PDF 另存为 .txt/.docx 再导入")
        text = []
        with fitz.open(str(p.resolve())) as doc:
            for page in doc:
                text.append(page.get_text())
        joined = "".join(text).strip()
        if not joined:
            raise ValueError("PDF 里没有可抽取的文字（可能是扫描件），请粘贴文字版")
        return joined, name

    raise ValueError("暂不支持 %s，请用 .txt / .md / .docx / .pdf / .tex" % suffix)
