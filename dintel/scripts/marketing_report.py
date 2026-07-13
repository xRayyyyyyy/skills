"""
投放日报生成器 — 独立脚本
用法: python3 scripts/marketing_report.py --data assets/example_data/zara_marketing.csv
"""
import pandas as pd, numpy as np, os, sys, argparse, yaml
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = ['#f12711','#f5af19','#2563eb','#10B981','#8B5CF6','#EF4444']

def load_config():
    with open(os.path.join(ROOT, 'references', 'roles', 'marketing.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)

def load_data(path):
    df = pd.read_csv(path, encoding='utf-8-sig')
    from data_cleaner import clean_dataframe, print_report
    df, report = clean_dataframe(df)
    print_report(report)
    df['日期'] = pd.to_datetime(df['date'] if 'date' in df.columns else df.columns[0])
    # Column mapping
    alias = {'渠道':'投放渠道','品类':'投放品类','销售金额':'转化GMV','订单数':'转化订单',
             '花费':'花费','曝光量':'uv','点击量':'点击量','新客数':'新客数',
             '投放目标':'投放目标','素材类型':'素材类型','区域':'region'}
    for target, src in alias.items():
        if target not in df.columns and src in df.columns:
            df = df.rename(columns={src: target})
    return df

def _fmt(val, fmt):
    if fmt == 'money':
        return f'¥{val/10000:.1f}万' if abs(val)>=10000 else f'¥{val:,.0f}'
    if fmt == 'number': return f'{val:,}'
    if fmt == 'percent': return f'{val:.1f}%'
    if fmt == 'percent_delta': return f'{val:+.1f}%'
    return str(val)

# ═══════════════ KPI ════════════════

def compute_kpis(df):
    y = df['日期'].max()
    d0, d1 = df[df['日期']==y], df[df['日期']==y-pd.Timedelta(days=1)]
    w0 = df[df['日期']>=y-pd.Timedelta(days=7)]
    w1 = df[(df['日期']>=y-pd.Timedelta(days=14))&(df['日期']<y-pd.Timedelta(days=7))]

    spend0, spend1 = d0['花费'].sum(), d1['花费'].sum()
    gmv0, gmv1 = d0['销售金额'].sum(), d1['销售金额'].sum()
    ord0, ord1 = d0['订单数'].sum(), d1['订单数'].sum()
    new0, new1 = d0['新客数'].sum(), d1['新客数'].sum()
    imp0 = d0['曝光量'].sum(); click0 = d0['点击量'].sum()

    roas0 = gmv0/spend0 if spend0>0 else 0
    roas1 = gmv1/spend1 if spend1>0 else 0
    cpa0 = spend0/new0 if new0>0 else 0
    cpa1 = spend1/new1 if new1>0 else 0
    ctr0 = click0/imp0*100 if imp0>0 else 0

    w_gmv = w0['销售金额'].sum(); w_spend = w0['花费'].sum()
    w_gmv_p = w1['销售金额'].sum()
    wow = (w_gmv-w_gmv_p)/w_gmv_p*100 if w_gmv_p>0 else 0
    w_roas = w_gmv/w_spend if w_spend>0 else 0

    def _k(val, prev):
        d = ((val-prev)/prev*100) if prev else 0
        return dict(value=val, prev=prev, delta=d)

    return {
        'roas': _k(roas0, roas1), 'spend': _k(spend0, spend1),
        'gmv': _k(gmv0, gmv1), 'cpa': _k(cpa0, cpa1),
        'orders': _k(ord0, ord1), 'new_customers': _k(new0, new1),
        'ctr': dict(value=ctr0, prev=0, delta=0),
        'wow': _k(wow, 0), 'w_roas': dict(value=w_roas, prev=0, delta=0),
    }, d0, y, w0, w1, spend0, gmv0, ord0, new0, roas0, cpa0, ctr0, wow

# ═══════════════ CHARTS ═══════════════

def make_charts(df, d0, y, w0):
    ch = {}
    # 1. 渠道 ROAS 对比
    grp = d0.groupby('渠道').agg(spend=('花费','sum'), gmv=('销售金额','sum'), new=('新客数','sum'),
                                  imp=('曝光量','sum'), click=('点击量','sum')).reset_index()
    grp['roas'] = (grp['gmv']/grp['spend']).round(1); grp['cpa'] = (grp['spend']/grp['new'].replace(0,1)).round(0)
    grp = grp.sort_values('roas', ascending=False)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(x=grp['渠道'], y=grp['roas'], text=grp['roas'].values,
        textposition='outside', marker_color=[C[i%len(C)] for i in range(len(grp))], name='ROAS'), secondary_y=False)
    fig.add_trace(go.Scatter(x=grp['渠道'], y=grp['cpa'], mode='lines+markers+text',
        text=[f'¥{v:.0f}' for v in grp['cpa']], textposition='top center',
        marker=dict(color='#EF4444', size=10), line=dict(width=2.5), name='CPA'), secondary_y=True)
    fig.update_yaxes(title_text='ROAS', secondary_y=False); fig.update_yaxes(title_text='CPA（元）', secondary_y=True)
    fig.update_layout(template='plotly_white', height=380, margin=dict(l=20,r=20,t=10,b=20), legend=dict(orientation='h',y=1.12))
    ch['channel_roas'] = fig

    # 2. 每日花费 & ROAS 趋势
    daily = df.groupby('日期').agg(spend=('花费','sum'), gmv=('销售金额','sum')).reset_index()
    daily['roas'] = (daily['gmv']/daily['spend']).round(1); daily['spend_w'] = daily['spend']/10000
    events = {}
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=daily['日期'], y=daily['spend_w'], mode='lines+markers',
        fill='tozeroy', fillcolor='rgba(241,39,17,0.08)', line=dict(color=C[0], width=2.5),
        marker=dict(size=8), name='花费'), secondary_y=False)
    fig.add_trace(go.Scatter(x=daily['日期'], y=daily['roas'], mode='lines+markers',
        line=dict(color=C[3], width=2, dash='dot'), marker=dict(size=6), name='ROAS'), secondary_y=True)
    fig.update_yaxes(title_text='花费（万元）', secondary_y=False)
    fig.update_yaxes(title_text='ROAS', secondary_y=True)
    fig.update_layout(template='plotly_white', height=380, margin=dict(l=20,r=20,t=10,b=20),
        legend=dict(orientation='h',y=1.12), hovermode='x unified')
    ch['daily_trend'] = fig

    # 3. 投放目标饼图
    goal = d0.groupby('投放目标')['花费'].sum()
    fig = go.Figure(go.Pie(labels=goal.index, values=goal.values, hole=0.4,
        marker_colors=C[:len(goal)], texttemplate='%{percent:.1%}', textposition='inside'))
    fig.update_layout(template='plotly_white', height=350, margin=dict(l=20,r=20,t=10,b=20))
    ch['goal_pie'] = fig

    # 4. 渠道新客 CPA
    grp = grp.sort_values('cpa')
    fig = go.Figure(go.Bar(x=grp['cpa'].values, y=grp['渠道'].values, orientation='h',
        text=[f'¥{v:.0f}' for v in grp['cpa']], textposition='outside', marker_color=C[2]))
    fig.update_layout(template='plotly_white', height=320, margin=dict(l=20,r=30,t=10,b=20), xaxis_title='CPA（元/新客）')
    ch['cpa_bar'] = fig

    # 5. 周 ROAS 趋势
    if '投放品类' in df.columns or '品类' in df.columns:
        cat_col = '品类' if '品类' in df.columns else '投放品类'
        grp = w0.groupby(cat_col).agg(spend=('花费','sum'), gmv=('销售金额','sum')).reset_index()
        grp['roas'] = (grp['gmv']/grp['spend']).round(1)
        grp = grp.sort_values('roas', ascending=False)
        colors = ['#f12711','#f5af19','#2563eb','#10B981','#8B5CF6','#EF4444','#EC4899','#6366F1'][:len(grp)]
        fig = go.Figure(go.Bar(x=grp[cat_col], y=grp['roas'], text=grp['roas'].values,
            textposition='outside', marker_color=colors))
        fig.update_layout(template='plotly_white', height=320, margin=dict(l=20,r=20,t=10,b=20), yaxis_title='ROAS')
        ch['category_roas'] = fig

    return ch

# ═══════════════ TABLE ═══════════════

def make_table(d0):
    rows = []
    for ch in d0['渠道'].unique():
        cd = d0[d0['渠道']==ch]
        s, g = cd['花费'].sum(), cd['销售金额'].sum()
        new = cd['新客数'].sum()
        rows.append(dict(ch=ch, spend=s, gmv=g, roas=round(g/s,1) if s>0 else 0,
            cpa=round(s/new,0) if new>0 else 0, new=new,
            orders=int(cd['订单数'].sum()),
            ctr=round(cd['点击量'].sum()/cd['曝光量'].sum()*100,1) if cd['曝光量'].sum()>0 else 0))
    return sorted(rows, key=lambda r: r['roas'], reverse=True)

# ═══════════════ INSIGHTS ═══════════════

def make_insights(kpi, d0, wow):
    items = []
    # Best ROAS
    ch_roas = d0.groupby('渠道').apply(lambda x: x['销售金额'].sum()/x['花费'].sum() if x['花费'].sum()>0 else 0)
    best = ch_roas.idxmax()
    items.append(dict(sev='info', icon='🏆', text=f"最佳ROAS「{best}」{ch_roas[best]:.1f}，每花¥1赚¥{ch_roas[best]:.1f}"))
    # Worst CPA
    ch_cpa = d0.groupby('渠道').apply(lambda x: x['花费'].sum()/x['新客数'].sum() if x['新客数'].sum()>0 else 99999)
    worst = ch_cpa.idxmax()
    if ch_cpa[worst] > 500:
        items.append(dict(sev='warning', icon='🟡', text=f"「{worst}」CPA ¥{ch_cpa[worst]:.0f}，获客成本偏高"))
    # WoW
    if wow > 20: items.append(dict(sev='info', icon='🟢', text=f"周同比GMV +{wow:.1f}%，投放效果提升"))
    elif wow < -10: items.append(dict(sev='critical', icon='🔴', text=f"周同比GMV {wow:.1f}%，投放效率下降"))
    # Spend efficiency
    spend_ratio = d0['花费'].sum() / d0['销售金额'].sum() * 100
    if spend_ratio > 50: items.append(dict(sev='warning', icon='⚠️', text=f"花费占GMV {spend_ratio:.0f}%，投放成本偏高"))
    return items

# ═══════════════ HTML ═══════════════

def build_html(cfg, kpi, charts, table, insights, y, spend0, gmv0, ord0, new0, roas0, cpa0, ctr0, wow):
    role = cfg['role']
    ds = y.strftime('%Y年%m月%d日'); yd = y.strftime('%m-%d')

    kpis = [
        ('💰','ROAS',f'{roas0:.1f}',kpi['roas']['delta'],'dod'),
        ('💸','总花费',_fmt(spend0,'money'),kpi['spend']['delta'],'dod'),
        ('💵','转化GMV',_fmt(gmv0,'money'),kpi['gmv']['delta'],'dod'),
        ('👤','CPA',_fmt(cpa0,'money'),kpi['cpa']['delta'],'dod'),
        ('🆕','新客数',_fmt(new0,'number'),kpi['new_customers']['delta'],'dod'),
        ('📦','转化订单',_fmt(ord0,'number'),kpi['orders']['delta'],'dod'),
        ('👁️','CTR',_fmt(ctr0,'percent'),0,''),
        ('📈','周同比',_fmt(wow,'percent_delta'),0,'wow'),
    ]
    cards = ''
    for icon, label, val, delta, compare in kpis:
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
    chart_titles = {
        'channel_roas': ('渠道 ROAS & CPA 对比', yd),
        'daily_trend': ('每日花费 & ROAS 趋势', f'{y.strftime("%m-%d")} ~ {yd}'),
        'goal_pie': ('投放目标占比', yd),
        'cpa_bar': ('渠道新客 CPA', yd),
        'category_roas': ('品类 ROAS', yd),
    }
    for cid, fig in charts.items():
        title, dr = chart_titles.get(cid, (cid, yd))
        panels += f'<div class="chart-section"><h3>{title}</h3><div class="chart-desc"><span class="date-range">（{dr}）</span></div>{fig.to_html(full_html=False, include_plotlyjs=False)}</div>\n'

    tbl_rows = ''
    for r in table:
        dc, dsym = ('tag-up','↑') if r['roas']>=3 else ('tag-down','↓')
        tbl_rows += f'<tr><td><strong>{r["ch"]}</strong></td><td>¥{r["spend"]:,.0f}</td><td>¥{r["gmv"]:,.0f}</td><td>{r["roas"]}</td><td>¥{r["cpa"]:,.0f}</td><td>{r["new"]}</td><td>{r["orders"]}</td><td>{r["ctr"]}%</td><td><span class="tag {dc}">{dsym}{r["roas"]}</span></td></tr>\n'

    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{role["icon"]} {role["name"]} — {ds}</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--text:#1a1a2e;--muted:#888;--green:#10B981;--red:#EF4444;--orange:#F59E0B;--border:#e5e7eb;--shadow:0 2px 8px rgba(0,0,0,.05)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);padding:24px;line-height:1.6}}
.container{{max-width:1280px;margin:0 auto}}
.header{{background:linear-gradient(135deg,{role['header_gradient'][0]},{role['header_gradient'][1]});color:white;padding:28px 36px;border-radius:14px;margin-bottom:20px}}
.header h1{{font-size:26px;margin-bottom:6px}}
.header .meta{{font-size:13px;opacity:.75;margin-top:4px}}
.header .summary{{font-size:14px;margin-top:10px;padding:10px 16px;background:rgba(255,255,255,.12);border-radius:8px;line-height:1.6}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}}
.kpi-card{{background:var(--card);border-radius:12px;padding:16px 20px;box-shadow:var(--shadow);border-left:4px solid var(--orange)}}
.kpi-card:nth-child(1){{border-left-color:'#f12711'}}.kpi-card:nth-child(2){{border-left-color:'#f5af19'}}.kpi-card:nth-child(3){{border-left-color:'#10B981'}}
.kpi-card:nth-child(4){{border-left-color:'#EF4444'}}.kpi-card:nth-child(5){{border-left-color:'#2563eb'}}
.kpi-card .label{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}}
.kpi-card .value-row{{display:flex;align-items:baseline;gap:8px;margin-top:4px}}
.kpi-card .value{{font-size:26px;font-weight:700}}
.kpi-card .delta{{font-size:13px;font-weight:600;padding:2px 8px;border-radius:4px}}
.kpi-card .delta.up{{color:var(--green);background:#e6f9ed}}
.kpi-card .delta.down{{color:var(--red);background:#ffeaea}}
.date-range{{font-size:10px;color:#bbb;font-weight:400;text-transform:none;letter-spacing:0;margin-left:4px}}
.chart-section{{background:var(--card);border-radius:12px;padding:18px 24px;margin-bottom:16px;box-shadow:var(--shadow)}}
.chart-section h3{{font-size:16px;margin-bottom:4px;color:#333}}
.chart-desc{{font-size:12px;color:var(--muted);margin-bottom:10px}}
.insights-grid{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:20px}}
@media(max-width:768px){{.insights-grid{{grid-template-columns:1fr}}}}
.insight-item{{display:flex;align-items:flex-start;gap:10px;padding:10px 14px;border-radius:8px;font-size:13px;line-height:1.5}}
.insight-item.critical{{background:#fff5f5;border:1px solid #fecaca}}
.insight-item.warning{{background:#fffbeb;border:1px solid #fde68a}}
.insight-item.info{{background:#f0fdf4;border:1px solid #bbf7d0}}
.insight-item .icon{{font-size:18px;flex-shrink:0;margin-top:1px}}
.table-wrap{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{background:#f8f9fc;padding:10px 12px;text-align:left;font-weight:600;color:#555;border-bottom:2px solid #eef0f5;white-space:nowrap}}
td{{padding:9px 12px;border-bottom:1px solid #f0f1f5}}tr:hover td{{background:#fafbfd}}
.tag{{display:inline-block;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:600}}
.tag-up{{background:#e6f9ed;color:var(--green)}}.tag-down{{background:#ffeaea;color:var(--red)}}
.footer{{text-align:center;padding:20px;color:#bbb;font-size:12px}}
</style></head><body><div class="container">
<div class="header"><h1>{role['icon']} {role['name']} — {ds}</h1>
<div class="meta">📅 数据日期：{yd} &nbsp;|&nbsp; 🕐 生成于 {datetime.now().strftime('%H:%M')}</div>
<div class="summary">💡 昨日花费 {_fmt(spend0,'money')}，ROAS {roas0:.1f}，转化GMV {_fmt(gmv0,'money')}，新客CPA {_fmt(cpa0,'money')}。{"周同比+"+str(round(wow,1))+"%，投放效果提升" if wow>0 else "周同比"+str(round(wow,1))+"%，需关注"}。</div></div>
<div class="kpi-grid">{cards}</div>
<div class="insights-grid">{ins_html}</div>
<script src="https://cdn.plot.ly/plotly-3.6.0.min.js"></script>
{panels}
<div class="chart-section"><h3>📋 渠道投放明细（{yd}）</h3><div class="table-wrap"><table>
<tr><th>渠道</th><th>花费</th><th>转化GMV</th><th>ROAS</th><th>CPA</th><th>新客</th><th>订单</th><th>CTR</th><th>评级</th></tr>
{tbl_rows}</table></div></div>
<div class="footer">数智智能体 · 投放日报 · {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
</div></body></html>'''
    return html

# ═══════════════ MAIN ═══════════════

def generate(data_path, output_dir=None):
    cfg = load_config()
    df = load_data(data_path)
    # 数据画像
    print(f"\n{'─'*50}")
    print(f"  📊 数据画像 — 投放数据")
    print(f"{'─'*50}")
    print(f"  🔍 投放渠道: {df['渠道'].nunique()}个" if '渠道' in df.columns else "")
    print(f"  🔍 投放目标: {df['投放目标'].nunique()}个 — {sorted(df['投放目标'].unique())}" if '投放目标' in df.columns else "")
    print(f"  📈 总花费: ¥{df['花费'].sum():,.0f} | 总转化GMV: ¥{df['销售金额'].sum():,.0f}")
    print(f"  📈 总ROAS: {df['销售金额'].sum()/df['花费'].sum():.1f} | 总新客: {df['新客数'].sum():,}")
    print(f"  🕐 时间: {df['日期'].min().date()} ~ {df['日期'].max().date()} ({df['日期'].nunique()}天)")
    print(f"{'─'*50}\n")
    kpi, d0, y, w0, w1, spend0, gmv0, ord0, new0, roas0, cpa0, ctr0, wow = compute_kpis(df)
    charts = make_charts(df, d0, y, w0)
    table = make_table(d0)
    insights = make_insights(kpi, d0, wow)
    html = build_html(cfg, kpi, charts, table, insights, y, spend0, gmv0, ord0, new0, roas0, cpa0, ctr0, wow)

    out_dir = output_dir or os.path.join(ROOT, 'output', 'reports')
    os.makedirs(out_dir, exist_ok=True)
    fname = f"marketing_report_{y.strftime('%Y%m%d')}_{datetime.now().strftime('%H%M%S')}.html"
    path = os.path.join(out_dir, fname)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'✅ 投放日报: {path} ({os.path.getsize(path):,}B)')
    print(f'   ROAS={roas0:.1f} | 花费={_fmt(spend0,"money")} | GMV={_fmt(gmv0,"money")} | CPA={_fmt(cpa0,"money")} | CTR={ctr0:.1f}%')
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
    os.system(f"ln -sf '{path}' ~/Desktop/投放日报.html")
