import streamlit as st
import pandas as pd
import sqlite3
import os
from datetime import datetime

DB_PATH = "data/overrides.db"

def get_db_connection():
    return sqlite3.connect(DB_PATH)

def init_competitor_db():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS competitors
                 (our_sku TEXT, 
                  comp_asin TEXT, 
                  priority TEXT, 
                  comp_brand TEXT, 
                  comp_title TEXT, 
                  buy_box_price REAL, 
                  coupon_value TEXT, 
                  est_vol REAL, 
                  last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  PRIMARY KEY (our_sku, comp_asin))''')
    conn.commit()
    conn.close()

def load_competitors():
    conn = get_db_connection()
    df = pd.read_sql_query("SELECT * FROM competitors", conn)
    conn.close()
    return df

def add_competitor(our_sku, comp_asin, priority):
    conn = get_db_connection()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO competitors (our_sku, comp_asin, priority) VALUES (?, ?, ?)", 
                  (our_sku, comp_asin, priority))
        conn.commit()
        return True, f"Competitor '{comp_asin}' added successfully to '{our_sku}'."
    except sqlite3.IntegrityError:
        return False, f"Duplicate entry: Competitor '{comp_asin}' is already tracked against SKU '{our_sku}'."
    finally:
        conn.close()

def delete_competitor(our_sku, comp_asin):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM competitors WHERE our_sku=? AND comp_asin=?", (our_sku, comp_asin))
    conn.commit()
    conn.close()

def format_currency(val):
    if pd.isna(val) or val == "" or val is None:
        return "Pending Sync"
    try:
        return f"${float(val):,.2f}"
    except:
        return val

def render_competitor_tab():
    st.markdown("### ⚔️ Competitor Tracker (Pillar 4)")
    st.caption("Active Market Share Intelligence & ASIN Tracking")
    
    init_competitor_db()
    
    # Load base target data (for Our SKU dropdown and Our Price/Vol)
    target_file = "data/targets_source.xlsx"
    df_targets = pd.DataFrame()
    if os.path.exists(target_file):
        df_targets = pd.read_excel(target_file, sheet_name="Targets", skiprows=2)
        # Ensure SKU is string
        if 'SKU' in df_targets.columns:
            df_targets['SKU'] = df_targets['SKU'].astype(str)
    
    our_skus = []
    if not df_targets.empty and 'SKU' in df_targets.columns:
        our_skus = sorted(df_targets['SKU'].dropna().unique().tolist())

    # INTAKE FORM
    with st.expander("➕ Add New Competitor Target", expanded=False):
        with st.form("add_comp_form", clear_on_submit=True):
            col1, col2, col3 = st.columns([2, 2, 1])
            new_sku = col1.selectbox("Our SKU (The Battlefield)", our_skus if our_skus else ["No SKUs Found"])
            new_asin = col2.text_input("Competitor ASIN").strip().upper()
            new_priority = col3.selectbox("Threat Priority", ["High", "Medium", "Low"])
            
            submit_btn = st.form_submit_button("Track Competitor")
            if submit_btn:
                if not new_asin:
                    st.error("Competitor ASIN cannot be empty.")
                else:
                    success, msg = add_competitor(new_sku, new_asin, new_priority)
                    if success:
                        st.success(msg)
                        time.sleep(1) # Allow visual confirmation before reload
                        st.rerun()
                    else:
                        st.warning(msg)

    # LOAD ACTIVE DATA
    df_comp = load_competitors()
    
    if df_comp.empty:
        st.info("No competitors tracked yet. Use the intake form above to add targets.")
        return

    # MERGE OUR DATA WITH COMPETITOR DB
    sku_data = []
    if not df_targets.empty:
        # Group by SKU to sum volume and get the retail price
        for sku in df_comp['our_sku'].unique():
            sku_rows = df_targets[df_targets['SKU'] == sku]
            if not sku_rows.empty:
                # Find price
                price_col = next((c for c in ['Retail Price', 'Price', 'Our Price'] if c in sku_rows.columns), None)
                our_price = pd.to_numeric(sku_rows[price_col].iloc[0], errors='coerce') if price_col else 0.0
                
                # Find volume
                vol_col = next((c for c in ['Estimated Volume/m', 'Units Sold 30 Days', 'Monthly Unit Volume', '30 Day Sales'] if c in sku_rows.columns), None)
                our_vol = pd.to_numeric(sku_rows[vol_col].sum(), errors='coerce') if vol_col else 0.0
                
                sku_data.append({'our_sku': sku, 'Our Price': our_price, 'Our 30D Vol': our_vol})

    df_our_data = pd.DataFrame(sku_data)
    if not df_our_data.empty:
        df_comp = df_comp.merge(df_our_data, on='our_sku', how='left')
    else:
        df_comp['Our Price'] = 0.0
        df_comp['Our 30D Vol'] = 0.0

    # Data Cleanup / Type enforcement
    df_comp['Our Price'] = df_comp['Our Price'].fillna(0.0)
    df_comp['buy_box_price'] = pd.to_numeric(df_comp['buy_box_price'], errors='coerce')
    df_comp['est_vol'] = pd.to_numeric(df_comp['est_vol'], errors='coerce').fillna(0)
    
    # Calculate Diff (Competitor Price - Our Price)
    df_comp['Diff.'] = df_comp['buy_box_price'] - df_comp['Our Price']
    
    # Filters
    st.markdown("#### 🎯 Active Targets")
    f1, f2 = st.columns(2)
    filter_sku = f1.selectbox("Filter by Our SKU", ["All"] + sorted(df_comp['our_sku'].unique().tolist()))
    filter_priority = f2.selectbox("Filter by Priority", ["All", "High", "Medium", "Low"])
    
    filtered_df = df_comp.copy()
    if filter_sku != "All":
        filtered_df = filtered_df[filtered_df['our_sku'] == filter_sku]
    if filter_priority != "All":
        filtered_df = filtered_df[filtered_df['priority'] == filter_priority]

    # Rename columns for display
    display_df = filtered_df.rename(columns={
        'our_sku': 'Our SKU',
        'comp_asin': 'Comp. ASIN',
        'priority': 'Priority',
        'comp_brand': 'Brand',
        'comp_title': 'Title',
        'buy_box_price': 'Buy Box Price',
        'coupon_value': 'Active Coupon',
        'est_vol': 'Est. Volume'
    })
    
    cols_to_show = ['Our SKU', 'Our Price', 'Brand', 'Comp. ASIN', 'Title', 'Priority', 'Buy Box Price', 'Active Coupon', 'Diff.', 'Est. Volume']
    
    # Fill missing text columns
    for c in ['Brand', 'Title', 'Active Coupon']:
        if c in display_df.columns:
            display_df[c] = display_df[c].fillna("Pending Sync")
            
    view_df = display_df[cols_to_show].copy()

    def style_row(row):
        styles = [''] * len(row)
        
        # Color difference column
        diff_val = row['Diff.']
        if pd.notna(diff_val):
            try:
                v = float(diff_val)
                # Green if competitor is more expensive, Red if competitor is cheaper
                diff_color = 'background-color: rgba(39, 174, 96, 0.2)' if v > 0 else 'background-color: rgba(231, 76, 60, 0.2)' if v < 0 else ''
                diff_idx = row.index.get_loc('Diff.')
                styles[diff_idx] = diff_color
            except:
                pass
            
        # Highlight High Priority
        if row['Priority'] == 'High':
            high_priority_color = 'background-color: rgba(243, 156, 18, 0.2); font-weight: bold;'
            for col in ['Brand', 'Comp. ASIN', 'Title', 'Priority']:
                idx = row.index.get_loc(col)
                styles[idx] = high_priority_color
                
        return styles
        
    styled_df = view_df.style.apply(style_row, axis=1).format({
        'Our Price': format_currency,
        'Buy Box Price': format_currency,
        'Diff.': format_currency,
        'Est. Volume': '{:,.0f}'
    }, na_rep="Pending Sync")
    
    st.dataframe(
        styled_df, 
        use_container_width=True,
        hide_index=True,
        column_config={
            "Title": st.column_config.TextColumn("Title", width="large"),
            "Comp. ASIN": st.column_config.TextColumn("Comp. ASIN"),
            "Est. Volume": st.column_config.NumberColumn("Est. Volume"),
            "Active Coupon": st.column_config.TextColumn("Active Coupon")
        }
    )
    
    # Delete Competitor UI
    st.markdown("---")
    with st.expander("🗑️ Remove Competitor"):
        del_col1, del_col2, del_col3 = st.columns([2, 2, 1])
        del_sku = del_col1.selectbox("Our SKU (to remove from)", df_comp['our_sku'].unique(), key="del_sku")
        
        valid_asins = df_comp[df_comp['our_sku'] == del_sku]['comp_asin'].unique() if not df_comp.empty else []
        del_asin = del_col2.selectbox("Competitor ASIN (to remove)", valid_asins, key="del_asin")
        
        if del_col3.button("Remove Target"):
            delete_competitor(del_sku, del_asin)
            st.success(f"Removed {del_asin} from {del_sku}'s target list.")
            st.rerun()

    st.caption("Pillar 4 Module | Market Share Intelligence Active | Pending API Sync")
