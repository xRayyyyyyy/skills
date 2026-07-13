"""
运营日报生成器 v2 — 配置驱动 + 多维度分析
用法: python3 scripts/ops_report.py --data assets/example_data/ops_demo_14d.csv
"""
import pandas as pd, numpy as np, os, sys, argparse, yaml
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
C = ['#2563eb','#10B981','#F59E0B','#8B5CF6','#EF4444','#06B6D4','#EC4899','#6366F1']

# ═══════════════════════════════════ CONFIG ═══════════════════════════════════

def load_config(role='ops'):
    with open(os.path.join(ROOT, 'references', 'roles', f'{role}.yaml'), encoding='utf-8') as f:
        return yaml.safe_load(f)

# ═══════════════════════════════════ DATA ════════════════════════════════════

def load_data(path):
    df = pd.read_csv(path, encoding='utf-8-sig')
    print(f"   📥 原始: {len(df)} 行 × {len(df.columns)} 列 — {', '.join(df.columns[:8])}{'...' if len(df.columns)>8 else ''}")
    from data_cleaner import clean_dataframe, print_report
    df, report = clean_dataframe(df)
    print_report(report)
    provenance = report.get('provenance', {})
    # 确保日期列存在
    date_col = 'date' if 'date' in df.columns else df.columns[0]
    if df[date_col].dtype != 'datetime64[ns]':
        df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
    df = df.rename(columns={date_col: '日期'})
    # 渠道/区域互串修复：两个独立列时不合并
    ch_cols = ['渠道','channel']; reg_cols = ['区域','region']
    ch_exists = any(c in df.columns for c in ch_cols)
    reg_exists = any(c in df.columns for c in reg_cols)
    # 防止区域被误认为渠道：如果同时有投放渠道/店铺等真实渠道列，不用区域回退
    has_real_ch = any(c in df.columns for c in ['投放渠道','店铺名称','店铺','brand','品牌'])
    if ch_exists and reg_exists:
        pass
    elif ch_exists and not reg_exists and not has_real_ch:
        src = next(c for c in ch_cols if c in df.columns)
        df['区域'] = df[src]
    elif reg_exists and not ch_exists:
        src = next(c for c in reg_cols if c in df.columns)
        df['渠道'] = df[src]


    COL_ALIAS = {
        '渠道': ['channel', '渠道', '平台', '店铺', '来源', '投放渠道'],
        '品类': ['category', '品类', '商品类别', '商品分类', 'product_name', '商品名称', 'Product Category', '投放品类'],
        '销售金额': ['total_amount', '销售金额', '转化GMV', '金额', '销售额'],
'花费': ['花费', 'spend', 'cost'],
        '订单号': ['order_id', '订单号', '订单ID'],
        '区域': ['region', '区域', '地区', '省份'],
        '数量': ['quantity', '数量', '件数'],
        '退款金额': ['refund_amount', '退款金额', '退款'],
        'UV': ['uv', 'UV', '访客UV', '访客'],
        '成本': ['total_cost', '成本', 'cost'],
        '是否新客': ['是否新客', 'new_customer', 'is_new'],
        'customer_id': ['customer_id', 'customer_id', '客户ID', '买家ID', '用户ID'],
        '金额段': ['金额段', 'order_segment'],
        '时段': ['时段', 'hour'],
        '运费': ['freight', '运费', '配送费'],
    }
    for target, aliases in COL_ALIAS.items():
        if target not in df.columns:
            for alias in aliases:
                if alias in df.columns:
                    df = df.rename(columns={alias: target})
                    break
    cols = set(df.columns)
    # 渠道/品类/区域从标题/店铺/发货地址提取（派生列，非虚构）
    if '品类' not in df.columns and '标题' in df.columns:
        def _extract_cat(t):
            t = str(t)
            if any(w in t for w in ['牛仔裤','牛仔','长裤','短裤','休闲裤']): return '裤装'
            if any(w in t for w in ['连衣裙','裙子','半身裙']): return '裙装'
            if any(w in t for w in ['T恤','T 恤','衬衫','上衣','打底','卫衣','毛衣','针织']): return '上装'
            if any(w in t for w in ['外套','夹克','大衣','风衣','西装','羽绒','棉服']): return '外套'
            if any(w in t for w in ['鞋','靴']): return '鞋履'
            if any(w in t for w in ['包','背包','手提包']): return '包袋'
            if any(w in t for w in ['配饰','帽子','围巾']): return '配饰'
            return '其他'
        df['品类'] = df['标题'].apply(_extract_cat)
        provenance['品类'] = 'derived'
    if '渠道' not in df.columns and '店铺名称' in df.columns:
        df['渠道'] = df['店铺名称']
        provenance['渠道'] = 'derived'
    if '区域' not in df.columns and '发货地址' in df.columns:
        df['区域'] = df['发货地址']
        provenance['区域'] = 'derived'
    if '销售金额' not in df.columns and 'unit_price' in df.columns:
        qty_col = '评论数量' if '评论数量' in df.columns else None
        val = pd.to_numeric(df['unit_price'], errors='coerce')
        df['销售金额'] = val * pd.to_numeric(df.get(qty_col, 1), errors='coerce').fillna(1) if qty_col else val
        provenance['销售金额'] = 'derived'
    if '数量' not in df.columns:
        qty_src = df['评论数量'] if '评论数量' in df.columns else pd.Series(1, index=df.index)
        df['数量'] = pd.to_numeric(qty_src, errors='coerce').fillna(1).astype(int)
        provenance['数量'] = 'derived'
    cols = set(df.columns)
    # 渠道缺失时用店铺回退（不用品类——品类是不同的分析维度）
    if '渠道' not in df.columns:
        for fb in ['店铺', '店铺名称', 'brand', '品牌']:
            if fb in df.columns: df['渠道'] = df[fb]; break
    # 渠道和区域互串修复：如果两者完全相同，分离它们（一个当渠道一个当区域都不合适）
    if '渠道' in df.columns and '区域' in df.columns and df['渠道'].equals(df['区域']):
        # 它们相同——保留渠道，区域用其他列回退
        df = df.drop(columns=['区域'])
        for fb in ['城市', 'city', '发货地址']:
            if fb in df.columns: df['区域'] = df[fb]; break
    if '区域' not in df.columns and '渠道' in df.columns:
        df['区域'] = '全国'  # 单一值回退
    if '销售金额' not in cols and 'total_amount' not in cols:
        # 尝试找金额列
        amt_candidates = [c for c in cols if '金额' in c or 'amount' in c.lower() or 'gmv' in c.lower() or 'price' in c.lower()]
        if amt_candidates:
            df = df.rename(columns={amt_candidates[0]: '销售金额'})
            cols = set(df.columns)
        else:
            raise KeyError(f'缺少必需列: 销售金额。现有列: {cols}')
    elif 'total_amount' in cols and '销售金额' not in cols:
        df = df.rename(columns={'total_amount': '销售金额'})
        cols = set(df.columns)
    return df, cols, provenance

# 每个 KPI/图表/表格依赖的数据列
KPI_REQUIRES = {
    'gmv': set(), 'orders': set(), 'aov': set(),
    'cvr': {'UV'}, 'uv': {'UV'},
    'new_gmv_share': {'是否新客'}, 'repeat_rate': {'是否新客', 'customer_id'},
    'channel_efficiency': {'UV'}, 'wow': set(),
}
CHART_REQUIRES = {
    'channel_cvr': {'UV'},
    'daily_trend': {'UV'},
    'new_vs_returning': {'是否新客'},
    'order_segment': {'金额段'},
    'hour_heatmap': {'时段'},
    'region_bar': {'区域'},
}

def _is_synthetic(col, provenance):
    """列是否为虚构数据（非原始表格内容）"""
    return provenance.get(col, 'original') == 'synthetic'

# ═══════════════════════════════════ KPI ═════════════════════════════════════

def _fmt(val, fmt):
    if fmt == 'money':
        if abs(val) >= 10000: return f'¥{val/10000:.1f}万'
        return f'¥{val:,.0f}'
    if fmt == 'number': return f'{val:,}'
    if fmt == 'percent': return f'{val:.1f}%'
    if fmt == 'percent_delta': return f'{val:+.1f}%'
    return str(val)

def compute_kpis(df, cols):
    """配置驱动 KPI 计算。仅计算数据列可用的指标。"""
    y = df['日期'].max()
    d0, d1 = df[df['日期']==y], df[df['日期']==y-pd.Timedelta(days=1)]
    w0 = df[df['日期'] >= y-pd.Timedelta(days=7)]
    w1 = df[(df['日期']>=y-pd.Timedelta(days=14))&(df['日期']<y-pd.Timedelta(days=7))]

    gmv0, gmv1 = d0['销售金额'].sum(), d1['销售金额'].sum()
    ord0, ord1 = len(d0), len(d1)
    has_uv = 'UV' in cols
    uv0 = d0['UV'].sum() if has_uv else 0
    uv1 = d1['UV'].sum() if has_uv else 0
    cvr0 = ord0/uv0*100 if uv0>0 else 0
    cvr1 = ord1/uv1*100 if uv1>0 else 0
    aov0 = gmv0/ord0 if ord0>0 else 0

    # 新客（仅当有是否新客列）
    has_new = '是否新客' in cols
    new0 = d0[d0['是否新客']==1]['销售金额'].sum() if has_new else 0
    new_share = new0/gmv0*100 if gmv0>0 and has_new else 0
    new_share1 = d1[d1['是否新客']==1]['销售金额'].sum()/gmv1*100 if gmv1>0 and has_new else 0

    # 复购率（需要 customer_id 列来识别同一客户多次购买）
    has_cid = 'customer_id' in cols
    if has_new and has_cid:
        ret_df = df[(df['是否新客']==0) & (df['日期']>=y-pd.Timedelta(days=7))]
        if len(ret_df) > 0:
            cust_orders = ret_df.groupby('customer_id').size()
            repeat = (cust_orders > 1).sum()
            repeat_rate = repeat/len(cust_orders)*100
        else:
            repeat_rate = 0
    else:
        repeat_rate = 0

    # 渠道效率（仅当有 UV 列）
    if has_uv:
        ch_eff = {ch: d0[d0['渠道']==ch]['销售金额'].sum()/d0[d0['渠道']==ch]['UV'].sum()*1000
                  for ch in d0['渠道'].unique()}
        best_eff_ch = max(ch_eff, key=ch_eff.get)
    else:
        ch_eff, best_eff_ch = {}, ''

    w_gmv, w_gmv_p = w0['销售金额'].sum(), w1['销售金额'].sum()
    wow = (w_gmv-w_gmv_p)/w_gmv_p*100 if w_gmv_p>0 else 0

    vals = {
        'gmv': (gmv0, gmv1), 'orders': (ord0, ord1), 'aov': (aov0, d1['销售金额'].sum()/len(d1) if len(d1)>0 else 0),
        'cvr': (cvr0, len(d1)/uv1*100 if uv1>0 else 0), 'uv': (uv0, uv1),
        'new_gmv_share': (new_share, new_share1),
        'repeat_rate': (repeat_rate, 0),
        'channel_efficiency': (ch_eff[best_eff_ch]/1000 if ch_eff else 0, best_eff_ch if ch_eff else ''),
        'wow': (wow, 0),
    }

    results = {}
    for k, (v, prev) in vals.items():
        delta = ((v-prev)/prev*100) if prev and prev != 0 and not isinstance(prev, str) else 0
        results[k] = dict(value=v, prev=prev, delta=delta)

    # add channel label for efficiency
    if ch_eff:
        results['channel_efficiency'] = dict(
            value=ch_eff[best_eff_ch]/1000, prev=0, delta=0,
            label_extra=f'（{best_eff_ch} ¥{ch_eff[best_eff_ch]/1000:.1f}K/千UV）')

    return results, d0, y, gmv0, ord0, aov0, cvr0, uv0, wow, w_gmv, w_gmv_p, ch_eff

# ═══════════════════════════════════ CHARTS ══════════════════════════════════

def make_charts(df, d0, y, cfg_charts):
    """根据 charts 配置生成所有图表。返回 {chart_id: fig}。"""
    out = {}
    for ccfg in cfg_charts:
        cid = ccfg['id']
        try:
            if cid == 'channel_cvr':     out[cid] = _ch_channel_cvr(d0)
            elif cid == 'daily_trend':    out[cid] = _ch_daily_trend(df)
            elif cid == 'category_rank':  out[cid] = _ch_category_rank(d0)
            elif cid == 'new_vs_returning': out[cid] = _ch_new_vs_returning(d0)
            elif cid == 'channel_pie':    out[cid] = _ch_channel_pie(d0)
            elif cid == 'region_bar':     out[cid] = _ch_region_bar(d0)
            elif cid == 'heatmap':        out[cid] = _ch_heatmap(d0)
            elif cid == 'hour_heatmap':   out[cid] = _ch_hour_heatmap(d0)
            elif cid == 'order_segment':  out[cid] = _ch_order_segment(d0)
            elif cid == 'daily_category_trend': out[cid] = _ch_category_trend(df)
        except Exception as e:
            print(f"  ⚠️ chart {cid}: {e}")
            fig = go.Figure(); fig.add_annotation(text=f"图表生成失败: {e}")
            out[cid] = fig
    return out

def _ch_channel_cvr(d0):
    grp = d0.groupby('渠道').agg(gmv=('销售金额','sum'),o=('销售金额','count'),uv=('UV','sum')).reset_index()
    grp['cvr']=(grp['o']/grp['uv']*100).round(1); grp=grp.sort_values('gmv',ascending=False)
    fig=make_subplots(specs=[[{"secondary_y":True}]])
    fig.add_trace(go.Bar(x=grp['渠道'],y=grp['gmv']/10000,text=[f'{v:.1f}万'for v in grp['gmv']/10000],textposition='outside',marker_color=C[:len(grp)],name='GMV'),secondary_y=False)
    fig.add_trace(go.Scatter(x=grp['渠道'],y=grp['cvr'],mode='lines+markers+text',text=[f'{v}%'for v in grp['cvr']],textposition='top center',marker=dict(color='#EF4444',size=10),line=dict(width=2.5),name='CVR'),secondary_y=True)
    fig.update_yaxes(title_text='GMV（万元）',secondary_y=False); fig.update_yaxes(title_text='转化率（%）',secondary_y=True)
    fig.update_layout(template='plotly_white',height=380,margin=dict(l=20,r=20,t=10,b=20),legend=dict(orientation='h',y=1.12),hovermode='x unified')
    return fig

def _ch_daily_trend(df):
    daily=df.groupby('日期').agg(gmv=('销售金额','sum'),o=('销售金额','count'),uv=('UV','sum')).reset_index()
    daily['cvr']=(daily['o']/daily['uv']*100).round(1); daily['gmv_w']=daily['gmv']/10000
    fig=make_subplots(specs=[[{"secondary_y":True}]])
    fig.add_trace(go.Scatter(x=daily['日期'],y=daily['gmv_w'],mode='lines+markers',fill='tozeroy',fillcolor='rgba(37,99,235,0.08)',line=dict(color=C[0],width=2.5),marker=dict(size=8),name='GMV'),secondary_y=False)
    fig.add_trace(go.Scatter(x=daily['日期'],y=daily['cvr'],mode='lines+markers',line=dict(color='#EF4444',width=2,dash='dot'),marker=dict(size=6),name='CVR'),secondary_y=True)
    for _,r in daily.iterrows():
        if r['日期'].weekday()>=5: fig.add_vrect(x0=r['日期']-pd.Timedelta(hours=12),x1=r['日期']+pd.Timedelta(hours=12),fillcolor='gray',opacity=0.06,line_width=0,layer='below')
    events={}  # 事件标注从数据自动检测，不硬编码
    anns=[]
    for ds,(lb,clr) in events.items():
        d=pd.Timestamp(ds)
        if d in daily['日期'].values:
            yv=daily[daily['日期']==d]['gmv_w'].values[0]
            anns.append(dict(x=d,y=yv,text=lb,showarrow=True,arrowhead=2,ax=0,ay=-40,font=dict(color=clr,size=10)))
    fig.update_layout(annotations=anns,template='plotly_white',height=400,margin=dict(l=20,r=20,t=10,b=20),legend=dict(orientation='h',y=1.12),hovermode='x unified')
    fig.update_yaxes(title_text='GMV（万元）',secondary_y=False); fig.update_yaxes(title_text='转化率（%）',secondary_y=True)
    return fig

def _ch_category_rank(d0):
    grp=d0.groupby('品类')['销售金额'].sum().sort_values(ascending=True)/10000
    fig=go.Figure(go.Bar(x=grp.values,y=grp.index,orientation='h',text=[f'{v:.1f}万'for v in grp.values],textposition='outside',marker=dict(color=C[0],opacity=0.85)))
    fig.update_layout(template='plotly_white',height=340,margin=dict(l=20,r=40,t=10,b=20),xaxis_title='GMV（万元）')
    return fig

def _ch_new_vs_returning(d0):
    """新客 vs 老客 GMV 堆叠柱状"""
    grp=d0.groupby(['渠道','是否新客'])['销售金额'].sum().unstack(fill_value=0)/10000
    grp.columns=['老客','新客']; grp=grp.sort_values('新客',ascending=False)
    fig=go.Figure()
    fig.add_trace(go.Bar(x=grp.index,y=grp['老客'],name='老客',marker_color=C[1]))
    fig.add_trace(go.Bar(x=grp.index,y=grp['新客'],name='新客',marker_color=C[4]))
    fig.update_layout(barmode='stack',template='plotly_white',height=350,margin=dict(l=20,r=20,t=10,b=20),legend=dict(orientation='h',y=1.12))
    fig.update_yaxes(title_text='GMV（万元）')
    return fig

def _ch_channel_pie(d0):
    grp=d0.groupby('渠道')['销售金额'].sum()
    fig=go.Figure(go.Pie(labels=grp.index,values=grp.values,hole=0.45,marker_colors=C[:len(grp)],texttemplate='%{percent:.1%}',textposition='inside'))
    fig.update_layout(template='plotly_white',height=350,margin=dict(l=20,r=20,t=10,b=20))
    return fig

def _ch_region_bar(d0):
    grp=d0.groupby('区域')['销售金额'].sum().sort_values(ascending=False)/10000
    fig=go.Figure(go.Bar(x=grp.index,y=grp.values,text=[f'{v:.1f}万'for v in grp.values],textposition='outside',marker_color=C[3]))
    fig.update_layout(template='plotly_white',height=320,margin=dict(l=20,r=20,t=10,b=20))
    return fig

def _ch_heatmap(df):
    m=df.pivot_table(values='销售金额',index='渠道',columns='品类',aggfunc='sum',fill_value=0)/10000
    fig=go.Figure(go.Heatmap(z=m.values,x=m.columns,y=m.index,text=[[f'{v:.1f}万'for v in r]for r in m.values],texttemplate='%{text}',colorscale='Blues'))
    fig.update_layout(template='plotly_white',height=380,margin=dict(l=20,r=20,t=10,b=20))
    return fig

def _ch_hour_heatmap(df):
    """渠道 × 时段 订单数热力图"""
    m=df.pivot_table(values='销售金额',index='渠道',columns='时段',aggfunc='count',fill_value=0)
    fig=go.Figure(go.Heatmap(z=m.values,x=[f'{h}时'for h in m.columns],y=m.index,text=[[str(v)for v in r]for r in m.values],texttemplate='%{text}',colorscale='YlOrRd'))
    fig.update_layout(template='plotly_white',height=340,margin=dict(l=20,r=20,t=10,b=20),xaxis_title='时段')
    return fig

def _ch_order_segment(d0):
    """金额段双饼图：订单数 vs GMV"""
    grp_n=d0.groupby('金额段')['销售金额'].count()
    grp_v=d0.groupby('金额段')['销售金额'].sum()
    colors_map={'小单(<¥100)':'#F59E0B','中单(¥100-500)':'#3B82F6','大单(>¥500)':'#10B981'}
    seg_colors=[colors_map.get(s,'#999') for s in grp_n.index]

    fig=make_subplots(rows=1,cols=2,specs=[[{'type':'pie'},{'type':'pie'}]],subplot_titles=['订单数占比','GMV 占比'])
    fig.add_trace(go.Pie(labels=grp_n.index,values=grp_n.values,hole=0.4,marker_colors=seg_colors,texttemplate='%{percent:.1%}'),row=1,col=1)
    fig.add_trace(go.Pie(labels=grp_v.index,values=grp_v.values,hole=0.4,marker_colors=seg_colors,texttemplate='%{percent:.1%}'),row=1,col=2)
    fig.update_layout(template='plotly_white',height=350,margin=dict(l=20,r=20,t=30,b=20))
    return fig

def _ch_category_trend(df):
    top5=df.groupby('品类')['销售金额'].sum().nlargest(5).index
    fig=go.Figure()
    for i,cat in enumerate(top5):
        d=df[df['品类']==cat].groupby('日期')['销售金额'].sum().reset_index()
        fig.add_trace(go.Scatter(x=d['日期'],y=d['销售金额']/10000,mode='lines+markers',name=cat,line=dict(color=C[i],width=2),marker=dict(size=5)))
    fig.update_layout(template='plotly_white',height=360,margin=dict(l=20,r=20,t=10,b=20),legend=dict(orientation='h',y=1.12),hovermode='x unified',yaxis_title='GMV（万元）')
    return fig

# ═══════════════════════════════════ TABLE ═══════════════════════════════════

def make_tables(df, kpi_r, y, cols):
    d0, d1 = df[df['日期']==y], df[df['日期']==y-pd.Timedelta(days=1)]

    # Channel detail
    ch_rows=[]
    for ch in d0['渠道'].unique():
        a,b=d0[d0['渠道']==ch],d1[d1['渠道']==ch]
        gmv_a,gmv_b=a['销售金额'].sum(),b['销售金额'].sum()
        has_uv='UV' in cols; has_new='是否新客' in cols
        uv_a=a['UV'].sum() if has_uv else 0; ord_a=len(a)
        cvr=ord_a/uv_a*100 if uv_a>0 else 0
        aov=gmv_a/ord_a if ord_a>0 else 0
        ref=a['退款金额'].sum()/gmv_a*100 if gmv_a>0 and '退款金额' in cols else 0
        new_share=a[a['是否新客']==1]['销售金额'].sum()/gmv_a*100 if gmv_a>0 and has_new else 0
        delta=(gmv_a-gmv_b)/gmv_b*100 if gmv_b>0 else 0
        ch_rows.append(dict(ch=ch,gmv=gmv_a,orders=ord_a,uv=uv_a,cvr=cvr,aov=aov,new_gmv_share=new_share,refund_rate=ref,delta=delta))
    ch_rows.sort(key=lambda r:r['gmv'],reverse=True)

    # Category detail
    cat_rows=[]
    w0=df[df['日期']>=y-pd.Timedelta(days=7)]; w1=df[(df['日期']>=y-pd.Timedelta(days=14))&(df['日期']<y-pd.Timedelta(days=7))]
    for cat in d0['品类'].unique():
        cd=d0[d0['品类']==cat]; cw0=w0[w0['品类']==cat]; cw1=w1[w1['品类']==cat]
        gmv_c=cd['销售金额'].sum(); gmv_w0=cw0['销售金额'].sum(); gmv_w1=cw1['销售金额'].sum()
        wow_c=(gmv_w0-gmv_w1)/gmv_w1*100 if gmv_w1>0 else 0
        new_r=cd[cd['是否新客']==1]['销售金额'].sum()/gmv_c*100 if gmv_c>0 and has_new else 0
        top_ch=max(cd.groupby('渠道')['销售金额'].sum().items(),key=lambda x:x[1])[0] if len(cd)>0 else '-'
        cat_rows.append(dict(cat=cat,gmv=gmv_c,orders=len(cd),wow=wow_c,new_rate=new_r,top_channel=top_ch))
    cat_rows.sort(key=lambda r:r['gmv'],reverse=True)

    return ch_rows, cat_rows

# ═══════════════════════════════════ INSIGHTS ════════════════════════════════

def make_insights(df, kpi_r, y, wow, ch_eff, cols=set()):
    items=[]
    d0=df[df['日期']==y]; d1=df[df['日期']==y-pd.Timedelta(days=1)]

    # 1. 最佳渠道
    ch_gmv=d0.groupby('渠道')['销售金额'].sum().sort_values(ascending=False)
    best_ch=ch_gmv.index[0]; best_pct=ch_gmv.iloc[0]/ch_gmv.sum()*100
    eff_str = f'，渠道效率 ¥{ch_eff[best_ch]/1000:.1f}K/千UV' if ch_eff and best_ch in ch_eff else ''
    items.append(dict(sev='info',icon='🏆',text=f"最佳渠道「{best_ch}」GMV ¥{ch_gmv.iloc[0]/10000:.1f}万（{best_pct:.0f}%）{eff_str}"))

    # 2. CVR 异常检测
    if 'UV' in cols:
        for ch in d0['渠道'].unique():
            a,b=d0[d0['渠道']==ch],d1[d1['渠道']==ch]
            cvr_a=len(a)/a['UV'].sum()*100 if a['UV'].sum()>0 else 0
            cvr_b=len(b)/b['UV'].sum()*100 if b['UV'].sum()>0 else 0
            if cvr_a>0 and cvr_b>0:
                chg=(cvr_a-cvr_b)/cvr_b*100
                if chg<-40: items.append(dict(sev='critical',icon='🔴',text=f"「{ch}」转化率骤降 {abs(chg):.0f}%（{cvr_b:.1f}%→{cvr_a:.1f}%），需立即排查"))
                elif chg>50: items.append(dict(sev='info',icon='🟢',text=f"「{ch}」转化率飙升 +{chg:.0f}%（{cvr_b:.1f}%→{cvr_a:.1f}%）"))

    # 3. AOV 下降
    for ch in d0['渠道'].unique():
        a,b=d0[d0['渠道']==ch],d1[d1['渠道']==ch]
        aov_a=a['销售金额'].sum()/len(a) if len(a)>0 else 0
        aov_b=b['销售金额'].sum()/len(b) if len(b)>0 else 0
        if aov_a>0 and aov_b>0:
            chg=(aov_a-aov_b)/aov_b*100
            if chg<-20: items.append(dict(sev='warning',icon='🟡',text=f"「{ch}」客单价下降 {abs(chg):.0f}%（¥{aov_b:.0f}→¥{aov_a:.0f}）"))

    # 4. 周同比
    if wow>20: items.append(dict(sev='info',icon='🟢',text=f"近7天GMV周同比+{wow:.1f}%，增长强劲"))
    elif wow<-10: items.append(dict(sev='critical',icon='🔴',text=f"近7天GMV周同比{wow:.1f}%，大幅下跌需警惕"))

    # 5. 品类飙升
    w0=df[df['日期']>=y-pd.Timedelta(days=7)]; w1=df[(df['日期']>=y-pd.Timedelta(days=14))&(df['日期']<y-pd.Timedelta(days=7))]
    for cat in d0['品类'].unique():
        g0=w0[w0['品类']==cat]['销售金额'].sum(); g1=w1[w1['品类']==cat]['销售金额'].sum()
        if g1>0 and (g0-g1)/g1>0.3:
            items.append(dict(sev='info',icon='🔥',text=f"品类「{cat}」周环比飙升 +{(g0-g1)/g1*100:.0f}%，建议加大库存"))

    # 6. 渠道集中度
    if best_pct>40: items.append(dict(sev='warning',icon='⚠️',text=f"渠道「{best_ch}」占{best_pct:.0f}%，过度集中风险"))

    # 7. 新客质量
    if '是否新客' in cols:
        new_aov=d0[d0['是否新客']==1]['销售金额'].sum()/len(d0[d0['是否新客']==1]) if len(d0[d0['是否新客']==1])>0 else 0
        old_aov=d0[d0['是否新客']==0]['销售金额'].sum()/len(d0[d0['是否新客']==0]) if len(d0[d0['是否新客']==0])>0 else 0
        if old_aov>0 and new_aov<old_aov*0.6:
            items.append(dict(sev='info',icon='🆕',text=f"新客AOV ¥{new_aov:.0f} < 老客 ¥{old_aov:.0f}（{new_aov/old_aov*100:.0f}%），拉新效率待提升"))

    # 8. 退款
    if '退款金额' in cols:
        for ch in d0['渠道'].unique():
            cd=d0[d0['渠道']==ch]
            rr=cd['退款金额'].sum()/cd['销售金额'].sum()*100 if cd['销售金额'].sum()>0 else 0
            if rr>5: items.append(dict(sev='warning',icon='🟡',text=f"「{ch}」退款率 {rr:.1f}% 偏高"))

    # 9. 区域集中度
    reg_gmv=d0.groupby('区域')['销售金额'].sum().sort_values(ascending=False)
    if len(reg_gmv)>0:
        reg_pct=reg_gmv.iloc[0]/reg_gmv.sum()*100
    if len(reg_gmv)>0 and reg_pct>35: items.append(dict(sev='warning',icon='🗺️',text=f"区域「{reg_gmv.index[0]}」占{reg_pct:.0f}%，区域过度集中"))

    return items

# ═══════════════════════════════════ HTML ════════════════════════════════════

def build_html(df, cfg, kpi_r, charts, ch_rows, cat_rows, insights, y, gmv0, ord0, aov0, cvr0, uv0, wow, cols=set()):
    role=cfg['role']
    has_uv='UV' in cols; has_new='是否新客' in cols
    ds=y.strftime('%Y年%m月%d日'); yd=y.strftime('%m-%d')
    dr=f"{df['日期'].min().strftime('%m-%d')} ~ {df['日期'].max().strftime('%m-%d')}"

    # KPI cards from config
    cards_html=''
    for kc in cfg['kpis']:
        k=kpi_r.get(kc['id'])
        if not k: continue
        v_fmt=_fmt(k['value'],kc['format'])
        delta=k['delta']
        if abs(delta)>0.1:
            d_cls,d_sym=('up','↑') if delta>0 else ('down','↓')
            dh=f'<span class="delta {d_cls}">{d_sym}{abs(delta):.1f}%</span>'
        else: dh=''
        extra=k.get('label_extra','')
        compare_label = ''
        if kc.get('compare') == 'dod': compare_label = f'<span class="date-range">（{yd} vs 前日）</span>'
        elif kc.get('compare') == 'wow': compare_label = f'<span class="date-range">（近7天 vs 前7天）</span>'
        else: compare_label = f'<span class="date-range">（{yd}）</span>'
        cards_html+=f'<div class="kpi-card"><div class="label">{kc["icon"]} {kc["label"]}{compare_label}</div><div class="value-row"><span class="value">{v_fmt}</span>{dh}</div>{f"<div class=extra>{extra}</div>" if extra else ""}</div>\n'

    # Insights
    ins_html='\n'.join(f'<div class="insight-item {i["sev"]}"><span class="icon">{i["icon"]}</span><span>{i["text"]}</span></div>' for i in insights)

    # Chart panels (in config order)
    chart_panels=''
    for ccfg in cfg['charts']:
        cid=ccfg['id']; fig=charts.get(cid)
        if fig is None: continue
        desc=ccfg.get('description','')
        chart_range = f'<span class="date-range">（{yd}）</span>' if '趋势' not in ccfg.get('title','') and '走势' not in ccfg.get('title','') else f'<span class="date-range">（{dr}）</span>'
        desc_html=f'<div class="chart-desc">{desc} {chart_range}</div>' if desc else f'<div class="chart-desc">{chart_range}</div>'
        chart_panels+=f'<div class="chart-section"><h3>{ccfg["title"]}</h3>{desc_html}{fig.to_html(full_html=False,include_plotlyjs=False)}</div>\n'

    # Channel table
    tbl_rows=''
    for r in ch_rows:
        dc,dsym=('tag-up','↑') if r['delta']>=0 else ('tag-down','↓')
        uv_cell=f'<td>{r["uv"]:,}</td><td>{r["cvr"]:.1f}%</td>' if has_uv else ''
        new_cell=f'<td>{r["new_gmv_share"]:.1f}%</td>' if has_new else ''
        tbl_rows+=f'<tr><td><strong>{r["ch"]}</strong></td><td>¥{r["gmv"]/10000:.1f}万</td><td>{r["orders"]}</td>{uv_cell}<td>¥{r["aov"]:.0f}</td>{new_cell}<td>{r["refund_rate"]:.1f}%</td><td><span class="tag {dc}">{dsym}{abs(r["delta"]):.1f}%</span></td></tr>\n'

    # Category table
    cat_rows_html=''
    for r in cat_rows:
        dc,dsym=('tag-up','↑') if r['wow']>=0 else ('tag-down','↓')
        cat_rows_html+=f'<tr><td><strong>{r["cat"]}</strong></td><td>¥{r["gmv"]/10000:.1f}万</td><td>{r["orders"]}</td><td><span class="tag {dc}\">{dsym}{abs(r["wow"]):.1f}%</span></td><td>{r["new_rate"]:.1f}%</td><td>{r["top_channel"]}</td></tr>\n'

    # Summary line
    summary=f'昨日 GMV {_fmt(gmv0,"money")}，{ord0:,} 笔订单，客单价 ¥{aov0:.0f}，转化率 {cvr0:.1f}%。{"周同比+"+str(round(wow,1))+"%，势头良好" if wow>0 else "周同比"+str(round(wow,1))+"%，需关注"}。'

    html=f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>{role["icon"]} {role["name"]} — {ds}</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--text:#1a1a2e;--muted:#888;--accent:#2563eb;--green:#10B981;--red:#EF4444;--orange:#F59E0B;--border:#e5e7eb;--shadow:0 2px 8px rgba(0,0,0,.05)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--text);padding:24px;line-height:1.6}}
.container{{max-width:1280px;margin:0 auto}}
.header{{background:linear-gradient(135deg,{role['header_gradient'][0]},{role['header_gradient'][1]});color:white;padding:28px 36px;border-radius:14px;margin-bottom:20px}}
.header h1{{font-size:26px;margin-bottom:6px}}
.header .meta{{font-size:13px;opacity:.75;margin-top:4px}}
.header .summary{{font-size:14px;margin-top:10px;padding:10px 16px;background:rgba(255,255,255,.12);border-radius:8px;line-height:1.6}}
/* KPI */
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:20px}}
.kpi-card{{background:var(--card);border-radius:12px;padding:16px 20px;box-shadow:var(--shadow);border-left:4px solid var(--accent)}}
.kpi-card:nth-child(1){{border-left-color:var(--accent)}}.kpi-card:nth-child(2){{border-left-color:var(--green)}}.kpi-card:nth-child(3){{border-left-color:var(--orange)}}
.kpi-card:nth-child(4){{border-left-color:var(--red)}}.kpi-card:nth-child(5){{border-left-color:'#8B5CF6'}}.kpi-card:nth-child(6){{border-left-color:'#06B6D4'}}
.kpi-card:nth-child(7){{border-left-color:'#EC4899'}}.kpi-card:nth-child(8){{border-left-color:'#F59E0B'}}.kpi-card:nth-child(9){{border-left-color:'#6366F1'}}
.kpi-card .label{{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}}
.kpi-card .value-row{{display:flex;align-items:baseline;gap:8px;margin-top:4px}}
.kpi-card .value{{font-size:26px;font-weight:700}}
.kpi-card .extra{{font-size:11px;color:var(--muted);margin-top:2px}}
.kpi-card .delta{{font-size:13px;font-weight:600;padding:2px 8px;border-radius:4px}}
.kpi-card .delta.up{{color:var(--green);background:#e6f9ed}}
.kpi-card .delta.down{{color:var(--red);background:#ffeaea}}
.date-range{{font-size:10px;color:#bbb;font-weight:400;text-transform:none;letter-spacing:0;margin-left:4px}}
/* Chart */
.chart-section{{background:var(--card);border-radius:12px;padding:18px 24px;margin-bottom:16px;box-shadow:var(--shadow)}}
.chart-section h3{{font-size:16px;margin-bottom:4px;color:#333}}
.chart-desc{{font-size:12px;color:var(--muted);margin-bottom:10px}}
.grid-2{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
@media(max-width:768px){{.grid-2{{grid-template-columns:1fr}}}}
/* Insights */
.insights-grid{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:20px}}
@media(max-width:768px){{.insights-grid{{grid-template-columns:1fr}}}}
.insight-item{{display:flex;align-items:flex-start;gap:10px;padding:10px 14px;border-radius:8px;font-size:13px;line-height:1.5}}
.insight-item.critical{{background:#fff5f5;border:1px solid #fecaca}}
.insight-item.warning{{background:#fffbeb;border:1px solid #fde68a}}
.insight-item.info{{background:#f0fdf4;border:1px solid #bbf7d0}}
.insight-item .icon{{font-size:18px;flex-shrink:0;margin-top:1px}}
/* Table */
.table-wrap{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{background:#f8f9fc;padding:10px 12px;text-align:left;font-weight:600;color:#555;border-bottom:2px solid #eef0f5;white-space:nowrap}}
td{{padding:9px 12px;border-bottom:1px solid #f0f1f5}}tr:hover td{{background:#fafbfd}}
.tag{{display:inline-block;padding:2px 7px;border-radius:4px;font-size:11px;font-weight:600}}
.tag-up{{background:#e6f9ed;color:var(--green)}}.tag-down{{background:#ffeaea;color:var(--red)}}
.footer{{text-align:center;padding:20px;color:#bbb;font-size:12px}}
</style></head><body><div class="container">
<div class="header"><h1>{role['icon']} {role['name']} — {ds}</h1>
<div class="meta">📅 {yd} &nbsp;|&nbsp; 📂 {dr}（14天）&nbsp;|&nbsp; 🕐 生成于 {datetime.now().strftime('%H:%M')}</div>
<div class="summary">💡 {summary}</div></div>
<div class="kpi-grid">{cards_html}</div>
<div class="insights-grid">{ins_html}</div>
<script src="https://cdn.plot.ly/plotly-3.6.0.min.js"></script>
{chart_panels}
<div class="grid-2">
{f'<div class="chart-section"><h3>📋 渠道运营明细（{yd}）</h3><div class="table-wrap"><table><tr><th>渠道</th><th>GMV</th><th>订单</th>{"<th>UV</th><th>CVR</th>" if "UV" in cols else ""}<th>AOV</th>{"<th>新客占比</th>" if "是否新客" in cols else ""}<th>退款率</th><th>环比</th></tr>{tbl_rows}</table></div></div>' if ch_rows else ""}
{f'<div class="chart-section"><h3>📋 品类运营明细（{yd}）</h3><div class="table-wrap"><table><tr><th>品类</th><th>GMV</th><th>订单</th><th>周环比</th>{"<th>新客占比</th>" if "是否新客" in cols else ""}<th>最佳渠道</th></tr>{cat_rows_html}</table></div></div>' if cat_rows else ""}
</div>
<div class="footer">数智智能体 · 运营日报 v2 · {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
</div></body></html>'''
    return html

# ═══════════════════════════════════ MAIN ════════════════════════════════════

def generate(data_path, output_dir=None, role='ops'):
    cfg=load_config(role)
    df,cols,provenance=load_data(data_path)
    # 数据驱动：扫描数据，自动决定有哪些 KPI/图表
    from data_scanner import scan_data, print_profile
    profile = scan_data(df)
    print_profile(profile)
    # 合并：角色配置选哪些，数据扫描定有哪些，取交集
    role_kpi_ids = {k['id'] for k in cfg.get('kpis', [])} if cfg.get('kpis') else None
    role_chart_ids = {c['id'] for c in cfg.get('charts', [])} if cfg.get('charts') else None
    all_kpis = profile['capabilities']['kpis']
    all_charts = profile['capabilities']['charts']
    # 如果角色有定义，只取角色关心的；否则取全部
    cfg['kpis'] = [k for k in all_kpis if role_kpi_ids is None or k['id'] in role_kpi_ids]
    cfg['charts'] = [c for c in all_charts if role_chart_ids is None or c['id'] in role_chart_ids]
    # 角色有优先级的按优先级排序
    if role_kpi_ids:
        prio = {k['id']: k.get('priority', 99) for k in cfg.get('kpis', [])}
        cfg['kpis'].sort(key=lambda k: prio.get(k['id'], 99))
    if role_chart_ids:
        prio = {c['id']: c.get('priority', 99) for c in cfg.get('charts', [])}
        cfg['charts'].sort(key=lambda c: prio.get(c['id'], 99))
    # 标记每列的来源，供审核使用
    for kpi in cfg['kpis']:
        kpi['provenance'] = provenance.get(kpi.get('source_col',''), 'unknown')
    print(f'   🔍 数据驱动: {len(cfg["kpis"])} KPI, {len(cfg["charts"])} 图表 (由数据自动决定)')
    kpi_r,d0,y,gmv0,ord0,aov0,cvr0,uv0,wow,w_gmv,w_gmv_p,ch_eff=compute_kpis(df,cols)
    charts=make_charts(df,d0,y,cfg['charts'])
    ch_rows,cat_rows=make_tables(df,kpi_r,y,cols)
    insights=make_insights(df,kpi_r,y,wow,ch_eff,cols)
    html=build_html(df,cfg,kpi_r,charts,ch_rows,cat_rows,insights,y,gmv0,ord0,aov0,cvr0,uv0,wow,cols)

    out_dir=output_dir or os.path.join(ROOT,'output','reports')
    os.makedirs(out_dir,exist_ok=True)
    fname=f"ops_report_{y.strftime('%Y%m%d')}_{datetime.now().strftime('%H%M%S')}.html"
    path=os.path.join(out_dir,fname)
    with open(path,'w',encoding='utf-8')as f: f.write(html)

    print(f'✅ 运营日报 v2: {path} ({os.path.getsize(path):,}B)')
    print(f'   KPI: GMV={_fmt(gmv0,"money")} | 订单={ord0:,} | CVR={cvr0:.1f}% | AOV=¥{aov0:.0f} | 周同比={wow:+.1f}%')
    print(f'   图表: {len(charts)} 张 | 洞察: {len(insights)} 条 | 表格: 渠道{len(ch_rows)}行 + 品类{len(cat_rows)}行')
    # 自动审核
    from report_auditor import audit, print_audit
    with open(path, encoding="utf-8") as f: html = f.read()
    ar = audit(pd.read_csv(data_path, encoding="utf-8-sig"), html)
    print_audit(ar, data_path, path)
    return path

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',required=True); p.add_argument('--role',default='ops'); p.add_argument('--output-dir',default=None)
    a=p.parse_args()
    path=generate(a.data,a.output_dir,a.role)
    os.system(f"open '{path}'")
    os.system(f"ln -sf '{path}' ~/Desktop/运营日报.html")
