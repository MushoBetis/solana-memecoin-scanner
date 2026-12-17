import sqlite3
from pathlib import Path
import pandas as pd
Path("data").mkdir(exist_ok=True)
DB="data/scanner.db"
def conn():
    c=sqlite3.connect(DB,timeout=30); c.row_factory=sqlite3.Row; return c

def init():
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS tokens(mint TEXT PRIMARY KEY,name TEXT,symbol TEXT,source TEXT,url TEXT,pool TEXT,dex TEXT,price REAL,liquidity REAL,volume24 REAL,buys5m INTEGER,sells5m INTEGER,updated TEXT);
        CREATE TABLE IF NOT EXISTS candles(pool TEXT,ts INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(pool,ts));\n        CREATE TABLE IF NOT EXISTS candles_5m(pool TEXT,ts INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(pool,ts));
        CREATE TABLE IF NOT EXISTS snapshots(mint TEXT,ts TEXT,price REAL,liquidity REAL,volume24 REAL,buys5m INTEGER,sells5m INTEGER);
        CREATE TABLE IF NOT EXISTS signals(id INTEGER PRIMARY KEY,mint TEXT,ts TEXT,stage TEXT,score REAL,reason TEXT);
        CREATE TABLE IF NOT EXISTS alert_state(mint TEXT PRIMARY KEY,stage TEXT);
        CREATE TABLE IF NOT EXISTS telegram_channels(username TEXT PRIMARY KEY,label TEXT,status TEXT,error TEXT,last_checked TEXT,post_count INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS telegram_posts(
          username TEXT NOT NULL, post_id TEXT NOT NULL, label TEXT, posted_at TEXT, seen_at TEXT,
          message TEXT, message_url TEXT, mint TEXT, symbol TEXT, reported_mcap REAL, reported_liquidity REAL, reported_volume REAL, reported_holders INTEGER, reported_top10_pct REAL,
          entry_price REAL, entry_mcap REAL, entry_liquidity REAL, entry_captured_at TEXT,
          current_price REAL, max_multiple REAL, technical_score REAL, technical_stage TEXT,
          last_market_check TEXT, PRIMARY KEY(username,post_id));
        CREATE INDEX IF NOT EXISTS idx_tg_posts_mint ON telegram_posts(mint);
        ''')
        cols={r[1] for r in c.execute("PRAGMA table_info(telegram_posts)").fetchall()}
        for name,sqltype in (("reported_volume","REAL"),("reported_holders","INTEGER"),("reported_top10_pct","REAL")):
            if name not in cols:
                c.execute(f"ALTER TABLE telegram_posts ADD COLUMN {name} {sqltype}")

def put_token(t):
    with conn() as c:
        c.execute('''INSERT INTO tokens VALUES(:mint,:name,:symbol,:source,:url,:pool,:dex,:price,:liquidity,:volume24,:buys5m,:sells5m,:updated)
        ON CONFLICT(mint) DO UPDATE SET
        name=COALESCE(excluded.name,tokens.name),
        symbol=COALESCE(excluded.symbol,tokens.symbol),
        source=CASE WHEN excluded.source='CoinMarketCap' OR tokens.source IS NULL OR tokens.source='GeckoTerminal' THEN excluded.source ELSE tokens.source END,
        url=CASE WHEN tokens.source='CoinMarketCap' THEN tokens.url WHEN excluded.source='CoinMarketCap' THEN excluded.url ELSE COALESCE(excluded.url,tokens.url) END,
        pool=CASE WHEN tokens.source='CoinMarketCap' THEN tokens.pool WHEN excluded.source='CoinMarketCap' OR tokens.source='GeckoTerminal' THEN excluded.pool ELSE COALESCE(tokens.pool,excluded.pool) END,
        dex=COALESCE(excluded.dex,tokens.dex),price=excluded.price,liquidity=excluded.liquidity,
        volume24=excluded.volume24,buys5m=excluded.buys5m,sells5m=excluded.sells5m,updated=excluded.updated''',t)

def snapshot(t):
    with conn() as c: c.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?)",(t["mint"],t["updated"],t["price"],t["liquidity"],t["volume24"],t["buys5m"],t["sells5m"]))

def put_candles(pool,rows):
    with conn() as c:
        for r in rows:
            c.execute("""INSERT INTO candles VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(pool,ts) DO UPDATE SET open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,volume=excluded.volume""",
            (pool,int(r[0]),*map(float,r[1:6])))

def tokens():
    with conn() as c: return pd.read_sql_query("SELECT * FROM tokens ORDER BY updated DESC",c)
def candles(pool):
    with conn() as c: return pd.read_sql_query("SELECT * FROM candles WHERE pool=? ORDER BY ts",c,params=(pool,))
def signals():
    with conn() as c: return pd.read_sql_query("SELECT * FROM signals ORDER BY id DESC LIMIT 300",c)
def save_signal(mint,ts,stage,score,reason):
    with conn() as c: c.execute("INSERT INTO signals(mint,ts,stage,score,reason) VALUES(?,?,?,?,?)",(mint,ts,stage,score,reason))
def state(mint):
    with conn() as c: return c.execute("SELECT stage FROM alert_state WHERE mint=?",(mint,)).fetchone()
def set_state(mint,stage):
    with conn() as c: c.execute("INSERT INTO alert_state VALUES(?,?) ON CONFLICT(mint) DO UPDATE SET stage=excluded.stage",(mint,stage))

def save_channel(label, username, status, error, checked, post_count):
    with conn() as c:
        c.execute('''INSERT INTO telegram_channels(username,label,status,error,last_checked,post_count) VALUES(?,?,?,?,?,?)
        ON CONFLICT(username) DO UPDATE SET label=excluded.label,status=excluded.status,error=excluded.error,last_checked=excluded.last_checked,post_count=excluded.post_count''',
        (username,label,status,error,checked,post_count))

def save_public_post(label, username, p, seen_at):
    with conn() as c:
        c.execute('''INSERT OR IGNORE INTO telegram_posts(username,post_id,label,posted_at,seen_at,message,message_url,mint,symbol,reported_mcap,reported_liquidity,reported_volume,reported_holders,reported_top10_pct)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(username,p["post_id"],label,p.get("posted_at"),seen_at,p.get("text"),p.get("url"),p.get("mint"),p.get("symbol"),p.get("reported_mcap"),p.get("reported_liquidity"),p.get("reported_volume"),p.get("reported_holders"),p.get("reported_top10_pct")))
        return c.execute("SELECT changes()").fetchone()[0] == 1

def telegram_posts(limit=500):
    with conn() as c: return pd.read_sql_query("SELECT * FROM telegram_posts ORDER BY COALESCE(posted_at,seen_at) DESC LIMIT ?",c,params=(limit,))
def telegram_channels():
    with conn() as c: return pd.read_sql_query("SELECT * FROM telegram_channels ORDER BY label",c)

def update_call_market(username, post_id, entry_price=None, entry_mcap=None, entry_liquidity=None, current_price=None, technical_score=None, technical_stage=None, checked=None):
    with conn() as c:
        row=c.execute("SELECT entry_price,max_multiple FROM telegram_posts WHERE username=? AND post_id=?",(username,post_id)).fetchone()
        if not row: return
        ep=row["entry_price"] or entry_price
        old_mult=row["max_multiple"] or 1.0
        mult=max(old_mult,(current_price/ep) if ep and current_price and ep>0 else 1.0)
        c.execute('''UPDATE telegram_posts SET entry_price=COALESCE(entry_price,?),entry_mcap=COALESCE(entry_mcap,?),entry_liquidity=COALESCE(entry_liquidity,?),entry_captured_at=CASE WHEN entry_price IS NULL AND ? IS NOT NULL THEN ? ELSE entry_captured_at END,current_price=COALESCE(?,current_price),max_multiple=?,technical_score=COALESCE(?,technical_score),technical_stage=COALESCE(?,technical_stage),last_market_check=? WHERE username=? AND post_id=?''',
        (entry_price,entry_mcap,entry_liquidity,entry_price,checked,current_price,mult,technical_score,technical_stage,checked,username,post_id))

def caller_stats():
    with conn() as c:
        q1 = """WITH ranked AS (
          SELECT label,username,mint,max_multiple,
                 ROW_NUMBER() OVER(PARTITION BY username,mint ORDER BY COALESCE(posted_at,seen_at) ASC) AS rn
          FROM telegram_posts WHERE mint IS NOT NULL
        )
        SELECT label,username,COUNT(*) AS calls,COUNT(max_multiple) AS measured,
          AVG(CASE WHEN max_multiple IS NOT NULL THEN CASE WHEN max_multiple>=2 THEN 1.0 ELSE 0.0 END END)*100 AS pct_2x,
          AVG(max_multiple) AS avg_max_multiple
        FROM ranked WHERE rn=1 GROUP BY username,label ORDER BY calls DESC"""
        q2 = """WITH ranked AS (
          SELECT username,mint,max_multiple,
                 ROW_NUMBER() OVER(PARTITION BY username,mint ORDER BY COALESCE(posted_at,seen_at) ASC) AS rn
          FROM telegram_posts WHERE mint IS NOT NULL
        ) SELECT username,max_multiple FROM ranked WHERE rn=1 AND max_multiple IS NOT NULL"""
        first_calls=pd.read_sql_query(q1,c)
        observations=pd.read_sql_query(q2,c)
    if not first_calls.empty and not observations.empty:
        med=observations.groupby("username").max_multiple.median()
        first_calls["median_max_multiple"]=first_calls.username.map(med)
    else:
        first_calls["median_max_multiple"]=None
    return first_calls


def put_candles_5m(pool, rows):
    with conn() as c:
        for r in rows:
            c.execute("""INSERT INTO candles_5m VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(pool,ts) DO UPDATE SET open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,volume=excluded.volume""",
            (pool,int(r[0]),*map(float,r[1:6])))

def candles_5m(pool):
    with conn() as c:
        return pd.read_sql_query("SELECT * FROM candles_5m WHERE pool=? ORDER BY ts",c,params=(pool,))
