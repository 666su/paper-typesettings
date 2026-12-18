// ============================================================================
// 《计算机学报》（Chinese Journal of Computers, CJC）
// 版式依据：CCF A 类中文旗舰刊的公开投稿要求（A4、单栏、GB/T 7714、
//           中英文摘要与关键词、中图分类号 TP 打头、图题在下表题在上）。
//
// ⚠️ 诚实标注：本模板按官方规范 + 通用国标**派生**，未经编辑部模板逐像素比对。
//    上真刊前请按其最新《投稿须知》微调下方参数。
// ============================================================================
#import "cn-core.typ": cn-core

#let cjc(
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
    "author-size": 12pt,
    "affil-size": 9pt,
    "h1-size": 12pt,
    "h2-size": 11pt,
    "h3-size": 10.5pt,
    "caption-size": 9pt,
    "abstract-size": 9pt,
    "margin": 2.5cm,
    "columns": 1,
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
