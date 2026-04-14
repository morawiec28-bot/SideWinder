import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import io
import sqlite3
import os

DB_PATH = "data/overrides.db"

MONTH_ORDER = ["January", "February", "March", "April", "May", "June",
               "July", "August", "September", "October", "November", "December"]

TREND_LINE_ITEMS = [
    # Revenue
    "Order Sales FBA",
    "Order Sales FBM",
    "Refunds FBA",
    "Refunds FBM",
    "FBA Inventory Reimbursement - Customer Return",
    "FBA Inventory Reimbursement - Damaged:Warehouse",
    "FBA Inventory Reimbursement - Lost:Warehouse",
    "FBA Inventory Reimbursement - Fee Correction",
    "General Adjustments",
    "FBA Liquidation Proceeds",
    "Shipping Credits",
    "Promotional Rebates",
    "SAFE-T Reimbursement",
    # Fees
    "FBA Selling Fees",
    "Seller Fulfilled Selling Fees",
    "Selling Fee Refunds",
    "FBA Transaction Fee",
    "FBA Transaction Fee Refunds",
    "Other Transaction Fees",
    "FBA Inventory Storage Fee",
    "FBA Long-Term Storage Fee",
    "FBA Amazon-Partnered Carrier Shipment Fee",
    "FBA Removal Order: Return Fee",
    "FBA Removal Order: Disposal Fee",
    "Cost of Advertising",
    "Service Fees",
    "Adjustments",
    "Liquidation Fees",
    # Tax
    "Product, Shipping and gift wrap taxes collected",
    "Product, Shipping and gift wrap taxes refunded",
    "Amazon Obligated Tax Withheld",
    # Calculated
    "_Total Sales",
    "_Gross Income",
    "_Total Cost",
    "_Amazon EBIT",
    "_Amazon Net Income",
    "_Operating Margin %",
    "_Amazon Take Rate %",
]

def init_monthly_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS monthly_financials (
            month_year TEXT,
            line_item  TEXT,
            value      REAL,
            PRIMARY KEY (month_year, line_item)
        )
    """)
    conn.commit()
    conn.close()

def save_month_to_db(month_year: str, fin: dict, calc: dict):
    conn = sqlite3.connect(DB_PATH)
    all_data = {**fin, **calc}
    for k, v in all_data.items():
        if isinstance(v, (int, float)):
            conn.execute(
                "INSERT OR REPLACE INTO monthly_financials (month_year, line_item, value) VALUES (?, ?, ?)",
                (month_year, k, float(v))
            )
    conn.commit()
    conn.close()

def load_all_months() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query("SELECT * FROM monthly_financials", conn)
    except Exception:
        df = pd.DataFrame(columns=["month_year", "line_item", "value"])
    conn.close()
    return df

def delete_month(month_year: str):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("DELETE FROM monthly_financials WHERE month_year = ?", (month_year,))
    conn.commit()
    conn.close()

def process_transaction_csv(file):
    try:
        # Load the CSV, detect header line
        # Amazon transaction reports usually have a header row starting with date/time
        # In modern reports, this is row 8 (skip 7) or row 9 (skip 8) or row 10 (skip 9)
        content = file.getvalue().decode('utf-8')
        lines = content.split('\n')
        header_idx = 0
        for i, line in enumerate(lines[:30]):
            lower_line = line.lower()
            if ('date/time' in lower_line) and ('settlement id' in lower_line):
                header_idx = i
                break
                
        # Reconstruct the file object to start reading from the correct line
        file.seek(0)
        df = pd.read_csv(file, skiprows=header_idx)
        df.columns = [c.strip().lower() for c in df.columns]
        df['description'] = df['description'].fillna('').astype(str)
        
        # Ensure column 'type' exists
        if 'type' not in df.columns:
             # Fallback if quoting or delimiter issues occurred
             # This sometimes happens if the file has trailing commas or weird quotes
             df = pd.read_csv(file, skiprows=header_idx, quotechar='"', skipinitialspace=True)
             df.columns = [c.strip().lower() for c in df.columns]
             df['description'] = df['description'].fillna('').astype(str)

        num_cols = ['product sales', 'shipping credits', 'gift wrap credits', 'promotional rebates', 
                    'marketplace withheld tax', 'selling fees', 'fba fees', 'other transaction fees', 
                    'other', 'total', 'product sales tax', 'shipping credits tax']
        for col in num_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col].astype(str).str.replace(',', ''), errors='coerce').fillna(0)

        # Build Financial Dictionary
        fin = {}

        # ── REVENUE & CREDITS ──────────────────────────────────────────
        # Orders & Refunds
        fin['Order Sales FBA'] = df[(df['type'] == 'Order') & (df['fulfillment'] == 'Amazon')]['product sales'].sum()
        fin['Order Sales FBM'] = df[(df['type'] == 'Order') & (df['fulfillment'] == 'Seller')]['product sales'].sum()
        fin['Refunds FBA'] = df[(df['type'] == 'Refund') & (df['fulfillment'] == 'Amazon')]['product sales'].sum()
        fin['Refunds FBM'] = df[(df['type'] == 'Refund') & (df['fulfillment'] == 'Seller')]['product sales'].sum()

        # Adjustments (Inventory Credits)
        # Gap 1 Fix: User defines "Inventory Credit" as only the POSITIVE reimbursement rows.
        # Any negative reversal or general adjustments belong in expenses.
        adj = df[df['type'] == 'Adjustment']
        adj_pos = adj[adj['total'] > 0]
        
        fin['FBA Inventory Reimbursement - Customer Return'] = adj_pos[adj_pos['description'].str.contains('Customer Return', case=False)]['total'].sum()
        fin['FBA Inventory Reimbursement - Customer Service Issue'] = adj_pos[adj_pos['description'].str.contains('Customer Service', case=False)]['total'].sum()
        fin['FBA Inventory Reimbursement - Damaged:Warehouse'] = adj_pos[adj_pos['description'].str.contains('Damaged:Warehouse', case=False)]['total'].sum()
        fin['FBA Inventory Reimbursement - Lost:Warehouse'] = adj_pos[adj_pos['description'].str.contains('Lost:Warehouse', case=False)]['total'].sum()
        fin['FBA Inventory Reimbursement - Fee Correction'] = adj_pos[adj_pos['description'].str.contains('Fee Correction', case=False)]['total'].sum()
        
        captured_pos_adj = (fin['FBA Inventory Reimbursement - Customer Return'] + fin['FBA Inventory Reimbursement - Customer Service Issue'] + 
                            fin['FBA Inventory Reimbursement - Damaged:Warehouse'] + fin['FBA Inventory Reimbursement - Lost:Warehouse'] + 
                            fin['FBA Inventory Reimbursement - Fee Correction'])
        fin['General Adjustments'] = adj_pos['total'].sum() - captured_pos_adj

        # Liquidations
        liq_mask = df['description'].str.contains('Liquidat', case=False) | (df['type'] == 'Liquidations')
        liq = df[liq_mask]
        fin['FBA Liquidation Proceeds'] = liq['product sales'].sum()
        fin['FBA Liquidation Proceeds Adjustments'] = liq['promotional rebates'].sum()

        fin['Shipping Credits'] = df[df['type'] == 'Order']['shipping credits'].sum()
        fin['Shipping Credit Refunds'] = df[df['type'] == 'Refund']['shipping credits'].sum()
        fin['Gift Wrap Credits'] = df[df['type'] == 'Order'].get('gift wrap credits', pd.Series([0])).sum()
        fin['Gift Wrap Credit Refund'] = df[df['type'] == 'Refund'].get('gift wrap credits', pd.Series([0])).sum()
        fin['Promotional Rebates'] = df[df['type'] == 'Order']['promotional rebates'].sum()
        fin['Promotional Rebate Refunds'] = df[df['type'] == 'Refund']['promotional rebates'].sum()
        fin['A-to-Z Guarantee Claims'] = df[(df['type'] == 'Guarantee Claim')]['total'].sum()
        fin['Chargebacks'] = df[(df['type'] == 'Chargeback')]['total'].sum()
        fin['Amazon Shipping Reimbursement'] = 0.0 
        fin['SAFE-T Reimbursement'] = df[(df['type'] == 'SAFE-T reimbursement')]['total'].sum()

        # ── EXPENSES ──────────────────────────────────────────────────
        # Selling Fees & Admin Fees (Gap 2 + 3 Fix)
        # We mathematically split out the Admin Fee which is baked into the Refund Selling Fees column.
        raw_selling_fee_refunds = df[df['type'] == 'Refund']['selling fees'].sum()
        
        if raw_selling_fee_refunds < 0: 
            true_selling_fee_refunds = raw_selling_fee_refunds / 0.80
            refund_admin_fees = raw_selling_fee_refunds - true_selling_fee_refunds
        else:
            true_selling_fee_refunds = 0.0
            refund_admin_fees = 0.0

        fin['Seller Fulfilled Selling Fees'] = df[(df['type'] == 'Order') & (df['fulfillment'] == 'Seller')]['selling fees'].sum()
        fin['FBA Selling Fees'] = df[(df['type'] == 'Order') & (df['fulfillment'] == 'Amazon')]['selling fees'].sum()
        fin['Selling Fee Refunds'] = true_selling_fee_refunds
        
        # User Pivot mapping: The 20% mathematically extracted fee is mapped to "Service Fees"
        # The remaining Service fees are added to it
        serv_fees = df[df['type'] == 'Service Fee']
        inbound_placement = serv_fees[serv_fees['description'].str.contains('Inbound Placement', case=False)]['total'].sum()
        subscriptions = serv_fees[serv_fees['description'].str.contains('Subscription', case=False)]['total'].sum()
        fin['Service Fees'] = refund_admin_fees
        
        # FBA Fulfillment
        fin['FBA Transaction Fee'] = df[df['type'] == 'Order']['fba fees'].sum()
        # Add FBA Transaction Fees that are logged on their own row
        fin['FBA Transaction Fee'] += df[df['type'] == 'FBA Transaction fees']['total'].sum()
        # Fallback sum of all FBA fees across Orders to catch any stragglers
        fin['FBA Transaction Fee'] = df[(df['type'] == 'Order') | (df['type'] == 'FBA Transaction fees')]['fba fees'].sum() + df[df['type'] == 'FBA Transaction fees']['total'].sum()
        
        fin['FBA Transaction Fee Refunds'] = df[df['type'] == 'Refund']['fba fees'].sum()

        fin['Other Transaction Fees'] = df[df['type'] == 'Order']['other transaction fees'].sum()
        fin['Other Transaction Fee Refunds'] = df[df['type'] == 'Refund']['other transaction fees'].sum()

        fba_inv_fees = df[df['type'] == 'FBA Inventory Fee']
        fin['FBA Amazon-Partnered Carrier Shipment Fee'] = fba_inv_fees[fba_inv_fees['description'].str.contains('Partnered Carrier', case=False)]['total'].sum()
        fin['FBA Long-Term Storage Fee'] = fba_inv_fees[fba_inv_fees['description'].str.contains('Long-Term', case=False)]['total'].sum()
        fin['FBA Inventory Storage Fee'] = fba_inv_fees[fba_inv_fees['description'].str.contains('storage fee', case=False) & ~fba_inv_fees['description'].str.contains('long-term', case=False)]['total'].sum()
        fin['FBA Removal Order: Return Fee'] = fba_inv_fees[fba_inv_fees['description'].str.contains('Removal Order: Return', case=False)]['total'].sum()
        fin['FBA Removal Order: Disposal Fee'] = fba_inv_fees[fba_inv_fees['description'].str.contains('Removal Order: Disposal', case=False)]['total'].sum()

        ship_svcs = df[df['type'] == 'Shipping Services']
        fin['Shipping Label Purchased through Amazon'] = ship_svcs[ship_svcs['description'].str.contains('Purchased', case=False)]['total'].sum()
        fin['ReturnPostageBilling'] = ship_svcs[ship_svcs['description'].str.contains('Return', case=False)]['total'].sum()
        fin['Shipping Label Refunds'] = ship_svcs[ship_svcs['description'].str.contains('Refund', case=False)]['total'].sum()
        
        # User Pivot mapping: Carrier Shipping Label Adjustments captures FBA Inbound Placement and Subscriptions
        fin['Carrier Shipping Label Adjustments'] = ship_svcs[ship_svcs['description'].str.contains('Adjustment', case=False)]['total'].sum() + inbound_placement + subscriptions

        # Service Fees
        fin['Cost of Advertising'] = serv_fees[serv_fees['description'].str.contains('Cost of Advertising', case=False)]['total'].sum()
        
        # General Adjustments (Expense line)
        # Includes negative adjustments (reversals) and general adj not in credits
        adj_neg = adj[adj['total'] < 0]
        fin['Adjustments'] = 0.0 # Mapped directly into Refund Admin Fees to match user pivot
        fin['Refund Administration Fees'] = adj_neg['total'].sum()
        
        fin['Refund for Advertiser'] = df[df['type'] == 'Refund for Advertiser']['total'].sum()
        
        # Gap 4 Fix: Liquidation Fees are in the "other transaction fees" column of the Liquidations rows
        fin['Liquidation Fees'] = liq['other transaction fees'].sum()

        # ── TAXES ─────────────────────────────────────────────────────

        # Taxes
        fin['Product, Shipping and gift wrap taxes collected'] = df[df['type'] == 'Order']['product sales tax'].sum() + df[df['type'] == 'Order']['shipping credits tax'].sum() + df[df['type'] == 'Order'].get('giftwrap credits tax', pd.Series([0])).sum()
        fin['Product, Shipping and gift wrap taxes refunded'] = df[df['type'] == 'Refund']['product sales tax'].sum() + df[df['type'] == 'Refund']['shipping credits tax'].sum() + df[df['type'] == 'Refund'].get('giftwrap credits tax', pd.Series([0])).sum()
        fin['Amazon Obligated Tax Withheld'] = df['marketplace withheld tax'].sum()

        # Transfers
        transfers_df = df[df['type'] == 'Transfer']
        fin['Transfers List'] = transfers_df[['date/time', 'settlement id', 'total']].to_dict('records')

        return fin, None
    except Exception as e:
        return None, str(e)


def render_profit_tab():
    st.markdown("### 💰 SideWinder Profitability Ledger")
    st.caption("Upload your Date Range Transaction Report to generate a high-precision P&L.")

    init_monthly_db()

    tab_ledger, tab_trend = st.tabs(["📄 Ledger Importer", "📈 Monthly Trends"])

    # ═══════════════════════════════════════════════════════════════════
    # TAB 1: LEDGER IMPORTER
    # ═══════════════════════════════════════════════════════════════════
    with tab_ledger:

        # State initialization — session state persists across tab switches
        if "fin_data" not in st.session_state:
            st.session_state.fin_data = None

        # Upload row
        col_upload, col_month, col_action = st.columns([3, 1, 1])
        with col_upload:
            uploaded_file = st.file_uploader("Drop Date Range Transaction Report (CSV)", type=['csv'])
        with col_month:
            year_opts = [str(y) for y in range(2023, 2028)]
            sel_month = st.selectbox("Month", MONTH_ORDER, index=MONTH_ORDER.index("April"))
            sel_year  = st.selectbox("Year",  year_opts,  index=year_opts.index("2026"))
            month_year_key = f"{sel_month} {sel_year}"
        with col_action:
            st.write("")
            st.write("")
            parse_btn = st.button("🔄 Generate Ledger", use_container_width=True, type="primary")
            save_btn  = st.button("💾 Save to Database", use_container_width=True)

        if parse_btn:
            if uploaded_file is not None:
                with st.spinner("Processing transaction ledger..."):
                    fin_data, err = process_transaction_csv(uploaded_file)
                    if err:
                        st.error(f"Error parsing file: {err}")
                    else:
                        st.session_state.fin_data = fin_data
                        st.session_state.fin_month_key = month_year_key
                        st.success(f"Ledger generated for **{month_year_key}**.")
            else:
                st.warning("Please upload a CSV file first.")

        st.markdown("<br>", unsafe_allow_html=True)

    if st.session_state.fin_data:
        fin = st.session_state.fin_data
        current_key = st.session_state.get("fin_month_key", "Unknown Month")

        # Calculate Subtotals
        refunds_total = fin['Refunds FBA'] + fin['Refunds FBM']
        fba_inv_credit_total = (fin['FBA Inventory Reimbursement - Customer Return'] + 
                                fin['FBA Inventory Reimbursement - Customer Service Issue'] + 
                                fin['FBA Inventory Reimbursement - Damaged:Warehouse'] + 
                                fin['FBA Inventory Reimbursement - Lost:Warehouse'] + 
                                fin['FBA Inventory Reimbursement - Fee Correction'] +
                                fin['General Adjustments'])
        
        gross_income = (fin['Order Sales FBA'] + fin['Order Sales FBM'] + refunds_total + fba_inv_credit_total +
                        fin['FBA Liquidation Proceeds'] + fin['FBA Liquidation Proceeds Adjustments'] + 
                        fin['Shipping Credits'] + fin['Shipping Credit Refunds'] + 
                        fin['Gift Wrap Credits'] + fin['Gift Wrap Credit Refund'] + 
                        fin['Promotional Rebates'] + fin['Promotional Rebate Refunds'] + 
                        fin['A-to-Z Guarantee Claims'] + fin['Chargebacks'] + 
                        fin['Amazon Shipping Reimbursement'] + fin['SAFE-T Reimbursement'])

        selling_fees_total = fin['Seller Fulfilled Selling Fees'] + fin['FBA Selling Fees'] + fin['Selling Fee Refunds']
        fba_trans_fees_total = fin['FBA Transaction Fee'] + fin['FBA Transaction Fee Refunds']
        other_trans_fees_total = fin['Other Transaction Fees'] + fin['Other Transaction Fee Refunds']
        fba_inbound_total = (fin['FBA Amazon-Partnered Carrier Shipment Fee'] + fin['FBA Inventory Storage Fee'] + 
                             fin['FBA Long-Term Storage Fee'] + fin['FBA Removal Order: Return Fee'] + 
                             fin['FBA Removal Order: Disposal Fee'])
        shipping_labels_total = (fin['Shipping Label Purchased through Amazon'] + fin['ReturnPostageBilling'] + 
                                 fin['Shipping Label Refunds'] + fin['Carrier Shipping Label Adjustments'])

        total_cost = (selling_fees_total + fba_trans_fees_total + other_trans_fees_total + fba_inbound_total + 
                      shipping_labels_total + fin['Service Fees'] + fin['Refund Administration Fees'] + 
                      fin['Adjustments'] + fin['Cost of Advertising'] + fin['Refund for Advertiser'] + 
                      fin['Liquidation Fees'])

        ebit = gross_income + total_cost
        total_sales = fin['Order Sales FBA'] + fin['Order Sales FBM']
        
        total_tax = (fin['Product, Shipping and gift wrap taxes collected'] + 
                     fin['Product, Shipping and gift wrap taxes refunded'] + 
                     fin['Amazon Obligated Tax Withheld'])
                     
        net_income = ebit + total_tax
        op_margin  = (net_income / gross_income * 100) if gross_income > 0 else 0
        take_rate  = (abs(total_cost) / gross_income * 100) if gross_income > 0 else 0

        # ── Save-to-DB handler ────────────────────────────────────────────
        calc_summary = {
            "_Total Sales":         total_sales,
            "_Gross Income":        gross_income,
            "_Total Cost":          total_cost,
            "_Amazon EBIT":         ebit,
            "_Amazon Net Income":   net_income,
            "_Operating Margin %":  op_margin,
            "_Amazon Take Rate %":  take_rate,
        }

        if save_btn:
            save_month_to_db(current_key, fin, calc_summary)
            st.success(f"✅ **{current_key}** saved to the Monthly Trend database!")

        # Show badge for current loaded month
        st.info(f"📄 Viewing Ledger: **{current_key}**")

        # High-level KPIs
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Gross Income", f"${gross_income:,.2f}")
        k2.metric("Total Amazon Cost", f"${total_cost:,.2f}", f"{(total_cost/gross_income*100) if gross_income>0 else 0:.1f}%")
        k3.metric("Amazon EBIT (Profit)", f"${ebit:,.2f}")
        k4.metric("Operating Margin", f"{op_margin:.1f}%")

        st.markdown("---")

        # --- TOP CHARTS ROW (4 COLUMNS) ---
        c1, c2, c3, c4 = st.columns(4)
        
        css = """
        <style>
        [data-testid="stVerticalBlock"] > [style*="flex-direction: column;"] > [data-testid="stVerticalBlock"] {
            border: 2px solid #10b981; 
            border-radius: 8px; 
            padding: 15px; 
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
            background-color: white;
        }
        .main [data-testid="block-container"] > [data-testid="stVerticalBlock"] {
            border: none !important;
            box-shadow: none !important;
            padding: 0 !important;
            background-color: transparent !important;
        }
        </style>
        """
        st.markdown(css, unsafe_allow_html=True)
        
        with c1:
            st.markdown("<h6 style='text-align: center; color: #475569; margin-bottom: 0px;'>Value Allocation</h6>", unsafe_allow_html=True)
            labels = ['Amazon EBIT (Profit)', 'Selling Fees', 'FBA Fulfillment', 'Advertising', 'Taxes', 'Other Costs']
            other_costs_val = abs(total_cost) - abs(selling_fees_total) - abs(fba_trans_fees_total) - abs(fin['Cost of Advertising'])
            values = [ebit, abs(selling_fees_total), abs(fba_trans_fees_total), abs(fin['Cost of Advertising']), abs(total_tax), max(0, other_costs_val)]
            colors = ['#3b82f6', '#ef4444', '#f87171', '#f59e0b', '#8b5cf6', '#94a3b8']
            
            fig1 = go.Figure(data=[go.Pie(
                labels=labels, values=values, hole=.5,
                marker=dict(colors=colors, line=dict(color='#ffffff', width=1)),
                textinfo='none'
            )])
            fig1.update_layout(
                showlegend=True, legend=dict(orientation="h", yanchor="bottom", y=-0.4, xanchor="center", x=0.5, font=dict(size=9)),
                margin=dict(t=20, b=10, l=10, r=10), height=260, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)"
            )
            st.plotly_chart(fig1, use_container_width=True)

        with c2:
            st.markdown("<h6 style='text-align: center; color: #475569; margin-bottom: 0px;'>Amazon Take Rate</h6>", unsafe_allow_html=True)
            st.markdown("""
            <div style='display:flex; justify-content:center; gap:8px; font-size:0.7em; color:#64748b; margin-top:0px;'>
                <div><span style='color:#10b981;'>■</span> Target (<30%)</div>
                <div><span style='color:#f59e0b;'>■</span> High (30-50%)</div>
                <div><span style='color:#ef4444;'>■</span> Danger (>50%)</div>
            </div>
            """, unsafe_allow_html=True)
            
            take_rate = (abs(total_cost) / gross_income) * 100 if gross_income > 0 else 0
            
            fig2 = go.Figure(go.Indicator(
                mode = "gauge+number",
                value = take_rate,
                number = {'suffix': "%", 'font': {'size': 36, 'color': '#334155'}},
                gauge = {
                    'axis': {'range': [0, 100], 'tickwidth': 1, 'tickcolor': "#cbd5e1"},
                    'bar': {'color': "#ef4444" if take_rate > 50 else ("#f59e0b" if take_rate > 30 else "#10b981")},
                    'bgcolor': "white",
                    'borderwidth': 0,
                    'bordercolor': "rgba(0,0,0,0)",
                    'steps': [
                        {'range': [0, 30], 'color': "rgba(16, 185, 129, 0.15)"},
                        {'range': [30, 50], 'color': "rgba(245, 158, 11, 0.15)"},
                        {'range': [50, 100], 'color': "rgba(239, 68, 68, 0.15)"}],
                }
            ))
            fig2.update_layout(margin=dict(t=20, b=10, l=20, r=20), height=230, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig2, use_container_width=True)

        with c3:
            st.markdown("<h6 style='text-align: center; color: #475569; margin-bottom: 0px;'>PPC Burden</h6>", unsafe_allow_html=True)
            st.markdown("<div style='height: 15px;'></div>", unsafe_allow_html=True)
            
            x_vals = ['Net Profit', 'Ad Spend']
            y_vals = [ebit, abs(fin['Cost of Advertising'])]
            pct_vals = [(v / gross_income) * 100 if gross_income > 0 else 0 for v in y_vals]
            text_labels = [f"${v:,.0f}<br>({p:.1f}%)" for v, p in zip(y_vals, pct_vals)]
            
            fig3 = go.Figure(data=[
                go.Bar(x=x_vals, y=y_vals, text=text_labels, textposition='auto',
                       marker_color=['#10b981', '#f59e0b'], width=0.6)
            ])
            fig3.update_layout(
                margin=dict(t=20, b=20, l=10, r=10), height=230, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(showgrid=False, fixedrange=True), yaxis=dict(showgrid=False, visible=False, fixedrange=True),
                showlegend=False
            )
            st.plotly_chart(fig3, use_container_width=True)

        with c4:
            st.markdown("<h6 style='text-align: center; color: #475569; margin-bottom: 0px;'>Recovery Pulse</h6>", unsafe_allow_html=True)
            st.markdown("<div style='height: 15px;'></div>", unsafe_allow_html=True)
            
            x_vals = ['Refunds', 'Credits']
            y_vals = [abs(refunds_total), fba_inv_credit_total]
            
            fig4 = go.Figure(data=[
                go.Bar(x=x_vals, y=y_vals, text=[f"${v:,.0f}" for v in y_vals], textposition='auto',
                       marker_color=['#ef4444', '#3b82f6'], width=0.6)
            ])
            fig4.update_layout(
                margin=dict(t=20, b=20, l=10, r=10), height=230, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                xaxis=dict(showgrid=False, fixedrange=True), yaxis=dict(showgrid=False, visible=False, fixedrange=True),
                showlegend=False
            )
            st.plotly_chart(fig4, use_container_width=True)

        st.markdown("---")

        c1, c2 = st.columns([2, 1])
        
        with c1:
            st.markdown("#### Amazon Income Statement")
            
            def row(label, val, cl="", indent=False):
                ind = 'class="pl-indent"' if indent else ""
                vp = 'pl-pos' if val > 0 else 'pl-neg' if val < 0 else ''
                return f'<tr {cl}><td {ind}>{label}</td><td class="pl-val {vp}">${val:,.2f}</td></tr>'
            
            # Use raw f-strings inside the HTML table
            html = f'''
            <style>
            .pl-table {{ width: 100%; border-collapse: collapse; font-family: 'SFMono-Regular', Consolas, monospace; font-size: 0.9em; }}
            .pl-table th {{ text-align: left; padding: 4px; border-bottom: 2px solid #cbd5e1; }}
            .pl-table td {{ padding: 4px 8px; border-bottom: 1px solid #f1f5f9; }}
            .pl-val {{ text-align: right; }}
            .pl-header {{ font-weight: bold; background-color: #f8fafc; }}
            .pl-indent {{ padding-left: 25px !important; color: #475569; }}
            .pl-total {{ font-weight: bold; background-color: #e2e8f0; border-top: 2px solid #94a3b8; }}
            .pl-pos {{ color: #047857; }}
            .pl-neg {{ color: #b91c1c; }}
            .hl-green {{ background-color: rgba(16, 185, 129, 0.15) !important; border-left: 4px solid #10b981; }}
            .hl-red {{ background-color: rgba(248, 113, 113, 0.15) !important; border-left: 4px solid #ef4444; }}
            .hl-orange {{ background-color: rgba(245, 158, 11, 0.15) !important; border-left: 4px solid #f59e0b; }}
            </style>
            <table class="pl-table">
            {row("Revenue", fin['Order Sales FBA'] + fin['Order Sales FBM'], 'class="pl-header hl-green"')}
            {row("Order Sales FBA", fin['Order Sales FBA'], indent=True)}
            {row("Order Sales FBM", fin['Order Sales FBM'], indent=True)}
            
            {row("Refunds", refunds_total, 'class="pl-header"')}
            {row("Refunds FBA", fin['Refunds FBA'], indent=True)}
            {row("Refunds FBM", fin['Refunds FBM'], indent=True)}
            
            {row("FBA Inventory Credit", fba_inv_credit_total, 'class="pl-header"')}
            {row("FBA Inventory Reimbursement - Customer Return", fin['FBA Inventory Reimbursement - Customer Return'], indent=True)}
            {row("FBA Inventory Reimbursement - Customer Service Issue", fin['FBA Inventory Reimbursement - Customer Service Issue'], indent=True)}
            {row("FBA Inventory Reimbursement - Damaged:Warehouse", fin['FBA Inventory Reimbursement - Damaged:Warehouse'], indent=True)}
            {row("FBA Inventory Reimbursement - Lost:Warehouse", fin['FBA Inventory Reimbursement - Lost:Warehouse'], indent=True)}
            {row("FBA Inventory Reimbursement - Fee Correction", fin['FBA Inventory Reimbursement - Fee Correction'], indent=True)}
            {row("FBA Inventory Reimbursement - General Adjustment", fin['General Adjustments'], indent=True)}
            
            {row("FBA Liquidation Proceeds", fin['FBA Liquidation Proceeds'])}
            {row("FBA Liquidation Proceeds Adjustments", fin['FBA Liquidation Proceeds Adjustments'])}
            {row("Shipping Credits", fin['Shipping Credits'])}
            {row("Shipping Credit Refunds", fin['Shipping Credit Refunds'])}
            {row("Gift Wrap Credits", fin['Gift Wrap Credits'])}
            {row("Gift Wrap Credit Refund", fin['Gift Wrap Credit Refund'])}
            {row("Promotional Rebates", fin['Promotional Rebates'])}
            {row("Promotional Rebate Refunds", fin['Promotional Rebate Refunds'])}
            {row("A-to-Z Guarantee Claims", fin['A-to-Z Guarantee Claims'])}
            {row("Chargebacks", fin['Chargebacks'])}
            {row("Amazon Shipping Reimbursement", fin['Amazon Shipping Reimbursement'])}
            {row("SAFE-T Reimbursement", fin['SAFE-T Reimbursement'])}
            
            {row("Gross INCOME", gross_income, 'class="pl-total"')}
            
            {row("Selling Fees", selling_fees_total, 'class="pl-header hl-red" style="padding-top:15px;"')}
            {row("Seller Fulfilled Selling Fees", fin['Seller Fulfilled Selling Fees'], indent=True)}
            {row("FBA Selling Fees", fin['FBA Selling Fees'], indent=True)}
            {row("Selling Fee Refunds ✏️", fin['Selling Fee Refunds'], indent=True)}
            
            {row("FBA Transaction Fee", fba_trans_fees_total, 'class="pl-header hl-red"')}
            {row("FBA Transaction Fee Refunds", fin['FBA Transaction Fee Refunds'], indent=True)}
            
            {row("Other Transaction Fees", other_trans_fees_total, 'class="pl-header"')}
            {row("Other Transaction Fee Refunds", fin['Other Transaction Fee Refunds'], indent=True)}
            
            {row("FBA Inventory and Inbound Services Fees", fba_inbound_total, 'class="pl-header"')}
            {row("FBA Amazon-Partnered Carrier Shipment Fee", fin['FBA Amazon-Partnered Carrier Shipment Fee'], indent=True)}
            {row("FBA Inventory Storage Fee", fin['FBA Inventory Storage Fee'], indent=True)}
            {row("FBA Long-Term Storage Fee", fin['FBA Long-Term Storage Fee'], indent=True)}
            {row("FBA Removal Order: Return Fee", fin['FBA Removal Order: Return Fee'], indent=True)}
            {row("FBA Removal Order: Disposal Fee", fin['FBA Removal Order: Disposal Fee'], indent=True)}
            
            {row("Shipping Label Purchases", shipping_labels_total, 'class="pl-header"')}
            {row("Shipping Label Purchased through Amazon", fin['Shipping Label Purchased through Amazon'], indent=True)}
            {row("ReturnPostageBilling", fin['ReturnPostageBilling'], indent=True)}
            {row("Shipping Label Refunds", fin['Shipping Label Refunds'], indent=True)}
            {row("Carrier Shipping Label Adjustments", fin['Carrier Shipping Label Adjustments'], indent=True)}
            
            {row("Service Fees", fin['Service Fees'])}
            {row("Refund Administration Fees", fin['Refund Administration Fees'])}
            {row("Adjustments", fin['Adjustments'])}
            {row("Cost of Advertising", fin['Cost of Advertising'], 'class="pl-header hl-orange"')}
            {row("Refund for Advertiser", fin['Refund for Advertiser'])}
            {row("Liquidation Fees", fin['Liquidation Fees'])}
            
            {row("Total Cost", total_cost, 'class="pl-total"')}
            {row("Amazon EBIT", ebit, 'class="pl-total" style="background-color: #cbd5e1;"')}
            
            {row("Product, Shipping and gift wrap taxes collected", fin['Product, Shipping and gift wrap taxes collected'], 'style="padding-top:15px;"')}
            {row("Product, Shipping and gift wrap taxes refunded", fin['Product, Shipping and gift wrap taxes refunded'])}
            {row("Amazon Obligated Tax Withheld", fin['Amazon Obligated Tax Withheld'])}
            {row("Total Tax", total_tax, 'class="pl-header"')}
            
            {row("Amazon Net Income", net_income, 'class="pl-total" style="border-bottom: 3px double #475569;"')}
            </table>
            '''
            st.markdown(html, unsafe_allow_html=True)
            
        with c2:
            transfers_list = fin.get('Transfers List', [])
            total_transfers = sum([t['total'] for t in transfers_list])
            
            st.markdown("#### 💸 Cash Movement")
            st.info(f"**Amazon Transfers:** `${total_transfers:,.2f}`")
            
            if transfers_list:
                transfer_html = '<div style="font-family: monospace; font-size: 0.85em; background-color: #f8fafc; padding: 10px; border-radius: 5px; border-left: 3px solid #10b981;">'
                for i, t in enumerate(transfers_list):
                    date_str = str(t['date/time']).split(' ')[0:3]
                    date_str = " ".join(date_str) if len(date_str) >= 3 else str(t['date/time'])
                    transfer_html += f"<b>{date_str}</b> | ID: {str(t['settlement id'])[:8]}...<br>"
                    transfer_html += f"<span style='color: #047857;'>${t['total']:,.2f}</span>"
                    if i < len(transfers_list) - 1:
                        transfer_html += "<hr style='margin: 5px 0; border: none; border-top: 1px dashed #cbd5e1;'>"
                transfer_html += "</div>"
                st.markdown(transfer_html, unsafe_allow_html=True)
            else:
                st.write("No transfers recorded in this period.")

    else:
        with tab_ledger:
            st.info("Upload a Date Range Transaction Report and click **Generate Ledger** to populate the data.")

    # ═══════════════════════════════════════════════════════════════════
    # TAB 2: MONTHLY TRENDS
    # ═══════════════════════════════════════════════════════════════════
    with tab_trend:
        st.markdown("#### 📈 Monthly Financial Trends")
        st.caption("Each column = one month. Upload and save multiple reports to build the picture.")

        df_all = load_all_months()

        if df_all.empty:
            st.info("No months saved yet. Upload a report in the **Ledger Importer** tab and click **Save to Database**.")
        else:
            # Sort months by calendar order
            def month_sort_key(my_str):
                parts = my_str.split(" ")
                month = parts[0] if parts else ""
                year  = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 9999
                return (year, MONTH_ORDER.index(month) if month in MONTH_ORDER else 99)

            months_available = sorted(df_all['month_year'].unique().tolist(), key=month_sort_key)

            # ── Delete a month ─────────────────────────────────────────────
            with st.expander("🗑️ Manage Saved Months"):
                del_col, _ = st.columns([1, 2])
                del_month = del_col.selectbox("Select month to delete", months_available, key="del_month_sel")
                if st.button("Delete Month", type="secondary"):
                    delete_month(del_month)
                    st.success(f"Deleted **{del_month}** from the database.")
                    st.rerun()

            # ── Pivot: rows = line items, columns = months ─────────────────
            pivot = df_all.pivot(index='line_item', columns='month_year', values='value').reindex(columns=months_available)
            pivot = pivot.fillna(0)

            # Ensure _Total Sales is available for all months (even if not in DB)
            if "Order Sales FBA" in pivot.index and "Order Sales FBM" in pivot.index:
                pivot.loc["_Total Sales"] = pivot.loc["Order Sales FBA"] + pivot.loc["Order Sales FBM"]

            # ── Key Summary Strip ──────────────────────────────────────────
            st.markdown("##### 📊 Key Metric Snapshot (YTD Monthly Average)")
            kpi_items = ["_Gross Income", "_Total Cost", "_Amazon EBIT", "_Amazon Net Income", "_Operating Margin %", "_Amazon Take Rate %"]
            kpi_labels = ["Avg Gross Income", "Avg Total Cost", "Avg Amazon EBIT", "Avg Net Income", "YTD Op. Margin %", "YTD Take Rate %"]

            # Calculate YTD Averages for the latest year available
            latest_year_str = sorted(list({m.split(" ")[1] for m in months_available if " " in m}), reverse=True)[0]
            latest_year_months = [m for m in months_available if latest_year_str in m]
            
            ytd_avg = {}
            if latest_year_months:
                for key in kpi_items:
                    if key in pivot.index:
                        # For percentages, we calculate the true blended YTD average, not the average of percentages
                        if "%" in key:
                            gi_sum = sum([pivot.loc["_Gross Income", m] for m in latest_year_months if "_Gross Income" in pivot.index])
                            if "_Operating Margin %" in key:
                                ni_sum = sum([pivot.loc["_Amazon Net Income", m] for m in latest_year_months if "_Amazon Net Income" in pivot.index])
                                ytd_avg[key] = (ni_sum / gi_sum * 100) if gi_sum > 0 else 0.0
                            elif "_Amazon Take Rate %" in key:
                                tc_sum = sum([pivot.loc["_Total Cost", m] for m in latest_year_months if "_Total Cost" in pivot.index])
                                ytd_avg[key] = (abs(tc_sum) / gi_sum * 100) if gi_sum > 0 else 0.0
                        else:
                            vals = [pivot.loc[key, m] for m in latest_year_months]
                            ytd_avg[key] = sum(vals) / len(vals) if vals else 0.0

            cols = st.columns(len(kpi_items))
            for i, (key, label) in enumerate(zip(kpi_items, kpi_labels)):
                val = ytd_avg.get(key, 0.0)
                is_pct = "%" in key
                fmt_val = f"{val:.1f}%" if is_pct else f"${val:,.0f}"
                cols[i].metric(label, fmt_val)

            st.markdown("---")

            # ── Trend Charts ──────────────────────────────────────────────
            st.markdown("##### 📉 Trend Charts")
            chart_col1, chart_col2 = st.columns(2)

            chart_keys = [("_Gross Income", "Gross Income"), ("_Amazon EBIT", "Amazon EBIT"),
                          ("_Operating Margin %", "Operating Margin %"), ("_Amazon Take Rate %", "Amazon Take Rate %")]

            for idx, (key, label) in enumerate(chart_keys):
                col = chart_col1 if idx % 2 == 0 else chart_col2
                if key in pivot.index:
                    chart_df = pd.DataFrame({
                        "Month": months_available,
                        label: [pivot.loc[key, m] if m in pivot.columns else 0 for m in months_available]
                    })
                    is_pct = "%" in key
                    fig = px.bar(chart_df, x="Month", y=label,
                                 text=[f"{v:.1f}%" if is_pct else f"${v:,.0f}" for v in chart_df[label]],
                                 color=label,
                                 color_continuous_scale=["#e74c3c", "#f59e0b", "#10b981"],
                                 title=label)
                    fig.update_traces(textposition='outside', marker_line_width=0)
                    fig.update_layout(
                        height=280, margin=dict(t=40, b=10, l=10, r=10),
                        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                        showlegend=False, coloraxis_showscale=False,
                        xaxis=dict(showgrid=False), yaxis=dict(showgrid=True, gridcolor="rgba(128,128,128,0.1)")
                    )
                    col.plotly_chart(fig, use_container_width=True)

            st.markdown("---")

            # ── Full Line Item Matrix ──────────────────────────────────────
            st.markdown("##### 📋 Full Line Item Matrix")

            # Separate calculated rows from raw rows
            calc_rows = [r for r in TREND_LINE_ITEMS if r.startswith("_") and r in pivot.index]
            raw_rows  = [r for r in TREND_LINE_ITEMS if not r.startswith("_") and r in pivot.index]

            def render_trend_table(rows, label):
                if not rows:
                    return
                st.markdown(f"**{label}**")
                sub = pivot.loc[rows].copy()
                sub.index = [r.lstrip("_") for r in sub.index]

                display_df = sub.copy()

                # Add MoM delta column if 2+ months
                if len(months_available) >= 2:
                    latest_m = months_available[-1]
                    prev_m   = months_available[-2]
                    if latest_m in display_df.columns and prev_m in display_df.columns:
                        display_df["MoM Δ"] = display_df[latest_m] - display_df[prev_m]

                # Group months by Year and Quarter for aggregations
                # We will append the columns dynamically to the right
                for yr in year_opts:
                    yr_months = [m for m in months_available if yr in m]
                    if yr_months:
                        # Add Q1, Q2, Q3, Q4 sums
                        q1 = [m for m in yr_months if any(q in m for q in ["January", "February", "March"])]
                        q2 = [m for m in yr_months if any(q in m for q in ["April", "May", "June"])]
                        q3 = [m for m in yr_months if any(q in m for q in ["July", "August", "September"])]
                        q4 = [m for m in yr_months if any(q in m for q in ["October", "November", "December"])]
                        
                        if len(q1) > 0: display_df[f"{yr} Q1"] = display_df[q1].sum(axis=1)
                        if len(q2) > 0: display_df[f"{yr} Q2"] = display_df[q2].sum(axis=1)
                        if len(q3) > 0: display_df[f"{yr} Q3"] = display_df[q3].sum(axis=1)
                        if len(q4) > 0: display_df[f"{yr} Q4"] = display_df[q4].sum(axis=1)
                        
                        # Add full year sum
                        display_df[f"{yr} YTD"] = display_df[yr_months].sum(axis=1)

                # Special recalculation for percentage rows on aggregated columns
                for col in display_df.columns:
                    if "Q" in col or "YTD" in col:
                        if "Operating Margin %" in display_df.index and "Gross Income" in display_df.index and "Amazon Net Income" in display_df.index:
                            gi = display_df.loc["Gross Income", col]
                            ni = display_df.loc["Amazon Net Income", col]
                            display_df.loc["Operating Margin %", col] = (ni / gi * 100) if gi > 0 else 0.0
                            
                        if "Amazon Take Rate %" in display_df.index and "Gross Income" in display_df.index and "Total Cost" in display_df.index:
                            gi = display_df.loc["Gross Income", col]
                            tc = display_df.loc["Total Cost", col]
                            display_df.loc["Amazon Take Rate %", col] = (abs(tc) / gi * 100) if gi > 0 else 0.0

                def style_trend(val):
                    try:
                        v = float(val)
                        if v > 0:  return "color: #10b981; font-weight: bold;"
                        if v < 0:  return "color: #e74c3c; font-weight: bold;"
                    except:
                        pass
                    return ""

                def fmt_val(row_idx, val):
                    try:
                        f = float(val)
                        if abs(f) < 0.01:
                            return "—"
                        if "Margin" in str(row_idx) or "Take Rate" in str(row_idx):
                            return f"{f:.1f}%"
                        return f"${f:,.2f}"
                    except:
                        return str(val)

                # Format values
                fmted = display_df.copy()
                for col in fmted.columns:
                    fmted[col] = fmted.apply(lambda r: fmt_val(r.name, r[col]), axis=1)

                style_cols = ["MoM Δ"] if "MoM Δ" in fmted.columns else []
                styled = fmted.style.applymap(style_trend, subset=style_cols) if style_cols else fmted.style

                col_cfg = {}
                for col_name in fmted.columns:
                    col_cfg[col_name] = st.column_config.TextColumn(col_name, width="small")
                if "MoM Δ" in fmted.columns:
                    col_cfg["MoM Δ"] = st.column_config.TextColumn("MoM Δ", width="small")

                st.dataframe(styled, use_container_width=True, height=min(50 + len(rows)*36, 600), column_config=col_cfg)

            render_trend_table(calc_rows, "🔑 Key Financial Summary")
            render_trend_table(raw_rows,  "📂 Full Line Items")

