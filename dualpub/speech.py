"""语音媒介规划与渲染。

硬性规则：在一个引用被读到之前，被引对象的必要描述必须已经出现。
规划器为每个对象在首次被引前插入描述段；作者声明的块顺序
（order）构成不可重排的语义顺序，只有相互独立的描述段会被提前。
参考编号由 build 层的登记册统一分配，页号/序号不进入源身份。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .diagnostics import Code, Diagnostics
from .model import Block, Document, Ref
from .resolver import Resolution, Resolver


@dataclass
class SpeechStep:
    seq: int                     # 朗读序号（编译产物，非源身份）
    kind: str                    # intro | description | say | ref | pair
    text: str
    identity: str | None = None  # 关联对象身份
    ref_code: str | None = None  # 参考编号，如 R13
    block: str | None = None
    substitution: dict | None = None  # 替代证据记录


@dataclass
class SpeechPlan:
    media: str
    steps: list[SpeechStep] = field(default_factory=list)
    # 阅读位置：参考编号 -> 朗读序号
    locators: dict[str, int] = field(default_factory=dict)


class SpeechPlanner:
    def __init__(self, entry: Document, resolver: Resolver, diags: Diagnostics,
                 allocator, profiles: dict, values: dict):
        self.entry = entry
        self.resolver = resolver
        self.diags = diags
        self.allocate = allocator      # callable(identity, doc, ref) -> "Rnn"
        self.profiles = profiles
        self.values = values
        self.described: set[str] = set()
        self.plan = SpeechPlan(media="speech")

    def build(self) -> SpeechPlan:
        order = self._block_order()
        for block in order:
            if block.kind == "section":
                self._section(block)
            else:
                self._compare(block)
        # 序号是编译产物，最后统一编号；locator 也在此时按最终序号建立
        for i, step in enumerate(self.plan.steps, 1):
            step.seq = i
            if step.ref_code:
                self.plan.locators[step.ref_code] = i
        self._check_intro()
        return self.plan

    # ---- 块顺序 ---------------------------------------------------------

    def _block_order(self) -> list[Block]:
        by_name = {b.name: b for b in self.entry.blocks}
        if self.entry.order:
            ordered = [by_name[n] for n in self.entry.order if n in by_name]
            named = set(self.entry.order)
            # order 未提及的独立块按声明顺序附在末尾，不静默丢弃
            ordered.extend(b for b in self.entry.blocks if b.name not in named)
            return ordered
        return list(self.entry.blocks)

    # ---- section --------------------------------------------------------

    def _section(self, block: Block) -> None:
        for text, line in block.says:
            self.plan.steps.append(SpeechStep(0, "say", text, block=block.name))
        for ref in block.refs:
            self._emit_ref(block.name, ref)

    def _compare(self, block: Block) -> None:
        # 成对比较项必须成对出现；语义顺序按列声明顺序
        for label, ref in block.columns:
            resolution = self._ensure_description(block.name, ref)
            if resolution is None:
                continue
            # 编号绑定声明的原身份；替代对象携带同一编号
            code = self.allocate(resolution.original_identity, self.entry.name, ref)
            step = SpeechStep(
                0, "pair", f"比较项「{label}」引用 {self._title(resolution.obj)}",
                identity=resolution.identity, ref_code=code, block=block.name,
                substitution=self._sub_record(resolution))
            self.plan.steps.append(step)
        if block.keep_pair:
            self.plan.steps.append(
                SpeechStep(0, "pair", f"（{block.name} 的两个比较项须成对朗读）",
                           block=block.name))

    # ---- 引用与前置描述 -------------------------------------------------

    def _emit_ref(self, block_name: str, ref: Ref) -> None:
        resolution = self._ensure_description(block_name, ref)
        if resolution is None:
            return
        code = self.allocate(resolution.original_identity, self.entry.name, ref)
        text = f"引用 {self._title(resolution.obj)}"
        if resolution.substituted:
            text += "（经作者声明的替代表达）"
        self.plan.steps.append(SpeechStep(
            0, "ref", text, identity=resolution.identity, ref_code=code,
            block=block_name, substitution=self._sub_record(resolution)))

    def _ensure_description(self, block_name: str, ref: Ref) -> Resolution | None:
        resolution = self.resolver.resolve_ref(self.entry, ref, "speech")
        if resolution is None:
            return None
        if resolution.identity not in self.described:
            obj = resolution.obj
            self.plan.steps.append(SpeechStep(
                0, "description", self._describe(obj),
                identity=obj.identity, block=block_name,
                substitution=self._sub_record(resolution)))
            self.described.add(resolution.identity)
            # 描述自身携带的 ref 同样要满足前置约束
            for nested in obj.refs:
                nested_res = self.resolver.resolve_ref(
                    self.resolver.docs[obj.doc], nested, "speech")
                if nested_res and nested_res.identity not in self.described:
                    nobj = nested_res.obj
                    self.plan.steps.append(SpeechStep(
                        0, "description", self._describe(nobj),
                        identity=nobj.identity, block=block_name,
                        substitution=self._sub_record(nested_res)))
                    self.described.add(nested_res.identity)
        return resolution

    # ---- 渲染素材 -------------------------------------------------------

    def _describe(self, obj) -> str:
        kind_word = {"table": "数据表", "diagram": "示意图",
                     "paragraph": "说明段"}.get(obj.kind, obj.kind)
        parts = [f"对象 {obj.identity}（{kind_word}）"]
        symbol = self.resolver.unit_symbol(obj)
        if symbol:
            parts.append(f"单位 {symbol}")
        data = self.values.get(obj.name)
        if data is not None:
            rows = "；".join("、".join(str(v) for v in row) for row in data)
            parts.append(f"数值 {rows}")
            if symbol:
                parts.append(f"（单位 {symbol}）")
        if obj.only:
            parts.append(f"仅在 {obj.only} 媒介直接可见")
        return "，".join(parts)

    def _title(self, obj) -> str:
        return obj.identity

    def _sub_record(self, resolution: Resolution) -> dict | None:
        if not resolution.substituted:
            return None
        ref = resolution.via_alt
        return {
            "original": resolution.original_identity,
            "presented": resolution.identity,
            "alt_clause": f"{ref.alt} for {ref.alt_media}",
            "declared_at_line": ref.line,
            "reason": f"原对象仅在 {resolution.via_alt.alt_media} 之外的媒介可用，"
                      f"作者在第 {ref.line} 行声明替代表达",
        }

    def _check_intro(self) -> None:
        limit = self.profiles.get("speech", {}).get("max_intro_words")
        if not limit:
            return
        for step in self.plan.steps:
            if step.kind == "say":
                words = _count_words(step.text)
                if words > limit:
                    self.diags.add(
                        Code.INTRO_LONG,
                        f"开场段 {words} 词，超过 max_intro_words={limit}",
                        media="speech", where=f"块 {step.block}",
                        identity=step.block, detail={"words": words, "limit": limit})


def _count_words(text: str) -> int:
    """拉丁词按空白计数，中日韩字符按字计数。"""
    import re
    cjk = re.findall(r"[一-鿿]", text)
    latin = re.findall(r"[A-Za-z0-9_]+", text)
    return len(cjk) + len(latin)


def render_text(plan: SpeechPlan) -> str:
    lines = ["# 语音朗读序列（speech）", ""]
    for step in plan.steps:
        tag = {"say": "开场", "description": "描述", "ref": "引用",
               "pair": "比较"}.get(step.kind, step.kind)
        head = f"{step.seq:>3}. [{tag}]"
        if step.ref_code:
            head += f" {step.ref_code}"
        lines.append(f"{head} {step.text}")
    lines.append("")
    lines.append("# 参考编号阅读位置（朗读序号）")
    for code in sorted(plan.locators):
        lines.append(f"{code}: 第 {plan.locators[code]} 步")
    return "\n".join(lines) + "\n"
