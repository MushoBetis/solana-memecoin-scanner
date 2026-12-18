import time
import numpy as np
import pandas as pd

STAGE_WATCH = "EN OBSERVACIÓN"
STAGE_1 = "ETAPA 1 · AGOTAMIENTO BAJISTA"
STAGE_2 = "ETAPA 2 · PRESIÓN COMPRADORA"
STAGE_3 = "ALERTA · CRUCE MACD ALCISTA"

# Primary route: 15m bearish context + 5m exhaustion detector.
# Fallback route: 5m bearish context + 1m exhaustion detector.
PRIMARY_FILTER_MIN = 35
PRIMARY_DETECTOR_MIN = 40
FALLBACK_FILTER_MIN = 35
FALLBACK_DETECTOR_MIN = 40


def _resample(df, minutes):
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    x = df.copy().sort_values("ts")
    x["dt"] = pd.to_datetime(x["ts"], unit="s", utc=True)
    x = x.set_index("dt")
    out = x.resample(f"{minutes}min", origin="epoch", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    ).dropna(subset=["open", "high", "low", "close"])
    # Timestamp conversion via datetime.timestamp() is stable across pandas datetime resolutions.
    out["ts"] = [int(value.timestamp()) for value in out.index]
    # Drop a partial first aggregate when the fetched history starts mid-window.
    first_ts = int(x.index[0].timestamp())
    first_bucket = (first_ts // (minutes * 60)) * (minutes * 60)
    if first_ts > first_bucket:
        out = out[out.ts > first_bucket]
    return out.reset_index(drop=True)[["ts", "open", "high", "low", "close", "volume"]]


def _closed(df, minutes, now_ts=None):
    if df is None or df.empty:
        return pd.DataFrame()
    # Candle timestamps mark candle opening. Never score an unfinished candle.
    cutoff = int(time.time()) - 2 if now_ts is None else int(now_ts) - 2
    x = df.copy()
    return x[x.ts.astype("int64") + minutes * 60 <= cutoff].sort_values("ts").reset_index(drop=True)


def _enrich(df):
    x = df.copy().sort_values("ts").reset_index(drop=True)
    x["ema9"] = x.close.ewm(span=9, adjust=False).mean()
    x["ema21"] = x.close.ewm(span=21, adjust=False).mean()
    e12 = x.close.ewm(span=12, adjust=False).mean()
    e26 = x.close.ewm(span=26, adjust=False).mean()
    x["macd"] = e12 - e26
    x["signal"] = x.macd.ewm(span=9, adjust=False).mean()
    x["hist"] = x.macd - x.signal
    delta = x.close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    x["rsi"] = (100 - 100 / (1 + rs)).where(loss != 0, np.where(gain > 0, 100, 50))
    rlo = x.rsi.rolling(14, min_periods=14).min()
    rhi = x.rsi.rolling(14, min_periods=14).max()
    raw = 100 * (x.rsi - rlo) / (rhi - rlo).replace(0, np.nan)
    x["stoch_k"] = raw.rolling(3, min_periods=3).mean()
    x["stoch_d"] = x.stoch_k.rolling(3, min_periods=3).mean()
    mfm = ((x.close - x.low) - (x.high - x.close)) / (x.high - x.low).replace(0, np.nan)
    vol_sum = x.volume.rolling(20, min_periods=20).sum()
    x["cmf"] = (mfm * x.volume).rolling(20, min_periods=20).sum() / vol_sum.replace(0, np.nan)
    return x


def _bearish_context(df):
    if len(df) < 35:
        return False
    x = _enrich(df)
    bearish = (x.macd < x.signal) & (x.hist < 0)
    macd_cross_down = (x.macd.shift(1) >= x.signal.shift(1)) & (x.macd < x.signal)
    ema_cross_down = (x.ema9.shift(1) >= x.ema21.shift(1)) & (x.ema9 < x.ema21)
    macd_context = bool(bearish.iloc[-1] and macd_cross_down.tail(12).any())
    ema_context = bool((x.ema9.iloc[-1] < x.ema21.iloc[-1]) and ema_cross_down.tail(12).any())
    return macd_context or ema_context


def _macd_exhaustion(df):
    if len(df) < 35:
        return 0.0, 0, 0.0
    x = _enrich(df)
    h = x["hist"].dropna().to_numpy()
    if len(h) < 4 or h[-1] >= 0:
        return 0.0, 0, 0.0
    shrinking = 0
    for i in range(1, min(3, len(h) - 1) + 1):
        if h[-i] < 0 and abs(h[-i]) < abs(h[-i - 1]):
            shrinking += 1
        else:
            break
    if shrinking < 2:
        return 0.0, shrinking, 0.0
    recent_scale = max(float(np.max(np.abs(h[-20:]))), 1e-12)
    proximity = float(np.clip(1 - abs(float(h[-1])) / recent_scale, 0, 1))
    base = 55.0 if shrinking == 2 else 80.0
    return min(100.0, base + 20.0 * proximity), shrinking, proximity


def _ema_exhaustion(df):
    if len(df) < 24:
        return 0.0, False
    x = _enrich(df)
    gap = (x.ema9 - x.ema21).abs() / x.close.replace(0, np.nan)
    converging = bool(gap.iloc[-1] < gap.iloc[-2] < gap.iloc[-3])
    turning_up = bool(x.ema9.iloc[-1] > x.ema9.iloc[-2])
    if not converging:
        return 0.0, turning_up
    return (75.0 if turning_up else 45.0), turning_up


def _stage1(filter_df, detector_df):
    if not _bearish_context(filter_df):
        return 0.0, "MACD filtro sin tendencia bajista confirmada", False
    macd_score, bars, proximity = _macd_exhaustion(detector_df)
    ema_score, turning = _ema_exhaustion(detector_df)
    total = 0.70 * macd_score + 0.30 * ema_score
    # Two shrinking red bars are the initial candidate trigger; three score higher.
    eligible = macd_score > 0 or ema_score >= 75.0
    if bars >= 2:
        detail = (
            f"MACD {bars} barras rojas decrecientes; proximidad a cero {proximity:.0%}; "
            f"EMA convergencia {'y giro alcista' if turning else 'sin giro alcista'}; "
            f"score ponderado {total:.1f}/100"
        )
    else:
        detail = (
            f"MACD sin dos barras rojas decrecientes; EMA "
            f"{'convergencia y giro alcista' if ema_score >= 75 else 'sin confirmación fuerte'}; "
            f"score ponderado {total:.1f}/100"
        )
    return round(total, 2), detail, eligible


def _stoch_level(x):
    if len(x) < 40 or pd.isna(x.stoch_k.iloc[-1]) or pd.isna(x.stoch_d.iloc[-1]):
        return 0, False, "Stoch RSI sin histórico"
    k, d = float(x.stoch_k.iloc[-1]), float(x.stoch_d.iloc[-1])
    pk, pdv = float(x.stoch_k.iloc[-2]), float(x.stoch_d.iloc[-2])
    rising = k > pk
    bullish_cross = k > d and pk <= pdv and k <= 30
    if bullish_cross:
        return 3, rising, f"cruce K>D en zona baja ({k:.1f})"
    recent_rise = k > float(x.stoch_k.iloc[-3]) if len(x) >= 3 else rising
    if k < 20 and recent_rise:
        return 1, True, f"sobreventa <20 y recuperando ({k:.1f})"
    recently_oversold = bool(x.stoch_k.tail(4).min() < 20)
    if k >= 20 and recent_rise and recently_oversold:
        return 2, True, f"salida reciente de sobreventa y ascenso ({k:.1f})"
    return 0, rising, f"sin recuperación alcista ({k:.1f})"


def _cmf_level(x):
    if len(x) < 22 or pd.isna(x.cmf.iloc[-1]):
        return 0, False, "CMF sin histórico"
    v, prev, prev2 = float(x.cmf.iloc[-1]), float(x.cmf.iloc[-2]), float(x.cmf.iloc[-3])
    rising = v > prev2
    approaching_zero = abs(v) < abs(prev) < abs(prev2)
    if v > 0 and rising:
        return 3, True, f"CMF positivo y aumentando ({v:+.3f})"
    if v <= 0 and approaching_zero:
        return 2, True, f"CMF negativo acercándose a cero ({v:+.3f})"
    if v < 0 and rising:
        return 1, True, f"CMF negativo pero recuperando ({v:+.3f})"
    return 0, rising, f"CMF sin recuperación compradora ({v:+.3f})"


def _stage2(detector_df):
    x = _enrich(detector_df)
    sl, srise, stxt = _stoch_level(x)
    cl, crise, ctxt = _cmf_level(x)
    aligned = sl > 0 and cl > 0 and srise and crise
    score = round(((sl + cl) / 6) * 100, 2) if aligned else 0.0
    return aligned, score, sl, cl, (
        f"Stoch RSI nivel {sl}: {stxt}; CMF nivel {cl}: {ctxt}; "
        f"{'dirección conjunta' if aligned else 'sin confluencia direccional'}"
    )


def _advance_stage(previous_stage, stage1_valid, stage1_score, stage1_detail,
                   stage2_valid, stage2_score, stage2_detail,
                   macd_cross_up, macd_bullish, detector_tf):
    """Apply strict sequential progression and allow regression to the best valid prior stage."""
    prev = previous_stage or STAGE_WATCH
    if prev == STAGE_3 and macd_bullish and stage2_valid:
        stage, points = STAGE_3, 100.0
        reason = f"MACD alcista se mantiene en vela cerrada · {detector_tf}; {stage2_detail}"
    elif prev == STAGE_2 and stage2_valid and macd_cross_up:
        stage, points = STAGE_3, 100.0
        reason = f"MACD cruce alcista confirmado en vela cerrada · {detector_tf}; {stage2_detail}"
    elif prev in (STAGE_1, STAGE_2, STAGE_3) and stage2_valid:
        stage, points = STAGE_2, stage2_score
        reason = f"{stage2_detail}; detector {detector_tf}"
    elif stage1_valid:
        stage, points = STAGE_1, stage1_score
        reason = f"{stage1_detail}; detector {detector_tf}"
    else:
        stage, points = STAGE_WATCH, max(stage1_score, stage2_score)
        reason = f"{stage1_detail}; {stage2_detail}; detector {detector_tf}"
    return round(float(points), 2), stage, reason


def _select_route(candles_5m, candles_1m, now_ts=None):
    c5 = _closed(candles_5m, 5, now_ts)
    c1 = _closed(candles_1m, 1, now_ts)
    c15 = _closed(_resample(c5, 15), 15, now_ts)
    if len(c15) >= PRIMARY_FILTER_MIN and len(c5) >= PRIMARY_DETECTOR_MIN:
        return c15, c5, "5m (filtro 15m)", {
            "5m": len(c5), "15m": len(c15), "1m": len(c1), "route": "15m+5m"
        }
    c5_filter = _closed(_resample(c1, 5), 5, now_ts)
    if len(c5_filter) >= FALLBACK_FILTER_MIN and len(c1) >= FALLBACK_DETECTOR_MIN:
        return c5_filter, c1, "1m (filtro 5m)", {
            "5m": len(c5), "15m": len(c15), "1m": len(c1), "route": "5m+1m"
        }
    return None, None, None, {
        "5m": len(c5), "15m": len(c15), "1m": len(c1), "route": None
    }


def primary_route_ready(candles_5m):
    """Return whether closed 5m history can supply the 15m+5m primary route."""
    if candles_5m is None or candles_5m.empty:
        return False
    c5 = _closed(candles_5m, 5)
    c15 = _closed(_resample(c5, 15), 15)
    return len(c15) >= PRIMARY_FILTER_MIN and len(c5) >= PRIMARY_DETECTOR_MIN


def evaluate(candles_5m, previous_stage=None, candles_1m=None):
    if candles_5m is None:
        candles_5m = pd.DataFrame()
    if candles_1m is None:
        candles_1m = pd.DataFrame()
    filter_df, detector_df, detector_tf, history = _select_route(candles_5m, candles_1m)
    if filter_df is None:
        previous = previous_stage or STAGE_WATCH
        return (
            0.0, previous,
            f"Histórico insuficiente: 15m={history['15m']}, 5m={history['5m']}, "
            f"1m={history['1m']}; se conserva la etapa anterior",
            "—"
        )

    stage1_score, stage1_detail, stage1_valid = _stage1(filter_df, detector_df)
    stage2_valid, stage2_score, _, _, stage2_detail = _stage2(detector_df)
    xdet = _enrich(detector_df)
    macd_cross_up = bool(
        len(xdet) >= 2 and xdet.macd.iloc[-2] <= xdet.signal.iloc[-2]
        and xdet.macd.iloc[-1] > xdet.signal.iloc[-1]
    )
    macd_bullish = bool(len(xdet) >= 2 and xdet.macd.iloc[-1] > xdet.signal.iloc[-1])
    points, stage, reason = _advance_stage(
        previous_stage, stage1_valid, stage1_score, stage1_detail,
        stage2_valid, stage2_score, stage2_detail,
        macd_cross_up, macd_bullish, detector_tf
    )
    route = history["route"]
    return points, stage, f"Ruta {route} · {reason}", detector_tf


def diagnose(candles_5m, candles_1m=None):
    """Explain the current technical state without changing the saved stage."""
    result = {
        "history": "Insuficiente", "timeframe": "—", "bearish": "—",
        "macd_exhaustion": "—", "ema_convergence": "—",
        "stoch": "—", "cmf": "—", "stage2": "—",
        "reason": "Sin velas OHLCV disponibles"
    }
    filter_df, detector_df, detector_tf, history = _select_route(
        candles_5m if candles_5m is not None else pd.DataFrame(),
        candles_1m if candles_1m is not None else pd.DataFrame()
    )
    if filter_df is None:
        result["history"] = (
            f"Insuficiente (15m={history['15m']}, 5m={history['5m']}, 1m={history['1m']})"
        )
        result["reason"] = "Faltan velas cerradas para la ruta 15m+5m o la alternativa 5m+1m"
        return result

    result["timeframe"] = detector_tf
    result["history"] = (
        f"Suficiente (ruta {history['route']}; 15m={history['15m']}, "
        f"5m={history['5m']}, 1m={history['1m']})"
    )
    bearish = _bearish_context(filter_df)
    macd_score, bars, proximity = _macd_exhaustion(detector_df)
    ema_score, turning = _ema_exhaustion(detector_df)
    result["bearish"] = "Sí" if bearish else "No"
    result["macd_exhaustion"] = (
        f"Sí · {bars} barras · proximidad {proximity:.0%}" if macd_score > 0
        else f"No · {bars} barras"
    )
    result["ema_convergence"] = (
        "Sí · giro alcista" if ema_score >= 75
        else ("Parcial · sin giro" if ema_score > 0 else "No")
    )
    enriched = _enrich(detector_df)
    sl, srise, stxt = _stoch_level(enriched)
    cl, crise, ctxt = _cmf_level(enriched)
    stage2_valid = sl > 0 and cl > 0 and srise and crise
    result["stoch"] = f"Nivel {sl} · {stxt}"
    result["cmf"] = f"Nivel {cl} · {ctxt}"
    result["stage2"] = "Sí" if stage2_valid else "No"

    stage1_valid = bearish and (macd_score > 0 or ema_score >= 75)
    if not bearish:
        reason = "Sin contexto bajista confirmado en el marco superior"
    elif not stage1_valid:
        reason = "Hay contexto bajista, pero falta agotamiento MACD o convergencia EMA fuerte"
    elif stage2_valid:
        reason = "Cumple Etapa 1 y también la confluencia de Etapa 2; revisar estado secuencial"
    else:
        reason = "Cumple Etapa 1; todavía no hay confluencia compradora Stoch RSI + CMF"
    result["reason"] = reason
    return result
