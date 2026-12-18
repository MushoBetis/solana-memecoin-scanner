import unittest
import time
import numpy as np
import pandas as pd

from scanner import technical_signals as ts


def candles(count, interval_seconds, end_ts=None):
    if count == 0:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    if end_ts is None:
        end_ts = int(time.time()) - 120
    end_ts = (end_ts // interval_seconds) * interval_seconds
    start = end_ts - count * interval_seconds
    rows = []
    for i in range(count):
        close = 1.0 + i * 0.0001
        rows.append({
            "ts": start + i * interval_seconds,
            "open": close,
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
            "volume": 100.0 + i,
        })
    return pd.DataFrame(rows)


class TimeframeRouteTests(unittest.TestCase):
    def test_primary_route_uses_15m_filter_and_5m_detector(self):
        c5 = candles(300, 300)
        c1 = candles(0, 60)
        filter_df, detector_df, label, history = ts._select_route(c5, c1)
        self.assertIsNotNone(filter_df, msg=f"route history: {history}")
        self.assertEqual(label, "5m (filtro 15m)")
        self.assertEqual(history["route"], "15m+5m")
        self.assertGreaterEqual(len(filter_df), 35)
        self.assertGreaterEqual(len(detector_df), 40)

    def test_primary_route_readiness_avoids_unnecessary_one_minute_fetch(self):
        self.assertTrue(ts.primary_route_ready(candles(300, 300)))
        self.assertFalse(ts.primary_route_ready(candles(20, 300)))

    def test_fallback_route_uses_5m_filter_and_1m_detector(self):
        c5 = candles(20, 300)
        c1 = candles(360, 60, end_ts=(int(time.time()) // 300) * 300)
        filter_df, detector_df, label, history = ts._select_route(c5, c1)
        self.assertIsNotNone(filter_df)
        self.assertEqual(label, "1m (filtro 5m)")
        self.assertEqual(history["route"], "5m+1m")
        self.assertGreaterEqual(len(filter_df), 35)
        self.assertGreaterEqual(len(detector_df), 40)

    def test_insufficient_history_does_not_select_route(self):
        c5 = candles(15, 300)
        c1 = candles(20, 60)
        filter_df, detector_df, label, history = ts._select_route(c5, c1)
        self.assertIsNone(filter_df)
        self.assertIsNone(detector_df)
        self.assertIsNone(label)
        self.assertIsNone(history["route"])

    def test_resample_aggregates_ohlcv_correctly(self):
        c1 = candles(5, 60, end_ts=(int(time.time()) // 300) * 300)
        out = ts._resample(c1, 5)
        self.assertEqual(len(out), 1)
        self.assertGreater(int(out.iloc[0].ts), 1_000_000_000)
        self.assertAlmostEqual(out.iloc[0].open, c1.iloc[0].open)
        self.assertAlmostEqual(out.iloc[0].close, c1.iloc[-1].close)
        self.assertAlmostEqual(out.iloc[0].volume, c1.volume.sum())
        self.assertAlmostEqual(out.iloc[0].high, c1.high.max())
        self.assertAlmostEqual(out.iloc[0].low, c1.low.min())

    def test_open_candle_is_not_used(self):
        now_ts = int(time.time())
        frame = candles(2, 60, end_ts=(now_ts // 60 + 1) * 60)
        closed = ts._closed(frame, 1, now_ts=now_ts)
        self.assertLess(len(closed), len(frame))


class SequentialProgressionTests(unittest.TestCase):
    def advance(self, previous, s1=False, s2=False, cross=False, bullish=False):
        return ts._advance_stage(
            previous, s1, 62.0, "agotamiento bajista",
            s2, 70.0, "Stoch RSI + CMF alineados",
            cross, bullish, "5m"
        )

    def test_observation_cannot_skip_directly_to_stage_2_or_3(self):
        _, stage, _ = self.advance(ts.STAGE_WATCH, s1=False, s2=True, cross=True, bullish=True)
        self.assertEqual(stage, ts.STAGE_WATCH)

    def test_stage_1_advances_to_stage_2(self):
        _, stage, _ = self.advance(ts.STAGE_1, s1=True, s2=True)
        self.assertEqual(stage, ts.STAGE_2)

    def test_stage_2_advances_to_stage_3_only_on_macd_cross(self):
        _, stage, _ = self.advance(ts.STAGE_2, s1=True, s2=True, cross=True, bullish=True)
        self.assertEqual(stage, ts.STAGE_3)

    def test_stage_2_does_not_advance_without_macd_cross(self):
        _, stage, _ = self.advance(ts.STAGE_2, s1=True, s2=True, cross=False, bullish=True)
        self.assertEqual(stage, ts.STAGE_2)

    def test_stage_3_regresses_to_stage_2_when_confirmation_fades(self):
        _, stage, _ = self.advance(ts.STAGE_3, s1=True, s2=True, cross=False, bullish=False)
        self.assertEqual(stage, ts.STAGE_2)

    def test_stage_2_regresses_to_stage_1_when_buying_pressure_fades(self):
        _, stage, _ = self.advance(ts.STAGE_2, s1=True, s2=False)
        self.assertEqual(stage, ts.STAGE_1)

    def test_stage_1_returns_to_observation_when_conditions_fail(self):
        _, stage, _ = self.advance(ts.STAGE_1, s1=False, s2=False)
        self.assertEqual(stage, ts.STAGE_WATCH)


if __name__ == "__main__":
    unittest.main()
