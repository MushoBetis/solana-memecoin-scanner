from scanner import db
import pandas as pd
import time
from scanner.sources import dex_discovery,dex_pairs,new_pools,ohlcv,now
from scanner.config import MAX_TRACKED_POOLS,MIN_LIQUIDITY_USD
from scanner.indicators import score
from scanner.timeframes import aggregate_candles,stage1_analysis
from scanner.telegram import send
def num(x):
    try:return float(x or 0)
    except:return 0.0
def normalize_pair(p,src):
    b=p.get("baseToken") or {}; tx=p.get("txns") or {}; m=tx.get("m5") or {}
    return {"mint":b.get("address"),"name":b.get("name"),"symbol":b.get("symbol"),"source":src,"url":p.get("url"),
    "pool":p.get("pairAddress"),"dex":p.get("dexId"),"price":num(p.get("priceUsd")),
    "liquidity":num((p.get("liquidity") or {}).get("usd")),"volume24":num((p.get("volume") or {}).get("h24")),
    "buys5m":int(m.get("buys") or 0),"sells5m":int(m.get("sells") or 0),"updated":now()}
def cycle():
    # GeckoTerminal new pools
    for p in new_pools():
        a=p.get("attributes") or {}; rel=p.get("relationships") or {}
        tid=((rel.get("base_token") or {}).get("data") or {}).get("id","")
        mint=tid.split("_",1)[-1] if "_" in tid else ""
        if not mint or not a.get("address"):continue
        t={"mint":mint,"name":a.get("name"),"symbol":None,"source":"GeckoTerminal","url":None,"pool":a["address"],"dex":None,
        "price":num(a.get("base_token_price_usd")),"liquidity":num(a.get("reserve_in_usd")),
        "volume24":num((a.get("volume_usd") or {}).get("h24")),"buys5m":0,"sells5m":0,"updated":now()}
        db.put_token(t);db.snapshot(t)
    # DexScreener latest profiles and boosts, then pool details
    for x in dex_discovery():
        for p in dex_pairs(x["tokenAddress"])[:3]:
            if p.get("chainId")!="solana":continue
            t=normalize_pair(p,"DexScreener")
            if t["mint"]:db.put_token(t);db.snapshot(t)
    ts=db.tokens()
    if ts.empty:return
    ts=ts[ts.liquidity.fillna(0)>=MIN_LIQUIDITY_USD].drop_duplicates("pool").head(MAX_TRACKED_POOLS)
    for _,t in ts.iterrows():
        if not t.pool:continue
        rows=ohlcv(t.pool)
        if rows:db.put_candles(t.pool,rows)
        candles=db.candles(t.pool)
        if candles.empty:continue
        # Stage 1 timeframe stack: 15m primary, 5m confirmation, 1m fallback.
        c5=aggregate_candles(candles,5)
        c15=aggregate_candles(candles,15)
        s1_pts,s1_status,s1_reason,s1_tf=stage1_analysis(candles,c5,c15)
        pts,stage,reason=score(candles,float(t.liquidity or 0),int(t.buys5m or 0),int(t.sells5m or 0))
        reason=f"Etapa 1 [{s1_tf}] {s1_status} ({s1_pts}/100): {s1_reason} || Motor técnico actual: {reason}"
        if stage in ("PREPARACIÓN","ACTIVACIÓN","CONFIRMACIÓN"):
            db.save_signal(t.mint,now(),stage,pts,reason)
            old=db.state(t.mint)
            if not old or old["stage"]!=stage:
                send(f"{stage} | {t.symbol or t.name or t.mint}\nScore: {pts}/100\n{reason}\nRiesgo on-chain: NO VERIFICADO\n{t.url or ''}")
                db.set_state(t.mint,stage)


def public_telegram_cycle():
    """Poll public Telegram previews and link contract-bearing posts to market data."""
    from scanner.telegram_public import fetch_all
    from scanner.config import TELEGRAM_PUBLIC_ENABLED, TELEGRAM_POLL_SECONDS
    if not TELEGRAM_PUBLIC_ENABLED:
        return {"status": "disabled", "new_posts": 0, "channels": []}
    from datetime import datetime, timezone
    checked=now(); new_posts=0; channel_results=fetch_all()
    for result in channel_results:
        posts=result.get("posts",[])
        db.save_channel(result.get("label",result["username"]),result["username"],result["status"],result.get("error"),result.get("checked",checked),len(posts))
        for p in posts:
            if not p.get("mint"):
                continue
            if db.save_public_post(result.get("label",result["username"]),result["username"],p,checked):
                new_posts+=1
    calls=db.telegram_posts(160)
    if calls.empty:
        return {"status":"ok", "new_posts":new_posts, "channels":channel_results}
    unique=calls.dropna(subset=["mint"]).drop_duplicates("mint")
    if unique.empty:
        return {"status":"ok", "new_posts":new_posts, "channels":channel_results}
    start=(int(time.time()//TELEGRAM_POLL_SECONDS)*12) % len(unique)
    order=[(start+i) % len(unique) for i in range(min(12,len(unique)))]
    recent=unique.iloc[order]
    for _,call in recent.iterrows():
        mint=call.mint
        token_row=db.tokens()
        found=token_row[token_row.mint==mint] if not token_row.empty else token_row
        if found.empty:
            pairs=dex_pairs(mint)
            sol=[p for p in pairs if p.get("chainId")=="solana"]
            if sol:
                pair=max(sol,key=lambda p:num((p.get("liquidity") or {}).get("usd")))
                t=normalize_pair(pair,"Telegram caller")
                if t.get("mint"):
                    db.put_token(t); db.snapshot(t)
                    found=db.tokens(); found=found[found.mint==mint]
        if found.empty: continue
        t=found.iloc[0]
        pts=None; stage=None
        if t.pool:
            candles=db.candles(t.pool)
            if not candles.empty:
                pts,stage,_=score(candles,float(t.liquidity or 0),int(t.buys5m or 0),int(t.sells5m or 0))
        matching=calls[calls.mint==mint]
        for _,post in matching.iterrows():
            db.update_call_market(post.username,post.post_id,entry_price=float(t.price) if pd.notna(t.price) and float(t.price)>0 else None,
                entry_mcap=None,entry_liquidity=float(t.liquidity) if pd.notna(t.liquidity) else None,
                current_price=float(t.price) if pd.notna(t.price) and float(t.price)>0 else None,
                technical_score=pts,technical_stage=stage,checked=checked)
    return {"status":"ok", "new_posts":new_posts, "channels":channel_results}
