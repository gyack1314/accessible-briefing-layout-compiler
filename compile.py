#!/usr/bin/env python3
"""双媒介编译器的本地入口（隔离模式运行，不读取站点包/环境路径）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dualpub.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
