"""编译器共享夹具：在临时目录生成 .read 源与 profiles，不触碰原始资料。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dualpub.build import Compiler  # noqa: E402
from dualpub.diagnostics import Code, Diagnostics  # noqa: E402
from dualpub.parser import load_documents  # noqa: E402
from dualpub.resolver import Resolver  # noqa: E402

PROFILES = {
    "tactile": {"width": 24, "height": 6},
    "compact": {"width": 20, "height": 4},
    "speech": {"max_intro_words": 60},
    "pinned": {"plots::baseline": "R13", "plots::contour": "R18"},
    "values": {"baseline": [[1.3, 2.1], [3.8, 4.1]],
               "late": [[1.8, 2.4], [4.2, 4.6]]},
    "reading_requests": [["tactile", "R18"], ["speech", "R18"],
                         ["compact", "R13"]],
}


def write_source(root: Path, name: str, text: str) -> Path:
    sources = root / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    path = sources / name
    path.write_text(text, encoding="utf-8")
    return path


def write_profiles(root: Path, profiles: dict | None = None) -> Path:
    path = root / "profiles.json"
    path.write_text(json.dumps(profiles or PROFILES, ensure_ascii=False),
                    encoding="utf-8")
    return path


def compile_sources(tmp: Path, files: dict[str, str], entry: str,
                    medias=("tactile", "speech"), profiles: dict | None = None):
    for name, text in files.items():
        write_source(tmp, name, text)
    prof = write_profiles(tmp, profiles)
    out = tmp / "out"
    compiler = Compiler(tmp, prof, out)
    result = compiler.compile(entry, [f"sources/{n}" for n in files],
                              medias=medias)
    return result


def analyze(files: dict[str, str], medias=("speech", "tactile", "compact")):
    """只跑解析+语义检查，返回 (docs, diags)。"""
    import tempfile
    diags = Diagnostics()
    tmp = tempfile.mkdtemp()
    paths = [write_source(Path(tmp), name, text) for name, text in files.items()]
    docs = load_documents(paths, diags)
    Resolver(docs, diags).check_all(medias=medias)
    return docs, diags


def codes(diags: Diagnostics) -> set[str]:
    return {d.code for d in diags.items}
