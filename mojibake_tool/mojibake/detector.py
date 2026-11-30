# -*- coding: utf-8 -*-
"""逐字段乱码检测与还原。

判定原则（宁可弃权，不可判错）：
1. 无损路径：反向还原后，必须能按原路径正向转回与现状逐字节一致，才采信；
2. 还原文本的质量分必须显著高于现状（乱码不可能越转越通顺）；
3. 有损路径（出现 � / ? 替换）：通配校验，能还原多少还原多少，标出丢失位置；
4. 以上都不满足但看着可疑 -> uncertain（不敢判），绝不硬猜。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import List, Optional, Tuple

from .paths import (BASE_STEPS, REPLACEMENT, Step, candidate_paths,
                    corrupt_path, path_key, restore_path)
from .scorer import is_cjk, is_suspicious_char, looks_clean, suspicion, text_score

# 采信阈值：还原后质量分 >= MIN_RESTORED_SCORE，且提升达到分档要求
MIN_RESTORED_SCORE = 1.3
MIN_GAIN = 0.3            # 严格往返验证已是铁证，提升要求不需要太高
MIN_GAIN_DEEP = 0.1       # 二次及以上转错：乱码本身得分虚高，放宽提升要求
# 置信度低于此值 -> 不敢判
CONF_ABSTAIN = 0.6

CLEAN = "clean"                # 好的
CORRUPTED = "corrupted"        # 乱码，已无损还原
LOSSY = "lossy"                # 乱码且有字节丢失，部分还原
MIXED = "mixed"                # 字段内一部分乱一部分好
UNCERTAIN = "uncertain"        # 不敢判


@dataclass
class Verdict:
    status: str
    confidence: float
    path_key: str = ""                    # 出错路径描述
    restored: Optional[str] = None        # 还原结果（clean 时为原文）
    lost_positions: Tuple[int, ...] = ()  # 还原结果中丢失字符的位置
    note: str = ""

    @property
    def lost_count(self) -> int:
        return len(self.lost_positions)


def _accept(orig_score: float, rscore: float, text_len: int,
            depth: int = 1) -> bool:
    """是否采信一个还原候选。严格往返验证已通过（这是主要证据），
    这里再要求还原结果本身通顺、且比现状有提升。
    （实测：正常文本偶然产生的可逆候选得分都在 0.3 以下，够不到门槛；
    二次转错的乱码本身可能恰好是常用汉字、得分虚高，故深度>=2 时
    提升幅度要求放低）"""
    if rscore < MIN_RESTORED_SCORE:
        return False
    need = MIN_GAIN if depth <= 1 else MIN_GAIN_DEEP
    return (rscore - orig_score) >= need


def _confidence(gain: float, restored_score: float, depth: int, lossy: bool) -> float:
    # 往返验证通过已是强证据，基准 0.68；提升越大、结果越通顺越高
    conf = 0.68 + 0.12 * min(max(gain, 0.0), 1.5) / 1.5 \
           + 0.10 * min(restored_score, 2.0) / 2.0
    conf -= 0.04 * (depth - 1)
    if lossy:
        conf -= 0.12
    return max(0.0, min(0.99, conf))


def _rare_count(text: str) -> int:
    """还原结果里的"罕见字"数量（生僻汉字/拉丁扩展/符号等）。
    乱码倾向产生罕见字，真实文本倾向避开——用于候选间取舍。"""
    from .scorer import char_score
    return sum(1 for c in text if c != REPLACEMENT and char_score(c) < 0.6)


def _lossy_path_prior(steps) -> int:
    """路径先验：'GBK 字节被当 UTF-8 读'现实中极罕见（UTF-8 校验会拒绝
    绝大多数 GBK 字节序列），候选排序时排到最后。"""
    return sum(1 for s in steps if s.wrong == "utf-8" and s.right == "gbk")


def _strict_candidates(text: str, max_depth: int):
    """所有能通过往返验证的无损候选：[(restored, score, steps)]"""
    out = []
    seen = set()
    for steps in candidate_paths(max_depth):
        try:
            restored = restore_path(text, steps)
        except (UnicodeEncodeError, UnicodeDecodeError, ValueError):
            continue
        if restored == text or restored in seen:
            continue
        try:
            if corrupt_path(restored, steps) != text:   # 往返验证：必须逐字节一致
                continue
        except (UnicodeEncodeError, UnicodeDecodeError, ValueError):
            continue
        seen.add(restored)
        out.append((restored, text_score(restored), steps))
    return out


def _wildcard_match(observed: str, fwd: str):
    """有损往返校验。'?' 与 � 都视为丢失占位（通配）。

    占位字节会改变局部编解码配对（尤其 GBK 双字节），导致观察串与
    正向重转串在丢失点附近错位、长度不一。所以不用逐位比较，而是
    对齐后检查：每个不一致的块都必须紧挨占位符（丢失只影响邻近区域），
    且实锤匹配的字符数足够多、不少于发散字符数。
    返回 (solid_matches, wildcards) 或 None。
    """
    import difflib
    o = ["?" if c == REPLACEMENT else c for c in observed]
    f = ["?" if c == REPLACEMENT else c for c in fwd]
    sm = difflib.SequenceMatcher(a=o, b=f, autojunk=False)
    solid = wild = diff_nonwild = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for a, b in zip(o[i1:i2], f[j1:j2]):
                if a == "?" or b == "?":
                    wild += 1
                else:
                    solid += 1
            continue
        seg_o, seg_f = o[i1:i2], f[j1:j2]
        near_wild = ("?" in seg_o or "?" in seg_f
                     or (i1 > 0 and o[i1 - 1] == "?")
                     or (j1 > 0 and f[j1 - 1] == "?")
                     or (i2 < len(o) and o[i2] == "?")
                     or (j2 < len(f) and f[j2] == "?"))
        if not near_wild:
            return None                      # 离占位符很远还对不上：路径不对
        diff_nonwild += sum(1 for c in seg_o + seg_f if c != "?")
    if solid < 4 or solid < diff_nonwild:
        return None
    return solid, wild


def _score_excluding_lost(text: str) -> float:
    """质量分，跳过丢失占位符（�/?）——丢失不该拉低"已还原部分"的评价。"""
    kept = [c for c in text if c != REPLACEMENT]
    return text_score("".join(kept)) if kept else 0.0


def _lossy_candidates(text: str, max_depth: int = 2):
    """有损候选：编码/解码时错误字节被替换成了 ? 或 �。"""
    paths = [(s,) for s in BASE_STEPS]
    paths += [(s1, s2) for s1 in BASE_STEPS for s2 in BASE_STEPS]
    out = []
    seen = set()
    for steps in paths[: 6 + 36] if max_depth >= 2 else paths[:6]:
        try:
            restored = restore_path(text, steps, errors="replace")
        except (ValueError, LookupError):
            continue
        if restored == text or restored in seen:
            continue
        # 丢失的字已不可知，正向验证时用 '?' 占位（否则 � 会编成 EF BF BD，
        # 与观察到的 '?' 对不上，真路径反而验证失败）
        probe = restored.replace(REPLACEMENT, "?")
        try:
            fwd = corrupt_path(probe, steps, errors="replace")
        except (ValueError, LookupError):
            continue
        m = _wildcard_match(text, fwd)
        if m is None:
            continue
        if REPLACEMENT not in restored and "?" not in text and REPLACEMENT not in text:
            continue                          # 没有丢失痕迹，不属有损场景
        seen.add(restored)
        lost = tuple(i for i, c in enumerate(restored) if c == REPLACEMENT)
        out.append((restored, _score_excluding_lost(restored), steps, lost))
    return out


def _char_class(ch: str) -> str:
    """可疑字符的分类：拉丁扩展 / 汉字 / 其他。不同类不并簇——
    生僻汉字（如 𡔭）和旁边的拉丁乱码不是一回事。"""
    o = ord(ch)
    if 0x7F <= o <= 0xFF:
        return "latin"
    if is_cjk(ch):
        return "cjk"
    return "other"


def _find_spans(text: str):
    """可疑字符段：按字符类别切分的极大连续段（允许同类小段间夹 1-2 个正常字）。"""
    idx = [i for i, c in enumerate(text) if is_suspicious_char(c)]
    if not idx:
        return []
    spans = []
    start = prev = idx[0]
    cls = _char_class(text[start])
    for i in idx[1:]:
        c = _char_class(text[i])
        if c == cls and i - prev <= 3:
            prev = i
        else:
            spans.append((start, prev + 1, cls))
            start = prev = i
            cls = c
    spans.append((start, prev + 1, cls))
    return spans


def _restore_segment(seg: str):
    """尝试无损还原一个片段，返回 (restored, steps)；失败 None。
    片段门槛低于整字段：拉丁扩展乱码段在正常中文字段里本身就是铁证。"""
    best = None
    for steps in candidate_paths(2):
        try:
            r = restore_path(seg, steps)
        except (UnicodeEncodeError, UnicodeDecodeError, ValueError):
            continue
        if r == seg:
            continue
        try:
            if corrupt_path(r, steps) != seg:
                continue
        except (UnicodeEncodeError, UnicodeDecodeError, ValueError):
            continue
        gain = text_score(r) - text_score(seg)
        if text_score(r) >= 1.0 and gain >= 0.5:
            if best is None or _rare_count(r) < _rare_count(best[0]) \
                    or (_rare_count(r) == _rare_count(best[0])
                        and text_score(r) > text_score(best[0])):
                best = (r, steps)
    return best


def _detect_mixed(text: str, orig_score: float) -> Optional[Verdict]:
    """字段内只有一段是乱码：按类别切段，逐段尝试无损还原。"""
    spans = _find_spans(text)
    if not spans:
        return None
    chars = list(text)
    changed = []
    unexplained_latin = False
    for (s, e, cls) in spans:
        best = None
        for grow in (0, 1, 2):
            s2, e2 = max(0, s - grow), min(len(text), e + grow)
            seg = text[s2:e2]
            if len(seg) < 2:
                continue
            best = _restore_segment(seg)
            if best:
                best = (best[0], s2, e2, best[1])
                break
        if best is None:
            # 拉丁扩展乱码段解释不了 -> 整体放弃；单个罕见汉字可能是生僻字，跳过
            if cls == "latin" and e - s >= 2:
                unexplained_latin = True
            continue
        changed.append(best)
    if unexplained_latin or not changed:
        return None
    for r, s2, e2, steps in sorted(changed, key=lambda x: -x[1]):
        chars[s2:e2] = list(r)
    restored = "".join(chars)
    keys = "; ".join(path_key(c[3]) for c in changed)
    return Verdict(MIXED, 0.7, path_key=keys, restored=restored,
                   note=f"字段内{len(changed)}段乱码，已分段还原")


@lru_cache(maxsize=200_000)
def _detect_cached(text: str, max_depth: int) -> Verdict:
    return _detect(text, max_depth)


def detect(text: str, max_depth: int = 2) -> Verdict:
    """检测单个字段。相同内容自动走缓存（百万行重复值不怕）。"""
    if text is None:
        return Verdict(CLEAN, 1.0, restored=text)
    return _detect_cached(text, max_depth)


def _detect(text: str, max_depth: int) -> Verdict:
    if not text or not text.strip():
        return Verdict(CLEAN, 1.0, restored=text)
    if text.isascii() and all(32 <= ord(c) < 127 for c in text):
        return Verdict(CLEAN, 0.99, restored=text)   # 纯 ASCII 在这些路径下不会变

    orig_score = text_score(text)
    susp = suspicion(text)

    # ---- 1. 无损候选 ----
    cands = _strict_candidates(text, max_depth)
    if cands:
        # 多个候选都能往返验证时：罕见字少的优先（乱码爱生僻字，真文本不爱）
        cands.sort(key=lambda c: (_rare_count(c[0]), -c[1], len(c[2])))
        restored, rscore, steps = cands[0]
        gain = rscore - orig_score
        if _accept(orig_score, rscore, len(text), depth=len(steps)):
            conf = _confidence(gain, rscore, len(steps), lossy=False)
            if conf >= CONF_ABSTAIN:
                return Verdict(CORRUPTED, conf, path_key=path_key(steps),
                               restored=restored,
                               note=f"往返验证通过，质量分 {orig_score:.2f}→{rscore:.2f}")
        # 有候选但不够格：可疑，别硬判
        return Verdict(UNCERTAIN, 0.5, restored=None,
                       note="存在可逆转换但还原后文本质量提升不明显，不敢判")

    # ---- 2. 有损候选（有丢失痕迹才试）----
    had_lossy = False
    if "?" in text or REPLACEMENT in text:
        # 比较提升幅度时，'?'/� 是丢失占位不是真实内容，两边都不计入
        orig_score_l = _score_excluding_lost(text.replace("?", REPLACEMENT))
        lcands = _lossy_candidates(text, max_depth)
        had_lossy = bool(lcands)
        lcands.sort(key=lambda c: (_lossy_path_prior(c[2]), _rare_count(c[0]),
                                   -c[1], len(c[2]), len(c[3])))
        for restored, rscore, steps, lost in lcands:
            gain = rscore - orig_score_l
            lost_ratio = len(lost) / max(1, len(restored))
            rare = _rare_count(restored)
            # 有损路径的证据强度弱于无损，要求还原结果本身"干净"：
            # 最多 1 个罕见字（再多的话它自己就像乱码了）
            if not (rscore >= MIN_RESTORED_SCORE and gain >= 0.5
                    and lost_ratio <= 0.4 and rare <= 1):
                continue
            # 还原必须带来新字符。有些两步路径净效果约等于"原样+打丢失标记"，
            # 会把正常文本里的生僻字"还原"成丢失标记——那是破坏，不是还原
            if not (set(restored) - set(text) - {REPLACEMENT, "?"}):
                continue
            if _lossy_path_prior(steps) and (rare > 0 or rscore < 1.6):
                # "GBK 字节被当 UTF-8 读"：现实中极少发生（UTF-8 校验会拒绝
                # 绝大多数 GBK 字节序列），且它的"还原结果"经常本身仍是
                # 乱码。只在还原结果全是常用字、非常通顺时才采信。
                continue
            conf = _confidence(gain, rscore, len(steps), lossy=True)
            if conf < CONF_ABSTAIN:
                continue
            # '?' 可能是丢失的字，也可能本来就是问号，如实说明
            suspect = tuple(i for i, c in enumerate(text)
                            if c in ("?", REPLACEMENT)
                            and i < len(restored)
                            and restored[i] in ("?", REPLACEMENT))
            all_lost = tuple(sorted(set(lost) | set(suspect)))
            if all_lost:
                note = (f"有损还原：{len(all_lost)} 个字符在转错过程中已丢失"
                        f"（还原结果中第 {list(all_lost)} 位的 �/?），"
                        f"其余部分往返校验一致")
            else:
                note = "疑似有损路径，但未定位到具体丢失字符，请人工复核"
            return Verdict(LOSSY, conf, path_key=path_key(steps),
                           restored=restored, lost_positions=all_lost,
                           note=note)

    # ---- 3. 字段内部分乱码 ----
    # 含 ?/� 的字段不做分段还原：丢失段无法严格往返验证，
    # 只还原其中"好的"部分会得出半对半错的结果（宁可弃权）
    if 0 < susp < 1.0 and len(text) >= 4 \
            and "?" not in text and REPLACEMENT not in text:
        v = _detect_mixed(text, orig_score)
        if v is not None:
            return v

    # ---- 4. 收尾：好 / 不敢判 ----
    if had_lossy:
        return Verdict(UNCERTAIN, 0.5,
                       note="存在近似的有损还原路径但把握不足，不敢判")
    # 短字段里的 '?'/� 本身就是异常（姓名地址不会有），宁可弃权
    if ("?" in text or REPLACEMENT in text) and len(text) <= 10 \
            and not text.isascii():
        return Verdict(UNCERTAIN, 0.45,
                       note="短字段含 ?/� 疑似有字节丢失，但无法可靠还原，不敢判")
    if looks_clean(text):
        return Verdict(CLEAN, 0.95, restored=text)
    # 可疑字符全是罕见汉字（没有拉丁扩展/控制符/丢失占位），
    # 且字段里没有 '?'/� 等丢失痕迹：
    # 若是 UTF-8 被误读产生的乱码，第 1 步严格往返必然已经成功，
    # 走到这里说明更可能是姓名里的生僻字，按原文保留。
    if "?" not in text and REPLACEMENT not in text and \
            all(is_cjk(c) for c in text if is_suspicious_char(c)):
        return Verdict(CLEAN, 0.8, restored=text,
                       note="含生僻汉字，无可逆转换，按原文保留")
    if susp >= 0.25:
        return Verdict(UNCERTAIN, 0.4,
                       note=f"可疑字符占比 {susp:.0%}，但找不到能往返验证的出错路径，不敢判")
    return Verdict(CLEAN, 0.7, restored=text,
                   note="含少量非常用字（可能为生僻字），无可逆转换，按原文保留")
