"""跨文档引用解析、可见作用域与替代表达。

解析规则（对应需求“引用必须指向在该发布场景可阅读的对象”）：

1. 限定名 ``别名::对象`` 经 import 映射到 ``文档::对象`` 身份；
2. 对象带 ``only <媒介>`` 时，仅在该媒介可见；
3. 不可见时只能走作者显式声明的 ``alt ... for <媒介>``，替代对象本身
   也必须在该媒介可见，否则报 E101；没有可用替代报 E100——绝不静默
   删除会改变读者理解的约束；
4. 循环沿“声明的引用边”检测（不走 alt），成环即 E200。
"""
from __future__ import annotations

from dataclasses import dataclass

from .diagnostics import Code, Diagnostics
from .model import Document, ObjectDecl, Ref, qualified, split_qname


@dataclass
class Resolution:
    identity: str                 # 实际读到的对象身份
    obj: ObjectDecl
    via_alt: Ref | None = None    # 若经过替代，记录原始引用点
    original_identity: str | None = None  # 被替代掉的对象身份

    @property
    def substituted(self) -> bool:
        return self.via_alt is not None


class Resolver:
    def __init__(self, docs: dict[str, Document], diags: Diagnostics):
        self.docs = docs
        self.diags = diags

    # ---- 名称解析 -------------------------------------------------------

    def resolve_name(self, doc: Document, qname: str) -> ObjectDecl | None:
        alias, name = split_qname(qname)
        if alias is None:
            target_doc = doc.name
        else:
            target_doc = doc.imports.get(alias, alias)
        target = self.docs.get(target_doc)
        if target is None:
            self.diags.add(Code.UNRESOLVED,
                           f"引用的文档 {alias!r} 未导入或不存在",
                           where=f"{doc.name}", identity=qname)
            return None
        obj = target.objects.get(name)
        if obj is None:
            self.diags.add(Code.UNRESOLVED,
                           f"对象 {name} 在文档 {target_doc} 中不存在",
                           where=f"{doc.name}", identity=qname)
            return None
        return obj

    @staticmethod
    def visible(obj: ObjectDecl, media: str) -> bool:
        return obj.only is None or obj.only == media

    def resolve_ref(self, doc: Document, ref: Ref, media: str) -> Resolution | None:
        """解析一个引用点在指定媒介下实际读到的对象。"""
        obj = self.resolve_name(doc, ref.target)
        if obj is None:
            return None
        original = obj.identity
        if self.visible(obj, media):
            return Resolution(original, obj, original_identity=original)

        # 不可见：必须有作者声明的替代表达
        if ref.alt is None or (ref.alt_media is not None and ref.alt_media != media):
            self.diags.add(
                Code.UNAVAILABLE,
                f"对象 {obj.identity} 仅在 {obj.only} 可用，{media} 中没有声明替代表达",
                media=media, where=f"{doc.name}:{ref.line}", identity=obj.identity)
            return None
        alt_obj = self.resolve_name(doc, ref.alt)
        if alt_obj is None:
            return None
        if not self.visible(alt_obj, media):
            self.diags.add(
                Code.ALT_UNAVAILABLE,
                f"替代对象 {alt_obj.identity} 在 {media} 中同样不可读（only {alt_obj.only}）",
                media=media, where=f"{doc.name}:{ref.line}", identity=alt_obj.identity)
            return None
        return Resolution(alt_obj.identity, alt_obj, via_alt=ref,
                          original_identity=original)

    # ---- 全量语义检查 ----------------------------------------------------

    def check_all(self, medias: tuple[str, ...] = ("speech", "tactile", "compact")) -> None:
        self._check_duplicate_names()
        self._check_units()
        self._check_orders_and_legends()
        self._check_cycles()
        self._check_availability(medias)

    def _check_availability(self, medias: tuple[str, ...]) -> None:
        """对所有引用点在本次发布媒介各解析一次，保证 E100/E101 不依赖规划路径。"""
        for media in medias:
            for doc in self.docs.values():
                for obj in doc.object_list:
                    for ref in obj.refs:
                        self.resolve_ref(doc, ref, media)
                for block in doc.blocks:
                    for ref in block.refs:
                        self.resolve_ref(doc, ref, media)
                    for _label, ref in block.columns:
                        self.resolve_ref(doc, ref, media)

    def _check_duplicate_names(self) -> None:
        """同文档内两个定义在共同媒介都可见即 E300。"""
        for doc in self.docs.values():
            seen: dict[str, ObjectDecl] = {}
            for obj in doc.object_list:
                prev = seen.get(obj.name)
                if prev is not None:
                    common = _common_media(prev, obj)
                    if common:
                        self.diags.add(
                            Code.DUPNAME,
                            f"同名定义 {obj.identity} 出现两次，且在媒介 {common} 同时可见",
                            where=f"{doc.name}:{prev.line}/{obj.line}",
                            identity=obj.identity)
                else:
                    seen[obj.name] = obj

    def _check_units(self) -> None:
        declared = {name for doc in self.docs.values() for name in doc.units}
        for doc in self.docs.values():
            for obj in doc.object_list:
                if obj.unit is not None and obj.unit not in declared:
                    self.diags.add(Code.UNIT_UNKNOWN,
                                   f"对象引用了未声明的单位 {obj.unit!r}",
                                   where=f"{doc.name}:{obj.line}",
                                   identity=obj.identity)

    def _check_orders_and_legends(self) -> None:
        for doc in self.docs.values():
            block_names = {b.name for b in doc.blocks}
            for name in doc.order:
                if name not in block_names:
                    self.diags.add(Code.UNRESOLVED,
                                   f"order 引用了不存在的块 {name!r}",
                                   where=doc.name, identity=name)
            for legend in doc.legends:
                for local in (legend.a, legend.b):
                    if doc.objects.get(local) is None:
                        self.diags.add(Code.UNRESOLVED,
                                       f"legend 绑定的对象 {local} 不存在",
                                       where=f"{doc.name}:{legend.line}",
                                       identity=qualified(doc.name, local))

    def _check_cycles(self) -> None:
        """沿声明的引用边（含对象 ref、块 ref、列 ref，不含 alt）做 DFS。"""
        graph: dict[str, set[str]] = {}
        loc: dict[str, str] = {}
        for doc in self.docs.values():
            for obj in doc.object_list:
                graph.setdefault(obj.identity, set())
                loc[obj.identity] = f"{doc.name}:{obj.line}"
            def add_edge(src: str, ref: Ref) -> None:
                target = self.resolve_name(doc, ref.target)
                if target is not None:
                    graph.setdefault(src, set()).add(target.identity)
            for obj in doc.object_list:
                for ref in obj.refs:
                    add_edge(obj.identity, ref)
            for block in doc.blocks:
                src = qualified(doc.name, block.name)
                for ref in block.refs:
                    add_edge(src, ref)
                for _label, ref in block.columns:
                    add_edge(src, ref)

        state: dict[str, int] = {}  # 0=未访问 1=在栈中 2=完成
        reported: set[frozenset[str]] = set()

        def dfs(node: str, stack: list[str]) -> None:
            state[node] = 1
            stack.append(node)
            for nxt in sorted(graph.get(node, ())):
                if state.get(nxt, 0) == 1:
                    chain = stack[stack.index(nxt):] + [nxt]
                    key = frozenset(chain)
                    if key not in reported:
                        reported.add(key)
                        self.diags.add(
                            Code.CYCLE,
                            "引用无限绕行：" + " -> ".join(chain),
                            where=loc.get(nxt), identity=nxt,
                            detail={"chain": chain})
                elif state.get(nxt, 0) == 0:
                    dfs(nxt, stack)
            stack.pop()
            state[node] = 2

        for node in sorted(graph):
            if state.get(node, 0) == 0:
                dfs(node, [])

    def unit_symbol(self, obj: ObjectDecl) -> str | None:
        if obj.unit is None:
            return None
        for doc in self.docs.values():
            if obj.unit in doc.units:
                return doc.units[obj.unit]
        return None


def _common_media(a: ObjectDecl, b: ObjectDecl) -> list[str]:
    medias = ("speech", "tactile", "compact")
    return [m for m in medias
            if (a.only is None or a.only == m) and (b.only is None or b.only == m)]
