"""
数据扫描器 — 读取数据后自动识别可用维度和指标，决定能分析什么。
"""
import pandas as pd, numpy as np

def scan_data(df: pd.DataFrame) -> dict:
    """扫描 DataFrame，返回数据画像。

    Returns:
        {
            'dimensions': {col: {type, cardinality, samples}},
            'metrics': {col: {type, sum, mean, null_rate}},
            'time': {granularity, range, has_trend, has_seasonality},
            'capabilities': {
                'kpis': [建议的KPI列表],
                'charts': [建议的图表列表],
                'comparisons': [可用的对比维度],
                'insights': [可用的洞察类型],
            },
            'warnings': [数据质量问题],
        }
    """
    cols = set(df.columns)
    profile = {'dimensions': {}, 'metrics': {}, 'time': {}, 'capabilities': {}, 'warnings': []}

    # ── 1. 识别维度列（分类、低基数文本） ──
    DIM_KEYWORDS = {
        '渠道': ['渠道','channel','平台','店铺','店铺名称','品牌','brand','来源','source','卖家','seller'],
        '品类': ['品类','category','类别','分类','商品类别','商品分类','类目','product_category'],
        '区域': ['区域','region','地区','省份','城市','city','国家','country','发货地址','所在地区'],
        '时段': ['时段','hour','小时','时间'],
        '客户': ['customer_id','客户ID','买家ID','用户ID','customer','客户','是否新客','性别','年龄'],
    }

    for dim_name, keywords in DIM_KEYWORDS.items():
        for kw in keywords:
            if kw in df.columns:
                s = df[kw]
                cardinality = s.nunique()
                profile['dimensions'][kw] = {
                    'type': dim_name,
                    'cardinality': cardinality,
                    'samples': list(s.dropna().head(5).values),
                    'null_rate': s.isna().mean(),
                }

    # ── 2. 识别指标列（数值型） ──
    METRIC_KEYWORDS = {
        '销售金额': ['销售金额','total_amount','金额','GMV','销售额','amount','价格','price','单价','unit_price'],
        '数量': ['数量','quantity','qty','销量','件数','出库数量'],
        '成本': ['成本','total_cost','cost','成本价'],
        '退款': ['退款金额','退款','refund_amount','refund'],
        'UV': ['UV','uv','访客','访客UV','访客数','曝光量','浏览'],
        '客单价': ['客单价','aov','avg_order_value'],
    }

    for metric_name, keywords in METRIC_KEYWORDS.items():
        for kw in keywords:
            if kw in df.columns:
                s = pd.to_numeric(df[kw], errors='coerce')
                if s.notna().sum() > 0:
                    profile['metrics'][kw] = {
                        'type': metric_name,
                        'sum': s.sum(),
                        'mean': s.mean(),
                        'max': s.max(),
                        'null_rate': s.isna().mean(),
                    }

    # ── 3. 时间维度 ──
    TIME_KEYWORDS = ['日期','date','时间','下单时间','订单日期','支付时间','成交时间','InvoiceDate','Order Date']
    date_col = None
    for kw in TIME_KEYWORDS:
        if kw in df.columns:
            try:
                s = pd.to_datetime(df[kw], errors='coerce')
                if s.notna().sum() > len(df) * 0.5:
                    date_col = kw
                    # Check granularity
                    daily = s.dt.date.nunique()
                    monthly = s.dt.to_period('M').nunique()
                    profile['time'] = {
                        'column': kw,
                        'min': s.min(),
                        'max': s.max(),
                        'days': (s.max() - s.min()).days,
                        'unique_dates': daily,
                        'granularity': 'daily' if daily >= 7 else ('single' if daily <= 1 else 'sparse'),
                        'has_trend': daily >= 7,
                        'has_wow': daily >= 14,
                    }
                    break
            except:
                pass
    if not profile['time']:
        profile['time'] = {'granularity': 'none', 'has_trend': False, 'has_wow': False}

    # ── 4. 能力推导 ──
    dims = profile['dimensions']
    mets = profile['metrics']
    time = profile['time']
    caps = profile['capabilities']

    # KPIs — 只生成数据能支撑的
    kpis = []
    has_amt = any(mets[k]['type']=='销售金额' for k in mets)
    has_qty = any(mets[k]['type']=='数量' for k in mets)
    has_uv = any(mets[k]['type']=='UV' for k in mets)
    has_cost = any(mets[k]['type']=='成本' for k in mets)
    has_ref = any(mets[k]['type']=='退款' for k in mets)

    if has_amt:
        amt_col = next(k for k in mets if mets[k]['type']=='销售金额')
        kpis.append({'id':'gmv','label':'GMV','icon':'💰','format':'money',
                     'compare':'dod' if time['has_trend'] else None,
                     'source': f'{amt_col}.sum()  ← 原始数据'})
        kpis.append({'id':'orders','label':'订单数','icon':'📦','format':'number',
                     'compare':'dod' if time['has_trend'] else None,
                     'source': 'len(df)  ← 行数'})
        kpis.append({'id':'aov','label':'客单价','icon':'🛒','format':'money',
                     'source': 'GMV/订单数  ← 派生计算'})
    if has_uv:
        kpis.append({'id':'cvr','label':'转化率','icon':'🎯','format':'percent',
                     'compare':'dod' if time['has_trend'] else None,
                     'source': '订单数/UV  ← 派生计算'})
        uv_col = next(k for k in mets if mets[k]['type']=='UV')
        kpis.append({'id':'uv','label':'UV','icon':'👁️','format':'number',
                     'source': f'{uv_col}.sum()  ← 原始数据'})
    if has_cost and has_amt:
        kpis.append({'id':'gross_margin','label':'毛利率','icon':'💹','format':'percent',
                     'source': '(GMV-成本)/GMV  ← 派生计算'})
    if has_ref and has_amt:
        kpis.append({'id':'refund_rate','label':'退款率','icon':'🔄','format':'percent',
                     'source': '退款/GMV  ← 派生计算'})
    if time['has_trend'] and has_amt:
        kpis.append({'id':'wow','label':'周同比','icon':'📈','format':'percent_delta',
                     'compare':'wow' if time['has_wow'] else None,
                     'source': '近7天GMV/前7天GMV-1  ← 派生计算'})
    caps['kpis'] = kpis

    # Charts — 匹配维度×指标
    charts = []
    ch_dim = next((k for k in dims if dims[k]['type']=='渠道'), None)
    cat_dim = next((k for k in dims if dims[k]['type']=='品类'), None)
    reg_dim = next((k for k in dims if dims[k]['type']=='区域'), None)
    hr_dim = next((k for k in dims if dims[k]['type']=='时段'), None)

    if has_amt:
        if ch_dim:
            charts.append({'id':'channel_bar','type':'bar','title':f'{ch_dim} GMV 对比',
                          'source': f'groupby({ch_dim})[{amt_col}].sum()'})
            charts.append({'id':'channel_pie','type':'pie','title':f'{ch_dim} 占比',
                          'source': f'{ch_dim}.value_counts()'})
        if cat_dim:
            charts.append({'id':'category_rank','type':'bar_h','title':f'{cat_dim} GMV 排名',
                          'source': f'groupby({cat_dim})[{amt_col}].sum()'})
        if reg_dim:
            charts.append({'id':'region_bar','type':'bar','title':f'{reg_dim} 分布',
                          'source': f'groupby({reg_dim})[{amt_col}].sum()'})
        if ch_dim and cat_dim:
            charts.append({'id':'heatmap','type':'heatmap','title':f'{ch_dim}×{cat_dim} 矩阵',
                          'source': f'pivot({ch_dim}, {cat_dim}, {amt_col})'})
        if time['has_trend']:
            charts.append({'id':'daily_trend','type':'dual_axis','title':'每日GMV趋势',
                          'source': f'groupby(date)[{amt_col}].sum()  ← 原始数据聚合'})
            if cat_dim:
                charts.append({'id':'category_trend','type':'line','title':f'TOP品类日趋势',
                              'source': f'groupby(date,{cat_dim})[{amt_col}].sum()'})
        if ch_dim and has_uv:
            charts.append({'id':'channel_cvr','type':'bar_dual','title':f'{ch_dim} GMV&转化率',
                          'source': f'{ch_dim} GMV + CVR  ← 派生计算'})
    caps['charts'] = charts

    # Insights
    insights = []
    if time['has_trend'] and has_amt:
        insights.append({'id':'wow_alert','label':'周同比告警','severity':'warning',
                        'rule':'近7天较前7天变化>|20%|'})
    if has_ref and has_amt:
        insights.append({'id':'refund_spike','label':'退款异常','severity':'warning',
                        'rule':'退款率>5%'})
    if ch_dim:
        insights.append({'id':'channel_concentration','label':'渠道集中度','severity':'warning',
                        'rule':f'TOP1 {ch_dim}占比>40%'})
        insights.append({'id':'top_channel','label':'最佳渠道','severity':'info'})
    if cat_dim:
        insights.append({'id':'category_surge','label':'品类飙升','severity':'info',
                        'rule':'品类周环比>30%' if time['has_wow'] else '品类排名第1'})
    caps['insights'] = insights

    # ── 5. 数据质量 ──
    for k, v in mets.items():
        if v['null_rate'] > 0.3:
            profile['warnings'].append(f"「{k}」缺失率 {v['null_rate']*100:.0f}%")
    for k, v in dims.items():
        if v['null_rate'] > 0.3:
            profile['warnings'].append(f"「{k}」缺失率 {v['null_rate']*100:.0f}%")

    return profile


def print_profile(profile: dict):
    """打印数据画像"""
    print(f"\n{'─'*50}")
    print(f"  📊 数据画像 — 自动识别")
    print(f"{'─'*50}")

    dims = profile['dimensions']
    mets = profile['metrics']
    time = profile['time']
    caps = profile['capabilities']

    if dims:
        print(f"\n  🔍 分析维度 ({len(dims)})：")
        for k, v in dims.items():
            print(f"     {v['type']}: 「{k}」({v['cardinality']}个不同值)  例: {v['samples'][:3]}")

    if mets:
        print(f"\n  📈 数据指标 ({len(mets)})：")
        for k, v in mets.items():
            print(f"     {v['type']}: 「{k}」  合计={v['sum']:,.0f}  均值={v['mean']:,.1f}  null={v['null_rate']:.0%}")

    print(f"\n  🕐 时间: {time.get('granularity','none')}  "
          f"({time.get('unique_dates','?')}天, {'支持周同比' if time.get('has_wow') else '不支持周同比'})")

    print(f"\n  📋 可生成:")
    print(f"     KPI: {len(caps['kpis'])} 个 — {[k['label'] for k in caps['kpis']]}")
    print(f"     图表: {len(caps['charts'])} 个 — {[c['title'] for c in caps['charts']]}")
    print(f"     洞察: {len(caps['insights'])} 种")

    if profile['warnings']:
        print(f"\n  ⚠️ 数据质量:")
        for w in profile['warnings']:
            print(f"     {w}")
    print()
