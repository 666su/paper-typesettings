// ============================================================================
// 《电子学报》（Acta Electronica Sinica）
// 版式依据：中国电子学会主办、EI 收录的中文一级学报，采用**双栏**排版
//           （多数中文核心刊为单栏，双栏是本刊显著特征）。
//
// ⚠️ 诚实标注：本模板按该刊公开的录用修改要求 + 双栏特征派生，
//    栏宽与字号**未经官方模板逐像素比对**。上真刊前请核对后微调。
// ============================================================================
#import "cn-core.typ": cn-core

#let dzxb(
  meta: none,
  doc,
) = {
  // ⚠️ 注意：Typst 里被 show 规则消费的文档参数是**位置参数**，
  //    不能写成 `doc: doc`（会报 "the argument doc is positional"）。
  //    正确做法是用 show 规则把本层转交给母版，再把 doc 作为位置参数传出。
  show: cn-core.with(
    meta: meta,
    style: (
    "body-size": 10.5pt,
    "title-size": 16pt,
    "author-size": 11pt,
    "affil-size": 9pt,
    "h1-size": 11pt,
    "h2-size": 10.5pt,
    "h3-size": 10.5pt,
    "caption-size": 8.5pt,
    "abstract-size": 9pt,
    "margin": (top: 2.2cm, bottom: 2.2cm, left: 1.8cm, right: 1.8cm),
    "columns": 2,
    "gutter": 0.6cm,
    "leading": 0.95em,
    "bib-style": "gb-7714-2015-numeric",
    "bib-title": "参考文献",
    "figure-word": "图",
    "table-word": "表",
    "heading-numbering": "1.1.1",
  ),
  )
  doc
}
