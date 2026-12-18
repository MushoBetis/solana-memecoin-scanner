"""Multi-timeframe OHLCV aggregation and Stage 1 exhaustion analysis."""
import time
import pandas as pd
from .indicators import enrich

def aggregate_candles(df, minutes):
    """Resample stored 1m candles into closed 5m/15m candles."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts","open","high","low","close","volume"])
    x=df.copy()
    x["ts"]=pd.to_numeric(x["ts"],errors="coerce")
    x=x.dropna(subset=["ts"]).sort_values("ts")
    x["datetime"]=pd.to_datetime(x["ts"],unit="s",utc=True)
    rule=f"{int(minutes)}min"
    out=(x.set_index("datetime")
         .resample(rule,origin="epoch",label="left",closed="left")
         .agg({"open":"first","high":"max","low":"min","close":"last","volume":"sum"})
         .dropna(subset=["open","high","low","close"]))
    # Exclude the still-forming candle so indicators only use closed bars.
    cutoff=(int(time.time())//(minutes*60))*(minutes*60)
    out=out[out.index.astype("int64")//10**9 < cutoff]
    out["ts"]=out.index.astype("int64")//10**9
    return out[["ts","open","high","low","close","volume"]].reset_index(drop=True)

def stage1_analysis(candles_1m, candles_5m=None, candles_15m=None):
    """Detect a bearish trend losing downside momentum; 15m primary, 5m secondary, 1m fallback."""
    c15=candles_15m if candles_15m is not None else aggregate_candles(candles_1m,15)
    c5=candles_5m if candles_5m is not None else aggregate_candles(candles_1m,5)
    c1=candles_1m
    if len(c15)>=25:
        primary,tf=c15,"15m"
    elif len(c5)>=25:
        primary,tf=c5,"5m (fallback)"
    elif c1 is not None and len(c1)>=25:
        primary,tf=c1,"1m (fallback)"
    else:
        return 0,"HISTÓRICO INSUFICIENTE","Se necesitan al menos 25 velas cerradas en 15m, 5m o 1m.","—"
    # EMA50 is intentionally not required: the new fast Stage 1 must work
    # with a shorter history; EMA9/21 and MACD are sufficient for this test.
    x=enrich(primary).dropna(subset=["ema9","ema21","macd","macd_signal"])
    if len(x)<4:
        return 0,"HISTÓRICO INSUFICIENTE","Aún no hay suficientes velas para calcular EMA y MACD.",tf
    a=x.iloc[-1]; p=x.iloc[-2]
    hist=(x["macd"]-x["macd_signal"])
    h0,h1,h2,h3=[float(v) for v in hist.iloc[-4:]]
    score=0; reasons=[]
    bearish=(a.close<a.ema21 and a.ema9<a.ema21 and a.macd<0 and h3<0)
    if bearish:
        score+=25; reasons.append("contexto bajista activo (precio/EMA y MACD)")
    else:
        return 0,"SIN AGOTAMIENTO","No existe contexto bajista suficiente; no se activa la Etapa 1.",tf
    shrinking2=(h2<0 and h1>h2 and h0>h1)
    shrinking3=(h3<0 and h2>h3 and h1>h2 and h0>h1)
    if shrinking3:
        score+=30; reasons.append("3 barras rojas MACD consecutivas reduciéndose")
    elif shrinking2:
        score+=20; reasons.append("2 barras rojas MACD consecutivas reduciéndose")
    if abs(float(a.macd))<abs(float(p.macd)) and a.macd<0:
        score+=10; reasons.append("MACD acercándose a cero")
    spread=(x["ema9"]-x["ema21"]).abs()/x["close"].replace(0,float("nan"))
    if len(spread)>=3 and spread.iloc[-1]<spread.iloc[-2]<spread.iloc[-3]:
        score+=20; reasons.append("amplitud EMA9–EMA21 contrayéndose")
    elif len(spread)>=2 and spread.iloc[-1]<spread.iloc[-2]:
        score+=10; reasons.append("amplitud EMA9–EMA21 reduciéndose")
    # 5m is confirmation only; it never replaces the 15m primary when available.
    if tf=="15m" and len(c5)>=25:
        y=enrich(c5).dropna(subset=["macd","macd_signal"])
        if len(y)>=3:
            hy=y.macd-y.macd_signal
            if hy.iloc[-1]<0 and hy.iloc[-1]>hy.iloc[-2]>hy.iloc[-3]:
                score+=15; reasons.append("confirmación de agotamiento en 5m")
    status="AGOTAMIENTO DETECTADO" if score>=55 else "OBSERVACIÓN"
    return min(score,100),status," · ".join(reasons) or "Sin señales de agotamiento",tf
