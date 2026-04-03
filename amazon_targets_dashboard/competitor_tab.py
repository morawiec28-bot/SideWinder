import streamlit as st
import pandas as pd
import os

@st.cache_data
def load_competitor_data():
    comp_file = "data/competitor_tracker.xlsx"
    target_file = "data/targets_source.xlsx"
    
    if not os.path.exists(comp_file):
        return pd.DataFrame(), pd.DataFrame()
        
    try:
        # Load Competitor Data
        df_comp = pd.read_excel(comp_file, sheet_name="Current")
        cols_to_numeric = ['Our Price', 'Retail Price', 'Sale Price', 'Est. Vol']
        for col in cols_to_numeric:
            if col in df_comp.columns:
                df_comp[col] = pd.to_numeric(df_comp[col], errors='coerce')
                
        df_comp['Comp Price'] = df_comp['Sale Price'].fillna(df_comp['Retail Price'])
        df_comp['Diff.'] = df_comp['Comp Price'] - df_comp['Our Price']
        
        # Load Target Data for Our Volume
        if os.path.exists(target_file):
            df_targets = pd.read_excel(target_file, sheet_name="Targets", skiprows=2)
            # Find the best match for monthly volume based on master file schema
            vol_col = next((col for col in ['Estimated Volume/m', 'Units Sold 30 Days', 'Monthly Unit Volume', '30 Day Sales'] if col in df_targets.columns), None)
            
            if vol_col and 'SKU' in df_targets.columns:
                # Group by SKU if there are duplicates (e.g., FBA/FBM)
                df_our_vol = df_targets.groupby('SKU')[vol_col].sum().reset_index()
                df_our_vol.rename(columns={vol_col: 'Our 30D Vol'}, inplace=True)
            else:
                df_our_vol = pd.DataFrame(columns=['SKU', 'Our 30D Vol'])
        else:
            df_our_vol = pd.DataFrame(columns=['SKU', 'Our 30D Vol'])
            
        return df_comp, df_our_vol
    except Exception as e:
        st.error(f"Error loading data: {e}")
        return pd.DataFrame(), pd.DataFrame()

def format_currency(val):
    if pd.isna(val):
        return ""
    return f"${val:,.2f}"

def render_competitor_tab():
    st.markdown("### ⚔️ Competitor Tracker (Pillar 4)")
    st.caption("Competitive Intelligence & Market Share Estimation")
    
    df_comp, df_our_vol = load_competitor_data()
    
    if df_comp.empty:
        st.warning("⚠️ Competitor data source not found or empty. Please ensure data is loaded.")
        return
        
    # Filter Controls
    st.markdown("#### 🎯 Filters")
    f1, f2, f3 = st.columns(3)
    
    sku_list = ["All"] + sorted(df_comp['SKU'].dropna().unique().tolist())
    brand_list = ["All"] + sorted(df_comp['Brand'].dropna().unique().tolist())
    priority_list = ["All"] + sorted(df_comp['Priority'].dropna().unique().tolist())
    
    selected_sku = f1.selectbox("Our SKU", sku_list)
    selected_brands = f2.multiselect("Competitor Brand", brand_list, default="All")
    selected_priority = f3.selectbox("Threat Priority", priority_list)
    
    # Apply Filters
    filtered_df = df_comp.copy()
    if selected_sku != "All":
        filtered_df = filtered_df[filtered_df['SKU'] == selected_sku]
    if "All" not in selected_brands and len(selected_brands) > 0:
        filtered_df = filtered_df[filtered_df['Brand'].isin(selected_brands)]
    if selected_priority != "All":
        filtered_df = filtered_df[filtered_df['Priority'] == selected_priority]
        
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Dynamic KPI Metrics
    st.markdown("#### 📈 Key Metrics")
    
    if selected_sku != "All":
        # --- SINGLE SKU MODE (Active Optimization Engine) ---
        our_price = filtered_df['Our Price'].iloc[0] if not filtered_df.empty else 0
        
        # Merge Our Volume
        our_vol = 0
        if not df_our_vol.empty and selected_sku in df_our_vol['SKU'].values:
            our_vol = df_our_vol.loc[df_our_vol['SKU'] == selected_sku, 'Our 30D Vol'].iloc[0]
            
        # Market Share Calculations
        comp_vol_total = filtered_df['Est. Vol'].sum()
        total_market_vol = our_vol + comp_vol_total
        est_market_share = (our_vol / total_market_vol) if total_market_vol > 0 else 0
        
        # Recommendation Engine
        high_threats = filtered_df[filtered_df['Priority'] == 'High']
        med_threats = filtered_df[filtered_df['Priority'] == 'Medium']
        low_threats = filtered_df[filtered_df['Priority'] == 'Low']
        
        if not high_threats.empty:
            strike_zone = high_threats['Comp Price'].median()
        elif not med_threats.empty:
            strike_zone = med_threats['Comp Price'].median()
        elif not low_threats.empty:
            strike_zone = low_threats['Comp Price'].median()
        else:
            strike_zone = our_price
            
        max_drop = our_price * 0.15
        
        if pd.isna(strike_zone):
            target_price = our_price
            recommendation = "Hold (No Data)"
        elif our_price > strike_zone:
            proposed_target = strike_zone - 0.05
            if (our_price - proposed_target) > max_drop:
                target_price = our_price
                recommendation = "⚠️ Manual Review (Excessive Drop Required)"
            else:
                target_price = proposed_target
                recommendation = "Reduce (Undercut)"
        elif our_price < (strike_zone - 0.50):
            target_price = strike_zone - 0.05
            recommendation = "Raise (Margin Recovery)"
        else:
            target_price = our_price
            recommendation = "Optimal (Hold)"
            
        # UI Metrics Layout
        col1, col2, col3, col4 = st.columns(4)
        
        with col1:
            st.metric("Our Price", f"${our_price:,.2f}")
            if "Manual Review" in recommendation:
                st.metric("Target Price", f"N/A", recommendation, delta_color="off")
            elif recommendation == "Optimal (Hold)":
                st.metric("Target Price", f"${target_price:,.2f}", "Optimal", delta_color="off")
            elif target_price > our_price:
                st.metric("Target Price", f"${target_price:,.2f}", f"+${target_price - our_price:,.2f} {recommendation}", delta_color="normal")
            else:
                st.metric("Target Price", f"${target_price:,.2f}", f"-${our_price - target_price:,.2f} {recommendation}", delta_color="inverse")
                
        with col2:
            st.metric("Our 30D Vol", f"{our_vol:,.0f}")
            st.metric("Comp. Market Vol", f"{comp_vol_total:,.0f}")
            
        with col3:
            st.metric("Est. Market Share", f"{est_market_share:.1%}")
            st.metric("Strike Zone (Median)", f"${strike_zone:,.2f}")
            
        with col4:
            st.metric("Tracked Competitors", len(filtered_df))
            
    else:
        # --- GLOBAL MODE ---
        tracked_skus = filtered_df['SKU'].nunique()
        total_competitors = filtered_df['Competitor ASIN'].nunique()
        win_instances = len(filtered_df[filtered_df['Diff.'] > 0])
        total_instances = len(filtered_df.dropna(subset=['Diff.']))
        win_rate = (win_instances / total_instances) if total_instances > 0 else 0
        avg_price_delta = filtered_df['Diff.'].mean()
        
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
    
    # Matrix View
    st.markdown("#### 📊 Competitive Matrix")
    
    display_cols = ['SKU', 'Our Price', 'Brand', 'Competitor ASIN', 'Competitor Product Title', 'Priority', 'Comp Price', 'Diff.', 'Est. Vol']
    view_df = filtered_df[display_cols].copy()
    
    def style_row(row):
        styles = [''] * len(row)
        diff_val = row['Diff.']
        if pd.notna(diff_val):
            diff_color = 'background-color: rgba(39, 174, 96, 0.2)' if diff_val > 0 else 'background-color: rgba(231, 76, 60, 0.2)' if diff_val < 0 else ''
            diff_idx = row.index.get_loc('Diff.')
            styles[diff_idx] = diff_color
            
        if row['Priority'] == 'High':
            high_priority_color = 'background-color: rgba(243, 156, 18, 0.2); font-weight: bold;'
            for col in ['Brand', 'Competitor ASIN', 'Competitor Product Title', 'Priority']:
                idx = row.index.get_loc(col)
                styles[idx] = high_priority_color
                
        return styles
        
    styled_df = view_df.style.apply(style_row, axis=1).format({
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
    st.caption("Pillar 4 Module | Market Share Intelligence Active")
