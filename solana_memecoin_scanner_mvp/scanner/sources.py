import time,requests
from datetime import datetime,timezone
from .config import DEX,GECKO,GECKO_CALLS_PER_MINUTE,CMC_BASE

S=requests.Session()
S.headers.update({"User-Agent":"SolanaMemecoinResearchScanner/0.2","Accept":"application/json"})
last=0.0
gap=60/GECKO_CALLS_PER_MINUTE
cmc_last=0.0
cmc_gap=60/GECKO_CALLS_PER_MINUTE

def now():
    return datetime.now(timezone.utc).isoformat()

def get(url,params=None,headers=None):
    r=S.get(url,params=params,headers=headers,timeout=20)
    if r.status_code==429:
        raise RuntimeError("HTTP 429: límite público alcanzado")
    r.raise_for_status()
    return r.json()

def _data(payload):
    if isinstance(payload,dict):
        return payload.get("data",payload)
    return payload

def cmc_get(path,params=None):
    """CoinMarketCap keyless public API. The public endpoint is IP-rate-limited."""
    global cmc_last
    time.sleep(max(0,cmc_gap-(time.monotonic()-cmc_last)))
    url=f"{CMC_BASE}{path}"
    for attempt in range(3):
        try:
            result=get(url,params)
            cmc_last=time.monotonic()
            return _data(result)
        except RuntimeError as e:
            if "429" not in str(e) or attempt==2:
                raise
            time.sleep(2**attempt)
    return []

def cmc_discovery():
    """Latest active Solana DEX pairs, sorted by 24h volume."""
    try:
        rows=cmc_get("/v4/dex/spot-pairs/latest",{
            "network_slug":"solana","limit":100,"sort":"volume_24h","sort_dir":"desc",
            "aux":"num_transactions_24h,24h_no_of_buys,24h_no_of_sells,pool_created,holders"
        })
        return rows if isinstance(rows,list) else []
    except Exception as e:
        print("CoinMarketCap discovery:",e)
        return []

def cmc_pairs_for_token(mint):
    """Find CMC-indexed Solana pools for a specific token contract."""
    try:
        rows=cmc_get("/v4/dex/spot-pairs/latest",{
            "network_slug":"solana","base_asset_contract_address":mint,"limit":10,
            "sort":"liquidity","sort_dir":"desc",
            "aux":"num_transactions_24h,24h_no_of_buys,24h_no_of_sells,pool_created,holders"
        })
        return rows if isinstance(rows,list) else []
    except Exception as e:
        print("CoinMarketCap token lookup:",e)
        return []

def cmc_ohlcv(pool, interval="5min", limit=500):
    """Return CMC OHLCV candles in the scanner's [ts,o,h,l,c,v] format."""
    try:
        rows=cmc_get("/v1/k-line/candles",{
            "platform":"solana","address":pool,"interval":interval,"limit":limit,"unit":"usd","pm":"p"
        })
        out=[]
        if isinstance(rows,dict):
            rows=rows.get("candles") or rows.get("list") or []
        for row in rows or []:
            if not isinstance(row,(list,tuple)) or len(row)<6:
                continue
            o,h,l,c,v,ts=row[:6]
            out.append([int(ts),float(o),float(h),float(l),float(c),float(v)])
        return out
    except Exception as e:
        print("CoinMarketCap OHLCV:",e)
        return []

def dex_discovery():
    out=[]
    for ep in ("token-profiles/latest/v1","token-boosts/latest/v1"):
        try:
            out += [x for x in get(f"{DEX}/{ep}") if x.get("chainId")=="solana" and x.get("tokenAddress")]
        except Exception as e:
            print("DexScreener discovery:",e)
    return out

def dex_pairs(mint):
    try:
        return get(f"{DEX}/token-pairs/v1/solana/{mint}")
    except Exception as e:
        print("DexScreener pairs:",e)
        return []

def gecko(path,params=None):
    global last
    time.sleep(max(0,gap-(time.monotonic()-last)))
    x=get(GECKO+path,params,{"Accept":"application/json;version=20230302"})
    last=time.monotonic()
    return x

def new_pools():
    try:
        return gecko("/networks/solana/new_pools",{"page":1}).get("data",[])
    except Exception as e:
        print("GeckoTerminal new pools:",e)
        return []

def ohlcv(pool, aggregate=5):
    """Fetch GeckoTerminal minute candles; aggregate=1 supports the fast fallback route."""
    if aggregate not in (1, 5):
        raise ValueError("aggregate must be 1 or 5")
    try:
        x=gecko(f"/networks/solana/pools/{pool}/ohlcv/minute",{
            "aggregate":aggregate,"limit":500,"currency":"usd","token":"base"
        })
        return x.get("data",{}).get("attributes",{}).get("ohlcv_list",[])
    except Exception as e:
        print("GeckoTerminal OHLCV:",e)
        return []
