// ============================================================================
// IEEE AWPL（Antennas and Wireless Propagation Letters）
// 版式依据：IEEE Letters 系刊为双栏短文体例，与 IEEEtran journal 模式基本一致。
//
// ⚠️ 诚实标注：本模板**复用 ieee-trans 母版**并只调了少量参数，
//    体现的是「IEEE 通用样式」，**不是** AWPL 编辑部模板的逐像素复刻。
//    严格投稿请以 IEEE 官方 IEEEtran.cls 为准。
// ============================================================================
#import "ieee-trans.typ": ieee-trans

#let ieee-awpl(
  meta: none,
  doc,
) = {
  // ⚠️ 注意：Typst 里被 show 规则消费的文档参数是**位置参数**，
  //    不能写成 `doc: doc`（会报 "the argument doc is positional"）。
  //    正确做法是用 show 规则把本层转交给母版，再把 doc 作为位置参数传出。
  show: ieee-trans.with(
    meta: meta,
    style: (
    "body-size": 10pt,
    "title-size": 20pt,
    "author-size": 11pt,
    "columns": 2,
    "gutter": 12pt,
    "bib-style": "ieee",
    "bib-title": "References",
  ),
  )
  doc
}
