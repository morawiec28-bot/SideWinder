import streamlit as st
import pandas as pd
import sqlite3
import os
import time
import base64
import google.generativeai as genai
from datetime import datetime, timedelta
from dotenv import load_dotenv

try:
    from sp_api.api import Inventories, Reports
    from sp_api.base import Marketplaces
except ImportError:
    Inventories = None
    Reports = None
    Marketplaces = None

try:
    from sp_inventory_sync import run_inventory_sync
    SP_SYNC_AVAILABLE = True
except ImportError:
    SP_SYNC_AVAILABLE = False

# --- Configuration & State Management ---
load_dotenv()
DB_PATH = "data/overrides.db"
os.makedirs("data", exist_ok=True)

st.set_page_config(page_title="SideWinder", layout="wide", initial_sidebar_state="expanded", page_icon="🎯")

def get_current_theme_file():
    config_path = ".streamlit/config.toml"
    if os.path.exists(config_path):
        with open(config_path, "r") as f:
            c = f.read()
            if 'base="light"' in c:
                return "Light"
    return "Dark"

def apply_instant_theme():
    # Priority: 1. Widget State, 2. Session State, 3. Config File
    if "theme_toggle_widget" in st.session_state:
        st.session_state.theme = st.session_state.theme_toggle_widget
    
    if "theme" not in st.session_state:
        st.session_state.theme = get_current_theme_file()
    
    if st.session_state.theme == "Dark":
        bg, text, s_bg = "#0f172a", "#f8fafc", "#1e293b"
    else:
        bg, text, s_bg = "#f8fafc", "#0f172a", "#f1f5f9"
        
    st.markdown(f"""
        <style>
        .stApp {{ background-color: {bg} !important; color: {text} !important; }}
        [data-testid="stSidebar"] {{ background-color: {s_bg} !important; }}
        [data-testid="stHeader"] {{ background-color: {bg}cc !important; }}
        /* Ensure text in metrics and other blocks respects theme */
        .stMarkdown, .stText, [data-testid="stMetricLabel"] {{ color: {text} !important; }}
        </style>
    """, unsafe_allow_html=True)

apply_instant_theme()

st.markdown("""
<style>
[data-testid="stMetricValue"], [data-testid="stMetricDelta"] {
    color: #10b981 !important;
    font-weight: 800 !important;
}
[data-testid="metric-container"] {
    border: 1px solid rgba(128, 128, 128, 0.2) !important;
    border-radius: 8px !important;
    padding: 1rem !important;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05) !important;
}

/* 360 View Header Color Coding */
[data-testid="stDataFrame"] {
    --mustard: rgba(234, 179, 8, 0.2) !important;
    --blue: rgba(59, 130, 246, 0.2) !important;
    --purple: rgba(168, 85, 247, 0.2) !important;
    --orange: rgba(249, 115, 22, 0.2) !important;
    --gold: rgba(250, 204, 21, 0.3) !important;
    --green: rgba(16, 185, 129, 0.2) !important;
}
</style>
""", unsafe_allow_html=True)

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS overrides (sku TEXT PRIMARY KEY, monthly_vol_override INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS last_sync (id INTEGER PRIMARY KEY, timestamp TEXT)''')
    # Competitor pricing / data
    c.execute('''CREATE TABLE IF NOT EXISTS live_prices (sku TEXT PRIMARY KEY, current_price REAL, sales_rank INTEGER, last_updated TEXT)''')
    # Bot Engagement logs
    c.execute('''CREATE TABLE IF NOT EXISTS system_meta (key TEXT PRIMARY KEY, value TEXT)''')
    conn.commit()
    conn.close()

def get_overrides():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM overrides", conn)
    conn.close()
    return df

def save_override(sku, field, value):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(f"INSERT OR REPLACE INTO overrides (sku, {field}) VALUES (?, ?)", (sku, value))
    conn.commit()
    conn.close()

def get_last_sync():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT timestamp FROM last_sync ORDER BY id DESC LIMIT 1")
    res = c.fetchone()
    conn.close()
    return datetime.strptime(res[0], "%Y-%m-%d %H:%M:%S") if res else None

def set_last_sync():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT INTO last_sync (timestamp) VALUES (?)", (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),))
    conn.commit()
    conn.close()

def format_acos(val):
    try:
        val = float(val)
        if val > 35: return 'color: white; background-color: #ef4444; font-weight: bold'
        if val > 20: return 'color: black; background-color: #fbbf24'
        return 'color: white; background-color: #10b981'
    except: return ''

def format_abc(val):
    if val == 'A':
        return 'background-color: rgba(16, 185, 129, 0.2); color: #047857; font-weight: bold'
    elif val == 'B':
        return 'background-color: rgba(245, 158, 11, 0.2); color: #d97706; font-weight: bold'
    elif val == 'C':
        return 'background-color: rgba(239, 68, 68, 0.2); color: #b91c1c; font-weight: bold'
    return 'color: #475569'

def safe_calc_ads(row):
    try:
        total = float(row.get('30 Day Sales', 0))
        ppc = float(row.get('PPC SALES', 0))
        if total <= 0: return 0
        return ppc / total
    except: return 0

def calculate_recommendation(row):
    try:
        fba = float(row.get('Total FBA', 0)) if str(row.get('Total FBA')) != '—' else 0
        proj = float(row.get('Avg Projector', 0)) if str(row.get('Avg Projector')) != '—' else 0
        excess = float(row.get('Excess Units', 0)) if str(row.get('Excess Units')) != '—' else 0
        ads_pct = float(row.get('% Ads/Org', 0)) if str(row.get('% Ads/Org')) != '—' else 0
        
        # Pull PPC metrics for deep logic
        ppc_sales = pd.to_numeric(row.get('PPC SALES', 0), errors='coerce') or 0
        total_sales = pd.to_numeric(row.get('30 Day Sales', 0), errors='coerce') or 0
        ppc_spend = pd.to_numeric(row.get('PPC Spend', 0), errors='coerce') or 0
        
        acos = (ppc_spend / ppc_sales) if ppc_sales > 0 else 0
        tacos = (ppc_spend / total_sales) if total_sales > 0 else 0
        organic_pct = 1.0 - ads_pct

        primary = "✅ TARGETS OPTIMAL"
        badges = []

        # --- Secondary Signal Logic ---
        if proj == 0 and fba > 0:
            badges.append("💀 DEAD STOCK")
        
        if acos > 0.35 and tacos > 0.15:
            badges.append("🔥 MARGIN EROSION")
        elif acos > 0.35:
            badges.append("⚠️ HIGH ACOS")
            
        if organic_pct > 0.80 and fba < (proj * 0.5):
            badges.append("💎 PROTECT ORGANIC")

        # --- Primary Priority Logic ---
        if fba == 0 and proj == 0:
            primary = "💤 INACTIVE"
            badges = [] # Clear noise for inactive items
        elif fba < (proj * 0.5):
            primary = "🚨 REORDER IMMEDIATELY (Stockout Risk)"
        elif excess > 50:
            primary = "📉 EXCESS DETECTED (Run Deal/Liquidate)"
        elif ads_pct > 0.6:
            primary = "💸 HIGH AD RELIANCE (Optimize ACoS)"
        elif "💀 DEAD STOCK" in badges:
            primary = "💀 DEAD STOCK (Liquidate ASAP)"

        # Combine for display
        badge_str = " | ".join(badges)
        return f"{primary} [{badge_str}]" if badges else primary

    except (ValueError, TypeError):
        return "⚠️ DATA ERROR"


init_db()
overrides_df = get_overrides()

if os.path.exists("targets_source.xlsx"):
    df_main = pd.read_excel("targets_source.xlsx", sheet_name="Targets", skiprows=2)
else:
    df_main = pd.DataFrame(columns=['SKU', 'ASIN', 'Retail Price', '30 Day Sales', 'Total FBA'])

# Load sync data
sync_df = pd.DataFrame()
if os.path.exists("data/last_sync.csv"):
    sync_df = pd.read_csv("data/last_sync.csv")

df_merged = df_main.merge(overrides_df, left_on='SKU', right_on='sku', how='left')

try:
    conn = sqlite3.connect("data/overrides.db")
    df_live = pd.read_sql_query("SELECT sku as lp_sku, current_price as `Our Current Price` FROM our_live_prices", conn)
    conn.close()
    if not df_live.empty:
        df_merged = df_merged.merge(df_live, left_on='SKU', right_on='lp_sku', how='left')
        df_merged = df_merged.drop(columns=['lp_sku'])
except Exception:
    pass

if 'Our Current Price' not in df_merged.columns:
    df_merged['Our Current Price'] = 0.0


if not df_merged.empty and not sync_df.empty:
    df_merged["SKU_upper"] = df_merged["SKU"].astype(str).str.upper().str.strip()
    
    # Target columns to pull from sync data
    sync_cols = ["FBA Available", "Reserved", "Inbound (Pending)", "Total FBA", "Excess Units", "Excess Flag", "Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales", "PPC SALES", "PPC Spend", "PPC ACOS"]
    
    # Ensure they exist in sync_df before merging
    valid_sync_cols = [c for c in sync_cols if c in sync_df.columns]
    
    merged_with_sync = df_merged.merge(sync_df[["SKU"] + valid_sync_cols], left_on="SKU_upper", right_on="SKU", how="left", suffixes=("", "_sync"))
    
    # Priority update: If SP-API sync data exists for a column, overwrite the spreadsheet data
    for col in valid_sync_cols:
        sync_col = f"{col}_sync" if f"{col}_sync" in merged_with_sync.columns else col
        if sync_col in merged_with_sync.columns:
            valid_mask = (merged_with_sync[sync_col].notna()) & (merged_with_sync[sync_col] != '—')
            if col in ["Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales", "PPC SALES", "PPC Spend", "PPC ACOS"]:
                # Ensure the target column is float first to prevent dtype incompatibility errors when assigning
                merged_with_sync[col] = pd.to_numeric(merged_with_sync[col], errors='coerce').astype(float)
                merged_with_sync.loc[valid_mask, col] = pd.to_numeric(merged_with_sync.loc[valid_mask, sync_col], errors="coerce").fillna(0).astype(float)
            else:
                merged_with_sync.loc[valid_mask, col] = merged_with_sync.loc[valid_mask, sync_col]

    df_merged = merged_with_sync.drop(columns=[c for c in merged_with_sync.columns if c.endswith("_sync") or c == "SKU_upper"], errors="ignore")

if "FBA Available" not in df_merged.columns:
    df_merged["FBA Available"] = df_merged.get("Units Available", 0).fillna(0)
if "Reserved" not in df_merged.columns:
    df_merged["Reserved"] = 0
if "Inbound (Pending)" not in df_merged.columns:
    df_merged["Inbound (Pending)"] = df_merged.get("Units Pending", 0).fillna(0)
if "Total FBA" not in df_merged.columns:
    df_merged['Total FBA'] = pd.to_numeric(df_merged['FBA Available'].replace('—', 0), errors='coerce').fillna(0) + pd.to_numeric(df_merged['Reserved'].replace('—', 0), errors='coerce').fillna(0) + pd.to_numeric(df_merged['Inbound (Pending)'].replace('—', 0), errors='coerce').fillna(0)
if "Excess Units" not in df_merged.columns:
    df_merged["Excess Units"] = 0

# 3. Recalculate KPIs based on Live Data
def safe_calc_proj(row):
    """
    SideWinder Smart Volume Engine (Hybrid: Momentum + Stockout Compensation)
    """
    u7 = float(row.get('Units Sold 7 Days', 0)) if str(row.get('Units Sold 7 Days')) not in ['—', 'nan', ''] else 0
    u30 = float(row.get('Units Sold 30 Days', 0)) if str(row.get('Units Sold 30 Days')) not in ['—', 'nan', ''] else 0
    fba_avail = float(row.get('FBA Available', 0)) if str(row.get('FBA Available')) not in ['—', 'nan', ''] else 0

    daily_7d = u7 / 7
    daily_30d = u30 / 30

    # 1. Stockout Logic: If 7-day is 0 but 30-day is positive, and stock is very low, 
    # we assume they were only in stock for a portion of the month. 
    # A conservative proxy: multiply the 30-day average by a 1.25x correction factor to account for lost days.
    if u7 == 0 and u30 > 0 and fba_avail <= 1:
        smart_daily = daily_30d * 1.25

    # 2. Inactivity Logic: If both are 0, projected volume is 0
    elif u7 == 0 and u30 == 0:
        smart_daily = 0

    # 3. Standard Momentum Condition (Healthy Stock)
    # Weight the recent 7 days heavier (60%) to catch acceleration/deceleration.
    else:
        smart_daily = (daily_7d * 0.6) + (daily_30d * 0.4)

    return smart_daily * 30

df_merged['Avg Projector'] = df_merged.apply(safe_calc_proj, axis=1)
df_merged['Monthly Unit Volume'] = pd.to_numeric(df_merged.get('monthly_vol_override', pd.NA), errors='coerce').fillna(df_merged['Avg Projector'])

# Derive PPC Spend if not present (Spend = PPC SALES * PPC ACOS)
if 'PPC Spend' not in df_merged.columns:
    _ppc_sales = pd.to_numeric(df_merged.get('PPC SALES', 0), errors='coerce').fillna(0)
    _ppc_acos = pd.to_numeric(df_merged.get('PPC ACOS', 0), errors='coerce').fillna(0)
    df_merged['PPC Spend'] = _ppc_sales * _ppc_acos
df_merged['% Ads/Org'] = df_merged.apply(safe_calc_ads, axis=1)
df_merged['Recommendation'] = df_merged.apply(calculate_recommendation, axis=1)
# Map local overrides to display columns
if 'product_category' in df_merged.columns:
    df_merged['Product Category'] = df_merged['product_category']
elif 'Projection Grouping' in df_merged.columns:
    df_merged['Product Category'] = df_merged['Projection Grouping']
else:
    df_merged['Product Category'] = 'Uncategorized'

# ABC Pareto Classification (Revenue Based)
if 'ABC Class' not in df_merged.columns:
    df_merged['30 Day Sales Num'] = pd.to_numeric(df_merged['30 Day Sales'].astype(str).str.replace('$', '').str.replace(',', '').str.replace('—', '0'), errors='coerce').fillna(0)
    abc_calc = df_merged[['SKU', '30 Day Sales Num']].copy().sort_values(by='30 Day Sales Num', ascending=False)
    total_abc_sales = abc_calc['30 Day Sales Num'].sum()

    if total_abc_sales > 0:
        abc_calc['Cum_Pct'] = abc_calc['30 Day Sales Num'].cumsum() / total_abc_sales
        abc_calc['ABC Class'] = abc_calc['Cum_Pct'].apply(lambda pct: 'A' if pct <= 0.70 else ('B' if pct <= 0.90 else 'C'))
    else:
        abc_calc['ABC Class'] = 'C'

    df_merged = df_merged.merge(abc_calc[['SKU', 'ABC Class']], on='SKU', how='left')
    df_merged.drop(columns=['30 Day Sales Num'], inplace=True)

st.session_state.df_merged = df_merged

if 'Retail Price' not in df_merged.columns:
    df_merged['Retail Price'] = 0

# Load logo as base64 for embedding
base64_logo = ""
if os.path.exists("logo.jpg"):
    with open("logo.jpg", "rb") as f:
        base64_logo = base64.b64encode(f.read()).decode()

# Sidebar
st.sidebar.header("🕹️ Control Node")

# --- Theme Switcher ---
def set_theme_file(theme_name):
    os.makedirs(".streamlit", exist_ok=True)
    if theme_name == "Dark":
        config_str = '''[theme]
base="dark"
primaryColor="#0d9488"
backgroundColor="#0f172a"
secondaryBackgroundColor="#1e293b"
textColor="#f8fafc"
'''
    else:
        config_str = '''[theme]
base="light"
primaryColor="#0f766e"
backgroundColor="#f8fafc"
secondaryBackgroundColor="#f1f5f9"
textColor="#0f172a"
'''
    with open(".streamlit/config.toml", "w") as f:
        f.write(config_str)

theme_choice = st.sidebar.radio("🎨 Theme", ["Dark", "Light"], 
                                 index=0 if st.session_state.theme == "Dark" else 1, 
                                 horizontal=True, key="theme_toggle_widget")

if theme_choice != st.session_state.theme:
    st.session_state.theme = theme_choice
    set_theme_file(theme_choice)
    st.rerun()

# Apply immediate CSS injection for seamless transition
if st.session_state.theme == "Dark":
    st.markdown("""
        <style>
        .stApp { background-color: #0f172a; color: #f8fafc; }
        [data-testid="stSidebar"] { background-color: #1e293b; }
        </style>
    """, unsafe_allow_html=True)
else:
    st.markdown("""
        <style>
        .stApp { background-color: #f8fafc; color: #0f172a; }
        [data-testid="stSidebar"] { background-color: #f1f5f9; }
        </style>
    """, unsafe_allow_html=True)

st.sidebar.markdown("---")
st.sidebar.info(f"Loaded {len(df_merged)} ASINs into SideWinder.")

col_main = st.container()

with col_main:
    st.markdown("""
        <div style='display: flex; align-items: center; gap: 25px; margin-bottom: 25px;'>
            <img src="data:image/jpeg;base64,{}" width="180">
            <h1 style='margin: 0; padding: 0; font-size: 3.5rem; font-weight: 800; letter-spacing: -0.05em; line-height: 1;'>SideWinder Dashboard</h1>
        </div>
        """.format(base64_logo), unsafe_allow_html=True)
    
    # Sync Status Header
    last_sync = get_last_sync()
    if last_sync:
        elapsed_hours = (datetime.now() - last_sync).total_seconds() / 3600
        sync_str = last_sync.strftime("%Y-%m-%d %H:%M:%S")
        if elapsed_hours < 4:
            st.markdown(f"**Last Refreshed:** `{sync_str}` ✅ (Data Fresh)")
        else:
            st.markdown(f"**Last Refreshed:** `{sync_str}` ⚠️ (Data Stale)")
    else:
        st.markdown("**Last Refreshed:** `Never` ⚠️")

    st.caption("Data based on last 30 days actuals and next 30 days estimates. Refreshed automatically on data pull.")

    total_sales = pd.to_numeric(df_merged['30 Day Sales'], errors='coerce').fillna(0).sum()
    total_ppc_sales = pd.to_numeric(df_merged['PPC SALES'], errors='coerce').fillna(0).sum()
    total_organic_sales = total_sales - total_ppc_sales
    organic_sales_pct = (total_organic_sales / total_sales) if total_sales > 0 else 0
    
    total_units_sold_30d = pd.to_numeric(df_merged['Units Sold 30 Days'], errors='coerce').fillna(0).sum()
    total_estimated_volume = pd.to_numeric(df_merged['Monthly Unit Volume'], errors='coerce').fillna(0).sum()
    
    retail_price = pd.to_numeric(df_merged['Retail Price'], errors='coerce').fillna(0)
    monthly_vol = pd.to_numeric(df_merged['Monthly Unit Volume'], errors='coerce').fillna(0)
    estimated_sales_next_30d = (monthly_vol * retail_price).sum()
    
    ppc_sales_series = pd.to_numeric(df_merged['PPC SALES'], errors='coerce').fillna(0)
    ppc_spend_series = pd.to_numeric(df_merged.get('PPC Spend', pd.Series([0]*len(df_merged))), errors='coerce').fillna(0)
    total_ppc_spend = ppc_spend_series.sum()
    
    total_acos = (total_ppc_spend / total_ppc_sales) if total_ppc_sales > 0 else 0
    total_tacos = (total_ppc_spend / total_sales) if total_sales > 0 else 0

    # Pages
    page = st.sidebar.radio("🧭 Navigation", 
                            ["🦅 War Room Dashboard",
                             "📊 360-View ASIN", 
                             "💰 Profitability", 
                             "⚔️ Competitor Tracker"])

    if page == "🦅 War Room Dashboard":
        from war_room_tab import render_war_room_tab
        render_war_room_tab()

    elif page == "📊 360-View ASIN":
        head_c1, head_c2 = st.columns([0.8, 0.2])
        head_c1.markdown("### 📊 360-View ASIN")
        if SP_SYNC_AVAILABLE:
            if head_c2.button("🔄 Sync with SP-API", use_container_width=True):
                with st.spinner("Syncing data via Amazon SP-API... This takes a few moments."):
                    pairs = list(zip(df_merged["SKU"].astype(str).str.upper().str.strip(), df_merged["ASIN"].astype(str).str.strip()))
                    seen_s = set()
                    unique_pairs = []
                    for p in pairs:
                        if p[0] not in seen_s and p[0] not in ("SKU", "NAN", ""):
                            seen_s.add(p[0])
                            unique_pairs.append(p)
                    result_df = run_inventory_sync(unique_pairs)
                    if result_df is not None and not result_df.empty:
                        result_df.to_csv("data/last_sync.csv", index=False)
                        with open("data/last_sync_time.txt", "w") as f: f.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC"))
                    set_last_sync()
                    st.rerun()
        
        # Dashboard KPIs (Global)
        kpi1, kpi2, kpi3, kpi4 = st.columns(4)
        kpi1.metric("Total Sales (30d)", f"${total_sales:,.2f}")
        kpi2.metric("Organic Sales (30d)", f"${total_organic_sales:,.2f}")
        kpi3.metric("PPC Sales (30d)", f"${total_ppc_sales:,.2f}")
        kpi4.metric("% Organic Sales", f"{organic_sales_pct:.1%}")

        st.markdown("---")
        
        kpi5, kpi6, kpi7, kpi8, kpi9 = st.columns(5)
        kpi5.metric("Units Sold (30d)", f"{total_units_sold_30d:,.0f}")
        kpi6.metric("Estimated Sales (next 30d)", f"${estimated_sales_next_30d:,.2f}")
        kpi7.metric("Estimated Volume (next 30d)", f"{total_estimated_volume:,.0f}")
        kpi8.metric("ACoS (30d)", f"{total_acos:.1%}")
        kpi9.metric("TACoS (30d)", f"{total_tacos:.1%}")

        st.markdown("---")

        # Filter UI
        f1, f2, f3, f4 = st.columns([0.2, 0.2, 0.2, 0.4])
        _sku_options = sorted(df_merged['SKU'].dropna().unique().tolist())
        sku_filter = f1.selectbox("Filter SKU", ["All"] + _sku_options)
        
        _cat_options = sorted(df_merged['Product Category'].dropna().unique().tolist())
        cat_filter = f2.selectbox("Filter Category", ["All"] + _cat_options)
        
        abc_filter = f3.selectbox("Filter ABC Class", ["All", "A", "B", "C"])
        
        rec_filter = f4.selectbox("Filter Recommendation", ["All", "🚨 REORDER IMMEDIATELY (Stockout Risk)", "📉 EXCESS DETECTED (Run Deal/Liquidate)", "💸 HIGH AD RELIANCE (Optimize ACoS)", "💀 DEAD STOCK (Liquidate ASAP)", "✅ TARGETS OPTIMAL"])

        df_display = df_merged.copy()
        if sku_filter != "All": df_display = df_display[df_display['SKU'] == sku_filter]
        if cat_filter != "All": df_display = df_display[df_display['Product Category'] == cat_filter]
        if abc_filter != "All": df_display = df_display[df_display['ABC Class'] == abc_filter]
        if rec_filter != "All": df_display = df_display[df_display['Recommendation'].str.contains(rec_filter, regex=False)]

        # --- Dynamic Column Selector ---
        display_cols = ['SKU', 'ASIN', 'ABC Class', 'Product Category', 'Retail Price', 'Our Current Price']
        if 'FBA Available' in df_display.columns:
            display_cols.extend(['FBA Available', 'Reserved', 'Inbound (Pending)'])
        display_cols.extend(['Total FBA', 'Units Sold 7 Days', 'Units Sold 30 Days', 'Monthly Unit Volume', '7 Day Sales', '30 Day Sales', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 'Recommendation', 'Excess Units'])
        
        display_cols = [c for c in display_cols if c in df_display.columns]
        df_num = df_display[display_cols].copy()
        
        for col in ['7 Day Sales', '30 Day Sales', 'Retail Price', 'Our Current Price', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 
                    'FBA Available', 'Reserved', 'Inbound (Pending)', 'Total FBA', 'Units Sold 7 Days', 
                    'Units Sold 30 Days', 'Monthly Unit Volume', 'Excess Units']:
            if col in df_num.columns:
                df_num[col] = pd.to_numeric(df_num[col].astype(str).str.replace('—', '0').str.replace('$', '', regex=False).str.replace('%', '', regex=False).str.replace(',', '', regex=False), errors='coerce').fillna(0)

        if 'PPC ACOS' in df_num.columns:
            df_num.loc[df_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_num['PPC ACOS'] * 100

        col_cfg = {
            "7 Day Sales": st.column_config.NumberColumn("7 Day Sales", format="$%.2f"),
            "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
            "Retail Price": st.column_config.NumberColumn("Retail Price", format="$%.2f"),
            "Our Current Price": st.column_config.NumberColumn("Current Price", format="$%.2f"),
            "PPC Spend": st.column_config.NumberColumn("PPC Spend", format="$%.2f"),
            "PPC SALES": st.column_config.NumberColumn("PPC SALES", format="$%.2f"),
            "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%"),
            "FBA Available": st.column_config.NumberColumn("FBA Available", format="%d"),
            "Reserved": st.column_config.NumberColumn("Reserved", format="%d"),
            "Inbound (Pending)": st.column_config.NumberColumn("Inbound", format="%d"),
            "Total FBA": st.column_config.NumberColumn("Total FBA", format="%d"),
            "Units Sold 7 Days": st.column_config.NumberColumn("Units 7D", format="%d"),
            "Units Sold 30 Days": st.column_config.NumberColumn("Units 30D", format="%d"),
            "Monthly Unit Volume": st.column_config.NumberColumn("Monthly Vol", format="%.2f"),
            "Excess Units": st.column_config.NumberColumn("Excess Units", format="%d")
        }

        if '30 Day Sales' in df_num.columns:
            df_num = df_num.sort_values(by='30 Day Sales', ascending=False)
        
        
        def highlight_sale(row):
            styles = [''] * len(row)
            if 'Our Current Price' in row.index and 'Retail Price' in row.index:
                cp = pd.to_numeric(row['Our Current Price'], errors='coerce')
                rp = pd.to_numeric(row['Retail Price'], errors='coerce')
                if pd.notna(cp) and pd.notna(rp) and cp > 0 and cp < rp:
                    idx = list(row.index).index('Our Current Price')
                    styles[idx] = 'background-color: rgba(16, 185, 129, 0.2); color: #047857; font-weight: bold;'
            return styles

        styled_df = df_num.style.map(format_acos, subset=['PPC ACOS'] if 'PPC ACOS' in df_num.columns else None)\
                                .map(format_abc, subset=['ABC Class'] if 'ABC Class' in df_num.columns else None)\
                                .apply(highlight_sale, axis=1)
        st.dataframe(styled_df, use_container_width=True, height=600, column_config=col_cfg, selection_mode='multi-row', on_select='ignore')

        st.markdown("### 🔥 Top 80% Volume Drivers (Pareto)")
        df_pareto = df_display[df_display['Monthly Unit Volume'] > 0].copy()
        df_pareto = df_pareto.sort_values(by='Monthly Unit Volume', ascending=False)
        total_pareto_vol = df_pareto['Monthly Unit Volume'].sum()
        df_pareto['Cum_Vol'] = df_pareto['Monthly Unit Volume'].cumsum()
        df_pareto['Cum_Pct'] = df_pareto['Cum_Vol'] / total_pareto_vol
        df_top80 = df_pareto[df_pareto['Cum_Pct'] <= 0.8]

        df_top80_num = df_top80[['SKU', 'ASIN', 'Monthly Unit Volume', '30 Day Sales', 'PPC ACOS']].copy()
        for col in ['Monthly Unit Volume', '30 Day Sales', 'PPC ACOS']:
            df_top80_num[col] = pd.to_numeric(df_top80_num[col].astype(str).str.replace('—', '0').str.replace('$', '').str.replace('%', '').str.replace(',', ''), errors='coerce').fillna(0)
        
        if 'PPC ACOS' in df_top80_num.columns:
            df_top80_num.loc[df_top80_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_top80_num['PPC ACOS'] * 100

        col_cfg_80 = {
            "Monthly Unit Volume": st.column_config.NumberColumn("Monthly Vol", format="%.2f"),
            "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
            "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%")
        }
        st.dataframe(df_top80_num, use_container_width=True, column_config=col_cfg_80)

        st.markdown("### 🗂️ Category Performance")
        df_cat_calc = df_display.copy()
        for col in ['Total FBA', 'Avg Projector', 'Monthly Unit Volume', 'Excess Units', '30 Day Sales', 'PPC SALES', 'PPC ACOS']:
            if col in df_cat_calc.columns:
                df_cat_calc[col] = pd.to_numeric(df_cat_calc[col].astype(str).str.replace('—', '0').str.replace('$', '').str.replace('%', '').str.replace(',', ''), errors='coerce').fillna(0)
        df_cat_calc['30 Day Sales Num'] = df_cat_calc['30 Day Sales']
        df_cat_calc['PPC SALES Num'] = df_cat_calc['PPC SALES']
        df_cat_calc['PPC ACOS Num'] = df_cat_calc['PPC ACOS']
        df_cat_calc['PPC Spend Num'] = df_cat_calc['PPC SALES Num'] * df_cat_calc['PPC ACOS Num']
        df_category = df_cat_calc.groupby('Product Category').agg(
            Active_SKUs=('SKU', 'count'),
            Total_FBA=('Total FBA', 'sum'),
            Avg_Projector=('Avg Projector', 'sum'),
            Monthly_Unit_Volume=('Monthly Unit Volume', 'sum'),
            Sales_30_Day=('30 Day Sales Num', 'sum'),
            PPC_Sales=('PPC SALES Num', 'sum'),
            PPC_Spend=('PPC Spend Num', 'sum'),
            Excess_Units=('Excess Units', 'sum')
        ).reset_index()
        df_category['PPC_ACOS'] = df_category.apply(lambda x: x['PPC_Spend'] / x['PPC_Sales'] if x['PPC_Sales'] > 0 else 0, axis=1)
        df_category = df_category.rename(columns={'Active_SKUs': 'Active SKUs', 'Total_FBA': 'Total FBA', 'Avg_Projector': 'Avg Projector', 'Monthly_Unit_Volume': 'Monthly Unit Volume', 'Sales_30_Day': '30 Day Sales', 'PPC_Sales': 'PPC SALES', 'PPC_Spend': 'PPC Spend', 'Excess_Units': 'Excess Units', 'PPC_ACOS': 'PPC ACOS'})
        df_category = df_category.sort_values(by='30 Day Sales', ascending=False)
        if not df_category.empty and df_category['Product Category'].iloc[0] != 'Uncategorized':
            col_cfg_cat = {"Active SKUs": st.column_config.NumberColumn("Active SKUs", format="%d"), "Total FBA": st.column_config.NumberColumn("Total FBA", format="%d"), "Monthly Unit Volume": st.column_config.NumberColumn("Monthly Vol", format="%.2f"), "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"), "PPC Spend": st.column_config.NumberColumn("PPC Spend", format="$%.2f"), "PPC SALES": st.column_config.NumberColumn("PPC SALES", format="$%.2f"), "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%"), "Excess Units": st.column_config.NumberColumn("Excess Units", format="%d")}
            df_category_num = df_category.copy()
            if 'PPC ACOS' in df_category_num.columns:
                df_category_num.loc[df_category_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_category_num['PPC ACOS'] * 100
            styled_cat = df_category_num[['Product Category', 'Active SKUs', 'Total FBA', 'Avg Projector', 'Monthly Unit Volume', '30 Day Sales', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 'Excess Units']].style.map(format_acos, subset=['PPC ACOS'])
            st.dataframe(styled_cat, use_container_width=True, column_config=col_cfg_cat)
        else:
            st.info("No Product Category data found. Add categories via the Override Console or source spreadsheet.")

        st.markdown("### 📝 Manual Override Console")
        with st.expander("Update SKU Insights"):
            c1, c2, c3 = st.columns(3)
            target_sku = c1.selectbox("Select SKU to Override", df_merged['SKU'].unique())
            override_val = c2.number_input("New Monthly Unit Volume", min_value=0)
            if c3.button("Save Override"):
                save_override(target_sku, "monthly_vol_override", override_val)
                st.success(f"Override saved for {target_sku}")

    elif page == "💰 Profitability":
        from profit_tab import render_profit_tab
        render_profit_tab()
        
    elif page == "⚔️ Competitor Tracker":
        from competitor_tab import render_competitor_tab
        render_competitor_tab()

        st.markdown("---")
        st.caption("SideWinder v1.3.0-rc | Operational Environment: OpenClaw")
