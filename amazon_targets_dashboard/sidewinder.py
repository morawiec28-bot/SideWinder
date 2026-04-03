import pandas as pd
import sqlite3

def run_sidewinder_analysis():
    print(">>> SIDEWINDER INITIALIZATION SEQUENCE COMPLETED <<<")
    print(">>> COMMENCING 360-DEGREE ASIN TELEMETRY SCAN <<<\n")
    
    try:
        df = pd.read_excel("targets_source.xlsx", sheet_name="Targets", skiprows=2)
        df = df.dropna(subset=['SKU', 'ASIN'])
        
        # Heuristics computation
        df['Total FBA'] = df['Units Available'].fillna(0) + df['Units Pending'].fillna(0)
        df['Avg Projector'] = (((df['Units Sold 7 Days'].fillna(0)/7) + (df['Units Sold 30 Days'].fillna(0)/30))/2)*31
        
        # 1. Stockout Risk
        stockout_risk = df[df['Total FBA'] < (df['Avg Projector'] * 0.5)]
        
        # 2. Excess Inventory (using existing flag or units > 50)
        excess = df[df['Excess Units'] > 50]
        
        # 3. High PPC Reliance
        df['PPC Sales'] = pd.to_numeric(df['PPC SALES'], errors='coerce').fillna(0)
        df['30 Day Sales'] = pd.to_numeric(df['30 Day Sales'], errors='coerce').fillna(0)
        df['Ad Reliance'] = df['PPC Sales'] / (df['30 Day Sales'] + df['PPC Sales'] + 0.0001)
        high_ad = df[df['Ad Reliance'] > 0.5]
        
        print(f"Total Active ASINs Scanned: {len(df)}")
        print(f"Total 30-Day Sales Velocity: ${df['30 Day Sales'].sum():,.2f}")
        print("\n[CRITICAL TRIAGE RECOMMENDATIONS]")
        print(f"- {len(stockout_risk)} ASINs flagged for severe STOCKOUT RISK (< 50% of monthly velocity on hand).")
        print(f"- {len(excess)} ASINs flagged with significant EXCESS INVENTORY (> 50 units).")
        print(f"- {len(high_ad)} ASINs showing HIGH AD RELIANCE (> 50% of sales driven by PPC).")
        
        print("\n[IMMEDIATE ACTION ITEMS]")
        if len(stockout_risk) > 0:
            top_stockout = stockout_risk.sort_values(by='Avg Projector', ascending=False).head(1).iloc[0]
            print(f"-> URGENT REORDER: SKU {top_stockout['SKU']} (Velocity: {top_stockout['Avg Projector']:.0f}/mo, On-hand: {top_stockout['Total FBA']:.0f})")
        
        if len(excess) > 0:
            top_excess = excess.sort_values(by='Excess Units', ascending=False).head(1).iloc[0]
            print(f"-> LIQUIDATE / DEAL: SKU {top_excess['SKU']} (Excess Units: {top_excess['Excess Units']:.0f})")
            
        print("\n>>> ANALYSIS COMPLETE. STANDING BY FOR SP-API ORCHESTRATION DIRECTIVES. <<<")
        
    except Exception as e:
        print(f"ERROR reading telemetry: {e}")

if __name__ == "__main__":
    run_sidewinder_analysis()
