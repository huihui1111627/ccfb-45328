# -*- coding: utf-8 -*-
"""测试数据生成器：真实感的中文姓名/地址/备注，按多种出错路径腐蚀，并记录答案。

产出：
  test_table.csv     —— 模拟一张客户表的导出（id,name,address,phone,remark）
  ground_truth.json  —— 每个字段的答案：原始文本、出错路径、是否无损、丢失位置
"""
from __future__ import annotations

import csv
import json
import random
from typing import List, Optional, Tuple

from .paths import REPLACEMENT, Step, corrupt_path, corrupt_step, path_family

# ---------------- 语料 ----------------
SURNAMES = list("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭"
                "曾肖田董潘袁蔡蒋余于杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖"
                "贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严"
                "覃武戴莫孔向汤")
GIVEN = ["伟", "芳", "娜", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳",
         "杰", "娟", "涛", "明", "超", "秀兰", "霞", "平", "刚", "桂英", "华",
         "玉萍", "红", "娥", "玲", "芬", "燕", "彬", "鹏", "浩宇", "欣怡", "子轩",
         "雨桐", "梓涵", "一诺", "思远", "建国", "志强", "春梅", "秋月", "晓东",
         "文博", "雅静", "梦琪", "天佑", "沐宸", "若曦", "嘉懿", "煜城", "鹤轩"]
# 生僻/次常用姓名用字（GBK 是否收录在运行时过滤）
RARE_CHARS = list("龘靐齉爨䲜燚朤䨻喆堃祎昶昱翀彧珩琬琰燊頔妧婠愔旻晗暔㵘叕茻"
                  "犇猋赑骉羴麤毳掱劦惢譶舙瞐馫灥靐飝")
RARE_EXT_B = ["𠮷", "𪚥", "𡔭"]  # 扩展B区，GBK 收不进去，只能出现在 UTF-8 链路
EMOJI = ["😀", "😂", "🤣", "😊", "🎉", "🚀", "❤️", "👍", "🌟", "🔥", "💯", "🙏",
         "😭", "🥰", "📦", "☎️"]

PROVINCES = ["北京市", "上海市", "广东省深圳市", "广东省广州市", "浙江省杭州市",
             "江苏省南京市", "四川省成都市", "湖北省武汉市", "陕西省西安市",
             "山东省青岛市", "福建省厦门市", "湖南省长沙市"]
DISTRICTS = ["朝阳区", "海淀区", "浦东新区", "南山区", "福田区", "西湖区",
             "鼓楼区", "武侯区", "江汉区", "雁塔区", "市南区", "思明区", "岳麓区"]
ROADS = ["建国路", "人民大道", "中山路", "解放路", "科技园南路", "滨江大道",
         "长安街", "张杨路", "深南大道", "文一西路", "中山东一路", "五一广场路"]
REMARK_TPL = [
    "客户要求{month}月{day}日下午{hour}点前送达{emoji}，联系电话{phone}",
    "老客户了，价格可以商量（{discount}折），发票抬头要开公司全称",
    "地址不详，第一次配送失败{emoji}，已重新预约{month}月{day}日",
    "备注：{name}先生/女士代收，放前台即可{emoji}",
    "上次的货有问题，这次务必检查包装！电话{phone}",
    "ＶＩＰ客户，优先处理；微信号{wx}，工作时间勿扰",
    "地址已变更，新地址见备注{emoji}，旧地址作废",
    "客户说\"下周再联系\"，暂未跟进",  # 含真实问号场景见下
    "这批货急不急？客户没说明白，先按普通件走",
]

FULLWIDTH_DIGITS = str.maketrans("0123456789", "０１２３４５６７８９")


def _gbk_ok(s: str) -> bool:
    try:
        s.encode("gbk")
        return True
    except UnicodeEncodeError:
        return False


def _gen_name(rng: random.Random, allow_rare: bool, allow_ext: bool) -> str:
    name = rng.choice(SURNAMES) + rng.choice(GIVEN)
    if allow_rare and rng.random() < 0.25:
        pool = [c for c in RARE_CHARS if _gbk_ok(c)] if not allow_ext else RARE_CHARS
        pos = rng.randrange(len(name) + 1)
        name = name[:pos] + rng.choice(pool) + name[pos:]
    if allow_ext and rng.random() < 0.05:
        name += rng.choice(RARE_EXT_B)
    return name


def _gen_address(rng: random.Random) -> str:
    addr = (rng.choice(PROVINCES) + rng.choice(DISTRICTS) + rng.choice(ROADS)
            + str(rng.randint(1, 2000)) + "号")
    if rng.random() < 0.4:
        addr += rng.choice(["幸福小区", "阳光花园", "万达广场", "创新大厦", "和谐家园"])
        addr += str(rng.randint(1, 30)) + "栋" + str(rng.randint(101, 2504)) + "室"
    if rng.random() < 0.2:   # 全角数字混排
        addr = addr.translate(FULLWIDTH_DIGITS)
    return addr


def _gen_remark(rng: random.Random, allow_emoji: bool) -> str:
    tpl = rng.choice(REMARK_TPL)
    emoji = rng.choice(EMOJI) if allow_emoji else ""
    txt = tpl.format(month=rng.randint(1, 12), day=rng.randint(1, 28),
                     hour=rng.randint(1, 6), emoji=emoji,
                     phone="1%d%09d" % (rng.choice([3, 5, 7, 8, 9]), rng.randint(0, 10**9 - 1)),
                     discount=rng.choice(["九五", "九", "八五"]),
                     name=rng.choice(SURNAMES), wx="wx_%06d" % rng.randint(0, 999999))
    if rng.random() < 0.15:
        txt += rng.choice(["（加急）", "【已确认】", "ＣＯＤ到付", "……再议"])
    return txt


# ---------------- 出错路径 ----------------
S_GBK_AS_LATIN1 = (Step("latin-1", "gbk"),)
S_GBK_AS_CP1252 = (Step("cp1252", "gbk"),)
S_UTF8_AS_GBK = (Step("gbk", "utf-8"),)
S_UTF8_AS_LATIN1 = (Step("latin-1", "utf-8"),)
S_UTF8_AS_GBK2 = (Step("gbk", "utf-8"), Step("gbk", "utf-8"))
S_GBK_L1_THEN_UTF8_GBK = (Step("latin-1", "gbk"), Step("gbk", "utf-8"))


def _try_corrupt(text: str, steps, rng, lossy: bool, qmark: bool):
    """按路径腐蚀；lossy=True 时解码错误用替换符。失败（无法严格转换）返回 None。"""
    try:
        if lossy:
            m = corrupt_path(text, steps, errors="replace")
            if REPLACEMENT not in m:
                return None                      # 没产生丢失，不符合"有损"设定
            if qmark:
                m = m.replace(REPLACEMENT, "?")
        else:
            m = corrupt_path(text, steps)        # 严格；失败抛异常
    except (UnicodeEncodeError, UnicodeDecodeError):
        return None
    if m == text or not m:
        return None
    return m


def _recoverable(corrupted: str, steps) -> Tuple[str, List[int]]:
    """理想还原结果（丢失处为 �）及丢失位置。"""
    rec = corrupted
    for s in reversed(steps):
        rec = rec.encode(s.wrong, errors="replace").decode(s.right, errors="replace")
    lost = [i for i, c in enumerate(rec) if c == REPLACEMENT]
    return rec, lost


def _corrupt_field(text: str, rng: random.Random):
    """随机挑一条路径腐蚀一个字段。返回 (corrupted, truth_dict)。"""
    r = rng.random()
    if r < 0.34:
        return text, {"status": "clean", "path": "", "recoverable": text,
                      "lost_positions": []}

    # 候选路径：(steps, 需要GBK原文, lossy, 权重)
    choices = [
        (S_GBK_AS_LATIN1, True, False, 0.13),
        (S_GBK_AS_CP1252, True, False, 0.08),
        (S_UTF8_AS_GBK, False, False, 0.14),
        (S_UTF8_AS_LATIN1, False, False, 0.08),
        (S_UTF8_AS_GBK2, False, False, 0.06),
        (S_GBK_L1_THEN_UTF8_GBK, True, False, 0.05),
        (S_GBK_AS_CP1252, True, True, 0.05),
        (S_UTF8_AS_GBK, False, True, 0.04),
        ((Step("latin-1", "gbk"),), "storage", True, 0.03),  # 存库时 emoji 被 GBK 吃掉
    ]
    total = sum(w for *_, w in choices)
    for _ in range(60):
        pick = rng.random() * total
        acc = 0.0
        for steps, need_gbk, lossy, w in choices:
            acc += w
            if pick <= acc:
                break
        if need_gbk is True and not _gbk_ok(text):
            continue
        if need_gbk == "storage":
            # 原文必须含 GBK 放不下的字符（emoji），存库时被替换成 '?'
            if all(_gbk_ok(c) for c in text):
                continue
            corrupted = text.encode("gbk", errors="replace").decode("latin-1")
            if corrupted == text:
                continue
            rec, lost = _recoverable(corrupted, steps)
            return corrupted, {"status": "lossy", "path": path_family(steps),
                               "recoverable": rec, "lost_positions": lost}
        m = _try_corrupt(text, steps, rng, lossy, qmark=rng.random() < 0.5)
        if m is None:
            continue
        if lossy:
            rec, lost = _recoverable(m, steps)
            if not lost:
                continue
            return m, {"status": "lossy", "path": path_family(steps),
                       "recoverable": rec, "lost_positions": lost}
        return m, {"status": "corrupted", "path": path_family(steps),
                   "recoverable": text, "lost_positions": []}
    # 实在腐蚀不动（比如纯 ASCII），按好的处理
    return text, {"status": "clean", "path": "", "recoverable": text,
                  "lost_positions": []}


def _corrupt_mixed(text: str, rng: random.Random):
    """字段内半好半坏：一段正常 + 一段乱码拼接。"""
    inner = rng.choice([_gen_name(rng, False, False), "已迁户", "原地址作废"])
    for steps in (S_GBK_AS_LATIN1, S_GBK_AS_CP1252, S_UTF8_AS_GBK):
        m = _try_corrupt(inner, steps, rng, lossy=False, qmark=False)
        if m is None:
            continue
        # 乱码段必须带可疑字符，否则任何方法都发现不了
        from .scorer import suspicion
        if suspicion(m) < 0.3:
            continue
        pos = rng.random()
        if pos < 0.4:
            full_corrupt, full_clean = text + "（" + m + "）", text + "（" + inner + "）"
        elif pos < 0.8:
            full_corrupt, full_clean = m + " " + text, inner + " " + text
        else:
            full_corrupt, full_clean = text + m, text + inner
        return full_corrupt, {"status": "mixed", "path": path_family(steps),
                              "recoverable": full_clean, "lost_positions": []}
    return text, {"status": "clean", "path": "", "recoverable": text,
                  "lost_positions": []}


def generate(n_rows: int, seed: int = 20261201):
    rng = random.Random(seed)
    rows = []
    truth = []
    for i in range(n_rows):
        allow_emoji_row = rng.random() < 0.3
        name = _gen_name(rng, allow_rare=True, allow_ext=rng.random() < 0.5)
        addr = _gen_address(rng)
        remark = _gen_remark(rng, allow_emoji=allow_emoji_row)
        phone = "1%d%09d" % (rng.choice([3, 5, 7, 8, 9]), rng.randint(0, 10**9 - 1))

        row = {"id": "C%06d" % (i + 1), "phone": phone}
        for col, val in (("name", name), ("address", addr), ("remark", remark)):
            if rng.random() < 0.04:
                corrupted, t = _corrupt_mixed(val, rng)
            else:
                corrupted, t = _corrupt_field(val, rng)
            row[col] = corrupted
            t.update({"row": i, "column": col, "original": val,
                      "corrupted": corrupted})
            truth.append(t)
        rows.append(row)
    return rows, truth


def write_dataset(out_csv: str, out_truth: str, n_rows: int, seed: int = 20261201):
    rows, truth = generate(n_rows, seed)
    cols = ["id", "name", "address", "phone", "remark"]
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with open(out_truth, "w", encoding="utf-8") as f:
        json.dump(truth, f, ensure_ascii=False, indent=1)
    return rows, truth
