// ============================================================================
// 中文核心期刊样式（**参数化**母版）
//
// 用法（由 builder.py 生成的 main.typ 调用）：
//   #import "templates/cn-core.typ": cn-core
//   #show: cn-core.with(meta: json("meta.json"))
//   #include "body.typ"
//
// 具体期刊（计算机学报 / 电子学报 / 通信学报 …）通过 style 参数覆盖默认值，
// 见 templates/<刊名>.typ。**不传 style 时行为与旧版逐字节一致**。
//
// 版式依据：GB/T 7713.2 论文编写格式、GB/T 7714-2015 参考文献著录规则
//   * A4，页边距 2.5cm
//   * 正文 宋体 10.5pt（五号）
//   * 中文标题 黑体 16pt（三号）居中，英文标题为副标题
//   * 中英文双语摘要/关键词
//   * 中图分类号 / 文献标志码 / 基金项目
//   * 标题层级 1 / 1.1 / 1.1.1，黑体
//   * 图注在下（图1），表题在上（表1，三线表）
//   * 公式连续编号 (1)
//   * 参考文献 GB/T 7714-2015 顺序编码制，标题「参考文献」
// ============================================================================

#let cn-core(
  meta: none,
  style: (:),
  doc,
) = {
  // ---- 可调参数（默认 = 通用规范；具体期刊在 style 里覆盖） --------------
  let body_size   = style.at("body-size", default: 10.5pt)
  let title_size  = style.at("title-size", default: 16pt)
  let author_size = style.at("author-size", default: 12pt)
  let affil_size  = style.at("affil-size", default: 9pt)
  let h1_size     = style.at("h1-size", default: 12pt)
  let h2_size     = style.at("h2-size", default: 11pt)
  let h3_size     = style.at("h3-size", default: 10.5pt)
  let cap_size    = style.at("caption-size", default: 9pt)
  let abs_size    = style.at("abstract-size", default: 9pt)
  let margin      = style.at("margin", default: 2.5cm)
  let col_n       = style.at("columns", default: 1)
  let gutter      = style.at("gutter", default: 12pt)
  let leading     = style.at("leading", default: 0.95em)
  let bib_style   = style.at("bib-style", default: "gb-7714-2015-numeric")
  let bib_title   = style.at("bib-title", default: "参考文献")
  let fig_word    = style.at("figure-word", default: "图")
  let tab_word    = style.at("table-word", default: "表")
  let head_num    = style.at("heading-numbering", default: "1.1.1")

  // 字体覆盖（可选）：自定义期刊从投稿要求里识别到「正文宋体/标题黑体」等
  // 时，通过 style 传入。不传时行为与旧版逐字节一致（用下方默认三元组）。
  let body_font_opt   = style.at("body-font", default: none)
  let heading_font_opt = style.at("heading-font", default: none)
  let latin_font_opt  = style.at("latin-font", default: none)

  // 字体优先级：系统必装的中文 Windows 字体在前，开源思源字体兜底。
  let song = ("SimSun", "Source Han Serif SC", "Noto Serif CJK SC")   // 宋体
  let hei = ("SimHei", "Source Han Sans SC", "Noto Sans CJK SC")      // 黑体
  let latin = ("Times New Roman", "TeX Gyre Termes", "Libertinus Serif") // 西文衬线

  // 覆盖后的字体表：style 传了就用 style 的，否则回退默认三元组。
  // type(x) == array 判断是因为 style 值可能是字符串（单个字体）或数组。
  let body_fonts = if body_font_opt == none { song }
    else if type(body_font_opt) == array { body_font_opt } else { (body_font_opt,) }
  let heading_fonts = if heading_font_opt == none { hei }
    else if type(heading_font_opt) == array { heading_font_opt } else { (heading_font_opt,) }
  let latin_fonts = if latin_font_opt == none { latin }
    else if type(latin_font_opt) == array { latin_font_opt } else { (latin_font_opt,) }

  set page(
    paper: "a4",
    margin: margin,
    numbering: "1",
  )
  set text(
    size: body_size,
    font: body_fonts + latin_fonts,
    lang: "zh",
  )
  set par(justify: true, leading: leading)
  set math.equation(numbering: "(1)")

  // ---- 标题层级：1 / 1.1 / 1.1.1，黑体 ------------------------------------
  set heading(numbering: head_num)

  show heading.where(level: 1): it => {
    v(1.2em, weak: true)
    text(font: heading_fonts, size: h1_size, it)
    v(0.5em, weak: true)
  }
  show heading.where(level: 2): it => {
    v(0.9em, weak: true)
    text(font: heading_fonts, size: h2_size, it)
    v(0.4em, weak: true)
  }
  show heading.where(level: 3): it => {
    v(0.7em, weak: true)
    text(font: heading_fonts, size: h3_size, it)
    v(0.3em, weak: true)
  }

  // ---- 图：图注在下，图1 ---------------------------------------------------
  set figure(numbering: "1")
  show figure.where(kind: image): set figure(supplement: [#fig_word])
  show figure.caption.where(kind: image): it => {
    text(size: cap_size)[#text(font: heading_fonts)[#it.supplement #context it.counter.display(it.numbering)] #it.body]
  }

  // ---- 表：表题在上，表1 ---------------------------------------------------
  show table: set text(size: cap_size)
  show figure.where(kind: table): set figure(supplement: [#tab_word], numbering: "1")
  show figure.where(kind: table): set figure.caption(position: top)
  show figure.caption.where(kind: table): it => {
    text(size: cap_size)[#text(font: heading_fonts)[#it.supplement #context it.counter.display(it.numbering)] #it.body]
  }

  // ---- 参考文献：GB/T 7714-2015 顺序编码制 --------------------------------
  set bibliography(style: bib_style, title: bib_title)

  // ---- 元信息（title/abstract/keywords 为英文，_cn 后缀为中文）-------------
  let title = meta.at("title", default: "")            // 英文标题
  // 中文标题缺失时退回 title：很多用户稿源头部只有 title 一个标题字段，
  // 若不退回，中文期刊第 1 页最醒目的大标题位会是**空白**（用户实测反馈
  // 「我的标题呢」），而 title 反而只出现在下方的小号英文标题位。
  let title_cn_raw = meta.at("title_cn", default: "")
  let title_cn = if title_cn_raw != "" { title_cn_raw } else { title }
  let abstract = meta.at("abstract", default: "")      // 英文摘要
  let abstract_cn = meta.at("abstract_cn", default: "")// 中文摘要
  let keywords = meta.at("keywords", default: ())      // 英文关键词
  let keywords_cn = meta.at("keywords_cn", default: ())// 中文关键词
  let authors = meta.at("authors", default: ())
  let affiliations = meta.at("affiliations", default: ())
  let clc = meta.at("clc", default: "")           // 中图分类号
  let doccode = meta.at("doccode", default: "")   // 文献标志码
  let funding = meta.at("funding", default: "")   // 基金项目

  // 作者行：姓名 + 上标单位编号
  let author-line = authors.map(a => {
    [#a.at("name", default: "")#super[#a.at("affiliation", default: 0)]]
  }).join([, ])

  // 单位块：编号 + 单位(大学+学院) + 城市 + 国家
  let affil-block = affiliations.map(f => {
    let dept = f.at("dept", default: "")
    let org = f.at("org", default: "")
    let city = f.at("city", default: "")
    let country = f.at("country", default: "")
    let orgline = if dept == "" { org } else { org + dept }
    let rest = if city == "" { country } else { city + "，" + country }
    [#super[#f.at("id", default: 0)] #orgline#if rest != "" [，#rest]]
  }).join([\ ])

  // ---- 中文标题块（中文为主标题，英文为副标题）---------------------------
  align(center, text(font: heading_fonts, size: title_size)[#title_cn])
  v(0.8em)
  align(center, text(size: author_size)[#author-line])
  v(0.3em)
  align(center, text(size: affil_size)[#affil-block])
  v(0.8em)

  // 中文摘要与关键词
  if abstract_cn != "" {
    par(justify: true)[#text(font: heading_fonts)[摘要：] #abstract_cn]
    v(0.4em)
  }
  if keywords_cn != () and keywords_cn.len() > 0 {
    // map(str)：keywords 可能是 [123456] 这种整数数组，直接 join 会编译失败
    par(justify: true)[#text(font: heading_fonts)[关键词：] #(keywords_cn.map(str).join("；"))]
    v(0.5em)
  }

  // 中图分类号 / 文献标志码 / 基金项目（信息行）
  if clc != "" or doccode != "" or funding != "" {
    let info = ()
    if clc != "" { info.push([中图分类号：#clc]) }
    if doccode != "" { info.push([文献标志码：#doccode]) }
    if funding != "" { info.push([基金项目：#funding]) }
    par(justify: true)[#text(size: abs_size)[#info.join([　])]]
    v(0.6em)
  }

  // 英文标题、摘要、关键词
  // title_cn != title 这个条件很关键：上面「退回 title」时两者相等，
  // 若还照常渲染，同一行标题会在同一页**重复出现两次**。
  if title != "" and title_cn != title {
    align(center, text(size: 12pt, weight: "bold")[#title])
    v(0.6em)
  }
  if abstract != "" {
    par(justify: true)[#text(font: heading_fonts, size: abs_size)[Abstract: ] #text(size: abs_size)[#abstract]]
    v(0.4em)
  }
  if keywords != () and keywords.len() > 0 {
    par(justify: true)[#text(font: heading_fonts, size: abs_size)[Key words: ] #text(size: abs_size)[#(keywords.map(str).join(", ")).]]
    v(0.8em)
  }

  // 分隔线
  v(0.4em)
  line(length: 100%, stroke: 0.6pt)
  v(0.8em)

  // ---- 正文：默认单栏；派生刊可 style: ("columns": 2) ----------------------
  if col_n >= 2 {
    columns(2, gutter: gutter)[#doc]
  } else {
    doc
  }
}
