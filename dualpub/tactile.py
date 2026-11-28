"""触读媒介分页规划与渲染。

版面约束（来自媒介配置 profiles.json）：
- width/height：触读格行宽与页高（行）；
- 单个对象不得超出行宽（E401）；
- keep_page 的图例绑定、keep_pair 的比较项禁止跨页（E400）；
- 规划器可移动独立段并重复简短解释，但不得重排作者声明的语义顺序。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .diagnostics import Code, Diagnostics
from .model import Block, Legend, ObjectDecl, Ref
from .resolver import Resolution, Resolver


@dataclass
class Placed:
    identity: str
    rows: list[str]
    height: int
    width: int
    ref_code: str | None = None
    substitution: dict | None = None
    kind: str = "object"          # object | legend | legend-repeat | pair | flow
    block: str | None = None
    flow_code: str | None = None  # 流向/重复标记携带的编号，不占正式 locator


@dataclass
class TactilePlan:
    media: str
    pages: list[list[Placed]] = field(default_factory=list)
    locators: dict[str, tuple[int, int]] = field(default_factory=dict)  # R编号 -> (页, 行)
    overflow: list[dict] = field(default_factory=list)


class TactilePlanner:
    def __init__(self, entry, resolver: Resolver, diags: Diagnostics,
                 allocator, profile: dict, media: str, values: dict):
        self.entry = entry
        self.resolver = resolver
        self.diags = diags
        self.allocate = allocator
        self.width = profile["width"]
        self.height = profile["height"]
        self.media = media
        self.values = values
        self.plan = TactilePlan(media=media)
        self.placed_identities: set[str] = set()
        self.page: list[Placed] = []
        self.page_used = 0

    # ---- 主入口 ---------------------------------------------------------

    def build(self) -> TactilePlan:
        blocks = self._block_order()
        legends_by_a: dict[str, Legend] = {
            lg.a: lg for doc in self.resolver.docs.values() for lg in doc.legends}

        for block in blocks:
            if block.kind == "section":
                self._section(block, legends_by_a)
            else:
                self._compare(block)
        self._finish_page(flush=True)
        self._index_locators()
        return self.plan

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

    def _section(self, block: Block, legends_by_a: dict[str, Legend]) -> None:
        for ref in block.refs:
            resolution = self.resolver.resolve_ref(self.entry, ref, self.media)
            if resolution is None:
                continue
            obj = resolution.obj
            group: list[Placed] = []
            if obj.identity not in self.placed_identities:
                group.append(self._render_object(obj, resolution, block.name))
            # 图例绑定：keep_page 要求两对象同页，禁止跨页
            legend = legends_by_a.get(obj.name)
            bound_resolution = None
            if legend and legend.keep_page:
                bound = self._find_object(legend.b)
                if bound is not None:
                    if bound.identity not in self.placed_identities:
                        group.append(self._render_object(bound, None, block.name,
                                                         kind="legend"))
                    else:
                        # 绑定对象已在之前页出现：受 keep_page 约束必须同页，
                        # 允许重复这段简短证据，并显式标注为重复流向
                        group.append(self._render_object(
                            bound, None, block.name, kind="legend-repeat"))
            self._place_group(group, constraint=("keep_page", block.name))
            # 受保护编号绑定声明的原身份，替代证据携带同一编号
            code = self.allocate(resolution.original_identity, self.entry.name, ref)
            self._mark_ref(self._last_for(obj.identity), code, resolution)

    # ---- compare --------------------------------------------------------

    def _compare(self, block: Block) -> None:
        group: list[Placed] = []
        resolutions: list[tuple[str, Resolution, Ref]] = []
        for label, ref in block.columns:
            resolution = self.resolver.resolve_ref(self.entry, ref, self.media)
            if resolution is None:
                continue
            obj = resolution.obj
            if obj.identity not in self.placed_identities:
                group.append(self._render_object(obj, resolution, block.name,
                                                  kind="pair", label=label))
            else:
                # 已放置的比较项：补一个带列标签的流向标记，保证列语义不丢失
                group.append(self._flow_marker(obj, label, block.name))
            resolutions.append((label, resolution, ref))
        constraint = ("keep_pair", block.name) if block.keep_pair else None
        self._place_group(group, constraint=constraint)
        for label, resolution, ref in resolutions:
            code = self.allocate(resolution.original_identity, self.entry.name, ref)
            self._mark_ref(self._last_for(resolution.identity), code, resolution)

    def _flow_marker(self, obj: ObjectDecl, label: str, block_name: str) -> Placed:
        rows = [f"→ 比较项「{label}」接 {obj.identity}（流向标记）"]
        return Placed(obj.identity, rows, 1, max(len(rows[0]), 4),
                      kind="flow", block=block_name)

    def _find_object(self, local_name: str) -> ObjectDecl | None:
        for doc in self.resolver.docs.values():
            if local_name in doc.objects:
                return doc.objects[local_name]
        return None

    # ---- 分页 -----------------------------------------------------------

    def _place_group(self, group: list[Placed], *, constraint) -> list[Placed]:
        if not group:
            return []
        total = sum(p.height + 1 for p in group) - 1
        if total > self.height:
            name, block_name = constraint
            self.diags.add(
                Code.LAYOUT,
                f"{name} 约束的组需要 {total} 行，超过页高 {self.height} 行；"
                f"请在源文件块「{block_name}」补写说明（拆分绑定或调整 row_height）",
                media=self.media, where=f"块 {block_name}",
                identity=block_name,
                detail={"need": total, "page_height": self.height,
                        "constraint": name})
            # 诊断后尽力放置，避免静默丢失内容
        if self.page_used + total + (1 if self.page else 0) > self.height:
            if self.page:
                self._finish_page()
        start = len(self.page)
        for placed in group:
            if self.page and self.page_used >= self.height:
                self._finish_page()
            if self.page_used + placed.height > self.height:
                if constraint is not None:
                    name, block_name = constraint
                    self.diags.add(
                        Code.LAYOUT,
                        f"{name} 组在页边界被拆散；需要补写版面说明",
                        media=self.media, where=f"块 {block_name}",
                        identity=block_name)
                self._finish_page()
            self.page.append(placed)
            self.page_used += placed.height + 1
            self.placed_identities.add(placed.identity)
        return self.page[start:]

    def _finish_page(self, flush: bool = False) -> None:
        if self.page:
            self.plan.pages.append(self.page)
            self.page = []
            self.page_used = 0

    def _last_for(self, identity: str) -> Placed | None:
        for page in reversed(self.plan.pages + ([self.page] if self.page else [])):
            for placed in reversed(page):
                if placed.identity == identity:
                    return placed
        return None

    def _mark_ref(self, placed: Placed | None, code: str,
                  resolution: Resolution) -> None:
        if placed is None:
            return
        # 首个实体呈现保留正式 locator；流向/重复标记只在正文提示，不占阅读位置
        if placed.kind in ("flow", "legend-repeat"):
            placed.flow_code = code  # type: ignore[attr-defined]
            return
        placed.ref_code = code
        if resolution.substituted:
            placed.substitution = {
                "original": resolution.original_identity,
                "presented": resolution.identity,
                "alt_clause": f"{resolution.via_alt.alt} for {resolution.via_alt.alt_media}",
                "declared_at_line": resolution.via_alt.line,
                "reason": "触读媒介用作者声明的替代证据，原对象仅在其他媒介可用",
            }

    def _index_locators(self) -> None:
        for page_no, page in enumerate(self.plan.pages, 1):
            row = 1
            for placed in page:
                if placed.ref_code:
                    self.plan.locators[placed.ref_code] = (page_no, row)
                row += placed.height + 1
    # ---- 单元格渲染 ------------------------------------------------------

    def _render_object(self, obj: ObjectDecl, resolution: Resolution | None,
                       block_name: str, *, kind: str = "object",
                       label: str | None = None) -> Placed:
        width = obj.cell_width or 12
        height = obj.row_height or 1
        if width > self.width:
            self.diags.add(
                Code.WIDTH,
                f"对象 {obj.identity} cell_width={width} 超出行宽 {self.width}",
                media=self.media, where=f"{self.entry.name}:{obj.line}",
                identity=obj.identity,
                detail={"cell_width": width, "page_width": self.width})
        symbol = self.resolver.unit_symbol(obj)
        title = f"{obj.identity} [{obj.kind}]"
        if label:
            title = f"{label}: {title}"
        border = "+" + "-" * (width - 2) + "+"
        rows = [border]
        inner = width - 4
        rows.append("| " + _fit(title, inner) + " |")
        if symbol:
            rows.append("| " + _fit(f"单位 {symbol}", inner) + " |")
        data = self.values.get(obj.name)
        if data:
            for value_row in data[:max(1, height - 1)]:
                body = "、".join(str(v) for v in value_row)
                if symbol:
                    body += f" {symbol}"
                rows.append("| " + _fit(body, inner) + " |")
        if obj.only:
            rows.append("| " + _fit(f"only {obj.only}", inner) + " |")
        while len(rows) - 1 < height:
            rows.append("| " + " " * inner + " |")
        rows = rows[:height + 1]
        rows.append(border)
        sub = None
        if resolution and resolution.substituted:
            sub = {
                "original": resolution.original_identity,
                "presented": resolution.identity,
                "alt_clause": f"{resolution.via_alt.alt} for {resolution.via_alt.alt_media}",
                "declared_at_line": resolution.via_alt.line,
                "reason": "触读页呈现替代证据，依据源文件第 "
                          f"{resolution.via_alt.line} 行的 alt 声明",
            }
        return Placed(obj.identity, rows, len(rows), width,
                      substitution=sub, kind=kind, block=block_name)


def _fit(text: str, width: int) -> str:
    if len(text) > width:
        return text[:width - 1] + "…"
    return text + " " * (width - len(text))


def render_text(plan: TactilePlan, media: str) -> str:
    lines = [f"# 触读分页（{media}，行宽 {plan.pages and '见下'}）", ""]
    for page_no, page in enumerate(plan.pages, 1):
        lines.append(f"===== 第 {page_no} 页 =====")
        for placed in page:
            if placed.ref_code:
                lines.append(f"[{placed.ref_code}]")
            if placed.flow_code:
                lines.append(f"[流向 {placed.flow_code}，阅读位置见首次呈现]")
            if placed.kind in ("legend", "legend-repeat", "pair", "flow"):
                lines.append(f"({placed.kind} 绑定，块 {placed.block})")
            lines.extend(placed.rows)
            if placed.substitution:
                sub = placed.substitution
                lines.append(f"↳ 替代证据：{sub['original']} → {sub['presented']}"
                             f"（源 {sub['alt_clause']}，第 {sub['declared_at_line']} 行）")
            lines.append("")
    lines.append("# 参考编号阅读位置（页:行）")
    for code in sorted(plan.locators):
        page, row = plan.locators[code]
        lines.append(f"{code}: 第 {page} 页 第 {row} 行")
    return "\n".join(lines) + "\n"
