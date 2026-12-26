import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

WALLETS = {
    "Wallet 1 · scalping rápido": "8KqruPiEAxr8prTSVkP14XG95WAVwpgey1nndpZEY4w",
    "Wallet 3 · posiciones grandes": "Bwdh18LjinKvmaaygPVukBpjisPy1VkrnzKUAYuzHuNc",
    "Wallet 5 · alta frecuencia": "7kqY4o8HY7nF53zmzxmNKe2r1YWwCiFKnRGHkLkwspD1",
}
QUOTE_MINTS = {
    "So11111111111111111111111111111111111111112": "WSOL",
    "EPjFWdd5AufqSSqeM2qN1zybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
}
DB_PATH = Path("data/wallet_research.sqlite")
RPC_URL = "https://mainnet.helius-rpc.com/"

st.set_page_config(page_title="Investigación de wallets", page_icon="🔬", layout="wide")
st.title("🔬 Investigación de wallets Solana")
st.caption("Recopilación on-chain de Wallets 1, 3 y 5 · Solo lectura · Sin conexión a ninguna wallet ni firma de transacciones")

DB_PATH.parent.mkdir(parents=True, exist_ok=True)

def db_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS wallet_transactions (
            wallet TEXT NOT NULL,
            signature TEXT NOT NULL,
            block_time INTEGER,
            slot INTEGER,
            payload TEXT NOT NULL,
            fetched_at INTEGER NOT NULL,
            PRIMARY KEY(wallet, signature)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS swap_candidates (
            wallet TEXT NOT NULL,
            signature TEXT NOT NULL,
            block_time INTEGER,
            mint TEXT,
            direction TEXT,
            token_delta REAL,
            quote_asset TEXT,
            quote_delta REAL,
            confidence TEXT,
            PRIMARY KEY(wallet, signature, mint)
        )
    """)
    conn.commit()
    return conn

def rpc_page(api_key, address, start_ts, page_token=None):
    config = {
        "transactionDetails": "full",
        "encoding": "jsonParsed",
        "maxSupportedTransactionVersion": 1,
        "sortOrder": "desc",
        "limit": 1000,
        "filters": {
            "blockTime": {"gte": start_ts},
            "status": "succeeded",
            "tokenAccounts": "balanceChanged",
        },
    }
    if page_token:
        config["paginationToken"] = page_token
    response = requests.post(
        RPC_URL,
        params={"api-key": api_key},
        json={"jsonrpc": "2.0", "id": 1, "method": "getTransactionsForAddress", "params": [address, config]},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(str(payload["error"]))
    result = payload.get("result") or {}
    return result.get("data") or [], result.get("paginationToken")

def key_string(item):
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return item.get("pubkey") or item.get("pubKey") or ""
    return ""

def token_amount_map(entries, wallet):
    values = {}
    for entry in entries or []:
        if entry.get("owner") != wallet:
            continue
        mint = entry.get("mint")
        if not mint:
            continue
        ui = entry.get("uiTokenAmount") or {}
        amount = ui.get("uiAmount")
        if amount is None:
            try:
                amount = float(ui.get("uiAmountString") or 0)
            except Exception:
                amount = 0
        values[mint] = values.get(mint, 0.0) + float(amount or 0)
    return values

def extract_swap_candidate(wallet, item):
    meta = item.get("meta") or {}
    tx = item.get("transaction") or {}
    message = tx.get("message") or {}
    account_keys = [key_string(x) for x in (message.get("accountKeys") or [])]
    try:
        wallet_index = account_keys.index(wallet)
    except ValueError:
        return None

    pre = meta.get("preBalances") or []
    post = meta.get("postBalances") or []
    if wallet_index >= len(pre) or wallet_index >= len(post):
        return None

    fee_sol = float(meta.get("fee") or 0) / 1e9 if account_keys and account_keys[0] == wallet else 0.0
    sol_change = (float(post[wallet_index]) - float(pre[wallet_index])) / 1e9 + fee_sol

    before = token_amount_map(meta.get("preTokenBalances"), wallet)
    after = token_amount_map(meta.get("postTokenBalances"), wallet)
    deltas = {}
    for mint in set(before) | set(after):
        delta = after.get(mint, 0.0) - before.get(mint, 0.0)
        if abs(delta) > 1e-12:
            deltas[mint] = delta

    traded = [(mint, delta) for mint, delta in deltas.items() if mint not in QUOTE_MINTS]
    if len(traded) != 1:
        return None
    mint, token_delta = traded[0]

    quote_changes = []
    for qmint, qname in QUOTE_MINTS.items():
        qdelta = deltas.get(qmint, 0.0)
        if abs(qdelta) > 1e-12:
            quote_changes.append((qname, qdelta))

    direction = "COMPRA" if token_delta > 0 else "VENTA"
    quote_asset, quote_delta, confidence = "SOL", abs(sol_change), "media"
    if quote_changes:
        quote_changes.sort(key=lambda x: abs(x[1]), reverse=True)
        quote_asset, signed_quote = quote_changes[0]
        quote_delta = abs(signed_quote)
        confidence = "alta" if len(quote_changes) == 1 else "media"
        if (direction == "COMPRA" and signed_quote > 0) or (direction == "VENTA" and signed_quote < 0):
            confidence = "baja"
    else:
        if (direction == "COMPRA" and sol_change >= 0) or (direction == "VENTA" and sol_change <= 0):
            confidence = "baja"
        if quote_delta <= 0:
            quote_asset, quote_delta, confidence = "desconocido", None, "baja"

    return {
        "wallet": wallet,
        "signature": (tx.get("signatures") or [item.get("signature") or ""])[0],
        "block_time": item.get("blockTime"),
        "mint": mint,
        "direction": direction,
        "token_delta": abs(token_delta),
        "quote_asset": quote_asset,
        "quote_delta": quote_delta,
        "confidence": confidence,
    }

def save_batch(conn, wallet, items):
    now = int(time.time())
    for item in items:
        signatures = (item.get("transaction") or {}).get("signatures") or []
        signature = signatures[0] if signatures else item.get("signature")
        if not signature:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO wallet_transactions(wallet,signature,block_time,slot,payload,fetched_at) VALUES(?,?,?,?,?,?)",
            (wallet, signature, item.get("blockTime"), item.get("slot"), json.dumps(item, separators=(",", ":")), now),
        )
        candidate = extract_swap_candidate(wallet, item)
        if candidate:
            conn.execute("""
                INSERT OR REPLACE INTO swap_candidates
                (wallet,signature,block_time,mint,direction,token_delta,quote_asset,quote_delta,confidence)
                VALUES(:wallet,:signature,:block_time,:mint,:direction,:token_delta,:quote_asset,:quote_delta,:confidence)
            """, candidate)
    conn.commit()

def backfill_wallet(api_key, wallet, days, max_transactions, progress):
    start_ts = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    conn = db_conn()
    page_token = None
    total = 0
    pages = 0
    try:
        while total < max_transactions:
            items, next_token = rpc_page(api_key, wallet, start_ts, page_token)
            if not items:
                break
            save_batch(conn, wallet, items)
            total += len(items)
            pages += 1
            progress(total, pages)
            if not next_token or next_token == page_token:
                break
            page_token = next_token
            if len(items) < 1000:
                break
    finally:
        conn.close()
    return total, pages

def load_frames():
    conn = db_conn()
    tx = pd.read_sql_query("SELECT wallet, COUNT(*) AS transactions, MIN(block_time) AS first_time, MAX(block_time) AS last_time FROM wallet_transactions GROUP BY wallet", conn)
    swaps = pd.read_sql_query("SELECT * FROM swap_candidates ORDER BY block_time DESC", conn)
    conn.close()
    return tx, swaps

st.markdown(
    "Esta página crea una base SQLite local con el historial de transacciones de las tres direcciones. "
    "La consulta usa Helius getTransactionsForAddress, que incluye actividad de cuentas de tokens asociadas."
)

api_key = ""
try:
    api_key = st.secrets.get("HELIUS_API_KEY", "")
except Exception:
    pass
if not api_key:
    api_key = st.text_input("Clave API gratuita de Helius", type="password", help="Se utiliza solo durante esta sesión. No la publiques en GitHub ni en el chat.")
    st.caption("Puedes crear una clave en https://dashboard.helius.dev/ . El método de historial está disponible en el plan gratuito, sujeto a sus créditos y límites.")

c1, c2 = st.columns(2)
with c1:
    days = st.selectbox("Antigüedad a consultar", [30, 90, 180, 365, 730], index=3, format_func=lambda x: f"Últimos {x} días")
with c2:
    max_tx = st.selectbox("Máximo de transacciones por wallet", [1000, 3000, 5000, 10000], index=2)

if st.button("Recopilar historial de las 3 wallets", type="primary", disabled=not bool(api_key)):
    overall = st.progress(0)
    status = st.empty()
    results = []
    for idx, (label, wallet) in enumerate(WALLETS.items()):
        status.info(f"Consultando {label}…")
        bar = st.progress(0)
        try:
            def update_progress(total, pages):
                bar.progress(min(total / max_tx, 1.0))
                status.info(f"{label}: {total:,} transacciones descargadas · {pages} páginas")
            total, pages = backfill_wallet(api_key.strip(), wallet, days, max_tx, update_progress)
            results.append((label, total, pages, "OK"))
        except Exception as exc:
            results.append((label, 0, 0, str(exc)[:240]))
        overall.progress((idx + 1) / len(WALLETS))
    st.session_state["wallet_backfill_results"] = results
    status.success("Proceso de recopilación terminado. Revisa los resultados y las tablas inferiores.")

if "wallet_backfill_results" in st.session_state:
    st.subheader("Resultado de la última recopilación")
    st.dataframe(pd.DataFrame(st.session_state["wallet_backfill_results"], columns=["Wallet", "Transacciones recibidas", "Páginas", "Estado"]), use_container_width=True, hide_index=True)

tx_summary, swaps = load_frames()
st.subheader("Base de datos acumulada")
if tx_summary.empty:
    st.info("Todavía no hay historial guardado. Introduce una clave Helius y ejecuta la recopilación.")
else:
    summary = []
    for label, wallet in WALLETS.items():
        row = tx_summary[tx_summary.wallet == wallet]
        count = int(row.iloc[0].transactions) if not row.empty else 0
        first = datetime.fromtimestamp(int(row.iloc[0].first_time), timezone.utc).strftime("%Y-%m-%d") if count and pd.notna(row.iloc[0].first_time) else "—"
        last = datetime.fromtimestamp(int(row.iloc[0].last_time), timezone.utc).strftime("%Y-%m-%d") if count and pd.notna(row.iloc[0].last_time) else "—"
        wallet_swaps = swaps[swaps.wallet == wallet] if not swaps.empty else swaps
        summary.append({"Wallet": label, "Transacciones guardadas": count, "Swaps candidatos": len(wallet_swaps), "Primera fecha UTC": first, "Última fecha UTC": last})
    st.dataframe(pd.DataFrame(summary), use_container_width=True, hide_index=True)

if not swaps.empty:
    st.subheader("Swaps candidatos detectados")
    view = swaps.copy()
    view["Fecha UTC"] = pd.to_datetime(view.block_time, unit="s", utc=True, errors="coerce")
    labels = {wallet: label for label, wallet in WALLETS.items()}
    view["Wallet"] = view.wallet.map(labels)
    st.dataframe(
        view[["Fecha UTC", "Wallet", "direction", "mint", "token_delta", "quote_asset", "quote_delta", "confidence", "signature"]].rename(
            columns={"direction": "Tipo", "mint": "Contrato", "token_delta": "Cantidad token", "quote_asset": "Activo cotizado", "quote_delta": "Cantidad cotizada", "confidence": "Confianza", "signature": "Firma"}
        ),
        use_container_width=True,
        hide_index=True,
    )
    st.download_button("Exportar swaps candidatos CSV", swaps.to_csv(index=False).encode("utf-8"), "wallet_swaps_candidates.csv", "text/csv")
    st.caption("Los candidatos se infieren de cambios de saldo. Las rutas multi-hop, LP, transferencias mezcladas y pagos en varios activos pueden quedar fuera o clasificarse con confianza baja. No son todavía operaciones cerradas ni PnL auditado.")

st.caption("La base SQLite se guarda en data/wallet_research.sqlite dentro del entorno de la app. En Streamlit Cloud el almacenamiento local puede reiniciarse al reiniciar o redeplegar la aplicación; para conservación permanente habrá que conectar una base externa.")
