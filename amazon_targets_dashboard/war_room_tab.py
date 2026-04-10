import streamlit as st
import pandas as pd
import datetime
import sqlite3
import os
import plotly.express as px
import plotly.graph_objects as go
import numpy as np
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

    # ── Calculate Global CEO HUD Metrics ──────────────────────────────────
    if df_merged is not None and not df_merged.empty:
        # Clean columns if needed, though they should be clean from app.py
        total_sales = pd.to_numeric(df_merged['30 Day Sales'].astype(str).str.replace('—', '0').str.replace('$', '').str.replace(',', ''), errors='coerce').fillna(0).sum()
        total_ppc_sales = pd.to_numeric(df_merged.get('PPC SALES', pd.Series(dtype=float)).astype(str).str.replace('—', '0').str.replace('$', '').str.replace(',', ''), errors='coerce').fillna(0).sum()
        total_organic_sales = total_sales - total_ppc_sales
        
        total_units_sold_30d = pd.to_numeric(df_merged.get('Units Sold 30 Days', pd.Series(dtype=float)).astype(str).str.replace('—', '0').str.replace(',', ''), errors='coerce').fillna(0).sum()
        total_estimated_volume = pd.to_numeric(df_merged.get('Monthly Unit Volume', pd.Series(dtype=float)), errors='coerce').fillna(0).sum()
        
        retail_price = pd.to_numeric(df_merged.get('Retail Price', pd.Series(dtype=float)).astype(str).str.replace('—', '0').str.replace('$', '').str.replace(',', ''), errors='coerce').fillna(0)
        monthly_vol = pd.to_numeric(df_merged.get('Monthly Unit Volume', pd.Series(dtype=float)), errors='coerce').fillna(0)
        estimated_sales_next_30d = (monthly_vol * retail_price).sum()
    else:
        total_sales = total_organic_sales = total_units_sold_30d = total_estimated_volume = estimated_sales_next_30d = 0

    st.markdown("### 👔 CEO STRATEGIC BRIEF")
    hud1, hud2, hud3, hud4, hud5 = st.columns(5)
    hud1.metric("Last 30-Day Sales", f"${total_sales:,.0f}")
    hud2.metric("Est. Next 30-Day Sales", f"${estimated_sales_next_30d:,.0f}")
    hud3.metric("Organic Sales (30D)", f"${total_organic_sales:,.0f}")
    hud4.metric("Units Sold (30D)", f"{total_units_sold_30d:,.0f}")
    hud5.metric("Est. Next 30D Units", f"{total_estimated_volume:,.0f}")
    
    st.markdown("---")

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

    # ── Phase 2: Growth & Threat Data Engine ───────────────────────────────
    if df_merged is not None and not df_merged.empty:
        # Calculate Unified Threat Score per SKU
        threat_counts = {}
        
        if alert_count > 0:
            for sku in df_amraam_alerts['Our SKU']:
                threat_counts[sku] = threat_counts.get(sku, 0) + 1
                
        if sparrow_count > 0:
            for sku in df_sparrow_alerts['SKU']:
                threat_counts[sku] = threat_counts.get(sku, 0) + 1
                
        df_merged['Threat Score'] = df_merged['SKU'].map(threat_counts).fillna(0).astype(int)
        
        # Calculate Velocity Momentum
        # Clean sales unit columns
        u7 = pd.to_numeric(df_merged.get('Units Sold 7 Days', pd.Series(dtype=float)).astype(str).str.replace('—', '0').str.replace(',', ''), errors='coerce').fillna(0)
        u30 = pd.to_numeric(df_merged.get('Units Sold 30 Days', pd.Series(dtype=float)).astype(str).str.replace('—', '0').str.replace(',', ''), errors='coerce').fillna(0)
        
        daily_7 = u7 / 7.0
        daily_30 = u30 / 30.0
        
        # Momentum = 7-Day Pace / 30-Day Pace
        # Handle div by zero gracefully
        def calc_momentum(d7, d30):
            if d30 == 0:
                return 1.0 if d7 == 0 else 2.0  # Cap extreme growth if no 30d baseline
            return round(d7 / d30, 2)
            
        df_merged['Velocity Momentum'] = [calc_momentum(d7, d30) for d7, d30 in zip(daily_7, daily_30)]
    # ───────────────────────────────────────────────────────────────────────

    # --- A-CLASS TRIAGE HIGHLIGHT ---
    with st.container():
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

        
    st.markdown("---")

    # --- MAIN VIEW: BATTLE MAP & BOT METADATA ---
    col_battle, col_bots = st.columns([2, 1])

    with col_battle:
        st.subheader("🗺️ LIVE BATTLE MAP (SKU STATUS)")

        if df_merged is not None:
            # ── Prepare Battle Map DataFrame ───────────────────────────────
            bm = df_merged.copy()
            for col in ['Total FBA', 'Monthly Unit Volume', '30 Day Sales', 'Retail Price', 'Target (3mo)']:
                if col in bm.columns:
                    bm[col] = pd.to_numeric(bm[col].astype(str).str.replace('—','0').str.replace('$','').str.replace(',',''), errors='coerce').fillna(0)

            bm['Daily Vel'] = bm['Monthly Unit Volume'] / 31.0
            bm['Days Supply'] = bm.apply(lambda r: round(r['Total FBA']/r['Daily Vel'], 1) if r['Daily Vel'] > 0 else (999.0 if r['Total FBA'] > 0 else 0.0), axis=1)
            bm['Days Supply'] = pd.to_numeric(bm['Days Supply'], errors='coerce').fillna(0.0)
            bm['Days Supply Capped'] = bm['Days Supply'].clip(upper=180)  # Cap for chart readability
            bm['Revenue 30D'] = pd.to_numeric(bm['30 Day Sales'], errors='coerce').fillna(0)
            bm['Momentum']    = bm['Velocity Momentum']
            bm['Threats']     = bm['Threat Score'].astype(int)
            bm['Group']       = pd.to_numeric(bm.get('Projection Grouping', pd.Series(dtype=float)), errors='coerce').fillna(0).astype(int)
            bm['Group Label'] = bm['Group'].apply(lambda g: f"Group {g}" if g > 0 else "Ungrouped")

            # ABC Class for heat map
            sales_sorted = bm[['SKU', 'Revenue 30D']].sort_values('Revenue 30D', ascending=False).copy()
            total_rev = sales_sorted['Revenue 30D'].sum()
            if total_rev > 0:
                sales_sorted['cum_pct'] = sales_sorted['Revenue 30D'].cumsum() / total_rev
                sales_sorted['ABC'] = sales_sorted['cum_pct'].apply(lambda p: 'A' if p <= 0.70 else ('B' if p <= 0.90 else 'C'))
            else:
                sales_sorted['ABC'] = 'C'
            bm = bm.merge(sales_sorted[['SKU', 'ABC']], on='SKU', how='left')

            # Hover label
            bm['Label'] = bm.apply(lambda r: (
                f"<b>{r['SKU']}</b><br>"
                f"Revenue: ${r['Revenue 30D']:,.0f}<br>"
                f"Days Supply: {r['Days Supply']:.0f}d<br>"
                f"Momentum: {r['Momentum']:.2f}x<br>"
                f"Threats: {r['Threats']}<br>"
                f"ABC: {r['ABC']}"
            ), axis=1)

            # Momentum zone classification
            def zone_label(row):
                hi_mom = row['Momentum'] >= 1.0
                hi_dos = row['Days Supply Capped'] >= 45
                if hi_mom and not hi_dos:  return "🔥 Scale (High Growth, Low Stock)"
                if hi_mom and hi_dos:      return "🚀 Surge (High Growth, High Stock)"
                if not hi_mom and hi_dos:  return "🐌 Liquidate (Low Growth, High Stock)"
                return "⚠️ Watch (Low Growth, Low Stock)"

            bm['Zone'] = bm.apply(zone_label, axis=1)

            zone_colors = {
                "🔥 Scale (High Growth, Low Stock)":   "#f97316",
                "🚀 Surge (High Growth, High Stock)":  "#10b981",
                "🐌 Liquidate (Low Growth, High Stock)":"#7c3aed",
                "⚠️ Watch (Low Growth, Low Stock)":    "#e74c3c",
            }

            tab_quad, tab_heat = st.tabs(["🎯 Strategic Quadrants", "🌡️ Category Heat Map"])

            # ── TAB 1: STRATEGIC QUADRANTS ──────────────────────────────
            with tab_quad:
                st.caption("Bubble size = 30-Day Revenue  |  X = Days of Supply  |  Y = Velocity Momentum  |  Color = Strategic Zone")

                bubble_df = bm[bm['Revenue 30D'] > 0].copy()
                bubble_df['Bubble Size'] = np.sqrt(bubble_df['Revenue 30D']).clip(lower=8)

                fig_quad = px.scatter(
                    bubble_df,
                    x='Days Supply Capped',
                    y='Momentum',
                    size='Bubble Size',
                    color='Zone',
                    color_discrete_map=zone_colors,
                    hover_name='SKU',
                    custom_data=['Label'],
                    title="Strategic Quadrant Map",
                    labels={'Days Supply Capped': 'Days of Supply', 'Momentum': 'Velocity Momentum (7D/30D)'},
                    size_max=45,
                    height=550,
                )

                fig_quad.update_traces(
                    hovertemplate="%{customdata[0]}<extra></extra>",
                    marker=dict(opacity=0.82, line=dict(width=1, color='rgba(0,0,0,0.2)'))
                )

                # Crosshair reference lines
                fig_quad.add_vline(x=45,  line_dash="dash", line_color="rgba(100,116,139,0.5)",
                                   annotation_text="45d Threshold", annotation_position="top right")
                fig_quad.add_hline(y=1.0, line_dash="dash", line_color="rgba(100,116,139,0.5)",
                                   annotation_text="Stable Momentum", annotation_position="top left")

                # Zone annotations
                fig_quad.add_annotation(x=15,  y=1.7,  text="🔥 Scale Now",    showarrow=False, font=dict(size=11, color="#f97316"), opacity=0.7)
                fig_quad.add_annotation(x=120, y=1.7,  text="🚀 Surge Zone",   showarrow=False, font=dict(size=11, color="#10b981"), opacity=0.7)
                fig_quad.add_annotation(x=120, y=0.3,  text="🐌 Liquidate",    showarrow=False, font=dict(size=11, color="#7c3aed"), opacity=0.7)
                fig_quad.add_annotation(x=15,  y=0.3,  text="⚠️ Watch",        showarrow=False, font=dict(size=11, color="#e74c3c"), opacity=0.7)

                fig_quad.update_layout(
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor='rgba(15,23,42,0.03)',
                    legend=dict(orientation="h", yanchor="bottom", y=-0.25, xanchor="center", x=0.5),
                    margin=dict(t=50, b=80, l=60, r=40),
                    font=dict(family="Inter, sans-serif"),
                )
                st.plotly_chart(fig_quad, use_container_width=True)

            # ── TAB 2: CATEGORY HEAT MAP ─────────────────────────────────
            with tab_heat:
                st.caption("Cell value = Est. Next 30-Day Revenue  |  Cell color = Unified Threat Score (Green=0, Yellow=1-2, Red=3+)")

                # Aggregate by Group x ABC
                heat_df = bm.groupby(['Group Label', 'ABC']).agg(
                    Est_Rev=('Revenue 30D', 'sum'),
                    Threats=('Threats', 'sum'),
                    SKU_Count=('SKU', 'count')
                ).reset_index()

                # Pivot for heatmap matrix
                heat_pivot_rev     = heat_df.pivot(index='Group Label', columns='ABC', values='Est_Rev').fillna(0)
                heat_pivot_threats = heat_df.pivot(index='Group Label', columns='ABC', values='Threats').fillna(0)
                heat_pivot_count   = heat_df.pivot(index='Group Label', columns='ABC', values='SKU_Count').fillna(0)

                # Ensure ABC columns are in correct order
                for p in [heat_pivot_rev, heat_pivot_threats, heat_pivot_count]:
                    for col in ['A', 'B', 'C']:
                        if col not in p.columns:
                            p[col] = 0
                    p.sort_index(axis=1, inplace=True)

                # Sort rows by total revenue descending
                row_order = heat_pivot_rev.sum(axis=1).sort_values(ascending=False).index.tolist()
                heat_pivot_rev     = heat_pivot_rev.loc[row_order]
                heat_pivot_threats = heat_pivot_threats.loc[row_order]
                heat_pivot_count   = heat_pivot_count.loc[row_order]

                # Build text labels: revenue + threat count
                text_matrix = []
                for idx in heat_pivot_rev.index:
                    row_text = []
                    for col in ['A', 'B', 'C']:
                        rev = heat_pivot_rev.loc[idx, col]
                        threats = int(heat_pivot_threats.loc[idx, col])
                        count = int(heat_pivot_count.loc[idx, col])
                        rev_str = f"${rev/1000:.1f}k" if rev >= 1000 else f"${rev:.0f}"
                        threat_str = f"🔴{threats}" if threats >= 3 else (f"⚠️{threats}" if threats > 0 else "✅")
                        row_text.append(f"{rev_str}<br>{threat_str}<br>({count} SKUs)")
                    text_matrix.append(row_text)

                fig_heat = go.Figure(data=go.Heatmap(
                    z=heat_pivot_threats.values,
                    x=['A-Class', 'B-Class', 'C-Class'],
                    y=heat_pivot_rev.index.tolist(),
                    text=text_matrix,
                    texttemplate="%{text}",
                    textfont=dict(size=11),
                    colorscale=[
                        [0.0,  "#d1fae5"],   # 0 threats — clean green
                        [0.15, "#fef3c7"],   # 1-2 threats — amber
                        [0.4,  "#fde68a"],
                        [0.7,  "#fca5a5"],   # 3+ threats — red
                        [1.0,  "#991b1b"],
                    ],
                    showscale=False,
                    hovertemplate="<b>%{y} × %{x}</b><br>Threats: %{z}<extra></extra>",
                ))

                fig_heat.update_layout(
                    title="Portfolio Heat Map: Category × ABC Class",
                    height=max(400, len(row_order) * 52),
                    paper_bgcolor='rgba(0,0,0,0)',
                    plot_bgcolor='rgba(0,0,0,0)',
                    margin=dict(t=50, b=40, l=120, r=40),
                    font=dict(family="Inter, sans-serif"),
                    xaxis=dict(side='top'),
                )
                st.plotly_chart(fig_heat, use_container_width=True)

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
