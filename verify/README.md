# 环队 · 四面对拍协议核验（verify/）

本目录是任务书要求的**强制协议执行与证据留档**：真实启动 iverilog 仿真与 yosys 综合，
通过 HTTP 驱动后端，把「水位牌 / 波迹屏 / 导出摘要 / 综合哨」四面按指定顺序同轮勾齐，
并先产出两类红态导出。驱动自带一份与后端 `app/rounds.py` 独立书写的参考模型
（`checker.py`），形成 **RTL 黄金计数（TB occ）→ 后端 Python 对拍 → 驱动独立对拍**
三向牵制。

## 一键运行

```bash
bash verify/run_protocol.sh
# 或指定后端：
BASE=http://127.0.0.1:13020 bash verify/run_protocol.sh
# 后端已在跑时也可直接：
/home/node/venv/bin/python verify/run_protocol.py --base http://127.0.0.1:13020
```

脚本会等待 `/api/health`；后端未运行时，在本机环境会尝试用
`/home/node/run/start_backend.sh` 拉起。Docker 部署下先 `docker compose up`
（后端 13020、前端 8020），再在宿主机执行驱动即可。

退出码：`0` 表示红态按预期翻红、14 轮全部绿态勾齐、覆盖与计数断言全过；`1/2` 为失败。

## 协议矩阵（每次运行固定）

红态先行（时间戳早于全部绿态产物）：

1. `POST /api/verify/negative {"kind":"board_mismatch"}` —— 真实 `R08_HALF`
   末态真值 3，注入水位牌停在五写入队旧值 **5** → 牌=5 / 波迹末行=3 / 摘要=3，
   对齐判定 `四者勾齐=false`；同一真实产物的真值对齐为绿。
2. `{"kind":"latch_red"}` —— 真实仿真通过（13 拍全对）、真实综合
   `锁存告警=0`，注入 1 条锁存的综合结论 → 仅「锁存清零/门闩全过」翻红。

绿态 14 轮（每轮 rid 带运行批次时间戳，逐轮落盘）：

| 顺序 | 调用次序（严格） | 轮数 | 场景 |
|---|---|---:|---|
| 甲 JIA | `仿真 POST /api/sim/run` → `水位牌 GET /api/level` → `波迹 GET /api/wave` → `导出 GET /api/export/summary` → `综合 POST /api/synth/run` | 7 | R08_HALF、R08_FULL、R16_TEN、R16_FULL、R32_TWENTY、R32_FULL、ISO_SWITCH |
| 乙 YI | `导出 GET /api/export/summary`（带场景自举）→ `仿真 POST` → `综合 POST` → `波迹 GET` | 7 | 同上 |

覆盖口径：

- 两种顺序各 **7 轮**（要求至少各 6）；
- 浅（深8）/中（深16）/深（深32）三档各 **4 轮**（每序两档剧本，要求每档至少 2 轮）；
- 内容含「演阵五写入队」（R08_HALF 见水位 5）、「半出队回落」（收口 3）、
  「中环十写入队」（R16_TEN 见水位 10）、深环二十（R32_TWENTY 见 20）；
- `ISO_SWITCH` 两轮（每序各一）全程不复位切档，断言深20→切浅仍5→切中仍10→切深仍20→
  出4收口16，邻档占用不回跳、不串档。

每轮钉死的断言（`checker.check_bundle`）：

- 每拍：RTL `level` == 驱动独立模型占用 == 后端 `参考占用` == TB 黄金 `occ`（经后端对拍）；
  写 +1 / 读 −1 / 同拍读写守恒按**当前档位拍前占用**逐拍校验（切档边界同样成立）；
- 空标志亮则水位 0；满标志亮则水位等于当前档深度（8/16/32）；
- 水位牌 `水位` == 波迹末行 `水位` == 结构化 `同轮读数.水位` == 导出正文读数 == 剧本收口；
- 必见节点（0/5、0/3、1/10、1/3、1/16、1/8、2/20、2/12、2/32、2/16 等）全部真实出现；
- 仿真 `通过=true` 且不一致数 0；综合 `通过=true` 且锁存告警 0（yosys 日志+网表双查
  `inferred latch`/`$_DLATCH`）；五门闩全过；
- 单次仿真/综合耗时 ≤ `/api/status` 与门闩公示上限（本机启动器注入
  `仿真耗时上限毫秒=15000`、`综合耗时上限毫秒=30000`；compose 同值）；
- 每轮前后 `/api/status` 的 `仿真次数`、`综合次数` 都必须上升；终态 `进程异常=0`；
- 服务端 `对齐.四者勾齐=true` 且七项全 true。

## 产物布局

```
verify/
  checker.py                 # 驱动侧独立参考模型 + 全量断言
  run_protocol.py            # 协议驱动（stdlib only）
  run_protocol.sh            # 入口（工具链/后端兜底）
  PROTOCOL_RESULT.md         # 最近一次运行的人读结果表（驱动自动覆写）
  exports/
    RED_牌波不一致_<时间戳>.txt / .json     # 红态导出原文 + 完整响应
    RED_锁存门反相_<时间戳>.txt / .json
    GREEN_四者同轮勾齐_<时间戳>.txt / .json # 绿态总导出（含14轮摘要全文+矩阵）
    protocol_report.json                   # 最近一次全量报告
  runs/<批次时间戳>/
    protocol_report.json / .partial.json
    RUN_SUMMARY.txt
    red/                      # 两个红例的原始响应与真实快照
    rounds/<rid>/round.json   # 每轮全部 HTTP 交换、计数 delta、驱动对拍明细
    rounds/<rid>/摘要_同轮导出.txt
```

红绿文件名与正文内时间戳来自服务端响应时间，红阶段先执行、绿总导出最后生成，
`protocol_report.json -> timestamp_separable=true` 记录可分性断言。

## 与既有测试的关系

- `tb/tb_ring_rounds.v`：7 场景专用测试台，内含 TB 黄金计数器与 RCHK 自检，
  可单独运行（需先 source `/home/node/env.sh` 或等价工具链环境）：
  ```bash
  iverilog -g2012 -o /tmp/rounds.vvp rtl/ring_fifo.v rtl/ring_fifo_top.v tb/tb_ring_rounds.v
  for s in 1 2 3 4 5 6 7; do vvp /tmp/rounds.vvp +SID=$s | tail -3; done
  ```
- `tb/tb_ring_fifo.v` + `backend/app/catalog.py` 的 A01–A12 演阵保持原口径，
  `POST /api/drill/run-all` 回归 12/12 通过。
- `synth/check_latches.ys` 为仓库自带锁存检查脚本；后端综合走同口径
  （`synth -top ring_fifo_top` + `write_verilog` 后日志/网表双查锁存）。
