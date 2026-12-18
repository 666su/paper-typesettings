# 规范稿源说明（paper.md + ref.bib）

你只需要维护**一个正文文件 `paper.md`** 和**一个参考文献文件 `ref.bib`**。
换期刊时正文不动，只有样式切换；参考文献自动按期刊格式重排。

字段约定：**`title` / `abstract` / `keywords` 一律是英文**；带 `_cn` 后缀的
（`title_cn` / `abstract_cn` / `keywords_cn`）是**中文**镜像，中文期刊用。

---

## 1. `paper.md` 结构

文件头部是 YAML 元信息（前后各一行 `---`），下面接 Markdown 正文。

````markdown
---
title: "A Scalable Coupled-Oscillator Array for Millimeter-Wave Sources"
title_cn: "面向毫米波源的可扩展耦合振荡器阵列"
authors:
  - name: "张三"
    affiliation: 1
    email: "zhangsan@univ.edu.cn"
  - name: "李四"
    affiliation: 2
affiliations:
  - id: 1
    dept: "电子信息学院"
    org: "某大学"
    city: "北京"
    country: "中国"
  - id: 2
    dept: "微电子学院"
    org: "某大学"
    city: "上海"
    country: "中国"
abstract: "This paper proposes ..."
abstract_cn: "本文提出一种……"
keywords: ["coupled oscillator", "millimeter-wave", "array"]
keywords_cn: ["耦合振荡器", "毫米波", "阵列结构"]
clc: "TN752"          # 中图分类号（中文期刊用）
doccode: "A"          # 文献标志码（中文期刊用）
funding: "国家自然科学基金(No. 12345678)"
---

# 引言

正文从这里开始……公式用 `$...$`（行内）或 `$$...$$`（独立行）：

$$ f = \frac{1}{2\pi\sqrt{LC}} $$

引用文献用 `[@key]`，多篇用 `[@k1; @k2]`，例如 `已有研究表明……[@ref1]`。

## 结构设计

### 1.1 小节

插入图片：`![图注文字](figures/result.png)`

| 参数 | 数值 | 单位 |
|------|------|------|
| 频率 | 30   | GHz  |
````

### YAML 字段表

| 字段 | 类型 | 内容 | 哪些期刊需要 |
|---|---|---|---|
| `title` | 字符串 | 英文标题 | 全部 |
| `title_cn` | 字符串 | 中文标题 | 中文期刊 |
| `authors` | 数组 | 作者（name/affiliation/email） | 全部 |
| `affiliations` | 数组 | 单位（id/dept/org/city/country） | 全部 |
| `abstract` | 字符串 | 英文摘要 | 全部 |
| `abstract_cn` | 字符串 | 中文摘要 | 中文期刊 |
| `keywords` | 数组 | 英文关键词 | 全部 |
| `keywords_cn` | 数组 | 中文关键词 | 中文期刊 |
| `clc` | 字符串 | 中图分类号 | 中文期刊 |
| `doccode` | 字符串 | 文献标志码 | 中文期刊 |
| `funding` | 字符串 | 基金项目 | 中文期刊 |

> **`title_cn` 可以留空。** 只写 `title` 时，中文期刊会把 `title` 同时用作中文标题
> （否则第 1 页最醒目的主标题位会是**空白**）。两者相同时不会重复渲染。
>
> **关键词建议写成带引号的字符串**：`keywords: ["123456"]`。
> 写成裸数字 `keywords: [123456, 789]` 也能编译（模板已做兜底），
> 但字符串才是规范写法。

## 2. 支持的 Markdown 子集

| 语法 | 写法 | 说明 |
|---|---|---|
| 标题 | `#` `##` `###` | 对应一/二/三级标题 |
| 粗体/斜体 | `**粗**` `*斜*` | |
| 行内公式 | `$E=mc^2$` | |
| 独立公式 | `$$ f=... $$` | 自动编号 (1)(2) |
| 图片 | `![图注](路径)` | 图注在下 |
| 表格 | 竖线表格 | 表题由「表格标题行」提供 |
| 列表 | `-` `1.` | |
| 引用 | `[@key]` / `[@k1; @k2]` | 自动按期刊样式重排 |
| 脚注 | `[^1]` | |

> 注意：不要在正文里裸写 `@单词`（如 `@1MHz`），会被当作引用键。要表达「在 1 MHz 处」请写成 `1 MHz`。

## 3. `ref.bib`

用 Zotero / Google Scholar / CNKI 导出的标准 BibTeX 即可：

```bibtex
@article{ref1,
  author  = {Zhang, San and Li, Si},
  title   = {Design of millimeter-wave oscillator arrays},
  journal = {IEEE Trans. Microw. Theory Techn.},
  volume  = {72},
  number  = {3},
  pages   = {1500--1510},
  year    = {2024},
  doi     = {10.1109/TMTT.2024.1234567}
}
```

导出/重排由 Typst 内置样式完成：
- IEEE → `"ieee"`（[1] 数字制）
- 中文核心 → `"gb-7714-2015-numeric"`（GB/T 7714-2015 顺序编码制）
