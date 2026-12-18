"""Authenticated Axiom Discover > Trending ingestion."""
import os
from functools import lru_cache
from .config import AXIOM_ENABLED, AXIOM_TRENDING_PERIODS

def _secret(name):
    value=os.getenv(name,"").strip()
    if value:return value
    try:
        import streamlit as st
        return str(st.secrets.get(name,"")).strip()
    except Exception:
        return ""

@lru_cache(maxsize=1)
def _client():
    # Axiom credentials are read from local environment or Streamlit Secrets.
    from axiomtradeapi import AxiomTradeClient
    return AxiomTradeClient(
        auth_token=_secret("AXIOM_ACCESS_TOKEN") or None,
        refresh_token=_secret("AXIOM_REFRESH_TOKEN") or None,
        cf_clearance=_secret("CF_CLEARANCE") or None,
        storage_dir=os.getenv("AXIOM_STORAGE_DIR", "data/axiom_auth"),
        use_saved_tokens=True,
    )

def fetch_trending():
    """Fetch every configured Discover/Trending window; return only fresh live data."""
    if not AXIOM_ENABLED:
        return {"status":"disabled","tokens":[],"period_counts":{},"error":None}
    access=_secret("AXIOM_ACCESS_TOKEN")
    refresh=_secret("AXIOM_REFRESH_TOKEN")
    if not access and not refresh and not os.path.isdir(os.getenv("AXIOM_STORAGE_DIR","data/axiom_auth")):
        return {"status":"needs_auth","tokens":[],"period_counts":{},"error":"Faltan AXIOM_ACCESS_TOKEN y AXIOM_REFRESH_TOKEN."}
    try:
        client=_client()
    except Exception as exc:
        return {"status":"error","tokens":[],"period_counts":{},"error":str(exc)[:240]}
    combined={}
    counts={}
    errors=[]
    for period in AXIOM_TRENDING_PERIODS:
        try:
            result=client.get_trending_tokens(period,raise_on_error=False,max_cache_age_seconds=900)
            if not isinstance(result,dict) or not result.get("success"):
                errors.append(f"{period}: {result.get('error','respuesta no válida') if isinstance(result,dict) else 'respuesta no válida'}")
                continue
            if result.get("stale") or result.get("serviceAvailable") is False:
                errors.append(f"{period}: Axiom devolvió datos en caché, no se consideran nuevos.")
                continue
            actual=(result.get("timePeriod") or period).lower()
            rows=result.get("tokens") or result.get("data") or []
            counts[period]=len(rows)
            for rank,row in enumerate(rows,1):
                if not isinstance(row,dict): continue
                mint=str(row.get("tokenAddress") or row.get("mint") or "").strip()
                if not mint: continue
                if row.get("chainId") and str(row.get("chainId")).lower() not in ("solana","sol"):
                    continue
                item=combined.setdefault(mint,{"row":row,"periods":set(),"rank":rank})
                item["periods"].add(actual)
                item["rank"]=min(item["rank"],rank)
                # Keep the richest row if Axiom returns the same mint in several windows.
                if len(row)>len(item["row"]): item["row"]=row
        except Exception as exc:
            errors.append(f"{period}: {str(exc)[:180]}")
    return {
        "status":"ok" if combined else ("error" if errors else "empty"),
        "tokens":[{"mint":mint,**item} for mint,item in combined.items()],
        "period_counts":counts,
        "error":" | ".join(errors) if errors else None,
    }
