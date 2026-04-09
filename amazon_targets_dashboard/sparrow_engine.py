import pandas as pd
import sqlite3
import datetime

DB_PATH = "data/overrides.db"

# ─────────────────────────────────────────────
# SPARROW Intelligence Engine v1.0
# Inventory & Logistics Bot
# Cross-references AMRAAM for rival context
# ─────────────────────────────────────────────

LEAD_TIME_DAYS      = 30   # Days to restock from supplier
SHIPMENT_WARN_DAYS  = 50   # Days where inbound shipment should be initiated
UNDER_TARGET_DAYS   = 45   # Days of supply before "Selling Under Target" fires


def _build_amraam_index(df_comp):
    """
    Build a per-SKU intelligence index from the raw competitors table.
    Only Direct Competitor and High Priority rivals are included.
    Rival OOS is ONLY counted for Direct Competitors.

    Returns: dict keyed by our_sku with:
        {
            "direct_cheaper": int,
            "high_priority_cheaper": int,
            "direct_oos": bool,
            "direct_cheaper_names": [str],
            "high_priority_cheaper_names": [str],
        }
    """
    index = {}

    if df_comp is None or df_comp.empty:
        return index

    active = df_comp[df_comp['priority'].isin(['Direct Competitor', 'High Priority'])].copy()

    for _, row in active.iterrows():
        sku = str(row.get('our_sku', '')).strip()
        priority = str(row.get('priority', ''))
        price = pd.to_numeric(row.get('buy_box_price', 0), errors='coerce')
        price = 0.0 if pd.isna(price) else float(price)
        name = str(row.get('comp_title') or row.get('comp_asin') or 'Unknown')

        if sku not in index:
            index[sku] = {
                "direct_cheaper": 0,
                "high_priority_cheaper": 0,
                "direct_oos": False,
                "direct_cheaper_names": [],
                "high_priority_cheaper_names": [],
            }

        if priority == 'Direct Competitor':
            if price == 0.0:
                # OOS — only tracked for Direct
                index[sku]["direct_oos"] = True
            else:
                # We'll compare against our price later; for now, store all directs that have a price
                # Flag as "cheaper" only if their price < our price — handled in main loop
                index[sku]["_direct_rivals"] = index[sku].get("_direct_rivals", []) + [{"price": price, "name": name}]

        elif priority == 'High Priority':
            if price > 0:
                index[sku]["_hp_rivals"] = index[sku].get("_hp_rivals", []) + [{"price": price, "name": name}]

    return index


def generate_sparrow_alerts(df_merged, df_comp, our_prices: dict):
    """
    Main SPARROW alert generator.

    Args:
        df_merged   : Global merged DataFrame (Excel + SP-API sync)
        df_comp     : Raw competitors DataFrame from SQLite
        our_prices  : Dict {sku: our_price} — SP-API live prices preferred

    Returns:
        DataFrame of SPARROW alerts, sorted by priority.
    """
    if df_merged is None or df_merged.empty:
        return pd.DataFrame()

    # ── Clean numeric columns ──────────────────────────────────────────────
    df = df_merged.copy()
    for col in ['Total FBA', 'Monthly Unit Volume', 'Target (3mo)', '30 Day Sales', 'Retail Price']:
        if col in df.columns:
            df[col] = pd.to_numeric(
                df[col].astype(str)
                        .str.replace('—', '0')
                        .str.replace('$', '', regex=False)
                        .str.replace(',', '', regex=False),
                errors='coerce'
            ).fillna(0)

    # ── Build AMRAAM intelligence index ───────────────────────────────────
    amraam_index = _build_amraam_index(df_comp)

    alerts = []

    for _, row in df.iterrows():
        sku = str(row['SKU']).strip()
        fba_total   = float(row.get('Total FBA', 0))
        monthly_vol = float(row.get('Monthly Unit Volume', 0))
        target_3mo  = float(row.get('Target (3mo)', 0))
        sales_30d   = float(row.get('30 Day Sales', 0))

        # Our price: live > static
        our_price = float(our_prices.get(sku, 0) or row.get('Retail Price', 0) or 0)

        # ── Days of Supply ─────────────────────────────────────────────────
        daily_velocity = monthly_vol / 31.0 if monthly_vol > 0 else 0
        if daily_velocity > 0:
            days_supply = fba_total / daily_velocity
        elif fba_total > 0:
            days_supply = 999  # stock but no velocity = potential dead stock
        else:
            days_supply = 0

        # ── Resolve AMRAAM context for this SKU ───────────────────────────
        intel = amraam_index.get(sku, {})

        # Count rivals cheaper than us (requires our price)
        direct_cheaper = 0
        direct_cheaper_names = []
        hp_cheaper = 0
        hp_cheaper_names = []
        direct_oos = intel.get("direct_oos", False)

        if our_price > 0:
            for rival in intel.get("_direct_rivals", []):
                if rival["price"] < our_price:
                    direct_cheaper += 1
                    direct_cheaper_names.append(rival["name"][:30])
            for rival in intel.get("_hp_rivals", []):
                if rival["price"] < our_price:
                    hp_cheaper += 1
                    hp_cheaper_names.append(rival["name"][:30])

        # Build rival context string for alert messages
        rival_parts = []
        if direct_cheaper > 0:
            rival_parts.append(f"{direct_cheaper} direct competitor{'s' if direct_cheaper > 1 else ''} cheaper")
        if hp_cheaper > 0:
            rival_parts.append(f"{hp_cheaper} high-priority rival{'s' if hp_cheaper > 1 else ''} cheaper")
        rival_summary = " & ".join(rival_parts) if rival_parts else None

        # ── Alert Priority Sort Key ────────────────────────────────────────
        # 1 = most critical
        sort_key = 9

        # ─────────────────────────────────────────────────────────────────
        # ALERT 1: STOCKOUT IMMINENT (Days of Supply ≤ Lead Time)
        # ─────────────────────────────────────────────────────────────────
        if 0 < days_supply <= LEAD_TIME_DAYS:
            sort_key = 1
            context = ""
            if rival_summary:
                context = f" ⚠️ Note: {rival_summary} — price adjustment may accelerate stockout further."
            alerts.append({
                "SKU": sku,
                "Alert": "🚨 STOCKOUT IMMINENT",
                "Days Supply": int(days_supply),
                "Action": f"Generate Restock Order Immediately (Lead Time Breach).{context}",
                "_sort": sort_key
            })

        # ─────────────────────────────────────────────────────────────────
        # ALERT 2: FBA SHIPMENT REQUIRED (Days ≤ Shipment Warning Threshold)
        # ─────────────────────────────────────────────────────────────────
        elif LEAD_TIME_DAYS < days_supply <= SHIPMENT_WARN_DAYS:
            sort_key = 2
            context = ""
            if rival_summary:
                context = f" ⚠️ Rival pressure ({rival_summary}) may increase velocity — act sooner."
            alerts.append({
                "SKU": sku,
                "Alert": "📦 FBA SHIPMENT REQUIRED",
                "Days Supply": int(days_supply),
                "Action": f"Initiate Inbound Shipment to protect against lead-time risk.{context}",
                "_sort": sort_key
            })

        # ─────────────────────────────────────────────────────────────────
        # ALERT 3: DEAD STOCK (FBA > 0, zero sales)
        # ─────────────────────────────────────────────────────────────────
        if fba_total > 0 and sales_30d == 0:
            sort_key = 3
            alerts.append({
                "SKU": sku,
                "Alert": "💤 DEAD STOCK",
                "Days Supply": "∞",
                "Action": "Discontinue or Removal Order — Capital is trapped.",
                "_sort": sort_key
            })

        # ─────────────────────────────────────────────────────────────────
        # ALERT 4: EXCESS DRAIN (stock present, very low velocity)
        # ─────────────────────────────────────────────────────────────────
        elif fba_total > 0 and monthly_vol > 0 and monthly_vol < 5 and sales_30d > 0:
            sort_key = 4
            action = "Initiate Liquidation or Run Coupon to free up storage."
            if rival_summary:
                action = f"Rival pressure ({rival_summary}) suppressing velocity. Run coupon or match price to clear stock."
            alerts.append({
                "SKU": sku,
                "Alert": "📉 EXCESS DRAIN",
                "Days Supply": int(days_supply) if days_supply < 999 else "—",
                "Action": action,
                "_sort": sort_key
            })

        # ─────────────────────────────────────────────────────────────────
        # ALERT 5: SELLING UNDER TARGET (Days of Supply > 45, FBA > 3mo target)
        # ─────────────────────────────────────────────────────────────────
        if days_supply > UNDER_TARGET_DAYS and fba_total > target_3mo and target_3mo > 0:
            sort_key = 5

            # Strategic Awareness — AMRAAM cross-reference
            if direct_cheaper > 0 or hp_cheaper > 0:
                # Rival price pressure is driving the velocity shortfall
                parts = []
                if direct_cheaper > 0:
                    parts.append(f"{direct_cheaper} direct competitor{'s' if direct_cheaper > 1 else ''} cheaper")
                if hp_cheaper > 0:
                    parts.append(f"{hp_cheaper} high-priority rival{'s' if hp_cheaper > 1 else ''} cheaper")
                rival_str = " & ".join(parts)
                action = f"Rival Price Pressure: {rival_str}. Match price to restore Sell-Through rate."

            elif direct_oos:
                # Direct rival is OOS — this is an opportunity, not a threat
                action = "Direct Rival OOS — Inventory surplus is strategic. Maintain price; capture displaced demand."

            else:
                # No competitive pressure — organic velocity deficit
                action = "No competitive pressure detected. Launch Lightning Deal or Coupon to accelerate Sell-Through."

            alerts.append({
                "SKU": sku,
                "Alert": "🐌 SELLING UNDER TARGET",
                "Days Supply": int(days_supply) if days_supply < 999 else "—",
                "Action": action,
                "_sort": sort_key
            })

    if not alerts:
        return pd.DataFrame()

    df_out = pd.DataFrame(alerts).sort_values(by="_sort").drop(columns=["_sort"])
    return df_out
