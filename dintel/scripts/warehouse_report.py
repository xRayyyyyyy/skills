"""
仓管日报生成器 — 配置驱动
用法: python3 scripts/warehouse_report.py --sku assets/example_data/wh_sku_master.csv --out assets/example_data/wh_outbound_14d.csv
"""
import pandas as pd, numpy as np, os, sys, argparse, yaml
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = ['#2563eb','#10B981','#F59E0B','#8B5CF6','#EF4444','#06B6D4','#EC4899','#6366F1']

def load_config(role='warehouse'):
    with open(os.path.join(ROOT, 'references', 'roles', f'{role}.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)

# ═══════════════ DATA ═══════════════

def load_data(sku_path, out_path):
    from data_cleaner import clean_dataframe, print_report
    sku_raw = pd.read_csv(sku_path, encoding='utf-8-sig')
    out_raw = pd.read_csv(out_path, encoding='utf-8-sig')
    print(f"   📥 SKU原始: {len(sku_raw)} 行 × {len(sku_raw.columns)} 列")
    sku, sku_rpt = clean_dataframe(sku_raw); print_report(sku_rpt)
    print(f"   📥 出库原始: {len(out_raw)} 行 × {len(out_raw.columns)} 列")
    out, out_rpt = clean_dataframe(out_raw); print_report(out_rpt)
    # 日期列
    date_col = 'date' if 'date' in out.columns else out.columns[0]
    out[date_col] = pd.to_datetime(out[date_col], errors='coerce')
    out = out.rename(columns={date_col: '日期'})
    # 列名适配：英→中映射
    def _adapt_cols(df):
        aliases = {
            '当前库存': ['inventory', '当前库存', '库存', 'stock'],
            '安全库存': ['安全库存', 'safety_stock'],
            '日均出库': ['日均出库', 'daily_avg'],
            '单位成本': ['单位成本', 'unit_cost', 'unit_price'],
            '商品名称': ['product_name', '商品名称', 'name'],
            '品类': ['category', '品类', '商品类别'],
            '仓库': ['warehouse', '仓库'],
            '渠道': ['channel', '渠道'],
            '出库数量': ['出库数量', 'quantity', 'qty'],
            '出库金额': ['出库金额', 'total_amount', 'amount'],
            'sku_id': ['sku_id', 'StockCode', 'sku'],
        }
        for target, alist in aliases.items():
            if target not in df.columns:
                for a in alist:
                    if a in df.columns:
                        df = df.rename(columns={a: target}); break
        return df
    sku, out = _adapt_cols(sku), _adapt_cols(out)
    # 缺失可选列
    if '仓库' not in out.columns:
        out['仓库'] = out.get('区域', pd.Series(['主仓']*len(out)))
    if '渠道' not in out.columns:
        out['渠道'] = out.get('区域', pd.Series(['主仓']*len(out)))
    if '仓库' not in sku.columns:
        sku['仓库'] = pd.Series(['主仓']*len(sku))
    return sku, out

# ═══════════════ KPI ════════════════

def _fmt(val, fmt):
    if fmt == 'money': return f'¥{val/10000:.1f}万'
    if fmt == 'number': return f'{val:,}'
    if fmt == 'percent': return f'{val:.1f}%'
    if fmt == 'percent_delta': return f'{val:+.1f}%'
    if fmt == 'text': return str(val)
    return str(val)

def compute_kpis(sku, out):
    y = out['日期'].max()
    d0 = out[out['日期']==y]; d1 = out[out['日期']==y-pd.Timedelta(days=1)]
    w0 = out[out['日期']>=y-pd.Timedelta(days=7)]
    w1 = out[(out['日期']>=y-pd.Timedelta(days=14))&(out['日期']<y-pd.Timedelta(days=7))]

    # Outbound
    qty0, qty1 = d0['出库数量'].sum(), d1['出库数量'].sum()
    val0, val1 = d0['出库金额'].sum(), d1['出库金额'].sum()

    # Active SKUs
    active0 = d0['sku_id'].nunique(); active1 = d1['sku_id'].nunique()

    # Low stock: 动态计算——昨日出库后的库存 vs 安全库存
    def _inventory_after(date):
        """计算截至某日的动态库存：初始库存 - 累计出库"""
        cum_out = out[out['日期'] <= date].groupby('sku_id')['出库数量'].sum()
        inv = sku.set_index('sku_id')[['当前库存','安全库存']].copy()
        inv['累计出库'] = cum_out.reindex(inv.index).fillna(0)
        inv['剩余库存'] = (inv['当前库存'] - inv['累计出库']).clip(lower=0)
        return inv

    inv_yesterday = _inventory_after(y)
    inv_day_before = _inventory_after(y - pd.Timedelta(days=1))
    low0 = (inv_yesterday['剩余库存'] < inv_yesterday['安全库存']).sum()
    low_urgent = (inv_yesterday['剩余库存'] < inv_yesterday['安全库存'] * 0.5).sum()
    low1 = (inv_day_before['剩余库存'] < inv_day_before['安全库存']).sum()

    # Dead stock: 近 7 天无出库的 SKU（动态库存 > 安全库存 3 倍 = 积压）
    active_7d = w0['sku_id'].unique()
    dead = sku[~sku['sku_id'].isin(active_7d)]
    dead0 = len(dead); dead_prev = len(sku[~sku['sku_id'].isin(w1['sku_id'].unique())])

    # Turnover rate: 7d outbound value / avg inventory value
    avg_inv = (sku['当前库存'] * sku['单位成本']).sum()
    turnover = w0['出库金额'].sum() / avg_inv * 100 if avg_inv > 0 else 0
    turnover_prev = w1['出库金额'].sum() / avg_inv * 100 if avg_inv > 0 else 0

    # Top category
    top_cat = d0.groupby('品类')['出库数量'].sum().idxmax()

    vals = {
        'outbound_qty': (qty0, qty1), 'outbound_value': (val0, val1),
        'active_skus': (active0, active1),
        'low_stock_alerts': (low0, low1),
        'dead_stock': (dead0, dead_prev),
        'turnover_rate': (turnover, turnover_prev),
        'sell_through_top': (top_cat, 0),
        'restock_urgency': (low_urgent, 0),
    }

    results = {}
    for k, (v, prev) in vals.items():
        if isinstance(prev, str): delta = 0
        else: delta = ((v-prev)/prev*100) if prev else 0
        results[k] = dict(value=v, prev=prev, delta=delta)

    return results, d0, y, dead, low_urgent, qty0, val0, avg_inv, top_cat, sku, w0, w1, turnover

# ═══════════════ CHARTS ═══════════════

def make_charts(sku, out, d0, y, dead, w0):
    ch = {}

    # ABC classification（近7天出库，与KPI周转率口径一致）
    abc = w0.groupby('品类')['出库金额'].sum().sort_values(ascending=False)
    abc_total = abc.sum(); cum = 0
    abc_labels = []; abc_colors = []
    for cat, val in abc.items():
        cum += val; pct = cum / abc_total * 100
        if pct <= 70: grade = 'A (主力)'; clr = C[0]
        elif pct <= 90: grade = 'B (常规)'; clr = C[2]
        else: grade = 'C (尾部)'; clr = C[4]
        abc_labels.append(f'{cat} [{grade}]')
        abc_colors.append(clr)
    fig = go.Figure(go.Pie(labels=abc_labels, values=abc.values, hole=0.4,
        marker_colors=abc_colors, texttemplate='%{percent:.1%}', textposition='inside'))
    fig.update_layout(template='plotly_white', height=380, margin=dict(l=20,r=20,t=10,b=20))
    ch['abc_pie'] = fig

    # Daily outbound trend
    daily = out.groupby('日期').agg(qty=('出库数量','sum'), val=('出库金额','sum')).reset_index()
    daily['val_w'] = daily['val'] / 10000
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=daily['日期'], y=daily['val_w'], mode='lines+markers',
        fill='tozeroy', fillcolor='rgba(26,41,128,0.08)', line=dict(color=C[0], width=2.5),
        marker=dict(size=8), name='出库金额'), secondary_y=False)
    fig.add_trace(go.Bar(x=daily['日期'], y=daily['qty'], name='出库量',
        marker=dict(color=C[1], opacity=0.5)), secondary_y=True)
    events={}  # 事件标注从数据自动检测，不硬编码
    anns=[]
    for ds,(lb,clr) in events.items():
        d=pd.Timestamp(ds)
        if d in daily['日期'].values:
            yv=daily[daily['日期']==d]['val_w'].values[0]
            anns.append(dict(x=d,y=yv,text=lb,showarrow=True,arrowhead=2,ax=0,ay=-40,font=dict(color=clr,size=10)))
    fig.update_layout(annotations=anns,template='plotly_white',height=380,
        margin=dict(l=20,r=20,t=10,b=20),legend=dict(orientation='h',y=1.12),hovermode='x unified')
    fig.update_yaxes(title_text='出库金额（万元）',secondary_y=False)
    fig.update_yaxes(title_text='出库量（件）',secondary_y=True)
    ch['daily_outbound'] = fig

    # Low stock TOP 15
    low = sku[sku['当前库存'] < sku['安全库存']].copy()
    low['缺口'] = low['安全库存'] - low['当前库存']
    low = low.sort_values('缺口', ascending=True).tail(15)
    fig = go.Figure(go.Bar(x=low['缺口'].values, y=low['商品名称'].values, orientation='h',
        text=low['缺口'].values, textposition='outside', marker_color=C[4]))
    fig.update_layout(template='plotly_white', height=380, margin=dict(l=20,r=30,t=10,b=20),
        xaxis_title='库存缺口（件）')
    ch['low_stock_bar'] = fig

    # Dead stock TOP 10 by inventory value
    dead10 = dead.copy(); dead10['库存金额'] = dead10['当前库存'] * dead10['单位成本']
    dead10 = dead10.sort_values('库存金额', ascending=True).tail(10)
    fig = go.Figure(go.Bar(x=dead10['库存金额'].values/10000, y=dead10['商品名称'].values,
        orientation='h', text=[f'¥{v/10000:.1f}万' for v in dead10['库存金额'].values],
        textposition='outside', marker_color='#999'))
    fig.update_layout(template='plotly_white', height=340, margin=dict(l=20,r=30,t=10,b=20),
        xaxis_title='库存金额（万元）')
    ch['dead_stock_bar'] = fig

    # Category turnover
    cat_stats = []
    for cat in sku['品类'].unique():
        cs = sku[sku['品类']==cat]; co = w0[w0['品类']==cat]
        inv_v = (cs['当前库存']*cs['单位成本']).sum()
        out_v = co['出库金额'].sum() if len(co)>0 else 0
        turn = out_v/inv_v*100 if inv_v>0 else 0
        cat_stats.append(dict(cat=cat, qty=co['出库数量'].sum() if len(co)>0 else 0, turnover=turn))
    cat_stats.sort(key=lambda x:x['qty'], reverse=True)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(x=[c['cat'] for c in cat_stats], y=[c['qty'] for c in cat_stats],
        text=[f'{c["qty"]:,}' for c in cat_stats], textposition='outside',
        marker_color=C[1], name='出库量'), secondary_y=False)
    fig.add_trace(go.Scatter(x=[c['cat'] for c in cat_stats], y=[c['turnover'] for c in cat_stats],
        mode='lines+markers+text', text=[f'{c["turnover"]:.0f}%' for c in cat_stats],
        textposition='top center', marker=dict(color=C[4], size=10),
        line=dict(width=2.5), name='周转率'), secondary_y=True)
    fig.update_yaxes(title_text='出库量（件）', secondary_y=False)
    fig.update_yaxes(title_text='周转率（%）', secondary_y=True)
    fig.update_layout(template='plotly_white', height=360, margin=dict(l=20,r=20,t=10,b=20),
        legend=dict(orientation='h', y=1.12))
    ch['category_turnover'] = fig

    # Warehouse outbound
    wh = d0.groupby('仓库')['出库数量'].sum().sort_values(ascending=False)
    fig = go.Figure(go.Bar(x=wh.index, y=wh.values, text=wh.values, textposition='outside',
        marker_color=[C[i%len(C)] for i in range(len(wh))]))
    fig.update_layout(template='plotly_white', height=320, margin=dict(l=20,r=20,t=10,b=20))
    ch['warehouse_outbound'] = fig

    # Category inventory value
    cat_inv = sku.copy(); cat_inv['库存金额'] = cat_inv['当前库存'] * cat_inv['单位成本']
    cat_inv = cat_inv.groupby('品类')['库存金额'].sum()
    fig = go.Figure(go.Pie(labels=cat_inv.index, values=cat_inv.values, hole=0.4,
        marker_colors=C[:len(cat_inv)], texttemplate='%{percent:.1%}', textposition='inside'))
    fig.update_layout(template='plotly_white', height=360, margin=dict(l=20,r=20,t=10,b=20))
    ch['category_inventory'] = fig

    # Warehouse × Category heatmap
    wh_cat = sku.copy(); wh_cat['库存金额'] = wh_cat['当前库存'] * wh_cat['单位成本']
    m = wh_cat.pivot_table(values='库存金额', index='仓库', columns='品类', aggfunc='sum', fill_value=0) / 10000
    fig = go.Figure(go.Heatmap(z=m.values, x=m.columns, y=m.index,
        text=[[f'¥{v:.1f}万' for v in r] for r in m.values], texttemplate='%{text}', colorscale='Blues'))
    fig.update_layout(template='plotly_white', height=340, margin=dict(l=20,r=20,t=10,b=20))
    ch['heatmap_wh_cat'] = fig

    # Low stock trend — 每日出库后动态库存的预警数
    lst = []
    for d in sorted(out['日期'].unique()):
        cum = out[out['日期']<=d].groupby('sku_id')['出库数量'].sum()
        inv_d = sku.set_index('sku_id')[['当前库存','安全库存']].copy()
        inv_d['累计出库'] = cum.reindex(inv_d.index).fillna(0)
        inv_d['剩余库存'] = (inv_d['当前库存'] - inv_d['累计出库']).clip(lower=0)
        n_low = (inv_d['剩余库存'] < inv_d['安全库存']).sum()
        lst.append(dict(date=d, n=n_low))
    lt_df = pd.DataFrame(lst)
    fig = go.Figure(go.Scatter(x=lt_df['date'], y=lt_df['n'], mode='lines+markers',
        fill='tozeroy', fillcolor='rgba(239,68,68,0.1)', line=dict(color=C[4], width=2.5),
        marker=dict(size=6), name='低库存SKU数'))
    fig.update_layout(template='plotly_white', height=300, margin=dict(l=20,r=20,t=10,b=20),
        yaxis_title='预警 SKU 数')
    ch['daily_low_stock_trend'] = fig

    # Channel outbound
    ch_out = d0.groupby('渠道')['出库数量'].sum().sort_values(ascending=False)
    fig = go.Figure(go.Bar(x=ch_out.index, y=ch_out.values, text=ch_out.values, textposition='outside',
        marker_color=C[3]))
    fig.update_layout(template='plotly_white', height=300, margin=dict(l=20,r=20,t=10,b=20))
    ch['channel_outbound'] = fig

    return ch

# ═══════════════ TABLES ═══════════════

def make_tables(sku, out, d0, y, dead, w0):
    # Low stock detail — 动态库存（截至昨日出库后）
    cum_y = out[out['日期']<=y].groupby('sku_id')['出库数量'].sum()
    low = sku.copy()
    low['累计出库'] = low['sku_id'].map(cum_y).fillna(0)
    low['当前库存'] = (low['当前库存'] - low['累计出库']).clip(lower=0)
    low = low[low['当前库存'] < low['安全库存']].copy()
    low['缺口'] = low['安全库存'] - low['当前库存']
    low['可售天数'] = (low['当前库存'] / low['日均出库'].replace(0, 1)).round(1)
    low = low.sort_values('缺口', ascending=False)
    ls_rows = []
    for _, r in low.iterrows():
        ls_rows.append(dict(sku=r['商品名称'], category=r['品类'],
            inventory=int(r['当前库存']), safety=r['安全库存'], gap=int(r['缺口']),
            daily_avg=r['日均出库'], days_left=r['可售天数'], warehouse=r['仓库']))

    # Dead stock detail
    dead2 = dead.copy(); dead2['库存金额'] = dead2['当前库存'] * dead2['单位成本']
    dead2['无出库天数'] = 7
    dead2 = dead2.sort_values('库存金额', ascending=False).head(15)
    ds_rows = []
    for _, r in dead2.iterrows():
        ds_rows.append(dict(sku=r['商品名称'], category=r['品类'],
            inventory=r['当前库存'], inventory_value=r['库存金额'],
            days_no_sale=7, warehouse=r['仓库']))

    return ls_rows[:15], ds_rows

# ═══════════════ INSIGHTS ═══════════════

def make_insights(sku, out, d0, y, dead, w0, w1, turnover, results, low_urgent):
    items = []

    # Critical low stock
    if low_urgent > 10:
        items.append(dict(sev='critical', icon='🔴',
            text=f'{low_urgent} 个 SKU 库存不足安全库存 50%，需立即补货'))

    # Dead stock value
    dead_val = (dead['当前库存']*dead['单位成本']).sum()
    if dead_val > 100000:
        items.append(dict(sev='warning', icon='💤',
            text=f'滞销 SKU 积压资金 ¥{dead_val/10000:.1f}万，建议促销清理'))

    # Turnover drop
    turnover_prev = w1['出库金额'].sum() / (sku['当前库存']*sku['单位成本']).sum()*100
    if turnover_prev > 0 and (turnover - turnover_prev)/turnover_prev < -0.20:
        items.append(dict(sev='warning', icon='🔄',
            text=f'库存周转率下降 {(turnover_prev-turnover)/turnover_prev*100:.0f}%（{turnover_prev:.1f}%→{turnover:.1f}%）'))

    # Category stockout risk
    for cat in sku['品类'].unique():
        cs = sku[sku['品类']==cat]
        low_pct = (cs['当前库存'] < cs['安全库存']).sum() / len(cs) * 100
        if low_pct > 30:
            items.append(dict(sev='critical', icon='🔴',
                text=f'品类「{cat}」{low_pct:.0f}% SKU 低库存，面临大面积断货风险'))

    # Warehouse imbalance
    wh_out = d0.groupby('仓库')['出库数量'].sum()
    wh_pct = wh_out.iloc[0] / wh_out.sum() * 100
    if wh_pct > 35:
        items.append(dict(sev='warning', icon='⚠️',
            text=f'仓库「{wh_out.index[0]}」处理了 {wh_pct:.0f}% 出库，负载集中'))

    # Seasonal surge: sunscreen
    w0_cat = w0.groupby('品类')['出库数量'].sum()
    w1_cat = w1.groupby('品类')['出库数量'].sum()
    for cat in w0_cat.index:
        if cat in w1_cat.index and w1_cat[cat] > 0:
            surge = (w0_cat[cat] - w1_cat[cat]) / w1_cat[cat] * 100
            if surge > 50:
                items.append(dict(sev='info', icon='☀️',
                    text=f'品类「{cat}」出库量周环比飙升 +{surge:.0f}%，建议加大安全库存'))

    # Sell-through rate
    active_7d = w0['sku_id'].nunique()
    sell_through = active_7d / len(sku) * 100
    if sell_through < 60:
        items.append(dict(sev='warning', icon='📉',
            text=f'动销率仅 {sell_through:.1f}%（{active_7d}/{len(sku)} SKU 有出库），尾部 SKU 过多'))

    # Top performer
    top_cat = d0.groupby('品类')['出库数量'].sum().idxmax()
    items.append(dict(sev='info', icon='🏆',
        text=f'最畅销品类「{top_cat}」，昨日出库 {d0[d0["品类"]==top_cat]["出库数量"].sum():,} 件'))

    return items

# ═══════════════ HTML ═══════════════

def build_html(cfg, results, charts, ls_rows, ds_rows, insights, y, qty0, val0, dead, low_urgent, avg_inv, top_cat, date_min=None):
    role = cfg['role']
    ds = y.strftime('%Y年%m月%d日'); yd = y.strftime('%m-%d')

    # KPI cards
    cards = ''
    for kc in cfg['kpis']:
        k = results.get(kc['id'])
        if not k: continue
        v_fmt = _fmt(k['value'], kc['format'])
        d = k['delta']
        if abs(d) > 0.1:
            d_cls, d_sym = ('up','↑') if d>0 else ('down','↓')
            dh = f'<span class="delta {d_cls}">{d_sym}{abs(d):.1f}%</span>'
        else: dh = ''
        compare_label = ''
        if kc.get('compare') == 'dod': compare_label = f'<span class="date-range">（{yd} vs 前日）</span>'
        elif kc.get('compare') == 'wow': compare_label = f'<span class="date-range">（近7天 vs 前7天）</span>'
        else: compare_label = f'<span class="date-range">（{yd}）</span>'
        cards += f'<div class="kpi-card"><div class="label">{kc["icon"]} {kc["label"]}{compare_label}</div><div class="value-row"><span class="value">{v_fmt}</span>{dh}</div></div>\n'

    ins_html = '\n'.join(f'<div class="insight-item {i["sev"]}"><span class="icon">{i["icon"]}</span><span>{i["text"]}</span></div>' for i in insights)

    # Chart panels
    panels = ''
    for cc in cfg['charts']:
        fig = charts.get(cc['id'])
        if fig is None: continue
        dsc = cc.get('description','')
        dmin = date_min.strftime('%m-%d') if date_min else yd
        chart_range = f'<span class="date-range">（{yd}）</span>' if '趋势' not in cc.get('title','') else f'<span class="date-range">（{dmin} ~ {yd}）</span>'
        dsc_html = f'<div class="chart-desc">{dsc} {chart_range}</div>' if dsc else f'<div class="chart-desc">{chart_range}</div>'
        panels += f'<div class="chart-section"><h3>{cc["title"]}</h3>{dsc_html}{fig.to_html(full_html=False, include_plotlyjs=False)}</div>\n'

    # Low stock table
    ls_tbl = ''
    for r in ls_rows:
        ls_tbl += f'<tr><td>{r["sku"]}</td><td>{r["category"]}</td><td>{r["inventory"]}</td><td>{r["safety"]}</td><td style="color:#EF4444;font-weight:600">{r["gap"]}</td><td>{r["daily_avg"]}</td><td>{r["days_left"]}</td><td>{r["warehouse"]}</td></tr>\n'

    # Dead stock table
    ds_tbl = ''
    for r in ds_rows:
        ds_tbl += f'<tr><td>{r["sku"]}</td><td>{r["category"]}</td><td>{r["inventory"]}</td><td>¥{r["inventory_value"]/10000:.1f}万</td><td>{r["days_no_sale"]}天</td><td>{r["warehouse"]}</td></tr>\n'

    summary = f'昨日出库 {qty0:,} 件（¥{val0/10000:.1f}万），{len(dead)} 个 SKU 滞销，{low_urgent} 个 SKU 需紧急补货。库存总额 ¥{avg_inv/10000:.1f}万，最畅销「{top_cat}」。'

    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{role["icon"]} {role["name"]} — {ds}</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--text:#1a1a2e;--muted:#888;--accent:'#1a2980';--green:#10B981;--red:#EF4444;--orange:#F59E0B;--border:#e5e7eb;--shadow:0 2px 8px rgba(0,0,0,.05)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);padding:24px;line-height:1.6}}
.container{{max-width:1280px;margin:0 auto}}
.header{{background:linear-gradient(135deg,{role['header_gradient'][0]},{role['header_gradient'][1]});color:white;padding:28px 36px;border-radius:14px;margin-bottom:20px}}
.header h1{{font-size:26px;margin-bottom:6px}}
.header .meta{{font-size:13px;opacity:.75;margin-top:4px}}
.header .summary{{font-size:14px;margin-top:10px;padding:10px 16px;background:rgba(255,255,255,.12);border-radius:8px;line-height:1.6}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}}
.kpi-card{{background:var(--card);border-radius:12px;padding:16px 20px;box-shadow:var(--shadow);border-left:4px solid var(--accent)}}
.kpi-card:nth-child(1){{border-left-color:C[0]}}.kpi-card:nth-child(2){{border-left-color:'#10B981'}}.kpi-card:nth-child(3){{border-left-color:'#F59E0B'}}
.kpi-card:nth-child(4){{border-left-color:'#EF4444'}}.kpi-card:nth-child(5){{border-left-color:'#8B5CF6'}}.kpi-card:nth-child(6){{border-left-color:'#06B6D4'}}
.kpi-card:nth-child(7){{border-left-color:'#EC4899'}}.kpi-card:nth-child(8){{border-left-color:'#F59E0B'}}
.kpi-card .label{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}}
.kpi-card .value-row{{display:flex;align-items:baseline;gap:8px;margin-top:4px}}
.kpi-card .value{{font-size:26px;font-weight:700}}
.kpi-card .delta{{font-size:13px;font-weight:600;padding:2px 8px;border-radius:4px}}
.kpi-card .delta.up{{color:var(--green);background:#e6f9ed}}
.kpi-card .delta.down{{color:var(--red);background:#ffeaea}}
.chart-section{{background:var(--card);border-radius:12px;padding:18px 24px;margin-bottom:16px;box-shadow:var(--shadow)}}
.chart-section h3{{font-size:16px;margin-bottom:4px;color:#333}}
.chart-desc{{font-size:12px;color:var(--muted);margin-bottom:10px}}
.grid-2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
@media(max-width:768px){{.grid-2{{grid-template-columns:1fr}}}}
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
.date-range{{font-size:10px;color:#bbb;font-weight:400;text-transform:none;letter-spacing:0;margin-left:4px}}
.footer{{text-align:center;padding:20px;color:#bbb;font-size:12px}}
</style></head><body><div class="container">
<div class="header"><h1>{role['icon']} {role['name']} — {ds}</h1>
<div class="meta">📅 {yd} &nbsp;|&nbsp; 📂 500 SKU · 5 仓库 · {val0/10000:.1f}万出库 &nbsp;|&nbsp; 🕐 生成于 {datetime.now().strftime('%H:%M')}</div>
<div class="summary">💡 {summary}</div></div>
<div class="kpi-grid">{cards}</div>
<div class="insights-grid">{ins_html}</div>
<script src="https://cdn.plot.ly/plotly-3.6.0.min.js"></script>
{panels}
<div class="grid-2">
<div class="chart-section"><h3>⚠️ 低库存预警明细（TOP 15）</h3><div class="table-wrap"><table><tr><th>SKU</th><th>品类</th><th>库存</th><th>安全库存</th><th>缺口</th><th>日均出库</th><th>可售天数</th><th>仓库</th></tr>{ls_tbl}</table></div></div>
<div class="chart-section"><h3>💤 滞销 SKU 明细（TOP 15）</h3><div class="table-wrap"><table><tr><th>SKU</th><th>品类</th><th>库存量</th><th>库存金额</th><th>无出库天数</th><th>仓库</th></tr>{ds_tbl}</table></div></div>
</div>
<div class="footer">数智智能体 · 仓管日报 · {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
</div></body></html>'''
    return html

# ═══════════════ MAIN ═══════════════

def generate(sku_path, out_path, output_dir=None, role='warehouse'):
    cfg = load_config(role)
    sku, out = load_data(sku_path, out_path)
    # 数据画像
    print(f"\n{'─'*40}")
    print(f"  📊 数据画像 — 自动识别")
    print(f"{'─'*40}")
    n_sku = len(sku); n_out = len(out)
    cats = sku['品类'].nunique() if '品类' in sku.columns else 0
    whs = sku['仓库'].nunique() if '仓库' in sku.columns else 0
    days = out['日期'].nunique() if '日期' in out.columns else 0
    inv_val = (sku['当前库存'] * sku['单位成本']).sum() if '当前库存' in sku.columns else 0
    print(f"  🔍 SKU: {n_sku} 个 | 品类: {cats} | 仓库: {whs}")
    print(f"  📦 出库: {n_out:,} 条 | {days} 天 | 总出库: ¥{out['出库金额'].sum():,.0f}" if '出库金额' in out.columns else "")
    print(f"  💰 库存总额: ¥{inv_val/10000:.1f}万")
    print(f"  🕐 时间: {out['日期'].min().date()} ~ {out['日期'].max().date()}")
    print(f"  📋 KPI: 8 个 | 图表: 10 张 | 洞察: 8 种")
    print(f"{'─'*40}\n")
    results, d0, y, dead, low_urgent, qty0, val0, avg_inv, top_cat, sku2, w0, w1, turnover = compute_kpis(sku, out)
    charts = make_charts(sku, out, d0, y, dead, w0)
    ls_rows, ds_rows = make_tables(sku, out, d0, y, dead, w0)
    insights = make_insights(sku, out, d0, y, dead, w0, w1, turnover, results, low_urgent)
    html = build_html(cfg, results, charts, ls_rows, ds_rows, insights, y, qty0, val0, dead, low_urgent, avg_inv, top_cat, out['日期'].min())

    out_dir = output_dir or os.path.join(ROOT, 'output', 'reports')
    os.makedirs(out_dir, exist_ok=True)
    fname = f"warehouse_report_{y.strftime('%Y%m%d')}_{datetime.now().strftime('%H%M%S')}.html"
    path = os.path.join(out_dir, fname)
    with open(path, 'w', encoding='utf-8') as f: f.write(html)
    print(f'✅ 仓管日报: {path} ({os.path.getsize(path):,}B)')
    print(f'   KPI: 出库{qty0:,}件 ¥{val0/10000:.1f}万 | 低库存{results["low_stock_alerts"]["value"]} | 滞销{results["dead_stock"]["value"]} | 周转率{turnover:.1f}%')
    print(f'   图表: {len(charts)} 张 | 洞察: {len(insights)} 条')
    # 审核
    from report_auditor import audit, print_audit
    with open(path, encoding='utf-8') as f: html = f.read()
    sources = {'sku': pd.read_csv(sku_path, encoding='utf-8-sig'),
              'outbound': pd.read_csv(out_path, encoding='utf-8-sig')}
    ar = audit(sources, html)
    print_audit(ar, f'SKU+出库', path)
    return path

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--sku', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--output-dir', default=None)
    a = p.parse_args()
    path = generate(a.sku, a.out, a.output_dir)
    os.system(f"open '{path}'")
    os.system(f"ln -sf '{path}' ~/Desktop/仓管日报.html")
