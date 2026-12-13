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
def score(df,liq,buys,sells):
    if len(df)<25: return 0,"SIN HISTÓRICO","Se necesitan al menos 25 velas."
    x=enrich(df).dropna(subset=["rsi14","atr14"])
    if len(x)<2:return 0,"SIN HISTÓRICO","Indicadores aún no disponibles."
    a=x.iloc[-1]; p=x.iloc[-2]; pts=0; why=[]
    if pd.notna(a.bbwp) and a.bbwp<=25: pts+=12; why.append("BBWP bajo")
    if a.range10<x.range10.tail(30).median(): pts+=8; why.append("rango comprimido")
    lows=x.low.tail(8).to_numpy()
    if len(lows)==8 and np.polyfit(np.arange(8),lows,1)[0]>0: pts+=10; why.append("mínimos crecientes")
    resistance=float(x.high.tail(20).iloc[:-1].max())
    near=a.close>=resistance*.97
    if near:pts+=8;why.append("resistencia próxima")
    if pd.notna(a.rvol) and a.rvol>=1.5:pts+=10;why.append("RVOL elevado")
    pressure=buys/(buys+sells) if buys+sells else 0
    if pressure>=.60:pts+=10;why.append("presión compradora proxy")
    if pd.notna(a.cmf20) and a.cmf20>0:pts+=6;why.append("CMF positivo")
    if a.macd>a.macd_signal and a.macd>p.macd:pts+=8;why.append("MACD mejorando")
    if a.ema9>a.ema21:pts+=8;why.append("EMA9>EMA21")
    if 50<=a.rsi14<=72:pts+=5;why.append("RSI momentum")
    if liq>=10000:pts+=8;why.append("liquidez")
    elif liq>=5000:pts+=4
    stage="SIN SETUP"
    if pts>=85 and a.close>resistance:stage="CONFIRMACIÓN"
    elif pts>=75 and near:stage="ACTIVACIÓN"
    elif pts>=60:stage="PREPARACIÓN"
    return min(100,pts),stage," · ".join(why) or "Sin confluencia"
