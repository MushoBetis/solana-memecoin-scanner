import time
import numpy as np
import pandas as pd

STAGE_WATCH = "EN OBSERVACIÓN"
STAGE_1 = "ETAPA 1 · AGOTAMIENTO BAJISTA"
STAGE_2 = "ETAPA 2 · PRESIÓN COMPRADORA"
STAGE_3 = "ALERTA · CRUCE MACD ALCISTA"

def _resample(df, minutes):
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    x = df.copy().sort_values("ts")
    x["dt"] = pd.to_datetime(x["ts"], unit="s", utc=True)
    x = x.set_index("dt")
    out = x.resample(f"{minutes}min", origin="epoch", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    ).dropna(subset=["open", "high", "low", "close"])
    out["ts"] = (out.index.astype("int64") // 10**9).astype("int64")
    return out.reset_index(drop=True)[["ts", "open", "high", "low", "close", "volume"]]

def _closed(df, minutes):
    if df is None or df.empty:
        return pd.DataFrame()
    # Candle timestamps mark candle opening. Never score a candle before its close.
    cutoff = int(time.time()) - 2
    return df[df.ts.astype("int64") + minutes * 60 <= cutoff].copy().sort_values("ts").reset_index(drop=True)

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
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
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
    bearish = (x.macd < x.signal) & (x["hist"] < 0)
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
        if h[-i] < 0 and abs(h[-i]) < abs(h[-i-1]):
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

def _stage1(filter_df, detector_df, confirm_df=None):
    if not _bearish_context(filter_df):
        return 0.0, "MACD filtro sin tendencia bajista confirmada", False
    macd_score, bars, proximity = _macd_exhaustion(detector_df)
    ema_score, turning = _ema_exhaustion(detector_df)
    # MACD keeps priority over EMA, as agreed for the exhaustion stage.
    total = 0.70 * macd_score + 0.30 * ema_score
    eligible = macd_score > 0 or ema_score >= 75.0
    confirmation = ""
    if confirm_df is not None and len(confirm_df) >= 35:
        confirm_score, confirm_bars, _ = _macd_exhaustion(confirm_df)
        if confirm_score > 0:
            total = min(100.0, total * 0.85 + 15.0)
            confirmation = f"; confirmación {confirm_bars} barras MACD en marco secundario"
    if bars >= 2:
        detail = f"MACD {bars} barras rojas decrecientes; proximidad a cero {proximity:.0%}; EMA convergencia {'y giro alcista' if turning else 'sin giro alcista'}; score ponderado {total:.1f}/100{confirmation}"
    else:
        detail = f"MACD sin dos barras rojas decrecientes; EMA {'convergencia y giro alcista' if ema_score >= 75 else 'sin confirmación fuerte'}; score ponderado {total:.1f}/100{confirmation}"
    return round(total, 2), detail, eligible

def _stage1_route(c5, c1):
    """15m primary, 5m fallback, 1m last-resort fallback; use only closed candles."""
    c15 = _closed(_resample(c5, 15), 15)
    if len(c15) >= 35:
        return c15, c15, c5, "15m principal · 5m confirmación"
    if len(c5) >= 35:
        confirm = c1 if c1 is not None and len(c1) >= 35 else None
        label = "5m alternativa · 1m confirmación" if confirm is not None else "5m alternativa"
        return c5, c5, confirm, label
    if c1 is not None and len(c1) >= 35:
        return c1, c1, None, "1m último recurso"
    return None, None, None, f"histórico insuficiente (15m={len(c15)}, 5m={len(c5)}, 1m={len(c1) if c1 is not None else 0})"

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
    return aligned, score, sl, cl, f"Stoch RSI nivel {sl}: {stxt}; CMF nivel {cl}: {ctxt}; {'dirección conjunta' if aligned else 'sin confluencia direccional'}"

def evaluate(candles_5m, previous_stage=None, candles_1m=None):
    prev = previous_stage or STAGE_WATCH
    base5 = candles_5m if candles_5m is not None else pd.DataFrame()
    c5 = _closed(base5, 5) if not base5.empty else pd.DataFrame()
    c1 = _closed(candles_1m, 1) if candles_1m is not None and not candles_1m.empty else pd.DataFrame()
    if c5.empty and c1.empty:
        return 0.0, prev, "Sin velas cerradas de 5m ni 1m; se conserva la etapa anterior", "—"
    # Stage 1 has its own faster timeframe ladder: 15m -> 5m -> 1m.
    s1_filter, s1_detector, s1_confirm, s1_tf = _stage1_route(c5, c1)
    if s1_filter is not None:
        stage1_score, stage1_detail, stage1_valid = _stage1(s1_filter, s1_detector, s1_confirm)
    else:
        stage1_score, stage1_detail, stage1_valid = 0.0, s1_tf, False

    # Stages 2 and 3 retain their already-agreed 1h/30m route and 30m/5m fallback.
    c30 = _closed(_resample(base5, 30), 30)
    c60 = _closed(_resample(base5, 60), 60)
    if len(c60) >= 35 and len(c30) >= 40:
        filter_df, detector_df, detector_tf = c60, c30, "30m (filtro 1h)"
    elif len(c30) >= 35 and len(c5) >= 40:
        filter_df, detector_df, detector_tf = c30, c5, "5m (filtro 30m)"
    else:
        if prev in (STAGE_2, STAGE_3):
            return round(float(stage1_score), 2), prev, f"Etapa 1: {stage1_detail}; histórico superior insuficiente para reevaluar etapas 2/3; se conserva estado", s1_tf
        if stage1_valid:
            return round(float(stage1_score), 2), STAGE_1, f"{stage1_detail}; detector {s1_tf}", s1_tf
        return 0.0, STAGE_WATCH, f"Etapa 1: {stage1_detail}; histórico superior insuficiente para etapas 2/3", s1_tf

    stage2_valid, stage2_score, stoch_level, cmf_level, stage2_detail = _stage2(detector_df)
    xdet = _enrich(detector_df)
    macd_cross_up = bool(len(xdet) >= 2 and xdet.macd.iloc[-2] <= xdet.signal.iloc[-2] and xdet.macd.iloc[-1] > xdet.signal.iloc[-1])
    macd_bullish = bool(len(xdet) >= 2 and xdet.macd.iloc[-1] > xdet.signal.iloc[-1])

    # Strict sequential state machine: Stage 2/3 cannot be skipped.
    if prev == STAGE_3 and macd_bullish and stage2_valid:
        stage, points = STAGE_3, 100.0
        reason = f"MACD cruce alcista confirmado en vela cerrada · {detector_tf}; {stage2_detail}"
    elif prev == STAGE_2 and stage2_valid and macd_cross_up:
        stage, points = STAGE_3, 100.0
        reason = f"MACD cruce alcista confirmado en vela cerrada · {detector_tf}; {stage2_detail}"
    elif prev in (STAGE_1, STAGE_2, STAGE_3) and stage2_valid:
        stage, points = STAGE_2, stage2_score
        reason = f"{stage2_detail}; detector {detector_tf}"
    elif stage1_valid:
        stage, points = STAGE_1, stage1_score
        reason = f"{stage1_detail}; detector {s1_tf}"
    else:
        stage, points = STAGE_WATCH, max(stage1_score, stage2_score)
        reason = f"Etapa 1: {stage1_detail}; Etapa 2: {stage2_detail}; detector Etapa 1 {s1_tf} / etapas 2-3 {detector_tf}"

    return round(float(points), 2), stage, reason, detector_tf

def diagnose(candles_5m, candles_1m=None):
    """Explain Stage 1 and Stage 2 readiness without changing signal state."""
    result = {
        "history": "Insuficiente", "timeframe": "—", "bearish": "—",
        "macd_exhaustion": "—", "ema_convergence": "—",
        "stoch": "—", "cmf": "—", "stage2": "—",
        "reason": "Sin velas OHLCV disponibles"
    }
    base5 = candles_5m if candles_5m is not None else pd.DataFrame()
    c5 = _closed(base5, 5) if not base5.empty else pd.DataFrame()
    c1 = _closed(candles_1m, 1) if candles_1m is not None and not candles_1m.empty else pd.DataFrame()
    if c5.empty and c1.empty:
        return result
    filter1, detector1, confirm1, tf1 = _stage1_route(c5, c1)
    if filter1 is None:
        result["history"] = tf1
        result["reason"] = "Faltan velas cerradas para Etapa 1 en 15m, 5m y 1m"
        return result

    result["timeframe"] = tf1
    result["history"] = f"Suficiente (marco Etapa 1: {len(detector1)} velas)"
    bearish = _bearish_context(filter1)
    macd_score, bars, proximity = _macd_exhaustion(detector1)
    ema_score, turning = _ema_exhaustion(detector1)
    result["bearish"] = "Sí" if bearish else "No"
    result["macd_exhaustion"] = f"Sí · {bars} barras" if macd_score > 0 else f"No · {bars} barras"
    result["ema_convergence"] = "Sí · giro alcista" if ema_score >= 75 else ("Parcial · sin giro" if ema_score > 0 else "No")
    stage1_valid = bearish and (macd_score > 0 or ema_score >= 75)

    # Stage 2 diagnostics continue to use the established higher-timeframe route.
    c30 = _closed(_resample(base5, 30), 30)
    c60 = _closed(_resample(base5, 60), 60)
    if len(c60) >= 35 and len(c30) >= 40:
        detector2 = c30
    elif len(c30) >= 35 and len(c5) >= 40:
        detector2 = c5
    else:
        result["stoch"] = "Histórico insuficiente para Etapa 2"
        result["cmf"] = "Histórico insuficiente para Etapa 2"
        result["stage2"] = "Pendiente"
        result["reason"] = "Cumple Etapa 1" if stage1_valid else "Todavía no cumple las condiciones de Etapa 1"
        return result

    enriched = _enrich(detector2)
    sl, srise, stxt = _stoch_level(enriched)
    cl, crise, ctxt = _cmf_level(enriched)
    stage2_valid = sl > 0 and cl > 0 and srise and crise
    result["stoch"] = f"Nivel {sl} · {stxt}"
    result["cmf"] = f"Nivel {cl} · {ctxt}"
    result["stage2"] = "Sí" if stage2_valid else "No"

    if not bearish:
        reason = "Sin contexto bajista confirmado en la temporalidad principal de Etapa 1"
    elif not stage1_valid:
        reason = "Hay contexto bajista, pero falta agotamiento MACD o convergencia EMA fuerte"
    elif stage2_valid:
        reason = "Cumple Etapa 1 y también la confluencia de Etapa 2; revisar estado del ciclo"
    else:
        reason = "Cumple Etapa 1; todavía no hay confluencia compradora Stoch RSI + CMF"
    result["reason"] = reason
    return result

