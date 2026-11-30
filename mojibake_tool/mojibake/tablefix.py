# -*- coding: utf-8 -*-
"""表级处理：读 CSV 导出，逐行逐字段检测，产出修复表 + 审计表 + 路径分布汇总。

每一行独立判断（同一张表不同来源的行出错方式不同，绝不按列一刀切）；
汇总只是给人看的分布统计，不影响逐行判定。
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .detector import (CLEAN, CORRUPTED, LOSSY, MIXED, UNCERTAIN, Verdict,
                       detect)

# 置信度达到此值才真的改写入修复表；不够的保留原样并在审计表标出
APPLY_THRESHOLD = 0.6


@dataclass
class CellResult:
    row: int
    column: str
    original: str
    verdict: Verdict
    applied: bool           # 是否写入了修复结果
    final: str              # 修复表里的最终值


@dataclass
class TableResult:
    columns: List[str]
    fixed_rows: List[Dict[str, str]]
    cells: List[CellResult]
    path_dist: Dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))

    def summary(self) -> Dict[str, Counter]:
        out = defaultdict(Counter)
        for c in self.cells:
            out[c.column][c.verdict.status] += 1
        return dict(out)


def fix_table(rows: List[Dict[str, str]], apply_threshold: float = APPLY_THRESHOLD,
              max_depth: int = 2) -> TableResult:
    """逐行逐字段处理。rows: csv.DictReader 读出的字典列表。"""
    columns = list(rows[0].keys()) if rows else []
    fixed_rows: List[Dict[str, str]] = []
    cells: List[CellResult] = []
    path_dist: Dict[str, Counter] = defaultdict(Counter)

    for i, row in enumerate(rows):
        fixed = {}
        for col, val in row.items():
            val = val if val is not None else ""
            v = detect(val, max_depth=max_depth)
            applied = False
            final = val
            if v.status in (CORRUPTED, LOSSY, MIXED) and v.confidence >= apply_threshold \
                    and v.restored is not None:
                final = v.restored
                applied = True
            if v.status not in (CLEAN,):
                path_dist[col][v.path_key or v.status] += 1
            cells.append(CellResult(i, col, val, v, applied, final))
            fixed[col] = final
        fixed_rows.append(fixed)

    return TableResult(columns, fixed_rows, cells, dict(path_dist))


def read_csv(path: str, encoding: str = "utf-8") -> List[Dict[str, str]]:
    with open(path, newline="", encoding=encoding) as f:
        return list(csv.DictReader(f))


def write_csv(path: str, columns: List[str], rows: List[Dict[str, str]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def write_audit_csv(path: str, result: TableResult) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["行号", "列名", "判定", "置信度", "出错路径", "原值",
                    "还原结果", "是否已改写", "丢失字符数", "说明"])
        for c in result.cells:
            v = c.verdict
            w.writerow([c.row, c.column, v.status, f"{v.confidence:.2f}",
                        v.path_key, c.original,
                        v.restored if v.restored is not None else "",
                        "是" if c.applied else "否",
                        v.lost_count, v.note])
