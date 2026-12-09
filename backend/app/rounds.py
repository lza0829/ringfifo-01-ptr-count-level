# -*- coding: utf-8 -*-
"""勾齐轮领域模型：档位目录、RROW 解析、独立参考占用模型、里程碑与四面对齐判定。

本模块不依赖 FastAPI，后端接口与 verify/run_protocol.py 各自实现一份同语义
参考模型，形成「RTL 黄金计数器 / 后端校验 / 驱动独立对拍」三向牵制。
"""
from __future__ import annotations

import re
from typing import Any

# 三档环深与标志线（与 rtl/ring_fifo_top.v 的实例参数、backend/app/catalog.py 一致）
TIER_DEPTH: dict[int, int] = {0: 8, 1: 16, 2: 32}
TIER_AF: dict[int, int] = {0: 6, 1: 12, 2: 24}
TIER_AE: dict[int, int] = {0: 2, 1: 3, 2: 4}
TIER_LABEL: dict[int, str] = {
    0: "浅环 R08（深8）",
    1: "中环 R16（深16）",
    2: "深环 R32（深32）",
}

SID_TO_SCEN: dict[int, str] = {
    1: "R08_HALF",
    2: "R08_FULL",
    3: "R16_TEN",
    4: "R16_FULL",
    5: "R32_TWENTY",
    6: "R32_FULL",
    7: "ISO_SWITCH",
}
SCEN_TO_SID: dict[str, int] = {v: k for k, v in SID_TO_SCEN.items()}

# 每个勾齐轮场景的剧本：收口水位（轮末水位牌/波迹末行/摘要必须同值）与必见节点
SCENARIOS: dict[str, dict[str, Any]] = {
    "R08_HALF": {
        "sid": 1,
        "主档位": 0,
        "标题": "浅环·五写入队与半出回落",
        "收口水位": 3,
        "红态旧值": 5,
        "顺序内容": ["空读抑制", "演阵五写入队（水位5）", "半出队两笔回落（水位3）"],
        "必见": [
            {"深度档": 0, "水位": 0, "空": "是"},
            {"深度档": 0, "水位": 5},
            {"深度档": 0, "水位": 3},
        ],
    },
    "R08_FULL": {
        "sid": 2,
        "主档位": 0,
        "标题": "浅环·填满八格与满态守恒",
        "收口水位": 8,
        "顺序内容": ["填到深度8", "满写抑制不涨", "满态同拍读写守恒仍满"],
        "必见": [
            {"深度档": 0, "水位": 8, "满": "是"},
            {"深度档": 0, "水位": 8, "几乎满": "是"},
        ],
    },
    "R16_TEN": {
        "sid": 3,
        "主档位": 1,
        "标题": "中环·十写入队与交错回落",
        "收口水位": 3,
        "顺序内容": ["切中环十写入队（水位10）", "四组写读交错守恒", "七笔出队回落至3"],
        "必见": [
            {"深度档": 1, "水位": 10},
            {"深度档": 1, "水位": 3, "几乎空": "是"},
        ],
    },
    "R16_FULL": {
        "sid": 4,
        "主档位": 1,
        "标题": "中环·填满十六与守恒出队",
        "收口水位": 8,
        "顺序内容": ["填满深度16", "满写抑制与同拍守恒", "出八笔回落水位8"],
        "必见": [
            {"深度档": 1, "水位": 16, "满": "是"},
            {"深度档": 1, "水位": 8},
        ],
    },
    "R32_TWENTY": {
        "sid": 5,
        "主档位": 2,
        "标题": "深环·二十写入队与半出回落",
        "收口水位": 12,
        "顺序内容": ["切深环二十写入队（水位20）", "出八笔回落水位12"],
        "必见": [
            {"深度档": 2, "水位": 20},
            {"深度档": 2, "水位": 12},
        ],
    },
    "R32_FULL": {
        "sid": 6,
        "主档位": 2,
        "标题": "深环·填满三十二与守恒出队",
        "收口水位": 20,
        "顺序内容": ["填满深度32", "满写抑制与同拍守恒", "出十二笔回落水位20"],
        "必见": [
            {"深度档": 2, "水位": 32, "满": "是"},
            {"深度档": 2, "水位": 20},
        ],
    },
    "ISO_SWITCH": {
        "sid": 7,
        "主档位": 2,
        "标题": "邻档禁串·无复位切档占用持久",
        "收口水位": 16,
        "顺序内容": ["浅环积5后切中环写10、深环写20", "切回浅环占用仍5不得回跳", "中10/深20切回均持久"],
        "必见": [
            {"深度档": 0, "水位": 5},
            {"深度档": 1, "水位": 10},
            {"深度档": 2, "水位": 20},
            {"深度档": 2, "水位": 16},
        ],
        "跨档隔离": True,
    },
}

_RROW_RE = re.compile(
    r"RROW\s+b=(\d+)\s+sel=(\d+)\s+rst=(\d+)\s+wr=(\d+)\s+wd=([0-9a-fA-F]+)\s+"
    r"rd=(\d+)\s+rdv=([0-9a-fA-F]+)\s+full=(\d+)\s+empty=(\d+)\s+af=(\d+)\s+ae=(\d+)\s+"
    r"lvl=(\d+)\s+occ=(\d+)"
)
_RCHK_FAIL_RE = re.compile(r"RCHK\s+name=(\S+).*?ok=0")
_PASS_RE = re.compile(r"RROUND_PASS\s+scen=(\S+)\s+rows=(\d+)")
_END_RE = re.compile(r"RROUND end scen=(\S+)\s+fail=(\d+)")


def parse_round_log(log: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """解析勾齐轮仿真日志为中文键节拍表 + 场景级结论。"""
    rows: list[dict[str, Any]] = []
    for m in _RROW_RE.finditer(log):
        rows.append(
            {
                "节拍": int(m.group(1)),
                "深度档": int(m.group(2)),
                "复位": int(m.group(3)),
                "写使能": "是" if m.group(4) == "1" else "否",
                "写数据": m.group(5).upper(),
                "读使能": "是" if m.group(6) == "1" else "否",
                "读数据": m.group(7).upper(),
                "满": "是" if m.group(8) == "1" else "否",
                "空": "是" if m.group(9) == "1" else "否",
                "几乎满": "是" if m.group(10) == "1" else "否",
                "几乎空": "是" if m.group(11) == "1" else "否",
                "水位": int(m.group(12)),
                "TB黄金占用": int(m.group(13)),
                "参考占用": None,
            }
        )
    tb_fails = [m.group(1) for m in _RCHK_FAIL_RE.finditer(log)]
    pm = _PASS_RE.search(log)
    em = _END_RE.search(log)
    meta = {
        "TB通过": bool(pm),
        "TB失败检查": tb_fails,
        "TB末计数失败": int(em.group(2)) if em else (len(tb_fails) if "RROUND" in log else 1),
        "场景名": pm.group(1) if pm else (em.group(1) if em else None),
        "日志含结束标记": bool(em),
    }
    return rows, meta


def reference_check(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """独立 Python 参考模型：只凭激励列与复位列逐拍重算三档占用。"""
    gold = {0: 0, 1: 0, 2: 0}
    mismatches: list[dict[str, Any]] = []
    for r in rows:
        sel = int(r["深度档"])
        rst = int(r.get("复位", 1))
        wr = r["写使能"] == "是"
        rd = r["读使能"] == "是"
        if rst == 0:
            gold = {0: 0, 1: 0, 2: 0}
        else:
            for x in (0, 1, 2):
                we = wr and sel == x
                re_ = rd and sel == x
                do_rd = bool(re_) and gold[x] > 0          # 空态禁读
                do_wr = bool(we) and (gold[x] < TIER_DEPTH[x] or do_rd)  # 满态同拍可读可写
                gold[x] += int(do_wr) - int(do_rd)
        exp = gold[sel]
        r["参考占用"] = exp

        if int(r["水位"]) != exp:
            mismatches.append(
                {"节拍": r["节拍"], "项": "RTL水位≠Python参考占用", "RTL水位": r["水位"], "参考占用": exp}
            )
        tb_occ = r.get("TB黄金占用")
        if tb_occ is not None and int(tb_occ) != exp:
            mismatches.append(
                {"节拍": r["节拍"], "项": "TB黄金占用≠Python参考占用", "TB黄金占用": tb_occ, "参考占用": exp}
            )
        depth = TIER_DEPTH[sel]
        if (r["空"] == "是") != (exp == 0):
            mismatches.append({"节拍": r["节拍"], "项": "空标志轴错误", "水位": exp})
        if (r["满"] == "是") != (exp == depth):
            mismatches.append({"节拍": r["节拍"], "项": f"满标志轴错误(深{depth})", "水位": exp})
        if (r["几乎满"] == "是") != (exp >= TIER_AF[sel]):
            mismatches.append({"节拍": r["节拍"], "项": "几乎满轴错误", "水位": exp})
        if (r["几乎空"] == "是") != (exp <= TIER_AE[sel]):
            mismatches.append({"节拍": r["节拍"], "项": "几乎空轴错误", "水位": exp})

    last_sel = int(rows[-1]["深度档"]) if rows else 0
    return {
        "全部一致": not mismatches,
        "不一致数": len(mismatches),
        "明细": mismatches[:50],
        "末参考占用": gold[last_sel] if rows else None,
        "逐拍守恒": [
            {
                "节拍": r["节拍"],
                "档位": r["深度档"],
                "水位": r["水位"],
                "占用": r["参考占用"],
                "一致": r["水位"] == r["参考占用"],
            }
            for r in rows
        ],
    }


def milestone_check(scen: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """核对剧本要求的关键节点是否在波迹中真实出现。"""
    spec = SCENARIOS.get(scen)
    if not spec:
        return [{"节点": scen, "命中": False, "说明": "未知场景"}]
    out: list[dict[str, Any]] = []
    for node in spec["必见"]:
        hit_row = None
        for r in rows:
            ok = True
            for k, v in node.items():
                if k == "档位":
                    ok = ok and int(r["深度档"]) == int(v)
                else:
                    ok = ok and str(r.get(k)) == str(v)
            if ok:
                hit_row = r
                break
        out.append(
            {
                "节点": "·".join(f"{k}={v}" for k, v in node.items()),
                "命中": hit_row is not None,
                "节拍": hit_row["节拍"] if hit_row else None,
            }
        )
    last = rows[-1] if rows else None
    final_ok = bool(last and int(last["水位"]) == int(spec["收口水位"]))
    out.append(
        {
            "节点": f"收口水位={spec['收口水位']}",
            "命中": final_ok,
            "节拍": last["节拍"] if last else None,
        }
    )
    return out


def isolation_check(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """邻档禁串：深环二十之后切回浅环，浅环占用必须仍是五；中十、深二十同理。"""
    def first_index(pred):
        return next((idx for idx, r in enumerate(rows) if pred(r)), None)

    i_deep20 = first_index(lambda r: r["深度档"] == 2 and r["水位"] == 20)
    i_shallow5_after = i_mid10_after = i_deep20_again = None
    if i_deep20 is not None:
        i_shallow5_after = next(
            (idx for idx, r in enumerate(rows)
             if idx > i_deep20 and r["深度档"] == 0 and r["水位"] == 5), None
        )
    if i_shallow5_after is not None:
        i_mid10_after = next(
            (idx for idx, r in enumerate(rows)
             if idx > i_shallow5_after and r["深度档"] == 1 and r["水位"] == 10), None
        )
    if i_mid10_after is not None:
        i_deep20_again = next(
            (idx for idx, r in enumerate(rows)
             if idx > i_mid10_after and r["深度档"] == 2 and r["水位"] == 20), None
        )
    checks = {
        "深环二十可见": i_deep20 is not None,
        "切回浅环占用仍五不回跳": i_shallow5_after is not None,
        "再切中环占用仍十": i_mid10_after is not None,
        "再切深环占用仍二十": i_deep20_again is not None,
    }
    return {"通过": all(checks.values()), "检查": checks, "下标": {
        "深20": i_deep20, "浅5回": i_shallow5_after, "中10回": i_mid10_after, "深20再": i_deep20_again}}


def assess_alignment(
    *,
    rid: str,
    scen: str | None,
    board: dict[str, Any] | None,
    wave_last: dict[str, Any] | None,
    export_reading: dict[str, Any] | None,
    sim: dict[str, Any] | None,
    synth: dict[str, Any] | None,
    gates: dict[str, Any],
) -> dict[str, Any]:
    """四者同轮勾齐判定：水位牌 / 波迹屏 / 导出摘要 / 综合哨 必须同轮同值且门闩全过。"""
    reasons: list[str] = []
    board_v = board.get("水位") if board else None
    wave_v = wave_last.get("水位") if wave_last else None
    export_v = (export_reading or {}).get("水位")
    sim_v = (sim or {}).get("末态水位")

    same_round = bool(
        board and board.get("轮次") == rid
        and wave_last is not None
        and (export_reading or {}).get("轮次") == rid
    )
    if not same_round:
        reasons.append("存在面未挂同一轮次号")

    board_wave = board_v is not None and board_v == wave_v == sim_v
    if not board_wave:
        reasons.append(f"牌波读数不一致：牌={board_v} 波末行={wave_v} 仿真末态={sim_v}")

    export_same = export_v is not None and export_v == board_v
    if not export_same:
        reasons.append(f"摘要读数反相/旧值：摘要={export_v} 牌={board_v}")

    check = (sim or {}).get("对拍") or {}
    beat_ok = bool(sim and sim.get("通过") and check.get("全部一致"))
    if not beat_ok:
        reasons.append("逐拍占用对拍存在不一致或仿真未过")

    milestones = (sim or {}).get("里程碑") or []
    mile_ok = bool(milestones) and all(m.get("命中") for m in milestones)
    if not mile_ok:
        reasons.append("剧本关键节点未全部命中")

    latch_n = int((synth or {}).get("锁存告警") or 0)
    latch_ok = bool(synth and synth.get("通过") and latch_n == 0)
    if not latch_ok:
        reasons.append(f"综合哨锁存门未清零（告警={latch_n}）")

    gates_ok = bool(gates) and all(bool(g.get("通过")) for g in gates.values())
    if not gates_ok:
        bad = [k for k, g in gates.items() if not g.get("通过")]
        reasons.append(f"机况/门闩未全过：{'、'.join(bad)}")

    items = {
        "轮次同号": same_round,
        "牌波同值": board_wave,
        "摘要同值": export_same,
        "逐拍守恒": beat_ok,
        "节点齐备": mile_ok,
        "锁存清零": latch_ok,
        "门闩全过": gates_ok,
    }
    return {"四者勾齐": all(items.values()), "各项": items, "红态原因": reasons}


def render_round_summary(
    *,
    rid: str,
    order_label: str,
    seq: int | None,
    scen: str,
    created: str,
    board: dict[str, Any],
    sim: dict[str, Any] | None,
    synth: dict[str, Any] | None,
    gates: dict[str, Any],
    alignment: dict[str, Any],
) -> str:
    """渲染单轮导出摘要正文（与 /api/export/summary 同口径）。"""
    spec = SCENARIOS.get(scen, {})
    lines = [
        "环队 · 勾齐轮队况摘要",
        f"轮次：{rid}",
        f"时间：{created}",
        f"顺序：{order_label}　序号：{seq if seq is not None else '-'}",
        f"场景：{scen} {spec.get('标题', '')}",
        f"档位：{TIER_LABEL.get(board.get('深度档'), board.get('档位'))}　深度：{board.get('深度')}",
        "同轮读数（水位牌＝波迹末行占用＝导出摘要）：",
        f"  水位/占用：{board.get('水位')} / {board.get('水位')}　满：{board.get('满')}　空：{board.get('空')}",
        f"  逐拍对拍：{((sim or {}).get('对拍') or {}).get('不一致数', '?')} 处不一致"
        f"（共 {len((sim or {}).get('节拍') or [])} 拍）",
        f"仿真：{'通过' if (sim or {}).get('通过') else '未过'} · 失败 {(sim or {}).get('失败条数')} · "
        f"耗时 {(sim or {}).get('耗时毫秒')} ms",
        f"综合：{'通过' if (synth or {}).get('通过') else '未过'} · 锁存告警 {(synth or {}).get('锁存告警')} · "
        f"耗时 {(synth or {}).get('耗时毫秒')} ms",
        "四面对齐：",
    ]
    name_map = {
        "轮次同号": "轮次同号（四者挂同一轮）",
        "牌波同值": "水位牌＝波迹屏末行占用",
        "摘要同值": "导出摘要读数同向",
        "逐拍守恒": "每拍占用＝水位（写+1/读-1/同拍守恒）",
        "节点齐备": "剧本关键节点全部命中",
        "锁存清零": "综合哨锁存告警清零",
        "门闩全过": "五门闩与机况上限全过",
    }
    for k, ok in alignment["各项"].items():
        lines.append(f"- {name_map.get(k, k)}：{'绿·过' if ok else '红·未过'}")
    lines.append(f"整轮结论：{'四者同轮勾齐（绿态）' if alignment['四者勾齐'] else '存在红面（红态）'}")
    if alignment["红态原因"]:
        for why in alignment["红态原因"]:
            lines.append(f"  红因：{why}")
    lines.append("门闩明细：")
    for name, g in gates.items():
        limit = g.get("上限毫秒")
        limit_txt = f"（上限 {limit} ms）" if limit is not None else (f"（上限 {g.get('上限')}）" if g.get("上限") is not None else "")
        actual = g.get("实际毫秒", g.get("实际"))
        lines.append(f"- {name}：{'过' if g['通过'] else '未过'} · 实际 {actual}{limit_txt} · {g.get('说明', '')}")
    return "\n".join(lines)
