import streamlit as st
import pandas as pd
import datetime
import random
import sqlite3

def render_war_room_tab():
    st.title("🦅 SIDEWINDER: STRATEGIC COMMAND")
    st.caption("CEO Hierarchy: AMRAAM | TRIDENT | SPARROW")
    
    # Check if we have the audit DB
    DB_PATH = "data/bot_audit.sqlite"
    # Ensure tables exist
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY, timestamp DATETIME, bot TEXT, action TEXT, impact TEXT, reason TEXT);')
    conn.commit()
    conn.close()

    # --- CEO STRATEGIC BRIEFING ---
    with st.container():
        st.markdown("### 👔 CEO STRATEGIC BRIEF")
        st.info("**SideWinder Core:** 'Current market conditions favor aggressive pricing on TAC-88. AMRAAM reports top rival is OOS. SPARROW confirms healthy stock. TRIDENT is standing by for bid surge approval.'")
        
        c1, c2, c3 = st.columns(3)
        c1.metric("EST. DAILY PROFIT", "$2,140.00", delta="+15%")
        c2.metric("SYSTEM CONCORDANCE", "98%", delta="HIGH")
        c3.metric("PENDING ACTIONS", "4", delta="-1")

    st.markdown("---")

    # --- MAIN VIEW: BATTLE MAP & ALERTS ---
    col_battle, col_alerts = st.columns([2, 1])

    with col_battle:
        st.subheader("🗺️ LIVE BATTLE MAP (SKU STATUS)")
        view_mode = st.radio("OPERATIONAL MODE", ["COMMANDER", "ANALYST"], horizontal=True, label_visibility="collapsed")
        
        # Dummy SKU data for the shell
        sku_data = pd.DataFrame([
            {"SKU": "TAC-88", "Status": "🔥 DOMINATING", "Margin": "32%", "Action": "Surge Ready"},
            {"SKU": "OUT-45", "Status": "⚠️ UNDER ATTACK", "Margin": "18%", "Action": "Match +5%"},
            {"SKU": "ELT-77", "Status": "📊 STABLE", "Margin": "25%", "Action": "Hold"},
            {"SKU": "BK-22", "Status": "❄️ COOLING", "Margin": "12%", "Action": "Liquidation?"}
        ])
        
        def style_status(val):
            if "DOMINATING" in val: return "background-color: rgba(5, 150, 105, 0.2); color: #059669; font-weight: bold;"
            if "ATTACK" in val: return "background-color: rgba(239, 68, 68, 0.2); color: #ef4444; font-weight: bold;"
            return ""

        st.dataframe(sku_data.style.map(style_status, subset=['Status']), use_container_width=True, hide_index=True)
        
        if view_mode == "ANALYST":
            st.write("### 📈 AGGREGATE PERFORMANCE (7D)")
            chart_data = pd.DataFrame([random.randint(10, 50) for _ in range(7)], columns=["Conversions"])
            st.line_chart(chart_data)

    with col_alerts:
        st.subheader("🔔 ACTION TRIAGE")
        
        with st.expander("🚀 AMRAAM (Market)", expanded=True):
            st.markdown("##### Priority 1 Rival OOS (SKU-TAC-88)")
            st.caption("Strategic opening for price surge (+15%)")
            if st.button("APPROVE SURGE", key="surge_btn", use_container_width=True):
                st.toast("AMRAAM Executing Surge Command...")
        
        with st.expander("🛡️ TRIDENT (Ads)"):
            st.markdown("##### High ACoS Leak: 'tactical gear'")
            st.caption("ACoS: 42% | Spend: $120")
            if st.button("SUPPRESS BID (-10%)", key="pause_btn", use_container_width=True):
                st.toast("Trident: Bid adjusted.")
        
        with st.expander("🐦 SPARROW (Inventory)"):
            st.markdown("##### Stockout Warning: SKU-OUT-45")
            st.caption("Supply: 12 Days | Lead Time: 14 Days")
            if st.button("CREATE RESTOCK PLAN", key="claim_btn", use_container_width=True):
                st.toast("Sparrow: Drafting replenishment order...")

    st.markdown("---")

    # --- BOT TEAM FOOTER ---
    st.subheader("🛡️ DEPARTMENT HEADS")
    b1, b2, b3 = st.columns(3)
    
    def bot_status(col, name, icon, quota, status="ACTIVE"):
        col.markdown(f"**{icon} {name}**")
        col.progress(quota/100)
        col.caption(f"{status} | {quota}% Quota Remaining")

    bot_status(b1, "AMRAAM (Market)", "🚀", 85)
    bot_status(b2, "TRIDENT (Ads)", "🛡️", 42)
    bot_status(b3, "SPARROW (Stock)", "🐦", 90)

    st.caption(f"Last Global Sync: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} UTC | SideWinder CEO Interface v2.0")
