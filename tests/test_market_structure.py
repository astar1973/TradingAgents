import unittest

from xauusd_app.main import analyze_structure


class StructureEventTests(unittest.TestCase):
    def make_frame(self, last_close: float):
        import pandas as pd
        rows = []
        # A confirmed high pivot (unique high), then price consolidates below it.
        highs = [10, 11, 12, 14, 12, 11, 12, 11, 10, 11, 10, 11, 10, 11, 10]
        lows  = [8,  9,  9, 10,  9,  8,  9,  8,  7,  8,  7,  8,  7,  8,  7]
        closes= [9, 10, 11, 13, 11, 10, 11, 10,  9, 10,  9, 10,  9, 10, last_close]
        for i, (h, l, cl) in enumerate(zip(highs, lows, closes)):
            op = min(cl, l + 0.5)
            rows.append({"open": op, "high": h, "low": l, "close": cl,
                         "ema20": 10.0, "ema50": 9.0, "rsi": 50.0, "atr": 1.0})
        return pd.DataFrame(rows)

    def test_no_repeated_break_after_cross(self):
        # The penultimate close is already above the confirmed pivot; this candle is not a new event.
        frame = self.make_frame(15.0)
        frame.loc[frame.index[-2], "close"] = 15.0
        frame.loc[frame.index[-2], "high"] = 16.0
        result = analyze_structure(frame)
        self.assertNotIn(result["latest_structure_event"], ("Bullish BOS", "Bullish CHOCH"))


    def test_fresh_close_cross_is_reported(self):
        result = analyze_structure(self.make_frame(15.0))
        self.assertIn(result["latest_structure_event"], ("Bullish BOS", "Bullish CHOCH"))

    def test_no_break_when_still_below(self):
        result = analyze_structure(self.make_frame(10.5))
        self.assertEqual(result["latest_structure_event"], "No fresh break")


if __name__ == "__main__":
    unittest.main()
