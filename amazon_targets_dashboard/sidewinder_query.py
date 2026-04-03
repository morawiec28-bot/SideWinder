import pandas as pd

def query_sku(target_sku):
    try:
        df = pd.read_excel('targets_source.xlsx', sheet_name='Targets', skiprows=2)
        df = df.dropna(subset=['SKU'])
        sku_data = df[df['SKU'] == target_sku]
        
        if sku_data.empty:
            print(f">>> ERROR: SKU {target_sku} NOT FOUND IN TELEMETRY <<<")
            return
            
        row = sku_data.iloc[0]
        
        total_fba = pd.to_numeric(row.get('Units Available', 0), errors='coerce') + pd.to_numeric(row.get('Units Pending', 0), errors='coerce')
        units_7d = pd.to_numeric(row.get('Units Sold 7 Days', 0), errors='coerce')
        units_30d = pd.to_numeric(row.get('Units Sold 30 Days', 0), errors='coerce')
        
        # Avoid NaN math errors
        total_fba = total_fba if pd.notna(total_fba) else 0
        units_7d = units_7d if pd.notna(units_7d) else 0
        units_30d = units_30d if pd.notna(units_30d) else 0
        
        avg_proj = (((units_7d/7) + (units_30d/30))/2)*31
        
        print(f">>> SIDEWINDER TELEMETRY REPORT: {target_sku} <<<")
        print(f"ASIN: {row.get('ASIN', 'N/A')}")
        print("\n[INVENTORY METRICS]")
        print(f"- @ Warehouse: {row.get('@ Warehouse', 0)}")
        print(f"- FBA Available: {row.get('Units Available', 0)}")
        print(f"- FBA Pending: {row.get('Units Pending', 0)}")
        print(f"- Total FBA: {total_fba}")
        print(f"- Excess Units: {row.get('Excess Units', 0)}")
        
        print("\n[VOLUME & SALES METRICS]")
        print(f"- Units Sold (7 Days): {units_7d}")
        print(f"- Units Sold (30 Days): {units_30d}")
        print(f"- Avg Projector (Calculated Velocity): {avg_proj:.1f} units/mo")
        print(f"- Monthly Unit Vol (Manual): {row.get('Monthly Unit Volume', 0)}")
        
        sales_30 = pd.to_numeric(row.get('30 Day Sales', 0), errors='coerce')
        ppc_sales = pd.to_numeric(row.get('PPC SALES', 0), errors='coerce')
        sales_30 = sales_30 if pd.notna(sales_30) else 0
        ppc_sales = ppc_sales if pd.notna(ppc_sales) else 0
        
        print(f"- 30 Day Sales: ${sales_30:,.2f}")
        print(f"- PPC Sales (30d): ${ppc_sales:,.2f}")
        
        acos = row.get('PPC ACOS', None)
        if pd.notna(acos) and isinstance(acos, (int, float)):
            print(f"- PPC ACoS: {acos*100:.1f}%")
        else:
            print("- PPC ACoS: N/A")
            
        print("\n[SIDEWINDER INSIGHT]")
        if total_fba < (avg_proj * 0.5):
            print("🚨 URGENT STOCKOUT RISK: FBA inventory cannot sustain 15 days of current velocity.")
        elif total_fba > (avg_proj * 3) and total_fba > 50:
            print("⚠️ OVERSTOCK WARNING: FBA inventory exceeds 90 days of current velocity.")
        elif avg_proj == 0 and total_fba > 0:
            print("💀 DEAD STOCK: Zero sales velocity detected with units sitting in FBA. Liquidate.")
        else:
            print("✅ OPTIMAL: Inventory levels are balanced against current sales velocity.")

    except Exception as e:
        print(f">>> CRITICAL ERROR PROCESSING TELEMETRY: {e} <<<")

if __name__ == '__main__':
    query_sku('HT08-0261')
