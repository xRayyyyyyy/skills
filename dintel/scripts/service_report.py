"""
客服日报生成器 — 独立脚本
用法: python3 scripts/service_report.py --data assets/example_data/zara_transactions.csv
"""
import pandas as pd, numpy as np, os, sys, argparse, yaml
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = ['#6a3093','#a044ff','#EF4444','#F59E0B','#10B981','#2563eb']

def load_config():
    with open(os.path.join(ROOT, 'references', 'roles', 'service.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)

def load_data(path):
    df = pd.read_csv(path, encoding='utf-8-sig')
    from data_cleaner import clean_dataframe, print_report
    df, report = clean_dataframe(df)
    print_report(report)
    df['日期'] = pd.to_datetime(df['date'] if 'date' in df.columns else df.columns[0])
    alias = {'渠道':'channel','品类':'category','销售金额':'total_amount','退款金额':'refund_amount',
             '订单号':'order_id','数量':'quantity','区域':'region','UV':'uv','是否新客':'是否新客'}
    for t, src in alias.items():
        if t not in df.columns and src in df.columns:
            df = df.rename(columns={src: t})
    return df

def _fmt(val, fmt):
    if fmt == 'money': return f'¥{val/10000:.1f}万' if abs(val)>=10000 else f'¥{val:,.0f}'
    if fmt == 'number': return f'{val:,}'
    if fmt == 'percent': return f'{val:.1f}%'
    if fmt == 'percent_delta': return f'{val:+.1f}%'
    return str(val)

# ═══════════════ KPI ═══════════════

def compute_kpis(df):
    y = df['日期'].max()
    d0, d1 = df[df['日期']==y], df[df['日期']==y-pd.Timedelta(days=1)]
    w0 = df[df['日期']>=y-pd.Timedelta(days=7)]
    w1 = df[(df['日期']>=y-pd.Timedelta(days=14))&(df['日期']<y-pd.Timedelta(days=7))]

    gmv0 = d0['销售金额'].sum(); ord0 = len(d0)
    refund0 = d0['退款金额'].sum() if '退款金额' in d0.columns else 0
    refund_rate0 = refund0/gmv0*100 if gmv0>0 else 0
    gmv1 = d1['销售金额'].sum(); refund1 = d1['退款金额'].sum() if '退款金额' in d1.columns else 0
    refund_rate1 = refund1/gmv1*100 if gmv1>0 else 0

    aov0 = gmv0/ord0 if ord0>0 else 0
    w_refund = w0['退款金额'].sum() if '退款金额' in w0.columns else 0
    w_refund_p = w1['退款金额'].sum() if '退款金额' in w1.columns else 0
    refund_trend = (w_refund-w_refund_p)/w_refund_p*100 if w_refund_p>0 else 0

    # Refund by channel
    ch_refund = d0.groupby('渠道').agg(gmv=('销售金额','sum'),refund=('退款金额','sum')).reset_index() if '渠道' in d0.columns and '退款金额' in d0.columns else pd.DataFrame()
    if not ch_refund.empty:
        ch_refund['rate'] = (ch_refund['refund']/ch_refund['gmv']*100).round(1)
        worst_ch = ch_refund.sort_values('rate', ascending=False).iloc[0]
    else:
        worst_ch = None

    def _k(val, prev):
        d = ((val-prev)/prev*100) if prev else 0
        return dict(value=val, delta=d)

    return {
        'refund_rate': _k(refund_rate0, refund_rate1), 'refund_amount': _k(refund0, refund1),
        'gmv': _k(gmv0, gmv1), 'orders': _k(ord0, len(d1)),
        'aov': _k(aov0, gmv1/len(d1) if len(d1)>0 else 0),
        'refund_trend': dict(value=refund_trend, delta=0),
    }, y, d0, w0, w1, gmv0, ord0, refund0, refund_rate0, aov0, ch_refund, worst_ch

# ═══════════════ CHARTS ═══════════════

def make_charts(df, d0, y, w0, ch_refund):
    ch = {}
    yd = y.strftime('%m-%d')

    # 1. 渠道退款率
    if not ch_refund.empty:
        colors1 = ['#EF4444','#F59E0B','#a044ff','#6a3093','#2563eb','#10B981'][:len(ch_refund)]
        fig = go.Figure(go.Bar(x=ch_refund['渠道'], y=ch_refund['rate'],
            text=[f'{v}%' for v in ch_refund['rate']], textposition='outside',
            marker_color=colors1))
        fig.update_layout(template='plotly_white', height=350, margin=dict(l=20,r=20,t=10,b=20),
            yaxis_title='退款率（%）')
        ch['channel_refund'] = fig

    # 2. 每日退款趋势
    daily = df.groupby('日期').agg(gmv=('销售金额','sum'),refund=('退款金额','sum')).reset_index() if '退款金额' in df.columns else df.groupby('日期').agg(gmv=('销售金额','sum')).reset_index()
    if 'refund' in daily.columns:
        daily['refund_rate'] = (daily['refund']/daily['gmv']*100).round(2)
        daily['refund_w'] = daily['refund']/10000
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_trace(go.Scatter(x=daily['日期'], y=daily['refund_w'], mode='lines+markers',
            fill='tozeroy', fillcolor='rgba(106,48,147,0.08)', line=dict(color=C[0], width=2.5),
            marker=dict(size=6), name='退款金额'), secondary_y=False)
        fig.add_trace(go.Scatter(x=daily['日期'], y=daily['refund_rate'], mode='lines+markers',
            line=dict(color=C[2], width=2, dash='dot'), marker=dict(size=6), name='退款率'), secondary_y=True)
        fig.update_yaxes(title_text='退款金额（万元）', secondary_y=False)
        fig.update_yaxes(title_text='退款率（%）', secondary_y=True)
        fig.update_layout(template='plotly_white', height=360, margin=dict(l=20,r=20,t=10,b=20),
            legend=dict(orientation='h',y=1.12), hovermode='x unified')
        ch['daily_refund'] = fig

    # 3. 渠道 GMV vs 退款率
    if not ch_refund.empty:
        fig = go.Figure()
        colors2 = ['#2563eb','#10B981','#F59E0B','#8B5CF6','#EF4444','#06B6D4'][:len(ch_refund)]
        fig.add_trace(go.Bar(x=ch_refund['渠道'], y=ch_refund['gmv']/10000,
            text=[f'{v/10000:.1f}万' for v in ch_refund['gmv']], textposition='outside',
            marker_color=colors2, name='GMV', opacity=0.7))
        fig.add_trace(go.Scatter(x=ch_refund['渠道'], y=ch_refund['rate'],
            mode='lines+markers+text', text=[f'{v}%' for v in ch_refund['rate']],
            textposition='top center', marker=dict(color=C[2], size=10),
            line=dict(width=2.5), name='退款率', yaxis='y2'))
        fig.update_layout(template='plotly_white', height=350, margin=dict(l=20,r=20,t=10,b=20),
            yaxis=dict(title='GMV（万元）'), yaxis2=dict(title='退款率（%）', overlaying='y', side='right'),
            legend=dict(orientation='h',y=1.12))
        ch['gmv_refund'] = fig

    # 4. 品类退款分析
    if '品类' in d0.columns and '退款金额' in d0.columns:
        cat_r = d0.groupby('品类').agg(gmv=('销售金额','sum'),refund=('退款金额','sum')).reset_index()
        cat_r['rate'] = (cat_r['refund']/cat_r['gmv']*100).round(1)
        cat_r = cat_r.sort_values('rate', ascending=False)
        colors3 = ['#F59E0B','#EF4444','#a044ff','#2563eb','#10B981','#6a3093','#06B6D4','#EC4899'][:len(cat_r)]
        fig = go.Figure(go.Bar(x=cat_r['品类'], y=cat_r['rate'],
            text=[f'{v}%' for v in cat_r['rate']], textposition='outside',
            marker_color=colors3))
        fig.update_layout(template='plotly_white', height=320, margin=dict(l=20,r=20,t=10,b=20),
            yaxis_title='退款率（%）')
        ch['category_refund'] = fig

    # 5. 退款金额段
    if '退款金额' in d0.columns:
        refund_only = d0[d0['退款金额']>0]
        if len(refund_only) > 0:
            bins = [0, 10, 50, 200, 999999]
            labels = ['<¥10','¥10-50','¥50-200','>¥200']
            refund_only['金额段'] = pd.cut(refund_only['退款金额'], bins=bins, labels=labels)
            seg = refund_only.groupby('金额段', observed=False)['退款金额'].count()
            fig = go.Figure(go.Pie(labels=seg.index, values=seg.values, hole=0.4,
                marker_colors=C[:len(seg)], texttemplate='%{value}笔<br>%{percent:.0%}', textposition='inside'))
            fig.update_layout(template='plotly_white', height=340, margin=dict(l=20,r=20,t=10,b=20))
            ch['refund_segment'] = fig

    return ch

# ═══════════════ TABLE ═══════════════

def make_table(d0):
    rows = []
    if '渠道' not in d0.columns or '退款金额' not in d0.columns:
        return rows
    for ch in d0['渠道'].unique():
        cd = d0[d0['渠道']==ch]
        gmv = cd['销售金额'].sum(); refund = cd['退款金额'].sum()
        rr = refund/gmv*100 if gmv>0 else 0
        refund_orders = (cd['退款金额']>0).sum()
        rows.append(dict(ch=ch, gmv=gmv, orders=len(cd), refund=refund, rate=rr, refund_orders=refund_orders))
    return sorted(rows, key=lambda r: r['rate'], reverse=True)

# ═══════════════ INSIGHTS ═══════════════

def make_insights(kpi, ch_refund, worst_ch):
    items = []
    rr = kpi['refund_rate']['value']
    if rr > 5: items.append(dict(sev='critical', icon='🔴', text=f'退款率 {rr:.1f}% 严重超标，需立即审查售后流程'))
    elif rr > 3: items.append(dict(sev='warning', icon='🟡', text=f'退款率 {rr:.1f}% 偏高，建议关注退款原因'))
    else: items.append(dict(sev='info', icon='✅', text=f'退款率 {rr:.1f}% 正常'))

    if worst_ch is not None and worst_ch['rate'] > 3:
        items.append(dict(sev='warning', icon='⚠️', text=f"「{worst_ch['渠道']}」退款率最高 {worst_ch['rate']}%，需排查"))

    rt = kpi['refund_trend']['value']
    if rt > 30: items.append(dict(sev='critical', icon='🔴', text=f'近7天退款金额飙升 +{rt:.0f}%'))
    elif rt < -20: items.append(dict(sev='info', icon='🟢', text=f'近7天退款金额下降 {abs(rt):.0f}%'))

    return items

# ═══════════════ HTML ═══════════════

def build_html(cfg, kpi, charts, table, insights, y, gmv0, ord0, refund0, refund_rate0, aov0):
    role = cfg['role']
    ds = y.strftime('%Y年%m月%d日'); yd = y.strftime('%m-%d')

    cards_data = [
        ('🔄','退款率',_fmt(refund_rate0,'percent'),kpi['refund_rate']['delta'],'dod'),
        ('💸','退款金额',_fmt(refund0,'money'),kpi['refund_amount']['delta'],'dod'),
        ('💰','GMV',_fmt(gmv0,'money'),kpi['gmv']['delta'],'dod'),
        ('📦','订单数',_fmt(ord0,'number'),kpi['orders']['delta'],'dod'),
        ('🛒','客单价',_fmt(aov0,'money'),kpi['aov']['delta'],'dod'),
        ('📈','退款趋势',_fmt(kpi['refund_trend']['value'],'percent_delta'),0,'wow'),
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
        titles = {'channel_refund':f'渠道退款率（{yd}）','daily_refund':f'每日退款趋势（{yd}）',
                  'gmv_refund':f'渠道 GMV & 退款率（{yd}）','category_refund':f'品类退款率（{yd}）',
                  'refund_segment':f'退款金额分布（{yd}）'}
        panels += f'<div class="chart-section"><h3>{titles.get(cid, cid)}</h3>{fig.to_html(full_html=False, include_plotlyjs=False)}</div>\n'

    tbl_rows = ''
    for r in table:
        dc, dsym = ('tag-up','↑') if r['rate']>3 else ('tag-down','↓')
        tbl_rows += f'<tr><td><strong>{r["ch"]}</strong></td><td>¥{r["gmv"]:,.0f}</td><td>{r["orders"]}</td><td>¥{r["refund"]:,.0f}</td><td>{r["rate"]:.1f}%</td><td>{r["refund_orders"]}</td><td><span class="tag {dc}">{dsym}{r["rate"]:.1f}%</span></td></tr>\n'

    summary = f'昨日退款率 {refund_rate0:.1f}%，退款金额 {_fmt(refund0,"money")}。{"⚠️ 需关注" if refund_rate0>3 else "售后质量正常"}。'

    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{role["icon"]} {role["name"]} — {ds}</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--text:#1a1a2e;--muted:#888;--green:#10B981;--red:#EF4444;--orange:#F59E0B;--border:#e5e7eb;--shadow:0 2px 8px rgba(0,0,0,.05)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);padding:24px}}
.container{{max-width:1280px;margin:0 auto}}
.header{{background:linear-gradient(135deg,{role['header_gradient'][0]},{role['header_gradient'][1]});color:white;padding:28px 36px;border-radius:14px;margin-bottom:20px}}
.header h1{{font-size:26px;margin-bottom:6px}}
.header .meta{{font-size:13px;opacity:.75;margin-top:4px}}
.header .summary{{font-size:14px;margin-top:10px;padding:10px 16px;background:rgba(255,255,255,.12);border-radius:8px}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}}
.kpi-card{{background:var(--card);border-radius:12px;padding:16px 20px;box-shadow:var(--shadow);border-left:4px solid '#6a3093'}}
.kpi-card:nth-child(1){{border-left-color:'#6a3093'}}.kpi-card:nth-child(2){{border-left-color:'#a044ff'}}.kpi-card:nth-child(3){{border-left-color:'#2563eb'}}
.kpi-card:nth-child(4){{border-left-color:'#F59E0B'}}.kpi-card:nth-child(5){{border-left-color:'#10B981'}}.kpi-card:nth-child(6){{border-left-color:'#8B5CF6'}}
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
.table-wrap{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{background:#f8f9fc;padding:10px 12px;text-align:left;font-weight:600;color:#555;border-bottom:2px solid #eef0f5}}
td{{padding:9px 12px;border-bottom:1px solid #f0f1f5}}tr:hover td{{background:#fafbfd}}
.tag{{display:inline-block;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:600}}
.tag-up{{background:#e6f9ed;color:var(--green)}}.tag-down{{background:#ffeaea;color:var(--red)}}
.footer{{text-align:center;padding:20px;color:#bbb;font-size:12px}}
</style></head><body><div class="container">
<div class="header"><h1>{role['icon']} {role['name']} — {ds}</h1>
<div class="meta">📅 {yd} &nbsp;|&nbsp; 🕐 生成于 {datetime.now().strftime('%H:%M')}</div>
<div class="summary">💡 {summary}</div></div>
<div class="kpi-grid">{cards}</div>
<div class="insights-grid">{ins_html}</div>
<script src="https://cdn.plot.ly/plotly-3.6.0.min.js"></script>
{panels}
{f'<div class="chart-section"><h3>📋 渠道退款明细（{yd}）</h3><div class="table-wrap"><table><tr><th>渠道</th><th>GMV</th><th>订单</th><th>退款金额</th><th>退款率</th><th>退款订单</th><th>评级</th></tr>{tbl_rows}</table></div></div>' if table else ''}
<div class="footer">数智智能体 · 客服日报 · {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
</div></body></html>'''
    return html

# ═══════════════ MAIN ═══════════════

def generate(data_path, output_dir=None):
    cfg = load_config()
    df = load_data(data_path)
    # 数据画像
    print(f"\n{'─'*50}")
    print(f"  📊 数据画像 — 售后数据")
    print(f"{'─'*50}")
    ref = df['退款金额'].sum() if '退款金额' in df.columns else 0
    print(f"  🔍 渠道: {df['渠道'].nunique()}个 | 品类: {df['品类'].nunique()}个" if '渠道' in df.columns else "")
    print(f"  📈 GMV: ¥{df['销售金额'].sum():,.0f} | 退款: ¥{ref:,.0f} | 退款率: {ref/df['销售金额'].sum()*100:.2f}%")
    print(f"  🕐 时间: {df['日期'].min().date()} ~ {df['日期'].max().date()} ({df['日期'].nunique()}天)")
    print(f"{'─'*50}\n")
    kpi, y, d0, w0, w1, gmv0, ord0, refund0, refund_rate0, aov0, ch_refund, worst_ch = compute_kpis(df)
    charts = make_charts(df, d0, y, w0, ch_refund)
    table = make_table(d0)
    insights = make_insights(kpi, ch_refund, worst_ch)
    html = build_html(cfg, kpi, charts, table, insights, y, gmv0, ord0, refund0, refund_rate0, aov0)

    out_dir = output_dir or os.path.join(ROOT, 'output', 'reports')
    os.makedirs(out_dir, exist_ok=True)
    fname = f"service_report_{y.strftime('%Y%m%d')}_{datetime.now().strftime('%H%M%S')}.html"
    path = os.path.join(out_dir, fname)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'✅ 客服日报: {path} ({os.path.getsize(path):,}B)')
    print(f'   退款率={refund_rate0:.1f}% | 退款金额={_fmt(refund0,"money")} | GMV={_fmt(gmv0,"money")}')
    # 审核
    from report_auditor import audit, print_audit
    with open(path, encoding='utf-8') as f: html = f.read()
    ar = audit(pd.read_csv(data_path, encoding='utf-8-sig'), html)
    print_audit(ar, data_path, path)
    return path

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--data', required=True)
    p.add_argument('--output-dir', default=None)
    a = p.parse_args()
    path = generate(a.data, a.output_dir)
    os.system(f"open '{path}'")
    os.system(f"ln -sf '{path}' ~/Desktop/客服日报.html")
