"""
数据清洗模块 — 自动识别并清理原始数据中的无用信息。
用法:
    from data_cleaner import clean_dataframe
    clean_df, report = clean_dataframe(raw_df)
"""
import pandas as pd, numpy as np, re
from datetime import datetime

# ── 列名标准化：中文 → 英文 ──
COLUMN_NORMALIZE = {
    '日期': 'date', '时间': 'date', '下单时间': 'date', '订单日期': 'date',
    '支付时间': 'date', '成交时间': 'date', '交易日期': 'date', '下单日期': 'date',
    '销售额': 'total_amount', '销售金额': 'total_amount', '金额': 'total_amount',
    '收入': 'total_amount', 'GMV': 'total_amount', '实付金额': 'total_amount',
    '支付金额': 'total_amount', '实收金额': 'total_amount', '消费金额': 'total_amount',
    '成本': 'total_cost', '成本价': 'total_cost', '进货成本': 'total_cost',
    '数量': 'quantity', '销量': 'quantity', '件数': 'quantity',
    '销售数量': 'quantity', '购买数量': 'quantity', '下单件数': 'quantity',
    '品类': 'category', '商品类别': 'category', '商品分类': 'category',
    '类目': 'category', '分类': 'category',
    '商品名称': 'product_name', '商品名': 'product_name', '商品标题': 'product_name',
    '产品': 'product_name', '货品名称': 'product_name',
    '渠道': 'channel', '销售渠道': 'channel', '平台': 'channel',
    '来源': 'channel', '店铺': 'channel',
    '区域': 'region', '地区': 'region', '所在区域': 'region', '省份': 'region',
    '收货省份': 'region', '所在地区': 'region', '城市': 'city',
    '库存': 'inventory', '当前库存': 'inventory', '存货': 'inventory',
    'UV': 'uv', '访客': 'uv', '访客数': 'uv', '访客UV': 'uv',
    '访问量': 'uv', '曝光量': 'uv', '浏览': 'uv',
    '退款金额': 'refund_amount', '退款': 'refund_amount', '退款额': 'refund_amount',
    '订单号': 'order_id', '订单ID': 'order_id', '订单编号': 'order_id',
    '出库单号': 'outbound_id', '发票号': 'invoice_no',
    '单价': 'unit_price', '价格': 'unit_price', '售价': 'unit_price',
    '成交价': 'unit_price', '成交单价': 'unit_price',
    '客户ID': 'customer_id', '用户ID': 'customer_id',
    '客户名称': 'customer_name', '用户姓名': 'customer_name',
    '运费': 'freight', '配送费': 'freight',
    '仓库': 'warehouse', '所在仓库': 'warehouse',
    '商品ID': 'product_id', 'SKU': 'sku_id',
    '国家': 'country', '城市': 'city',
}

# ── 无用列检测规则 ──
def _is_url_column(series):
    """检测是否为 URL 列"""
    if series.dtype != 'object': return False
    sample = series.dropna().astype(str).head(50)
    sample = sample[sample.str.len() > 0]  # 排除空字符串
    if len(sample) == 0: return False
    url_count = sample.str.contains(r'https?://|www\.|\.com|\.cn|\.html', case=False, na=False).sum()
    return url_count > len(sample) * 0.3

def _is_image_column(series):
    """检测是否为图片路径列"""
    if series.dtype != 'object': return False
    sample = series.dropna().astype(str).head(50)
    sample = sample[sample.str.len() > 0]
    if len(sample) == 0: return False
    img_count = sample.str.contains(r'\.(?:jpg|jpeg|png|gif|webp|svg|bmp)', case=False, na=False).sum()
    return img_count > len(sample) * 0.3

def _is_html_column(series):
    """检测是否含 HTML 标签"""
    if series.dtype != 'object': return False
    sample = series.dropna().astype(str).head(20)
    html_count = sample.str.contains(r'<[a-z]+[>\s]', case=False, na=False).sum()
    return html_count > len(sample) * 0.5

def _is_useless_id(series, df):
    """检测是否为无意义的系统生成 ID（纯随机字符，非日期/名称/金额）"""
    if series.dtype != 'object' or series.nunique() != len(df):
        return False
    s = series.dropna().astype(str)
    if len(s) == 0: return False
    # 排除日期、价格、名称、描述
    if s.str.match(r'^\d{4}-\d{2}-\d{2}').all(): return False  # 日期
    if s.str.match(r'^[一-鿿\w\s\-]{2,30}$').all(): return False  # 名称/描述
    # 仅移除纯编码型ID：数字编号、字母数字组合编码(UUID/哈希/追踪号)
    if s.str.match(r'^\d+$').all(): return True  # 纯数字ID
    if s.str.match(r'^[A-Z]{2,4}\d{2,8}$').all(): return True  # TRK001, INV20260701
    if s.str.match(r'^[a-f0-9]{8,}$').all(): return True  # UUID/哈希
    return False

def _is_constant(series):
    """检测是否整列同一个值"""
    return series.nunique() <= 1

def _is_high_missing(series):
    """缺失率 > 80% 的列"""
    return series.isna().mean() > 0.8

def _is_duplicate_of(series, df):
    """检测是否与其他列完全重复"""
    for col in df.columns:
        if col != series.name and df[col].equals(series):
            return col
    return None

# ── 类型推断 ──
def _infer_type(series):
    """推断列的数据类型"""
    s = series.dropna()
    if len(s) == 0: return 'empty'
    # 日期
    if series.dtype == 'object':
        try:
            converted = pd.to_datetime(s, errors='coerce')
            if converted.notna().mean() > 0.8:
                return 'date'
        except: pass
    # 数值
    if series.dtype == 'object':
        try:
            converted = pd.to_numeric(s, errors='coerce')
            if converted.notna().mean() > 0.8:
                return 'float' if (converted % 1 != 0).any() else 'int'
        except: pass
    if pd.api.types.is_integer_dtype(series): return 'int'
    if pd.api.types.is_float_dtype(series): return 'float'
    if pd.api.types.is_datetime64_any_dtype(series): return 'date'
    if series.nunique() < min(30, len(series) * 0.1): return 'category'
    return 'text'


def clean_dataframe(df: pd.DataFrame) -> tuple:
    """
    清洗原始 DataFrame。

    Returns:
        (cleaned_df, report_dict)
        report = {
            'original': {rows, cols},
            'renamed': {old: new},
            'removed': [{col, reason}],
            'type_summary': {col: type},
            'warnings': [...],
            'cleaned': {rows, cols},
        }
    """
    original_cols = set(df.columns)
    report = {
        'original': {'rows': len(df), 'cols': len(df.columns)},
        'renamed': {},
        'removed': [],
        'type_summary': {},
        'warnings': [],
        'timestamp': datetime.now().isoformat(),
    }
    removed_cols = []

    for col in df.columns:
        if col in removed_cols:
            continue  # 已被标记为重复的列，跳过
        series = df[col]
        reason = None

        # 检测无用列
        if _is_url_column(series):
            reason = 'URL 列'
        elif _is_image_column(series):
            reason = '图片路径列'
        elif _is_html_column(series):
            reason = 'HTML 内容列'
        elif _is_useless_id(series, df):
            reason = '无意义 ID（每行唯一，无法聚合）'
        elif _is_constant(series):
            # 常量为 1 的数量/计数类列保留（可能是真实数据）
            if series.iloc[0] == 1 and any(kw in col for kw in ['数量','quantity','qty','件','count','计数']):
                pass  # 保留
            else:
                reason = f'常量列（值={series.iloc[0]}）'
        elif _is_high_missing(series):
            reason = f'缺失率 {series.isna().mean()*100:.0f}%'
        elif _is_duplicate_of(series, df):
            dup_col = _is_duplicate_of(series, df)
            if dup_col not in removed_cols:
                # 把当前列标记为重复（保留先出现的那个）
                reason = f'与「{dup_col}」完全重复'

        if reason:
            removed_cols.append(col)
            report['removed'].append({'column': col, 'reason': reason})
            continue

    # 删除无用列
    df = df.drop(columns=removed_cols)

    # 列名标准化
    rename_map = {}
    for col in df.columns:
        stripped = col.strip()
        if stripped in COLUMN_NORMALIZE:
            new_name = COLUMN_NORMALIZE[stripped]
            if new_name not in rename_map.values():
                rename_map[col] = new_name
        elif stripped != col:
            rename_map[col] = stripped

    if rename_map:
        df = df.rename(columns=rename_map)
        report['renamed'] = rename_map

    # 标记每列的来源
    provenance = {}
    for col in df.columns:
        if col in original_cols:
            provenance[col] = 'original'
        elif any(col == v for v in rename_map.values()):
            provenance[col] = 'renamed'  # 直接重命名 = 原始数据
        else:
            provenance[col] = 'synthetic'  # 清洗过程中补的默认值
    report['provenance'] = provenance

    # 类型推断 + 自动转换
    for col in df.columns:
        dtype = _infer_type(df[col])
        report['type_summary'][col] = dtype
        if dtype == 'date':
            df[col] = pd.to_datetime(df[col], errors='coerce')
        elif dtype in ('int', 'float'):
            df[col] = pd.to_numeric(df[col], errors='coerce')

    # 警告
    if df.isna().any().any():
        na_cols = {col: f'{df[col].isna().mean()*100:.0f}%' for col in df.columns if df[col].isna().any()}
        report['warnings'].append(f'存在缺失值: {na_cols}')

    report['cleaned'] = {'rows': len(df), 'cols': len(df.columns)}
    return df, report


def print_report(report: dict):
    """打印清洗报告"""
    print(f"📋 数据清洗报告")
    print(f"   原始: {report['original']['rows']:,} 行 × {report['original']['cols']} 列")
    print(f"   清洗后: {report['cleaned']['rows']:,} 行 × {report['cleaned']['cols']} 列")

    if report['renamed']:
        print(f"\n   🔄 列名标准化:")
        for old, new in report['renamed'].items():
            print(f"      {old} → {new}")

    if report['removed']:
        print(f"\n   🗑️ 移除列 ({len(report['removed'])}):")
        for item in report['removed']:
            print(f"      ❌ {item['column']}: {item['reason']}")

    if report['type_summary']:
        type_groups = {}
        for col, t in report['type_summary'].items():
            type_groups.setdefault(t, []).append(col)
        print(f"\n   📊 类型分布:")
        for t, cols in type_groups.items():
            print(f"      {t}: {len(cols)} 列 — {', '.join(cols[:5])}{'...' if len(cols)>5 else ''}")

    if report['warnings']:
        print(f"\n   ⚠️ 警告:")
        for w in report['warnings']:
            print(f"      {w}")

    print()
