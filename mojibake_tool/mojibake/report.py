# -*- coding: utf-8 -*-
"""生成静态 HTML 报告：每张表各种出错路径分布 + 逐行对照。"""
from __future__ import annotations

import html
import json
from typing import Optional

from .detector import CLEAN, CORRUPTED, LOSSY, MIXED, UNCERTAIN
from .tablefix import TableResult

_STATUS_LABEL = {
    CLEAN: ("好的", "#2e7d32"),
    CORRUPTED: ("乱码·已无损还原", "#1565c0"),
    LOSSY: ("乱码·有损部分还原", "#e65100"),
    MIXED: ("字段内部分乱码", "#6a1b9a"),
    UNCERTAIN: ("不敢判", "#b71c1c"),
}


def _esc(s) -> str:
    return html.escape("" if s is None else str(s))


def build_html(result: TableResult, table_name: str = "客户表",
               eval_summary: Optional[dict] = None,
               max_rows: int = 5000) -> str:
    cells = result.cells
    total = len(cells)
    status_counts = {}
    for c in cells:
        status_counts[c.verdict.status] = status_counts.get(c.verdict.status, 0) + 1

    # 路径分布（按列）
    dist_rows = []
    for col, counter in result.path_dist.items():
        for path, n in counter.most_common():
            dist_rows.append((col, path, n))

    # 逐行对照（只展示非 clean 与部分 clean 抽样，避免文件过大）
    shown = [c for c in cells if c.verdict.status != CLEAN][:max_rows]
    clean_shown = [c for c in cells if c.verdict.status == CLEAN][:200]

    def bar(status):
        n = status_counts.get(status, 0)
        pct = (n / total * 100) if total else 0
        label, color = _STATUS_LABEL[status]
        return (f'<div class="bar-row"><span class="bar-label">{label}</span>'
                f'<span class="bar-track"><span class="bar-fill" style="width:{pct:.1f}%;'
                f'background:{color}"></span></span>'
                f'<span class="bar-num">{n} ({pct:.1f}%)</span></div>')

    eval_html = ""
    if eval_summary:
        eval_html = f"""
  <h2>与答案对比（测试模式）</h2>
  <div class="cards">
    <div class="card"><div class="num ok">{eval_summary['correct']} ({eval_summary['correct_rate']:.1%})</div><div>判对</div></div>
    <div class="card"><div class="num {'bad' if eval_summary['wrong'] else 'ok'}">{eval_summary['wrong']} ({eval_summary['wrong_rate']:.1%})</div><div>判错</div></div>
    <div class="card"><div class="num warn">{eval_summary['abstain']} ({eval_summary['abstain_rate']:.1%})</div><div>不敢判</div></div>
  </div>"""

    def cell_row(c):
        v = c.verdict
        label, color = _STATUS_LABEL[v.status]
        lost = ""
        if v.lost_count:
            lost = f'<div class="lost">丢失 {v.lost_count} 字，位置 {list(v.lost_positions)}</div>'
        changed = ' changed' if c.applied else ''
        return f"""<tr class="data{changed}">
  <td>{c.row}</td><td>{_esc(c.column)}</td>
  <td class="mono">{_esc(c.original)}</td>
  <td><span class="tag" style="background:{color}">{label}</span>
      <div class="conf">把握 {v.confidence:.0%}</div></td>
  <td class="path">{_esc(v.path_key)}</td>
  <td class="mono">{_esc(v.restored if v.restored is not None else '')}{lost}</td>
  <td class="note">{_esc(v.note)}</td>
</tr>"""

    rows_html = "\n".join(cell_row(c) for c in shown + clean_shown)
    dist_html = "\n".join(
        f"<tr><td>{_esc(col)}</td><td class='path'>{_esc(path)}</td><td>{n}</td></tr>"
        for col, path, n in dist_rows) or "<tr><td colspan=3>未发现乱码</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>乱码检测报告 - {_esc(table_name)}</title>
<style>
 body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:24px;color:#222}}
 h1{{font-size:22px}} h2{{font-size:17px;margin-top:32px}}
 .cards{{display:flex;gap:16px;margin:16px 0}}
 .card{{border:1px solid #ddd;border-radius:8px;padding:14px 22px;text-align:center}}
 .num{{font-size:24px;font-weight:600}} .ok{{color:#2e7d32}} .bad{{color:#b71c1c}} .warn{{color:#e65100}}
 .bar-row{{display:flex;align-items:center;gap:8px;margin:4px 0}}
 .bar-label{{width:140px;font-size:13px}}
 .bar-track{{flex:1;background:#eee;border-radius:4px;height:14px;overflow:hidden}}
 .bar-fill{{display:block;height:100%}}
 .bar-num{{width:120px;font-size:12px;color:#666}}
 table{{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}}
 th,td{{border:1px solid #ddd;padding:6px 8px;vertical-align:top;text-align:left}}
 th{{background:#f5f5f5;position:sticky;top:0}}
 .mono{{font-family:ui-monospace,Menlo,monospace;word-break:break-all;max-width:280px}}
 .tag{{color:#fff;border-radius:4px;padding:1px 6px;font-size:12px;white-space:nowrap}}
 .conf{{font-size:11px;color:#888;margin-top:2px}}
 .path{{font-size:12px;color:#555;max-width:220px}}
 .note{{font-size:12px;color:#777;max-width:260px}}
 .lost{{color:#e65100;font-size:12px;margin-top:4px}}
 tr.changed{{background:#f0f7ff}}
 .filter{{margin:8px 0}} .filter button{{margin-right:6px;padding:4px 10px;cursor:pointer}}
</style></head><body>
<h1>乱码检测报告：{_esc(table_name)}</h1>
<p>共 {total} 个字段（{len(result.fixed_rows)} 行 × {len(result.columns)} 列）。
判定逐行逐字段独立进行；只有往返验证通过且把握达标的字段才会被改写。</p>
<div class="cards">
  <div class="card"><div class="num">{total}</div><div>字段总数</div></div>
  <div class="card"><div class="num ok">{status_counts.get(CLEAN,0)}</div><div>好的</div></div>
  <div class="card"><div class="num">{status_counts.get(CORRUPTED,0)}</div><div>已无损还原</div></div>
  <div class="card"><div class="num warn">{status_counts.get(LOSSY,0)}</div><div>有损部分还原</div></div>
  <div class="card"><div class="num">{status_counts.get(MIXED,0)}</div><div>字段内部分乱码</div></div>
  <div class="card"><div class="num bad">{status_counts.get(UNCERTAIN,0)}</div><div>不敢判（需人工）</div></div>
</div>
{''.join(bar(s) for s in (CLEAN, CORRUPTED, LOSSY, MIXED, UNCERTAIN))}
{eval_html}
<h2>出错路径分布（按列汇总，仅统计非"好的"字段）</h2>
<table><tr><th>列</th><th>出错路径</th><th>字段数</th></tr>{dist_html}</table>
<h2>逐字段对照（非"好的"全部列出，"好的"抽样 200 条）</h2>
<div class="filter">
 <button onclick="filt('')">全部</button>
 <button onclick="filt('changed')">只看已改写</button>
</div>
<table id="detail"><tr><th>行</th><th>列</th><th>原样</th><th>判断</th><th>出错路径</th><th>还原结果</th><th>说明</th></tr>
{rows_html}</table>
<script>
function filt(cls){{document.querySelectorAll('#detail tr.data').forEach(r=>{{
 r.style.display = (!cls || r.classList.contains(cls)) ? '' : 'none';}});}}
</script>
</body></html>"""


def write_report(path: str, result: TableResult, table_name: str = "客户表",
                 eval_summary: Optional[dict] = None) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_html(result, table_name, eval_summary))
