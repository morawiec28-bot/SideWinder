import streamlit as st
import pandas as pd
import sqlite3
import datetime

DB_PATH = "data/overrides.db"

def get_db_connection():
    return sqlite3.connect(DB_PATH)

def load_competitors():
    conn = get_db_connection()
    try:
        df = pd.read_sql_query("SELECT * FROM competitors", conn)
    except Exception:
        df = pd.DataFrame()
    conn.close()
    return df

def load_all_months() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query("SELECT * FROM monthly_financials", conn)
    except Exception:
        df = pd.DataFrame(columns=["month_year", "line_item", "value"])
    conn.close()
    return df

def get_cobra_metrics():
    df = load_all_months()
    if df.empty:
        return 0, 0, 0, 0

    current_year = str(datetime.date.today().year)
    # Filter for current year
    df_cy = df[df['month_year'].str.endswith(current_year)]
    if df_cy.empty:
        return 0, 0, 0, 0

    pivot = df_cy.pivot_table(index='line_item', columns='month_year', values='value', aggfunc='sum')
    
    gi_sum = pivot.loc['_Gross Income'].sum() if '_Gross Income' in pivot.index else 0
    ni_sum = pivot.loc['_Amazon Net Income'].sum() if '_Amazon Net Income' in pivot.index else 0
    tc_sum = pivot.loc['_Total Cost'].sum() if '_Total Cost' in pivot.index else 0
    ad_sum = pivot.loc['Cost of Advertising'].sum() if 'Cost of Advertising' in pivot.index else 0
    
    num_months = len(pivot.columns) if not pivot.empty else 1
    
    avg_profit = ni_sum / num_months if num_months > 0 else 0
    take_rate = (abs(tc_sum) / gi_sum * 100) if gi_sum > 0 else 0
    avg_ad_spend = ad_sum / num_months if num_months > 0 else 0
    ad_percent_rev = (abs(ad_sum) / gi_sum * 100) if gi_sum > 0 else 0

    return avg_profit, take_rate, avg_ad_spend, ad_percent_rev

def render_war_room_tab():
    st.title("🦅 SIDEWINDER: COMMAND DASHBOARD")
    st.caption("Pillars: SPARROW (Ops) | COBRA (Fin) | AMRAAM (Market) | TRIDENT (PPC - Pending)")
    
    # Load 360 System Data
    df_merged = st.session_state.get("df_merged")
    # --- STYLING FUNCTIONS ---
    def color_acos(val):
        try:
            v = float(str(val).replace('%', '').strip())
            if v > 35: return 'color: #ef4444; font-weight: bold;'
            if v > 20: return 'color: #f59e0b;'
            return 'color: #10b981;'
        except: return ''

    def color_doc_urgent(val):
        try:
            v = float(str(val).replace(' days', '').strip())
            if v < 15: return 'color: #ef4444; font-weight: bold;'
            if v < 30: return 'color: #f59e0b;'
            return ''
        except: return ''

    def color_excess(val):
        try:
            v = float(str(val).replace(' days', '').replace(',', '').strip())
            if v > 90: return 'color: #ef4444; font-weight: bold;'
            if v > 50: return 'color: #ef4444; font-weight: bold;'
            if v > 0: return 'color: #f59e0b;'
            return ''
        except: return ''

    def color_excess_pct(val):
        try:
            v = float(str(val).replace('%', '').strip())
            if v > 50: return 'color: #ef4444; font-weight: bold;'
            if v > 25: return 'color: #f59e0b;'
            return ''
        except: return ''

    def color_price_delta(val):
        try:
            v = float(str(val).replace('$', '').replace(',', '').strip())
            if v < 0: return 'color: #ef4444; font-weight: bold;'
            if v > 0: return 'color: #10b981; font-weight: bold;'
            return 'color: #94a3b8;'
        except: return ''

    def color_delta_pct(val):
        try:
            v = float(str(val).replace('%', '').strip())
            if v < 0: return 'color: #ef4444; font-weight: bold;'
            if v > 0: return 'color: #10b981; font-weight: bold;'
            return 'color: #94a3b8;'
        except: return ''

    
    # ── COBRA: FINANCIAL HEALTH ─────────────────────────────────────────
    st.markdown("### 🐍 COBRA: Financial Health (Current Year)")
    avg_profit, take_rate, avg_ad_spend, ad_percent_rev = get_cobra_metrics()
    
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("CY Avg Profit / Mo", f"${avg_profit:,.2f}")
    c2.metric("CY Take Rate", f"{take_rate:.1f}%")
    c3.metric("CY Avg Ad Spend / Mo", f"${avg_ad_spend:,.2f}")
    c4.metric("Ad Spend % of Rev", f"{ad_percent_rev:.1f}%")
    
    st.divider()

    # ── SPARROW: 360° OPERATIONS ────────────────────────────────────────
    st.markdown("### 🐦‍⬛ SPARROW: Operations")
    
    if df_merged is not None and not df_merged.empty:
        # 1. 80% Revenue SKUs
        st.markdown("**Top SKUs Generating 80% of Revenue**")
        df_rev = df_merged.copy()
        
        # Clean numeric cols
        def clean_num(x):
            return pd.to_numeric(str(x).replace('—', '0').replace('$', '').replace(',', ''), errors='coerce')
        
        df_rev['30 Day Sales Num'] = df_rev['30 Day Sales'].apply(clean_num).fillna(0)
        df_rev = df_rev.sort_values(by='30 Day Sales Num', ascending=False)
        total_rev = df_rev['30 Day Sales Num'].sum()
        
        df_rev['Cumulative Rev'] = df_rev['30 Day Sales Num'].cumsum()
        df_rev['Cumulative Rev %'] = df_rev['Cumulative Rev'] / total_rev
        
        # Filter for top 80%
        df_top_80 = df_rev[df_rev['Cumulative Rev %'] <= 0.85] # slightly buffer to catch the one that pushes it over
        
        if not df_top_80.empty:
            st_top_80 = df_top_80[['SKU', 'ASIN', '30 Day Sales', 'PPC ACOS']].copy()
            st_top_80['30 Day Sales'] = st_top_80['30 Day Sales'].apply(clean_num).fillna(0)
            
            st_top_80['PPC ACOS Num'] = pd.to_numeric(st_top_80['PPC ACOS'].astype(str).str.replace('%', ''), errors='coerce').fillna(0)
            st_top_80.loc[st_top_80['PPC ACOS Num'] <= 1.0, 'PPC ACOS Num'] = st_top_80['PPC ACOS Num'] * 100
            st_top_80['PPC ACOS'] = st_top_80['PPC ACOS Num']
            
            col_cfg = {
                "30 Day Sales": st.column_config.NumberColumn("30 Day Sales", format="$%.2f"),
                "PPC ACOS": st.column_config.NumberColumn("PPC ACOS", format="%.2f %%")
            }
            
            # For styling we map against numeric values now, but color_acos handles strings currently. 
            # We'll just pass the numeric values directly.
            st.dataframe(st_top_80[['SKU', 'ASIN', '30 Day Sales', 'PPC ACOS']].style.map(color_acos, subset=['PPC ACOS']), hide_index=True, use_container_width=True, column_config=col_cfg)
        else:
            st.info("Insufficient sales data for 80% revenue calculation.")
            
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Urgent Shipments (DOC < 30)**")
            df_rev['Total FBA Num'] = pd.to_numeric(df_rev.get('Total FBA', 0), errors='coerce').fillna(0)
            df_rev['Monthly Vol Num'] = pd.to_numeric(df_rev.get('Monthly Unit Volume', 0), errors='coerce').fillna(0)
            df_rev['DOC Num'] = df_rev.apply(lambda x: (x['Total FBA Num'] / x['Monthly Vol Num'] * 30) if x['Monthly Vol Num'] > 0 else 999, axis=1)
            
            df_urgent = df_rev[df_rev['DOC Num'] < 30].copy()
            if not df_urgent.empty:
                df_urgent['Total FBA'] = pd.to_numeric(df_urgent['Total FBA'], errors='coerce').fillna(0)
                df_urgent['Inbound (Pending)'] = pd.to_numeric(df_urgent['Inbound (Pending)'], errors='coerce').fillna(0)
                df_urgent['DOC'] = df_urgent['DOC Num']
                
                col_cfg = {
                    "FBA": st.column_config.NumberColumn("FBA", format="%d"),
                    "Inbound": st.column_config.NumberColumn("Inbound", format="%d"),
                    "DOC": st.column_config.NumberColumn("DOC", format="%.1f days")
                }
                
                st_urgent = df_urgent[['SKU', 'Total FBA', 'Inbound (Pending)', 'DOC']].rename(columns={'Total FBA': 'FBA', 'Inbound (Pending)': 'Inbound'})
                st.dataframe(st_urgent.style.map(color_doc_urgent, subset=['DOC']), hide_index=True, column_config=col_cfg)
            else:
                st.success("No urgent shipments needed.")
                
        with col2:
            st.markdown("**Excess Inventory**")
            # Use 'Excess Units' column
            if 'Excess Units' in df_rev.columns:
                df_rev['Excess Num'] = pd.to_numeric(df_rev['Excess Units'], errors='coerce').fillna(0)
                df_excess = df_rev[df_rev['Excess Num'] > 0].copy()
                
                if not df_excess.empty:
                    df_excess['Total FBA Num'] = pd.to_numeric(df_excess.get('Total FBA', 0), errors='coerce').fillna(0)
                    df_excess['% Excess'] = df_excess.apply(lambda x: (x['Excess Num'] / x['Total FBA Num'] * 100) if x['Total FBA Num'] > 0 else 0, axis=1)
                    
                    df_excess['Total FBA'] = pd.to_numeric(df_excess['Total FBA'], errors='coerce').fillna(0)
                    df_excess['Excess Units'] = pd.to_numeric(df_excess['Excess Units'], errors='coerce').fillna(0)
                    
                    col_cfg = {
                        "FBA Qty": st.column_config.NumberColumn("FBA Qty", format="%d"),
                        "Excess Units": st.column_config.NumberColumn("Excess Units", format="%d"),
                        "% Excess": st.column_config.NumberColumn("% Excess", format="%.1f %%")
                    }
                    
                    st_excess = df_excess[['SKU', 'Total FBA', 'Excess Units', '% Excess']].rename(
                        columns={'Total FBA': 'FBA Qty'})
                    st_excess = st_excess.sort_values(by='Excess Units', ascending=False)
                    
                    st.dataframe(st_excess.style.map(color_excess_pct, subset=['% Excess']), hide_index=True, column_config=col_cfg)
                else:
                    st.success("No excess inventory detected.")
            else:
                st.warning("No 'Excess Units' column available in data.")
    else:
        st.warning("No 360° Operations data loaded. Please run the sync on the 360° Data Sync tab.")

    st.divider()

    # ── AMRAAM: COMPETITOR TRACKER ──────────────────────────────────────
    st.markdown("### 🚀 AMRAAM: Market Position")
    df_comp = load_competitors()
    
    # Load live prices to get Our Current Price
    import sqlite3
    conn = sqlite3.connect("data/overrides.db")
    df_live = pd.read_sql_query("SELECT sku as our_sku, current_price as `Our Current Price` FROM our_live_prices", conn)
    conn.close()

    if not df_comp.empty and df_merged is not None and not df_merged.empty:
        cols_to_pull = ['SKU', 'Retail Price']
        df_merged_sub = df_merged[cols_to_pull].rename(columns={'SKU': 'our_sku'})
        
        # Merge Retail Price
        df_comp = df_comp.merge(df_merged_sub, on='our_sku', how='left')
        
        # Merge Our Current Price
        if not df_live.empty:
            df_comp = df_comp.merge(df_live, on='our_sku', how='left')
        else:
            df_comp['Our Current Price'] = 0.0
            
        def get_base_price(r):
            curr = pd.to_numeric(r.get('Our Current Price', 0), errors='coerce')
            if pd.isna(curr): curr = 0
            retail = pd.to_numeric(r.get('Retail Price', 0), errors='coerce')
            if pd.isna(retail): retail = 0
            return curr if curr > 0 else retail
            
        df_comp['Target Price Num'] = df_comp.apply(get_base_price, axis=1)
        df_comp['Comp Price Num'] = pd.to_numeric(df_comp['buy_box_price'], errors='coerce').fillna(0)
        
        df_comp = df_comp[df_comp['Comp Price Num'] > 0]
        
        df_comp['Price Delta'] = df_comp['Comp Price Num'] - df_comp['Target Price Num']
        df_comp['Delta %'] = df_comp.apply(lambda x: (x['Price Delta'] / x['Target Price Num'] * 100) if x['Target Price Num'] > 0 else 0, axis=1)
        
        df_comp['Price Delta Formatted'] = df_comp['Price Delta'].apply(lambda x: f"${x:,.2f}")
        df_comp['Delta % Formatted'] = df_comp['Delta %'].apply(lambda x: f"{x:,.1f}%")
        
        aclass = df_comp[df_comp['priority'] == 'Direct Competitor']
        
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Direct Competitors Price vs. Ours**")
            if not aclass.empty:
                col_cfg = {
                    "Our Price": st.column_config.NumberColumn("Our Price", format="$%.2f"),
                    "Comp Price": st.column_config.NumberColumn("Comp Price", format="$%.2f"),
                    "Delta": st.column_config.NumberColumn("Delta", format="$%.2f")
                }
                st_disp = aclass[['our_sku', 'Target Price Num', 'comp_asin', 'Comp Price Num', 'Price Delta']].rename(
                    columns={'our_sku': 'SKU', 'Target Price Num': 'Our Price', 'comp_asin': 'Comp ASIN', 'Comp Price Num': 'Comp Price', 'Price Delta': 'Delta'})
                st.dataframe(st_disp.style.map(color_price_delta, subset=['Delta']), hide_index=True, column_config=col_cfg)
            else:
                st.info("No Direct Competitors configured.")
                
        with c2:
            st.markdown("**Global Price Delta Summary**")
            avg_delta_pct = df_comp['Delta %'].mean() if not df_comp.empty else 0
            st.metric("Avg Catalog Price vs Market", f"{avg_delta_pct:+.1f}%", help="Positive means market is higher. Negative means market is undercutting you.")
            
            summary_df = df_comp[['our_sku', 'priority', 'Delta %']].rename(
                columns={'our_sku': 'SKU', 'priority': 'Priority'})
            
            col_cfg = {
                "Delta %": st.column_config.NumberColumn("Delta %", format="%.1f %%")
            }
            st.dataframe(summary_df.sort_values(by='Priority').style.map(color_delta_pct, subset=['Delta %']), hide_index=True, column_config=col_cfg)
            
    else:
        st.warning("No Competitor data available.")