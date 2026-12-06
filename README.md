# 水文水资源监测系统

水文工程师、测站值守员和数据分析师共同管理水文测站的流量水位监测，记录水质采样数据和洪水预警，核验报汛数据后编制水资源公报。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 测站登记 | `station_register` | 测站档案 | 测站编号、测站名称、所在流域 |
| 水位监测 | `water_level` | 水位数据 | 关联测站、水位值、警戒水位 |
| 流量监测 | `flow_rate` | 流量数据 | 关联测站、流量值、流速 |
| 雨量监测 | `rainfall_monitor` | 雨量数据 | 关联测站、时段雨量、日雨量 |
| 水质监测 | `water_quality` | 水质数据 | 采样断面、采样深度、水温 |
| 泥沙测验 | `sediment_test` | 泥沙数据 | 关联测站、含沙量、输沙率 |
| 洪水预警 | `flood_warning` | 预警信息 | 预警编号、影响流域、预警等级 |
| 报汛电报 | `report_telegram` | 报汛档案 | 发报测站、发报时间、水情要素 |
| 仪器校准 | `instrument_calib` | 校准记录 | 仪器名称、仪器编号、校准参数 |
| 地下水监测 | `groundwater_level` | 地下水位 | 监测井号、井位坐标、地下水埋深 |
| 水资源公报 | `water_resource` | 公报档案 | 公报年份、公报范围、水资源量 |
| 水库运行 | `reservoir_oper` | 调度档案 | 水库名称、库水位、库容 |
| 流域调查 | `basin_survey` | 调查报告 | 调查流域、调查内容、地貌特征 |
| 应急演练 | `emergency_drill` | 演练记录 | 演练方案、参与单位、演练科目 |
| 资料整编 | `hydrology_archive` | 整编档案 | 整编年度、整编项目、原始数据 |
| 污染事件 | `pollution_event` | 事件档案 | 事件编号、发生河段、污染物 |
| 经费预算 | `expend_budget` | 预算台账 | 预算项目、预算年度、预算金额 |
| 公众服务 | `public_service` | 服务记录 | 服务内容、服务对象、服务方式 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 公众服务·查阅申请待补档

公众服务新增“查阅申请待补档”办理入口（左侧导航“查阅待补档”，或公众服务工作台顶部横幅），
后端领域服务为 `backend/app/services/retrieval_supplement.py`，路由为
`backend/app/routers/retrieval.py`（前缀 `/api/retrieval`），前端页面为
`frontend/src/views/RetrievalSupplementView.vue`。

标准叙事种子为一份历史流量查阅申请 `CR-LS-2026-1206-01`，一次索取 A、B、C：

- **A** 已交付，保留可核对的发送号 `SF-LS-20261118-A01` 与原回执，可随时回查，也可先行办结；
- **B** 由旧窗 W01 下达补答预受理、只签了可领取申请（无交付证明）；接班窗 W02 登记客户再次领取；
  档案员递交 B 的正式补档后，资料整编（整编档案 #9，状态新增“待补档/已补档”）回传与原申请、
  材料 B、整编档案绑定的补档凭据 `BD-001-B-...`，并中断旧窗在途响应；
- **C** 尚未查清，始终保持“待核”；没有核查证据时，接口拒绝把 C 登记为“已证实不存在”。

关键规则与接口：

- `GET /api/retrieval/pending`：刷新待补档列表，返回材料/窗口/凭据/尝试/送达与三项终态检查
  （可继续窗口、B 唯一真实送达、C 仍待核）。
- `POST /api/retrieval/cases/1/materials/B/preaccept`：旧窗预受理并签可领取申请（幂等）。
- `POST /api/retrieval/cases/1/materials/B/claims`：接班窗口登记再次领取。
- `POST /api/hydrology_archive/9/supplement-return`：整编完成正式补档 → 回传补档凭据 + 中断旧窗响应（幂等）。
- `POST /api/retrieval/cases/1/materials/B/resend-check`：重发前核查；旧窗已交付则给出原回执，
  未交付则指出可继续办理的下一次领取窗口。
- `POST /api/retrieval/cases/1/materials/B/deliver`：窗口凭实际签返凭据交付；
  **同一凭据只核销一次、只产生一条已受理答复和一条真实送达**；重复尝试返回
  `outcome=duplicate_reconciled` 并核实原回执，不二次送达。
- `GET /api/retrieval/send-numbers/{send_no}/verify`：已交 A 时回查原发送号。
- `POST /api/retrieval/reset-scenario`：把 A/B/C 场景恢复到叙事起点（便于重复演练/验收）。
- 另提供 `POST /api/retrieval/cases/{id}/actions` 中文动作分派（`action` 取
  “旧窗预受理/新窗再次领取/递交正式补档/发送前核查/尝试交付/核实原回执/回查发送号/继续核对/办结已有材料/刷新待补档列表/重置场景”）。

整编档案通用工作台也新增了“缺件待补档”动作（`待整编/整编中/待补档/已补档/已审查/已刊印/已归档`）。

### 场景验收脚本

```bash
# 先启动后端（默认 127.0.0.1:8000），然后：
python3 scripts/verify_retrieval_scenario.py http://127.0.0.1:8000
```

脚本按任务叙事顺序驱动“旧窗预受理 → 新窗再次领取 → 档案递交正式补档并中断旧窗响应 →
发送前核查 → 两处分别交付 B → 刷新待补档列表”，并断言 54 项不变量（含凭据一次性、
回执对账、A 发送号回查、C 仍待核且不得写成不存在）。浏览器内也可在办理台点击
“一键演练 A/B/C 叙事场景”复现同一流程，页面顶部清单给出三项终态检查。

