# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表与锁存告警；维护勾齐轮快照。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES
from . import rounds as R


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class RingWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        # 勾齐轮：轮次号 -> 该轮的 sim/synth 槽位与元数据（同轮四面对拍的唯一凭据）
        self.rounds: dict[str, dict[str, Any]] = {}
        self.current_round_id: str | None = None
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")

    def catalog_view(self) -> dict[str, Any]:
        return {"实例": INSTANCES, "说明": "三套环深可供切换演阵与仿真。"}

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    # ------------------------------------------------------------------ 解析
    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        pat = re.compile(
            r"ROW\s+(\d+)\s+sel=(\d+)\s+wr=(\d+)\s+wd=([0-9a-fA-F]+)\s+rd=(\d+)\s+rdv=([0-9a-fA-F]+)\s+"
            r"full=(\d+)\s+empty=(\d+)\s+af=(\d+)\s+ae=(\d+)\s+lvl=(\d+)"
        )
        for m in pat.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "深度档": int(m.group(2)),
                    "写使能": "是" if m.group(3) == "1" else "否",
                    "写数据": m.group(4).upper(),
                    "读使能": "是" if m.group(5) == "1" else "否",
                    "读数据": m.group(6).upper(),
                    "满": "是" if m.group(7) == "1" else "否",
                    "空": "是" if m.group(8) == "1" else "否",
                    "几乎满": "是" if m.group(9) == "1" else "否",
                    "几乎空": "是" if m.group(10) == "1" else "否",
                    "水位": int(m.group(11)),
                }
            )
        return rows

    # ------------------------------------------------------------------ 仿真
    def run_sim(self, scenario: str | None = None, round_id: str | None = None,
                order: str | None = None, seq: int | None = None) -> dict[str, Any]:
        """跑一次仿真。scenario 为空时用原始整包测试台（兼容演阵 A01-A12）；
        指定场景时用 tb_ring_rounds.v 的勾齐轮剧本并做三向逐拍对拍。"""
        if scenario:
            return self._run_scenario_sim(scenario, round_id, order, seq)
        return self._run_legacy_sim()

    def _sim_failure_out(self, t0: float, reason: str, *, missing_tool: bool = False) -> dict[str, Any]:
        self.stats.process_faults += 1
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        out = {
            "通过": False,
            "失败条数": 1,
            "耗时毫秒": round(ms, 2),
            "节拍": [],
            "日志摘要": reason,
            "末态水位": None,
            "末态满": None,
            "末态空": None,
        }
        self._last_sim = out
        self.stats.history.append({"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真", "结果": "未过"})
        return out

    def _run_legacy_sim(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not (self._iverilog and self._vvp):
            return self._sim_failure_out(t0, "未找到仿真器，无法跑波形对拍", missing_tool=True)

        with tempfile.TemporaryDirectory(prefix="ringfifo-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [
                self._iverilog, "-g2012", "-o", str(out_vvp),
                str(self.rtl / "ring_fifo.v"),
                str(self.rtl / "ring_fifo_top.v"),
                str(self.tb / "tb_ring_fifo.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run([self._vvp, str(out_vvp)], capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                return self._sim_failure_out(t0, f"仿真异常: {ex}")

        rows = self._parse_rows(log)
        fail_n = 0
        m = re.search(r"FAIL\s+count=(\d+)", log)
        if m:
            fail_n = int(m.group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        last = rows[-1] if rows else None
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        out = {
            "通过": fail_n == 0 and bool(rows),
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "日志摘要": "仿真通过" if fail_n == 0 else f"仿真未过，失败 {fail_n} 条",
            "末态水位": last["水位"] if last else None,
            "末态满": last["满"] if last else None,
            "末态空": last["空"] if last else None,
        }
        self._last_sim = out
        self.stats.history.append({
            "时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真",
            "耗时毫秒": round(ms, 2), "结果": "通过" if out["通过"] else "未过",
        })
        return out

    def _run_scenario_sim(self, scenario: str, round_id: str | None,
                          order: str | None, seq: int | None) -> dict[str, Any]:
        t0 = time.perf_counter()
        spec = R.SCENARIOS.get(scenario)
        if spec is None:
            return self._sim_failure_out(t0, f"未知勾齐场景 {scenario}")
        sid = int(spec["sid"])
        if not (self._iverilog and self._vvp):
            out = self._sim_failure_out(t0, "未找到仿真器，无法跑勾齐轮对拍")
            if round_id:
                self.attach_sim(round_id, out, scenario, order, seq)
            return out

        with tempfile.TemporaryDirectory(prefix="ringfifo-round-") as td:
            out_vvp = Path(td) / "round.vvp"
            cmd_c = [
                self._iverilog, "-g2012", "-o", str(out_vvp),
                str(self.rtl / "ring_fifo.v"),
                str(self.rtl / "ring_fifo_top.v"),
                str(self.tb / "tb_ring_rounds.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run(
                    [self._vvp, str(out_vvp), f"+SID={sid}"],
                    capture_output=True, text=True, timeout=120,
                )
                log = (r.stdout or "") + (r.stderr or "")
                if r.returncode != 0:
                    raise RuntimeError(f"vvp 退出码 {r.returncode}: {log[-800:]}")
            except Exception as ex:  # noqa: BLE001
                out = self._sim_failure_out(t0, f"勾齐轮仿真异常: {ex}")
                out["场景"] = scenario
                if round_id:
                    self.attach_sim(round_id, out, scenario, order, seq)
                return out

        rows, meta = R.parse_round_log(log)
        check = R.reference_check(rows)
        miles = R.milestone_check(scenario, rows)
        iso = R.isolation_check(rows) if scenario == "ISO_SWITCH" else None

        tb_ok = bool(meta["TB通过"]) and int(meta["TB末计数失败"]) == 0 and not meta["TB失败检查"]
        mile_ok = bool(miles) and all(x["命中"] for x in miles)
        iso_ok = iso["通过"] if iso is not None else True
        defect_n = (
            int(check["不一致数"])
            + (0 if tb_ok else max(1, int(meta["TB末计数失败"]), len(meta["TB失败检查"])))
            + sum(1 for x in miles if not x["命中"])
            + (0 if iso_ok else 1)
        )
        last = rows[-1] if rows else None
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        ok = defect_n == 0 and bool(rows)
        out = {
            "通过": ok,
            "失败条数": defect_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "日志摘要": (
                f"勾齐轮 {scenario} 通过：{len(rows)} 拍三向对拍全一致"
                if ok else f"勾齐轮 {scenario} 未过：缺陷 {defect_n} 处"
            ),
            "末态水位": last["水位"] if last else None,
            "末态满": last["满"] if last else None,
            "末态空": last["空"] if last else None,
            "场景": scenario,
            "轮次": round_id,
            "TB结论": meta,
            "对拍": check,
            "里程碑": miles,
            "隔离核对": iso,
            "原始日志尾部": "\n".join(log.splitlines()[-6:]),
        }
        self._last_sim = out
        self.stats.history.append({
            "时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": f"仿真/{scenario}",
            "耗时毫秒": round(ms, 2), "结果": "通过" if ok else "未过",
        })
        if round_id:
            self.attach_sim(round_id, out, scenario, order, seq)
        return out

    # ------------------------------------------------------------------ 综合
    def run_synth(self, round_id: str | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {
                "通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2),
                "说明": "未找到综合器，无法检查锁存",
            }
            self._last_synth = out
            if round_id:
                self.attach_synth(round_id, out)
            return out

        with tempfile.TemporaryDirectory(prefix="ringfifo-synth-") as td:
            netlist = Path(td) / "ringfifo_synth_out.v"
            # 与 synth/check_latches.ys 同口径：综合后导出网表，日志与网表双重查锁存
            script = f"""
read_verilog {self.rtl / 'ring_fifo.v'} {self.rtl / 'ring_fifo_top.v'}
hierarchy -check -top ring_fifo_top
proc; opt
synth -top ring_fifo_top
stat
write_verilog -noattr {netlist}
"""
            try:
                r = subprocess.run(
                    [self._yosys, "-Q", "-p", script],
                    capture_output=True, text=True, timeout=180, cwd=str(self.root),
                )
                log = (r.stdout or "") + (r.stderr or "")
                net_text = netlist.read_text(errors="replace") if netlist.exists() else ""
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_synth_ms = ms
                self.stats.synth_count += 1
                out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": f"综合异常: {ex}"}
                self._last_synth = out
                if round_id:
                    self.attach_synth(round_id, out)
                return out

        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        latch_hits += len(re.findall(r"\$_DLATCH", net_text))
        latch_hits += len(re.findall(r"(?i)\bdlatche?\b", net_text))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警，锁存门清零" if ok else f"综合未过或出现锁存告警 {latch_hits}",
            "yosys返回码": r.returncode,
            "网表导出": bool(net_text),
        }
        self._last_synth = out
        self.stats.history.append({
            "时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "综合",
            "耗时毫秒": round(ms, 2), "结果": "通过" if ok else "未过",
        })
        if round_id:
            self.attach_synth(round_id, out)
        return out

    # ------------------------------------------------------------------ 轮次
    def ensure_round(self, rid: str, scenario: str | None = None,
                     order: str | None = None, seq: int | None = None) -> dict[str, Any]:
        rec = self.rounds.get(rid)
        if rec is None:
            rec = {
                "轮次id": rid,
                "顺序": order or "未指定",
                "序号": seq,
                "场景": scenario,
                "创建时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "sim": None,
                "synth": None,
            }
            self.rounds[rid] = rec
        if scenario:
            rec["场景"] = scenario
        if order:
            rec["顺序"] = order
        if seq is not None:
            rec["序号"] = seq
        self.current_round_id = rid
        return rec

    def attach_sim(self, rid: str, sim: dict[str, Any], scenario: str | None = None,
                   order: str | None = None, seq: int | None = None) -> dict[str, Any]:
        rec = self.ensure_round(rid, scenario or sim.get("场景"), order, seq)
        rec["sim"] = sim
        return rec

    def attach_synth(self, rid: str, synth: dict[str, Any]) -> dict[str, Any]:
        rec = self.ensure_round(rid)
        rec["synth"] = synth
        return rec

    def round_board_view(self, rec: dict[str, Any]) -> dict[str, Any]:
        """水位牌：只取本轮 sim 的波迹末行作为权威读数，并附逐拍对拍结论。"""
        sim = rec.get("sim") or {}
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else None
        scen = rec.get("场景") or sim.get("场景")
        spec = R.SCENARIOS.get(scen or "", {})
        tier = last["深度档"] if last else spec.get("主档位")
        depth = R.TIER_DEPTH.get(int(tier)) if tier is not None else None
        check = sim.get("对拍") or {}
        occ = last.get("参考占用") if last and last.get("参考占用") is not None else (
            last["水位"] if last else None
        )
        return {
            "轮次": rec["轮次id"],
            "场景": scen,
            "场景名": spec.get("标题"),
            "顺序": rec.get("顺序"),
            "序号": rec.get("序号"),
            "时间": rec.get("创建时间"),
            "深度档": tier,
            "档位": tier,
            "深度": depth,
            "水位": last["水位"] if last else None,
            "占用": occ,
            "满": last["满"] if last else None,
            "空": last["空"] if last else None,
            "几乎满": last["几乎满"] if last else None,
            "几乎空": last["几乎空"] if last else None,
            "牌波逐拍一致": bool(check.get("全部一致")),
            "对拍不一致数": check.get("不一致数", 0),
            "对拍拍数": len(rows),
            "仿真通过": sim.get("通过"),
            "说明": f"本轮 {scen} 波迹末行权威读数；每拍占用已与水位三向对拍。",
        }

    def round_wave_view(self, rec: dict[str, Any]) -> dict[str, Any]:
        sim = rec.get("sim") or {}
        return {
            "轮次": rec["轮次id"],
            "场景": rec.get("场景") or sim.get("场景"),
            "节拍": sim.get("节拍") or [],
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
            "对拍": sim.get("对拍"),
            "里程碑": sim.get("里程碑"),
            "隔离核对": sim.get("隔离核对"),
        }

    def run_round(self, rid: str, scenario: str, order: str = "界面",
                  seq: int | None = None) -> dict[str, Any]:
        """界面「执行勾齐轮」一键编排：先仿真后综合，槽位挂同一轮次号。"""
        self.ensure_round(rid, scenario, order, seq)
        self.run_sim(scenario=scenario, round_id=rid, order=order, seq=seq)
        self.run_synth(round_id=rid)
        return self.rounds[rid]

    # ------------------------------------------------------------------ 旧视图
    def level_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        return {
            "水位": sim.get("末态水位"),
            "满": sim.get("末态满"),
            "空": sim.get("末态空"),
            "说明": "取最近一次仿真末态；未跑过则先自动仿真。",
            "仿真通过": sim.get("通过"),
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        return {"节拍": sim.get("节拍") or [], "摘要": sim.get("日志摘要"), "通过": sim.get("通过")}

    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知演阵 {code}")
        sim = self.run_sim()
        self.stats.drill_count += 1
        ok = False
        detail = ""
        last_rows = sim.get("节拍") or []
        if code == "A08":
            ok = bool(sim.get("通过"))
            detail = sim.get("日志摘要") or ""
        elif code == "A01":
            ok = any(r["空"] == "是" and r["水位"] == 0 and r["深度档"] == 0 for r in last_rows)
            detail = "空读段可见" if ok else "未见空水位零"
        elif code == "A05":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "浅环满态可见" if ok else "未见满态"
        elif code == "A06":
            saw_full = False
            ok = False
            for r in last_rows:
                if r["深度档"] == 0 and r["满"] == "是":
                    saw_full = True
                if saw_full and r["深度档"] == 0 and r["水位"] == 0 and r["空"] == "是":
                    ok = True
                    break
            detail = "复位清零可见" if ok else "复位后未清零"
        elif code == "A07":
            ok = any(r["深度档"] == 1 and r["水位"] == 10 for r in last_rows)
            detail = "中环十写入队可见" if ok else "未见中环水位十"
        elif code == "A03":
            ok = any(r["深度档"] == 0 and r["水位"] == 5 for r in last_rows)
            detail = "五写入队可见" if ok else "未见水位五"
        elif code == "A04":
            ok = any(r["深度档"] == 0 and r["水位"] == 3 for r in last_rows)
            detail = "半出队回落可见" if ok else "未见水位三"
        elif code == "A02":
            ok = False
            for i, r in enumerate(last_rows):
                if r["满"] == "是" and r["深度档"] == 0:
                    for r2 in last_rows[i + 1 : i + 4]:
                        if r2["水位"] == r["水位"]:
                            ok = True
                            break
                if ok:
                    break
            detail = "满写抑制可见" if ok else "未见满写抑制"
        elif code == "A09":
            ok = any(r["深度档"] == 2 and r["水位"] == 20 for r in last_rows)
            detail = "深环二十写入队可见" if ok else "未见深环水位二十"
        elif code == "A10":
            ok = any(r["深度档"] == 2 and r["水位"] == 12 for r in last_rows)
            detail = "深环半出回落可见" if ok else "未见深环水位十二"
        elif code == "A11":
            ok = any(r["满"] == "是" and r["几乎满"] == "是" and r["深度档"] == 0 for r in last_rows)
            detail = "几乎满线可见" if ok else "未见几乎满"
        elif code == "A12":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in last_rows)
            detail = "同拍读写后满态仍可见" if ok else "未见满态守恒"
        else:
            ok = bool(sim.get("通过"))
            detail = "整包仿真口径"
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": ok and sim.get("失败条数", 1) == 0 if code != "A08" else ok,
            "说明": detail,
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        rows = [self.run_drill(d["编号"]) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
        }
