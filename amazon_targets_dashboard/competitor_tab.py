import streamlit as st
import pandas as pd
import os

@st.cache_data
def load_competitor_data():
    file_path = "data/competitor_tracker.xlsx"
    if not os.path.exists(file_path):
        return pd.DataFrame()
    try:
        df = pd.read_excel(file_path, sheet_name="Current")
        # Ensure correct types
        df['Our Price'] = pd.to_numeric(df['Our Price'], errors='coerce')
        df['Retail Price'] = pd.to_numeric(df['Retail Price'], errors='coerce')
        df['Sale Price'] = pd.to_numeric(df['Sale Price'], errors='coerce')
        df['Diff.'] = pd.to_numeric(df['Diff.'], errors='coerce')
        
        # Calculate Effective Competitor Price
        df['Comp Price'] = df['Sale Price'].fillna(df['Retail Price'])
        return df
    except Exception as e:
        st.error(f"Error loading competitor data: {e}")
        return pd.DataFrame()

def format_currency(val):
    if pd.isna(val):
        return ""
    return f"${val:,.2f}"

def render_competitor_tab():
    st.markdown("### ⚔️ Competitor Tracker (Pillar 4)")
    st.caption("Competitive Intelligence & Pricing Matrix")
    
    df = load_competitor_data()
    
    if df.empty:
        st.warning("⚠️ Competitor data source not found or empty. Please ensure data is loaded.")
        return
        
    # Top KPI Metrics
    tracked_skus = df['SKU'].nunique()
    total_competitors = df['Competitor ASIN'].nunique()
    
    # Win rate: instances where Diff. is > 0 (meaning we are cheaper)
    win_instances = len(df[df['Diff.'] > 0])
    total_instances = len(df.dropna(subset=['Diff.']))
    win_rate = (win_instances / total_instances) if total_instances > 0 else 0
    
    avg_price_delta = df['Diff.'].mean()
    
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(label="Tracked SKUs", value=tracked_skus)
    m2.metric(label="Total Competitor ASINs", value=total_competitors)
    m3.metric(label="Win Rate (Price)", value=f"{win_rate:.0%}")
    m4.metric(
        label="Avg Price Delta", 
        value=f"${avg_price_delta:,.2f}",
        delta=f"{avg_price_delta:,.2f}",
        delta_color="normal" if avg_price_delta >= 0 else "inverse"
    )
    
    st.markdown("---")
    
    # Filter Controls
    st.markdown("#### 🎯 Filters")
    f1, f2, f3 = st.columns(3)
    
    sku_list = ["All"] + sorted(df['SKU'].dropna().unique().tolist())
    brand_list = ["All"] + sorted(df['Brand'].dropna().unique().tolist())
    priority_list = ["All"] + sorted(df['Priority'].dropna().unique().tolist())
    
    selected_sku = f1.selectbox("Our SKU", sku_list)
    selected_brands = f2.multiselect("Competitor Brand", brand_list, default="All")
    selected_priority = f3.selectbox("Threat Priority", priority_list)
    
    # Apply Filters
    filtered_df = df.copy()
    if selected_sku != "All":
        filtered_df = filtered_df[filtered_df['SKU'] == selected_sku]
    if "All" not in selected_brands and len(selected_brands) > 0:
        filtered_df = filtered_df[filtered_df['Brand'].isin(selected_brands)]
    if selected_priority != "All":
        filtered_df = filtered_df[filtered_df['Priority'] == selected_priority]
        
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Matrix View
    st.markdown("#### 📊 Competitive Matrix")
    
    display_cols = ['SKU', 'Our Price', 'Brand', 'Competitor ASIN', 'Competitor Product Title', 'Priority', 'Comp Price', 'Diff.', 'Est. Vol']
    view_df = filtered_df[display_cols].copy()
    
    # Styling
    def highlight_diff(val):
        if pd.isna(val):
            return ''
        color = 'rgba(39, 174, 96, 0.2)' if val > 0 else 'rgba(231, 76, 60, 0.2)' if val < 0 else ''
        return f'background-color: {color}'
        
    styled_df = view_df.style.map(highlight_diff, subset=['Diff.']).format({
        'Our Price': format_currency,
        'Comp Price': format_currency,
        'Diff.': format_currency,
        'Est. Vol': '{:,.0f}'
    }, na_rep="-")
    
    st.dataframe(
        styled_df, 
        use_container_width=True,
        hide_index=True,
        column_config={
            "Competitor Product Title": st.column_config.TextColumn("Title", width="large"),
            "Competitor ASIN": st.column_config.TextColumn("Comp. ASIN"),
            "Est. Vol": st.column_config.NumberColumn("Est. Volume")
        }
    )
    
    st.markdown("---")
    st.caption("Pillar 4 Module | Data sourced from Local Excel Engine")
