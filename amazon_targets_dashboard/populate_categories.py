import pandas as pd
import sqlite3
import re

# Raw data from user
raw_skus = """
BX08-0290
BX08-4013
BX08-4015
BX08-4016
BX08-4019
BX08-4024
BX08-4031
BX08-4032
BX08-4033
BX08-4034
BX08-4041
BX08-4042
BX08-4043
ET08-8001
ET08-8002
ET08-8003
ET08-8012
ET08-8026
ET08-8040
ET08-8046
ET08-8056
ET08-8073
ET08-8094
ET08-8100
ET08-8110
ET08-8111
ET08-8126
ET08-8156
ET08-8233
ET08-8321
FT08-1101
FT08-1102
FT08-1107
GB-0006
GB-0020
GB-0021
GB-0022
GB-0023
HT-0144
HT-0145
HT-0540
HT-0541
HT08-0027
HT08-0028
HT08-0202
HT08-0203
HT08-0205
HT08-0208
HT08-0210
HT08-0223
HT08-0224
HT08-0230
HT08-0236
HT08-0240
HT08-0241
HT08-0242
HT08-0243
HT08-0244
HT08-0245
HT08-0246
HT08-0247
HT08-0249
HT08-0250
HT08-0251
HT08-0261
HT08-0262
HT08-0263
HT08-0264
HT08-0273
HT08-0274
HT08-0275
HT08-0291
HT08-0292
HT08-0293
HT08-0296
HT08-0297
HT08-0298
HT08-0303
HT08-0304
HT08-0305
HT08-0307
HT08-0536
HT08-0553
HT08-1599
HT08-1600
HT08-1601
HT-1801
HT-1821
HT-6020
LT08-5002
LT08-5003
LT08-5004
PT08-0101
PT08-0102
PT08-0143
PT08-0144
PT08-0148
PT08-0153
PT08-0163
PT08-0164
PT08-0168
PT08-0170
PT08-0171
PT08-0172
PT08-0179
PT08-0603
PT08-0604
PT08-0605
PT08-0606
PT08-0608
PT08-0609
PT08-0610
PT08-0650
PT08-1006
PT08-1007
PT08-1103
PT08-1505
PT08-1603
PT08-1610
PT08-1707
PT08-1708
PT08-1711
PT08-1712
PT08-1716
PT08-1717
PT08-1720
PT08-1721
PT08-1730
PT08-1731
PT08-1732
PT08-1733
PT08-1734
PT08-1735
PT08-1736
PT08-1761
PT08-1762
PT08-1763
PT08-1771
PT08-1772
PT08-1773
PT08-1781
PT08-1782
PT08-1783
PT08-1850
PT08-1851
PT08-1852
PT08-1853
PT08-1854
PT08-1855
PT08-1856
PT08-1857
PT08-1900
PT08-1901
PT08-1906
PT08-2100
PT08-2125
PT08-2150
PT08-2400
PT08-2413
PT08-2414
PT08-2418
PT08-2600
PT08-2613
PT08-2614
PT08-2618
PT08-2700
PT08-2708
PT08-2710
PT08-2712
PT08-LVLP_Bundle
VT08-3329
VT08-3330
VT08-3341
VT08-3346
VT08-3347
VT08-3349
VT08-3351
VT08-3352
VT08-3353
VT08-3358
VT08-3363
VT08-3370
VT08-3371
VT08-3372
VT08-3373
VT08-3374
VT08-3375
VT08-3376
VT08-3381
VT08-3434
VT08-3436
VT08-3438
VT08-3442
VT08-3443
VT08-3638
VT08-3657
VT08-9001
PT08-0603-2
PT08-0604-2
PT08-0605-2
PT08-0606-2
PT08-0608-2
PT08-0610-2
"""

raw_cats = """
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Storage
Ratchet
Ratchet
Ratchet
Ratchet
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Socket Set
Shears Loppers
Shears Loppers
Shears Loppers
Gas Burner
Gas Burner
Gas Burner
Gas Burner
Gas Burner
Pliers
Pliers
Multitool
Multitool
Caulk Guns
Caulk Guns
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Hammers
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Axes and Mauls
Mattocks
Mattocks
Mattocks
Mattocks
Knife and Sharpener
Knife and Sharpener
Lug Wrench
Lug Wrench
Lug Wrench
Hex Keys
Hex Keys
Clamps
Ladder
Ladder
Ladder
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Mattocks
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Foam Guns
Foam Guns
Foam Guns
Foam Guns
Foam Guns
Foam Guns
Foam Guns
Foam Guns
Palm Sanders
Palm Sanders
Air Tool Impact Wrench
Paint Guns and Accessories
Air Tool Impact Stapler
Air Tool Impact Stapler
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Hoses
Air Splitters
Air Splitters
Air Splitters
Air Splitters
Air Splitters
Air Splitters
Air Splitters
Air Splitters
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Paint Guns and Accessories
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
Screwdrivers
"""

skus = [s.strip() for s in raw_skus.split('\n') if s.strip()]
# Handle the combined lines in raw_cats like "Paint Guns and AccessoriesPaint Guns and Accessories"
cats_split = raw_cats.replace("Paint Guns and AccessoriesPaint Guns and Accessories", "Paint Guns and Accessories\nPaint Guns and Accessories").split('\n')
cats = [c.strip() for c in cats_split if c.strip()]

print(f"Parsed {len(skus)} SKUs and {len(cats)} Categories.")

# Check for length mismatch
min_len = min(len(skus), len(cats))
if len(skus) != len(cats):
    print(f"Warning: Mismatch! {len(skus)} SKUs vs {len(cats)} Categories. Truncating to {min_len}.")

# Load overrides DB
DB_PATH = "data/overrides.db"
conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

# Ensure product_category column exists
try:
    c.execute("ALTER TABLE overrides ADD COLUMN product_category TEXT")
except sqlite3.OperationalError:
    pass # Column likely exists

updates = 0
for i in range(min_len):
    sku = skus[i]
    category = cats[i]
    
    # Upsert logic
    c.execute("SELECT sku FROM overrides WHERE sku=?", (sku,))
    if c.fetchone():
        c.execute("UPDATE overrides SET product_category=? WHERE sku=?", (category, sku))
    else:
        c.execute("INSERT INTO overrides (sku, product_category) VALUES (?, ?)", (sku, category))
    updates += 1

conn.commit()
conn.close()

print(f"Successfully populated {updates} categories into overrides.db")
