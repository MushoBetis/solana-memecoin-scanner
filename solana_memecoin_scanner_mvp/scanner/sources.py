import time,requests
from datetime import datetime,timezone
from .config import DEX,GECKO,GECKO_CALLS_PER_MINUTE
S=requests.Session(); S.headers.update({"User-Agent":"LocalSolanaResearchScanner/0.1"})
last=0.0; gap=60/GECKO_CALLS_PER_MINUTE
def now(): return datetime.now(timezone.utc).isoformat()
def get(url,params=None,headers=None):
    r=S.get(url,params=params,headers=headers,timeout=20)
    if r.status_code==429: raise RuntimeError("HTTP 429: límite público alcanzado")
    r.raise_for_status(); return r.json()
def dex_discovery():
    out=[]
    for ep in ("token-profiles/latest/v1","token-boosts/latest/v1"):
        try: out += [x for x in get(f"{DEX}/{ep}") if x.get("chainId")=="solana" and x.get("tokenAddress")]
        except Exception as e: print("DexScreener",e)
    return out
def dex_pairs(mint):
    try: return get(f"{DEX}/token-pairs/v1/solana/{mint}")
    except Exception as e: print("pairs",e); return []
def gecko(path,params=None):
    global last
    time.sleep(max(0,gap-(time.monotonic()-last)))
    x=get(GECKO+path,params,{"Accept":"application/json;version=20230302"}); last=time.monotonic(); return x
def new_pools():
    try: return gecko("/networks/solana/new_pools",{"page":1}).get("data",[])
    except Exception as e: print("new pools",e); return []
def ohlcv(pool):
    try:
        # Keep a longer 1m base series; 5m and 15m are derived locally to avoid
        # multiplying calls against GeckoTerminal's public rate limit.
        x=gecko(f"/networks/solana/pools/{pool}/ohlcv/minute",{"aggregate":1,"limit":1000,"currency":"usd","token":"base"})
        return x.get("data",{}).get("attributes",{}).get("ohlcv_list",[])
    except Exception as e: print("ohlcv",e); return []
