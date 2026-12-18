import os
from dotenv import load_dotenv
load_dotenv()
POLL_SECONDS=max(90,int(os.getenv("POLL_SECONDS","120")))
GECKO_CALLS_PER_MINUTE=min(9,max(1,int(os.getenv("GECKO_CALLS_PER_MINUTE","8"))))
MAX_TRACKED_POOLS=max(5,int(os.getenv("MAX_TRACKED_POOLS","12")))
MIN_LIQUIDITY_USD=float(os.getenv("MIN_LIQUIDITY_USD","5000"))
TELEGRAM_BOT_TOKEN=os.getenv("TELEGRAM_BOT_TOKEN","").strip()
TELEGRAM_CHAT_ID=os.getenv("TELEGRAM_CHAT_ID","").strip()
DEX="https://api.dexscreener.com"
GECKO="https://api.geckoterminal.com/api/v2"
CMC_BASE="https://pro-api.coinmarketcap.com/public-api"
TELEGRAM_PUBLIC_ENABLED=os.getenv("TELEGRAM_PUBLIC_ENABLED","true").lower() in ("1","true","yes","on")
TELEGRAM_POLL_SECONDS=max(180,int(os.getenv("TELEGRAM_POLL_SECONDS","300")))

AXIOM_ENABLED=os.getenv("AXIOM_TRENDING_ENABLED","true").lower() in ("1","true","yes","on")
AXIOM_TRENDING_PERIODS=tuple(x.strip().lower() for x in os.getenv("AXIOM_TRENDING_PERIODS","5m,1h,6h,24h,7d").split(",") if x.strip())
AXIOM_STORAGE_DIR=os.getenv("AXIOM_STORAGE_DIR","data/axiom_auth")
