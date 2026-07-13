"""
老板日报生成器 — 汇集销售+投放+库存三源数据
用法: python3 scripts/boss_report.py \
        --sales assets/example_data/zara_transactions.csv \
        --marketing assets/example_data/zara_marketing.csv \
        --sku assets/example_data/zara_sku_master.csv \
        --outbound assets/example_data/zara_outbound.csv
"""
import pandas as pd, numpy as np, os, sys, argparse, yaml
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = ['#0f3443','#34e89e','#f12711','#2563eb','#F59E0B','#EF4444']

def load_config():
    with open(os.path.join(ROOT, 'references', 'roles', 'boss.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)

# ═══════════════ DATA ═══════════════

def load_all(sales_path, marketing_path, sku_path, outbound_path):
    from data_cleaner import clean_dataframe, print_report
    dfs = {}

    # Sales
    s = pd.read_csv(sales_path, encoding='utf-8-sig')
    s, _ = clean_dataframe(s)
    s['日期'] = pd.to_datetime(s['date'] if 'date' in s.columns else s.columns[0])
    alias = {'渠道':'channel','品类':'category','销售金额':'total_amount','成本':'total_cost',
             '退款金额':'refund_amount'}
    for t, src in alias.items():
        if t not in s.columns and src in s.columns: s = s.rename(columns={src: t})
    dfs['sales'] = s

    # Marketing
    m = pd.read_csv(marketing_path, encoding='utf-8-sig')
    m, _ = clean_dataframe(m)
    m['日期'] = pd.to_datetime(m['date'])
    for t, src in {'渠道':'投放渠道','品类':'投放品类','销售金额':'转化GMV','花费':'花费','新客数':'新客数'}.items():
        if t not in m.columns and src in m.columns: m = m.rename(columns={src: t})
    dfs['marketing'] = m

    # Warehouse
    sku = pd.read_csv(sku_path, encoding='utf-8-sig'); sku, _ = clean_dataframe(sku)
    out = pd.read_csv(outbound_path, encoding='utf-8-sig'); out, _ = clean_dataframe(out)
    out['日期'] = pd.to_datetime(out['date'] if 'date' in out.columns else out.columns[0])
    for t, src in {'渠道':'channel','品类':'category','仓库':'warehouse','出库数量':'quantity','出库金额':'total_amount',
                    '当前库存':'inventory','安全库存':'safety_stock','单位成本':'unit_cost'}.items():
        if t not in sku.columns and src in sku.columns: sku = sku.rename(columns={src: t})
    dfs['sku'], dfs['outbound'] = sku, out

    return dfs

# ═══════════════ KPI ═══════════════

def compute_kpis(dfs):
    sku, out = dfs['sku'], dfs['outbound']
    m_s = dfs['sales']; m_m = dfs['marketing']
    y = m_s['日期'].max()
    d0 = m_s[m_s['日期']==y]; d1 = m_s[m_s['日期']==y-pd.Timedelta(days=1)]
    w0 = m_s[m_s['日期']>=y-pd.Timedelta(days=7)]
    w1 = m_s[(m_s['日期']>=y-pd.Timedelta(days=14))&(m_s['日期']<y-pd.Timedelta(days=7))]

    # Sales
    gmv0, gmv1 = d0['销售金额'].sum(), d1['销售金额'].sum()
    ord0 = len(d0)
    cost0 = d0['成本'].sum() if '成本' in d0.columns else gmv0*0.4
    profit0 = gmv0 - cost0; margin0 = profit0/gmv0*100 if gmv0>0 else 0
    refund0 = d0['退款金额'].sum() if '退款金额' in d0.columns else 0
    refund_rate0 = refund0/gmv0*100 if gmv0>0 else 0
    w_gmv = w0['销售金额'].sum(); w_gmv_p = w1['销售金额'].sum()
    wow = (w_gmv-w_gmv_p)/w_gmv_p*100 if w_gmv_p>0 else 0

    # Marketing
    md0 = m_m[m_m['日期']==y] if '日期' in m_m.columns else m_m
    spend0 = md0['花费'].sum() if '花费' in md0.columns else 0
    m_gmv0 = md0['销售金额'].sum() if '销售金额' in md0.columns else 0
    roas0 = m_gmv0/spend0 if spend0>0 else 0

    # Warehouse
    cum = out[out['日期']<=y].groupby('sku_id')['出库数量'].sum() if '出库数量' in out.columns else pd.Series()
    inv = sku.set_index('sku_id')[['当前库存','安全库存']].copy() if '当前库存' in sku.columns else pd.DataFrame()
    if not inv.empty and len(cum)>0:
        inv['剩余'] = (inv['当前库存'] - cum.reindex(inv.index).fillna(0)).clip(lower=0)
        low_stock = (inv['剩余'] < inv['安全库存']).sum()
        urgent = (inv['剩余'] < inv['安全库存']*0.5).sum()
    else:
        low_stock, urgent = 0, 0

    out_val0 = out[out['日期']==y]['出库金额'].sum() if '出库金额' in out.columns else 0

    def _k(val, prev):
        d = ((val-prev)/prev*100) if prev else 0
        return dict(value=val, delta=d)

    return {
        'gmv': _k(gmv0, gmv1), 'orders': _k(ord0, len(d1)),
        'profit': _k(profit0, d1['销售金额'].sum()-d1['成本'].sum() if '成本' in d1.columns else d1['销售金额'].sum()*0.6),
        'margin': dict(value=margin0, delta=0),
        'refund_rate': dict(value=refund_rate0, delta=0),
        'wow': dict(value=wow, delta=0),
        'roas': dict(value=roas0, delta=0), 'spend': _k(spend0, 0),
        'low_stock': dict(value=low_stock, delta=0), 'urgent': dict(value=urgent, delta=0),
        'outbound_value': dict(value=out_val0, delta=0),
    }, y, d0, w0, gmv0, ord0, profit0, margin0, refund_rate0, wow, roas0, spend0, low_stock, urgent

# ═══════════════ CHARTS ═══════════════

def make_charts(dfs, y, w0):
    ch = {}
    m_s = dfs['sales']; m_m = dfs['marketing']
    d0 = m_s[m_s['日期']==y]; yd = y.strftime('%m-%d')

    # 1. 日销售+利润趋势
    daily = m_s.groupby('日期').agg(gmv=('销售金额','sum')).reset_index()
    daily['gmv_w'] = daily['gmv']/10000
    if '成本' in m_s.columns:
        daily_cost = m_s.groupby('日期')['成本'].sum().reset_index()
        daily['profit_w'] = (daily['gmv'] - daily_cost['成本'])/10000
    else:
        daily['profit_w'] = daily['gmv_w'] * 0.4
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=daily['日期'], y=daily['gmv_w'], mode='lines+markers',
        fill='tozeroy', fillcolor='rgba(15,52,67,0.08)', line=dict(color=C[0], width=2.5),
        marker=dict(size=6), name='GMV'))
    fig.add_trace(go.Scatter(x=daily['日期'], y=daily['profit_w'], mode='lines+markers',
        line=dict(color=C[1], width=2), marker=dict(size=6), name='毛利'))
    fig.update_layout(template='plotly_white', height=360, margin=dict(l=20,r=20,t=10,b=20),
        legend=dict(orientation='h',y=1.12), hovermode='x unified', yaxis_title='万元')
    ch['daily_pnl'] = fig

    # 2. 渠道GMV占比
    grp = d0.groupby('渠道')['销售金额'].sum() if '渠道' in d0.columns else d0.groupby('投放渠道')['销售金额'].sum()
    fig = go.Figure(go.Pie(labels=grp.index, values=grp.values, hole=0.45,
        marker_colors=C[:len(grp)], texttemplate='%{percent:.1%}', textposition='inside'))
    fig.update_layout(template='plotly_white', height=340, margin=dict(l=20,r=20,t=10,b=20))
    ch['channel_pie'] = fig

    # 3. 周GMV对比
    w_gmv = m_s[m_s['日期']>=y-pd.Timedelta(days=7)]['销售金额'].sum()
    w_gmv_p = m_s[(m_s['日期']>=y-pd.Timedelta(days=14))&(m_s['日期']<y-pd.Timedelta(days=7))]['销售金额'].sum()
    fig = go.Figure(go.Bar(x=['前7天','近7天'], y=[w_gmv_p/10000, w_gmv/10000],
        text=[f'{w_gmv_p/10000:.1f}万', f'{w_gmv/10000:.1f}万'], textposition='outside',
        marker_color=[C[4], C[1]]))
    fig.update_layout(template='plotly_white', height=300, margin=dict(l=20,r=20,t=10,b=20), yaxis_title='GMV（万元）')
    ch['wow_bar'] = fig

    # 4. 投放ROAS
    if len(m_m) > 0:
        md0 = m_m[m_m['日期']==y] if '日期' in m_m.columns else m_m
        grp = md0.groupby('渠道').apply(lambda x: x['销售金额'].sum()/x['花费'].sum() if x['花费'].sum()>0 else 0, include_groups=False)
        colors = [C[i%len(C)] for i in range(len(grp))]
        fig = go.Figure(go.Bar(x=grp.index, y=grp.values, text=[f'{v:.1f}' for v in grp.values],
            textposition='outside', marker_color=colors))
        fig.update_layout(template='plotly_white', height=300, margin=dict(l=20,r=20,t=10,b=20), yaxis_title='ROAS')
        ch['marketing_roas'] = fig

    # 5. 库存健康
    sku = dfs['sku']; out = dfs['outbound']
    if not sku.empty:
        cum = out[out['日期']<=y].groupby('sku_id')['出库数量'].sum()
        inv = sku.set_index('sku_id')[['当前库存','安全库存']].copy()
        inv['剩余'] = (inv['当前库存'] - cum.reindex(inv.index).fillna(0)).clip(lower=0)
        normal = (inv['剩余'] >= inv['安全库存']).sum()
        low = (inv['剩余'] < inv['安全库存']).sum()
        urgent = (inv['剩余'] < inv['安全库存']*0.5).sum()
        fig = go.Figure(go.Pie(labels=['正常','低库存','紧急'], values=[normal, low, urgent],
            hole=0.5, marker_colors=[C[1], C[4], C[5]],
            texttemplate='%{value}个<br>%{percent:.0%}', textposition='inside'))
        fig.update_layout(template='plotly_white', height=320, margin=dict(l=20,r=20,t=10,b=20))
        ch['inventory_health'] = fig

    return ch

# ═══════════════ INSIGHTS ═══════════════

def make_insights(kpi, wow, low_stock, refund_rate0):
    items = []
    if wow > 20: items.append(dict(sev='info', icon='🟢', text=f'周同比GMV +{wow:.1f}%，增长强劲'))
    elif wow < -10: items.append(dict(sev='critical', icon='🔴', text=f'周同比GMV {wow:.1f}%，大幅下跌'))
    if refund_rate0 > 5: items.append(dict(sev='critical', icon='🔴', text=f'退款率 {refund_rate0:.1f}% 超标'))
    elif refund_rate0 > 3: items.append(dict(sev='warning', icon='🟡', text=f'退款率 {refund_rate0:.1f}% 偏高'))
    if low_stock > 100: items.append(dict(sev='warning', icon='📦', text=f'{low_stock} SKU低库存预警，需补货'))
    if kpi['roas']['value'] > 4: items.append(dict(sev='info', icon='📣', text=f"投放ROAS {kpi['roas']['value']:.1f}，效率良好"))
    elif kpi['roas']['value'] < 2: items.append(dict(sev='warning', icon='📣', text=f"投放ROAS仅 {kpi['roas']['value']:.1f}，需优化"))
    return items

# ═══════════════ HTML ═══════════════

def _fmt(val, fmt):
    if fmt == 'money': return f'¥{val/10000:.1f}万' if abs(val)>=10000 else f'¥{val:,.0f}'
    if fmt == 'number': return f'{val:,}'
    if fmt == 'percent': return f'{val:.1f}%'
    if fmt == 'percent_delta': return f'{val:+.1f}%'
    return str(val)

def build_html(cfg, kpi, charts, insights, y, gmv0, ord0, profit0, margin0, refund_rate0, wow, roas0, spend0, low_stock, urgent):
    role = cfg['role']
    ds = y.strftime('%Y年%m月%d日'); yd = y.strftime('%m-%d')

    cards_data = [
        ('💰','GMV',_fmt(gmv0,'money'),kpi['gmv']['delta'],'dod'),
        ('💹','毛利',_fmt(profit0,'money'),kpi['profit']['delta'],'dod'),
        ('📊','毛利率',_fmt(margin0,'percent'),0,''),
        ('📦','订单数',_fmt(ord0,'number'),kpi['orders']['delta'],'dod'),
        ('🔄','退款率',_fmt(refund_rate0,'percent'),0,''),
        ('📣','投放ROAS',f'{roas0:.1f}',0,''),
        ('🔴','低库存预警',f'{low_stock}个',0,''),
        ('📈','周同比',_fmt(wow,'percent_delta'),0,'wow'),
    ]
    cards = ''
    for icon, label, val, delta, compare in cards_data:
        if compare == 'dod': cl = f'<span class="date-range">（{yd} vs 前日）</span>'
        elif compare == 'wow': cl = f'<span class="date-range">（近7天 vs 前7天）</span>'
        else: cl = f'<span class="date-range">（{yd}）</span>'
        dh = ''
        if abs(delta) > 0.1:
            dc, dsym = ('up','↑') if delta>0 else ('down','↓')
            dh = f'<span class="delta {dc}">{dsym}{abs(delta):.1f}%</span>'
        cards += f'<div class="kpi-card"><div class="label">{icon} {label}{cl}</div><div class="value-row"><span class="value">{val}</span>{dh}</div></div>\n'

    ins_html = '\n'.join(f'<div class="insight-item {i["sev"]}"><span class="icon">{i["icon"]}</span><span>{i["text"]}</span></div>' for i in insights)

    panels = ''
    for cid, fig in charts.items():
        titles = {'daily_pnl':f'每日 GMV & 毛利（{yd}）','channel_pie':f'渠道 GMV 占比（{yd}）',
                  'wow_bar':'近7天 vs 前7天 GMV','marketing_roas':f'各渠道 ROAS（{yd}）',
                  'inventory_health':'库存健康度'}
        title = titles.get(cid, cid)
        panels += f'<div class="chart-section"><h3>{title}</h3>{fig.to_html(full_html=False, include_plotlyjs=False)}</div>\n'

    summary = f'昨日GMV {_fmt(gmv0,"money")}，毛利 {_fmt(profit0,"money")}（{margin0:.1f}%），退款率 {refund_rate0:.1f}%。投放ROAS {roas0:.1f}，{low_stock} SKU低库存预警。周同比 {wow:+.1f}%。'

    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{role["icon"]} {role["name"]} — {ds}</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--text:#1a1a2e;--muted:#888;--green:#10B981;--red:#EF4444;--orange:#F59E0B;--border:#e5e7eb;--shadow:0 2px 8px rgba(0,0,0,.05)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);padding:24px}}
.container{{max-width:1280px;margin:0 auto}}
.header{{background:linear-gradient(135deg,{role['header_gradient'][0]},{role['header_gradient'][1]});color:white;padding:28px 36px;border-radius:14px;margin-bottom:20px}}
.header h1{{font-size:26px;margin-bottom:6px}}
.header .meta{{font-size:13px;opacity:.75;margin-top:4px}}
.header .summary{{font-size:14px;margin-top:10px;padding:10px 16px;background:rgba(255,255,255,.12);border-radius:8px;line-height:1.6}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}}
.kpi-card{{background:var(--card);border-radius:12px;padding:16px 20px;box-shadow:var(--shadow);border-left:4px solid '#0f3443'}}
.kpi-card:nth-child(1){{border-left-color:'#0f3443'}}.kpi-card:nth-child(2){{border-left-color:'#34e89e'}}.kpi-card:nth-child(3){{border-left-color:'#2563eb'}}
.kpi-card:nth-child(4){{border-left-color:'#F59E0B'}}.kpi-card:nth-child(5){{border-left-color:'#EF4444'}}.kpi-card:nth-child(6){{border-left-color:'#f12711'}}
.kpi-card:nth-child(7){{border-left-color:'#EF4444'}}.kpi-card:nth-child(8){{border-left-color:'#8B5CF6'}}
.kpi-card .label{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}}
.kpi-card .value-row{{display:flex;align-items:baseline;gap:8px;margin-top:4px}}
.kpi-card .value{{font-size:26px;font-weight:700}}
.kpi-card .delta{{font-size:13px;font-weight:600;padding:2px 8px;border-radius:4px}}
.kpi-card .delta.up{{color:var(--green);background:#e6f9ed}}
.kpi-card .delta.down{{color:var(--red);background:#ffeaea}}
.date-range{{font-size:10px;color:#bbb;font-weight:400;text-transform:none;letter-spacing:0;margin-left:4px}}
.chart-section{{background:var(--card);border-radius:12px;padding:18px 24px;margin-bottom:16px;box-shadow:var(--shadow)}}
.chart-section h3{{font-size:16px;margin-bottom:4px;color:#333}}
.insights-grid{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:20px}}
@media(max-width:768px){{.insights-grid{{grid-template-columns:1fr}}}}
.insight-item{{display:flex;align-items:flex-start;gap:10px;padding:10px 14px;border-radius:8px;font-size:13px;line-height:1.5}}
.insight-item.critical{{background:#fff5f5;border:1px solid #fecaca}}
.insight-item.warning{{background:#fffbeb;border:1px solid #fde68a}}
.insight-item.info{{background:#f0fdf4;border:1px solid #bbf7d0}}
.insight-item .icon{{font-size:18px;flex-shrink:0;margin-top:1px}}
.footer{{text-align:center;padding:20px;color:#bbb;font-size:12px}}
</style></head><body><div class="container">
<div class="header"><h1>{role['icon']} {role['name']} — {ds}</h1>
<div class="meta">📅 数据日期：{yd} &nbsp;|&nbsp; 📂 三源：销售+投放+库存 &nbsp;|&nbsp; 🕐 生成于 {datetime.now().strftime('%H:%M')}</div>
<div class="summary">💡 {summary}</div></div>
<div class="kpi-grid">{cards}</div>
<div class="insights-grid">{ins_html}</div>
<script src="https://cdn.plot.ly/plotly-3.6.0.min.js"></script>
{panels}
<div class="footer">数智智能体 · 老板日报 · {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
</div></body></html>'''
    return html

# ═══════════════ MAIN ═══════════════

def generate(sales_path, marketing_path, sku_path, outbound_path, output_dir=None):
    cfg = load_config()
    dfs = load_all(sales_path, marketing_path, sku_path, outbound_path)
    # 数据画像
    s, m, sk, ob = dfs['sales'], dfs['marketing'], dfs['sku'], dfs['outbound']
    print(f"\n{'─'*50}")
    print(f"  📊 数据画像 — 三源合一")
    print(f"{'─'*50}")
    print(f"  💰 销售: {len(s):,}笔 | {s['日期'].nunique()}天 | GMV ¥{s['销售金额'].sum():,.0f}")
    if '渠道' in s.columns: print(f"     渠道: {s['渠道'].nunique()}个 | 品类: {s['品类'].nunique()}个")
    print(f"  📣 投放: {len(m):,}条 | 花费 ¥{m['花费'].sum():,.0f} | ROAS {m['销售金额'].sum()/m['花费'].sum():.1f}" if '花费' in m.columns else "")
    print(f"  📦 库存: {len(sk)}SKU | {sk['仓库'].nunique()}仓 | 库存 ¥{(sk['当前库存']*sk['单位成本']).sum()/10000:.1f}万")
    print(f"  🕐 时间: {s['日期'].min().date()} ~ {s['日期'].max().date()}")
    print(f"{'─'*50}\n")
    kpi, y, d0, w0, gmv0, ord0, profit0, margin0, refund_rate0, wow, roas0, spend0, low_stock, urgent = compute_kpis(dfs)
    charts = make_charts(dfs, y, w0)
    insights = make_insights(kpi, wow, low_stock, refund_rate0)
    html = build_html(cfg, kpi, charts, insights, y, gmv0, ord0, profit0, margin0, refund_rate0, wow, roas0, spend0, low_stock, urgent)

    out_dir = output_dir or os.path.join(ROOT, 'output', 'reports')
    os.makedirs(out_dir, exist_ok=True)
    fname = f"boss_report_{y.strftime('%Y%m%d')}_{datetime.now().strftime('%H%M%S')}.html"
    path = os.path.join(out_dir, fname)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'✅ 老板日报: {path} ({os.path.getsize(path):,}B)')
    print(f'   GMV={_fmt(gmv0,"money")} | 毛利={_fmt(profit0,"money")}({margin0:.1f}%) | ROAS={roas0:.1f} | 低库存={low_stock} | 周同比={wow:+.1f}%')
    # 审核
    from report_auditor import audit, print_audit
    with open(path, encoding='utf-8') as f: html = f.read()
    sources = {'sales': pd.read_csv(sales_path, encoding='utf-8-sig'),
              'marketing': pd.read_csv(marketing_path, encoding='utf-8-sig'),
              'sku': pd.read_csv(sku_path, encoding='utf-8-sig'),
              'outbound': pd.read_csv(outbound_path, encoding='utf-8-sig')}
    ar = audit(sources, html)
    print_audit(ar, f'销售+投放+SKU+出库', path)
    return path

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--sales', required=True); p.add_argument('--marketing', required=True)
    p.add_argument('--sku', required=True); p.add_argument('--outbound', required=True)
    p.add_argument('--output-dir', default=None)
    a = p.parse_args()
    path = generate(a.sales, a.marketing, a.sku, a.outbound, a.output_dir)
    os.system(f"open '{path}'")
    os.system(f"ln -sf '{path}' ~/Desktop/老板日报.html")
