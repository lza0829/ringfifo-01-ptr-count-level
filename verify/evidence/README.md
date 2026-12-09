# verify/evidence 原始证据

本目录存放不经过 HTTP 层的原始工具运行留档，与 `../exports/`（协议驱动产物）、
`../runs/<批次>/`（逐轮 HTTP 交换）互相印证。

## tb_scenarios/

专用勾齐轮测试台 `tb/tb_ring_rounds.v` 七场景的直接 iverilog/vvp 原始日志
（2026-12-09 10:40 本地工具链运行，命令见 `../README.md`）：

| 文件 | SID | 场景 | RROW 拍数 | 结论 |
|---|---:|---|---:|---|
| `tb_SID1_R08_HALF.log` | 1 | 浅环·五写入队（水位5）+半出回落（收口3） | 13 | RROUND_PASS fail=0 |
| `tb_SID2_R08_FULL.log` | 2 | 浅环填满8/满写抑制/同拍守恒（收口8） | 14 | RROUND_PASS fail=0 |
| `tb_SID3_R16_TEN.log` | 3 | 中环十写入队+交错守恒+回落3 | 29 | RROUND_PASS fail=0 |
| `tb_SID4_R16_FULL.log` | 4 | 中环填满16/抑制/守恒/出8收口8 | 30 | RROUND_PASS fail=0 |
| `tb_SID5_R32_TWENTY.log` | 5 | 深环二十写入+出8收口12 | 32 | RROUND_PASS fail=0 |
| `tb_SID6_R32_FULL.log` | 6 | 深环填满32/抑制/守恒/出12收口20 | 50 | RROUND_PASS fail=0 |
| `tb_SID7_ISO_SWITCH.log` | 7 | 无复位切档邻档禁串（浅5/中10/深20持久，收口16） | 52 | RROUND_PASS fail=0 |

每行 `RROW ... lvl=<RTL level> occ=<TB黄金计数>` 即一拍的 RTL 与 TB 独立模型对拍；
`RCHK ... ok=0` 若出现即为失败（七份日志均无）。

## drill_runall_regression.json

协议修复后对运行中后端调用 `POST /api/drill/run-all` 的完整响应：A01–A12
十二个演阵全部 `核对通过=true`、`未过条数=0`、`进程异常合计=0`，五门闩全过
（2026-12-09 11:0x，后端进程为最终代码）。

## synth_check_latches_fresh.log.txt

用仓库自带 `synth/check_latches.ys`（yosys 0.23，git sha1 7ce5011c24b）对 `rtl/ring_fifo.v` +
`rtl/ring_fifo_top.v` 的独立综合与锁存检查日志（2026-12-09 11:24 协议收尾补跑留档，命令：
`source /home/node/env.sh && cd /workspace/synth && yosys -Q -s check_latches.ys`，返回码 0，
`End of script`）；后端每轮综合走同口径脚本（`backend/app/workspace.py::run_synth` 的
`synth -top ring_fifo_top` 全流程）并对日志/网表双查 `inferred latch` / `$_DLATCH` / `dlatche?`。

日志末尾附有「证据追加：锁存关键字扫描」与「结论备注 A–G」两段：扫描计数全部为 0；
最终 stat 单元只有 `$_DFFE_PN0P_` 边沿触发器与组合门/MUX，无任何锁存单元；写出网表无 latch 字样、
每个时序位均为 `always @(posedge clk, negedge rst_n)` 边沿进程。日志 OPT_DFF 段出现的
`$procdff$NNNN ($dlatch)` 是优化 pass 对 PROC 阶段生成的 `$adff` 单元做使能变换的内部中间标记
（同批单元最终全部落为 `$_DFFE_PN0P_`），不是锁存推断告警；全日志唯一 Warning 是
`Replacing memory \mem with list of registers`（存储阵列展开为寄存器，预期行为）。

## frontend_http_smoke.log.txt

2026-12-09 11:39 对已构建前端（`frontend/dist`，资产 `index-D06-PZuq.js` /
`index-DDrK0O63.css`）经 `verify/serve_frontend.py`（127.0.0.1:8021，把 `/api/` 反代到
13020 后端）的 HTTP 冒烟留档：`/`、hashed JS/CSS 均 200 且 MIME 正确；`/api/health` 与
`/api/round/latest` 经代理 200，latest 轮次为 `YI-07-ISO_SWITCH-20261209_111947` 且
`对齐.四者勾齐=true`（7 项）；任意 SPA 路由回退与 `/index.html` 字节一致。复现：
`/home/node/venv/bin/python /workspace/verify/serve_frontend.py --port 8021` 后访问
`http://127.0.0.1:8021/`。
