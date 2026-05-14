"""Create sales.db and populate it with sample sales data.

Run once before starting the MCP server:

    python seed_data.py

Safe to re-run: it drops and recreates the table so the dataset stays
deterministic for demos and Inspector testing.
"""

import db

SAMPLE_ROWS = [
    # region, quarter, product, revenue, units_sold
    ("North", "Q1", "Widget A", 12000.0, 240),
    ("North", "Q2", "Widget A", 15500.0, 310),
    ("North", "Q3", "Widget A", 18200.0, 364),
    ("North", "Q1", "Widget B", 8400.0, 120),
    ("North", "Q3", "Gadget X", 22100.0, 221),
    ("South", "Q1", "Widget A", 9800.0, 196),
    ("South", "Q2", "Widget B", 11300.0, 161),
    ("South", "Q3", "Widget B", 13750.0, 196),
    ("South", "Q2", "Gadget X", 19400.0, 194),
    ("East", "Q1", "Widget A", 7600.0, 152),
    ("East", "Q2", "Widget A", 8900.0, 178),
    ("East", "Q3", "Gadget X", 16500.0, 165),
    ("East", "Q4", "Widget B", 10200.0, 145),
    ("West", "Q1", "Gadget X", 25300.0, 253),
    ("West", "Q2", "Gadget X", 27800.0, 278),
    ("West", "Q3", "Widget A", 14100.0, 282),
    ("West", "Q4", "Widget B", 9500.0, 135),
    ("West", "Q4", "Gadget X", 31200.0, 312),
]


def main() -> None:
    # Recreate the table from scratch for a deterministic dataset.
    with db._connect() as conn:
        conn.execute("DROP TABLE IF EXISTS sales")
    db.init_db()

    for region, quarter, product, revenue, units_sold in SAMPLE_ROWS:
        db.insert_sale(region, quarter, product, revenue, units_sold)

    print(f"Seeded {db.count_rows()} rows into {db.DB_PATH}")


if __name__ == "__main__":
    main()
