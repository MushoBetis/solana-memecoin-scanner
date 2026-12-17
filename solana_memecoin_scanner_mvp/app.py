import time,threading,streamlit as st,pandas as pd,plotly.express as px
from streamlit_autorefresh import st_autorefresh
from scanner import db
from scanner.config import POLL_SECONDS,MIN_LIQUIDITY_USD,TELEGRAM_POLL_SECONDS,TELEGRAM_PUBLIC_ENABLED
from engine import cycle,public_telegram_cycle
from scanner.indicators import enrich
from scanner.telegram_public import CHANNELS
st.set_page_config(page_title="Solana Memecoin Scanner",page_icon="🛰️",layout="wide")
db.init()

@st.cache_resource
def start_background_scanner():
    status={"market":"Pendiente","telegram":"Pendiente"}
    def worker():
        next_market=0
        next_telegram=0
        while True:
            current=time.time()
            if current>=next_market:
                try:
                    cycle()
                    status["market"]="OK · "+time.strftime("%H:%M:%S")
                except Exception as e:
                    status["market"]="Error · "+str(e)[:180]
                next_market=time.time()+POLL_SECONDS
            if TELEGRAM_PUBLIC_ENABLED and current>=next_telegram:
                try:
                    result=public_telegram_cycle()
                    status["telegram"]="OK · "+time.strftime("%H:%M:%S")+f" · {result.get('new_posts',0)} nuevas"
                except Exception as e:
                    status["telegram"]="Error · "+str(e)[:180]
                next_telegram=time.time()+TELEGRAM_POLL_SECONDS
            time.sleep(2)
    threading.Thread(target=worker,daemon=True,name="scanner-background-worker").start()
    return status

worker_status=start_background_scanner()
st.title("🛰️ Solana Memecoin Scanner")
st.caption("MVP · CoinMarketCap prioritario · DexScreener alternativo · sin wallet")
with st.sidebar:
    st.write(f"Mercado: {POLL_SECONDS}s | Telegram público: {TELEGRAM_POLL_SECONDS}s | Liquidez mínima: ${MIN_LIQUIDITY_USD:,.0f}")
    if st.button("Ejecutar ciclo de mercado ahora",type="primary"):
        with st.spinner("Consultando CoinMarketCap, DexScreener y GeckoTerminal..."):
            try:cycle();st.success("Ciclo de mercado completado")
            except Exception as e:st.error(str(e))
    if TELEGRAM_PUBLIC_ENABLED and st.button("Consultar canales públicos ahora"):
        with st.spinner("Leyendo las vistas públicas de Telegram sin iniciar sesión..."):
            try:
                result=public_telegram_cycle()
                st.success(f"Consulta completada. Nuevas llamadas detectadas: {result['new_posts']}")
            except Exception as e:st.error(str(e))
    st.caption("El proceso debe permanecer abierto para seguir recopilando datos. Telegram público no requiere cuenta, sesión ni cookies.")
st_autorefresh(interval=POLL_SECONDS*1000,key="refresh")
st.caption(f"Motor en segundo plano · Mercado: {worker_status['market']} · Telegram: {worker_status['telegram'] if TELEGRAM_PUBLIC_ENABLED else 'Desactivado'}")
tokens=db.tokens(); sig=db.signals(); calls=db.telegram_posts(); channels=db.telegram_channels(); stats=db.caller_stats()
a,b,c,d=st.columns(4);a.metric("Tokens",len(tokens));b.metric("Pools con liquidez",int((tokens.liquidity.fillna(0)>0).sum()) if len(tokens) else 0);c.metric("Señales técnicas",len(sig));d.metric("Calls Telegram",len(calls))
t1,t2,t3,t4=st.tabs(["Ranking mercado","Tokens e indicadores","Telegram callers","Señales técnicas"])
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
            z=db.candles_5m(row.pool)
            if not z.empty:
                f=enrich(z);st.plotly_chart(px.line(f,x=pd.to_datetime(f.ts,unit="s"),y="close",title="Precio OHLCV · velas 5m"),use_container_width=True)
                last=f.iloc[-1];cols=st.columns(8)
                for col,label,key in zip(cols,["RSI14","ATR14","BBWP","RVOL","CMF20","MFI14","EMA9","EMA21"],["rsi14","atr14","bbwp","rvol","cmf20","mfi14","ema9","ema21"]):
                    col.metric(label,"—" if pd.isna(last[key]) else f"{last[key]:.4g}")
                st.caption("BBWP es un percentil aproximado calculado con el histórico disponible; con pocas velas puede ser inestable.")
            else:st.info("Aún no hay velas OHLCV disponibles. Se intenta CoinMarketCap primero y GeckoTerminal como alternativa.")
    else:st.info("Aún no hay tokens para analizar.")
with t3:
    st.subheader("Muro de callers · últimas llamadas con contrato")
    st.caption("Un único feed cronológico con las publicaciones de Alpha X100 Callers, Memes Don't Lies y KOL Signal. Solo aparecen mensajes donde se ha detectado una dirección de contrato Solana.")

    # Keep only the three configured sources; historical records from removed channels stay in the DB.
    active_usernames=set(CHANNELS.values())
    wall=calls[calls.username.isin(active_usernames)].copy() if not calls.empty else calls.copy()

    # Three compact source panels make channel health visible at a glance.
    status_by_user={r.username:r for r in channels.itertuples()} if not channels.empty else {}
    count_by_user=wall.groupby("username").size().to_dict() if not wall.empty else {}
    source_cols=st.columns(3)
    for col,(label,username) in zip(source_cols,CHANNELS.items()):
        status=status_by_user.get(username)
        state=status.status if status else "Pendiente"
        count=int(count_by_user.get(username,0))
        col.metric(label,count,help="Publicaciones con contrato Solana guardadas")
        col.caption(f"Estado: {state}")
        if status and status.last_checked:
            col.caption(f"Última consulta: {status.last_checked}")
        if status and status.error:
            col.warning(str(status.error)[:180])

    st.divider()
    if wall.empty:
        st.info("Todavía no hay llamadas con contrato de estos tres callers. El muro se irá llenando conforme el scanner detecte nuevas publicaciones.")
    else:
        wall["posted_sort"]=pd.to_datetime(wall.posted_at,errors="coerce",utc=True)
        wall["seen_sort"]=pd.to_datetime(wall.seen_at,errors="coerce",utc=True)
        wall=wall.sort_values(["posted_sort","seen_sort"],ascending=False,na_position="last")
        source_options=["Todos los callers"]+list(CHANNELS.keys())
        selected_source=st.selectbox("Filtrar muro",source_options,key="wall_source")
        if selected_source!="Todos los callers":
            selected_username=CHANNELS[selected_source]
            wall=wall[wall.username==selected_username]
        st.caption(f"{len(wall)} publicaciones con contrato · ordenadas de más recientes a más antiguas")

        for _,post in wall.head(100).iterrows():
            label=post.label if pd.notna(post.label) else post.username
            symbol=post.symbol if pd.notna(post.symbol) else "Token sin ticker"
            posted=post.posted_sort
            when=posted.strftime("%d/%m/%Y · %H:%M UTC") if pd.notna(posted) else (str(post.seen_at) if pd.notna(post.seen_at) else "Fecha no disponible")
            with st.container(border=True):
                head_left,head_right=st.columns([4,1])
                head_left.markdown(f"**{label}**  ·  **{symbol}**")
                head_left.caption(when)
                if pd.notna(post.technical_stage):
                    head_right.metric("Fase técnica",str(post.technical_stage))
                elif pd.notna(post.technical_score):
                    head_right.metric("Score",f"{float(post.technical_score):.1f}/100")
                message=str(post.message) if pd.notna(post.message) else ""
                if message:
                    st.write(message[:900]+("…" if len(message)>900 else ""))
                current_multiple=(float(post.current_price)/float(post.entry_price)) if pd.notna(post.current_price) and pd.notna(post.entry_price) and float(post.entry_price)>0 else None
                metrics=st.columns(5)
                for col,title,value in [
                    (metrics[0],"MC reportada",post.reported_mcap),
                    (metrics[1],"Liquidez reportada",post.reported_liquidity),
                    (metrics[2],"Precio actual",post.current_price),
                    (metrics[3],"Rendimiento actual",current_multiple),
                    (metrics[4],"Máximo desde llamada",post.max_multiple),
                ]:
                    if value is not None and pd.notna(value):
                        rendered=f"${float(value):,.0f}" if title in ("MC reportada","Liquidez reportada","Precio actual") else f"{float(value):.2f}x"
                        help_text="Mayor múltiplo observado desde que el scanner capturó el precio de entrada. Se conserva aunque el precio después caiga." if title=="Máximo desde llamada" else None
                        col.metric(title,rendered,help=help_text)
                    else:
                        col.caption(f"{title}: —")
                if pd.notna(post.last_market_check):
                    st.caption(f"Último seguimiento de precio: {post.last_market_check} · Se actualiza por tandas; no es un máximo tick a tick.")
                st.code(str(post.mint),language=None)
                links=st.columns(2)
                if pd.notna(post.message_url) and str(post.message_url).startswith("http"):
                    links[0].markdown(f"[Ver publicación original]({post.message_url})")
                market_url=f"https://dex.coinmarketcap.com/es/token/solana/{post.mint}/"
                links[1].markdown(f"[Abrir token en CoinMarketCap DEX]({market_url})")

    with st.expander("Estadísticas históricas de callers"):
        if stats.empty:
            st.info("Se necesitan más llamadas con datos de mercado para calcular estadísticas.")
        else:
            visible_stats=stats[stats.username.isin(active_usernames)].copy()
            if visible_stats.empty:
                st.info("Todavía no hay estadísticas para los tres callers activos.")
            else:
                visible_stats["sample_size"]=visible_stats.measured.map(lambda n: "Muestra pequeña" if n<20 else ("Muestra media" if n<50 else "Muestra mayor"))
                st.dataframe(visible_stats,use_container_width=True,hide_index=True)
        st.caption("Las métricas de rendimiento son observaciones del scanner, no backtests. El precio de entrada es el primer precio capturado tras detectar la llamada, no necesariamente el precio exacto de publicación.")

with t4:
    st.write("Progresión secuencial obligatoria: Etapa 1 (agotamiento bajista, MACD 70% + EMA 30%) → Etapa 2 (CMF y Stochastic RSI deben recuperarse en la misma dirección) → alerta final por cruce alcista del MACD en vela cerrada. Los tokens retroceden cuando dejan de cumplir su etapa. La puntuación es una valoración técnica experimental, no una probabilidad ni una recomendación de compra.")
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