"""AI 翻译功能校验：切片恒等、结构保护、术语表、失败不静默、并发有序。

为什么这些断言必须存在（README 第 10 节）
------------------------------------------
翻译功能最危险的失效方式不是「报错」，而是**静默产出看似完整、实则损坏的译文**：
图没了、表格列错位、引用被模型改写、翻译到一半断网却拼出一篇缺段的稿子。
因此本脚本的每条断言都针对一类**静默损坏**。

关于「变异测试」——README 要求证明本脚本真的会变红
--------------------------------------------------
用法：
    python tools/verify_translate.py              # 正常运行
    python tools/verify_translate.py --mutate N   # 注入第 N 号变异后运行

注入变异会让**源码行为变坏**，若此时脚本仍然全绿，说明该断言是假通过。
可用 --list-mutations 查看变异清单。

本脚本不联网：全部用假翻译器驱动，绝不调用真实 API。
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from verifylib import Checks  # noqa: E402

import pipeline.translator as T  # noqa: E402

SAMPLE = ROOT / "tests" / "sample.md"
SPEC = ROOT / "spec" / "paper-format.md"


# --------------------------------------------------------------- 变异注入
MUTATIONS: dict[int, str] = {
    1: "让 split_blocks 丢掉最后一个块（破坏逐字节恒等）",
    2: "让 _is_sep_row 恒为 False（表格分隔行会被当普通行翻译）",
    3: "让 restore_inline 不再报告缺失占位符（静默吞掉引用/公式）",
    4: "让 translate_segments 逆序返回（译文错位）",
    5: "让 check_terms 恒返回空（术语告警失效）",
    6: "让 join_blocks 拼回时少拼一个块（破坏恒等）",
    7: "让 quality_failure_reason 恒返回空（内容质量门失效）",
    8: "让 restore_inline 不再报告重复/幻觉占位符（只报缺失）",
    9: "让 add_cjk_latin_spacing 恒原文返回（中英混排空格失效）",
    10: "让 filter_terms_for_document 恒返回全量（术语过滤失效）",
    11: "让 _system_for 恒返回基础提示词（术语按段注入失效）",
    12: "让重试合成块恒用原文（重试会丢掉已成功段的译文）",
    13: "让 retry_failed 直接返回旧译文（失败段重试失效）",
}


def _apply_mutation(n: int) -> str:
    """注入变异：篡改**已导入模块**里的函数（不碰磁盘上的源码）。"""
    if n == 1:
        orig = T.split_blocks

        def patched(md):
            bs = orig(md)
            return bs[:-1] if len(bs) > 1 else bs
        T.split_blocks = patched
        return MUTATIONS[1]

    if n == 2:
        # 真实地模拟「分隔行被当成普通行翻译」：让分隔行也进入可翻单元，
        # 并让渲染层不再识别它。只改 _is_sep_row 而不影响切分是不够的
        # ——那样没有任何可观察行为变化，正是变异测试要抓的假通过。
        T._is_sep_row = lambda line: False
        orig_collect = T.collect_units

        def patched_collect(blocks):
            us = orig_collect(blocks)
            for bi, b in enumerate(blocks):
                if b.kind == "table":
                    for li, ln in enumerate(b.text.splitlines(keepends=True)):
                        if ln.strip().startswith("|") and "---" in ln:
                            us.append(T.Unit(bi, "cell:%d:%d" % (li, 1), "TRANSLATED-SEP"))
            for u in us:
                u.masked, u.spans = T.protect_inline(u.text)
            return us
        T.collect_units = patched_collect
        return MUTATIONS[2]

    if n == 3:
        orig_restore = T.restore_inline
        T.restore_inline = lambda masked, spans: (orig_restore(masked, spans)[0], [])
        return MUTATIONS[3]

    if n == 4:
        orig = T.Translator.translate_segments

        def patched(self, texts, on_progress=None, cancel=None):
            return list(reversed(orig(self, texts, on_progress, cancel)))
        T.Translator.translate_segments = patched
        return MUTATIONS[4]

    if n == 5:
        T.check_terms = lambda translated, terms: []
        return MUTATIONS[5]

    if n == 6:
        orig_join = T.join_blocks

        def patched(blocks):
            if len(blocks) > 1:
                return orig_join(blocks[:-1])
            return orig_join(blocks)
        T.join_blocks = patched
        return MUTATIONS[6]

    if n == 7:
        T.quality_failure_reason = lambda s, t, lang: ""
        return MUTATIONS[7]

    if n == 8:
        orig_restore = T.restore_inline

        def patched(masked, spans):
            back, probs = orig_restore(masked, spans)
            return back, [p for p in probs if "缺失" in p]
        T.restore_inline = patched
        return MUTATIONS[8]

    if n == 9:
        T.add_cjk_latin_spacing = lambda text: text
        return MUTATIONS[9]

    if n == 10:
        T.filter_terms_for_document = lambda terms, source_md: list(terms)
        return MUTATIONS[10]

    if n == 11:
        T.Translator._system_for = lambda self, text: self.system
        return MUTATIONS[11]

    if n == 12:
        T._hybrid_blocks = lambda o, t, r: list(o)
        return MUTATIONS[12]

    if n == 13:
        def patched(orig_md, prev_out_md, failed_slots, translator, **kw):
            return prev_out_md, [], {
                "total": 0, "ok": 0, "failed": 0, "skipped": 0, "tokens": 0,
                "failed_indexes": [], "failed_slots": [], "retried": 0,
                "already_done": True, "pool": [],
            }
        T.retry_failed = patched
        return MUTATIONS[13]

    raise SystemExit("未知变异编号：%d" % n)


# --------------------------------------------------------------- 假翻译器
class FakeTranslator:
    """把每段加上 [译] 前缀，**逆序返回**以验证按 index 归位。"""

    def __init__(self, prefix: str = "[译]"):
        self.prefix = prefix
        self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

    def translate_segments(self, texts, on_progress=None, cancel=None):
        segs = []
        for i in range(len(texts) - 1, -1, -1):
            s = T.Segment(index=i, text=texts[i])
            s.translated = self.prefix + texts[i]
            s.status, s.tokens = "ok", 7
            segs.append(s)
            if on_progress:
                on_progress(len(segs), len(texts), s)
        return sorted(segs, key=lambda s: s.index)


class DropPlaceholders:
    """把含占位符的段译成不含占位符的文本（模拟模型吞掉公式/引用）。"""

    def __init__(self, slots: set):
        self.slots = slots
        self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

    def translate_segments(self, texts, on_progress=None, cancel=None):
        segs = []
        for i, t in enumerate(texts):
            s = T.Segment(index=i, text=t)
            s.translated = "no placeholders" if i in self.slots else ("[译]" + t)
            s.status = "ok"
            segs.append(s)
        return segs


class AllFail:
    def __init__(self):
        self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

    def translate_segments(self, texts, on_progress=None, cancel=None):
        return [T.Segment(index=i, text=t, status="failed", error="boom")
                for i, t in enumerate(texts)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mutate", type=int, default=0)
    ap.add_argument("--list-mutations", action="store_true")
    args = ap.parse_args()

    if args.list_mutations:
        for k in sorted(MUTATIONS):
            print("%d. %s" % (k, MUTATIONS[k]))
        return 0

    title = "AI 翻译功能校验"
    if args.mutate:
        desc = _apply_mutation(args.mutate)
        title += " ［已注入变异 %d: %s］" % (args.mutate, desc)
        print("!! 变异已注入：%s" % desc)
        print("!! 若下面仍然全绿，说明脚本存在假通过。\n")

    c = Checks(title)

    if not SAMPLE.exists():
        print("[SKIP] 未找到 tests/sample.md")
        return 2

    md = SAMPLE.read_text(encoding="utf-8")
    spec_md = SPEC.read_text(encoding="utf-8") if SPEC.exists() else ""

    # ------------------------------------------------ 1. 切片逐字节恒等
    print("\n[1] 切片器：split -> join 必须逐字节恒等")
    for name, text in (("tests/sample.md", md), ("spec/paper-format.md", spec_md)):
        if not text:
            continue
        blocks = T.split_blocks(text)
        c.chk("%s 切分后能逐字节还原" % name, T.join_blocks(blocks) == text,
              "%d 字符 -> %d 块" % (len(text), len(blocks)))
    for edge, label in (("", "空文件"), ("\n", "纯换行"), ("abc", "无换行结尾")):
        c.chk("边界：%s 可还原" % label,
              T.join_blocks(T.split_blocks(edge)) == edge)

    # ------------------------------------------------ 2. 块类型识别
    print("\n[2] 切片器：关键结构必须被识别为保护类")
    blocks = T.split_blocks(md)
    kinds = set(b.kind for b in blocks)
    for k in ("yaml", "math", "figure", "table"):
        c.chk("识别出 %s 块" % k, k in kinds)
    c.chk("YAML 块不被翻译",
          all(not b.is_translatable for b in blocks if b.kind == "yaml"))
    c.chk("公式块不被翻译",
          all(not b.is_translatable for b in blocks if b.kind == "math"))
    if spec_md:
        code_n = sum(1 for b in T.split_blocks(spec_md) if b.kind == "code")
        c.chk("spec 中识别出代码块", code_n >= 1, "找到 %d 个" % code_n)

    # ------------------------------------------------ 3. 行内原子片段
    print("\n[3] 行内保护：公式 / 引用 / 脚注 / 代码 / 链接")
    bt = chr(96)
    cases = [
        "见 [@ref1; @ref2]。",
        "频率为 $f_0$ 两个公式。",
        "代码 " + bt + "printf()" + bt + " 需保护。",
        "脚注 [^1] 与链接 [文本](https://e.com/a) 也要。",
    ]
    for s in cases:
        masked, spans = T.protect_inline(s)
        back, missing = T.restore_inline(masked, spans)
        c.chk("往返无损：%s" % s[:26].replace("\n", " "),
              back == s and not missing, "spans=%s" % spans)

    masked, spans = T.protect_inline("见 [@ref1] 与 $x$。")
    _, missing = T.restore_inline(masked.replace("[[0]]", "REF"), spans)
    c.chk("占位符被吞掉时必须报告缺失", bool(missing), "missing=%s" % missing)

    # ------------------------------------------------ 4. 翻译后结构不变
    print("\n[4] 结构保护：翻译前后图/表/公式/引用必须一致")
    out, units, rep = T.translate_document(md, FakeTranslator())
    ok, diffs = T.same_protected(md, out)
    c.chk("保护结构逐字节一致", ok, "; ".join(diffs))
    c.chk("表格形状（行数,列数）不变",
          T.table_shape(md) == T.table_shape(out),
          "%s -> %s" % (T.table_shape(md), T.table_shape(out)))
    c.chk("链接/图片目标未被改动",
          T.protected_fingerprint(md)["link_targets"]
          == T.protected_fingerprint(out)["link_targets"])
    c.chk("YAML 头逐字节不变",
          T.protected_fingerprint(md)["yaml"]
          == T.protected_fingerprint(out)["yaml"])
    c.chk("确实翻译了正文（不是原样返回）", out != md)

    # ------------------------------------------------ 5. 失败绝不静默
    print("\n[5] 失败路径：绝不静默产出损坏译文")
    allfail_out, _, rep_fail = T.translate_document(md, AllFail())
    c.chk("全部失败时逐字节返回原文", allfail_out == md,
          "failed=%d" % rep_fail["failed"])
    c.chk("全部失败被如实计入报告", rep_fail["failed"] == len(units),
          "%d/%d" % (rep_fail["failed"], len(units)))

    all_units = T.collect_units(T.split_blocks(md))
    ph_slots = set(i for i, u in enumerate(all_units) if u.spans)
    c.chk("样例稿中存在含占位符的段（否则本条断言无意义）", bool(ph_slots),
          "含占位符的段：%s" % sorted(ph_slots))
    drop_out, drop_units, drop_rep = T.translate_document(
        md, DropPlaceholders(ph_slots))
    c.chk("占位符丢失的段被判为失败",
          drop_rep["failed"] >= len(ph_slots),
          "failed=%d，期望>=%d" % (drop_rep["failed"], len(ph_slots)))
    c.chk("占位符丢失后保护结构仍然一致",
          T.same_protected(md, drop_out)[0])
    c.chk("失败项被列入 failed_slots 供界面显示",
          len(drop_rep["failed_slots"]) == drop_rep["failed"])

    # ------------------------------------------------ 6. 并发有序
    print("\n[6] 并发：结果必须按原文顺序归位")
    c.chk("逆序完成的引擎仍产出顺序正确的标题",
          out.index("[译]引言") < out.index("[译]结构设计")
          < out.index("[译]仿真结果"))

    tr = T.Translator.__new__(T.Translator)
    tr.pool = type("P", (), {
        "snapshot": staticmethod(lambda: []),
    })()
    tr.system, tr.max_workers, tr.retries = "s", 4, 0
    tr.review_pool, tr.review_prompt = None, ""

    def fake_one(self, text, cancel):
        return "[译]" + text, 1, ""
    _orig_one = T.Translator._one   # 打桩前记下，本段结束后还原（后续段落要用真实实现）
    T.Translator._one = fake_one
    segs = T.Translator.translate_segments(tr, ["a", "b", "c", "d", "e"])
    c.chk("translate_segments 按 index 升序返回",
          [s.index for s in segs] == [0, 1, 2, 3, 4],
          str([s.index for s in segs]))
    c.chk("内容与输入一一对应",
          [s.translated for s in segs] == ["[译]a", "[译]b", "[译]c", "[译]d", "[译]e"])
    T.Translator._one = _orig_one

    # ------------------------------------------------ 7. 取消语义
    print("\n[7] 取消：与失败分开，且已翻部分不丢")

    class CancelMid:
        def __init__(self):
            self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

        def translate_segments(self, texts, on_progress=None, cancel=None):
            segs = []
            for i, tx in enumerate(texts):
                s = T.Segment(index=i, text=tx)
                if i < 2:
                    s.translated, s.status = "[译]" + tx, "ok"
                else:
                    s.status = "skipped"
                segs.append(s)
            return segs

    c_out, _, c_rep = T.translate_document(md, CancelMid())
    c.chk("取消的段计入 skipped 而非 failed", c_rep["failed"] == 0,
          "failed=%d skipped=%d" % (c_rep["failed"], c_rep["skipped"]))
    c.chk("已翻部分保留", c_rep["ok"] == 2, "ok=%d" % c_rep["ok"])
    c.chk("取消后结构仍未被破坏", T.same_protected(md, c_out)[0])

    # ------------------------------------------------ 8. 术语表
    print("\n[8] 术语表：解析 / 两级覆盖 / 告警 / 提示词")
    tsv = ("source\ttarget\tnote\n"
           "锁相环\tphase-locked loop\tPLL\n"
           "阵列化\tarrays of\t\n"
           "\n"
           "# 注释行应被忽略\n"
           "列数不足行\n")
    terms = T.parse_terms_tsv(tsv)
    c.chk("解析出 2 条术语（忽略注释/空行/坏行）", len(terms) == 2,
          "得到 %d 条" % len(terms))
    c.chk("备注被解析", any(t.note for t in terms))

    g = [T.Term("锁相环", "PLL"), T.Term("耦合", "coupling")]
    p = [T.Term("锁相环", "phase-locked loop (PLL)")]
    merged = dict((t.source, t.target) for t in T.merge_terms(g, p))
    c.chk("工程级覆盖全局级（决策 12）",
          merged.get("锁相环") == "phase-locked loop (PLL)", str(merged))
    c.chk("全局级独有项保留", merged.get("耦合") == "coupling")

    # 注意：术语表要求「锁相环 => PLL」。此处译文用了中文原词而非指定译法，
    # 必须被识别为未遵守。（原先误用含 "PLL" 字面量的句子，属测试自身写错。）
    unmatched = T.check_terms("本文使用了锁相环结构与 coupling 网络", list(g))
    c.chk("未遵守的术语被识别出来",
          [t.source for t in unmatched] == ["锁相环"], str(unmatched))
    c.chk("已遵守的术语不误报",
          T.check_terms("锁相环 PLL 与 coupling", list(g)) == [])
    c.chk("术语提示词包含指定译法",
          "phase-locked loop (PLL)" in T.build_term_hint(list(p)))

    # ------------------------------------------------ 9. 引擎基础设施
    print("\n[9] 引擎：多 Key 轮询 / 熔断 / 限流识别 / 提示词")
    pool = T.KeyPool([T.LlmEndpoint("http://a/v1", "m", "k", "A"),
                      T.LlmEndpoint("http://b/v1", "m", "k", "B")],
                     fail_threshold=2, cooldown=99)
    labels = [pool.acquire()[1].label for _ in range(4)]
    c.chk("多 Key 轮询生效", labels == ["A", "B", "A", "B"], str(labels))
    pool.report_fail(0, rate_limited=True)
    pool.report_fail(0, rate_limited=True)
    after = [pool.acquire()[1].label for _ in range(3)]
    c.chk("连续失败后熔断该 Key", "A" not in after, str(after))
    snap = pool.snapshot()
    c.chk("熔断状态可回报给界面", any(s["cooling"] for s in snap), str(snap))
    c.chk("识别 HTTP 429 为限流", T._looks_rate_limited(429, ""))
    c.chk("识别文案中的 rate limit",
          T._looks_rate_limited(400, "Rate limit exceeded"))
    c.chk("普通错误不误判为限流",
          not T._looks_rate_limited(400, "invalid api key"))
    sp = T.make_system_prompt("English", "术语：锁相环 => PLL", "IEEE 风格")
    c.chk("系统提示词含目标语言", "English" in sp)
    c.chk("系统提示词含术语表", "PLL" in sp)
    c.chk("系统提示词要求保留占位符", "[[0]]" in sp)

    # ------------------------------------------------ 10. 表格列数守护
    print("\n[10] 表格：译文注入竖线也不能改变列数")

    class MergeCells:
        def __init__(self):
            self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

        def translate_segments(self, texts, on_progress=None, cancel=None):
            segs = []
            for i, tx in enumerate(texts):
                s = T.Segment(index=i, text=tx)
                s.translated = "[译]|注入|竖线" + tx
                s.status = "ok"
                segs.append(s)
            return segs

    inj_out, units_inj, _ = T.translate_document(md, MergeCells())
    c.chk("单元格注入竖线后表格列数不变",
          T.table_shape(md) == T.table_shape(inj_out),
          "%s -> %s" % (T.table_shape(md), T.table_shape(inj_out)))
    # 只在**表格块内**断言拒收：同一段注入文本也会落进段落/标题，
    # 而那里竖线无害、本就不该拒收（断言写宽会变成误报）。
    inj_tables = "".join(b.text for b in T.split_blocks(inj_out) if b.kind == "table")
    c.chk("单元格注入竖线后表格内被拒收（保留原文而非硬拼）",
          "|注入|" not in inj_tables)
    c.chk("被拒收的单元格确实是 failed 状态",
          any(u.slot.startswith("cell:") and u.status == "failed" for u in units_inj))
    # 分隔行是列结构的定义，必须**逐字节**不变（比列数更严格，
    # 也是抓「_is_sep_row 失效」这类变异的关键断言）
    c.chk("表格分隔行逐字节保持不变",
          T.protected_fingerprint(md)["table_seps"]
          == T.protected_fingerprint(inj_out)["table_seps"],
          "%s" % T.protected_fingerprint(inj_out)["table_seps"])


    # 结构危险必须被**拒收**（而不只是列数恰好没变）
    c.chk("单元格译文含竖线时被判为结构危险",
          bool(T.structural_hazard("table", "cell:2:1", "[译]|注入|")))
    c.chk("段落译文含空行时被判为结构危险",
          bool(T.structural_hazard("paragraph", "text", "第一行\n\n第二行")))
    c.chk("标题译文含换行时被判为结构危险",
          bool(T.structural_hazard("heading", "text", "标题\n第二行")))
    c.chk("图注译文含方括号时被判为结构危险",
          bool(T.structural_hazard("figure", "alt", "图[1]注")))
    c.chk("正常单元格译文不被误判",
          not T.structural_hazard("table", "cell:2:1", "30 GHz"))
    c.chk("正常段落译文不被误判",
          not T.structural_hazard("paragraph", "text", "这是一段正常的译文。"))

    # ------------------------------------------------ 11. 内容质量门
    print("\n[11] 质量门：整段没翻 / 照抄原文必须被识别并带因重试")
    q = T.quality_failure_reason
    en_long = ("We propose a novel method for wireless networks "
               "and evaluate the proposed scheme thoroughly.")
    zh_long = "本文提出了一种新型无线网络方法，并对其进行了详细的仿真验证。"
    c.chk("英文原样返回给中文目标 -> 判为未翻译",
          "未翻译" in q(en_long, en_long, "zh"), q(en_long, en_long, "zh"))
    c.chk("正常中文译文不误报", q(en_long, zh_long, "zh") == "")
    copied = ("我们提出了一种方法。We propose a novel method for wireless networks "
              "and evaluate the proposed scheme thoroughly.")
    c.chk("大段照抄原文 -> 判为照抄",
          "照抄" in q(en_long, copied, "zh"), q(en_long, copied, "zh"))
    c.chk("短单元格豁免（术语原样保留不算失败）",
          q("30 GHz", "30 GHz", "zh") == "")
    c.chk("中文原文 + 英文译出 -> 通过", q(zh_long, "This paper proposes ...", "en") == "")
    c_chk = q(zh_long, zh_long, "en")
    c.chk("中文原文原样返回给英文目标 -> 判为未翻译", "未翻译" in c_chk, c_chk)
    half = zh_long + " This paper proposes a method."
    c_chk2 = q(zh_long, half, "en")
    c.chk("中文占比过高 -> 判为仍为中文", "仍为中文" in c_chk2, c_chk2)
    c.chk("未指定目标语言时质量门关闭", q(en_long, en_long, "") == "")

    # 引擎级集成：假 _chat_once，全程不联网
    pool_q = T.KeyPool([T.LlmEndpoint("http://fake/v1", "m", "k")])
    calls: list[tuple[str, str]] = []

    def chat_ok(ep, system, user, temperature=0.2):
        calls.append((system, user))
        if len(calls) == 1:
            return en_long, 5            # 首次：原样返回（没翻）
        return zh_long, 7                # nudge 后：正常译文

    _orig_chat = T._chat_once
    T._chat_once = chat_ok
    try:
        eng_q = T.Translator(pool_q, system_prompt="S", retries=0,
                             target_lang="zh")
        out_q, tok_q, err_q = eng_q._one(en_long, None)
    finally:
        T._chat_once = _orig_chat
    c.chk("质量门失败后自动带因 nudge 重试一次", len(calls) == 2,
          "调用 %d 次" % len(calls))
    c.chk("nudge 消息带上失败原因与原文",
          len(calls) == 2 and "质量检查" in calls[1][1] and en_long in calls[1][1])
    c.chk("nudge 成功后该段正常返回", err_q == "" and out_q == zh_long and tok_q == 12,
          "err=%r tok=%d" % (err_q, tok_q))

    def chat_bad(ep, system, user, temperature=0.2):
        return en_long, 5                # 永远不翻

    T._chat_once = chat_bad
    try:
        out_b, _tok_b, err_b = eng_q._one(en_long, None)
        eng_off = T.Translator(pool_q, system_prompt="S", retries=0,
                               target_lang="")   # 关闭质量门（向后兼容）
        out_off, _tok_o, err_off = eng_off._one(en_long, None)
    finally:
        T._chat_once = _orig_chat
    c.chk("nudge 后仍没翻 -> 该段判负（保留原文，不产出假译文）",
          out_b == "" and err_b.startswith("质量检查失败"), "%r %r" % (out_b, err_b))
    c.chk("target_lang 为空时质量门关闭（原文直通）",
          out_off == en_long and err_off == "", "%r %r" % (out_off, err_off))

    def chat_cn(ep, system, user, temperature=0.2):
        return "这是一个CNN模型的测试。", 3

    T._chat_once = chat_cn
    try:
        out_sp, _t_s, err_sp = eng_q._one("This is a CNN model.", None)
    finally:
        T._chat_once = _orig_chat
    c.chk("目标中文时引擎出口自动补中英混排空格",
          err_sp == "" and out_sp == "这是一个 CNN 模型的测试。", out_sp)

    # ------------------------------------------------ 12. 占位符恰好一次
    print("\n[12] 占位符：缺失/重复/幻觉全部拒收（恰好一次契约）")
    orig_text = "见 [@ref1] 与 $x$。"
    masked12, spans12 = T.protect_inline(orig_text)
    back12, probs12 = T.restore_inline(masked12, spans12)
    c.chk("恰好一次时正常还原且零问题",
          back12 == orig_text and probs12 == [], str(probs12))
    _, p_miss = T.restore_inline(masked12.replace("[[0]]", "REF"), spans12)
    c.chk("缺失占位符被报告", any("缺失" in p for p in p_miss), str(p_miss))
    _, p_dup = T.restore_inline(masked12 + "再来 [[0]]", spans12)
    c.chk("重复占位符被报告", any("重复" in p for p in p_dup), str(p_dup))
    _, p_hall = T.restore_inline(masked12 + " 幻觉 [[9]]", spans12)
    c.chk("幻觉占位符被报告", any("多出" in p for p in p_hall), str(p_hall))

    class DupPlaceholder:
        """把含 [[0]] 的段多抄一个 [[0]]（模拟模型把公式抄两遍）。"""

        def __init__(self):
            self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

        def translate_segments(self, texts, on_progress=None, cancel=None):
            segs = []
            for i, t in enumerate(texts):
                s = T.Segment(index=i, text=t)
                s.translated = (t + " [[0]]") if "[[0]]" in t else ("[译]" + t)
                s.status = "ok"
                segs.append(s)
            return segs

    dup_out, _, dup_rep = T.translate_document(md, DupPlaceholder())
    c.chk("重复占位符的段被判为失败（不硬拼重复公式）",
          dup_rep["failed"] >= 1, "failed=%d" % dup_rep["failed"])
    c.chk("重复占位符场景下保护结构仍一致", T.same_protected(md, dup_out)[0])

    # ------------------------------------------------ 13. 中英混排空格
    print("\n[13] 中英混排空格：幂等、不碰占位符、不动英文原文")
    sp_in = T.add_cjk_latin_spacing
    c.chk("CJK 后接拉丁字母补空格", sp_in("使用CNN技术") == "使用 CNN 技术",
          sp_in("使用CNN技术"))
    c.chk("CJK 前接拉丁字母补空格", sp_in("基于OFDM的系统") == "基于 OFDM 的系统",
          sp_in("基于OFDM的系统"))
    c.chk("数字与中文之间补空格", sp_in("如图2所示") == "如图 2 所示",
          sp_in("如图2所示"))
    once = sp_in("使用CNN技术如图2所示")
    c.chk("幂等：重复应用结果不变", sp_in(once) == once, sp_in(once))
    c.chk("已有空格不重复插入", sp_in("使用 CNN 技术") == "使用 CNN 技术")
    c.chk("占位符不被插入空格（方括号非字母数字）",
          sp_in("见[[0]]所示") == "见[[0]]所示", sp_in("见[[0]]所示"))
    c.chk("纯英文/纯中文不受影响",
          sp_in("Hello world 世界你好") == "Hello world 世界你好",
          sp_in("Hello world 世界你好"))

    # ------------------------------------------------ 14. 术语过滤与按段注入
    print("\n[14] 术语：按文档过滤（防误报）+ 按段命中注入（省注意力）")
    doc_terms = [T.Term("锁相环", "PLL"), T.Term("never_in_doc", "X")]
    got = T.filter_terms_for_document(doc_terms, "本文研究锁相环的实现。")
    c.chk("原文未出现的术语被过滤掉",
          [t.source for t in got] == ["锁相环"], str([t.source for t in got]))
    c.chk("英文术语大小写不敏感命中",
          len(T.filter_terms_for_document(
              [T.Term("PLL", "锁相环")], "the pll works well")) == 1)
    c.chk("空 source 词条不炸",
          T.filter_terms_for_document([T.Term("", "x")], "text") == [])

    eng_t = T.Translator(pool_q, system_prompt="BASE",
                         terms=[T.Term("锁相环", "PLL")])
    c.chk("本段出现术语 -> 注入该条目",
          "PLL" in eng_t._system_for("本文提出锁相环结构"))
    c.chk("本段无术语 -> 只用基础提示词",
          eng_t._system_for("无关的一段话") == "BASE")
    c.chk("注入内容与 build_term_hint 一致",
          eng_t._system_for("锁相环").endswith(
              T.build_term_hint([T.Term("锁相环", "PLL")])))

    # ------------------------------------------------ 15. 提示词强化条款
    print("\n[15] 提示词：人名/碎片/防注入/数字条款落地")
    sp15 = T.make_system_prompt("English")
    c.chk("目标语言替换仍生效", "English" in sp15 and "目标语言" not in sp15)
    c.chk("占位符示例条款仍在", "[[0]]" in sp15)
    c.chk("数字保留条款", "数字、单位、百分比" in sp15)
    c.chk("人名保留正反例", "Daya Guo" in sp15 and "郭达雅" in sp15)
    c.chk("句子碎片必译条款", "碎片" in sp15)
    c.chk("防提示注入条款", "文档内容" in sp15)
    c.chk("禁围栏条款", "围栏" in sp15)

    # ------------------------------------------------ 16. 失败段单独重试
    print("\n[16] 重试：只翻失败段，成功段逐字节保留，结构不符必须报错")
    allu16 = T.collect_units(T.split_blocks(md))
    ph_idx16 = {i for i, u in enumerate(allu16) if u.spans}
    c.chk("样例稿存在含占位符的段（否则重试断言无意义）", bool(ph_idx16))

    class HalfFail:
        """指定下标失败、其余正常翻译。

        前缀用「（译）」而不是其它测试里的「[译]」：figure/alt 结构闸会
        **正确拒收**含方括号的图注（防破坏 ![...](...) 语法），带 [译]
        前缀的假译文会让图注必然失败，干扰本段「失败清零」断言。
        """

        def __init__(self, fail=()):
            self.fail = set(fail)
            self.pool = type("P", (), {"snapshot": staticmethod(lambda: [])})()

        def translate_segments(self, texts, on_progress=None, cancel=None):
            segs = []
            for i, t in enumerate(texts):
                s = T.Segment(index=i, text=t)
                if i in self.fail:
                    s.status, s.error = "failed", "boom"
                else:
                    s.translated, s.status = "（译）" + t, "ok"
                segs.append(s)
            return segs

    out1, _u1, rep1 = T.translate_document(md, HalfFail(ph_idx16))
    c.chk("前置：存在失败段", rep1["failed"] >= 1, "failed=%d" % rep1["failed"])
    c.chk("前置：失败段恰是含占位符的段（图注等非占位符段未被误伤）",
          set(rep1["failed_slots"]) == {
              "%d/%s" % (u.block_index, u.slot)
              for u in allu16 if u.spans},
          str(rep1["failed_slots"]))
    c.chk("前置：未失败段已翻译", out1 != md)

    out2, _u2, rep2 = T.retry_failed(md, out1, rep1["failed_slots"],
                                     HalfFail())
    c.chk("重试后失败清零且确实重试了",
          rep2["failed"] == 0 and rep2.get("retried", 0) >= 1, str(rep2))
    c.chk("重试后保护结构仍一致", T.same_protected(md, out2)[0])
    b1 = T.split_blocks(out1)
    b2 = T.split_blocks(out2)
    retry_bis16 = {int(s.split("/")[0]) for s in rep1["failed_slots"]}
    c.chk("未命中的块逐字节保留上次译文（不重复烧 token）",
          all(b1[i].text == b2[i].text for i in range(len(b1))
              if i not in retry_bis16),
          "retry_bis=%s" % sorted(retry_bis16))
    c.chk("命中的块确实被重新翻译",
          any(b2[i].text != b1[i].text for i in retry_bis16
              if i < len(b1) and i < len(b2)))

    out3, _u3, rep3 = T.retry_failed(md, out1, [], FakeTranslator())
    c.chk("没有失败段时原样返回并标记 already_done",
          out3 == out1 and rep3.get("already_done") is True, str(rep3)[:80])

    try:
        T.retry_failed(md, out1 + "\n追加一段新文字\n",
                       rep1["failed_slots"], FakeTranslator())
        c.chk("块数不一致时拒绝重试（绝不错配）", False, "没有抛错")
    except ValueError:
        c.chk("块数不一致时拒绝重试（绝不错配）", True)

    # 破坏译文里的表格分隔行（保护结构之一），重试必须整体拒收
    lines16 = out1.splitlines(keepends=True)
    sep_i16 = next((i for i, ln in enumerate(lines16)
                    if T._is_sep_row(ln.rstrip("\r\n"))), None)
    c.chk("样例含表格分隔行（下一条断言的前提）", sep_i16 is not None)
    if sep_i16 is not None:
        bad_prev = ("".join(lines16[:sep_i16]) + "|---| CORRUPTED |\n"
                    + "".join(lines16[sep_i16 + 1:]))
        try:
            T.retry_failed(md, bad_prev, rep1["failed_slots"], FakeTranslator())
            c.chk("保护结构不一致时拒绝重试（译文被外部改过）", False, "没有抛错")
        except ValueError:
            c.chk("保护结构不一致时拒绝重试（译文被外部改过）", True)

    return c.finish()


if __name__ == "__main__":
    sys.exit(main())