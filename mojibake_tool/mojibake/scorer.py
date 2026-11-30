# -*- coding: utf-8 -*-
"""文本质量打分：判断一段文本更像"正常中文"还是"乱码"。

不依赖外部语料。常用汉字判定利用 GB2312 的区位设计：
一级字（3755 个最常用字，按拼音排序）位于 GBK 编码 B0A1-D7FE 区间，
二级字（次常用）位于 D8A1-F7FE。这相当于一张内置的常用字频率表。
"""
from __future__ import annotations

import unicodedata

_REPLACEMENT = "�"


def _gbk_bytes(ch: str):
    try:
        return ch.encode("gbk")
    except UnicodeEncodeError:
        return None


def is_common_cjk(ch: str) -> bool:
    """GB2312 一级字（最常用 3755 字）。"""
    b = _gbk_bytes(ch)
    return b is not None and len(b) == 2 and 0xB0 <= b[0] <= 0xD7 and 0xA1 <= b[1] <= 0xFE


def is_level2_cjk(ch: str) -> bool:
    """GB2312 二级字（次常用 3008 字）。"""
    b = _gbk_bytes(ch)
    return b is not None and len(b) == 2 and 0xD8 <= b[0] <= 0xF7 and 0xA1 <= b[1] <= 0xFE


def is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x4E00 <= o <= 0x9FFF
        or 0x3400 <= o <= 0x4DBF      # 扩展 A（不少生僻姓名用字在这里）
        or 0x20000 <= o <= 0x2A6DF    # 扩展 B
        or 0x2A700 <= o <= 0x2EBEF    # 扩展 C-F
        or 0xF900 <= o <= 0xFAFF      # 兼容表意
    )


def is_emoji(ch: str) -> bool:
    o = ord(ch)
    return (
        0x1F000 <= o <= 0x1FAFF
        or 0x2600 <= o <= 0x27BF
        or 0x2B00 <= o <= 0x2BFF
        or o in (0xFE0F, 0x200D, 0x2764)
        or 0x1F1E6 <= o <= 0x1F1FF
    )


def is_cjk_punct_or_fullwidth(ch: str) -> bool:
    o = ord(ch)
    return (
        0x3000 <= o <= 0x303F         # CJK 标点
        or 0xFF00 <= o <= 0xFFEF      # 全角形式
        or 0x2010 <= o <= 0x203F      # 常用引号破折号等
    )


_ASCII_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
                " .,!?;:-_()[]{}<>/@#&%*+=\"'\\|\n\t~`^$")


def char_score(ch: str) -> float:
    """单字质量分：越高越像正常文本，负数是乱码特征。"""
    o = ord(ch)
    if ch == _REPLACEMENT:
        return -5.0
    if o < 0x20 and ch not in "\t\n":
        return -5.0
    if 0x7F <= o <= 0x9F:
        return -4.0                       # C1 控制区 / cp1252 特殊字符区
    if 0xA0 <= o <= 0xFF:
        return -2.5                       # Latin-1 补充区：西欧误读乱码的典型特征
    if is_common_cjk(ch):
        return 2.0
    if is_level2_cjk(ch):
        return 0.9
    if is_cjk(ch):
        # 生僻字：GBK 收了的（如部分姓名用字）略高，纯扩展区更低但不为负
        return 0.5 if _gbk_bytes(ch) is not None else 0.25
    if ch in _ASCII_OK:
        return 1.0
    if is_emoji(ch):
        return 0.8
    if is_cjk_punct_or_fullwidth(ch):
        return 1.2
    cat = unicodedata.category(ch)
    if cat.startswith("L") or cat.startswith("N"):
        return 0.3                        # 其他文字/数字：中性
    return -0.5


# 经典乱码签名：U+FFFD 的 UTF-8 字节被当 GBK 读是"锟斤拷"（连续两个则成"锟铰拷"），
# 被当 Latin-1 读是"ï¿½"。还原结果里若还带这些，说明它本身仍是乱码。
_MOJIBAKE_SIGNATURES = ("锟斤拷", "锟斤", "斤拷", "锟铰拷", "锟铰", "铰拷", "锟�",
                        "ï¿½", "ï¿", "¿½")


def text_score(text: str) -> float:
    """平均分。"""
    if not text:
        return 0.0
    total = sum(char_score(c) for c in text)
    for sig in _MOJIBAKE_SIGNATURES:
        total -= 3.0 * text.count(sig)
    return total / len(text)


def is_suspicious_char(ch: str) -> bool:
    """是否带有乱码嫌疑（用于快速预筛和分段检测）。"""
    o = ord(ch)
    if ch == _REPLACEMENT:
        return True
    if 0x7F <= o <= 0xFF:
        return True
    if o < 0x20 and ch not in "\t\n":
        return True
    if is_cjk(ch) and not is_common_cjk(ch) and not is_level2_cjk(ch):
        return True                       # 罕见 CJK 字簇可能是 UTF-8 被当 GBK 读
    return False


def suspicion(text: str) -> float:
    """0~1，乱码嫌疑程度。"""
    if not text:
        return 0.0
    bad = sum(1 for c in text if is_suspicious_char(c))
    bad += len(_qmark_run_indices(text))
    return bad / len(text)


def _qmark_run_indices(text: str):
    """连续 >=2 个 '?' 是字节丢失的典型痕迹（正常文本极少这么写）。"""
    idx = set()
    run = []
    for i, c in enumerate(text):
        if c == "?":
            run.append(i)
        else:
            if len(run) >= 2:
                idx.update(run)
            run = []
    if len(run) >= 2:
        idx.update(run)
    return idx


def looks_clean(text: str) -> bool:
    """快速通道：完全没有可疑字符，直接判好（性能 + 精度）。"""
    if not text:
        return True
    if "?" in text or _REPLACEMENT in text:
        return False                      # 有丢失痕迹，不能走快速通道
    for ch in text:
        o = ord(ch)
        if ch in _ASCII_OK:
            continue
        if is_common_cjk(ch) or is_cjk_punct_or_fullwidth(ch) or is_emoji(ch):
            continue
        if is_level2_cjk(ch):
            continue
        return False
    return True
