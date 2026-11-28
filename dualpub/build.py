"""编译编排：解析 -> 语义检查 -> 双媒介规划 -> 登记与陈旧检出。

身份与位置分离是本模块的核心：
- 源身份是 ``文档::对象``；受保护参考编号（profiles.pinned）按身份绑定，
  跨编译永不重新分配；
- 页号、朗读序号只是每版编译的 locator，写入该版 build 记录；
- 再次编译时若旧 locator 上的对象身份已变，报 E500 陈旧引用——
  “一处修改造成下一页后面的引用仍指到旧物”由此被检出。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .diagnostics import Code, Diagnostics
from .parser import load_documents
from .resolver import Resolver
from .speech import SpeechPlanner, render_text as render_speech
from .tactile import TactilePlanner, render_text as render_tactile


TACTILE_MEDIAS = ("tactile", "compact")
SPEECH_MEDIA = "speech"
# 新参考编号的起始号段，避开受保护编号与既有编号
FRESH_BASE = 100


def fingerprint(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.as_posix()):
        h.update(path.name.encode("utf-8"))
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


@dataclass
class BuildResult:
    build_id: str
    diags: Diagnostics
    outputs: dict          # media -> 产物文件路径
    records: dict          # 写入 build 记录的完整结构
    registry: dict


class ReferenceRegistry:
    """参考编号登记册：身份 -> R 编号。"""

    def __init__(self, path: Path, pinned: dict[str, str]):
        self.path = path
        self.pinned = pinned  # identity -> 受保护编号
        self.assignments: dict[str, str] = {}
        self._used: set[str] = set(pinned.values())
        self._fresh = FRESH_BASE
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assignments = dict(data.get("assignments", {}))
            for code in self.assignments.values():
                self._used.add(code)

    def allocate(self, identity: str, doc_name: str, ref) -> str:
        if identity in self.pinned:
            code = self.pinned[identity]
            self.assignments[identity] = code
            return code
        if identity in self.assignments:
            return self.assignments[identity]
        while f"R{self._fresh}" in self._used:
            self._fresh += 1
        code = f"R{self._fresh}"
        self._fresh += 1
        self._used.add(code)
        self.assignments[identity] = code
        return code

    def save(self) -> None:
        self.path.write_text(
            json.dumps({"pinned": self.pinned,
                        "assignments": self.assignments},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")


class Compiler:
    def __init__(self, source_dir: Path, profiles_path: Path, out_dir: Path):
        self.source_dir = Path(source_dir)
        self.profiles = json.loads(Path(profiles_path).read_text(encoding="utf-8"))
        self.out_dir = Path(out_dir)
        self.diags = Diagnostics()
        self.builds_dir = self.out_dir / "builds"

    def compile(self, entry_name: str, source_files: list[str] | None = None,
                medias: tuple[str, ...] = ("tactile", "speech")) -> BuildResult:
        paths = self._collect_paths(source_files)
        build_id = fingerprint(paths)
        docs = load_documents(paths, self.diags)
        resolver = Resolver(docs, self.diags)
        resolver.check_all(medias=medias)

        entry = docs.get(entry_name)
        if entry is None:
            self.diags.add(Code.UNRESOLVED,
                           f"入口文档 {entry_name} 不在源文件集合中", identity=entry_name)
            return self._fail(build_id)

        registry = self._load_registry(build_id)
        values = self.profiles.get("values", {})

        plans: dict[str, object] = {}
        if SPEECH_MEDIA in medias:
            plans[SPEECH_MEDIA] = SpeechPlanner(
                entry, resolver, self.diags,
                registry.allocate, self.profiles, values).build()
        for media in TACTILE_MEDIAS:
            if media in medias:
                plans[media] = TactilePlanner(
                    entry, resolver, self.diags, registry.allocate,
                    self.profiles[media], media, values).build()

        self._detect_stale(build_id, plans, registry)
        registry.save()

        records = self._write_outputs(build_id, entry, plans, registry, paths)
        reading = self._reading_report(plans)
        records["reading_requests"] = reading
        self._write_build_record(build_id, records)
        return BuildResult(build_id, self.diags, records["outputs"], records,
                          registry.assignments)

    # ---- 准备 -----------------------------------------------------------

    def _collect_paths(self, source_files: list[str] | None) -> list[Path]:
        if source_files:
            return [(self.source_dir / f).resolve() for f in source_files]
        return sorted((self.source_dir / "sources").glob("*.read"))

    def _load_registry(self, build_id: str) -> ReferenceRegistry:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        return ReferenceRegistry(self.out_dir / "registry.json",
                                 self.profiles.get("pinned", {}))

    def _fail(self, build_id: str) -> BuildResult:
        records = {"build_id": build_id, "diagnostics": self.diags.to_list(),
                   "outputs": {}, "references": {}}
        self._write_build_record(build_id, records)
        return BuildResult(build_id, self.diags, {}, records, {})

    # ---- 陈旧引用检出 ----------------------------------------------------

    def _detect_stale(self, build_id: str, plans: dict,
                      registry: ReferenceRegistry) -> None:
        previous = self._previous_build(build_id)
        if previous is None:
            return
        prev_refs = previous.get("references", {})
        # 当前版本每个阅读位置上“携带的原身份”（替代呈现仍带原身份编号）
        current_index = self._identity_index(plans, registry)
        for identity, code in registry.assignments.items():
            entry_rec = prev_refs.get(identity)
            if not entry_rec:
                continue
            for media, old_loc in entry_rec.get("locators", {}).items():
                plan = plans.get(media)
                if plan is None:
                    continue
                now_identity = current_index.get(media, {}).get(_loc_key(old_loc))
                if now_identity is not None and now_identity != identity:
                    self.diags.add(
                        Code.STALE,
                        f"参考编号 {code} 的旧阅读位置 {_loc_key(old_loc)}"
                        f" 现在指向 {now_identity}，不再是 {identity}；"
                        f"请在源文件补写重排说明（受保护编号不变）",
                        media=media, identity=code,
                        detail={"code": code, "expected": identity,
                                "found": now_identity, "old_locator": old_loc})

    def _previous_build(self, current_id: str) -> dict | None:
        """取时间上最近的一版记录。

        同一源文件名被修订后会在同一输出目录产生新 build_id，因此不能
        按 build_id 排除“当前版本”；按生成时间取最近的不同记录即可。
        """
        if not self.builds_dir.exists():
            return None
        records = []
        for p in self.builds_dir.glob("*/build.json"):
            data = json.loads(p.read_text(encoding="utf-8"))
            records.append((p.stat().st_mtime, data))
        if not records:
            return None
        latest = max(records, key=lambda x: x[0])[1]
        # 若最新记录就是本次写盘前已存在的同一指纹，再取更早一版
        if latest.get("build_id") == current_id:
            older = [r for r in records if r[1].get("build_id") != current_id]
            if not older:
                return None
            return max(older, key=lambda x: x[0])[1]
        return latest

    def _identity_index(self, plans: dict,
                        registry: "ReferenceRegistry") -> dict[str, dict[str, str]]:
        """media -> locator 键 -> 该位置参考编号所绑定的原身份。"""
        code_to_identity = {code: ident
                            for ident, code in registry.assignments.items()}
        index: dict[str, dict[str, str]] = {}
        for media, plan in plans.items():
            table: dict[str, str] = {}
            if media == SPEECH_MEDIA:
                for step in plan.steps:
                    if step.ref_code and step.ref_code in code_to_identity:
                        table[f"seq:{step.seq}"] = code_to_identity[step.ref_code]
            else:
                for page_no, page in enumerate(plan.pages, 1):
                    row = 1
                    for placed in page:
                        if placed.ref_code and placed.ref_code in code_to_identity:
                            table[f"p{page_no}:r{row}"] = \
                                code_to_identity[placed.ref_code]
                        row += placed.height + 1
            index[media] = table
        return index

    # ---- 产物 -----------------------------------------------------------

    def _write_outputs(self, build_id, entry, plans, registry, paths) -> dict:
        build_dir = self.builds_dir / build_id
        build_dir.mkdir(parents=True, exist_ok=True)
        outputs: dict[str, str] = {}
        references = self._reference_records(plans, registry)

        for media, plan in plans.items():
            if media == SPEECH_MEDIA:
                text = render_speech(plan)
                fname = "speech.txt"
            else:
                text = render_tactile(plan, media)
                fname = f"{media}.txt"
            target = build_dir / fname
            target.write_text(text, encoding="utf-8")
            outputs[media] = str(target.relative_to(self.out_dir))

        sidecar = {
            "build_id": build_id,
            "entry": entry.name,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_fingerprint": build_id,
            "sources": [p.name for p in paths],
            "diagnostics": self.diags.to_list(),
            "references": references,
            "outputs": outputs,
        }
        return sidecar

    def _reference_records(self, plans, registry: ReferenceRegistry) -> dict:
        records: dict[str, dict] = {}
        for identity, code in registry.assignments.items():
            records[identity] = {"code": code,
                                 "pinned": identity in self.profiles.get("pinned", {}),
                                 "locators": {},
                                 "substitutions": []}
        for media, plan in plans.items():
            for code, loc in plan.locators.items():
                identity = _code_to_identity(registry, code)
                if identity is None:
                    continue
                records[identity]["locators"][media] = (
                    {"seq": loc} if media == SPEECH_MEDIA
                    else {"page": loc[0], "row": loc[1]})
        # 替代证据登记（按参考编号绑定的原身份归档，去重）
        seen_subs: set[tuple[str, str]] = set()
        for media, plan in plans.items():
            for presented_identity, sub in _collect_substitutions(media, plan):
                original = sub.get("original", presented_identity)
                key = (original, sub.get("presented", presented_identity))
                if original in records and key not in seen_subs:
                    seen_subs.add(key)
                    records[original]["substitutions"].append(
                        {"media": media, **sub})
        return records

    def _write_build_record(self, build_id: str, records: dict) -> None:
        build_dir = self.builds_dir / build_id
        build_dir.mkdir(parents=True, exist_ok=True)
        (build_dir / "build.json").write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    def _reading_report(self, plans: dict) -> list[dict]:
        report = []
        for media, code in self.profiles.get("reading_requests", []):
            plan = plans.get(media)
            item = {"media": media, "code": code}
            if plan is None or code not in plan.locators:
                item["status"] = "unlocatable"
            else:
                loc = plan.locators[code]
                item["status"] = "ok"
                item["locator"] = ({"seq": loc} if media == SPEECH_MEDIA
                                   else {"page": loc[0], "row": loc[1]})
            report.append(item)
        return report


def _code_to_identity(registry: ReferenceRegistry, code: str) -> str | None:
    for identity, assigned in registry.assignments.items():
        if assigned == code:
            return identity
    return None


def _collect_substitutions(media: str, plan):
    found = []
    if media == SPEECH_MEDIA:
        for step in plan.steps:
            if step.substitution:
                found.append((step.identity, step.substitution))
    else:
        for page in plan.pages:
            for placed in page:
                if placed.substitution:
                    found.append((placed.identity, placed.substitution))
    return found


def _loc_key(loc: dict) -> str:
    if "seq" in loc:
        return f"seq:{loc['seq']}"
    return f"p{loc['page']}:r{loc['row']}"
