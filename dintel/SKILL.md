---
name: data-intelligence
description: "数智智能体——一键完成取数→报表→推送全流程。支持 CSV/Excel/MySQL/PostgreSQL/REST API 数据源，内置 boss/ops/warehouse/marketing/service 五角色差异化报告，生成含 Plotly 图表的 HTML 报告，支持双模式（CDN 网页 / 邮件内联），推送至企业微信/钉钉/邮件/本地归档。触发词：日报、周报、运营报告、取数、拉数据、推送报告、数据分析。"
category: data-intelligence
version: 5.0.0
metadata:
  hermes:
    tags: [data, report, dashboard, push, csv, excel, xlsx, mysql, plotly, kpi, etl, multi-role, multi-file, merge]
    pipeline: [fetch, report, dispatch]
    roles: [boss, ops, warehouse, marketing, service]
---

# 数智智能体（Data Intelligence Agent）

> 一条指令，完成「取数 → 报表 → 推送」全流程。
> 不同角色看到**不同的数据切片**——运营深度拆解渠道/品类/转化漏斗，老板关注盈亏和异常告警。
>
> **💬 全流程在 Hermes 对话内完成**——数据源和角色通过 clarify 选择，无需跳转浏览器。

---

## 🐍 Python 环境自检（Phase 0 — CLI 管道前置条件）

**每次执行 CLI 管道脚本前，必须先完成环境探测。** 不要假设 `python3` 指向可用的 Python——系统 Python 可能存在依赖残缺（如缺 dateutil）、pip 可能因 SSL/网络问题无法在线安装。

探测策略按以下 fallback 链逐级尝试，**找到第一个可用的即停止**：

```
Level 1: 当前 shell 的 python3
  python3 -c "import pandas, plotly, yaml, jinja2, pyarrow; print('LEVEL1_OK')" 2>&1

Level 2: conda base 环境（用户级，最常见可用的备选）
  ~/anaconda3/bin/python3 -c "import pandas, plotly, yaml, jinja2, pyarrow; print('LEVEL2_OK')" 2>&1
  （若 ~/anaconda3 不存在，跳过此级）

Level 3: 扫描所有 conda 环境，逐个尝试
  conda info --envs 2>/dev/null | awk 'NR>2{print $NF}' | while read env_path; do
    "$env_path/bin/python" -c "import pandas, plotly, yaml, jinja2, pyarrow; print('LEVEL3_OK:' \$env_path)" 2>/dev/null && break
  done
  （若 conda 命令不可用，跳过此级）

Level 4: 创建专用 conda 环境（仅在 conda 可用但无现存可用环境时执行）
  conda create -n data-intel python=3.13 pandas plotly pyarrow pyyaml jinja2 openpyxl -y 2>&1
  成功后使用 ~/anaconda3/envs/data-intel/bin/python3
  （此步约需 1-2 分钟，仅在首次执行时触发；后续走 Level 3 即可命中）

Level 5: 全部失败 → 回退 execute_code 直通模式
  不依赖 pandas/plotly，用 Python 标准库（csv + json + html）手写报告
```

**⚠️ 执行规则**：

- 探测结果**必须在执行第一条 CLI 命令前输出**，格式：`🐍 Python: <Level> (<路径>)`
- 拿到可用 Python 后，后续所有 CLI 命令统一用它替代 `python3`
- Level 4 创建的 `data-intel` 环境是**一次性的基础设施投资**——之后 Level 3 自动命中，零开销
- Level 5 回退时，参照 `references/unified-report-engine.md` 用标准库生成报告

---

## 🚨 路由决策（最高优先级，每次触发必须先执行）

```
用户请求中是否同时包含：
  ① 明确的数据文件路径？
  ② 明确的角色（老板/运营/仓管/投放/客服日报）？

  ├── ✅ 两者都明确 → 判断文件类型：
  │     - 多文件（逗号/空格分隔 或 目录路径）→ 走多文件整合引擎
  │       → 参照 references/multi-file-merge.md（列映射+合并）
  │       → 然后走 references/unified-report-engine.md（报告生成）
  │     - CSV (.csv) → 先执行 🐍 Phase 0 环境自检 → CLI 管道 Phase 1→2→3
  │       ⚠️ 若环境自检 Level 5 回退 → execute_code 直通模式
  │     - Excel (.xlsx/.xls) → 先执行 🐍 Phase 0 环境自检 → 检查列名：
  │         ├── 标准列名 → CLI 管道
  │         └── 非标列名 → execute_code 直通（pd.read_excel → 聚合 → Plotly → HTML）
  │     - 角色不在五个内置角色中 → clarify 加入「🔧 自定义日报」，走 execute_code 直通
  │
  └── ❌ 任一缺失 → 在 Hermes 对话中交互式补全（clarify），不跳浏览器
        步骤 1 — clarify 询问数据来源：
          choices: ["📁 示例数据：Zara 销售 (zara_transactions.csv)",
                    "📁 示例数据：Zara 投放 (zara_marketing.csv)",
                    "📁 示例数据：Zara 库存 (zara_sku_master.csv + zara_outbound.csv)",
                    "📤 上传文件/文件夹（支持拖拽 CSV/Excel，多文件同时上传）",
                    "📂 指定本地文件或目录路径"]

        步骤 2 — clarify 询问角色：
          choices: ["👔 老板日报", "📊 运营日报", "📦 仓管日报",
                    "📣 投放日报", "🎧 客服日报", "📋 全部生成"]

        步骤 3 — 拿到 file + role 后，先执行 🐍 Phase 0 环境自检，再走管道：取数 → 清洗 → 生成报告
           - 数据清洗（`scripts/data_cleaner.py`）：自动识别并移除 URL/图片路径/HTML/无意义ID/常量列/高缺失列/重复列
           - 列名标准化（中文→英文）、类型推断（日期/数值/分类）
           - 若环境自检到 Level 5 回退 → execute_code 直接处理

        步骤 4 — 报告生成后，立刻 open 在浏览器中打开，创建桌面快捷方式

        步骤 5 — clarify 询问是否推送（默认不推送）：
          choices: ["📱 企业微信", "📧 邮件", "📋 Markdown 摘要", "⏭️ 跳过"]

        ⚠️ 关键规则：
        - 严格按 1→2→3→4→5 顺序，每次 clarify 只问一个问题
        - 不要跳转 localhost:8899，全部在 Hermes 对话内完成
        - 生成报告后必须立即 open <报告路径>
```

| 用户说法 | 数据 | 角色 | → 路由 |
|---------|:---:|:---:|--------|
| "生成日报" | ❌ | ❌ | → clarify 步骤 1→2 |
| "生成运营日报" | ❌ | ✅ | → clarify 步骤 1 |
| "用京东.csv 天猫.xlsx 生成运营日报" | ✅ | ✅ | → 多文件整合引擎 |
| "用 ~/data/ 目录生成老板日报" | ✅ | ✅ | → 多文件整合引擎（glob） |
| "用 sales.csv 生成日报" | ✅ | ❌ | → clarify 步骤 2 |
| "上传了一份 Excel 帮我分析运营数据" | ✅ | ❌ | → clarify 步骤 2（已拿到文件，只需角色） |
| "推送昨天的报告" | N/A | N/A | → Phase 3（skip 1/2） |

---

## 触发条件

| 意图 | 触发词示例 |
|------|-----------|
| 取数 | "读取 sales.csv"、"从 MySQL 拉订单数据"、"查数据库" |
| 报表 | "生成日报"、"出个周报"、"运营报告"、"老板日报"、"仓管日报" |
| 推送 | "推送报告"、"发到群里"、"邮件发给老板" |
| 全流程 | "生成日报并推送"、"拉数据出报告发群里" |

---

## 核心概念：五角色报告

**同一份数据，五个角色——仅 6 张 KPI 卡片排列顺序不同。** 通过 `references/roles.yaml` 驱动。

| 维度 | 👔 老板 | 📊 运营 | 📦 仓管 | 📣 投放 | 🎧 客服 |
|------|:------:|:------:|:------:|:------:|:------:|
| **关注** | 盈利与风险 | 流量→转化全漏斗 | 库存与流转 | 获客效率 | 售后质量 |
| **KPI** | 销售额/毛利/环比/退款率 | GMV/订单/客单价/转化率/UV/环比 | 销量/库存/滞销 | ROI/新客/CPA | 退款率/投诉 |
| **图表** | 趋势+占比 | 渠道CVR对比+品类排名+日趋势+渠道明细 | 库存预警+品类占比 | 获客渠道+素材ROI | 退款分布 |
| **数据深度** | 概览级别 | 渠道×品类交叉分析 | 商品级明细 | 素材级明细 | 退款订单明细 |
| **告警** | 环比跌>10% | 渠道CVR骤降/客单异常 | 库存<50/滞销SKU | ROI<1 | 退款率>5% |

各角色 KPI 卡片和图表组合由 `references/roles/<角色>.yaml` 独立驱动，修改一个角色不影响其他角色。运营（ops）为试点，拥有独立配置。完整定义见各角色配置文件。

---

## 全流程

```
Phase 1: 取数          Phase 2: 报表生成       Phase 3: 推送
CSV/Excel/MySQL/API  →  角色→KPI+图表+表格  →  企业微信/钉钉/邮件/归档
     ↓                       ↓                      ↓
output/data-cache/      output/reports/        output/logs/
```

---

## Phase 1：取数

```bash
cd <技能根目录>
python3 scripts/csv_adapter.py --file <路径> [--date-col 列名] [--date-start YYYY-MM-DD] [--date-end YYYY-MM-DD]
# 输出: output/data-cache/<文件名>_<日期>.parquet
```

| 数据源 | 适配器 | 依赖 |
|--------|--------|------|
| CSV / Excel | `scripts/csv_adapter.py` | pandas, openpyxl |
| MySQL | execute_code 模板 | sqlalchemy, pymysql |
| PostgreSQL | 待创建 | psycopg2 |
| REST API | 待创建 | requests |

安全规则：凭据从环境变量读取，SQL 仅允许 SELECT，敏感字段自动脱敏。

---

## Phase 2：报表生成

```bash
cd <技能根目录>
python3 scripts/report_generator.py --data <parquet路径> --title "日报" --role <boss|ops|warehouse|marketing|service> [--mode html|email]
# 输出: output/reports/<role>_report_<日期>.html
```

双模式：`--mode html`（CDN Plotly，~30KB）/ `--mode email`（内联图片，~500KB）。
生成后自动 `open` 打开 + `ln -sf` 桌面快捷方式。

---

## Phase 3：推送

```bash
# 归档 (始终执行)
python3 scripts/dispatcher.py --action archive --report <报告路径>

# IM 摘要
python3 scripts/dispatcher.py --action summary --data <parquet路径>

# 邮件
python3 scripts/dispatcher.py --action email --report <报告路径> --to user@company.com

# 一键全推送
python3 scripts/dispatcher.py --action all --report <报告路径> --data <parquet路径>
```

| 渠道 | 实现 | 配置 |
|------|------|------|
| 本地归档 | `dispatcher.py --action archive` | 零配置 |
| 企业微信 | Hermes `send_message` | Hermes 原生 |
| 钉钉 | Hermes `send_message` | webhook 配置 |
| 邮件 | `dispatcher.py --action email` / `scripts/smtp_send.py` 兜底 | SMTP 环境变量 |

---

## 前置依赖

**不需要手动安装。** 每次运行前，🐍 Phase 0 环境自检会自动发现或创建可用环境。

如果执意手动准备，按优先级选一个：

```bash
# 方案 A：conda 专用环境（推荐——隔离、可复现、不受系统升级影响）
conda create -n data-intel python=3.13 pandas plotly pyarrow pyyaml jinja2 openpyxl pymysql sqlalchemy requests flask -y

# 方案 B：pip 安装到当前 Python（确保 SSL 证书正常，否则会失败）
python3 -m pip install pandas plotly openpyxl pymysql psycopg2-binary sqlalchemy requests pyarrow jinja2 pyyaml flask
```

---

## 目录结构

```
data-intelligence/
├── SKILL.md                        # 本文件（统一入口）
├── scripts/                        # 可执行代码（每个角色独立脚本）
│   ├── boss_report.py              #   老板日报（三源合一）
│   ├── ops_report.py               #   运营日报
│   ├── marketing_report.py         #   投放日报
│   ├── warehouse_report.py         #   仓管日报
│   ├── service_report.py           #   客服日报
│   ├── data_cleaner.py             #   数据清洗模块
│   ├── data_scanner.py             #   数据画像扫描
│   └── report_auditor.py           #   审核溯源 Agent
├── references/                     # 深度文档（按需加载）
│   ├── roles/                      #   每个角色独立配置文件
│   │   ├── ops.yaml                #     运营日报配置
│   │   └── warehouse.yaml          #     仓管日报配置
│   ├── quick-commands.md           #   CLI 命令速查
│   ├── multi-file-merge.md         #   多平台整合引擎
│   └── unified-report-engine.md    #   统一报告生成模板
├── assets/example_data/            # 示例数据
│   ├── ops_demo_14d.csv            #   运营专用（14天×6渠道×8品类）
│   ├── wh_sku_master.csv           #   仓管 SKU 主数据（500个）
│   ├── wh_outbound_14d.csv         #   仓管出库明细（14天）
│   ├── sample_sales.csv            #   通用示例
│   └── multi-platform/             #   多平台模拟
└── output/                         # 运行时生成（gitignored）
└── .gitignore
```

---

## 快速命令速查

| 角色 | 命令 |
|------|------|
| 👔 老板 | `python3 scripts/boss_report.py --sales <交易> --marketing <投放> --sku <SKU> --outbound <出库>` |
| 📊 运营 | `python3 scripts/ops_report.py --data <交易CSV>` |
| 📣 投放 | `python3 scripts/marketing_report.py --data <投放CSV>` |
| 📦 仓管 | `python3 scripts/warehouse_report.py --sku <SKU主数据> --out <出库明细>` |
| 🎧 客服 | `python3 scripts/service_report.py --data <交易CSV>` |

> 📋 完整 CLI 命令模板见 `references/quick-commands.md`

---

## 常见问题

| 问题 | 解决 |
|------|------|
| `pandas not found` / `ModuleNotFoundError` | 🐍 Phase 0 自检链自动处理——会逐级 fallback 到 conda。若 conda 也不可用，回退 execute_code 直通模式。 |
| pip SSL 证书错误无法安装 | 不依赖 pip 在线安装；走 conda base 或创建 `data-intel` 专用环境（conda 用本地 channel） |
| `未知角色: xxx` | 检查 `references/roles.yaml`，可用：boss/ops/warehouse/marketing/service |
| HTML 过大 | 网页版用 `include_plotlyjs='cdn'`（~30KB），邮件版会内联 JS（~500KB） |
| 图表不显示 | 确认网络可达 `cdn.plot.ly`；邮件版用 PNG base64 不依赖网络 |
| 邮件发不出 | 检查 `SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD`；QQ邮箱需 SMTP 授权码 |
| 数据库连不上 | 确认只读账户权限 + 网络可达性 |
| 仓管 KPI 全为 0 | CSV 需含 `quantity`/`inventory`/`product_name` 列 |
| `compute_all_metrics()` KeyError | 补充缺失列：`df['total_cost']=0; df['refund_amount']=0; df['uv']=0; df['inventory']=0` |
| 多文件合并报 InvalidIndexError | 列名冲突——改用显式逐平台映射表，见 `references/multi-file-merge.md` |
| Excel 列名不匹配 | 中文表头需先做列映射 + 补全缺失列再存 Parquet |
| CLI ImportError（pandas/numpy/plotly 等） | 🐍 Phase 0 自检链自动 fallback，无需手动修复。若到 Level 5 则走 execute_code 直通（csv 标准库 + 手写 HTML） |
| 一键推送覆盖 CDN 报告 | `--action all` 会重新生成邮件版覆盖原文件，先单独归档再处理邮件 |

---

## 深度参考

| 文档 | 内容 | 何时加载 |
|------|------|---------|
| `references/roles.yaml` | 五角色 card_order + 6 卡片 + 6 图表定义 | Phase 2 时由脚本自动读取 |
| `references/quick-commands.md` | Phase 1/2/3 完整 CLI 命令模板 | SKILL.md 被截断时 |
| `references/multi-file-merge.md` | 多平台列名映射 + 合并引擎代码模板 | 多文件输入时 |
| `references/unified-report-engine.md` | v4.0 统一报告生成完整 Python 模板 | execute_code 直通模式时 |
