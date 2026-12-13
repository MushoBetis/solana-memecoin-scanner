import numpy as np,pandas as pd

def enrich(d):
    x=d.copy().sort_values("ts")
    for n in (9,21,50): x[f"ema{n}"]=x.close.ewm(span=n,adjust=False).mean()
    e12=x.close.ewm(span=12,adjust=False).mean(); e26=x.close.ewm(span=26,adjust=False).mean()
    x["macd"]=e12-e26; x["macd_signal"]=x.macd.ewm(span=9,adjust=False).mean()
    delta=x.close.diff(); gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rs=gain/loss.replace(0,np.nan)
    x["rsi14"]=(100-100/(1+rs)).where(loss!=0, np.where(gain>0,100,50))
    prev=x.close.shift(); tr=pd.concat([x.high-x.low,(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    x["atr14"]=tr.rolling(14).mean()
    mid=x.close.rolling(20).mean(); sd=x.close.rolling(20).std()
    x["bbw"]=4*sd/mid.replace(0,np.nan)*100
    x["bbwp"]=x.bbw.rolling(100,min_periods=30).rank(pct=True)*100
    mfm=((x.close-x.low)-(x.high-x.close))/(x.high-x.low).replace(0,np.nan)
    x["cmf20"]=(mfm*x.volume).rolling(20).sum()/x.volume.rolling(20).sum().replace(0,np.nan)
    typical=(x.high+x.low+x.close)/3
    raw=typical*x.volume
    pos=raw.where(typical.diff()>0,0).rolling(14).sum()
    neg=raw.where(typical.diff()<0,0).rolling(14).sum()
    x["mfi14"]=100-100/(1+pos/neg.replace(0,np.nan))
    x.loc[(neg==0)&(pos>0),"mfi14"]=100
    x["rvol"]=x.volume/x.volume.rolling(20).mean().replace(0,np.nan)
    x["range10"]=(x.high.rolling(10).max()-x.low.rolling(10).min())/x.close*100
    return x

def _clip(value,low=0.0,high=1.0):
    return float(np.clip(value,low,high)) if pd.notna(value) else 0.0

def score(df,liq,buys,sells):
    if len(df)<25: return 0.0,"SIN HISTÓRICO","Se necesitan al menos 25 velas."
    x=enrich(df).dropna(subset=["rsi14","atr14"])
    if len(x)<2:return 0.0,"SIN HISTÓRICO","Indicadores aún no disponibles."
    a=x.iloc[-1]; p=x.iloc[-2]
    components=[]
    if pd.notna(a.bbwp):
        components.append(("BBWP",9*_clip((60-float(a.bbwp))/45),f"{a.bbwp:.1f}"))
    if pd.notna(a.range10):
        median_range=float(x.range10.tail(30).median())
        ratio=float(a.range10)/median_range if median_range>0 else 1.0
        components.append(("Compresión",8*_clip((1.25-ratio)/0.65),f"{ratio:.2f}x mediana"))
    lows=x.low.tail(8).to_numpy()
    if len(lows)==8 and a.close>0:
        slope=float(np.polyfit(np.arange(8),lows,1)[0]/a.close*100)
        components.append(("Mínimos crecientes",8*_clip(slope/0.12),f"{slope:+.3f}%/vela"))
    resistance=float(x.high.tail(20).iloc[:-1].max())
    gap_pct=(resistance-float(a.close))/resistance*100 if resistance>0 else 100.0
    proximity=8*_clip((3.0-gap_pct)/3.0) if gap_pct>=0 else 8.0
    components.append(("Resistencia",proximity,f"{gap_pct:+.2f}%"))
    if pd.notna(a.rvol):
        components.append(("RVOL",12*_clip((float(a.rvol)-0.75)/2.25),f"{a.rvol:.2f}x"))
    pressure=buys/(buys+sells) if buys+sells else 0.5
    components.append(("Compras 5m",10*_clip((pressure-0.42)/0.30),f"{pressure*100:.1f}%"))
    if pd.notna(a.cmf20):
        components.append(("CMF",8*_clip((float(a.cmf20)+0.05)/0.35),f"{a.cmf20:+.3f}"))
    hist=float(a.macd-a.macd_signal)
    hist_pct=hist/float(a.close)*100 if a.close else 0.0
    components.append(("MACD",10*_clip((hist_pct+0.02)/0.12),f"hist. {hist_pct:+.4f}%"))
    ema_spread=(float(a.ema9/a.ema21)-1)*100 if a.ema21 else 0.0
    components.append(("EMA 9/21",8*_clip((ema_spread+0.05)/0.25),f"{ema_spread:+.3f}%"))
    rsi=float(a.rsi14)
    components.append(("RSI",7*_clip(1-abs(rsi-62)/38),f"{rsi:.1f}"))
    liquidity_score=12*_clip((np.log10(max(float(liq),1))-3.0)/2.0)
    components.append(("Liquidez",liquidity_score,f"USD {float(liq):,.0f}"))
    pts=round(sum(v for _,v,_ in components),2)
    why=" · ".join(f"{name}: {detail} (+{value:.1f})" for name,value,detail in components if value>=0.5)
    stage="SIN SETUP"
    if pts>=85 and a.close>resistance:stage="CONFIRMACIÓN"
    elif pts>=75 and gap_pct<=3.0:stage="ACTIVACIÓN"
    elif pts>=60:stage="PREPARACIÓN"
    return min(100.0,pts),stage,why or "Sin confluencia relevante"
