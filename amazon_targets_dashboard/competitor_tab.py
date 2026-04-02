import streamlit as st
import pandas as pd

def render_competitor_tab():
    st.markdown("### ⚔️ Competitor Tracker (Pillar 4)")
    st.caption("Competitive Intelligence & Pricing Matrix")
    
    st.info("🔌 Data ingestion pending. UI Layout Prototype active.")
    
    # Top KPI Metrics
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(label="Tracked SKUs", value="--")
    m2.metric(label="Total Competitor ASINs", value="--")
    m3.metric(label="Win Rate (Price)", value="--")
    m4.metric(label="Avg Price Delta", value="--")
    
    st.markdown("---")
    
    # Filter Controls (Disabled for prototype)
    st.markdown("#### 🎯 Filters")
    f1, f2, f3 = st.columns(3)
    f1.selectbox("Our SKU", ["All SKUs", "Example-SKU-1"], disabled=True)
    f2.multiselect("Competitor Brand", ["All Brands"], disabled=True)
    f3.selectbox("Threat Priority", ["All", "High", "Medium", "Low"], disabled=True)
    
    st.markdown("<br>", unsafe_allow_html=True)
    
    # Matrix View Placeholder
    st.markdown("#### 📊 Competitive Matrix")
    
    dummy_data = pd.DataFrame({
        "Our SKU": ["Example-SKU-1", "Example-SKU-1", "Example-SKU-2"],
        "Our Price": ["$26.99", "$26.99", "$54.99"],
        "Competitor Brand": ["Estwing", "Truper", "Iris"],
        "Competitor ASIN": ["B0CXXXXX1", "B0CXXXXX2", "B0CXXXXX3"],
        "Priority": ["High", "Low", "High"],
        "Comp. Price": ["$62.69", "$26.22", "$43.99"],
        "Diff": ["+$35.70", "-$0.77", "-$11.00"],
        "Est. Vol": [75, 20, 150]
    })
    
    st.dataframe(
        dummy_data, 
        use_container_width=True,
        hide_index=True
    )
    
    st.markdown("---")
    st.caption("Pillar 4 Module | Awaiting Excel Source Ingestion")