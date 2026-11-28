"""编译诊断。

诊断必须能区分三类来源语义错误（不可用、无限绕行、同名）以及
版面冲突与陈旧引用。每条诊断带稳定代码、严重级别和来源位置，
以便负责人核对“哪一条阅读路径受影响”。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from enum import Enum


class Code(Enum):
    UNRESOLVED = "E102"      # 名称无法解析（文档/对象/块不存在）
    UNIT_UNKNOWN = "E103"    # 单位未在任何文档中声明
    UNAVAILABLE = "E100"     # 对象在该媒介不可读，且无可用替代
    ALT_UNAVAILABLE = "E101"  # 声明的替代对象本身在目标媒介不可读
    CYCLE = "E200"           # 引用无限绕行（沿 ref 边成环）
    DUPNAME = "E300"         # 两个在共同媒介可见的同名定义
    LAYOUT = "E400"          # 版面冲突（页高/行宽/keep_page/keep_pair）
    WIDTH = "E401"           # 单行宽度超出触读行宽
    STALE = "E500"           # 旧阅读位置仍指向旧物（受保护编号陈旧）
    INTRO_LONG = "W600"      # 语音开场段超出 max_intro_words（警告）


@dataclass
class Diagnostic:
    code: str
    severity: str  # "error" | "warning"
    message: str
    media: str | None = None
    where: str | None = None      # 文件:行 或身份
    identity: str | None = None   # 涉及的对象身份/参考编号
    detail: dict | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def format(self) -> str:
        head = f"[{self.code} {self.severity}]"
        loc = f" {self.where}" if self.where else ""
        mid = f" ({self.media})" if self.media else ""
        line = f"{head}{loc}{mid}: {self.message}"
        if self.identity:
            line += f" 「{self.identity}」"
        return line


class Diagnostics:
    def __init__(self):
        self.items: list[Diagnostic] = []
        self._keys: set[tuple] = set()

    def add(self, code: Code, message: str, *, media: str | None = None,
            where: str | None = None, identity: str | None = None,
            detail: dict | None = None) -> Diagnostic:
        diag = Diagnostic(code.value, "warning" if code == Code.INTRO_LONG else "error",
                          message, media, where, identity, detail)
        # 同一代码/媒介/身份/位置只报一次（预检查与规划可能重复触及同一引用点）
        key = (diag.code, media, where, identity)
        if key in self._keys:
            return diag
        self._keys.add(key)
        self.items.append(diag)
        return diag

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.items if d.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def by_code(self, code: Code) -> list[Diagnostic]:
        return [d for d in self.items if d.code == code.value]

    def text(self) -> str:
        return "\n".join(d.format() for d in self.items)

    def to_list(self) -> list[dict]:
        return [d.to_dict() for d in self.items]
