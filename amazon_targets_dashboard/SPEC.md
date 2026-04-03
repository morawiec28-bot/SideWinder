# SPEC.md - Amazon Targets Dashboard

## 1. Project Goal
Automate the "Targets" Excel sheet by migrating it to a Streamlit-based web dashboard. The application will synchronize live Amazon SP-API telemetry with manual human overrides to provide a 360-degree view of ASIN performance.

## 2. Technical Stack
- **Framework**: Streamlit (Web UI)
- **Data Engine**: Pandas (In-memory aggregation)
- **Persistence**: SQLite (Manual overrides/judgment)
- **Connectivity**: `python-amazon-sp-api` (LWA Authentication)
- **Deployment**: Docker + Tailscale (Secure mobile access)

## 3. Data Integration Schema

### A. SP-API Endpoints (2026 Baseline)
- **Inventory**: `FBA Inventory API` (`getInventorySummaries`) & `GET_AFN_INVENTORY_DATA`.
- **Sales & Velocity**: `GET_SALES_AND_TRAFFIC_REPORT` (SKU granularity, 7d and 30d windows).
- **Advertising**: `Advertising API` (Sponsored Products performance by ASIN/SKU).

### B. Baseline Workbook Ingestion
- Ingest `targets_source.xlsx` (Sheet: `Targets`) to initialize the SKU/ASIN master list and historical markers.

### C. Manual Overrides & Financials (Persistent State)
Fields stored in SQLite (`overrides` table) that survive API refreshes:
- `Monthly Unit Volume` (Col 10)
- `@ Warehouse` (Col 2)
- `Assigned Problematic?` (Col 21)
- `COGS per unit` (New)
- `Product Category` (New)

### D. Competitor Intelligence (Proposed Table: `competitors`)
Tracking external threats per SKU/ASIN:
- `Competitor ASIN`
- `Competitor Title`
- `Competitor SEO / Keywords`
- `Competitor BSR (Best Sellers Rank)`

## 4. Logical Heuristics (Formulas)
- **Avg Projector**: `(((7d_units / 7) + (30d_units / 30)) / 2) * 31`
- **PPC dependency**: `ppc_sales / (30d_sales + ppc_sales)`
- **ABC Pareto Class**: Classification based on 30-day revenue contribution (A=Top 70%, B=Next 20%, C=Bottom 10%).
- **Recommendations**: Automated triage based on stock depth, PPC efficiency, and excess flags.

## 5. Security & Isolation
- **Credentials**: `.env` (Client ID, Secret, Refresh Token).
- **Access**: Restricted to Tailscale VPN (Rule 14).
- **Environment**: Isolated container with Docker socket access for Tailscale bridging (Rule 13).

## 6. Development Milestones
1. **M1**: SP-API Authentication & SKU Discovery.
2. **M2**: Automated Ingestion (Sales/Inventory) & SQLite Override Logic.
3. **M3**: UI/UX Development (Interactive Table & KPI Cards).
4. **M4**: Recommendations Engine & Docker Packaging.
