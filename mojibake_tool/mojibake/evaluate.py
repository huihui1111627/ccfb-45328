# -*- coding: utf-8 -*-
"""评测：把检测器跑在生成的测试表上，逐字段和答案对比。

统计：判对 / 判错 / 不敢判。判错必须为零或接近零。
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from typing import Dict, List

from .detector import CLEAN, CORRUPTED, LOSSY, MIXED, UNCERTAIN, detect
from .paths import REPLACEMENT


def _restore_matches(restored: str, recoverable: str, lost_positions) -> bool:
    """还原结果与答案比对：丢失位置允许是 � 或 ?。"""
    if restored is None or len(restored) != len(recoverable):
        return False
    lost = set(lost_positions)
    for i, (a, b) in enumerate(zip(restored, recoverable)):
        if i in lost:
            if a not in (REPLACEMENT, "?") and a != b:
                return False
        elif a != b:
            return False
    return True


def evaluate(test_csv: str, truth_json: str, details_out: str = None,
             max_depth: int = 2) -> dict:
    with open(test_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with open(truth_json, encoding="utf-8") as f:
        truth = json.load(f)

    counts = Counter()                       # correct / wrong / abstain
    by_path = defaultdict(Counter)           # 每种真实出错路径下的表现
    confusion = Counter()                    # (真实状态, 判定状态)
    wrong_cases = []

    for t in truth:
        val = rows[t["row"]][t["column"]]
        v = detect(val, max_depth=max_depth)
        tstatus = t["status"]
        confusion[(tstatus, v.status)] += 1

        ok = False
        if tstatus == "clean":
            ok = v.status == CLEAN
        elif tstatus == "corrupted":
            ok = (v.status == CORRUPTED
                  and _restore_matches(v.restored, t["recoverable"], []))
        elif tstatus == "lossy":
            ok = (v.status in (LOSSY, CORRUPTED)
                  and _restore_matches(v.restored, t["recoverable"], t["lost_positions"]))
        elif tstatus == "mixed":
            ok = v.status == MIXED and v.restored == t["recoverable"]

        if ok:
            counts["correct"] += 1
            by_path[t["path"] or "（无-好的）"]["correct"] += 1
        elif v.status == UNCERTAIN:
            counts["abstain"] += 1
            by_path[t["path"] or "（无-好的）"]["abstain"] += 1
        else:
            counts["wrong"] += 1
            by_path[t["path"] or "（无-好的）"]["wrong"] += 1
            wrong_cases.append({
                "row": t["row"], "column": t["column"],
                "truth_status": tstatus, "truth_path": t["path"],
                "original": t["original"], "corrupted": val,
                "detected": v.status, "detected_path": v.path_key,
                "restored": v.restored, "recoverable": t["recoverable"],
                "confidence": v.confidence, "note": v.note,
            })

    total = sum(counts.values())
    result = {
        "total": total,
        "correct": counts["correct"],
        "wrong": counts["wrong"],
        "abstain": counts["abstain"],
        "correct_rate": counts["correct"] / total,
        "wrong_rate": counts["wrong"] / total,
        "abstain_rate": counts["abstain"] / total,
        "by_path": {k: dict(v) for k, v in sorted(by_path.items())},
        "confusion": {f"{a} -> {b}": n for (a, b), n in sorted(confusion.items())},
    }
    if details_out:
        with open(details_out, "w", encoding="utf-8") as f:
            json.dump({"summary": result, "wrong_cases": wrong_cases}, f,
                      ensure_ascii=False, indent=1)
    return result


def print_report(result: dict) -> None:
    print("=" * 64)
    print(f"总字段数: {result['total']}")
    print(f"  判对:   {result['correct']}  ({result['correct_rate']:.2%})")
    print(f"  判错:   {result['wrong']}  ({result['wrong_rate']:.2%})")
    print(f"  不敢判: {result['abstain']}  ({result['abstain_rate']:.2%})")
    print("-" * 64)
    print("按真实出错路径分：")
    for path, c in result["by_path"].items():
        n = sum(c.values())
        print(f"  {path or '（无）'}")
        print(f"    共{n}: 对{c.get('correct',0)} 错{c.get('wrong',0)} 弃权{c.get('abstain',0)}")
    print("-" * 64)
    print("状态混淆（真实 -> 判定）:")
    for k, n in result["confusion"].items():
        print(f"  {k}: {n}")
    print("=" * 64)
