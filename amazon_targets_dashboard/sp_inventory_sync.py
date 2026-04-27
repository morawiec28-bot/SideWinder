"""
SideWinder - Partial Inventory Sync Module
Pulls FBA inventory data via Amazon SP-API Inventories API (live, no polling).
Fields: SKU, ASIN, FBA Available, Reserved, Inbound, Total FBA, Excess
"""

import os
import time
import pandas as pd
import requests
import gzip
import io
import concurrent.futures
from dotenv import load_dotenv
from sp_api.api import Inventories, Reports
from sp_api.base import Marketplaces, ReportType

load_dotenv()

CREDS = {
    "lwa_app_id": os.getenv("SP_CLIENT_ID"),
    "lwa_client_secret": os.getenv("SP_CLIENT_SECRET"),
    "refresh_token": os.getenv("SP_REFRESH_TOKEN"),
}

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")


def _heuristic_map_ppc_columns(columns: list) -> dict:
    """
    Pure-code heuristic to map raw Amazon report column names
    to standardized PPC field names: sku, asin, ppc_sales, ppc_spend.
    Note: Updated to handle Campaign Manager flat-file exports ("Products", "Sales(USD)")
    as a local test before full Amazon Ads API integration.
    """
    col_lower = {c.lower(): c for c in columns}
    return {
        "sku": next((col_lower[k] for k in col_lower if 'sku' in k), None),
        "asin": next((col_lower[k] for k in col_lower if 'asin' in k or 'product' in k), None),
        "ppc_sales": next((col_lower[k] for k in col_lower if 'sales' in k or 'attributedsales30d' in k), None),
        "ppc_spend": next((col_lower[k] for k in col_lower if 'spend' in k or 'cost' in k), None),
    }

def fetch_excess_inventory(progress_callback=None):
    """
    Requests the GET_FBA_INVENTORY_PLANNING_DATA report to get actual Amazon "Estimated Excess Quantity"
    """
    def progress(msg, pct):
        if progress_callback:
            progress_callback(msg, pct)

    api = Reports(credentials=CREDS, marketplace=Marketplaces.US)
    progress("📋 Requesting FBA Inventory Planning Report (for Excess data)...", 10)
    
    try:
        resp = api.create_report(
            reportType=ReportType.GET_FBA_INVENTORY_PLANNING_DATA,
            marketplaceIds=[Marketplaces.US.marketplace_id]
        )
    except Exception as e:
        progress(f"⚠️ Excess Report Throttled: {e}. Skipping excess units.", 15)
        return pd.DataFrame()
    report_id = resp.payload.get("reportId")
    if not report_id:
        return pd.DataFrame() # Fallback

    progress(f"⏳ Waiting for Amazon Excess Report to generate...", 20)
    
    max_wait = 300
    interval = 15
    elapsed = 0
    document_id = None

    while elapsed < max_wait:
        status_resp = api.get_report(report_id)
        status = status_resp.payload.get("processingStatus")

        if status == "DONE":
            document_id = status_resp.payload.get("reportDocumentId")
            break
        elif status in ("FATAL", "CANCELLED"):
            progress(f"⚠️ Excess Report failed ({status}). Using 0 for excess.", 30)
            return pd.DataFrame()

        time.sleep(interval)
        elapsed += interval
        
    if not document_id:
        progress("⚠️ Excess Report timed out. Using 0 for excess.", 30)
        return pd.DataFrame()

    progress("⬇️ Downloading Excess Report...", 40)
    doc_resp = api.get_report_document(document_id)
    doc = doc_resp.payload
    dl_url = doc["url"]
    compression = doc.get("compressionAlgorithm", "")

    raw = requests.get(dl_url, timeout=60)
    raw_bytes = raw.content

    if compression == "GZIP" or (len(raw_bytes) >= 2 and raw_bytes[:2] == b'\x1f\x8b'):
        content = gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
    else:
        content = raw_bytes.decode("utf-8", errors="replace")

    df = pd.read_csv(io.StringIO(content), sep="\t", dtype=str)
    
    # We need 'asin', 'estimated-excess-quantity' and sales fields
    if 'asin' not in df.columns:
        return pd.DataFrame()
        
    df['ASIN'] = df['asin'].astype(str).str.upper().str.strip()
    
    df['Excess Units'] = pd.to_numeric(df.get('estimated-excess-quantity', 0), errors='coerce').fillna(0).astype(int)
    df['Units Sold 7 Days'] = pd.to_numeric(df.get('units-shipped-t7', 0), errors='coerce').fillna(0).astype(int)
    df['Units Sold 30 Days'] = pd.to_numeric(df.get('units-shipped-t30', 0), errors='coerce').fillna(0).astype(int)
    df['7 Day Sales'] = pd.to_numeric(df.get('sales-shipped-last-7-days', 0), errors='coerce').fillna(0).astype(float)
    df['30 Day Sales'] = pd.to_numeric(df.get('sales-shipped-last-30-days', 0), errors='coerce').fillna(0).astype(float)
    
    # Aggregate by ASIN in case of multiple SKUs
    df_excess = df.groupby('ASIN', as_index=False)[['Excess Units', 'Units Sold 7 Days', 'Units Sold 30 Days', '7 Day Sales', '30 Day Sales']].sum()
    
    return df_excess


def fetch_business_report_sales(days, progress_callback=None):
    def progress(msg, pct):
        if progress_callback:
            progress_callback(msg, pct)

    api = Reports(credentials=CREDS, marketplace=Marketplaces.US)
    progress(f"📋 Requesting Business Report ({days} Days)...", 25)
    
    import datetime
    end_date = datetime.datetime.utcnow()
    start_date = end_date - datetime.timedelta(days=days)
    
    try:
        resp = api.create_report(
            reportType="GET_SALES_AND_TRAFFIC_REPORT",
            marketplaceIds=[Marketplaces.US.marketplace_id],
            reportOptions={
                "dateGranularity": "DAY",
                "asinGranularity": "CHILD"
            },
            dataStartTime=start_date.strftime("%Y-%m-%dT00:00:00Z"),
            dataEndTime=end_date.strftime("%Y-%m-%dT00:00:00Z")
        )
    except Exception as e:
        progress(f"⚠️ Business Report ({days}d) failed: {e}", 30)
        return pd.DataFrame()

    report_id = resp.payload.get("reportId")
    if not report_id: return pd.DataFrame()

    progress(f"⏳ Waiting for Amazon Business Report ({days}d) to generate...", 35)
    
    max_wait = 300
    interval = 15
    elapsed = 0
    document_id = None

    while elapsed < max_wait:
        status_resp = api.get_report(report_id)
        status = status_resp.payload.get("processingStatus")
        if status == "DONE":
            document_id = status_resp.payload.get("reportDocumentId")
            break
        elif status in ("FATAL", "CANCELLED"):
            progress(f"⚠️ Business Report failed ({status}).", 40)
            return pd.DataFrame()

        time.sleep(interval)
        elapsed += interval
        
    if not document_id: return pd.DataFrame()

    progress(f"⬇️ Downloading Business Report ({days}d)...", 45)
    doc_resp = api.get_report_document(document_id)
    doc_url = doc_resp.payload["url"]

    raw = requests.get(doc_url, timeout=60).content
    if raw[:2] == b'\x1f\x8b':
        content = gzip.decompress(raw).decode("utf-8", errors="replace")
    else:
        content = raw.decode("utf-8", errors="replace")

    import json
    data = json.loads(content)
    
    records = []
    for item in data.get("salesAndTrafficByAsin", []):
        asin = item.get("childAsin")
        sales = item.get("salesByAsin", {})
        units = sales.get("unitsOrdered", 0)
        revenue = sales.get("orderedProductSales", {}).get("amount", 0.0)
        records.append({"ASIN": asin, f"Units Sold {days} Days": units, f"{days} Day Sales": revenue})
        
    df = pd.DataFrame(records)
    if not df.empty:
        df["ASIN"] = df["ASIN"].astype(str).str.upper().str.strip()
    return df

def fetch_all_inventory(progress_callback=None):
    """
    Paginate through ALL FBA inventory summaries via Inventories API.
    Returns list of raw inventory dicts.
    """
    def progress(msg, pct):
        if progress_callback:
            progress_callback(msg, pct)

    api = Inventories(credentials=CREDS, marketplace=Marketplaces.US)
    all_items = []
    next_token = None
    page = 0

    while True:
        page += 1
        pct = min(50 + page * 5, 80)
        progress(f"📦 Fetching live inventory page {page}...", pct)

        kwargs = {"details": True}
        if next_token:
            kwargs["nextToken"] = next_token

        resp = api.get_inventory_summary_marketplace(**kwargs)

        if resp.errors:
            raise RuntimeError(f"SP-API error: {resp.errors}")

        summaries = resp.payload.get("inventorySummaries", [])
        all_items.extend(summaries)

        next_token = resp.next_token
        if not next_token:
            break

        time.sleep(0.5)

    progress(f"✅ Fetched {len(all_items)} total inventory records from Amazon.", 85)
    return all_items


def fetch_ppc_performance(progress_callback=None):
    """
    Requests the GET_ADVERTISING_PROMOTED_PRODUCT_REPORT (Sponsored Products)
    Pulls PPC Sales, Spend, and ACOS for the last 30 days.
    
    [M3 Test Override]: Uses a local Campaign Manager flat-file export 
    (/data/ppc_report.csv) to test reporting mapping while Amazon 
    Ads API approval is pending.
    """
    def progress(msg, pct):
        if progress_callback:
            progress_callback(msg, pct)

    # 1. Check for manual override file (M3 Test path)
    if os.path.exists("data/ppc_report.csv"):
        progress("📂 Detected local PPC report export. Bypassing Amazon Ads API (Pending Approval)...", 60)
        try:
            df = pd.read_csv("data/ppc_report.csv", dtype=str)
        except Exception:
            return pd.DataFrame()
    else:
        # 2. Amazon Ads API path (Currently blocked by Amazon Roles)
        api = Reports(credentials=CREDS, marketplace=Marketplaces.US)
        progress("📊 Requesting Sponsored Products PPC Report (30-day window)...", 50)
        
        try:
            resp = api.create_report(
                reportType="GET_ADVERTISING_PROMOTED_PRODUCT_REPORT",
                marketplaceIds=[Marketplaces.US.marketplace_id],
                reportOptions={"reportPeriod": "30D"}
            )
        except Exception as e:
            progress(f"⚠️ PPC Report Request failed: {e}. Skipping PPC data.", 60)
            return pd.DataFrame()

        report_id = resp.payload.get("reportId")
        if not report_id:
            return pd.DataFrame()

        progress(f"⏳ Waiting for Amazon PPC Report to generate...", 65)
        
        max_wait = 300
        interval = 15
        elapsed = 0
        document_id = None

        while elapsed < max_wait:
            status_resp = api.get_report(report_id)
            status = status_resp.payload.get("processingStatus")

            if status == "DONE":
                document_id = status_resp.payload.get("reportDocumentId")
                break
            elif status in ("FATAL", "CANCELLED"):
                progress(f"⚠️ PPC Report failed ({status}). Skipping PPC data.", 70)
                return pd.DataFrame()

            time.sleep(interval)
            elapsed += interval
            
        if not document_id:
            progress("⚠️ PPC Report timed out. Skipping PPC data.", 70)
            return pd.DataFrame()

        progress("⬇️ Downloading PPC Performance Report...", 75)
        doc_resp = api.get_report_document(document_id)
        doc = doc_resp.payload
        dl_url = doc["url"]
        compression = doc.get("compressionAlgorithm", "")

        raw = requests.get(dl_url, timeout=60)
        raw_bytes = raw.content

        if compression == "GZIP" or (len(raw_bytes) >= 2 and raw_bytes[:2] == b'\x1f\x8b'):
            content = gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
        else:
            content = raw_bytes.decode("utf-8", errors="replace")

        # Try TSV first, fallback to CSV
        try:
            df = pd.read_csv(io.StringIO(content), sep="\t", dtype=str)
            if df.shape[1] < 2:
                df = pd.read_csv(io.StringIO(content), dtype=str)
        except Exception:
            df = pd.read_csv(io.StringIO(content), dtype=str)

    if df.empty or df.shape[1] < 2:
        progress("⚠️ PPC Report returned empty data. Skipping PPC.", 80)
        return pd.DataFrame()

    progress("🔍 Using heuristics to map PPC report columns...", 78)
    mapping = _heuristic_map_ppc_columns(list(df.columns))

    sku_col = mapping.get("sku")
    asin_col = mapping.get("asin")
    sales_col = mapping.get("ppc_sales")
    spend_col = mapping.get("ppc_spend")

    if not sales_col or not spend_col:
        progress("⚠️ Heuristic could not identify PPC Sales/Spend columns. Skipping PPC.", 80)
        return pd.DataFrame()

    df['SKU'] = df[sku_col].astype(str).str.upper().str.strip() if sku_col else ""
    df['ASIN'] = df[asin_col].astype(str).str.upper().str.strip() if asin_col else ""

    # Fix dumb Amazon formatting (ASIN-SKU in the ASIN column)
    for idx in df.index:
        raw_asin = df.at[idx, 'ASIN']
        if pd.notna(raw_asin) and len(raw_asin) > 10 and raw_asin[10] == '-':
            # Extract the actual 10-char ASIN
            df.at[idx, 'ASIN'] = raw_asin[:10]
            # If SKU is empty, use the trailing part as SKU
            if not df.at[idx, 'SKU']:
                df.at[idx, 'SKU'] = raw_asin[11:].strip()

    df['PPC SALES'] = pd.to_numeric(df[sales_col], errors='coerce').fillna(0).astype(float)
    df['PPC Spend'] = pd.to_numeric(df[spend_col], errors='coerce').fillna(0).astype(float)

    # Group by ASIN across all campaigns (FBA, FBM, Legacy SKUs)
    if not df['ASIN'].ne("").any():
        return pd.DataFrame()

    df_ppc = df.groupby('ASIN', as_index=False)[['PPC SALES', 'PPC Spend']].sum()

    # Derived ACOS (as decimal 0.0–1.0+ range)
    df_ppc['PPC ACOS'] = df_ppc.apply(
        lambda x: x['PPC Spend'] / x['PPC SALES'] if x['PPC SALES'] > 0 else 0, axis=1
    )

    progress(f"✅ PPC Report mapped — {len(df_ppc)} unique ASINs with spend data.", 80)
    return df_ppc

def run_inventory_sync(asin_sku_list, progress_callback=None):
    """
    Full sync flow.
    asin_sku_list: list of (sku, asin) tuples — master source of truth
    """
    def progress(msg, pct):
        if progress_callback:
            progress_callback(msg, pct)

    progress("🔐 Authenticating with Amazon SP-API...", 5)
    
    # Concurrency: Start fetching the report (slow) and live inventory (fast)
    # Actually, to keep progress linear and safe, we will do Reports first, then Inventory
    
    excess_df = fetch_excess_inventory(progress_callback=progress_callback)
    
    # NEW: Fetch PPC Data
    ppc_df = fetch_ppc_performance(progress_callback=progress_callback)
    
    progress("🌐 Connecting to FBA Inventory API...", 80)
    all_items = fetch_all_inventory(progress_callback=progress_callback)

    progress("🔄 Filtering and aggregating by ASIN...", 88)

    asin_set = {asin.strip().upper() for _, asin in asin_sku_list}

    rows = []
    for item in all_items:
        asin = (item.get("asin") or "").strip().upper()
        if asin not in asin_set:
            continue

        details = item.get("inventoryDetails", {})
        reserved = details.get("reservedQuantity", {})

        fba_available = details.get("fulfillableQuantity", 0) or 0
        reserved_total = reserved.get("totalReservedQuantity", 0) or 0
        inbound_working = details.get("inboundWorkingQuantity", 0) or 0
        inbound_shipped = details.get("inboundShippedQuantity", 0) or 0
        inbound_receiving = details.get("inboundReceivingQuantity", 0) or 0
        inbound_total = inbound_working + inbound_shipped + inbound_receiving
        total_fba = fba_available + reserved_total + inbound_total

        rows.append({
            "ASIN": asin,
            "FBA Available": fba_available,
            "Reserved": reserved_total,
            "Inbound (Pending)": inbound_total,
            "Total FBA": total_fba,
        })

    live_df = pd.DataFrame(rows) if rows else pd.DataFrame(
        columns=["ASIN", "FBA Available", "Reserved", "Inbound (Pending)", "Total FBA"]
    )

    if not live_df.empty:
        live_df = live_df.groupby("ASIN", as_index=False).sum()
    else:
        live_df["ASIN"] = pd.Series(dtype=str)

    # Fetch Total Sales from Business Reports
    # biz_7d = fetch_business_report_sales(7, progress_callback)
    # biz_30d = fetch_business_report_sales(30, progress_callback)

    # Merge Excess Data (Includes Excess Units AND FBA Units Shipped 7D/30D)
    if not excess_df.empty:
        # Check if sales columns exist in excess_df
        cols_to_keep = ['ASIN', 'Excess Units']
        for col in ['Units Sold 7 Days', 'Units Sold 30 Days', '7 Day Sales', '30 Day Sales']:
            if col in excess_df.columns:
                cols_to_keep.append(col)
        
        excess_df_sub = excess_df[cols_to_keep]
        live_df = live_df.merge(excess_df_sub, on="ASIN", how="left")
        live_df["Excess Units"] = live_df["Excess Units"].fillna(0).astype(int)
        
        if 'Units Sold 7 Days' in live_df.columns:
            live_df["Units Sold 7 Days"] = live_df["Units Sold 7 Days"].fillna(0).astype(int)
        if 'Units Sold 30 Days' in live_df.columns:
            live_df["Units Sold 30 Days"] = live_df["Units Sold 30 Days"].fillna(0).astype(int)
    else:
        # Fallback to previous sync's excess data if API was throttled
        try:
            old_sync = pd.read_csv("data/last_sync.csv")
            cols_to_pull = ["ASIN", "Excess Units", "Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales"]
            actual_cols = [c for c in cols_to_pull if c in old_sync.columns]
            
            if len(actual_cols) > 1:
                old_excess = old_sync[actual_cols].drop_duplicates("ASIN")
                live_df = live_df.merge(old_excess, on="ASIN", how="left")
                if "Excess Units" in live_df.columns:
                    live_df["Excess Units"] = live_df["Excess Units"].fillna(0).astype(int)
                if "Units Sold 7 Days" in live_df.columns:
                    live_df["Units Sold 7 Days"] = live_df["Units Sold 7 Days"].fillna(0).astype(int)
                if "Units Sold 30 Days" in live_df.columns:
                    live_df["Units Sold 30 Days"] = live_df["Units Sold 30 Days"].fillna(0).astype(int)
            else:
                live_df["Excess Units"] = 0
        except Exception:
            live_df["Excess Units"] = 0
        
    live_df["Excess Flag"] = live_df["Excess Units"].apply(
        lambda x: "⚠️ YES" if x > 0 else "✅ NO"
    )
    
    # Merge Business Sales (Skipped due to throttling; using FBA Excess report instead)
    if 'Units Sold 7 Days' not in live_df.columns:
        live_df["Units Sold 7 Days"] = 0
        live_df["7 Day Sales"] = 0.0
    
    if 'Units Sold 30 Days' not in live_df.columns:
        live_df["Units Sold 30 Days"] = 0
        live_df["30 Day Sales"] = 0.0


    progress("🔗 Merging with master list (preserving all 96 ASINs)...", 92)

    master_df = pd.DataFrame(asin_sku_list, columns=["SKU", "ASIN"])
    master_df["SKU"] = master_df["SKU"].str.upper().str.strip()
    master_df["ASIN"] = master_df["ASIN"].str.upper().str.strip()
    master_df = master_df.drop_duplicates(subset=["SKU"], keep="first")

    merge_cols = ["ASIN", "FBA Available", "Reserved", "Inbound (Pending)", "Total FBA", "Excess Units", "Excess Flag", "Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales"]
    merge_cols = [c for c in merge_cols if c in live_df.columns]

    merged = master_df.merge(live_df[merge_cols], on="ASIN", how="left")

    # Missing FBA numbers become dashes.
    for col in ["FBA Available", "Reserved", "Inbound (Pending)", "Total FBA", "Excess Units"]:
        if col in merged.columns:
            merged[col] = merged[col].fillna("—")
            
    # MISSING SALES DATA CANNOT BE A DASH OR WE OVERWRITE WITH BLANKS!
    # If the report didn't contain an item, its sales were 0.
    for col in ["Units Sold 7 Days", "Units Sold 30 Days", "7 Day Sales", "30 Day Sales"]:
        if col in merged.columns:
            merged[col] = merged[col].fillna(0)
            
    if "Excess Flag" in merged.columns:
        merged["Excess Flag"] = merged["Excess Flag"].fillna("N/A")

    # NEW: Merge PPC Data by ASIN
    if not ppc_df.empty:
        # Match purely on ASIN to aggregate all SKUs under a single product
        ppc_df['ASIN'] = ppc_df['ASIN'].astype(str).str.upper().str.strip()
        merged = merged.merge(ppc_df[['ASIN', 'PPC SALES', 'PPC Spend', 'PPC ACOS']], on="ASIN", how="left")
    
    # Ensure PPC columns exist and are numeric
    for col in ["PPC SALES", "PPC Spend", "PPC ACOS"]:
        if col not in merged.columns:
            merged[col] = 0
        merged[col] = pd.to_numeric(merged[col], errors="coerce").fillna(0)

    matched = live_df["ASIN"].isin(master_df["ASIN"]).sum()
    progress(f"✅ Sync complete — {matched}/{len(master_df)} ASINs matched in Amazon data.", 100)
    return merged


# --- CLI test mode ---
if __name__ == "__main__":
    import openpyxl
    wb = openpyxl.load_workbook("/app/targets_source.xlsx", read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(min_row=3, max_row=200, values_only=True))
    pairs = [(r[0], r[1]) for r in rows
             if r[0] and isinstance(r[0], str) and r[0] != "SKU"
             and r[1] and isinstance(r[1], str)]

    seen = set()
    unique_pairs = []
    for p in pairs:
        if p[0] not in seen:
            seen.add(p[0])
            unique_pairs.append(p)

    print(f"Loaded {len(unique_pairs)} unique SKU/ASIN pairs")

    def cb(msg, pct):
        print(f"[{pct:3d}%] {msg}")

    result = run_inventory_sync(unique_pairs, progress_callback=cb)
    print(result.to_string())

    os.makedirs("/app/data", exist_ok=True)
    ts = int(time.time())
    out_path = f"/app/data/inventory_sync_{ts}.csv"
    result.to_csv(out_path, index=False)
    print(f"\nSaved {len(result)} rows → {out_path}")
