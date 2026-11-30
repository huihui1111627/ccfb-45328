# -*- coding: utf-8 -*-
"""乱码识别与还原工具。"""
from .detector import detect, Verdict
from .tablefix import fix_table

__all__ = ["detect", "Verdict", "fix_table"]
__version__ = "0.1.0"
