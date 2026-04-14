import os
import sqlite3
import time
import pandas as pd
from dotenv import load_dotenv
from sp_api.api import Products
from sp_api.base import Marketplaces

load_dotenv()

CREDS = {
    "lwa_app_id": os.getenv("SP_CLIENT_ID"),
    "lwa_client_secret": os.getenv("SP_CLIENT_SECRET"),
    "refresh_token": os.getenv("SP_REFRESH_TOKEN"),
}

DB_PATH = "data/overrides.db"

def get_tracked_asins():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT DISTINCT comp_asin FROM competitors")
    asins = [r[0] for r in c.fetchall() if r[0]]
    conn.close()
    return asins

def get_our_sku_asin_pairs():
    if not os.path.exists("data/targets_source.xlsx"):
        return []
    df = pd.read_excel("data/targets_source.xlsx", sheet_name="Targets", skiprows=2)
    df['SKU'] = df['SKU'].astype(str).str.strip()
    df['ASIN'] = df['ASIN'].astype(str).str.strip()
    df = df.dropna(subset=['SKU', 'ASIN'])
    df = df[df['SKU'] != 'SKU']
    pairs = list(zip(df['SKU'], df['ASIN']))
    seen = set()
    unique_pairs = []
    for sku, asin in pairs:
        if sku not in seen and sku not in ('nan', ''):
            seen.add(sku)
            unique_pairs.append((sku, asin))
    return unique_pairs

def extract_product_data(item):
    """Extract Buy Box price and Sales Rank data."""
    product = item.get("Product", {})
    comp_pricing = product.get("CompetitivePricing", {})
    comp_prices = comp_pricing.get("CompetitivePrices", [])
    
    bb_price = 0.0
    reg_price = 0.0
    
    for cp in comp_prices:
        if cp.get("CompetitivePriceId") == "1":
            price_data = cp.get("Price", {})
            sale_p = price_data.get("SalePrice", {}).get("Amount")
            landed_p = price_data.get("LandedPrice", {}).get("Amount")
            listing_p = price_data.get("ListingPrice", {}).get("Amount")
            bb_price = float(sale_p or landed_p or listing_p or 0)
            reg_price = float(price_data.get("RegularPrice", {}).get("Amount") or 0)
            break
            
    # Extract Ranks
    ranks = product.get("SalesRankings", [])
    main_rank = 0
    main_cat = "Unknown"
    
    if ranks:
        # Usually the first rank is the main category
        main_rank = int(ranks[0].get("Rank", 0))
        main_cat = ranks[0].get("ProductCategoryId", "Unknown")
        
    return bb_price, reg_price, main_rank, main_cat

def update_competitor_prices(asin_data):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    for asin, data in asin_data.items():
        c.execute("""
            UPDATE competitors 
            SET buy_box_price = ?, regular_price = ?, sales_rank = ?, category = ?, last_updated = CURRENT_TIMESTAMP 
            WHERE comp_asin = ?
        """, (data['buy_box_price'], data['regular_price'], data['rank'], data['cat'], asin))
    
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT OR REPLACE INTO system_meta (key, value) VALUES ('amraam_last_engaged', ?)", (now,))
    conn.commit()
    conn.close()

def update_our_prices(sku_price_map):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    for sku, data in sku_price_map.items():
        c.execute("""
            INSERT OR REPLACE INTO our_live_prices (sku, asin, current_price, sales_rank, category, last_updated)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (sku, data['asin'], data['price'], data['rank'], data['cat']))
    conn.commit()
    conn.close()

def fetch_data_batched(api, asins, batch_size=10, sleep_sec=5):
    results = {}
    for i in range(0, len(asins), batch_size):
        batch = asins[i:i+batch_size]
        try:
            resp = api.get_competitive_pricing_for_asins(batch)
            for item in resp.payload:
                asin = item.get("ASIN")
                bb, reg, rank, cat = extract_product_data(item)
                results[asin] = {'buy_box_price': bb, 'regular_price': reg, 'rank': rank, 'cat': cat}
        except Exception as e:
            print(f"Error fetching batch {batch}: {e}")
        time.sleep(sleep_sec)
    return results

def run_competitor_sync():
    api = Products(credentials=CREDS, marketplace=Marketplaces.US)

    comp_asins = get_tracked_asins()
    if comp_asins:
        print(f"Syncing {len(comp_asins)} competitor ASINs...")
        comp_data = fetch_data_batched(api, comp_asins)
        update_competitor_prices(comp_data)
        print("Competitor sync complete.")

    our_pairs = get_our_sku_asin_pairs()
    if our_pairs:
        print(f"Syncing {len(our_pairs)} OUR SKUs...")
        our_asins = [asin for _, asin in our_pairs]
        asin_to_sku = {asin: sku for sku, asin in our_pairs}
        our_price_data = fetch_data_batched(api, our_asins)
        
        sku_price_map = {}
        for asin, data in our_price_data.items():
            sku = asin_to_sku.get(asin)
            if sku:
                sku_price_map[sku] = {'asin': asin, 'price': data['buy_box_price'], 'rank': data['rank'], 'cat': data['cat']}
        
        update_our_prices(sku_price_map)
        print("Our sync complete.")

if __name__ == "__main__":
    run_competitor_sync()
