r"""稿源头部（YAML front matter）健壮性校验。

为什么单独一个脚本
------------------
用户实测踩到：头部写成 \`title：你好\`（中文全角冒号）时，PyYAML 会把整个头部
当成一个普通字符串，于是 **title 被静默丢弃、排版出来是空标题**，
而程序**没有任何提示**。这种「静默成功」比报错危险得多。

本脚本把该行为固化成断言：
  1. 各种写错方式都必须给出**可读的中文提示**（含行号），不能抛裸 traceback；
  2. **绝不静默丢弃**头部字段；
  3. 正常头部与无头部的情况**不能被误伤**。

用法：python tools/verify_front_matter.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from verifylib import Checks  # noqa: E402

from pipeline import builder  # noqa: E402


def main() -> int:
    c = Checks("稿源头部（YAML）健壮性校验")
    FME = builder.FrontMatterError

    # ------------------------------------------------ 1. 必须友好报错
    print("\n[1] 写错时必须给出可读提示（不是裸 traceback）")
    bad_cases = {
        "顶层列表项（写了 - name 却没 authors:）":
            "title: 你好\n- name: 你是什么\n",
        "中文全角冒号":
            "title：你好\n",
        "引号未闭合":
            "title: '你好\n",
        "TAB 缩进":
            "title: ok\nauthors:\n\t- name: 张三\n",
        # ---- 冒号后缺空格（用户实测最常见的写法错误之一）----
        "en-dash 当列表符号":
            "title: 你好\nauthors:\n  \u2013 name: 张三\n",
        "全角减号当列表符号":
            "title: 你好\nauthors:\n  \uff0d name: 张三\n",
        "首行冒号后缺空格":
            "title:你好\n",
        "缩进字段冒号后缺空格":
            "title: 你好\nauthors:\n  - name: 张三\n    affiliation:1\n",
        "email 冒号后缺空格":
            "title: 你好\nauthors:\n  - name: 张三\n    email:a@b.c\n",
    }
    for name, raw in bad_cases.items():
        md = "---\n%s---\n\n# 引言\n" % raw
        try:
            meta, body = builder.split_front_matter(md)
            # 中文冒号若被静默吞掉就是缺陷
            c.chk("%s 必须报错（不得静默通过）" % name, False,
                  "却返回了 meta=%s" % meta)
        except FME as e:
            msg = str(e)
            c.chk("%s -> 友好报错" % name, True)
            c.chk("  └ 含「第 N 行」定位", "第" in msg and "行" in msg, msg[:60])
            c.chk("  └ 不含裸 traceback", "Traceback" not in msg)
            c.chk("  └ 不含 PyYAML 英文术语",
                  "yaml.parser" not in msg and "ParserError" not in msg, msg[:60])
            # 缺空格的情况必须点明「少了空格」，只给泛泛提示等于没说
            if "缺空格" in name:
                c.chk("  └ 点明「冒号后少了空格」", "空格" in msg, msg[:60])
            if "中文全角冒号" in name:
                c.chk("  └ 点明「中文全角冒号」", "全角" in msg, msg[:60])
            if "列表项" in name:
                c.chk("  └ 给出 authors: 写法示例", "authors:" in msg, msg[:60])
        except Exception as e:  # noqa: BLE001
            c.chk("%s 必须是 FrontMatterError（不能是裸异常）" % name,
                  False, "%s: %s" % (type(e).__name__, e))

    # ------------------------------------------------ 2. 绝不静默丢弃
    print("\n[2] 绝不能静默丢弃头部字段（这是最危险的失效方式）")
    md = "---\ntitle：你好\n---\n\n# 引言\n"
    try:
        meta, _ = builder.split_front_matter(md)
        c.chk("中文冒号不得被静默忽略", bool(meta),
              "meta 为空说明 title 被悄悄丢弃了")
    except FME:
        c.chk("中文冒号被显式拦下（未静默丢弃）", True)

    # ------------------------------------------------ 3. 不能误伤正常输入
    print("\n[3] 正常输入不得被误伤")
    good = {
        "完整头部": "---\ntitle: 你好\nauthors:\n  - name: 张三\n    affiliation: 1\n---\n\n# 引言\n",
        "等价 JSON": "---\n{\"title\": \"hi\"}\n---\n\n# 引言\n",
        "无头部": "# 引言\n\n正文。\n",
        "空头部": "---\n---\n\n# 引言\n",
        "头部值里含中文冒号（用引号括起）":
            "---\ntitle: \"你好：世界\"\n---\n\n# 引言\n",
    }
    for name, md in good.items():
        try:
            meta, body = builder.split_front_matter(md)
            c.chk("%s 正常解析" % name, True)
            if name == "完整头部":
                c.chk("  └ title 被正确读出", meta.get("title") == "你好",
                      repr(meta))
                c.chk("  └ authors 被正确读出",
                      isinstance(meta.get("authors"), list)
                      and meta["authors"][0].get("name") == "张三", repr(meta))
            if name.startswith("头部值里含中文冒号"):
                c.chk("  └ 引号内的中文冒号不受影响",
                      meta.get("title") == "你好：世界", repr(meta))
        except FME as e:
            c.chk("%s 不应报错" % name, False, str(e)[:80])

    # ------------------------------------------------ 4. 正文与头部切分正确
    print("\n[4] 头部与正文必须正确切分")
    md = "---\ntitle: T\n---\n\n# 引言\n\n正文段落。\n"
    meta, body = builder.split_front_matter(md)
    c.chk("正文不含 YAML 分隔线", "---" not in body.split("\n")[0], repr(body[:20]))
    c.chk("正文保留 Markdown 内容", "# 引言" in body and "正文段落" in body)

    # ------------------------------------------------ 4.5 多错必须一次列全
    print("\n[4.5] 同一行/同一份头部有多个错误时，必须**一次列全**")
    # 用户实测：- name:你是什么 同时犯了「冒号缺空格」与「顶层列表项」两个错，
    # 旧实现只报一个，用户照提示改完仍是错的，得反复试错。
    dual = "---\ntitle: 你好\nkeywords: [a]\n- name:你是什么\n---\n\n# 引言\n"
    try:
        builder.split_front_matter(dual)
        c.chk("双错用例应报错", False)
    except FME as e:
        msg = str(e)
        c.chk("双错用例报错", True)
        c.chk("  └ 同时指出「缺空格」", "少了空格" in msg, msg[:80])
        c.chk("  └ 同时指出「顶层列表项」", "顶层列表项" in msg, msg[:80])

    # 解析成功但数据被悄悄写坏（en-dash 会被当成键名的一部分）
    bad_parse = "---\ntitle: 你好\nauthors:\n  \u2013 name: 张三\n---\n\n# 引言\n"
    try:
        meta, _ = builder.split_front_matter(bad_parse)
        c.chk("en-dash 不得静默产出坏数据", False,
              "却解析成了 %r" % (meta.get("authors"),))
    except FME:
        c.chk("en-dash 被显式拦下（未静默产出坏数据）", True)

    # 正常的 authors / affiliations 列表不得误报
    for name, md in {
        "正常 authors 列表": "---\ntitle: T\nauthors:\n  - name: 张三\n    affiliation: 1\n---\n\n# I\n",
        "正常 affiliations 列表": "---\ntitle: T\naffiliations:\n  - id: 1\n    org: X\n---\n\n# I\n",
        "值里含冒号但加了引号（合法）": "---\ntitle: \"A: B\"\n---\n\n# I\n",
        "URL 值不误判": "---\ntitle: T\nurl: https://example.com/a\n---\n\n# I\n",
        "中文冒号在引号内（合法）": "---\ntitle: \"你好：世界\"\n---\n\n# I\n",
    }.items():
        try:
            builder.split_front_matter(md)
            c.chk("%s 不被误报" % name, True)
        except FME as e:
            c.chk("%s 不被误报" % name, False, str(e)[:70])

    # ------------------------------------------------ 5. 异常携带行号
    print("\n[5] 异常必须携带**与文件一致**的行号（指错行等于没指）")
    # 顶层列表项：文件第 3 行
    try:
        builder.split_front_matter("---\ntitle: ok\n- name: x\n---\n\n# I\n")
        c.chk("应报错并携带行号", False)
    except FME as e:
        c.chk("FrontMatterError 带 line 属性", hasattr(e, "line"))
        c.chk("行号指向出错行（第 3 行）", getattr(e, "line", 0) == 3,
              "实际 line=%r" % getattr(e, "line", None))

    # 冒号缺空格：文件第 5 行（PyYAML 的 mark 会指向第 6 行，必须回溯纠正）
    md5 = "---\ntitle: 你好\nauthors:\n  - name: 张三\n    affiliation:1\n---\n"
    try:
        builder.split_front_matter(md5 + "\n# I\n")
        c.chk("缺空格应报错", False)
    except FME as e:
        c.chk("缺空格的行号回溯正确（第 5 行，不是第 6 行）",
              getattr(e, "line", 0) == 5,
              "实际 line=%r" % getattr(e, "line", None))

    # 中文冒号：文件第 2 行
    try:
        builder.split_front_matter("---\ntitle：你好\n---\n\n# I\n")
        c.chk("中文冒号应报错", False)
    except FME as e:
        c.chk("中文冒号的行号正确（第 2 行）", getattr(e, "line", 0) == 2,
              "实际 line=%r" % getattr(e, "line", None))

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())
