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
        cols_to_numeric = ['Our Price', 'Retail Price', 'Sale Price']
        for col in cols_to_numeric:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Calculate Effective Competitor Price (Sale Price fallback to Retail Price)
        df['Comp Price'] = df['Sale Price'].fillna(df['Retail Price'])
        
        # Recalculate Diff: (Comp Price - Our Price). Positive = We are cheaper.
        df['Diff.'] = df['Comp Price'] - df['Our Price']
        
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
    
    # Dynamic KPI Metrics
    st.markdown("#### 📈 Key Metrics")
    
    if selected_sku != "All":
        # --- SINGLE SKU MODE (Active Optimization Engine) ---
        our_price = filtered_df['Our Price'].iloc[0] if not filtered_df.empty else 0
        
        # Calculate Rank
        all_prices = filtered_df['Comp Price'].dropna().tolist()
        all_prices.append(our_price)
        all_prices = sorted(list(set(all_prices)))
        rank = all_prices.index(our_price) + 1
        total_ranked = len(all_prices)
        
        # Calculate Recommended Price Engine (Harden against outliers)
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
            
        # Decision Matrix with 15% Guardrail
        max_drop = our_price * 0.15  # Maximum allowable drop is 15%
        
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
            
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Our Price", f"${our_price:,.2f}", f"Rank: {rank} of {total_ranked}", delta_color="off")
        
        # Display Target Price with recommendation direction
        if "Manual Review" in recommendation:
            m2.metric("Target Price", f"N/A", recommendation, delta_color="off")
        elif recommendation == "Optimal (Hold)":
            m2.metric("Target Price", f"${target_price:,.2f}", "Optimal", delta_color="off")
        elif target_price > our_price:
            m2.metric("Target Price", f"${target_price:,.2f}", f"+${target_price - our_price:,.2f} {recommendation}", delta_color="normal")
        else:
            m2.metric("Target Price", f"${target_price:,.2f}", f"-${our_price - target_price:,.2f} {recommendation}", delta_color="inverse")
            
        m3.metric("Strike Zone (Median)", f"${strike_zone:,.2f}")
        m4.metric("Tracked Competitors", len(filtered_df))
        
    else:
        # --- GLOBAL MODE ---
        tracked_skus = filtered_df['SKU'].nunique()
        total_competitors = filtered_df['Competitor ASIN'].nunique()
        
        # Win rate: instances where Diff. is > 0 (meaning Comp Price > Our Price)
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
    
    # Row-based styling for High Priority
    def style_row(row):
        styles = [''] * len(row)
        
        # Highlight Diff column
        diff_val = row['Diff.']
        if pd.notna(diff_val):
            diff_color = 'background-color: rgba(39, 174, 96, 0.2)' if diff_val > 0 else 'background-color: rgba(231, 76, 60, 0.2)' if diff_val < 0 else ''
            diff_idx = row.index.get_loc('Diff.')
            styles[diff_idx] = diff_color
            
        # Highlight High Priority context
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
    st.caption("Pillar 4 Module | High-Priority Threat Highlighting Active")
