"""Streamlit Cloud 入口：把 app/main.py 作为主程序运行。

部署时 Main file path 填 streamlit_app.py 即可。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
runpy.run_path(str(ROOT / "app" / "main.py"), run_name="__main__")
