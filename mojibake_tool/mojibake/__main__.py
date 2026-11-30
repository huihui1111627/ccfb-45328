# -*- coding: utf-8 -*-
"""命令行入口：

  python -m mojibake gen-data --rows 20000 --outdir data
  python -m mojibake evaluate --data data/test_table.csv --truth data/ground_truth.json
  python -m mojibake fix input.csv --out fixed.csv --audit audit.csv --report report.html
"""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None):
    p = argparse.ArgumentParser(prog="mojibake", description="乱码识别与还原工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen-data", help="生成测试数据和答案")
    g.add_argument("--rows", type=int, default=20000)
    g.add_argument("--seed", type=int, default=20261201)
    g.add_argument("--outdir", default="data")

    e = sub.add_parser("evaluate", help="在测试数据上评测判对/判错/不敢判")
    e.add_argument("--data", required=True)
    e.add_argument("--truth", required=True)
    e.add_argument("--details", default=None, help="判错明细输出 json")
    e.add_argument("--max-depth", type=int, default=2)

    f = sub.add_parser("fix", help="修复一张表的 CSV 导出")
    f.add_argument("input")
    f.add_argument("--out", default=None, help="修复后的 CSV")
    f.add_argument("--audit", default=None, help="逐字段审计 CSV")
    f.add_argument("--report", default=None, help="HTML 报告")
    f.add_argument("--eval-truth", default=None, help="若有答案 json，报告里附带评测")
    f.add_argument("--threshold", type=float, default=0.6, help="改写置信度门槛")
    f.add_argument("--max-depth", type=int, default=2, help="最多追溯几层转错")

    args = p.parse_args(argv)

    if args.cmd == "gen-data":
        from .gen_data import write_dataset
        os.makedirs(args.outdir, exist_ok=True)
        csv_path = os.path.join(args.outdir, "test_table.csv")
        truth_path = os.path.join(args.outdir, "ground_truth.json")
        rows, truth = write_dataset(csv_path, truth_path, args.rows, args.seed)
        n_bad = sum(1 for t in truth if t["status"] != "clean")
        print(f"已生成 {len(rows)} 行 -> {csv_path}")
        print(f"答案 {len(truth)} 条（其中乱码 {n_bad} 条）-> {truth_path}")

    elif args.cmd == "evaluate":
        from .evaluate import evaluate, print_report
        result = evaluate(args.data, args.truth, args.details, args.max_depth)
        print_report(result)
        if result["wrong_rate"] > 0.005:
            print("!! 判错率超过 0.5%，请检查", file=sys.stderr)
            sys.exit(1)

    elif args.cmd == "fix":
        from .tablefix import fix_table, read_csv, write_audit_csv, write_csv
        rows = read_csv(args.input)
        result = fix_table(rows, apply_threshold=args.threshold,
                           max_depth=args.max_depth)
        base = os.path.splitext(os.path.basename(args.input))[0]
        out = args.out or f"{base}.fixed.csv"
        write_csv(out, result.columns, result.fixed_rows)
        print(f"修复表 -> {out}")
        if args.audit:
            write_audit_csv(args.audit, result)
            print(f"审计表 -> {args.audit}")
        if args.report:
            from .report import write_report
            eval_summary = None
            if args.eval_truth:
                from .evaluate import evaluate
                eval_summary = evaluate(args.input, args.eval_truth,
                                        max_depth=args.max_depth)
            write_report(args.report, result, table_name=base,
                         eval_summary=eval_summary)
            print(f"报告 -> {args.report}")


if __name__ == "__main__":
    main()
