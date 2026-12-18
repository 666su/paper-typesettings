// ============================================================================
// 《通信学报》（Journal on Communications）
// 版式依据：中国通信学会主办、EI 收录的中文核心刊；A4、正文单栏、
//           GB/T 7714 顺序编码制参考文献。
//
// ⚠️ 诚实标注：该刊官网投稿须知为动态页面、未取得可提取的排版细则，
//    本模板按中文科技期刊通用规范派生，**未经官方模板核对**。
// ============================================================================
#import "cn-core.typ": cn-core

#let txxb(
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
    "title-size": 15pt,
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
