""".read 源语言的数据模型。

源身份只由 ``文档名::对象名`` 构成；页码、语音序号是编译产物，
绝不进入身份，见 resolver / build 两模块。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Ref:
    """一个引用点。``alt`` 是作者声明的替代表达，``alt_media`` 是其适用媒介。"""

    target: str
    line: int
    alt: str | None = None
    alt_media: str | None = None


@dataclass
class ObjectDecl:
    name: str
    kind: str
    line: int
    doc: str
    only: str | None = None
    unit: str | None = None
    cell_width: int | None = None
    row_height: int | None = None
    refs: list[Ref] = field(default_factory=list)

    @property
    def identity(self) -> str:
        return f"{self.doc}::{self.name}"


@dataclass
class Block:
    """有序块：section 或 compare。"""

    name: str
    kind: str  # "section" | "compare"
    line: int
    says: list[tuple[str, int]] = field(default_factory=list)
    refs: list[Ref] = field(default_factory=list)
    # compare 专用：(列标签, Ref)
    columns: list[tuple[str, Ref]] = field(default_factory=list)
    keep_pair: bool = False


@dataclass
class Legend:
    a: str
    b: str
    line: int
    keep_page: bool = True


@dataclass
class Document:
    name: str
    path: str
    units: dict[str, str] = field(default_factory=dict)
    imports: dict[str, str] = field(default_factory=dict)  # 别名 -> 文档名
    object_list: list[ObjectDecl] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    legends: list[Legend] = field(default_factory=list)
    order: list[str] = field(default_factory=list)

    @property
    def objects(self) -> dict[str, ObjectDecl]:
        return {o.name: o for o in self.object_list}


def qualified(doc: str, name: str) -> str:
    return f"{doc}::{name}"


def split_qname(ref: str) -> tuple[str | None, str]:
    if "::" in ref:
        alias, name = ref.split("::", 1)
        return alias, name
    return None, ref
