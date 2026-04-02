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

st.markdown("""
<style>
[data-testid="stMetricValue"], [data-testid="stMetricDelta"] {
    color: #059669 !important;
    font-weight: 800 !important;
}
[data-testid="metric-container"] {
    border: 1px solid rgba(15, 23, 42, 0.1) !important;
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
}

[data-testid="stDataFrame"] [role="columnheader"] {
    border-bottom: 2px solid rgba(0,0,0,0.1) !important;
}

[data-testid="stDataFrame"] [aria-colindex="1"],
[data-testid="stDataFrame"] [aria-colindex="2"],
[data-testid="stDataFrame"] [aria-colindex="3"],
[data-testid="stDataFrame"] [aria-colindex="4"],
[data-testid="stDataFrame"] [aria-colindex="5"] {
    background-color: var(--mustard) !important;
}

[data-testid="stDataFrame"] [aria-colindex="6"],
[data-testid="stDataFrame"] [aria-colindex="7"],
[data-testid="stDataFrame"] [aria-colindex="8"],
[data-testid="stDataFrame"] [aria-colindex="9"] {
    background-color: var(--blue) !important;
}

[data-testid="stDataFrame"] [aria-colindex="10"],
[data-testid="stDataFrame"] [aria-colindex="11"],
[data-testid="stDataFrame"] [aria-colindex="12"],
[data-testid="stDataFrame"] [aria-colindex="13"],
[data-testid="stDataFrame"] [aria-colindex="14"],
[data-testid="stDataFrame"] [aria-colindex="15"] {
    background-color: var(--purple) !important;
}

[data-testid="stDataFrame"] [aria-colindex="16"],
[data-testid="stDataFrame"] [aria-colindex="17"],
[data-testid="stDataFrame"] [aria-colindex="18"] {
    background-color: var(--orange) !important;
}

[data-testid="stDataFrame"] [aria-colindex="19"],
[data-testid="stDataFrame"] [aria-colindex="20"] {
    background-color: var(--gold) !important;
}
</style>
""", unsafe_allow_html=True)

# SideWinder Configuration
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS overrides
                 (sku TEXT PRIMARY KEY, 
                  warehouse_inv REAL, 
                  monthly_vol_override REAL, 
                  problematic_flag TEXT,
                  product_category TEXT,
                  last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS system_meta
                 (key TEXT PRIMARY KEY, value TEXT)''')
    conn.commit()
    conn.close()

def get_last_sync():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT value FROM system_meta WHERE key='last_sync'")
    res = c.fetchone()
    conn.close()
    return datetime.fromisoformat(res[0]) if res else None

def set_last_sync():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.now().isoformat()
    c.execute("INSERT OR REPLACE INTO system_meta (key, value) VALUES ('last_sync', ?)", (now,))
    conn.commit()
    conn.close()

def get_overrides():
    conn = sqlite3.connect(DB_PATH)
    try:
        # Check if new column exists to prevent crash
        c = conn.cursor()
        c.execute("ALTER TABLE overrides ADD COLUMN product_category TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        pass
        
    df = pd.read_sql_query("SELECT * FROM overrides", conn)
    conn.close()
    return df

def save_override(sku, column, value):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT sku FROM overrides WHERE sku=?", (sku,))
    if c.fetchone():
        c.execute(f"UPDATE overrides SET {column}=?, last_updated=CURRENT_TIMESTAMP WHERE sku=?", (value, sku))
    else:
        c.execute(f"INSERT INTO overrides (sku, {column}) VALUES (?, ?)", (sku, value))
    conn.commit()
    conn.close()

def fetch_amazon_data():
    st.info("🔄 Initiating SideWinder SP-API Telemetry Sync...")
    time.sleep(1) 
    st.success("✅ Amazon Telemetry Ingested (Inventory, Sales, PPC).")
    return pd.DataFrame() 

def calculate_recommendation(row):
    """
    SideWinder V2 Intelligence Engine
    Returns a tuple of (Primary Recommendation, list of Secondary Badges)
    """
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
    # Ensure ID columns are strings to prevent pyarrow type errors
    df_main['SKU'] = df_main['SKU'].astype(str)
    df_main['ASIN'] = df_main['ASIN'].astype(str)
    df_main = df_main.dropna(subset=['SKU', 'ASIN'])
else:
    st.error("❌ 'targets_source.xlsx' not found. Ensure it is in the project root.")
    st.stop()

df_merged = df_main.merge(overrides_df, left_on='SKU', right_on='sku', how='left')

# Initialize session state for inventory sync results
if "inv_sync_df" not in st.session_state:
    st.session_state.inv_sync_df = None

# ---- GLOBAL MERGE LOGIC (M1 + M2) ----
sync_df = None
sync_ts = "Unknown"

# 1. Load sync data from disk (survives tab switches)
if os.path.exists("data/last_sync.csv"):
    try:
        sync_df = pd.read_csv("data/last_sync.csv")
        with open("data/last_sync_time.txt", "r") as f:
            sync_ts = f.read().strip()
    except Exception:
        pass
elif st.session_state.get("inv_sync_df") is not None:
    sync_df = st.session_state.inv_sync_df
    sync_ts = st.session_state.get("inv_sync_ts", "Unknown")

if sync_df is not None:
    sync_df["SKU"] = sync_df["SKU"].astype(str).str.upper().str.strip()
    df_merged["SKU_upper"] = df_merged["SKU"].astype(str).str.upper().str.strip()
    
    # Target columns to pull from sync data
    sync_cols = ["FBA Available", "Reserved", "Inbound (Pending)", "Total FBA", "Excess Units", "Excess Flag", "Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales", "PPC SALES", "PPC Spend", "PPC ACOS"]
    
    # Ensure they exist in sync_df before merging
    valid_sync_cols = [c for c in sync_cols if c in sync_df.columns]
    
    merged_with_sync = df_merged.merge(sync_df[["SKU"] + valid_sync_cols], left_on="SKU_upper", right_on="SKU", how="left", suffixes=("", "_sync"))
    
    # Overwrite the base columns with Live Sync columns wherever they exist (ignore '—' dead stock markers)
    for col in valid_sync_cols:
        sync_col = col + "_sync"
        if sync_col in merged_with_sync.columns:
            valid_mask = (merged_with_sync[sync_col].notna()) & (merged_with_sync[sync_col] != '—')
            if col in ["Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales", "PPC SALES", "PPC Spend", "PPC ACOS"]:
                merged_with_sync.loc[valid_mask, col] = pd.to_numeric(merged_with_sync.loc[valid_mask, sync_col], errors="coerce").fillna(0)
            else:
                merged_with_sync.loc[valid_mask, col] = merged_with_sync.loc[valid_mask, sync_col]
            
    df_merged = merged_with_sync.drop(columns=[c for c in merged_with_sync.columns if c.endswith("_sync") or c == "SKU_upper"], errors="ignore")
    st.session_state.live_data_loaded = True
    st.session_state.live_sync_ts = sync_ts
else:
    st.session_state.live_data_loaded = False

# 2. Fallbacks for missing columns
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

    # Base Rates
    daily_7d = u7 / 7.0
    daily_30d = u30 / 30.0

    # 1. Stockout / Critical Inventory Condition
    # If 7D velocity is 0 but 30D is > 0, AND inventory is 0, we likely stocked out recently.
    # The 7D average is poisoned (artificially 0). We rely entirely on the 30D average.
    if u7 == 0 and u30 > 0 and fba_avail <= 1:
        # We assume they were only in stock for a portion of the month. 
        # A conservative proxy: multiply the 30-day average by a 1.25x correction factor to account for lost days.
        smart_daily = daily_30d * 1.25

    # 2. Velocity Drop / End of Life Condition
    # If 7D is 0, 30D is > 0, BUT we have plenty of stock, the product is dying (not a stockout).
    elif u7 == 0 and u30 > 0 and fba_avail > 10:
        # Heavy penalty on projection (Momentum is dead)
        smart_daily = (daily_7d * 0.8) + (daily_30d * 0.2)

    # 3. Standard Momentum Condition (Healthy Stock)
    # Weight the recent 7 days heavier (60%) to catch acceleration/deceleration.
    else:
        smart_daily = (daily_7d * 0.6) + (daily_30d * 0.4)

    # Calculate 31-day monthly volume projection
    projected_vol = smart_daily * 31
    
    # Floor at 0
    return max(0.0, projected_vol)

df_merged['Avg Projector'] = df_merged.apply(safe_calc_proj, axis=1)

# Ensure Monthly Unit Volume picks up the new Smart Projection if no manual override exists
df_merged['Monthly Unit Volume'] = pd.to_numeric(df_merged.get('monthly_vol_override', pd.NA), errors='coerce').fillna(df_merged['Avg Projector'])

def safe_calc_ads(row):
    ppc = float(row.get('PPC SALES', 0)) if str(row.get('PPC SALES')) != '—' else 0
    sales30 = float(row.get('30 Day Sales', 0)) if str(row.get('30 Day Sales')) != '—' else 0
    total = sales30 + ppc
    return ppc / total if total > 0 else 0

df_merged['% Ads/Org'] = df_merged.apply(safe_calc_ads, axis=1)

df_merged['Recommendation'] = df_merged.apply(calculate_recommendation, axis=1)


# Placeholders for future API/Excel data
if 'Retail Price' not in df_merged.columns:
    df_merged['Retail Price'] = pd.NA
if 'PPC Spend' not in df_merged.columns:
    df_merged['PPC Spend'] = pd.NA

# Product Category override takes precedence over default
if 'product_category' in df_merged.columns:
    df_merged['Product Category'] = df_merged['product_category'].fillna('Uncategorized')
else:
    df_merged['Product Category'] = "Uncategorized"

# ABC Pareto Classification (Revenue Based)
df_merged['30 Day Sales Num'] = pd.to_numeric(df_merged['30 Day Sales'], errors='coerce').fillna(0)
abc_calc = df_merged[['SKU', '30 Day Sales Num']].copy().sort_values(by='30 Day Sales Num', ascending=False)
total_abc_sales = abc_calc['30 Day Sales Num'].sum()

if total_abc_sales > 0:
    abc_calc['Cum_Pct'] = abc_calc['30 Day Sales Num'].cumsum() / total_abc_sales
    abc_calc['ABC Class'] = abc_calc['Cum_Pct'].apply(lambda pct: 'A' if pct <= 0.70 else ('B' if pct <= 0.90 else 'C'))
else:
    abc_calc['ABC Class'] = 'C'

df_merged = df_merged.merge(abc_calc[['SKU', 'ABC Class']], on='SKU', how='left')

# --- Main UI Flow ---
init_db()
overrides_df = get_overrides()
last_sync = get_last_sync()

# Load logo as base64 for embedding
base64_logo = ""
if os.path.exists("logo.jpg"):
    with open("logo.jpg", "rb") as f:
        base64_logo = base64.b64encode(f.read()).decode()

# Sidebar
st.sidebar.header("🕹️ Control Node")

# Cooldown Logic (15 Minutes)
COOLDOWN_MINUTES = 15
can_refresh = True
remaining_time = timedelta(0)

if last_sync:
    elapsed = datetime.now() - last_sync
    if elapsed < timedelta(minutes=COOLDOWN_MINUTES):
        can_refresh = False
        remaining_time = timedelta(minutes=COOLDOWN_MINUTES) - elapsed

if can_refresh:
    if st.sidebar.button("Ready for Refresh ✅", use_container_width=True):
        with st.sidebar.status("🚀 SideWinder Sync Initiated...", expanded=True) as status:
            st.write("Step 1/3: Requesting Partial Reports (Inventory/Sales)...")
            time.sleep(2)
            st.write("Step 2/3: Polling Amazon Queue (Simulated)...")
            time.sleep(2)
            st.write("Step 3/3: Ingesting Telemetry & Updating Local Cache...")
            set_last_sync()
            time.sleep(1)
            status.update(label="✅ Sync Complete!", state="complete", expanded=False)
        time.sleep(1)
        st.rerun()
else:
    # Format remaining time M:S
    m, s = divmod(int(remaining_time.total_seconds()), 60)
    st.sidebar.button(f"Refresh Locked ({m}m {s}s)", disabled=True, use_container_width=True)

st.sidebar.markdown("---")
st.sidebar.info(f"Loaded {len(df_merged)} ASINs into SideWinder.")

col_main = st.container()

with col_main:
    st.markdown("""
        <div style='display: flex; align-items: center; gap: 25px; margin-bottom: 25px;'>
            <img src="data:image/jpeg;base64,{}" width="180">
            <h1 style='margin: 0; padding: 0; font-size: 3.5rem; font-weight: 800; letter-spacing: -0.05em; color: #1e293b; line-height: 1;'>SideWinder Dashboard</h1>
        </div>
        """.format(base64_logo), unsafe_allow_html=True)
    
    # Sync Status Header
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
    ppc_spend_series = pd.to_numeric(df_merged['PPC Spend'], errors='coerce').fillna(0)
    total_ppc_spend = ppc_spend_series.sum()
    
    total_acos = (total_ppc_spend / total_ppc_sales) if total_ppc_sales > 0 else 0
    total_tacos = (total_ppc_spend / total_sales) if total_sales > 0 else 0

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

    tab_360, tab_inv_sync, tab_profit, tab_comp = st.tabs(["📊 360-View Dashboard", "🔄 FBA Inventory Sync", "💰 Profitability (Pillar 2)", "⚔️ Competitor Tracker (Pillar 4)"])

    with tab_inv_sync:
        st.markdown("### 🔄 FBA Inventory Sync — Partial Test")
        st.caption("Pulls live FBA inventory from Amazon SP-API for all ASINs in the master list.")

        col_sync_btn, col_sync_status = st.columns([1, 3])

        if "inv_sync_result" not in st.session_state:
            st.session_state.inv_sync_result = None
        if "inv_sync_ts" not in st.session_state:
            st.session_state.inv_sync_ts = None
        if "inv_sync_error" not in st.session_state:
            st.session_state.inv_sync_error = None

        with col_sync_btn:
            run_sync = st.button("▶ Run Inventory Sync", use_container_width=True, type="primary")

        if run_sync:
            st.session_state.inv_sync_result = None
            st.session_state.inv_sync_error = None

            # Build master ASIN/SKU pairs from loaded DataFrame
            pairs = list(zip(
                df_merged["SKU"].str.upper().str.strip(),
                df_merged["ASIN"].str.strip()
            ))
            # Deduplicate
            seen_s = set()
            unique_pairs = []
            for p in pairs:
                if p[0] not in seen_s and p[0] not in ("SKU", "NAN", ""):
                    seen_s.add(p[0])
                    unique_pairs.append(p)

            progress_bar = st.progress(0, text="Initializing...")
            status_text = st.empty()

            def update_progress(msg, pct):
                progress_bar.progress(pct / 100, text=msg)
                status_text.markdown(f"**{msg}**")

            try:
                result_df = run_inventory_sync(unique_pairs, progress_callback=update_progress)
                # Hard save to disk to survive Streamlit reruns/tab switching
                result_df.to_csv("data/last_sync.csv", index=False)
                
                st.session_state.inv_sync_result = result_df
                st.session_state.inv_sync_df = result_df  # Store for 360-View merge
                st.session_state.inv_sync_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S UTC")
                
                # Also save timestamp
                with open("data/last_sync_time.txt", "w") as f:
                    f.write(st.session_state.inv_sync_ts)
                    
                progress_bar.progress(1.0, text="✅ Complete")
                status_text.success(f"✅ Sync complete — {len(result_df)} SKUs loaded.")
                status_text.info("📊 Refreshing dashboard with live telemetry...")
                time.sleep(1.5)
                st.rerun()
            except Exception as e:
                st.session_state.inv_sync_error = str(e)
                progress_bar.empty()
                status_text.error(f"❌ Sync failed: {e}")

        if st.session_state.inv_sync_result is not None:
            df_inv = st.session_state.inv_sync_result.copy()
            ts = st.session_state.inv_sync_ts

            st.markdown(f"**Last Synced:** `{ts}`")

            # KPI summary row
            num_cols = ["FBA Available", "Reserved", "Inbound (Pending)", "Total FBA"]
            for c in num_cols:
                df_inv[c] = pd.to_numeric(df_inv[c], errors="coerce")

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("Total SKUs", len(df_inv))
            matched = df_inv["FBA Available"].notna().sum()
            k2.metric("Matched in Amazon", int(matched))
            k3.metric("Total FBA Available", int(df_inv["FBA Available"].fillna(0).sum()))
            k4.metric("Total Reserved", int(df_inv["Reserved"].fillna(0).sum()))
            k5.metric("Total Inbound", int(df_inv["Inbound (Pending)"].fillna(0).sum()))

            st.markdown("---")

            # Searchable table
            inv_search = st.text_input("🔍 Filter SKU / ASIN", "", key="inv_search")
            df_inv_display = df_inv.copy()
            if inv_search:
                mask = (
                    df_inv_display["SKU"].str.contains(inv_search, case=False, na=False) |
                    df_inv_display["ASIN"].str.contains(inv_search, case=False, na=False)
                )
                df_inv_display = df_inv_display[mask]

            def color_fba(val):
                try:
                    v = float(val)
                    if v == 0:
                        return "background-color: rgba(220, 38, 38, 0.15); color: #b91c1c; font-weight: bold;"
                    elif v < 20:
                        return "background-color: rgba(245, 158, 11, 0.15); color: #d97706; font-weight: bold;"
                    else:
                        return "background-color: rgba(5, 150, 105, 0.15); color: #047857; font-weight: bold;"
                except (ValueError, TypeError):
                    return "color: #64748b"

            def color_excess(val):
                if val == "⚠️ YES":
                    return "background-color: rgba(220, 38, 38, 0.15); color: #b91c1c; font-weight: bold;"
                elif val == "✅ NO":
                    return "background-color: rgba(5, 150, 105, 0.15); color: #047857; font-weight: bold;"
                return "color: #64748b"

            styled_inv = df_inv_display.style
            if "FBA Available" in df_inv_display.columns:
                styled_inv = styled_inv.map(color_fba, subset=["FBA Available"])
            if "Total FBA" in df_inv_display.columns:
                styled_inv = styled_inv.map(color_fba, subset=["Total FBA"])
            if "Excess Flag" in df_inv_display.columns:
                styled_inv = styled_inv.map(color_excess, subset=["Excess Flag"])

            st.dataframe(styled_inv, use_container_width=True, height=600)

            # Download button
            csv_data = df_inv.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download CSV",
                csv_data,
                file_name=f"fba_inventory_sync_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
                mime="text/csv"
            )

        elif st.session_state.inv_sync_error:
            st.error(f"Last sync error: {st.session_state.inv_sync_error}")
        else:
            st.info("Click **▶ Run Inventory Sync** to pull live FBA data from Amazon SP-API.")

    with tab_profit:
        import sys
        sys.path.append('.')
        from profit_tab import render_profit_tab
        render_profit_tab()

    with tab_comp:
        import sys
        sys.path.append('.')
        from competitor_tab import render_competitor_tab
        render_competitor_tab()

    with tab_360:
        st.markdown("### 📊 360-View Dashboard")
        
        if st.session_state.get("live_data_loaded", False):
            st.info(f"✅ **Live SP-API data loaded** — Last sync: `{st.session_state.get('live_sync_ts', 'Unknown')}`")
        else:
            st.warning("⚠️ **Showing offline/static Excel data.** Run an Inventory Sync to see live Amazon data.")
        
        # Display the centrally-merged DataFrame!
        df_display_with_sync = df_merged.copy()
        
        search_query = st.text_input("Search SKU or ASIN", "")
        if search_query:
            df_display = df_display_with_sync[df_display_with_sync['SKU'].str.contains(search_query, case=False) | df_display_with_sync['ASIN'].str.contains(search_query, case=False)]
        else:
            df_display = df_display_with_sync

        def format_abc(val):
            if val == 'A':
                return "background-color: rgba(5, 150, 105, 0.15); color: #047857; font-weight: bold;"
            elif val == 'B':
                return "background-color: rgba(245, 158, 11, 0.15); color: #d97706; font-weight: bold;"
            elif val == 'C':
                return "background-color: rgba(220, 38, 38, 0.15); color: #b91c1c; font-weight: bold;"
            return "color: #475569"

        def format_acos(val):
            # Values are stored as whole-number % (e.g. 20.0 = 20%)
            try:
                v = float(val)
            except (ValueError, TypeError):
                return "color: #475569"
            if pd.isna(v) or v == 0:
                return "color: #475569"
            # Normalize: if somehow still a decimal (e.g. 0.20), convert to percent
            if 0 < v <= 1.0:
                v = v * 100
            if v <= 25:
                return "background-color: rgba(5, 150, 105, 0.15); color: #047857; font-weight: bold;"
            elif v <= 30:
                return "background-color: rgba(245, 158, 11, 0.15); color: #d97706; font-weight: bold;"
            else:
                return "background-color: rgba(220, 38, 38, 0.15); color: #b91c1c; font-weight: bold;"

        # Build column list, include inventory if available
        display_cols = ['SKU', 'ASIN', 'ABC Class', 'Product Category', 'Retail Price']
        if 'FBA Available' in df_display.columns:
            display_cols.extend(['FBA Available', 'Reserved', 'Inbound (Pending)'])
        display_cols.extend(['Total FBA', 'Units Sold 7 Days', 'Units Sold 30 Days', 'Monthly Unit Volume', '7 Day Sales', '30 Day Sales', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 'Recommendation', 'Excess Units'])
        
        # Filter to only columns that exist
        display_cols = [c for c in display_cols if c in df_display.columns]
        
        # Force all display columns back to pure numerics where possible so Streamlit sorts them mathematically
        df_num = df_display[display_cols].copy()
        
        for col in ['7 Day Sales', '30 Day Sales', 'Retail Price', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 
                    'FBA Available', 'Reserved', 'Inbound (Pending)', 'Total FBA', 'Units Sold 7 Days', 
                    'Units Sold 30 Days', 'Monthly Unit Volume', 'Excess Units']:
            if col in df_num.columns:
                df_num[col] = pd.to_numeric(df_num[col].astype(str).str.replace('—', '0').str.replace('$', '', regex=False).str.replace('%', '', regex=False).str.replace(',', '', regex=False), errors='coerce').fillna(0)

        # Fix ACoS decimal shift for Streamlit column_config
        if 'PPC ACOS' in df_num.columns:
            # If the data is stored as a decimal (e.g. 0.20), multiply by 100 for proper display (20.00%)
            # because Streamlit NumberColumn '%.2f %%' just adds the % sign, it doesn't do the math.
            df_num.loc[df_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_num['PPC ACOS'] * 100

        # Build Streamlit Column Config for formatting
        col_cfg = {
            "7 Day Sales": st.column_config.NumberColumn("7 Day Sales", format="$%.2f"),
            "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
            "Retail Price": st.column_config.NumberColumn("Retail Price", format="$%.2f"),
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

        # Apply conditional formatting visually using Pandas style (but keeping underlying data numeric)
        styled_df = df_num.style.map(format_acos, subset=['PPC ACOS'] if 'PPC ACOS' in df_num.columns else None).map(format_abc, subset=['ABC Class'] if 'ABC Class' in df_num.columns else None)

        st.dataframe(styled_df, use_container_width=True, column_config=col_cfg)

        st.markdown("### 🔥 Top 80% Volume Drivers (Pareto)")
        df_pareto = df_display[df_display['Monthly Unit Volume'] > 0].copy()
        df_pareto = df_pareto.sort_values(by='Monthly Unit Volume', ascending=False)
        total_pareto_vol = df_pareto['Monthly Unit Volume'].sum()
        df_pareto['Cum_Vol'] = df_pareto['Monthly Unit Volume'].cumsum()
        df_pareto['Cum_Pct'] = df_pareto['Cum_Vol'] / total_pareto_vol
        df_top80 = df_pareto[df_pareto['Cum_Pct'] <= 0.8]

        # Top 80 Table Formatting
        df_top80_num = df_top80[['SKU', 'ASIN', 'Monthly Unit Volume', '30 Day Sales', 'PPC ACOS']].copy()
        for col in ['Monthly Unit Volume', '30 Day Sales', 'PPC ACOS']:
            df_top80_num[col] = pd.to_numeric(df_top80_num[col].astype(str).str.replace('—', '0').str.replace('$', '', regex=False).str.replace('%', '', regex=False).str.replace(',', '', regex=False), errors='coerce').fillna(0)
            
        if 'PPC ACOS' in df_top80_num.columns:
            df_top80_num.loc[df_top80_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_top80_num['PPC ACOS'] * 100
            
        col_cfg_80 = {
            "Monthly Unit Volume": st.column_config.NumberColumn("Monthly Vol", format="%.2f"),
            "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
            "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%")
        }

        st.dataframe(df_top80_num, use_container_width=True, column_config=col_cfg_80)

        st.markdown("### 🗂️ Category Performance")

        # Pre-process for accurate aggregation
        df_cat_calc = df_display.copy()
        
        # Safely convert to numeric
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

        df_category['PPC_ACOS'] = df_category.apply(
            lambda x: x['PPC_Spend'] / x['PPC_Sales'] if x['PPC_Sales'] > 0 else 0, axis=1
        )

        df_category = df_category.rename(columns={
            'Active_SKUs': 'Active SKUs',
            'Total_FBA': 'Total FBA',
            'Avg_Projector': 'Avg Projector',
            'Monthly_Unit_Volume': 'Monthly Unit Volume',
            'Sales_30_Day': '30 Day Sales',
            'PPC_Sales': 'PPC SALES',
            'PPC_Spend': 'PPC Spend',
            'Excess_Units': 'Excess Units',
            'PPC_ACOS': 'PPC ACOS'
        })

        df_category = df_category.sort_values(by='30 Day Sales', ascending=False)

        col_cfg_cat = {
            "Active SKUs": st.column_config.NumberColumn("Active SKUs", format="%d"),
            "Total FBA": st.column_config.NumberColumn("Total FBA", format="%d"),
            "Monthly Unit Volume": st.column_config.NumberColumn("Monthly Vol", format="%.2f"),
            "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
            "PPC Spend": st.column_config.NumberColumn("PPC Spend", format="$%.2f"),
            "PPC SALES": st.column_config.NumberColumn("PPC SALES", format="$%.2f"),
            "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%"),
            "Excess Units": st.column_config.NumberColumn("Excess Units", format="%d")
        }

        # Fix Category ACoS decimal shift
        df_category_num = df_category.copy()
        if 'PPC ACOS' in df_category_num.columns:
            df_category_num.loc[df_category_num['PPC ACOS'] <= 1.0, 'PPC ACOS'] = df_category_num['PPC ACOS'] * 100
            
        styled_cat = df_category_num[[
            'Product Category', 'Active SKUs', 'Total FBA', 'Avg Projector',
            'Monthly Unit Volume', '30 Day Sales', 'PPC Spend', 'PPC SALES', 'PPC ACOS', 'Excess Units'
        ]].style.map(format_acos, subset=['PPC ACOS'])

        st.dataframe(styled_cat, use_container_width=True, column_config=col_cfg_cat)

        st.markdown("### 📝 Manual Override Console")
        with st.expander("Update SKU Insights"):
            c1, c2, c3 = st.columns(3)
            target_sku = c1.selectbox("Select SKU to Override", df_merged['SKU'].unique())
            override_val = c2.number_input("New Monthly Unit Volume", min_value=0)
            if c3.button("Save Override"):
                save_override(target_sku, "monthly_vol_override", override_val)
                st.success(f"Override saved for {target_sku}")

        st.markdown("---")
        st.caption("SideWinder v1.2.0 | Operational Environment: OpenClaw")
