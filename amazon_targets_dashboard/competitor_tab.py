import streamlit as st
import pandas as pd
import sqlite3
import os
import time
import plotly.express as px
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
                  regular_price REAL,
                  sales_rank INTEGER,
                  category TEXT,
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

def load_live_prices():
    try:
        conn = get_db_connection()
        df = pd.read_sql_query("SELECT sku, current_price, sales_rank, category FROM our_live_prices", conn)
        conn.close()
        df['sku'] = df['sku'].astype(str).str.strip()
        df['current_price'] = pd.to_numeric(df['current_price'], errors='coerce').fillna(0.0)
        return df
    except Exception:
        return pd.DataFrame(columns=['sku', 'current_price', 'sales_rank', 'category'])

def add_competitor(our_sku, comp_asin, priority):
    conn = get_db_connection()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO competitors (our_sku, comp_asin, priority) VALUES (?, ?, ?)", 
                  (our_sku, comp_asin, priority))
        conn.commit()
        return True, f"Competitor '{comp_asin}' added successfully."
    except sqlite3.IntegrityError:
        return False, f"Duplicate entry."
    finally:
        conn.close()

def delete_competitor(our_sku, comp_asin):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM competitors WHERE our_sku=? AND comp_asin=?", (our_sku, comp_asin))
    conn.commit()
    conn.close()

def render_competitor_tab():
    st.markdown("### ⚔️ Competitor Tracker (Pillar 4)")
    st.caption("Active Market Share Intelligence & ASIN Tracking")

    # --- LEGEND ---
    st.markdown("""
        <div style='display: flex; gap: 20px; padding: 10px; background-color: rgba(128, 128, 128, 0.1); border-radius: 8px; margin-bottom: 20px;'>
            <span style='font-size: 0.9rem;'><b>Legend:</b></span>
            <span style='font-size: 0.9rem;'>🔴 Direct Competitor</span>
            <span style='font-size: 0.9rem;'>🟡 High Priority</span>
            <span style='font-size: 0.9rem;'>⚪ Low Priority</span>
        </div>
    """, unsafe_allow_html=True)

    init_competitor_db()

    # Load base target data from global state
    if "df_merged" in st.session_state:
        df_targets = st.session_state.df_merged.copy()
    else:
        df_targets = pd.DataFrame()
        
    our_skus = sorted(df_targets['SKU'].dropna().unique().tolist()) if not df_targets.empty else []

    # INTAKE FORM
    with st.expander("➕ Add New Competitor Target", expanded=False):
        with st.form("add_comp_form", clear_on_submit=True):
            col1, col2, col3 = st.columns([2, 2, 1])
            new_sku = col1.selectbox("Our SKU", our_skus if our_skus else ["No SKUs Found"])
            new_asin = col2.text_input("Competitor ASIN").strip().upper()
            new_priority = col3.selectbox("Threat Priority", ["Direct Competitor", "High Priority", "Low Priority"])
            if st.form_submit_button("Track Competitor"):
                if new_asin:
                    success, msg = add_competitor(new_sku, new_asin, new_priority)
                    if success: st.success(msg); time.sleep(1); st.rerun()
                    else: st.warning(msg)

    # LOAD DATA
    df_comp = load_competitors()
    if df_comp.empty:
        st.info("No competitors tracked yet.")
        return

    # Retail Price and Volume from Excel
    retail_prices = {}
    our_vol_map = {}
    if not df_targets.empty:
        for sku in df_comp['our_sku'].unique():
            sku_rows = df_targets[df_targets['SKU'] == sku]
            if not sku_rows.empty:
                price_col = next((c for c in ['Retail Price', 'Price', 'Our Price'] if c in sku_rows.columns), None)
                retail_prices[sku] = pd.to_numeric(sku_rows[price_col].iloc[0], errors='coerce') if price_col else 0.0
                vol_col = next((c for c in ['Estimated Volume/m', 'Units Sold 30 Days', 'Monthly Unit Volume'] if c in sku_rows.columns), None)
                our_vol_map[sku] = pd.to_numeric(sku_rows[vol_col].sum(), errors='coerce') if vol_col else 0.0

    # Live Data
    df_live = load_live_prices()
    live_price_map = dict(zip(df_live['sku'], df_live['current_price']))
    live_rank_map = dict(zip(df_live['sku'], df_live['sales_rank']))
    
    df_comp['Retail Price'] = df_comp['our_sku'].map(retail_prices).fillna(0.0)
    df_comp['Our Current Price'] = df_comp['our_sku'].map(live_price_map).fillna(0.0)
    df_comp['Our Rank'] = df_comp['our_sku'].map(live_rank_map).fillna(0)
    df_comp['Our Units'] = df_comp['our_sku'].map(our_vol_map).fillna(0)

    # Market Share Calculation
    def estimate_market_share(row):
        our_rank = row['Our Rank']
        rival_rank = row['sales_rank']
        our_units = row['Our Units']
        if our_rank > 0 and rival_rank and rival_rank > 0 and our_units > 0:
            est_rival_units = our_units * ( (our_rank / rival_rank) ** 0.5 )
            return int(est_rival_units)
        return 0
    df_comp['Est. Rival Vol'] = df_comp.apply(estimate_market_share, axis=1)

    df_comp['buy_box_price'] = pd.to_numeric(df_comp['buy_box_price'], errors='coerce').fillna(0.0)
    df_comp['_base_price'] = df_comp.apply(lambda r: r['Our Current Price'] if r['Our Current Price'] > 0 else r['Retail Price'], axis=1)
    df_comp['Diff.'] = df_comp['buy_box_price'] - df_comp['_base_price']

    # --- FILTERS ---
    st.markdown("#### 🎯 Active Targets")
    f1, f2 = st.columns(2)
    filter_sku = f1.selectbox("Filter by Our SKU", ["All"] + sorted(df_comp['our_sku'].unique().tolist()))
    filter_priority = f2.selectbox("Filter by Priority", ["All", "Direct Competitor", "High Priority", "Low Priority"])

    filtered_df = df_comp.copy()
    if filter_sku != "All": filtered_df = filtered_df[filtered_df['our_sku'] == filter_sku]
    if filter_priority != "All": filtered_df = filtered_df[filtered_df['priority'] == filter_priority]

    # --- GRAPHS ---
    if not filtered_df.empty:
        st.markdown("---")
        if filter_sku == "All":
            st.markdown("#### 🌍 Market Topography (Global View)")
            g1, g2 = st.columns(2)
            with g1:
                pie_df = filtered_df['priority'].value_counts().reset_index()
                pie_df.columns = ['Priority', 'Count']
                fig_pie = px.pie(pie_df, values='Count', names='Priority', hole=0.4, title="Threat Distribution",
                                 color='Priority', color_discrete_map={'Direct Competitor':'#e74c3c', 'High Priority':'#f39c12', 'Low Priority':'#95a5a6'})
                fig_pie.update_layout(height=280, margin=dict(t=30, b=10, l=10, r=10))
                st.plotly_chart(fig_pie, use_container_width=True)
            with g2:
                share_df = filtered_df[filtered_df['Est. Rival Vol'] > 0].copy()
                if not share_df.empty:
                    share_df = share_df.sort_values(by='Est. Rival Vol', ascending=False).head(10)
                    fig_share = px.bar(share_df, x='comp_asin', y='Est. Rival Vol', color='priority',
                                      title="Top Rivals by Estimated Volume",
                                      color_discrete_map={'Direct Competitor':'#e74c3c', 'High Priority':'#f39c12', 'Low Priority':'#95a5a6'})
                    fig_share.update_layout(height=280, margin=dict(t=30, b=10, l=10, r=10), xaxis_title="Rival ASIN", yaxis_title="Est. Monthly Units")
                    st.plotly_chart(fig_share, use_container_width=True)
                else:
                    st.info("Run a Sync to generate BSR-based Market Share estimates.")
        else:
            st.markdown(f"#### 🎯 Tactical View: {filter_sku}")
            
            sku_df = filtered_df[filtered_df['buy_box_price'] > 0].copy()
            if not sku_df.empty:
                our_p = sku_df.iloc[0]['_base_price']
                
                direct_df = sku_df[sku_df['priority'] == 'Direct Competitor']
                hp_df = sku_df[sku_df['priority'] == 'High Priority']
                
                m1, m2, m3 = st.columns(3)
                m1.metric("Our Current Price", f"${our_p:.2f}")
                
                if not direct_df.empty:
                    avg_direct = direct_df['buy_box_price'].mean()
                    delta_direct = avg_direct - our_p
                    m2.metric("Direct Competitor Avg", f"${avg_direct:.2f}", f"{delta_direct:+.2f} vs Us", delta_color="inverse")
                else:
                    m2.metric("Direct Competitor Avg", "N/A")
                    
                if not hp_df.empty:
                    avg_hp = hp_df['buy_box_price'].mean()
                    delta_hp = avg_hp - our_p
                    m3.metric("High Priority Avg", f"${avg_hp:.2f}", f"{delta_hp:+.2f} vs Us", delta_color="inverse")
                else:
                    m3.metric("High Priority Avg", "N/A")
            
            st.markdown("<br>", unsafe_allow_html=True)
            g1, g2 = st.columns(2)
            
            with g1:
                if not sku_df.empty:
                    our_p = sku_df.iloc[0]['_base_price']
                    chart_data = [{'Name': 'OURS', 'Price': our_p, 'Type': 'Us'}]
                    for _, r in sku_df.iterrows():
                        chart_data.append({'Name': r['comp_asin'], 'Price': r['buy_box_price'], 'Type': r['priority']})
                    fig_bar = px.bar(pd.DataFrame(chart_data), x='Name', y='Price', color='Type', title="Price Comparison",
                                     color_discrete_map={'Us':'#2ecc71', 'Direct Competitor':'#e74c3c', 'High Priority':'#f39c12', 'Low Priority':'#95a5a6'})
                    fig_bar.add_hline(y=our_p, line_dash="dot", line_color="#2ecc71")
                    fig_bar.update_layout(height=300, margin=dict(t=30, b=10, l=10, r=10))
                    st.plotly_chart(fig_bar, use_container_width=True)
            with g2:
                if not sku_df.empty and sku_df['Est. Rival Vol'].sum() > 0:
                    our_units = sku_df.iloc[0]['Our Units']
                    v_data = [{'Name': 'OURS', 'Units': our_units, 'Type': 'Us'}]
                    for _, r in sku_df.iterrows():
                        v_data.append({'Name': r['comp_asin'], 'Units': r['Est. Rival Vol'], 'Type': r['priority']})
                    fig_vol = px.bar(pd.DataFrame(v_data), x='Name', y='Units', color='Type', title="Relative Market Share (Units)",
                                     color_discrete_map={'Us':'#2ecc71', 'Direct Competitor':'#e74c3c', 'High Priority':'#f39c12', 'Low Priority':'#95a5a6'})
                    fig_vol.update_layout(height=300, margin=dict(t=30, b=10, l=10, r=10))
                    st.plotly_chart(fig_vol, use_container_width=True)
        st.markdown("---")

    # --- TABLE DISPLAY ---
    display_df = filtered_df.copy()
    display_df['Signal'] = display_df['priority'].apply(lambda p: "🔴" if p=="Direct Competitor" else ("🟡" if p=="High Priority" else "⚪"))
    
    display_df = display_df.rename(columns={
        'our_sku': 'Our SKU', 'comp_asin': 'Comp. ASIN', 'priority': 'Priority', 'comp_brand': 'Competitor Brand',
        'comp_title': 'Competitor Name', 'buy_box_price': 'Buy Box', 'est_vol': 'Override Vol',
        'Est. Rival Vol': 'Est. Vol (Rank)', 'sales_rank': 'Rank', 'last_updated': 'Last Sync'
    })
    
    for c in ['Competitor Brand', 'Competitor Name']:
        if c in display_df.columns:
            display_df[c] = display_df[c].fillna("Pending Sync")

    # Format Last Sync
    if 'Last Sync' in display_df.columns:
        display_df['Last Sync'] = pd.to_datetime(display_df['Last Sync'], errors='coerce').dt.strftime('%m-%d %H:%M')

    cols = ['Signal', 'Our SKU', 'Retail Price', 'Our Current Price', 'Competitor Brand', 'Comp. ASIN', 'Competitor Name', 'Priority', 'Buy Box', 'Diff.', 'Rank', 'Est. Vol (Rank)', 'Last Sync']
    view_df = display_df[[c for c in cols if c in display_df.columns]].copy()

    edited_df = st.data_editor(
        view_df, key="comp_editor", use_container_width=True, hide_index=True,
        column_config={
            "Priority": st.column_config.SelectboxColumn("Priority", options=["Direct Competitor", "High Priority", "Low Priority"], required=True),
            "Retail Price": st.column_config.NumberColumn(format="$%.2f"),
            "Our Current Price": st.column_config.NumberColumn(format="$%.2f"),
            "Buy Box": st.column_config.NumberColumn(format="$%.2f"),
            "Diff.": st.column_config.NumberColumn(format="$%.2f"),
            "Est. Vol (Rank)": st.column_config.NumberColumn(format="%d"),
            "Rank": st.column_config.NumberColumn(format="%d"),
            "Competitor Name": st.column_config.TextColumn("Competitor Name", width="large"),
            "Last Sync": st.column_config.TextColumn("Last Sync", width="small", disabled=True),
        },
        disabled=[c for c in view_df.columns if c != 'Priority']
    )

    if st.session_state.get("comp_editor") and st.session_state.comp_editor["edited_rows"]:
        conn = get_db_connection()
        for idx, changes in st.session_state.comp_editor["edited_rows"].items():
            if "Priority" in changes:
                sku, asin = view_df.iloc[idx]["Our SKU"], view_df.iloc[idx]["Comp. ASIN"]
                conn.execute("UPDATE competitors SET priority = ? WHERE our_sku = ? AND comp_asin = ?", (changes["Priority"], sku, asin))
        conn.commit(); conn.close(); st.success("Updated"); time.sleep(0.5); st.rerun()

    st.markdown("---")
    with st.expander("🗑️ Remove Competitor"):
        del_sku = st.selectbox("SKU", df_comp['our_sku'].unique(), key="del_sku")
        del_asin = st.selectbox("ASIN", df_comp[df_comp['our_sku'] == del_sku]['comp_asin'].unique(), key="del_asin")
        if st.button("Remove Target"):
            delete_competitor(del_sku, del_asin)
            st.success("Removed"); st.rerun()

    st.caption("Pillar 4 | Market Share Intelligence Active (BSR-Based)")
