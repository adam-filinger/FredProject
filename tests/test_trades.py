import unittest
import os
import sys
import tempfile
import sqlite3
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
import db
import trades


class TestTradesPnlPct(unittest.TestCase):
    def setUp(self):
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        self.orig_db_file = db.DB_FILE
        db.DB_FILE = self.temp_db.name
        db.init_all_tables()

        # Seed a test stock
        conn = db.get_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO stock (name, currency, ticker, last_updated) VALUES (?, ?, ?, ?)",
            ("Apple Inc.", "USD", "AAPL", "2026-10-16T00:00:00Z"),
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        db.DB_FILE = self.orig_db_file
        if os.path.exists(self.temp_db.name):
            os.remove(self.temp_db.name)

    def test_fifo_pnl_buy_only(self):
        # 10 shares @ $100 with $2 fee -> cost_per_share = $100.20
        orders = pd.DataFrame([
            {"side": "BUY", "quantity": 10.0, "price": 100.0, "fee": 2.0}
        ])
        res = trades._fifo_pnl(orders)
        self.assertEqual(res["realised_pnl"], 0.0)
        self.assertEqual(res["realised_pnl_pct"], 0.0)
        self.assertEqual(res["total_open_qty"], 10.0)
        self.assertAlmostEqual(res["avg_cost"], 100.20, places=2)
        self.assertEqual(res["realised_cost"], 0.0)

    def test_fifo_pnl_partial_sell_gain(self):
        # Lot 1: BUY 10 @ $100 (fee $0) -> cost basis $1000
        # Lot 2: SELL 5 @ $120 (fee $0) -> proceeds $600
        # Matched cost: 5 * 100 = $500, realised P&L = +$100, return = +20%
        orders = pd.DataFrame([
            {"side": "BUY", "quantity": 10.0, "price": 100.0, "fee": 0.0},
            {"side": "SELL", "quantity": 5.0, "price": 120.0, "fee": 0.0},
        ])
        res = trades._fifo_pnl(orders)
        self.assertAlmostEqual(res["realised_pnl"], 100.0, places=2)
        self.assertAlmostEqual(res["realised_cost"], 500.0, places=2)
        self.assertAlmostEqual(res["realised_pnl_pct"], 20.0, places=2)
        self.assertAlmostEqual(res["total_open_qty"], 5.0, places=2)
        self.assertAlmostEqual(res["avg_cost"], 100.0, places=2)

    def test_fifo_pnl_multi_lot_with_fees(self):
        # Spec / Theoretical FIFO example:
        # Lot 1: BUY 10 @ $150, fee $1.00 -> cost/sh = 150.10
        # Lot 2: BUY 5 @ $160, fee $0.50 -> cost/sh = 160.10
        # Lot 3: SELL 12 @ $170, fee $1.20 -> proceeds/sh = 169.90
        # Matched:
        #   10 sh from Lot 1: 10 * (169.90 - 150.10) = +198.00 (cost: 1501.00)
        #   2 sh from Lot 2: 2 * (169.90 - 160.10) = +19.60 (cost: 320.20)
        # Total realised P&L: 198.00 + 19.60 = 217.60
        # Total realised cost: 1501.00 + 320.20 = 1821.20
        # Realised %: 217.60 / 1821.20 * 100 ≈ 11.9482%
        orders = pd.DataFrame([
            {"side": "BUY", "quantity": 10.0, "price": 150.0, "fee": 1.00},
            {"side": "BUY", "quantity": 5.0, "price": 160.0, "fee": 0.50},
            {"side": "SELL", "quantity": 12.0, "price": 170.0, "fee": 1.20},
        ])
        res = trades._fifo_pnl(orders)
        self.assertAlmostEqual(res["realised_pnl"], 217.60, places=2)
        self.assertAlmostEqual(res["realised_cost"], 1821.20, places=2)
        self.assertAlmostEqual(res["realised_pnl_pct"], (217.60 / 1821.20) * 100, places=2)
        self.assertAlmostEqual(res["total_open_qty"], 3.0, places=2)
        self.assertAlmostEqual(res["avg_cost"], 160.10, places=2)

    def test_pnl_all_percentages(self):
        # Record BUY 10 shares @ $100
        trades.record_order("AAPL", "BUY", quantity=10.0, price=100.0, fee=0.0)
        # Record SELL 5 shares @ $120
        trades.record_order("AAPL", "SELL", quantity=5.0, price=120.0, fee=0.0)

        # Non-live price test
        df_non_live = trades.pnl_all(use_live_prices=False)
        self.assertIn("AAPL", df_non_live.index)
        row = df_non_live.loc["AAPL"]
        self.assertAlmostEqual(row["realised_pnl"], 100.0, places=2)
        self.assertAlmostEqual(row["realised_pnl_pct"], 20.0, places=2)
        self.assertTrue(pd.isna(row["unrealised_pnl_pct"]))

        # Seed price_data for mark-to-market
        conn = db.get_conn()
        cur = conn.cursor()
        stock_id = cur.execute("SELECT ID FROM stock WHERE ticker = 'AAPL'").fetchone()[0]
        # Current price $140.00 (14000 cents)
        cur.execute(
            "INSERT INTO price_data (stock_id, time, price) VALUES (?, ?, ?)",
            (stock_id, "2026-10-16T12:00:00Z", 14000),
        )
        conn.commit()
        conn.close()

        df_live = trades.pnl_all(use_live_prices=True)
        row_live = df_live.loc["AAPL"]
        # Open qty: 5, avg_cost: 100, total_invested: 500
        # Current price: 140, market_value: 700
        # Unrealised P&L: 700 - 500 = 200
        # Unrealised %: 200 / 500 * 100 = 40.0%
        # Total P&L: 100 (realised) + 200 (unrealised) = 300
        # Total capital deployed: 500 (realised_cost) + 500 (total_invested) = 1000
        # Total %: 300 / 1000 * 100 = 30.0%
        self.assertAlmostEqual(row_live["unrealised_pnl"], 200.0, places=2)
        self.assertAlmostEqual(row_live["unrealised_pnl_pct"], 40.0, places=2)
        self.assertAlmostEqual(row_live["total_pnl"], 300.0, places=2)
        self.assertAlmostEqual(row_live["total_pnl_pct"], 30.0, places=2)


if __name__ == "__main__":
    unittest.main()
