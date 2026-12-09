#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""环队「四者同轮勾齐」强制协议驱动（纯标准库）。

执行内容（对应任务书的协议量与顺序要求）：
  0. 红态先行：/api/verify/negative 的牌波不一致 + 锁存门反相两例，
     落盘带时间戳的红态导出（早于一切绿态产物）。
  1. 14 个完整过门轮：
     - 甲序 JIA（7 轮）：仿真 → 水位牌 → 波迹 → 导出 → 综合（严格按此 HTTP 顺序）
     - 乙序 YI（7 轮）：导出 → 仿真 → 综合 → 波迹（严格按此 HTTP 顺序）
     每序含浅 R08_HALF/R08_FULL、中 R16_TEN/R16_FULL、深 R32_TWENTY/R32_FULL，
     外加 ISO_SWITCH 邻档禁串轮；浅中深每档全协议各 4 轮。
  2. 每轮前后取 /api/status，断言仿真/综合次数都上升；
     闭合取 /api/round/snapshot，用 verify/checker.py 的独立参考模型逐拍对拍，
     并校验牌/波末行/结构化摘要/导出正文同轮同值、五门闩全过、耗时不超公示上限。
  3. 产物：
     exports/RED_牌波不一致_<ts>.{txt,json}、exports/RED_锁存门反相_<ts>.{txt,json}
     exports/GREEN_四者同轮勾齐_<ts>.{txt,json}
     exports/protocol_report.json（最新全量报告）
     runs/<runstamp>/ 下逐轮 JSON + 逐轮摘要 txt + 红态原始响应副本。
  任何断言失败则退出码 1。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checker  # noqa: E402

RUN_TS = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
RUN_EPOCH = time.time()

ORDER_JIA = "甲·仿真→水位牌→波迹→导出→综合"
ORDER_YI = "乙·导出→仿真→综合→波迹"

# 每序 7 轮：六档剧本（浅中深各两档）+ 邻档禁串
ROSTER = [
    ("JIA", ORDER_JIA, "R08_HALF", 1),
    ("JIA", ORDER_JIA, "R08_FULL", 2),
    ("JIA", ORDER_JIA, "R16_TEN", 3),
    ("JIA", ORDER_JIA, "R16_FULL", 4),
    ("JIA", ORDER_JIA, "R32_TWENTY", 5),
    ("JIA", ORDER_JIA, "R32_FULL", 6),
    ("JIA", ORDER_JIA, "ISO_SWITCH", 7),
    ("YI", ORDER_YI, "R08_HALF", 1),
    ("YI", ORDER_YI, "R08_FULL", 2),
    ("YI", ORDER_YI, "R16_TEN", 3),
    ("YI", ORDER_YI, "R16_FULL", 4),
    ("YI", ORDER_YI, "R32_TWENTY", 5),
    ("YI", ORDER_YI, "R32_FULL", 6),
    ("YI", ORDER_YI, "ISO_SWITCH", 7),
]

TIER_NAME = {0: "浅环R08", 1: "中环R16", 2: "深环R32"}


def tier_label_for(scen: str) -> str:
    return "跨三档" if scen == "ISO_SWITCH" else TIER_NAME[checker.SCEN_EXPECT[scen]["tier"]]


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def ts_compact(s: str) -> str:
    """'2026-12-09 11:05:21' -> '20261209_110521'。"""
    return s.replace("-", "").replace(":", "").replace(" ", "_")


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, query: dict | None = None,
             body: dict | None = None, timeout: int = 240):
        url = self.base + path
        if query:
            url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                http = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"detail": raw[-500:]}
            return e.code, payload, round((time.perf_counter() - t0) * 1000, 1)
        payload = json.loads(raw) if raw else {}
        return http, payload, round((time.perf_counter() - t0) * 1000, 1)

    def get(self, path: str, query: dict | None = None):
        return self.call("GET", path, query=query)

    def status(self) -> dict:
        _, payload, _ = self.get("/api/status")
        return payload

    def post(self, path: str, body: dict | None = None):
        return self.call("POST", path, body=body)

    def wait_health(self, deadline_s: float = 60.0) -> dict:
        end = time.time() + deadline_s
        last = None
        while time.time() < end:
            try:
                http, payload, _ = self.get("/api/health")
                if http == 200 and payload.get("状态") == "正常":
                    return payload
            except Exception as e:  # noqa: BLE001
                last = str(e)
            time.sleep(1)
        raise RuntimeError(f"后端在 {deadline_s}s 内未就绪：{last}")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def surface_checks(rid: str, scen: str, sim_resp: dict, level_resp: dict,
                   wave_resp: dict, export_resp: dict) -> list[str]:
    """序内即时对拍：每个面的读数都必须等于本轮仿真末拍。"""
    fails: list[str] = []
    sim = sim_resp.get("仿真") or {}
    rows = sim.get("节拍") or []
    if not rows:
        return [f"{rid} 仿真响应无节拍"]
    expect = int(rows[-1]["水位"])
    if int((level_resp or {}).get("水位", -1)) != expect:
        fails.append(f"水位牌读数 {level_resp.get('水位')} != 仿真末拍 {expect}")
    wrows = (wave_resp or {}).get("节拍") or []
    if not wrows or int(wrows[-1].get("水位", -1)) != expect:
        fails.append(f"波迹末行 {(wrows[-1] if wrows else {}).get('水位')} != 仿真末拍 {expect}")
    reading = (export_resp or {}).get("同轮读数") or {}
    if int(reading.get("水位", -1)) != expect:
        fails.append(f"导出同轮读数 {reading.get('水位')} != 仿真末拍 {expect}")
    if (export_resp or {}).get("轮次") != rid:
        fails.append("导出响应未挂本轮号")
    return fails


def run_red_phase(api: Api, exports_dir: Path, run_dir: Path) -> dict:
    """红态先行：生成并落盘两类红态导出，全部红态断言必须成立。"""
    red_dir = run_dir / "red"
    red_dir.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []
    result: dict = {"开始": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    # ---- 红例一：牌与波迹不一致（真实 R08_HALF，牌注入旧值 5）----
    t0 = time.time()
    http_b, rb, wall_b = api.post("/api/verify/negative",
                                  {"kind": "board_mismatch", "场景": "R08_HALF"})
    result["board_http"] = http_b
    result["board_wall_ms"] = wall_b
    rb_ts = ts_compact(rb.get("时间", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    board_txt = rb.get("红态导出", {}).get("正文", "")
    board_path_txt = exports_dir / f"RED_牌波不一致_{rb_ts}.txt"
    board_path_json = exports_dir / f"RED_牌波不一致_{rb_ts}.json"
    write_text(board_path_txt, board_txt)
    write_json(board_path_json, rb)
    write_json(red_dir / "red_board.json", rb)
    write_text(red_dir / "red_board_导出正文.txt", board_txt)

    board_asserts = {
        "HTTP200": http_b == 200,
        "红态标记": rb.get("红态") is True,
        "红对齐判红": rb.get("对齐", {}).get("四者勾齐") is False,
        "红牌停在旧值5": int((rb.get("红牌") or {}).get("水位", -1)) == 5,
        "真值牌为3": int((rb.get("真值牌") or {}).get("水位", -1)) == 3,
        "波迹末行为3": int((rb.get("波迹末行") or {}).get("水位", -1)) == 3,
        "红因含牌波不一致": any("牌波读数不一致" in x for x in rb.get("对齐", {}).get("红态原因", [])),
        "真值对齐仍绿": (rb.get("真值对齐") or {}).get("四者勾齐") is True,
        "导出正文为红态结论": "整轮结论：存在红面（红态）" in board_txt,
        "导出正文含旧值5": "水位/占用：5 / 5" in board_txt,
    }
    checks.append({"红例": "board_mismatch", "断言": board_asserts,
                   "全部成立": all(board_asserts.values())})
    result["board"] = {"rid": rb.get("轮次"), "时间": rb.get("时间"), "时间戳": rb_ts,
                       "txt": str(board_path_txt), "json": str(board_path_json),
                       "断言": board_asserts, "红因": rb.get("对齐", {}).get("红态原因")}
    log(f"红例一 牌波不一致：rid={rb.get('轮次')} 红牌={ (rb.get('红牌') or {}).get('水位') } "
        f"真值={ (rb.get('真值牌') or {}).get('水位') } 断言全过={all(board_asserts.values())}")

    # ---- 红例二：仿真绿但综合锁存门单独红 ----
    http_l, rl, wall_l = api.post("/api/verify/negative",
                                  {"kind": "latch_red", "场景": "R08_HALF"})
    result["latch_http"] = http_l
    result["latch_wall_ms"] = wall_l
    rl_ts = ts_compact(rl.get("时间", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    latch_txt = rl.get("红态导出", {}).get("正文", "")
    latch_path_txt = exports_dir / f"RED_锁存门反相_{rl_ts}.txt"
    latch_path_json = exports_dir / f"RED_锁存门反相_{rl_ts}.json"
    write_text(latch_path_txt, latch_txt)
    write_json(latch_path_json, rl)
    write_json(red_dir / "red_latch.json", rl)
    write_text(red_dir / "red_latch_导出正文.txt", latch_txt)

    # 该负例轮在服务端挂的是真实干净产物：取快照证明真综合锁存为 0、整轮本应绿
    snap_http, snap_l, _ = api.get("/api/round/snapshot", {"轮次": rl.get("轮次")})
    write_json(red_dir / "red_latch_real_snapshot.json", snap_l)
    real_synth = rl.get("真实综合") or {}
    real_latch = real_synth.get("锁存告警")
    real_latch_n = int(real_latch) if real_latch is not None else 1
    latch_asserts = {
        "HTTP200": http_l == 200,
        "红态标记": rl.get("红态") is True,
        "红对齐判红": rl.get("对齐", {}).get("四者勾齐") is False,
        "锁存项翻红": (rl.get("对齐", {}).get("各项") or {}).get("锁存清零") is False,
        "锁存门翻红": (rl.get("门槛", {}).get("锁存告警") or {}).get("通过") is False,
        "真实仿真通过": bool((snap_l.get("仿真") or {}).get("通过")),
        "真实综合零锁存": bool(real_synth.get("通过")) and real_latch_n == 0,
        "真实轮快照为绿": (snap_l.get("对齐") or {}).get("四者勾齐") is True,
        "红因含锁存": any("锁存" in x for x in rl.get("对齐", {}).get("红态原因", [])),
        "导出正文为红态结论": "整轮结论：存在红面（红态）" in latch_txt,
    }
    checks.append({"红例": "latch_red", "断言": latch_asserts,
                   "全部成立": all(latch_asserts.values())})
    result["latch"] = {"rid": rl.get("轮次"), "时间": rl.get("时间"), "时间戳": rl_ts,
                       "txt": str(latch_path_txt), "json": str(latch_path_json),
                       "断言": latch_asserts, "红因": rl.get("对齐", {}).get("红态原因")}
    result["结束"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    result["checks"] = checks
    result["全部红态断言成立"] = all(c["全部成立"] for c in checks)
    log(f"红例二 锁存反相：rid={rl.get('轮次')} 真实锁存={real_synth.get('锁存告警')} "
        f"注入=1 断言全过={all(latch_asserts.values())}")
    return result


def run_one_round(api: Api, code: str, order_label: str, scen: str, seq: int,
                  runstamp: str, rounds_dir: Path, limits: dict) -> dict:
    rid = f"{code}-{seq:02d}-{scen}-{runstamp}"
    started = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t_wall0 = time.time()
    record: dict = {
        "轮次": rid, "顺序码": code, "顺序": order_label, "场景": scen, "序号": seq,
        "开始": started, "调用序列": [], "序内面对拍失败": [], "驱动对拍失败": [],
    }
    st_before = api.status()
    record["status_before"] = {k: st_before.get(k) for k in
                               ("仿真次数", "综合次数", "演阵次数", "进程异常")}
    responses: dict = {}

    def step(name: str, method: str, path: str, query=None, body=None):
        http, payload, wall = api.call(method, path, query=query, body=body)
        record["调用序列"].append({"步骤": name, "方法": method, "路径": path,
                                   "query": query or {}, "http": http, "墙钟毫秒": wall})
        responses[name] = payload
        if http != 200:
            record["驱动对拍失败"].append(f"{name} HTTP {http}: {str(payload)[:300]}")
        return payload

    try:
        if code == "JIA":
            # 严格顺序：仿真 → 水位牌 → 波迹 → 导出 → 综合
            sim_resp = step("1_仿真_POST_/api/sim/run", "POST", "/api/sim/run",
                            body={"轮次": rid, "场景": scen, "顺序": order_label, "序号": seq})
            level_resp = step("2_水位牌_GET_/api/level", "GET", "/api/level", {"轮次": rid})
            wave_resp = step("3_波迹屏_GET_/api/wave", "GET", "/api/wave", {"轮次": rid})
            export_resp = step("4_导出摘要_GET_/api/export/summary", "GET",
                               "/api/export/summary", {"轮次": rid})
            synth_resp = step("5_综合哨_POST_/api/synth/run", "POST", "/api/synth/run",
                              body={"轮次": rid, "场景": scen, "顺序": order_label, "序号": seq})
            record["序内面对拍失败"].extend(
                surface_checks(rid, scen, sim_resp, level_resp, wave_resp, export_resp))
            # 闭合复读：牌/导出/快照
            level_close = step("6_闭合_水位牌复读", "GET", "/api/level", {"轮次": rid})
            export_close = step("7_闭合_导出复读", "GET", "/api/export/summary", {"轮次": rid})
            snap = step("8_闭合_同轮快照", "GET", "/api/round/snapshot", {"轮次": rid})
            record["闭合牌"] = level_close
            record["闭合导出"] = export_close
        else:
            # 严格顺序：导出 → 仿真 → 综合 → 波迹
            export_first = step("1_导出摘要_GET_/api/export/summary(带场景自举)", "GET",
                                "/api/export/summary",
                                {"轮次": rid, "场景": scen, "顺序": order_label, "序号": seq})
            sim_resp = step("2_仿真_POST_/api/sim/run", "POST", "/api/sim/run",
                            body={"轮次": rid, "场景": scen, "顺序": order_label, "序号": seq})
            synth_resp = step("3_综合哨_POST_/api/synth/run", "POST", "/api/synth/run",
                              body={"轮次": rid, "场景": scen, "顺序": order_label, "序号": seq})
            wave_resp = step("4_波迹屏_GET_/api/wave", "GET", "/api/wave", {"轮次": rid})
            level_close = step("5_闭合_水位牌_GET_/api/level", "GET", "/api/level", {"轮次": rid})
            export_close = step("6_闭合_导出复读", "GET", "/api/export/summary", {"轮次": rid})
            snap = step("7_闭合_同轮快照", "GET", "/api/round/snapshot", {"轮次": rid})
            # 序内对拍：首导出（自举产物）含同轮读数/牌/波迹末行/对齐；
            # 后续仿真/波迹/闭合牌再按末拍值互相对拍。
            ef_reading = export_first.get("同轮读数") or {}
            ef_wave = export_first.get("波迹末行") or {}
            ef_board = export_first.get("牌") or {}
            if int(ef_reading.get("水位", -1)) != int(ef_wave.get("水位", -2)) or \
               int(ef_board.get("水位", -1)) != int(ef_wave.get("水位", -2)):
                record["序内面对拍失败"].append(
                    f"首导出内部三面不同值：牌={ef_board.get('水位')} 波末={ef_wave.get('水位')} 读={ef_reading.get('水位')}")
            if (export_first.get("对齐") or {}).get("四者勾齐") is not True:
                record["序内面对拍失败"].append(
                    f"首导出自举后对齐非绿：{(export_first.get('对齐') or {}).get('红态原因')}")
            rows = (sim_resp.get("仿真") or {}).get("节拍") or []
            if rows:
                expect = int(rows[-1]["水位"])
                wrows = (wave_resp or {}).get("节拍") or []
                if not wrows or int(wrows[-1].get("水位", -1)) != expect:
                    record["序内面对拍失败"].append("乙序波迹末行与仿真末拍不符")
                if int((level_close or {}).get("水位", -1)) != expect:
                    record["序内面对拍失败"].append("乙序闭合水位牌与仿真末拍不符")
                if int((export_close or {}).get("同轮读数", {}).get("水位", -1)) != expect:
                    record["序内面对拍失败"].append("乙序闭合导出读数与仿真末拍不符")
    except Exception as e:  # noqa: BLE001
        record["驱动对拍失败"].append(f"轮次执行异常: {type(e).__name__}: {e}")
        snap = {}

    st_after = api.status()
    record["status_after"] = {k: st_after.get(k) for k in
                              ("仿真次数", "综合次数", "演阵次数", "进程异常")}
    record["count_delta"] = {
        "仿真": int(record["status_after"]["仿真次数"] or 0) - int(record["status_before"]["仿真次数"] or 0),
        "综合": int(record["status_after"]["综合次数"] or 0) - int(record["status_before"]["综合次数"] or 0),
    }
    if record["count_delta"]["仿真"] < 1:
        record["驱动对拍失败"].append(
            f"轮末机况仿真次数未上升：{record['status_before']['仿真次数']}->{record['status_after']['仿真次数']}")
    if record["count_delta"]["综合"] < 1:
        record["驱动对拍失败"].append(
            f"轮末机况综合次数未上升：{record['status_before']['综合次数']}->{record['status_after']['综合次数']}")
    if int(st_after.get("进程异常") or 0) != int(record["status_before"].get("进程异常") or 0):
        # 进程异常只应单调累积；本轮不得新增
        record["驱动对拍失败"].append("本轮出现进程异常计数增加")

    # 闭合快照驱动侧独立对拍（核心钉死）
    if snap:
        record["snapshot"] = snap
        checker_limits = {"sim": limits["sim_ms"], "synth": limits["synth_ms"]}
        record["驱动对拍失败"].extend(
            checker.check_bundle(rid, scen, snap, checker_limits))
        sim = snap.get("仿真") or {}
        synth = snap.get("综合") or {}
        record["读数"] = {
            "末拍水位": (sim.get("节拍") or [{}])[-1].get("水位"),
            "牌水位": (snap.get("牌") or {}).get("水位"),
            "波迹末行水位": (snap.get("波迹末行") or {}).get("水位"),
            "导出读数": (snap.get("同轮读数") or {}).get("水位"),
            "拍数": len(sim.get("节拍") or []),
            "仿真毫秒": sim.get("耗时毫秒"),
            "综合毫秒": synth.get("耗时毫秒"),
            "仿真不一致数": ((sim.get("对拍") or {}).get("不一致数")),
            "服务端勾齐": (snap.get("对齐") or {}).get("四者勾齐"),
        }
        # 驱动侧逐拍模型摘要（独立第二实现）
        try:
            checked = checker.reference_rows(sim.get("节拍") or [])
            record["驱动逐拍"] = {
                "拍数": len(checked),
                "异常拍数": sum(0 if (c["水位等于占用"] and c["后端三向一致"]
                                      and c["delta守恒"] and c["空轴对"] and c["满轴对"]) else 1
                               for c in checked),
                "守恒违例": [{"节拍": c["节拍"], "delta": c["实际delta"], "期望": c["期望delta"]}
                            for c in checked if not c["delta守恒"]][:10],
            }
        except Exception as e:  # noqa: BLE001
            record["驱动对拍失败"].append(f"驱动参考模型执行异常: {e}")

    record["结束"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    record["墙钟毫秒"] = round((time.time() - t_wall0) * 1000, 1)
    record["通过"] = not record["驱动对拍失败"] and not record["序内面对拍失败"]

    # 逐轮落盘（完整交换 + 闭合导出正文）
    rdir = rounds_dir / rid
    rdir.mkdir(parents=True, exist_ok=True)
    write_json(rdir / "round.json", record)
    if snap:
        write_text(rdir / "摘要_同轮导出.txt", (snap.get("导出") or {}).get("正文", ""))
    return record


def build_green_bundle(report: dict, exports_dir: Path) -> tuple[Path, Path, str]:
    green_ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    lines: list[str] = []
    push = lines.append
    push("=" * 78)
    push("环队 · 四者同轮勾齐 绿态总导出（协议驱动自动留档）")
    push("=" * 78)
    push(f"运行批次：{report['run_id']}")
    push(f"生成时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}（文件时间戳 {green_ts}）")
    push(f"后端地址：{report['base']}")
    push(f"公示上限：仿真 {report['limits']['sim_ms']} ms / 综合 {report['limits']['synth_ms']} ms")
    red = report["red"]
    push("")
    push("一、红态证据（时间戳严格早于本绿态总导出）")
    push(f"  红例一 牌波不一致：{red['board']['时间']}  rid={red['board']['rid']}")
    push(f"    红态导出：{red['board']['txt']}")
    push(f"    红牌水位=5（旧值） vs 真值牌/波迹/摘要=3；红对齐四者勾齐=False")
    push(f"  红例二 锁存门反相：{red['latch']['时间']}  rid={red['latch']['rid']}")
    push(f"    红态导出：{red['latch']['txt']}")
    push(f"    真实仿真通过且真实综合锁存=0；注入 1 条锁存后锁存门/对齐翻红")
    push(f"  红绿时间戳可分：{report['timestamp_separable']}")
    push("")
    push("二、协议轮次覆盖矩阵（14 轮 = 甲序 7 + 乙序 7）")
    push(f"{'轮次号':<34}{'序':<4}{'场景':<14}{'档':<8}{'末水位':>6}{'拍数':>6}"
         f"{'仿真ms':>10}{'综合ms':>10}{'ΔSim':>6}{'ΔSyn':>6}  结论")
    for r in report["rounds"]:
        rd = r.get("读数") or {}
        push(f"{r['轮次']:<34}{r['顺序码']:<4}{r['场景']:<14}{tier_label_for(r['场景']):<8}"
             f"{str(rd.get('末拍水位')):>6}{str(rd.get('拍数')):>6}"
             f"{str(rd.get('仿真毫秒')):>10}{str(rd.get('综合毫秒')):>10}"
             f"{r['count_delta']['仿真']:>6}{r['count_delta']['综合']:>6}  "
             f"{'绿·勾齐' if r['通过'] else '红·失败'}")
    push("")
    cov = report["coverage"]
    push("三、覆盖核对")
    push(f"  甲序轮数 {cov['JIA轮数']}（要求≥6）：{'达标' if cov['JIA轮数']>=6 else '不达标'}")
    push(f"  乙序轮数 {cov['YI轮数']}（要求≥6）：{'达标' if cov['YI轮数']>=6 else '不达标'}")
    core = cov.get("core_tier_rounds", cov["tier_rounds"])
    for t in (0, 1, 2):
        push(f"  {TIER_NAME[t]} 核心剧本完整过门 {core[t]} 轮（两序各2档，要求≥2）："
             f"{'达标' if core[t]>=2 else '不达标'}")
    push(f"  另有邻档禁串 ISO_SWITCH {cov['ISO轮数']} 轮（每序1轮，全程跨浅/中/深三档）；"
         f"按主档深环计的全口径分档为 {cov['tier_rounds'][0]}/{cov['tier_rounds'][1]}/{cov['tier_rounds'][2]}")
    push(f"  14 轮全部四者同轮勾齐且驱动独立对拍零异常：{report['all_green']}")
    push(f"  每轮机况仿真/综合次数均上升：{cov['count_rise_all']}")
    push(f"  终态进程异常计数：{report['final_status'].get('进程异常')}")
    push("")
    push("四、各轮同轮导出摘要全文（水位牌＝波迹末行占用＝导出摘要＝综合哨同轮）")
    for r in report["rounds"]:
        snap = r.get("snapshot") or {}
        push("")
        push("-" * 78)
        push(f"轮次 {r['轮次']}｜{r['顺序']}｜{r['场景']}｜驱动结论："
             f"{'绿' if r['通过'] else '红'}")
        if r["驱动对拍失败"] or r["序内面对拍失败"]:
            for f in r["驱动对拍失败"] + r["序内面对拍失败"]:
                push(f"  !! {f}")
        push("-" * 78)
        push((snap.get("导出") or {}).get("正文", "(无导出正文)"))
    text = "\n".join(lines) + "\n"
    txt_path = exports_dir / f"GREEN_四者同轮勾齐_{green_ts}.txt"
    json_path = exports_dir / f"GREEN_四者同轮勾齐_{green_ts}.json"
    write_text(txt_path, text)
    write_json(json_path, report)
    return txt_path, json_path, green_ts


def write_result_md(report: dict, path: Path) -> None:
    cov = report["coverage"]
    L = []
    L.append("# 环队协议核验结果（自动生成）\n")
    L.append(f"- 运行批次：`{report['run_id']}`")
    L.append(f"- 后端：`{report['base']}`")
    L.append(f"- 红态先行：牌波不一致 {report['red']['board']['时间']} / "
             f"锁存反相 {report['red']['latch']['时间']}")
    g = report.get("green_artifact") or {}
    L.append(f"- 绿态总导出：`{g.get('txt', '')}`")
    L.append(f"- 红绿时间戳可分：**{report['timestamp_separable']}**")
    L.append(f"- 总判定：**{'全部通过（14/14 绿态勾齐，红态按预期翻红并留档）' if report['passed'] else '存在失败，见 protocol_report.json'}**\n")
    L.append("## 覆盖矩阵\n")
    L.append("| 轮次 | 序 | 场景 | 档 | 末水位 | 拍数 | 仿真ms | 综合ms | Δ仿/Δ综 | 结论 |")
    L.append("|---|---|---|---|--:|--:|--:|--:|--:|---|")
    for r in report["rounds"]:
        rd = r.get("读数") or {}
        L.append(f"| {r['轮次']} | {r['顺序码']} | {r['场景']} | {tier_label_for(r['场景'])} | "
                 f"{rd.get('末拍水位')} | {rd.get('拍数')} | {rd.get('仿真毫秒')} | "
                 f"{rd.get('综合毫秒')} | {r['count_delta']['仿真']}/{r['count_delta']['综合']} | "
                 f"{'绿' if r['通过'] else '红'} |")
    L.append("")
    core = cov.get("core_tier_rounds", cov["tier_rounds"])
    L.append(f"甲序 {cov['JIA轮数']} 轮、乙序 {cov['YI轮数']} 轮（各≥6）；"
             f"12 个核心轮分档浅/中/深各 {core[0]}/{core[1]}/{core[2]}（每档≥2）；"
             f"另 ISO 邻档禁串 {cov['ISO轮数']} 轮（跨三档；全口径分档 "
             f"{cov['tier_rounds'][0]}/{cov['tier_rounds'][1]}/{cov['tier_rounds'][2]}）。"
             f"次数全上升：{cov['count_rise_all']}；"
             f"终态进程异常：{report['final_status'].get('进程异常')}。\n")
    L.append("## 红态留档\n")
    L.append(f"- `{report['red']['board']['txt']}`（红牌=5 vs 真值3）")
    L.append(f"- `{report['red']['latch']['txt']}`（真实综合 0 锁存，注入 1 条后翻红）\n")
    write_text(path, "\n".join(L))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:13020")
    ap.add_argument("--out", default=str(HERE / "exports"))
    ap.add_argument("--run-root", default=str(HERE / "runs"))
    ap.add_argument("--wait", type=float, default=60.0)
    args = ap.parse_args()

    exports_dir = Path(args.out)
    run_dir = Path(args.run_root) / RUN_TS
    rounds_dir = run_dir / "rounds"
    exports_dir.mkdir(parents=True, exist_ok=True)
    rounds_dir.mkdir(parents=True, exist_ok=True)

    api = Api(args.base)
    log(f"等待后端就绪：{args.base}")
    api.wait_health(args.wait)
    st0 = api.status()
    limits = {"sim_ms": float(st0.get("仿真耗时上限毫秒") or 15000),
              "synth_ms": float(st0.get("综合耗时上限毫秒") or 30000)}
    log(f"后端就绪。公示上限：仿真 {limits['sim_ms']}ms / 综合 {limits['synth_ms']}ms；"
        f"当前计数 仿={st0.get('仿真次数')} 综={st0.get('综合次数')}")

    report: dict = {
        "run_id": RUN_TS, "base": args.base,
        "开始": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "limits": limits, "status_start": st0,
    }

    # ---- 红态阶段（必须先于绿态）----
    log("=== 阶段 0：红态负例留档（牌波不一致 / 锁存反相）===")
    red = run_red_phase(api, exports_dir, run_dir)
    report["red"] = red
    red_board_ts = red["board"]["时间戳"]
    red_latch_ts = red["latch"]["时间戳"]
    red_end_epoch = time.time()

    # ---- 绿态协议轮 ----
    log("=== 阶段 1：14 个同轮勾齐轮（甲序 7 + 乙序 7）===")
    green_start_epoch = time.time()
    rounds = []
    for i, (code, order_label, scen, seq) in enumerate(ROSTER, 1):
        log(f"--- [{i}/14] {code} {scen} 序{seq} ---")
        rec = run_one_round(api, code, order_label, scen, seq, RUN_TS, rounds_dir, limits)
        rounds.append(rec)
        rd = rec.get("读数") or {}
        log(f"    rid={rec['轮次']} 末水位={rd.get('末拍水位')} 拍={rd.get('拍数')} "
            f"sim={rd.get('仿真毫秒')}ms synth={rd.get('综合毫秒')}ms "
            f"Δ计数=({rec['count_delta']['仿真']},{rec['count_delta']['综合']}) "
            f"驱动异常={len(rec['驱动对拍失败']) + len(rec['序内面对拍失败'])} "
            f"结论={'绿' if rec['通过'] else '红'}")
        for f in rec["驱动对拍失败"] + rec["序内面对拍失败"]:
            log(f"    !! {f}")
        # 增量落盘总报告，防长运行丢失
        report["rounds"] = rounds
        write_json(run_dir / "protocol_report.partial.json", report)

    st_end = api.status()
    report["结束"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report["final_status"] = st_end
    report["rounds"] = rounds

    # ---- 覆盖统计 ----
    tier_rounds = {0: 0, 1: 0, 2: 0}          # 全口径（ISO 按主档深环计入）
    core_tier_rounds = {0: 0, 1: 0, 2: 0}     # 12 个核心剧本轮（每序浅中深各两档）
    jia = yi = iso = 0
    count_rise_all = True
    for r in rounds:
        t = checker.SCEN_EXPECT[r["场景"]]["tier"]
        tier_rounds[t] += 1
        if r["场景"] != "ISO_SWITCH":
            core_tier_rounds[t] += 1
        if r["顺序码"] == "JIA":
            jia += 1
        else:
            yi += 1
        if r["场景"] == "ISO_SWITCH":
            iso += 1
        if r["count_delta"]["仿真"] < 1 or r["count_delta"]["综合"] < 1:
            count_rise_all = False
    report["coverage"] = {
        "JIA轮数": jia, "YI轮数": yi, "ISO轮数": iso,
        "tier_rounds": tier_rounds, "core_tier_rounds": core_tier_rounds,
        "count_rise_all": count_rise_all,
    }
    report["all_green"] = all(r["通过"] for r in rounds)
    green_ts_now = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    separable = (green_ts_now > red_board_ts and green_ts_now > red_latch_ts
                 and green_start_epoch >= red_end_epoch)
    report["timestamp_separable"] = separable
    report["red_all_passed"] = bool(red.get("全部红态断言成立"))
    report["passed"] = (
        report["red_all_passed"] and report["all_green"]
        and jia >= 6 and yi >= 6
        and all(core_tier_rounds[t] >= 2 for t in (0, 1, 2))
        and count_rise_all and separable and int(st_end.get("进程异常") or 0) == 0
    )

    txt_path, json_path, green_ts = build_green_bundle(report, exports_dir)
    report["green_artifact"] = {"txt": str(txt_path), "json": str(json_path), "时间戳": green_ts}
    write_json(exports_dir / "protocol_report.json", report)
    write_json(run_dir / "protocol_report.json", report)
    write_result_md(report, HERE / "PROTOCOL_RESULT.md")
    # 控制台/日志旁留一份运行摘要
    write_text(run_dir / "RUN_SUMMARY.txt",
               "\n".join([
                   f"run_id={RUN_TS}",
                   f"passed={report['passed']}",
                   f"red_all_passed={report['red_all_passed']}",
                   f"all_green={report['all_green']}",
                   f"coverage={report['coverage']}",
                   f"timestamp_separable={separable}",
                   f"green_txt={txt_path}",
                   f"report={exports_dir / 'protocol_report.json'}",
               ]) + "\n")

    log("=" * 70)
    log(f"总判定 passed={report['passed']}")
    log(f"红态断言全过={report['red_all_passed']}；14 轮全绿={report['all_green']}；"
        f"时间戳可分={separable}")
    log(f"绿态总导出：{txt_path}")
    log(f"全量报告：{exports_dir / 'protocol_report.json'}")
    log(f"运行目录：{run_dir}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print(f"协议驱动致命错误：{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)
