"""命令行入口：compile / locate / trace。

用法：
    python3 -m dualpub compile <源目录> <profiles.json> <输出目录> <入口文档>
        [--sources a.read b.read ...] [--media tactile compact speech]
    python3 -m dualpub locate <输出目录> <R编号> [--build <build_id>]
    python3 -m dualpub trace  <输出目录> <对象身份或R编号>

所有产物都在本地输出目录，可离线核对，不依赖点显器或语音服务。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .build import Compiler


def cmd_compile(args) -> int:
    medias = tuple(args.media)
    compiler = Compiler(Path(args.source_dir), Path(args.profiles),
                        Path(args.out_dir))
    result = compiler.compile(args.entry, args.sources, medias=medias)
    print(f"build_id: {result.build_id}")
    for media, rel in result.outputs.items():
        print(f"输出 {media:8s} -> {Path(args.out_dir) / rel}")
    if result.diags.items:
        print("诊断：", file=sys.stderr)
        print(result.diags.text(), file=sys.stderr)
    print("阅读请求：")
    for item in result.records.get("reading_requests", []):
        if item["status"] == "ok":
            loc = item.get("locator", {})
            where = (f"第 {loc['seq']} 步" if "seq" in loc
                     else f"第 {loc['page']} 页第 {loc['row']} 行")
            print(f"  {item['media']:8s} {item['code']}: {where}")
        else:
            print(f"  {item['media']:8s} {item['code']}: 无法定位（见诊断）")
    return 0 if result.diags.ok else 2


def _load_builds(out_dir: Path) -> list[dict]:
    builds_dir = out_dir / "builds"
    if not builds_dir.exists():
        return []
    records = []
    for path in builds_dir.glob("*/build.json"):
        records.append(json.loads(path.read_text(encoding="utf-8")))
    records.sort(key=lambda r: r.get("generated_at", ""))
    return records


def cmd_locate(args) -> int:
    records = _load_builds(Path(args.out_dir))
    if args.build:
        records = [r for r in records if r["build_id"] == args.build]
    if not records:
        print("没有找到编译记录", file=sys.stderr)
        return 1
    found = False
    for record in records:
        for identity, ref in record.get("references", {}).items():
            if ref["code"] != args.code:
                continue
            found = True
            print(f"build {record['build_id']}  {args.code} -> {identity}"
                  f"{'（受保护编号）' if ref['pinned'] else ''}")
            for media, loc in ref["locators"].items():
                if "seq" in loc:
                    print(f"  {media:8s} 朗读第 {loc['seq']} 步")
                else:
                    print(f"  {media:8s} 第 {loc['page']} 页第 {loc['row']} 行")
    if not found:
        print(f"参考编号 {args.code} 在所选发布版中没有阅读位置", file=sys.stderr)
        return 1
    return 0


def cmd_trace(args) -> int:
    records = _load_builds(Path(args.out_dir))
    if not records:
        print("没有找到编译记录", file=sys.stderr)
        return 1
    key = args.target
    found = False
    for record in records:
        for identity, ref in record.get("references", {}).items():
            if identity != key and ref["code"] != key:
                continue
            found = True
            print(f"build {record['build_id']}  对象 {identity}（{ref['code']}）")
            print(f"  原声明来源：{record.get('entry')} 文档集，"
                  f"指纹 {record.get('source_fingerprint')}")
            if ref["substitutions"]:
                print("  替代表达（为何能替用）：")
                for sub in ref["substitutions"]:
                    print(f"    [{sub['media']}] {sub['original']} -> "
                          f"{sub['presented']}")
                    print(f"      声明：{sub['alt_clause']}（第 "
                          f"{sub['declared_at_line']} 行）")
                    print(f"      理由：{sub['reason']}")
            else:
                print("  无替代：两个媒介均直接呈现原声明")
            print("  各媒介阅读位置：")
            for media, loc in ref["locators"].items():
                if "seq" in loc:
                    print(f"    {media:8s} 朗读第 {loc['seq']} 步")
                else:
                    print(f"    {media:8s} 第 {loc['page']} 页第 {loc['row']} 行")
    if not found:
        print(f"未找到 {key} 的记录", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dualpub",
                                     description="双媒介阅读编译器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("compile", help="编译描述源与媒介配置")
    p.add_argument("source_dir")
    p.add_argument("profiles")
    p.add_argument("out_dir")
    p.add_argument("entry")
    p.add_argument("--sources", nargs="*", default=None,
                   help="相对源目录的 .read 文件（默认取 sources/*.read）")
    p.add_argument("--media", nargs="*",
                   default=["tactile", "speech"],
                   choices=["tactile", "compact", "speech"])
    p.set_defaults(func=cmd_compile)

    p = sub.add_parser("locate", help="在发布版中查找参考编号的阅读位置")
    p.add_argument("out_dir")
    p.add_argument("code")
    p.add_argument("--build", default=None)
    p.set_defaults(func=cmd_locate)

    p = sub.add_parser("trace", help="从任一表示回溯原声明与替代理由")
    p.add_argument("out_dir")
    p.add_argument("target", help="对象身份（doc::name）或参考编号")
    p.set_defaults(func=cmd_trace)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
