# -*- coding: utf-8 -*-
"""驱动侧独立参考模型与对拍断言。

与后端 app/rounds.py 的参考模型各自独立实现：驱动只信任 HTTP 回来的节拍表，
用本文件的模型重算占用，并校验「每拍占用==水位」与写+1/读-1/同拍守恒。
"""
from __future__ import annotations

from typing import Any

DEPTH = {0: 8, 1: 16, 2: 32}
AF = {0: 6, 1: 12, 2: 24}
AE = {0: 2, 1: 3, 2: 4}

# 驱动侧剧本预期（与 tb/tb_ring_rounds.v、backend/app/rounds.py 对照，但独立书写）
SCEN_EXPECT: dict[str, dict[str, Any]] = {
    "R08_HALF": {"tier": 0, "final": 3, "must_see": [(0, 0), (0, 5), (0, 3)]},
    "R08_FULL": {"tier": 0, "final": 8, "must_see": [(0, 8)]},
    "R16_TEN": {"tier": 1, "final": 3, "must_see": [(1, 10), (1, 3)]},
    "R16_FULL": {"tier": 1, "final": 8, "must_see": [(1, 16), (1, 8)]},
    "R32_TWENTY": {"tier": 2, "final": 12, "must_see": [(2, 20), (2, 12)]},
    "R32_FULL": {"tier": 2, "final": 20, "must_see": [(2, 32), (2, 20)]},
    "ISO_SWITCH": {"tier": 2, "final": 16,
                   "must_see": [(0, 5), (1, 10), (2, 20), (2, 16)], "isolation": True},
}


def reference_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """返回每拍 {节拍,sel,实际水位,模型占用,接受写,接受读,delta,一致}。

    守恒断言按「当前档位模型的拍前占用」计算，因此切档边界（上一行是另一档）
    同样成立；跨档持久由绝对占用相等与 ISO 顺序断言覆盖。
    """
    gold = {0: 0, 1: 0, 2: 0}
    out: list[dict[str, Any]] = []
    for r in rows:
        sel = int(r["深度档"])
        rst = int(r.get("复位", 1))
        wr = r["写使能"] == "是"
        rd = r["读使能"] == "是"
        pre_sel = gold[sel]
        if rst == 0:
            gold = {0: 0, 1: 0, 2: 0}
            do_w = do_r = 0
            delta_ok = True  # 复位拍：所有档清零，不按读写守恒度量
            actual_delta = None
            expect_delta = None
        else:
            do_w = do_r = 0
            for x in (0, 1, 2):
                we = wr and sel == x
                re_ = rd and sel == x
                dord = bool(re_) and gold[x] > 0
                dowr = bool(we) and (gold[x] < DEPTH[x] or dord)
                if x == sel:
                    do_w = int(dowr)
                    do_r = int(dord)
                gold[x] += int(dowr) - int(dord)
            lvl_preview = int(r["水位"])
            actual_delta = lvl_preview - pre_sel
            expect_delta = do_w - do_r
            delta_ok = actual_delta == expect_delta
        exp = gold[sel]
        lvl = int(r["水位"])
        out.append({
            "节拍": r["节拍"], "sel": sel, "水位": lvl, "模型占用": exp,
            "拍前模型占用": pre_sel if rst != 0 else 0,
            "后端参考占用": r.get("参考占用"),
            "接受写": do_w, "接受读": do_r, "实际delta": actual_delta, "期望delta": expect_delta,
            "水位等于占用": lvl == exp,
            "后端三向一致": (r.get("参考占用") is None or int(r["参考占用"]) == exp),
            "delta守恒": delta_ok,
            "空轴对": (r["空"] == "是") == (exp == 0),
            "满轴对": (r["满"] == "是") == (exp == DEPTH[sel]),
        })
    return out


def check_bundle(rid: str, scen: str, snapshot: dict[str, Any],
                 published_limits: dict[str, float]) -> list[str]:
    """对一轮的闭合快照做驱动侧全部钉死校验，返回失败原因列表（空=全过）。"""
    fails: list[str] = []
    exp = SCEN_EXPECT[scen]
    sim = snapshot.get("仿真") or {}
    synth = snapshot.get("综合") or {}
    board = snapshot.get("牌") or {}
    wave_last = snapshot.get("波迹末行") or {}
    reading = snapshot.get("同轮读数") or {}
    gates = snapshot.get("门槛") or {}
    align = snapshot.get("对齐") or {}
    rows = sim.get("节拍") or []

    if snapshot.get("轮次") != rid:
        fails.append(f"快照轮次号不符：{snapshot.get('轮次')} != {rid}")
    if not rows:
        fails.append("仿真节拍为空")
        return fails

    # 1) 每一拍：占用==水位；三向一致；delta 守恒；空/满轴
    checked = reference_rows(rows)
    bad = [c for c in checked if not (c["水位等于占用"] and c["后端三向一致"]
                                      and c["delta守恒"] and c["空轴对"] and c["满轴对"])]
    for c in bad[:10]:
        fails.append(
            f"节拍{c['节拍']} sel={c['sel']} 水位={c['水位']} 模型占用={c['模型占用']} "
            f"后端参考={c['后端参考占用']} delta={c['实际delta']}/{c['期望delta']} "
            f"空轴={c['空轴对']} 满轴={c['满轴对']}"
        )
    if bad:
        fails.append(f"逐拍对拍共 {len(bad)} 拍异常")

    # 2) 边界钉死：空则水位零；满则水位等于当前档深度
    for r in rows:
        sel = int(r["深度档"])
        if r["空"] == "是" and int(r["水位"]) != 0:
            fails.append(f"节拍{r['节拍']} 空标志亮但水位={r['水位']}")
        if r["满"] == "是" and int(r["水位"]) != DEPTH[sel]:
            fails.append(f"节拍{r['节拍']} 满标志亮但水位={r['水位']} != 深度{DEPTH[sel]}")

    # 3) 四者同轮同值
    final_lvl = int(rows[-1]["水位"])
    if board.get("轮次") != rid:
        fails.append("水位牌未挂本轮号")
    if int(board.get("水位", -1)) != final_lvl:
        fails.append(f"水位牌 {board.get('水位')} != 波迹末行 {final_lvl}")
    if int(wave_last.get("水位", -1)) != final_lvl:
        fails.append("波迹末行与末拍不符")
    if int(reading.get("水位", -1)) != final_lvl:
        fails.append(f"导出结构化读数 {reading.get('水位')} != 末行 {final_lvl}")
    if int(board.get("水位", -1)) != int(exp["final"]):
        fails.append(f"场景 {scen} 收口 {board.get('水位')} != 剧本预期 {exp['final']}")

    # 4) 必见节点（五写=5、半出=3、中十=10、深二十=20 等）
    seen = {(int(r["深度档"]), int(r["水位"])) for r in rows}
    for tier, lvl in exp["must_see"]:
        if (tier, lvl) not in seen:
            fails.append(f"必见节点缺失：档{tier} 水位{lvl}")

    # 5) 邻档禁串顺序断言（ISO）
    if exp.get("isolation"):
        seq_pairs = [(int(r["深度档"]), int(r["水位"])) for r in rows]
        def after(anchor, target):
            try:
                i = seq_pairs.index(anchor)
            except ValueError:
                return False
            return any(p == target for p in seq_pairs[i + 1:])
        if not after((2, 20), (0, 5)):
            fails.append("邻档禁串：深20之后切回浅环未见占用仍5")
        if not after((0, 5), (1, 10)):
            fails.append("邻档禁串：浅5之后切中环未见占用仍10")
        if not after((1, 10), (2, 20)):
            fails.append("邻档禁串：中10之后切深环未见占用仍20")

    # 6) 工具结论与锁存清零（注意显式 0 不得被 `or 默认值` 吞掉）
    fail_n = sim.get("失败条数")
    fail_n = int(fail_n) if fail_n is not None else 1
    latch_n = synth.get("锁存告警")
    latch_n = int(latch_n) if latch_n is not None else 1
    if not sim.get("通过") or fail_n != 0:
        fails.append(f"仿真未通过：{sim.get('日志摘要')}")
    if not synth.get("通过") or latch_n != 0:
        fails.append(f"综合哨锁存未清零：{synth.get('说明')}")

    # 7) 门闩全过 + 耗时不超过公示上限（上限取接口公示值）
    for name, g in gates.items():
        if not g.get("通过"):
            fails.append(f"门闩 {name} 未过：{g}")
    sim_lim = float((gates.get("仿真耗时") or {}).get("上限毫秒") or published_limits.get("sim", 15000))
    syn_lim = float((gates.get("综合耗时") or {}).get("上限毫秒") or published_limits.get("synth", 30000))
    sim_ms = float(sim.get("耗时毫秒") or 0)
    syn_ms = float(synth.get("耗时毫秒") or 0)
    if sim_ms > sim_lim:
        fails.append(f"仿真耗时 {sim_ms}ms 超公示上限 {sim_lim}ms")
    if syn_ms > syn_lim:
        fails.append(f"综合耗时 {syn_ms}ms 超公示上限 {syn_lim}ms")

    # 8) 服务端对齐判定必须为绿
    if not align.get("四者勾齐"):
        fails.append(f"服务端对齐判定非绿：{align.get('红态原因')}")
    return fails
