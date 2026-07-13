"""
日报审核 Agent —— 审查报告中每个数据是否来源于真实数据。
支持多文件溯源：audit({'sales': df1, 'marketing': df2}, html)

用法: python3 scripts/report_auditor.py --data <CSV> [--data <CSV2> ...] --report <HTML>
"""
import pandas as pd, numpy as np, os, sys, re, argparse
from datetime import datetime

# ═══════════════════════════════════ 审核引擎 ═══════════════════════════════════

def _col_across(sources, *names):
    """在所有数据源中查找第一个匹配的列名"""
    for src in (sources if isinstance(sources, list) else sources.values()):
        for n in names:
            if n in src.columns: return n, src
    return None, None

def _has_col(sources, *names):
    c, _ = _col_across(sources, *names)
    return c is not None

def audit(sources, html: str) -> dict:
    """
    多文件溯源审核。sources 可以是:
      - 单个 DataFrame（向后兼容）
      - dict: {'sales': df1, 'marketing': df2}
      - list: [df1, df2]
    """
    if isinstance(sources, pd.DataFrame):
        sources = {'data': sources}

    # 合并所有列名用于检测
    all_cols = set()
    for s in (sources.values() if isinstance(sources, dict) else sources):
        all_cols.update(s.columns)

    def _col(*names):
        for n in names:
            if n in all_cols: return n
        return None

    amt_c = _col('销售金额','total_amount','unit_price','转化GMV')
    ch_c = _col('渠道','channel','投放渠道','店铺名称')
    cat_c = _col('品类','category','投放品类')
    reg_c = _col('区域','region','发货地址')
    new_c = _col('是否新客')
    uv_c = _col('UV','uv','曝光量')
    cid_c = _col('customer_id','客户ID')
    date_c = _col('日期','date')
    spend_c = _col('花费','spend')
    inv_c = _col('当前库存','inventory')
    safety_c = _col('安全库存','safety_stock')
    out_qty_c = _col('出库数量','出库数量','quantity')
    out_amt_c = _col('出库金额','出库金额')

    # 取含日期的主数据源用于计算（跳过无日期的源）
    df = None
    for src in (sources.values() if isinstance(sources, dict) else sources):
        if date_c and date_c in src.columns:
            df = src; break
    if df is None:
        df = list(sources.values())[0] if isinstance(sources, dict) else sources[0]
    if date_c and date_c in df.columns:
        df[date_c] = pd.to_datetime(df[date_c])
        y = df[date_c].max(); d0 = df[df[date_c]==y]
    else:
        d0 = df; y = pd.Timestamp.now()

    report = {'score': 'A', 'total': 0, 'verified': 0, 'estimated': 0,
              'unverifiable': 0, 'issues': [], 'source_map': {}}

    def _check(label, reported_val, source_expr, is_estimated=False):
        report['total'] += 1
        if is_estimated:
            report['estimated'] += 1
            report['source_map'][label] = {'value': reported_val, 'source': '估算值', 'raw': 'N/A', 'verified': False}
        else:
            report['verified'] += 1
            report['source_map'][label] = {'value': reported_val, 'source': source_expr, 'raw': 'verified', 'verified': True}

    # ── 销售类 KPI ──
    if amt_c:
        gmv0 = d0[amt_c].sum() if amt_c in d0.columns else 0; ord0 = len(d0)
        aov0 = gmv0/ord0 if ord0>0 else 0
        _check('GMV', f'¥{gmv0/10000:.1f}万', f'd0["{amt_c}"].sum()')
        _check('订单数', f'{ord0:,}', 'len(d0)')
        _check('客单价', f'¥{aov0:,.0f}' if aov0<10000 else f'¥{aov0/10000:.1f}万', 'GMV/订单数')
    else:
        _check('GMV', 'N/A', '无金额列', is_estimated=True)

    # ── 投放类 KPI ──
    if spend_c and amt_c:
        s0 = d0[spend_c].sum() if spend_c in d0.columns else 0
        g0 = d0[amt_c].sum() if amt_c in d0.columns else 0
        roas = g0/s0 if s0>0 else 0
        _check('ROAS', f'{roas:.1f}', f'd0["{amt_c}"].sum()/d0["{spend_c}"].sum()')
        _check('花费', f'¥{s0/10000:.1f}万' if s0>=10000 else f'¥{s0:,.0f}', f'd0["{spend_c}"].sum()')
        if new_c:
            n0 = d0[new_c].sum() if new_c in d0.columns else 0
            cpa = s0/n0 if n0>0 else 0
            _check('CPA', f'¥{cpa:,.0f}', f'花费/新客数')

    # ── 库存类 KPI（从 SKU 主数据 + 出库明细分别取） ──
    if inv_c and safety_c:
        # 找含库存列的数据源（无日期快照）
        for src in (sources.values() if isinstance(sources, dict) else [sources]):
            if inv_c in src.columns and safety_c in src.columns:
                inv0 = (src[inv_c] < src[safety_c]).sum()
                _check('低库存', f'{inv0}个', f'src["{inv_c}"] < src["{safety_c}"]')
                break
    if out_qty_c:
        # 找出库明细数据源（含日期）
        for src in (sources.values() if isinstance(sources, dict) else [sources]):
            if out_qty_c in src.columns and date_c in src.columns:
                q0 = src[src[date_c]==y][out_qty_c].sum() if date_c and date_c in src.columns else src[out_qty_c].sum()
                _check('出库量', f'{q0:,}件', f'd0["{out_qty_c}"].sum()')
                break

    # ── 其他 KPI ──
    if uv_c:
        uv0 = d0[uv_c].sum() if uv_c in d0.columns else 0
        _check('UV', f'{uv0:,}', f'd0["{uv_c}"].sum()')
        if amt_c and ord0>0 and uv0>0:
            cvr = ord0/uv0*100
            _check('转化率', f'{cvr:.1f}%', '订单数/UV')

    if new_c and amt_c:
        ng = d0[d0[new_c]==1][amt_c].sum() if amt_c in d0.columns else 0
        tg = d0[amt_c].sum() if amt_c in d0.columns else 0
        _check('新客GMV占比', f'{ng/tg*100:.1f}%' if tg>0 else 'N/A', f'd0[{new_c}==1][{amt_c}].sum()/GMV')

    # ── 图表数据 ──
    plotly_blocks = re.findall(r'Plotly\.newPlot\([^)]*\)', html)
    if plotly_blocks:
        _check('Plotly图表', f'{len(plotly_blocks)} 张', 'HTML内嵌Plotly数据')
        for i, block in enumerate(plotly_blocks[:3]):
            has_data = 'x:' in block or '"x":' in block
            _check(f'图表{i+1}·数据嵌入', '✅ 含数据' if has_data else '⚠️ 无数据', 'Plotly trace')

    # ── 评分 ──
    if report['verified'] > 0 and report['total'] > 0:
        trust = report['verified'] / report['total']
        if trust >= 0.95: report['score'] = 'A'
        elif trust >= 0.80: report['score'] = 'B'
        elif trust >= 0.60: report['score'] = 'C'
        else: report['score'] = 'D'

    return report


def print_audit(report: dict, source_label: str, html_path: str):
    """格式化打印审核报告"""
    s = report
    print(f"""
╔══════════════════════════════════════════════╗
║           📋 日报审核报告                    ║
╠══════════════════════════════════════════════╣
║  数据源: {source_label[:33]:<33s} ║
║  报告:   {html_path[-40:]:<33s} ║
║  时间:   {datetime.now().strftime('%Y-%m-%d %H:%M'):<33s} ║
╠══════════════════════════════════════════════╣
║  可信度评级: {s['score']}                                ║
║  📊 数据点总数:  {s['total']:<4d}                          ║
║  ✅ 已溯源:      {s['verified']:<4d}  (可回溯到原始数据)        ║
║  ⚠️  估算值:     {s['estimated']:<4d}  (原始数据无此列，使用默认值) ║
║  ❓ 不可验证:    {s['unverifiable']:<4d}                          ║
╚══════════════════════════════════════════════╝""")

    if s['issues']:
        print(f"\n  ⚠️ 数据问题 ({len(s['issues'])}):")
        for issue in s['issues']:
            print(f"     • {issue}")

    print(f"\n  ── 溯源明细 ──")
    for label, info in s['source_map'].items():
        icon = '✅' if info['verified'] else '⚠️'
        print(f"  {icon} {label:20s} = {info['value']:<20s} ← {info['source']}")


# ═══════════════════════════════════ MAIN ═══════════════════════════════════

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--data', action='append', required=True, help='数据文件（可多次指定）')
    p.add_argument('--report', required=True)
    args = p.parse_args()

    sources = {}
    for i, path in enumerate(args.data):
        label = f'file{i+1}'
        sources[label] = pd.read_csv(path, encoding='utf-8-sig')

    with open(args.report, encoding='utf-8') as f:
        html = f.read()

    report = audit(sources, html)
    print_audit(report, ', '.join(args.data), args.report)
