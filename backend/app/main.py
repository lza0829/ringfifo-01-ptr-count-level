# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import DRILLS, INSTANCES
from .workspace import RingWorkspace
from . import rounds as R

ROOT = Path(
    os.environ.get("环队目录")
    or os.environ.get("RINGFIFO_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SIM_MS_LIMIT = float(os.environ.get("仿真耗时上限毫秒") or 15000)
SYNTH_MS_LIMIT = float(os.environ.get("综合耗时上限毫秒") or 20000)

app = FastAPI(title="环队")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = RingWorkspace(ROOT)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


class RunActionBody(BaseModel):
    轮次: str | None = None
    场景: str | None = None
    顺序: str | None = None
    序号: int | None = None


class RoundRunBody(BaseModel):
    场景: str = "R08_HALF"
    顺序: str = "界面勾齐"
    序号: int | None = None
    轮次: str | None = None


class NegativeBody(BaseModel):
    kind: str = "board_mismatch"  # board_mismatch | latch_red
    场景: str = "R08_HALF"


def _build_gates(
    sim: dict[str, Any] | None,
    synth: dict[str, Any] | None,
    fail_n: int | None = None,
    faults: int | None = None,
) -> dict[str, Any]:
    """五门闩：进程异常 / 仿真对拍 / 锁存告警 / 仿真耗时 / 综合耗时。"""
    sim = sim or {"通过": False, "失败条数": 1, "耗时毫秒": ws.stats.last_sim_ms}
    synth = synth or {"通过": False, "锁存告警": 1, "耗时毫秒": ws.stats.last_synth_ms}
    if fail_n is None:
        fail_n = int(sim.get("失败条数") or 0)
    if faults is None:
        faults = int(ws.stats.process_faults)
    sim_ms = float(sim.get("耗时毫秒") or 0)
    synth_ms = float(synth.get("耗时毫秒") or 0)
    latch = int(synth.get("锁存告警") or 0)
    return {
        "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0, "说明": "仿真/综合不得异常退出"},
        "仿真对拍": {
            "通过": bool(sim.get("通过")) and fail_n == 0,
            "实际": fail_n,
            "上限": 0,
            "说明": "波形节拍与期望水位须一致（每拍占用=水位）",
        },
        "锁存告警": {
            "通过": latch == 0 and bool(synth.get("通过")),
            "实际": latch,
            "上限": 0,
            "说明": "综合不得推断锁存，告警必须清零",
        },
        "仿真耗时": {
            "通过": sim_ms <= SIM_MS_LIMIT,
            "实际毫秒": round(sim_ms, 2),
            "上限毫秒": SIM_MS_LIMIT,
            "说明": "单次仿真耗时不得超过机况条公示上限",
        },
        "综合耗时": {
            "通过": synth_ms <= SYNTH_MS_LIMIT,
            "实际毫秒": round(synth_ms, 2),
            "上限毫秒": SYNTH_MS_LIMIT,
            "说明": "单次综合耗时不得超过机况条公示上限",
        },
    }


def _gates(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    extra = extra or {}
    sim = extra.get("仿真") or ws._last_sim
    synth = extra.get("综合") or ws._last_synth
    if "未过条数" in extra:
        fail_n = int(extra.get("未过条数") or 0)
    else:
        fail_n = int((sim or {}).get("失败条数") or 0)
    faults = int(extra.get("进程异常合计", ws.stats.process_faults))
    return _build_gates(sim, synth, fail_n=fail_n, faults=faults)


def _round_payload(rid: str) -> dict[str, Any]:
    """组装一个勾齐轮的完整同轮快照：牌/波/摘要/综合/门闩/对齐判定。"""
    rec = ws.rounds.get(rid)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"未知轮次：{rid}")
    sim = rec.get("sim")
    synth = rec.get("synth")
    board = ws.round_board_view(rec)
    rows = (sim or {}).get("节拍") or []
    wave_last = rows[-1] if rows else None
    gates = _build_gates(sim, synth)
    reading = {"轮次": rid, "水位": board.get("水位"), "占用": board.get("占用"),
               "深度": board.get("深度"), "满": board.get("满"), "空": board.get("空")}
    alignment = R.assess_alignment(
        rid=rid, scen=rec.get("场景"), board=board, wave_last=wave_last,
        export_reading=reading, sim=sim, synth=synth, gates=gates,
    )
    created = rec.get("创建时间") or time.strftime("%Y-%m-%d %H:%M:%S")
    text = R.render_round_summary(
        rid=rid, order_label=str(rec.get("顺序") or "未指定"), seq=rec.get("序号"),
        scen=rec.get("场景") or "", created=created, board=board, sim=sim,
        synth=synth, gates=gates, alignment=alignment,
    )
    export = {
        "标题": "勾齐轮队况摘要",
        "正文": text,
        "行": [{"内容": ln} for ln in text.splitlines()],
        "整包通过": bool(alignment["四者勾齐"]),
    }
    return {
        "轮次": rid,
        "记录": {k: v for k, v in rec.items() if k not in ("sim", "synth")},
        "牌": board,
        "波迹末行": wave_last,
        "仿真": sim,
        "综合": synth,
        "门槛": gates,
        "对齐": alignment,
        "同轮读数": reading,
        "导出": export,
    }


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "环队"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        "仿真次数": ws.stats.sim_count,
        "综合次数": ws.stats.synth_count,
        "演阵次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "实例数": len(INSTANCES),
        "仿真器就绪": tools["仿真器"],
        "综合器就绪": tools["综合器"],
        "当前轮次": ws.current_round_id,
        "勾齐轮数": len(ws.rounds),
        "仿真耗时上限毫秒": SIM_MS_LIMIT,
        "综合耗时上限毫秒": SYNTH_MS_LIMIT,
        "说明": "环队观测台运行中。队册、水位、波迹、导出摘要与综合哨同一轮次勾齐。",
    }


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/round/scenarios")
def round_scenarios():
    return {
        "场景": [
            {"编号": key, "SID": spec["sid"], "标题": spec["标题"],
             "主档位": spec["主档位"], "收口水位": spec["收口水位"],
             "顺序内容": spec["顺序内容"], "跨档隔离": bool(spec.get("跨档隔离"))}
            for key, spec in R.SCENARIOS.items()
        ]
    }


@app.get("/api/level")
def level(轮次: str | None = None):
    if 轮次:
        rec = ws.rounds.get(轮次)
        if rec is None:
            raise HTTPException(404, f"未知轮次：{轮次}")
        return ws.round_board_view(rec)
    return ws.level_view()


@app.get("/api/wave")
def wave(轮次: str | None = None):
    if 轮次:
        rec = ws.rounds.get(轮次)
        if rec is None:
            raise HTTPException(404, f"未知轮次：{轮次}")
        return ws.round_wave_view(rec)
    return ws.wave_view()


@app.post("/api/sim/run")
def sim_run(body: RunActionBody | None = None):
    body = body or RunActionBody()
    sim = ws.run_sim(
        scenario=body.场景, round_id=body.轮次, order=body.顺序, seq=body.序号,
    )
    gates = _gates({"仿真": sim})
    return {"仿真": sim, "门槛": gates, "轮次": sim.get("轮次") or body.轮次}


@app.post("/api/synth/run")
def synth_run(body: RunActionBody | None = None):
    body = body or RunActionBody()
    synth = ws.run_synth(round_id=body.轮次)
    gates = _gates({"综合": synth})
    return {"综合": synth, "门槛": gates, "轮次": body.轮次}


@app.get("/api/limits")
def limits(轮次: str | None = None):
    if 轮次 and 轮次 in ws.rounds:
        rec = ws.rounds[轮次]
        return {"门槛": _build_gates(rec.get("sim"), rec.get("synth")),
                "工具": ws.tool_status(), "轮次": 轮次}
    return {"门槛": _gates({}), "工具": ws.tool_status()}


@app.get("/api/drills")
def drills():
    return {"演阵": DRILLS}


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    gates = _gates({"未过条数": 0 if row["核对通过"] else 1})
    return {"结果": row, "门槛": gates}


@app.post("/api/drill/run-all")
def drill_all():
    batch = ws.run_all_drills()
    # 整批前确保综合也跑过，五门可同轮看
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates(
        {
            "未过条数": batch["未过条数"],
            "进程异常合计": batch["进程异常合计"],
            "仿真": ws._last_sim,
            "综合": ws._last_synth,
        }
    )
    batch["门槛"] = gates
    batch["整批通过"] = all(g["通过"] for g in gates.values())
    return batch


@app.post("/api/round/run")
def round_run(body: RoundRunBody):
    if body.场景 not in R.SCENARIOS:
        raise HTTPException(400, f"未知勾齐场景：{body.场景}")
    rid = body.轮次 or f"RUI-{time.strftime('%Y%m%d%H%M%S')}-{os.urandom(2).hex()}"
    ws.run_round(rid, body.场景, body.顺序, body.序号)
    return _round_payload(rid)


@app.get("/api/round/snapshot")
def round_snapshot(轮次: str):
    return _round_payload(轮次)


@app.get("/api/round/latest")
def round_latest():
    rid = ws.current_round_id
    if not rid or rid not in ws.rounds:
        return {"轮次": None, "提示": "尚未跑勾齐轮；可 POST /api/round/run 或运行 verify/run_protocol.py"}
    return _round_payload(rid)


@app.post("/api/verify/negative")
def verify_negative(body: NegativeBody):
    """负例留档：用真实仿真/综合产物构造红态，验证四面对拍与门闩判定确实会翻红。

    - board_mismatch：真实场景 R08_HALF 轮末真值水位 3，注入「水位牌停在五写入队旧值 5」，
      波迹/摘要仍为 3 → 牌与波迹不一致红态导出。
    - latch_red：仿真真实通过，但注入 1 条锁存告警的综合结论 → 综合哨锁存门单独翻红。
    """
    if body.场景 not in R.SCENARIOS:
        raise HTTPException(400, f"未知场景：{body.场景}")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    stamp = time.strftime("%Y%m%d_%H%M%S")

    if body.kind == "latch_red":
        rid = f"NEG-LATCH-{stamp}"
        ws.ensure_round(rid, body.场景, "负例·锁存反相", 0)
        sim = ws.run_sim(scenario=body.场景, round_id=rid)
        real_synth = ws.run_synth(round_id=rid)
        bad_synth = {
            "通过": False,
            "锁存告警": 1,
            "耗时毫秒": real_synth.get("耗时毫秒"),
            "说明": "负例注入：仿真绿但综合锁存门仍红（日志/网表检出 1 条 latch）",
        }
        board = ws.round_board_view(ws.rounds[rid])
        gates = _build_gates(sim, bad_synth)
        reading = {"轮次": rid, "水位": board["水位"], "占用": board["占用"],
                   "深度": board["深度"], "满": board["满"], "空": board["空"]}
        alignment = R.assess_alignment(
            rid=rid, scen=body.场景, board=board,
            wave_last=(sim.get("节拍") or [])[-1] if sim.get("节拍") else None,
            export_reading=reading, sim=sim, synth=bad_synth, gates=gates,
        )
        text = R.render_round_summary(
            rid=rid, order_label="负例·仿真绿综合锁存红", seq=0, scen=body.场景,
            created=now, board=board, sim=sim, synth=bad_synth, gates=gates, alignment=alignment,
        )
        return {
            "红态": True, "kind": "latch_red", "轮次": rid, "时间": now,
            "真实综合": real_synth, "注入综合": bad_synth,
            "门槛": gates, "对齐": alignment,
            "红态导出": {"标题": "红态导出·仿真绿但综合锁存仍红", "正文": text,
                         "行": [{"内容": ln} for ln in text.splitlines()]},
        }

    # 默认：牌与波迹不一致
    rid = f"NEG-BOARD-{stamp}"
    ws.ensure_round(rid, body.场景, "负例·牌波打架", 0)
    sim = ws.run_sim(scenario=body.场景, round_id=rid)
    synth = ws.run_synth(round_id=rid)
    rec = ws.rounds[rid]
    truth_board = ws.round_board_view(rec)
    truth_gates = _build_gates(sim, synth)
    truth_reading = {"轮次": rid, "水位": truth_board["水位"], "占用": truth_board["占用"],
                     "深度": truth_board["深度"], "满": truth_board["满"], "空": truth_board["空"]}
    truth_alignment = R.assess_alignment(
        rid=rid, scen=body.场景, board=truth_board,
        wave_last=(sim.get("节拍") or [])[-1] if sim.get("节拍") else None,
        export_reading=truth_reading, sim=sim, synth=synth, gates=truth_gates,
    )
    spec = R.SCENARIOS[body.场景]
    old_values = [n.get("水位") for n in spec["必见"] if "水位" in n and n["水位"] != spec["收口水位"]]
    if spec.get("红态旧值") is not None:
        stale_value = int(spec["红态旧值"])
    elif old_values:
        stale_value = int(max(old_values))  # 取剧本中最近的旧水位（如五写入队的 5）
    elif spec["收口水位"] > 0:
        stale_value = int(spec["收口水位"]) - 1
    else:
        stale_value = int(spec["收口水位"]) + 1
    stale_board = dict(truth_board)
    stale_board.update({
        "水位": stale_value,
        "占用": stale_value,
        "说明": f"红态注入：水位牌末格停在旧值 {stale_value}（五写入队台面值），"
                f"轮末半出回落真值为 {truth_board['水位']}，牌面未随波迹更新。",
        "红态注入": True,
    })
    red_gates = _build_gates(sim, synth)
    red_alignment = R.assess_alignment(
        rid=rid, scen=body.场景, board=stale_board,
        wave_last=(sim.get("节拍") or [])[-1] if sim.get("节拍") else None,
        export_reading=truth_reading, sim=sim, synth=synth, gates=red_gates,
    )
    red_text = R.render_round_summary(
        rid=rid, order_label="负例·牌波不一致", seq=0, scen=body.场景,
        created=now, board=stale_board, sim=sim, synth=synth,
        gates=red_gates, alignment=red_alignment,
    )
    return {
        "红态": True, "kind": "board_mismatch", "轮次": rid, "时间": now,
        "真值牌": truth_board, "红牌": stale_board,
        "波迹末行": (sim.get("节拍") or [])[-1] if sim.get("节拍") else None,
        "真实仿真": sim, "真实综合": synth,
        "门槛": red_gates, "真值对齐": truth_alignment, "对齐": red_alignment,
        "红态导出": {"标题": "红态导出·水位牌与波迹屏末行不一致", "正文": red_text,
                     "行": [{"内容": ln} for ln in red_text.splitlines()]},
    }


@app.get("/api/export/summary")
def export_summary(轮次: str | None = None, 场景: str | None = None,
                    顺序: str | None = None, 序号: int | None = None):
    if 轮次:
        rec = ws.ensure_round(轮次, 场景, 顺序, 序号)
        if rec.get("sim") is None:
            if 场景:
                ws.run_sim(scenario=场景, round_id=轮次, order=顺序, seq=序号)
            else:
                ws.attach_sim(轮次, ws.run_sim())
        if rec.get("synth") is None:
            ws.run_synth(round_id=轮次)
        payload = _round_payload(轮次)
        out = dict(payload["导出"])
        out.update({
            "轮次": 轮次,
            "对齐": payload["对齐"],
            "门槛": payload["门槛"],
            "牌": payload["牌"],
            "波迹末行": payload["波迹末行"],
            "同轮读数": payload["同轮读数"],
        })
        return out

    if ws._last_sim is None:
        ws.run_sim()
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates({})
    sim = ws._last_sim or {}
    synth = ws._last_synth or {}
    lines = [
        "环队 · 队况摘要",
        f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"仿真：{'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')}",
        f"末态水位：{sim.get('末态水位')} · 满：{sim.get('末态满')} · 空：{sim.get('末态空')}",
        f"综合：{'通过' if synth.get('通过') else '未过'} · 锁存告警 {synth.get('锁存告警')}",
        "门闩：",
    ]
    for name, g in gates.items():
        lines.append(f"- {name}：{'过' if g['通过'] else '未过'} · {g['说明']}")
    lines.append("实例：")
    for inst in INSTANCES:
        lines.append(f"- 〔{inst['编号']}〕{inst['队名']} · 深{inst['深度']} · 位宽{inst['位宽']}")
    text = "\n".join(lines)
    return {
        "标题": "队况摘要",
        "正文": text,
        "行": [{"内容": ln} for ln in lines],
        "整包通过": all(g["通过"] for g in gates.values()),
    }
