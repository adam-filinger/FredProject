import unittest
import os
import sys
import tempfile
import pandas as pd
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
import db
import trades
import execution


class TestExecutionModule(unittest.TestCase):
    def setUp(self):
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.temp_db.close()
        self.orig_db_file = db.DB_FILE
        db.DB_FILE = self.temp_db.name
        db.init_all_tables()

        # Seed test stocks in watchlist
        conn = db.get_conn()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO stock (name, currency, ticker, last_updated) VALUES (?, ?, ?, ?)",
            ("Apple Inc.", "USD", "AAPL", "2026-10-16T00:00:00Z"),
        )
        cur.execute(
            "INSERT INTO stock (name, currency, ticker, last_updated) VALUES (?, ?, ?, ?)",
            ("Microsoft Corp.", "USD", "MSFT", "2026-10-16T00:00:00Z"),
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        db.DB_FILE = self.orig_db_file
        if os.path.exists(self.temp_db.name):
            os.remove(self.temp_db.name)

    @patch("execution._fetch_live_price")
    def test_execute_trades_budget_zero_redistributes_funds(self, mock_price):
        # Mock live prices: AAPL = 100, MSFT = 50
        mock_price.side_effect = lambda ticker: 100.0 if ticker == "AAPL" else 50.0

        # Step 1: Pre-existing holding in AAPL (10 shares @ $100)
        trades.record_order("AAPL", "BUY", quantity=10.0, price=100.0)

        # Signals: SELL AAPL, BUY MSFT
        signals = pd.DataFrame([
            {"ticker": "AAPL", "signal": "SELL"},
            {"ticker": "MSFT", "signal": "BUY"},
        ])

        # Execute with budget = 0
        res = execution.execute_trades(signals, budget=0.0, sell_fraction=0.5, verbose=False)

        # SELL AAPL: 5 shares @ $100 -> $500 freed
        self.assertEqual(len(res["executed_sells"]), 1)
        self.assertEqual(res["executed_sells"][0]["ticker"], "AAPL")
        self.assertAlmostEqual(res["freed_funds"], 500.0, places=2)

        # BUY MSFT: $500 freed redistributed to MSFT @ $50/share -> 10 shares bought
        self.assertEqual(len(res["executed_buys"]), 1)
        self.assertEqual(res["executed_buys"][0]["ticker"], "MSFT")
        self.assertAlmostEqual(res["executed_buys"][0]["allocated"], 500.0, places=2)

        # Verify in executed_orders table
        msft_orders = trades.load("MSFT")
        self.assertEqual(len(msft_orders), 1)
        self.assertEqual(msft_orders.iloc[0]["side"], "BUY")
        self.assertAlmostEqual(msft_orders.iloc[0]["quantity"], 10.0, places=2)

    @patch("execution._fetch_live_price")
    def test_execute_trades_budget_zero_no_open_positions(self, mock_price):
        mock_price.side_effect = lambda ticker: 100.0

        # No existing holdings
        signals = pd.DataFrame([
            {"ticker": "AAPL", "signal": "SELL"},
            {"ticker": "MSFT", "signal": "BUY"},
        ])

        # Execute with budget = 0: no positions to sell, so $0 freed -> 0 bought
        res = execution.execute_trades(signals, budget=0.0, verbose=False)
        self.assertEqual(len(res["executed_sells"]), 0)
        self.assertEqual(len(res["executed_buys"]), 0)
        self.assertEqual(res["freed_funds"], 0.0)

    @patch("execution._fetch_live_price")
    def test_execute_trades_positive_budget(self, mock_price):
        mock_price.side_effect = lambda ticker: 50.0

        signals = pd.DataFrame([
            {"ticker": "MSFT", "signal": "BUY"},
        ])

        res = execution.execute_trades(signals, budget=500.0, verbose=False)
        self.assertEqual(len(res["executed_buys"]), 1)
        self.assertAlmostEqual(res["executed_buys"][0]["allocated"], 500.0, places=2)

        orders = trades.load("MSFT")
        self.assertEqual(len(orders), 1)
        self.assertAlmostEqual(orders.iloc[0]["quantity"], 10.0, places=2)


if __name__ == "__main__":
    unittest.main()
