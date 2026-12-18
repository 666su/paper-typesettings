// ============================================================================
// IEEE Transactions 期刊样式（还原 IEEEtran.cls journal 模式）
// 用法（由 builder.py 生成的 main.typ 调用）：
//   #import "templates/ieee-trans.typ": ieee-trans
//   #show: ieee-trans.with(meta: json("meta.json"))
//   #include "body.typ"
//
// 版式依据 IEEEtran.cls：
//   * US Letter 8.5in x 11in
//   * 正文 10pt Times（TeX Gyre Termes / Times New Roman）
//   * 双栏，栏宽 3.5in，栏距 1pc
//   * 标题 24pt 居中；作者 12pt 居中（上标数字对应单位）
//   * 摘要 / Index Terms 9pt，加粗斜体标签
//   * 一级标题 罗马数字 居中 小型大写；二级 斜体；三级 斜体
//   * 图注在下 Fig. 1.；表题在上 TABLE I；表正文 8pt
//   * 公式连续编号 (1)(2)...
//   * 参考文献 IEEE 数字制
// ============================================================================

#let ieee-trans(
  meta: none,
  style: (:),
  doc,
) = {
  // ---- 可调参数（默认 = IEEEtran journal 模式；派生刊在 style 里覆盖）------
  // A4 版式的 IEEE 系刊（部分 Trans 接受 A4）可通过 style: ("paper": "a4") 覆盖
  let paper_size = style.at("paper", default: "us-letter")
  let margin     = style.at("margin", default: (top: 0.75in, bottom: 1.0in, left: 0.625in, right: 0.625in))
  let body_size  = style.at("body-size", default: 10pt)
  let title_size = style.at("title-size", default: 24pt)
  let author_size = style.at("author-size", default: 12pt)
  let leading    = style.at("leading", default: 0.92em)
  let col_n      = style.at("columns", default: 2)
  let gutter     = style.at("gutter", default: 12pt)
  let fig_word   = style.at("figure-word", default: "Fig.")
  let tab_word   = style.at("table-word", default: "TABLE")
  let bib_style  = style.at("bib-style", default: "ieee")
  let bib_title  = style.at("bib-title", default: "References")
  let abs_word   = style.at("abstract-word", default: "Abstract")
  let kw_word    = style.at("keywords-word", default: "Index Terms")

  // 字体覆盖（可选）：自定义期刊从投稿要求识别到字体时通过 style 传入；
  // 不传时行为与旧版一致（Times New Roman 优先）。
  let body_font_opt  = style.at("body-font", default: none)
  let latin_font_opt = style.at("latin-font", default: none)
  let default_latin = ("Times New Roman", "TeX Gyre Termes", "Libertinus Serif")
  let body_fonts = if body_font_opt == none { () }
    else if type(body_font_opt) == array { body_font_opt } else { (body_font_opt,) }
  let latin_fonts = if latin_font_opt == none { default_latin }
    else if type(latin_font_opt) == array { latin_font_opt } else { (latin_font_opt,) }

  // ---- 页面与字体 ----------------------------------------------------------
  set page(
    paper: paper_size,
    margin: margin,
    numbering: "1",
  )
  set text(
    size: body_size,
    // 优先用系统必装的 Times New Roman；TeX Gyre Termes 作为开源替代兜底。
    font: body_fonts + latin_fonts,
    lang: "en",
  )
  set par(justify: true, leading: leading)
  set math.equation(numbering: "(1)")

  // ---- 标题层级编号：I. / A. / 1) -----------------------------------------
  // 注意：(..nums) 收集到的是 arguments（不是数组），需 .pos() 转成数组后才能
  // 用 first()/last()，否则报 "type arguments has no method first"。
  set heading(numbering: (..nums) => {
    let ns = nums.pos()
    if ns.len() == 1 { numbering("I.", ns.first()) }
    else if ns.len() == 2 { numbering("A.", ns.last()) }
    else if ns.len() == 3 { numbering("1)", ns.last()) }
    else { numbering("a.", ns.last()) }
  })

  show heading.where(level: 1): it => {
    v(1.4em, weak: true)
    align(center, smallcaps(it))
    v(0.6em, weak: true)
  }
  show heading.where(level: 2): it => {
    v(1.0em, weak: true)
    emph(it)
    v(0.4em, weak: true)
  }
  show heading.where(level: 3): it => {
    v(0.8em, weak: true)
    emph(it)
    v(0.3em, weak: true)
  }

  // ---- 图 / 表 -------------------------------------------------------------
  // 图：补充词 Fig.，图注在下
  show figure.where(kind: image): set figure(supplement: [#fig_word])
  show figure.where(kind: image): set figure.caption(position: bottom)
  // 表：补充词 TABLE，罗马数字，表题在上
  show figure.where(kind: table): set figure(supplement: [#tab_word])
  show figure.where(kind: table): set figure(numbering: "I")
  show figure.where(kind: table): set figure.caption(position: top)
  // 统一的 8pt 标题渲染：Fig. 1. / TABLE I.
  show figure.caption: it => text(size: 8pt)[
    #it.supplement #context it.counter.display(it.numbering). #it.body
  ]
  // 表格正文 8pt
  show table: set text(size: 8pt)

  // ---- 参考文献：IEEE 数字制，标题 References ------------------------------
  set bibliography(style: bib_style, title: [#bib_title])

  // ---- 元信息 --------------------------------------------------------------
  let title = meta.at("title", default: "")
  let abstract = meta.at("abstract", default: "")
  let keywords = meta.at("keywords", default: ())
  let authors = meta.at("authors", default: ())
  let affiliations = meta.at("affiliations", default: ())

  // 作者行：姓名 + 上标单位编号
  let author-line = if authors.len() == 0 { [] } else {
    authors.map(a => {
      [#a.at("name", default: "")#super[#a.at("affiliation", default: 0)]]
    }).join([, ])
  }

  // 单位块
  let affil-block = if affiliations.len() == 0 { [] } else {
    affiliations.map(f => {
      [#super[#f.at("id", default: 0)] #emph[#f.at("dept", default: "")] \
        #emph[#f.at("org", default: "")] \
        #emph[#f.at("city", default: "") #f.at("country", default: "")]]
    }).join([\ ])
  }

  // ---- 标题块（通栏） ------------------------------------------------------
  align(center, text(size: title_size)[#title])
  v(1.2em)
  align(center, text(size: author_size)[#author-line])
  v(0.3em)
  align(center, text(size: 9pt)[#affil-block])
  v(0.9em)

  if abstract != "" {
    par(justify: true)[#text(size: 9pt)[#emph[*#abs_word*—] #abstract]]
    v(0.6em)
  }
  if keywords.len() > 0 {
    // map(str)：稿源里 keywords 常写成 [123456] 这种**整数**数组，
    // 直接 join 两个以上整数会 "cannot join integer with string" 而整篇编译失败
    par(justify: true)[#text(size: 9pt)[#emph[*#kw_word*—] #(keywords.map(str).join(", ")).]]
    v(1.0em)
  }

  // ---- 正文：双栏 ----------------------------------------------------------
  // 注意：#doc 必须带 # —— columns(...)[...] 的 [...] 是 markup 模式，
  // 写成裸 doc 会渲染出字面文字 "doc" 而不是正文内容。
  if col_n >= 2 {
    columns(2, gutter: gutter)[#doc]
  } else {
    doc
  }
}