from scanner import db
import pandas as pd
import time
from scanner.sources import cmc_discovery,cmc_pairs_for_token,cmc_ohlcv,dex_discovery,dex_pairs,new_pools,ohlcv,now
from scanner.config import MAX_TRACKED_POOLS,MIN_LIQUIDITY_USD
from scanner.technical_signals import evaluate, STAGE_3, STAGE_WATCH
from scanner.telegram import send
from scanner.axiom import fetch_trending

def num(x):
    try:return float(x or 0)
    except:return 0.0

def normalize_pair(p,src):
    b=p.get("baseToken") or {}; tx=p.get("txns") or {}; m=tx.get("m5") or {}
    return {"mint":b.get("address"),"name":b.get("name"),"symbol":b.get("symbol"),"source":src,"url":p.get("url"),
    "pool":p.get("pairAddress"),"dex":p.get("dexId"),"price":num(p.get("priceUsd")),
    "liquidity":num((p.get("liquidity") or {}).get("usd")),"volume24":num((p.get("volume") or {}).get("h24")),
    "buys5m":int(m.get("buys") or 0),"sells5m":int(m.get("sells") or 0),"updated":now()}

def normalize_cmc_pair(p):
    mint=p.get("base_asset_contract_address")
    # Ignore common quote assets when a pool is oriented with SOL/stables as its base.
    if not mint or mint in {
        "So11111111111111111111111111111111111111112",
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
    }:return None
    quotes=p.get("quote") or []
    q=quotes[0] if isinstance(quotes,list) and quotes else (quotes.get("USD",{}) if isinstance(quotes,dict) else {})
    return {"mint":mint,"name":p.get("base_asset_name"),"symbol":p.get("base_asset_symbol"),
    "source":"CoinMarketCap","url":f"https://dex.coinmarketcap.com/es/token/solana/{mint}/",
    "pool":p.get("contract_address"),"dex":p.get("dex_slug"),
    "price":num(q.get("price")),"liquidity":num(q.get("liquidity")),
    "volume24":num(q.get("volume_24h")),"buys5m":0,"sells5m":0,"updated":now()}

def normalize_axiom_token(item):
    row=item.get("row") or {}
    mint=item.get("mint") or row.get("tokenAddress") or row.get("mint")
    if not mint:return None
    pair=row.get("pairAddress") or row.get("pairAddressRaw")
    volume=row.get("volume") or 0
    if isinstance(volume,dict):
        volume=volume.get("h24") or volume.get("24h") or volume.get("volume24h") or 0
    return {
        "mint":str(mint),"name":row.get("tokenName") or row.get("name"),
        "symbol":row.get("tokenTicker") or row.get("symbol"),
        "source":"Axiom Trending","url":f"https://dex.coinmarketcap.com/es/token/solana/{mint}/",
        "pool":str(pair) if pair else None,"dex":row.get("exchangeName"),
        "price":num(row.get("priceUsd")),"liquidity":num(row.get("liquidityUsd")),
        "volume24":num(volume),"buys5m":0,"sells5m":0,"updated":now()
    }

def cycle():
    # 0) Axiom Discover > Trending is the priority source. Import every fresh mint
    # from all configured windows before applying the technical-analysis scan quota.
    axiom_result=fetch_trending()
    axiom_imported=0
    for item in axiom_result.get("tokens",[]):
        token=normalize_axiom_token(item)
        if not token:continue
        db.put_token(token)
        db.snapshot(token)
        db.record_axiom_trending(token["mint"],item.get("periods",[]),now(),item.get("rank"))
        axiom_imported+=1

    # 1) CoinMarketCap is the preferred discovery and market-data source.
    cmc_mints=set()
    for p in cmc_discovery():
        t=normalize_cmc_pair(p)
        # Listing is volume-sorted; keep only the first (most active) pool per token.
        if t and t["pool"] and t["mint"] not in cmc_mints:
            db.put_token(t);db.snapshot(t);cmc_mints.add(t["mint"])

    # 2) DexScreener fills gaps when CMC has not indexed a contract.
    fallback_mints=set()
    for x in dex_discovery():
        mint=x.get("tokenAddress")
        if not mint or mint in cmc_mints:continue
        pairs=[p for p in dex_pairs(mint) if p.get("chainId")=="solana"]
        if pairs:
            # Select the deepest available pool so price/liquidity match the candle address.
            pair=max(pairs,key=lambda p:num((p.get("liquidity") or {}).get("usd")))
            t=normalize_pair(pair,"DexScreener")
            if t["mint"] and t["mint"] not in cmc_mints:
                db.put_token(t);db.snapshot(t);fallback_mints.add(t["mint"])

    # 3) GeckoTerminal remains a supplementary discovery fallback for unseen tokens.
    existing=db.tokens()
    known_mints=set(existing.mint.dropna()) if not existing.empty else set()
    for p in new_pools():
        a=p.get("attributes") or {}; rel=p.get("relationships") or {}
        tid=((rel.get("base_token") or {}).get("data") or {}).get("id","")
        mint=tid.split("_",1)[-1] if "_" in tid else ""
        if not mint or not a.get("address") or mint in cmc_mints or mint in fallback_mints or mint in known_mints:continue
        t={"mint":mint,"name":a.get("name"),"symbol":None,"source":"GeckoTerminal","url":None,"pool":a["address"],"dex":None,
        "price":num(a.get("base_token_price_usd")),"liquidity":num(a.get("reserve_in_usd")),
        "volume24":num((a.get("volume_usd") or {}).get("h24")),"buys5m":0,"sells5m":0,"updated":now()}
        db.put_token(t);db.snapshot(t)

    ts=db.tokens()
    if ts.empty:
        return {"axiom_status":axiom_result.get("status"),"axiom_imported":axiom_imported,
                "axiom_period_counts":axiom_result.get("period_counts",{}),"axiom_error":axiom_result.get("error")}
    # Axiom tokens bypass the general minimum-liquidity discovery filter and are
    # scanned first in a fair queue. The per-cycle pool quota still protects APIs.
    axiom_queue=db.axiom_queue_tokens(MAX_TRACKED_POOLS)
    if not axiom_queue.empty:
        queued=set(axiom_queue.mint.dropna())
        rest=ts[(~ts.mint.isin(queued)) & (ts.liquidity.fillna(0)>=MIN_LIQUIDITY_USD)]
        ts=pd.concat([axiom_queue,rest],ignore_index=True).drop_duplicates("mint").head(MAX_TRACKED_POOLS)
    else:
        ts=ts[ts.liquidity.fillna(0)>=MIN_LIQUIDITY_USD].drop_duplicates("pool").head(MAX_TRACKED_POOLS)
    for _,t in ts.iterrows():
        if not isinstance(t.pool,str) or not t.pool:
            # Resolve missing Axiom pair addresses lazily, in bounded batches.
            if t.mint in set(axiom_queue.mint if not axiom_queue.empty else []):
                cmc_matches=[normalize_cmc_pair(p) for p in cmc_pairs_for_token(t.mint)]
                cmc_matches=[p for p in cmc_matches if p and p.get("pool")]
                if cmc_matches:
                    resolved=max(cmc_matches,key=lambda p:p["liquidity"])
                else:
                    pairs=[p for p in dex_pairs(t.mint) if p.get("chainId")=="solana"]
                    resolved=normalize_pair(max(pairs,key=lambda p:num((p.get("liquidity") or {}).get("usd"))),"DexScreener") if pairs else None
                if resolved:
                    db.put_token(resolved);db.snapshot(resolved)
                    refreshed=db.tokens()
                    match=refreshed[refreshed.mint==t.mint]
                    if match.empty:
                        db.mark_axiom_scanned(t.mint,now())
                        continue
                    t=match.iloc[0]
                else:
                    db.mark_axiom_scanned(t.mint,now())
                    continue
            else:
                continue
        # 5m is the standard storage interval. Stage 1 derives 15m from it.
        rows=cmc_ohlcv(t.pool,interval="5min",limit=500)
        if not rows:rows=ohlcv(t.pool,aggregate=5,limit=500)
        if rows:db.put_candles_5m(t.pool,rows)
        candles=db.candles_5m(t.pool)

        # Request 1m only when the 5m history is too short for the agreed fallback.
        candles_1m=db.candles_1m(t.pool)
        if len(candles)<36 and (candles_1m.empty or int(candles_1m.ts.max()) < int(time.time())-180):
            rows_1m=cmc_ohlcv(t.pool,interval="1min",limit=500)
            if not rows_1m:rows_1m=ohlcv(t.pool,aggregate=1,limit=500)
            if rows_1m:db.put_candles_1m(t.pool,rows_1m)
            candles_1m=db.candles_1m(t.pool)
        if candles.empty and candles_1m.empty:
            if t.mint in set(axiom_queue.mint if not axiom_queue.empty else []):
                db.mark_axiom_scanned(t.mint,now())
            continue

        old=db.state(t.mint)
        previous_stage=old["stage"] if old else None
        pts,stage,reason,detector_tf=evaluate(candles,previous_stage,candles_1m)
        # Keep the signal log event-based: record stage transitions, not every polling cycle.
        if stage != previous_stage and "se conserva la etapa anterior" not in reason:
            db.save_signal(t.mint,now(),stage,pts,reason)
        db.set_state(t.mint,stage)
        db.update_signal_cycle(t.mint,now(),stage,pts,reason,t.price)
        if stage==STAGE_3 and previous_stage!=STAGE_3:
            send(f"ALERTA TÉCNICA · {t.symbol or t.name or t.mint}\nCruce alcista MACD confirmado en vela cerrada ({detector_tf})\nPuntuación: {pts}/100\n{reason}\nRiesgo on-chain: NO VERIFICADO\n{t.url or ''}")
        if t.mint in set(axiom_queue.mint if not axiom_queue.empty else []):
            db.mark_axiom_scanned(t.mint,now())
    return {"axiom_status":axiom_result.get("status"),"axiom_imported":axiom_imported,
            "axiom_period_counts":axiom_result.get("period_counts",{}),"axiom_error":axiom_result.get("error")}

def public_telegram_cycle():
    """Poll public Telegram previews and link contract-bearing posts to market data."""
    from scanner.telegram_public import fetch_all
    from scanner.config import TELEGRAM_PUBLIC_ENABLED,TELEGRAM_POLL_SECONDS
    if not TELEGRAM_PUBLIC_ENABLED:
        return {"status":"disabled","new_posts":0,"channels":[]}
    checked=now();new_posts=0;channel_results=fetch_all()
    for result in channel_results:
        posts=result.get("posts",[])
        db.save_channel(result.get("label",result["username"]),result["username"],result["status"],result.get("error"),result.get("checked",checked),len(posts))
        for p in posts:
            if not p.get("mint"):continue
            if db.save_public_post(result.get("label",result["username"]),result["username"],p,checked):new_posts+=1

    calls=db.telegram_posts(1000)
    if calls.empty:return {"status":"ok","new_posts":new_posts,"channels":channel_results}
    unique=calls.dropna(subset=["mint"]).copy()
    if unique.empty:return {"status":"ok","new_posts":new_posts,"channels":channel_results}
    # Track the stalest contracts first, in bounded batches. This keeps old calls
    # under observation instead of only refreshing the newest Telegram messages.
    unique["check_sort"]=pd.to_datetime(unique.last_market_check,errors="coerce",utc=True)
    unique=unique.sort_values("check_sort",ascending=True,na_position="first").drop_duplicates("mint",keep="first")
    recent=unique.head(20)
    for _,call in recent.iterrows():
        mint=call.mint
        token_row=db.tokens()
        found=token_row[token_row.mint==mint] if not token_row.empty else token_row
        previous=found.iloc[0] if not found.empty else None

        # Refresh the quote on every tracking pass: a stored token row alone is stale
        # and would otherwise freeze the card's current price and historical maximum.
        t=None
        cmc_pairs=cmc_pairs_for_token(mint)
        cmc_tokens=[normalize_cmc_pair(p) for p in cmc_pairs]
        cmc_tokens=[x for x in cmc_tokens if x and x.get("pool")]
        if cmc_tokens:
            t=max(cmc_tokens,key=lambda x:x["liquidity"])
        else:
            pairs=dex_pairs(mint)
            sol=[p for p in pairs if p.get("chainId")=="solana"]
            if sol:
                pair=max(sol,key=lambda p:num((p.get("liquidity") or {}).get("usd")))
                t=normalize_pair(pair,"DexScreener")
        if t and t.get("mint"):
            db.put_token(t)
            db.snapshot(t)
        elif previous is not None:
            t=previous
        if t is None:continue
        pts=None;stage=None
        if isinstance(t.pool,str) and t.pool:
            candles=db.candles_5m(t.pool)
            if candles.empty:
                rows=cmc_ohlcv(t.pool,interval="5min",limit=500)
                if not rows:rows=ohlcv(t.pool,aggregate=5,limit=500)
                if rows:db.put_candles_5m(t.pool,rows)
                candles=db.candles_5m(t.pool)
            candles_1m=db.candles_1m(t.pool)
            if len(candles)<36 and (candles_1m.empty or int(candles_1m.ts.max()) < int(time.time())-180):
                rows_1m=cmc_ohlcv(t.pool,interval="1min",limit=500)
                if not rows_1m:rows_1m=ohlcv(t.pool,aggregate=1,limit=500)
                if rows_1m:db.put_candles_1m(t.pool,rows_1m)
                candles_1m=db.candles_1m(t.pool)
            if not candles.empty or not candles_1m.empty:
                old=db.state(mint)
                previous_stage=old["stage"] if old else None
                pts,stage,reason,detector_tf=evaluate(candles,previous_stage,candles_1m)
                if stage!=STAGE_WATCH:
                    db.save_signal(mint,checked,stage,pts,reason)
        matching=calls[calls.mint==mint]
        for _,post in matching.iterrows():
            db.update_call_market(post.username,post.post_id,entry_price=float(t.price) if pd.notna(t.price) and float(t.price)>0 else None,
                entry_mcap=None,entry_liquidity=float(t.liquidity) if pd.notna(t.liquidity) else None,
                current_price=float(t.price) if pd.notna(t.price) and float(t.price)>0 else None,
                technical_score=pts,technical_stage=stage,checked=checked)
    return {"status":"ok","new_posts":new_posts,"channels":channel_results}
