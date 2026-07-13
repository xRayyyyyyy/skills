# 数智智能体（Data Intelligence Agent）

> 一条指令，完成「取数 → 清洗 → 报表 → 审核」全流程。
> 五角色日报：老板 / 运营 / 投放 / 仓管 / 客服。
> 数据驱动，自动识别数据有什么、能分析什么。

---

## 快速开始

```bash
# 安装依赖
pip install pandas numpy plotly pyyaml openpyxl pyarrow

# 运营日报
python3 scripts/ops_report.py --data assets/example_data/zara_transactions.csv

# 投放日报
python3 scripts/marketing_report.py --data assets/example_data/zara_marketing.csv

# 仓管日报
python3 scripts/warehouse_report.py \
  --sku assets/example_data/zara_sku_master.csv \
  --out assets/example_data/zara_outbound.csv

# 客服日报
python3 scripts/service_report.py --data assets/example_data/zara_transactions.csv

# 老板日报（三源合一）
python3 scripts/boss_report.py \
  --sales assets/example_data/zara_transactions.csv \
  --marketing assets/example_data/zara_marketing.csv \
  --sku assets/example_data/zara_sku_master.csv \
  --outbound assets/example_data/zara_outbound.csv
```

---

## 测试数据

| 文件 | 内容 | 规模 |
|------|------|------|
| `assets/example_data/zara_transactions.csv` | Zara 交易流水（基于淘宝 Zara 旗舰店真实商品目录生成） | 1,238 条 × 14 天 × 6 渠道 × 8 品类 |
| `assets/example_data/zara_marketing.csv` | Zara 投放花费数据 | 84 条 × 6 投放渠道 |
| `assets/example_data/zara_sku_master.csv` | Zara SKU 库存主数据 | 317 个 SKU × 5 仓库 |
| `assets/example_data/zara_outbound.csv` | Zara 出库明细（与交易一一对应） | 1,238 条出库记录 |

---

## 五角色对比

| 角色 | 关注点 | 核心指标 | 数据源 |
|------|------|------|------|
| 👔 老板 | 盈亏与风险 | GMV、毛利、ROAS、低库存预警 | 销售 + 投放 + 库存 |
| 📊 运营 | 流量→转化全漏斗 | GMV、CVR、AOV、周同比 | 交易流水 |
| 📣 投放 | 获客效率 | ROAS、花费、CPA、CTR | 投放花费 |
| 📦 仓管 | 库存健康 | 出库量、低库存预警、周转率 | SKU + 出库流水 |
| 🎧 客服 | 售后质量 | 退款率、退款金额、退款分布 | 交易流水 |

---

## 架构

```
用户输入 → SKILL.md 路由 → 角色脚本 → 清洗 → 画像 → 报表 → 审核 → HTML
```

| 模块 | 文件 | 作用 |
|------|------|------|
| 路由入口 | `SKILL.md` | 识别数据+角色，分发到对应脚本 |
| 数据清洗 | `scripts/data_cleaner.py` | 移除 URL/图片/HTML/常量列，列名标准化 |
| 数据画像 | `scripts/data_scanner.py` | 自动识别维度、指标、时间粒度 |
| 审核溯源 | `scripts/report_auditor.py` | 逐数据点验证是否可回溯到原始列，评级 A/B/C/D |
| 角色配置 | `references/roles/*.yaml` | 每角色独立定义 KPI、图表、洞察规则 |

## 目录结构

```
dintel/
├── SKILL.md
├── README.md
├── scripts/
│   ├── boss_report.py         老板日报（三源合一）
│   ├── ops_report.py          运营日报（数据扫描驱动）
│   ├── marketing_report.py    投放日报
│   ├── warehouse_report.py    仓管日报
│   ├── service_report.py      客服日报
│   ├── data_cleaner.py        数据清洗模块
│   ├── data_scanner.py        数据画像扫描
│   └── report_auditor.py      审核溯源 Agent（支持多文件）
├── references/roles/
│   ├── boss.yaml
│   ├── ops.yaml
│   ├── marketing.yaml
│   ├── warehouse.yaml
│   └── service.yaml
├── assets/example_data/
│   ├── zara_transactions.csv
│   ├── zara_marketing.csv
│   ├── zara_sku_master.csv
│   └── zara_outbound.csv
└── output/reports/             生成报告（gitignored）
```

## License

MIT
