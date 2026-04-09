import streamlit as st
import pandas as pd
import datetime
import sqlite3
import os
from amraam_engine import generate_amraam_alerts
from sparrow_engine import generate_sparrow_alerts

DB_PATH = "data/overrides.db"

def get_db_connection():
    return sqlite3.connect(DB_PATH)

def load_competitors():
    conn = get_db_connection()
    df = pd.read_sql_query("SELECT * FROM competitors", conn)
    conn.close()
    return df

def get_bot_meta(bot_key):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT value FROM system_meta WHERE key=?", (f"{bot_key}_last_engaged",))
    res = c.fetchone()
    conn.close()
    return res[0] if res else "Never"

def render_war_room_tab():
    st.title("🦅 SIDEWINDER: STRATEGIC COMMAND")
    st.caption("CEO Hierarchy: AMRAAM | TRIDENT | SPARROW")
    
    # Load System Data
    df_merged = st.session_state.get("df_merged")
    df_comp = load_competitors()
    
    amraam_engaged = get_bot_meta("amraam")
    trident_engaged = get_bot_meta("trident")
    sparrow_engaged = get_bot_meta("sparrow")

    # ── Load live prices for SPARROW correlation ───────────────────────────
    our_prices = {}
    try:
        conn = get_db_connection()
        price_df = pd.read_sql_query("SELECT sku, current_price FROM our_live_prices", conn)
        conn.close()
        our_prices = dict(zip(price_df['sku'].str.strip(), price_df['current_price']))
    except Exception:
        pass

    # Generate Alerts early so we can use the counts
    df_amraam_alerts = generate_amraam_alerts(df_comp, df_merged)
    alert_count = len(df_amraam_alerts) if not df_amraam_alerts.empty else 0

    df_sparrow_alerts = generate_sparrow_alerts(df_merged, df_comp, our_prices)
    sparrow_count = len(df_sparrow_alerts) if not df_sparrow_alerts.empty else 0

    # --- CEO STRATEGIC BRIEFING (Dynamic) ---
    with st.container():
        st.markdown("### 👔 CEO STRATEGIC BRIEF")
        
        # --- A-CLASS TRIAGE HIGHLIGHT ---
        # Filter alerts to only show A-Class items
        a_class_alerts = pd.DataFrame()
        if not df_amraam_alerts.empty and df_merged is not None and not df_merged.empty:
            # We need to rely on '30 Day Sales' which is a standard column.
            if '30 Day Sales' in df_merged.columns:
                df_merged['30 Day Sales Num'] = pd.to_numeric(df_merged['30 Day Sales'].astype(str).str.replace('—', '0').str.replace('$', '', regex=False).str.replace(',', '', regex=False), errors='coerce').fillna(0)
                pareto_calc = df_merged[['SKU', '30 Day Sales Num']].copy().sort_values(by='30 Day Sales Num', ascending=False)
                total_sales = pareto_calc['30 Day Sales Num'].sum()
                
                if total_sales > 0:
                    pareto_calc['Cum_Pct'] = pareto_calc['30 Day Sales Num'].cumsum() / total_sales
                    top_80_skus = pareto_calc[pareto_calc['Cum_Pct'] <= 0.80]['SKU'].tolist()
                    a_class_alerts = df_amraam_alerts[df_amraam_alerts['Our SKU'].isin(top_80_skus)].copy()
            else:
                st.warning("⚠️ Revenue data not found. Please ensure 360-View Dashboard data is synced.")
        
        if not a_class_alerts.empty:
            st.markdown("#### 🔥 A-CLASS CRITICAL TRIAGE")
            st.error(f"**{len(a_class_alerts)} Alerts detected on Top 80% Revenue Drivers.** Immediate attention required.")
            
            def style_a_class(val):
                if "🔴" in str(val): return "color: #e74c3c; font-weight: bold;"
                if "⚠️" in str(val): return "color: #f39c12; font-weight: bold;"
                if "🟢" in str(val): return "color: #059669; font-weight: bold;"
                return ""

            st.dataframe(
                a_class_alerts.style.map(style_a_class, subset=['Alert']),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Rival Title": st.column_config.TextColumn("Rival Title", width="large")
                }
            )
            st.markdown("---")

        
        # ── Dynamic CEO Brief ──────────────────────────────────────────────
        active_skus = len(df_merged) if df_merged is not None else 0
        direct_rivals = len(df_comp[df_comp['priority'] == 'Direct Competitor'])
        hp_rivals = len(df_comp[df_comp['priority'] == 'High Priority'])
        total_bot_alerts = alert_count + sparrow_count

        # Identify critical SPARROW flags
        stockout_count = len(df_sparrow_alerts[df_sparrow_alerts['Alert'].str.contains("STOCKOUT", na=False)]) if sparrow_count > 0 else 0
        shipment_count = len(df_sparrow_alerts[df_sparrow_alerts['Alert'].str.contains("SHIPMENT", na=False)]) if sparrow_count > 0 else 0

        brief_lines = [f"Monitoring **{active_skus} active SKUs** across **{direct_rivals} direct** and **{hp_rivals} high-priority** competitors."]

        if alert_count > 0:
            brief_lines.append(f"🚀 AMRAAM: **{alert_count} market alerts** active — rival pricing pressure detected.")
        else:
            brief_lines.append("🚀 AMRAAM: Market is **stable**. No critical rival threats.")

        if stockout_count > 0:
            brief_lines.append(f"🐦 SPARROW: **{stockout_count} stockout imminent** — restock orders required immediately.")
        elif shipment_count > 0:
            brief_lines.append(f"🐦 SPARROW: **{shipment_count} SKU(s)** approaching lead-time threshold — initiate FBA shipments.")
        elif sparrow_count > 0:
            brief_lines.append(f"🐦 SPARROW: **{sparrow_count} inventory alerts** flagged for review.")
        else:
            brief_lines.append("🐦 SPARROW: Inventory posture **nominal**.")

        brief_lines.append("🛡️ TRIDENT: Awaiting PPC data integration.")

        st.info("  \n".join(brief_lines))

        # ── KPI Strip ─────────────────────────────────────────────────────
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("ACTIVE SKUs", str(active_skus))
        c2.metric("AMRAAM ALERTS", str(alert_count), delta="ACTIVE" if alert_count > 0 else "STABLE")
        c3.metric("SPARROW ALERTS", str(sparrow_count), delta="ACTION NEEDED" if stockout_count > 0 else ("WATCH" if sparrow_count > 0 else "STABLE"))
        c4.metric("TOTAL BOT SIGNALS", str(total_bot_alerts), delta="REVIEW" if total_bot_alerts > 0 else "CLEAR")

    st.markdown("---")

    # --- MAIN VIEW: BATTLE MAP & BOT METADATA ---
    col_battle, col_bots = st.columns([2, 1])

    with col_battle:
        st.subheader("🗺️ LIVE BATTLE MAP (SKU STATUS)")

        if df_merged is not None:
            # Build SPARROW signal index per SKU
            sparrow_signal = {}
            if sparrow_count > 0:
                for _, sr in df_sparrow_alerts.iterrows():
                    s = sr['SKU']
                    existing = sparrow_signal.get(s, "")
                    alert_str = sr['Alert']
                    # Keep highest priority only
                    priority_order = ["🚨", "📦", "💤", "📉", "🐌"]
                    for p in priority_order:
                        if p in alert_str:
                            if p < existing[:2] if existing else True:
                                sparrow_signal[s] = alert_str
                            break

            # Build AMRAAM signal index per SKU
            amraam_signal = {}
            if alert_count > 0:
                for _, ar in df_amraam_alerts.iterrows():
                    s = ar['Our SKU']
                    if s not in amraam_signal:
                        amraam_signal[s] = ar['Alert']

            battle_df = df_merged[['SKU', 'Total FBA', 'Recommendation']].copy()
            battle_df['Total FBA'] = pd.to_numeric(
                battle_df['Total FBA'].astype(str).str.replace('—', '0'), errors='coerce'
            ).fillna(0).astype(int)

            def extract_status(rec):
                if "REORDER" in rec:    return "🚨 REORDER"
                if "EXCESS" in rec:     return "📉 EXCESS"
                if "INACTIVE" in rec:   return "💤 INACTIVE"
                if "DEAD STOCK" in rec: return "💀 DEAD STOCK"
                return "✅ ACTIVE"

            battle_df['Inv Status']    = battle_df['Recommendation'].apply(extract_status)
            battle_df['SPARROW']       = battle_df['SKU'].map(sparrow_signal).fillna("—")
            battle_df['AMRAAM']        = battle_df['SKU'].map(amraam_signal).fillna("—")
            battle_df = battle_df.sort_values(by='Total FBA', ascending=True)

            def style_inv(val):
                if "REORDER"    in val: return "background-color:rgba(239,68,68,0.2);color:#ef4444;font-weight:bold;"
                if "EXCESS"     in val: return "background-color:rgba(245,158,11,0.2);color:#d97706;font-weight:bold;"
                if "DEAD"       in val: return "background-color:rgba(100,116,139,0.2);color:#64748b;font-weight:bold;"
                if "INACTIVE"   in val: return "background-color:rgba(100,116,139,0.15);color:#94a3b8;"
                if "ACTIVE"     in val: return "background-color:rgba(5,150,105,0.15);color:#059669;font-weight:bold;"
                return ""

            def style_sparrow_col(val):
                v = str(val)
                if "🚨" in v: return "color:#e74c3c;font-weight:bold;"
                if "📦" in v: return "color:#f39c12;font-weight:bold;"
                if "💤" in v: return "color:#64748b;"
                if "📉" in v: return "color:#d97706;"
                if "🐌" in v: return "color:#7c3aed;"
                return "color:#94a3b8;"

            def style_amraam_col(val):
                v = str(val)
                if "🔴" in v: return "color:#e74c3c;font-weight:bold;"
                if "⚠️" in v: return "color:#f39c12;font-weight:bold;"
                if "🟢" in v: return "color:#059669;"
                return "color:#94a3b8;"

            st.dataframe(
                battle_df[['SKU', 'Total FBA', 'Inv Status', 'SPARROW', 'AMRAAM']]
                    .style
                    .map(style_inv,         subset=['Inv Status'])
                    .map(style_sparrow_col, subset=['SPARROW'])
                    .map(style_amraam_col,  subset=['AMRAAM']),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "SKU":        st.column_config.TextColumn("SKU",        width="small"),
                    "Total FBA":  st.column_config.NumberColumn("FBA Stock", format="%d"),
                    "Inv Status": st.column_config.TextColumn("Inv Status", width="medium"),
                    "SPARROW":    st.column_config.TextColumn("🐦 SPARROW", width="medium"),
                    "AMRAAM":     st.column_config.TextColumn("🚀 AMRAAM",  width="medium"),
                }
            )
        else:
            st.warning("No live data loaded. Run a sync in the 360-View Dashboard.")

    with col_bots:
        st.subheader("🛡️ DEPARTMENT HEADS")
        
        # Simple Status Blocks instead of Expanders
        st.markdown(f"""
        <div style='padding: 15px; border-radius: 8px; border: 1px solid rgba(15, 23, 42, 0.1); margin-bottom: 10px;'>
            <h4 style='margin:0; color:#1e293b;'>🚀 AMRAAM</h4>
            <div style='font-size: 0.9rem; color: #475569; margin-top: 5px;'>Market Intelligence</div>
            <div style='font-size: 0.8rem; color: #64748b; margin-top: 10px;'>Last Engaged: <b>{amraam_engaged}</b></div>
            <div style='margin-top: 5px; color: {"#059669" if alert_count == 0 else "#e74c3c"}; font-weight: bold;'>{"✅ STABLE" if alert_count == 0 else f"⚠️ {alert_count} ALERTS"}</div>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown(f"""
        <div style='padding: 15px; border-radius: 8px; border: 1px solid rgba(15, 23, 42, 0.1); margin-bottom: 10px;'>
            <h4 style='margin:0; color:#1e293b;'>🛡️ TRIDENT</h4>
            <div style='font-size: 0.9rem; color: #475569; margin-top: 5px;'>Ads Optimization</div>
            <div style='font-size: 0.8rem; color: #64748b; margin-top: 10px;'>Last Engaged: <b>{trident_engaged}</b></div>
            <div style='margin-top: 5px; color: #64748b;'>AWAITING DATA</div>
        </div>
        """, unsafe_allow_html=True)
        
        st.markdown(f"""
        <div style='padding: 15px; border-radius: 8px; border: 1px solid rgba(15, 23, 42, 0.1); margin-bottom: 10px;'>
            <h4 style='margin:0; color:#1e293b;'>🐦 SPARROW</h4>
            <div style='font-size: 0.9rem; color: #475569; margin-top: 5px;'>Inventory Logistics</div>
            <div style='font-size: 0.8rem; color: #64748b; margin-top: 10px;'>Last Engaged: <b>{sparrow_engaged}</b></div>
            <div style='margin-top: 5px; color: {"#059669" if sparrow_count == 0 else "#e74c3c"}; font-weight: bold;'>{"✅ STABLE" if sparrow_count == 0 else f"⚠️ {sparrow_count} ALERTS"}</div>
        </div>
        """, unsafe_allow_html=True)

    # --- AMRAAM COMMAND GRID ---
    st.markdown("---")
    st.subheader("🔔 AMRAAM COMMAND GRID")
    
    # Filter capability
    c_filt, _ = st.columns([1, 2])
    sku_filter = c_filt.text_input("🔍 Filter Alerts by Our SKU (e.g., HT08-0293)", "")
    
    if alert_count > 0:
        display_alerts = df_amraam_alerts.copy()
        if sku_filter:
            display_alerts = display_alerts[display_alerts['Our SKU'].str.contains(sku_filter, case=False, na=False)]
            
        if display_alerts.empty:
            st.info(f"No active alerts for SKU matching '{sku_filter}'.")
        else:
            def style_alerts(val):
                if "🔴" in str(val): return "color: #e74c3c; font-weight: bold;"
                if "⚠️" in str(val): return "color: #f39c12; font-weight: bold;"
                if "🟢" in str(val): return "color: #059669; font-weight: bold;"
                return ""
                
            def style_gap(val):
                if str(val).startswith("-"): return "color: #e74c3c; font-weight: bold;"
                if str(val).startswith("+"): return "color: #059669; font-weight: bold;"
                return ""

            st.dataframe(
                display_alerts.style.map(style_alerts, subset=['Alert']).map(style_gap, subset=['Price Gap']),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Rival Title": st.column_config.TextColumn("Rival Title", width="large"),
                    "Our Current Price": st.column_config.TextColumn("Our Current Price", width="small"),
                    "Rival Status / Price": st.column_config.TextColumn("Rival Status / Price", width="small"),
                    "Price Gap": st.column_config.TextColumn("Price Gap", width="small"),
                }
            )
    else:
        st.success("✅ No critical market threats detected. AMRAAM is on standby.")

    # --- SPARROW COMMAND GRID ---
    st.markdown("---")
    st.subheader("🐦 SPARROW COMMAND GRID")

    c_sp_filt, _ = st.columns([1, 2])
    sp_sku_filter = c_sp_filt.text_input("🔍 Filter SPARROW Alerts by SKU", "", key="sparrow_filter")

    if sparrow_count > 0:
        display_sparrow = df_sparrow_alerts.copy()
        if sp_sku_filter:
            display_sparrow = display_sparrow[display_sparrow['SKU'].str.contains(sp_sku_filter, case=False, na=False)]

        if display_sparrow.empty:
            st.info(f"No SPARROW alerts for SKU matching '{sp_sku_filter}'.")
        else:
            def style_sparrow(val):
                v = str(val)
                if "🚨" in v: return "color: #e74c3c; font-weight: bold;"
                if "📦" in v: return "color: #f39c12; font-weight: bold;"
                if "💤" in v: return "color: #64748b; font-weight: bold;"
                if "📉" in v: return "color: #d97706; font-weight: bold;"
                if "🐌" in v: return "color: #7c3aed; font-weight: bold;"
                return ""

            st.dataframe(
                display_sparrow.style.map(style_sparrow, subset=['Alert']),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "SKU": st.column_config.TextColumn("SKU", width="small"),
                    "Alert": st.column_config.TextColumn("Alert", width="medium"),
                    "Days Supply": st.column_config.TextColumn("Days Supply", width="small"),
                    "Action": st.column_config.TextColumn("Recommended Action", width="large"),
                }
            )
    else:
        st.success("✅ No inventory threats detected. SPARROW is on standby.")

    st.markdown("---")
    st.caption(f"Last Global Sync: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} UTC | SideWinder CEO Interface v3.1")
