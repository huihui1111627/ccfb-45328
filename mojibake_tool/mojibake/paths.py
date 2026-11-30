# -*- coding: utf-8 -*-
"""出错路径模型。

一次转错 = 一段字节（真实编码 right）被当成了另一种编码（wrong）解码，
结果又按 UTF-8 存进了新库。多次转错就是多步串联。

正向（制造乱码）：M = T.encode(step.right).decode(step.wrong)
反向（还原）：    T = M.encode(step.wrong).decode(step.right)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

REPLACEMENT = "�"


@dataclass(frozen=True)
class Step:
    wrong: str          # 被误当成了哪种编码
    right: str          # 字节实际是什么编码
    label: str = ""

    def describe(self) -> str:
        return self.label or f"{self.right}->被当{self.wrong}读"


# 基础单步。覆盖用户描述的三类来源：
#   国标码(GBK)被当西欧(Latin-1/CP1252)读、UTF-8 被当西欧读、UTF-8 被当 GBK 读。
BASE_STEPS: List[Step] = [
    Step("gbk",     "utf-8",   "UTF-8字节被当作GBK解码"),
    Step("latin-1", "utf-8",   "UTF-8字节被当作Latin-1解码"),
    Step("cp1252",  "utf-8",   "UTF-8字节被当作CP1252解码"),
    Step("latin-1", "gbk",     "GBK字节被当作Latin-1解码"),
    Step("cp1252",  "gbk",     "GBK字节被当作CP1252解码"),
    Step("utf-8",   "gbk",     "GBK字节被当作UTF-8解码"),  # 几乎必然有损，仅用于有损候选
]

# 无损检测只取前 5 步（GBK->UTF-8 严格解码几乎不可能成功，只会出现在有损场景）
STRICT_STEPS = BASE_STEPS[:5]


def corrupt_step(text: str, step: Step, errors: str = "strict") -> str:
    """正向走一步：制造乱码（也用于往返验证）。"""
    return text.encode(step.right, errors=errors).decode(step.wrong, errors=errors)


def restore_step(text: str, step: Step, errors: str = "strict") -> str:
    """反向走一步：还原。"""
    return text.encode(step.wrong, errors=errors).decode(step.right, errors=errors)


def corrupt_path(text: str, steps: Tuple[Step, ...], errors: str = "strict") -> str:
    for s in steps:
        text = corrupt_step(text, s, errors)
    return text


def restore_path(text: str, steps: Tuple[Step, ...], errors: str = "strict") -> str:
    for s in reversed(steps):
        text = restore_step(text, s, errors)
    return text


def candidate_paths(max_depth: int = 3) -> List[Tuple[Step, ...]]:
    """所有候选路径：单步 + 多步串联。"""
    paths: List[Tuple[Step, ...]] = [(s,) for s in STRICT_STEPS]
    level = paths[:]
    for _ in range(max_depth - 1):
        nxt = []
        for p in level:
            for s in STRICT_STEPS:
                nxt.append(p + (s,))
        paths.extend(nxt)
        level = nxt
    return paths


def path_key(steps: Tuple[Step, ...]) -> str:
    """路径的规范名。Latin-1 与 CP1252 互为近似，还原结果相同时归并展示。"""
    parts = []
    for s in steps:
        w = "latin1/cp1252" if s.wrong in ("latin-1", "cp1252") else s.wrong
        parts.append(f"{s.right}→误读为{w}")
    return " → ".join(parts) + ("（%d次转错）" % len(steps) if len(steps) > 1 else "")


def path_family(steps: Tuple[Step, ...]) -> str:
    """用于评测时比较路径是否等价（latin-1/cp1252 视为同族）。"""
    fam = []
    for s in steps:
        w = "latin1" if s.wrong in ("latin-1", "cp1252") else s.wrong
        fam.append(f"{s.right}|{w}")
    return ";".join(fam)
