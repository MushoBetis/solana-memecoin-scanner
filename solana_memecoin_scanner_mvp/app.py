import time,streamlit as st,pandas as pd,plotly.express as px
from streamlit_autorefresh import st_autorefresh
from scanner import db
from scanner.config import POLL_SECONDS,MIN_LIQUIDITY_USD,TELEGRAM_POLL_SECONDS,TELEGRAM_PUBLIC_ENABLED
from engine import cycle,public_telegram_cycle
from scanner.indicators import enrich
st.set_page_config(page_title="Solana Memecoin Scanner",page_icon="🛰️",layout="wide")
db.init()
st.title("🛰️ Solana Memecoin Scanner")
st.caption("MVP · CoinMarketCap prioritario · DexScreener alternativo · sin wallet")
if "last" not in st.session_state:st.session_state.last=0
if "last_tg" not in st.session_state:st.session_state.last_tg=0
with st.sidebar:
    st.write(f"Mercado: {POLL_SECONDS}s | Telegram público: {TELEGRAM_POLL_SECONDS}s | Liquidez mínima: ${MIN_LIQUIDITY_USD:,.0f}")
    if st.button("Ejecutar ciclo de mercado ahora",type="primary"):
        with st.spinner("Consultando CoinMarketCap, DexScreener y GeckoTerminal..."):
            try:cycle();st.session_state.last=time.time();st.success("Ciclo de mercado completado")
            except Exception as e:st.error(str(e))
    if TELEGRAM_PUBLIC_ENABLED and st.button("Consultar canales públicos ahora"):
        with st.spinner("Leyendo las vistas públicas de Telegram sin iniciar sesión..."):
            try:
                result=public_telegram_cycle();st.session_state.last_tg=time.time()
                st.success(f"Consulta completada. Nuevas llamadas detectadas: {result['new_posts']}")
            except Exception as e:st.error(str(e))
    st.caption("El proceso debe permanecer abierto para seguir recopilando datos. Telegram público no requiere cuenta, sesión ni cookies.")
st_autorefresh(interval=POLL_SECONDS*1000,key="refresh")
if time.time()-st.session_state.last>=POLL_SECONDS:
    try:cycle();st.session_state.last=time.time()
    except Exception as e:st.warning(f"Actualización de mercado incompleta: {e}")
if TELEGRAM_PUBLIC_ENABLED and time.time()-st.session_state.last_tg>=TELEGRAM_POLL_SECONDS:
    try:public_telegram_cycle();st.session_state.last_tg=time.time()
    except Exception as e:st.warning(f"Consulta Telegram incompleta: {e}")
tokens=db.tokens(); sig=db.signals(); calls=db.telegram_posts(); channels=db.telegram_channels(); stats=db.caller_stats()
a,b,c,d=st.columns(4);a.metric("Tokens",len(tokens));b.metric("Pools con liquidez",int((tokens.liquidity.fillna(0)>0).sum()) if len(tokens) else 0);c.metric("Señales técnicas",len(sig));d.metric("Calls Telegram",len(calls))
t1,t2,t3,t4,t5,t6=st.tabs(["Ranking mercado","Tokens e indicadores","Señales técnicas","Telegram callers","Guía de uso","Limitaciones"])
with t1:
    if tokens.empty:st.info("Todavía no hay tokens descubiertos.")
    else:
        view=tokens.copy()
        st.dataframe(view[["symbol","name","mint","dex","price","liquidity","volume24","buys5m","sells5m","source","url"]].sort_values("liquidity",ascending=False),use_container_width=True,hide_index=True)
with t2:
    if not tokens.empty:
        opts={f"{r.symbol or r.name or r.mint} | {r.mint[:8]}":r.mint for r in tokens.itertuples()}
        mint=opts[st.selectbox("Token",list(opts))];row=tokens[tokens.mint==mint].iloc[0]
        st.code(mint);st.write(f"Liquidez: ${row.liquidity:,.0f} | Volumen 24h: ${row.volume24:,.0f}")
        if row.url:st.markdown(f"[Abrir mercado ({row.source})]({row.url})")
        if row.pool:
            z=db.candles(row.pool)
            if not z.empty:
                f=enrich(z);st.plotly_chart(px.line(f,x=pd.to_datetime(f.ts,unit="s"),y="close",title="Precio OHLCV · velas 1m"),use_container_width=True)
                last=f.iloc[-1];cols=st.columns(8)
                for col,label,key in zip(cols,["RSI14","ATR14","BBWP","RVOL","CMF20","MFI14","EMA9","EMA21"],["rsi14","atr14","bbwp","rvol","cmf20","mfi14","ema9","ema21"]):
                    col.metric(label,"—" if pd.isna(last[key]) else f"{last[key]:.4g}")
                st.caption("BBWP es un percentil aproximado calculado con el histórico disponible; con pocas velas puede ser inestable.")
            else:st.info("Aún no hay velas OHLCV disponibles. Se intenta CoinMarketCap primero y GeckoTerminal como alternativa.")
    else:st.info("Aún no hay tokens para analizar.")
with t3:
    st.write("Las fases son filtros experimentales, no recomendaciones de compra. La puntuación combina aportaciones continuas de indicadores; no es una probabilidad de éxito.")
    if sig.empty:
        st.info("Aún no hay señales.")
    else:
        signals_view=sig.copy()
        signals_view=signals_view.sort_values("id",ascending=False).drop_duplicates("mint",keep="first").sort_values("score",ascending=False)
        if not tokens.empty:
            token_names=tokens[["mint","symbol","name","url"]].drop_duplicates("mint")
            signals_view=signals_view.merge(token_names,on="mint",how="left")
        else:
            signals_view["symbol"]=None;signals_view["name"]=None;signals_view["url"]=None
        signals_view["token"]=signals_view.apply(lambda r: (str(r.get("symbol") or r.get("name") or "Token") + " · " + str(r["mint"])[:6] + "…" + str(r["mint"])[-4:]),axis=1)
        signals_view["score_display"]=signals_view["score"].map(lambda v: f"{float(v):.2f}/100")
        signals_view["reason"]=signals_view["reason"].fillna("Sin descripción")
        signals_view=signals_view.rename(columns={"stage":"Fase","reason":"Indicadores y aportación","mint":"Contrato","url":"Abrir token"})
        signals_view=signals_view[["token","score_display","Fase","Indicadores y aportación","Contrato","Abrir token"]]
        st.dataframe(
            signals_view,
            use_container_width=True,
            hide_index=True,
            height=min(620, 90+len(signals_view)*58),
            column_config={
                "token":st.column_config.TextColumn("Token",width="medium"),
                "score_display":st.column_config.TextColumn("Puntuación",width="small",help="Puntuación continua de 0 a 100. No representa probabilidad."),
                "Fase":st.column_config.TextColumn("Fase",width="small"),
                "Indicadores y aportación":st.column_config.TextColumn("Indicadores y aportación",width="large"),
                "Contrato":st.column_config.TextColumn("Contrato",width="medium"),
                "Abrir token":st.column_config.LinkColumn("Gráfico",display_text="Abrir mercado",width="medium")
            }
        )
        st.caption("Se muestra la señal más reciente de cada contrato. Se ha retirado ts de la vista para dar espacio a la puntuación y a la explicación. Las aportaciones parciales muestran qué factores contribuyen al resultado.")
with t4:
    st.subheader("Estado de los canales públicos")
    if channels.empty:st.info("Todavía no se ha consultado Telegram.")
    else:
        st.dataframe(channels[["label","username","status","last_checked","post_count","error"]],use_container_width=True,hide_index=True)
    st.caption("Estado 'preview_unavailable' significa que Telegram no ofreció un feed público parseable en esa consulta; no significa que el canal sea privado ni que haya dejado de existir.")
    st.subheader("Calidad observada por caller")
    if stats.empty:st.info("Se necesitan publicaciones con contrato y datos de mercado para calcular estadísticas.")
    else:
        stats=stats.copy()
        stats["sample_size"]=stats.measured.map(lambda n: "Muestra pequeña" if n<20 else ("Muestra media" if n<50 else "Muestra mayor"))
        st.dataframe(stats,use_container_width=True,hide_index=True)
    st.caption("La muestra comienza cuando el scanner detecta una publicación. El precio de entrada es el primer precio que consigue capturar, no necesariamente el precio exacto al publicar. El máximo observado depende de la frecuencia de muestreo; no es backtest ni rentabilidad ejecutable.")
    st.subheader("Llamadas capturadas y filtros")
    if calls.empty:st.info("No hay calls con contrato Solana detectadas todavía.")
    else:
        show=calls.copy()
        f1,f2,f3=st.columns(3)
        min_call_liq=f1.number_input("Liquidez mínima USD",min_value=0,value=int(MIN_LIQUIDITY_USD),step=1000,key="call_liq")
        min_call_score=f2.slider("Puntuación técnica mínima",min_value=0,max_value=100,value=60,step=5,key="call_score")
        max_top10=f3.slider("Top 10 máximo (%)",min_value=0,max_value=100,value=100,step=5,key="call_top10")
        actual_liq=show.entry_liquidity.combine_first(show.reported_liquidity)
        liq_ok=actual_liq.isna() | (actual_liq>=min_call_liq)
        score_ok=show.technical_score.isna() | (show.technical_score>=min_call_score)
        top_ok=show.reported_top10_pct.isna() | (show.reported_top10_pct<=max_top10)
        passed=liq_ok & score_ok & top_ok
        pending=passed & (actual_liq.isna() | show.technical_score.isna() | show.reported_top10_pct.isna())
        show["filter_status"]="DESCARTADA"
        show.loc[passed & ~pending,"filter_status"]="PASA FILTROS"
        show.loc[pending,"filter_status"]="PENDIENTE DE DATOS"
        show=show[show.filter_status!="DESCARTADA"].copy()
        if "posted_at" in show: show["posted_at"]=pd.to_datetime(show.posted_at,errors="coerce",utc=True)
        if "entry_captured_at" in show:
            captured=pd.to_datetime(show.entry_captured_at,errors="coerce",utc=True)
            posted=pd.to_datetime(show.posted_at,errors="coerce",utc=True)
            show["capture_delay_min"]=(captured-posted).dt.total_seconds()/60
        st.caption(f"{int((show.filter_status=='PASA FILTROS').sum())} llamadas pasan los filtros; {int((show.filter_status=='PENDIENTE DE DATOS').sum())} siguen pendientes de datos.")
        st.dataframe(show[["filter_status","label","posted_at","symbol","mint","reported_mcap","reported_liquidity","reported_volume","reported_holders","reported_top10_pct","entry_price","current_price","max_multiple","capture_delay_min","technical_score","technical_stage","message_url"]],use_container_width=True,hide_index=True)
        st.caption("Se guardan únicamente mensajes que contienen un contrato Solana reconocible. MC, volumen, holders y Top 10 proceden del propio mensaje y no están verificados on-chain. Los mensajes sin CA no se clasifican automáticamente para evitar asociar tickers ambiguos.")
with t5:
    st.markdown("""
### Instalación en Windows
1. Descarga y descomprime el ZIP en una carpeta normal, por ejemplo `C:\\SolanaScanner`.
2. Instala **Python 3.11 o superior** desde python.org. Durante la instalación marca **Add Python to PATH**.
3. Haz doble clic en `start.bat`. La primera ejecución crea un entorno virtual e instala dependencias; puede tardar unos minutos.
4. Se abrirá el dashboard en el navegador. Si no se abre, copia la dirección local que aparece en la consola (normalmente `http://localhost:8501`).
5. Mantén abierta la ventana negra de la consola mientras quieras que el scanner recopile datos. Si el PC entra en suspensión, deja de actualizar.

### 1) Ranking mercado
Muestra tokens descubiertos prioritariamente por CoinMarketCap DEX; DexScreener y GeckoTerminal cubren contratos que CMC no encuentre. Ordena por liquidez. Revisa contrato, DEX, volumen y número de compras/ventas. El descubrimiento no cubre todos los tokens de Solana.

### 2) Tokens e indicadores
Selecciona un token para ver su contrato, enlace de mercado (CoinMarketCap cuando está disponible) y velas de un minuto disponibles. RSI mide momentum; ATR estima rango/volatilidad; BBWP aproxima la posición de la anchura de Bollinger frente a su propio historial; RVOL compara volumen con su media; CMF y MFI aproximan presión de flujo. EMA9/21/50 y MACD ayudan a estudiar tendencia y aceleración. Ninguno predice por sí solo un breakout.

### 3) Señales técnicas
PREPARACIÓN significa confluencia preliminar (compresión, mínimos crecientes u otros factores). ACTIVACIÓN indica proximidad a resistencia con puntuación alta. CONFIRMACIÓN requiere superar la resistencia definida por la lógica actual. Los umbrales son heurísticos y deben calibrarse con backtest; no son señales de compra.

### 4) Telegram callers
El scanner consulta las páginas públicas `t.me/s/usuario`, sin iniciar sesión, usar cookies, API ID ni API hash. Busca contratos Solana en los mensajes, guarda canal/hora/enlace y contrasta el token primero con CoinMarketCap DEX y, si no aparece, con DexScreener. Si el contrato no aparece, no intenta adivinar por ticker. La tabla de calidad muestra resultados observados desde la primera captura; no representa todo el historial del caller ni PnL real. `max_multiple` es el máximo que el scanner alcanzó a observar entre sondeos.

### 5) Alertas Telegram
Opcional y distinto de leer canales: crea tu propio bot y añade `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` al archivo `.env` para recibir alertas del scanner. No es necesario para monitorizar los cuatro canales públicos.

### Actualización y parada
El ciclo de mercado se ejecuta cada 120 segundos por defecto y Telegram cada 300 segundos. Puedes forzar consultas desde la barra lateral. Para parar, cierra la consola o pulsa Ctrl+C. La base local se guarda en `data/scanner.db`; no borres ese archivo si quieres conservar el historial.
""")
with t6:
    st.warning("Cobertura de tokens no exhaustiva. Las vistas públicas de Telegram solo exponen un tramo reciente del feed y pueden redirigir, limitar o cambiar su HTML. No hay garantía de tiempo real ni de historial completo.")
    st.write("CoinMarketCap DEX (prioritario) + DexScreener (fallback) + GeckoTerminal (OHLCV fallback) + vistas públicas de Telegram. SQLite local. Alertas de tu propio bot opcionales.")
    st.write("No implementado/verificado: holder concentration completa, deployer/wallet clusters, detección fiable de wash trading, buyer acceleration a nivel de trades y backtest histórico DacityCoin/ApeonX.")
    st.write("No se conecta ninguna wallet, no se firman transacciones y no se ejecutan compras/ventas. No introduzcas seed phrases ni claves privadas.")
