import time,threading,streamlit as st,pandas as pd,plotly.express as px
from streamlit_autorefresh import st_autorefresh
from scanner import db
from scanner.config import POLL_SECONDS,MIN_LIQUIDITY_USD,MAX_TRACKED_POOLS,TELEGRAM_POLL_SECONDS,TELEGRAM_PUBLIC_ENABLED,AXIOM_ENABLED,AXIOM_TRENDING_PERIODS
from engine import cycle,public_telegram_cycle
from scanner.indicators import enrich
from scanner.technical_signals import diagnose, STAGE_WATCH
from scanner.telegram_public import CHANNELS
st.set_page_config(page_title="Solana Memecoin Scanner",page_icon="🛰️",layout="wide")
db.init()

@st.cache_resource
def start_background_scanner():
    status={"market":"Pendiente","telegram":"Pendiente","axiom":"Pendiente"}
    def worker():
        next_market=0
        next_telegram=0
        while True:
            current=time.time()
            if current>=next_market:
                try:
                    result=cycle()
                    status["market"]="OK · "+time.strftime("%H:%M:%S")
                    axiom_state=result.get("axiom_status","disabled")
                    if axiom_state=="ok":
                        status["axiom"]=f"OK · {result.get('axiom_imported',0)} tokens · "+time.strftime("%H:%M:%S")
                    elif axiom_state=="needs_auth":
                        status["axiom"]="Necesita credenciales Axiom"
                    elif axiom_state=="disabled":
                        status["axiom"]="Desactivado"
                    else:
                        status["axiom"]=f"{axiom_state} · {result.get('axiom_error') or 'sin tokens nuevos'}"
                except Exception as e:
                    status["market"]="Error · "+str(e)[:180]
                    status["axiom"]="Error · "+str(e)[:140]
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
st.caption("MVP · Axiom Discover/Trending prioritario para descubrir tokens · CoinMarketCap para mercado y velas · sin wallet")
with st.sidebar:
    st.write(f"Mercado: {POLL_SECONDS}s | Axiom Trending: {POLL_SECONDS}s | Telegram público: {TELEGRAM_POLL_SECONDS}s | Liquidez mínima general: ${MIN_LIQUIDITY_USD:,.0f}")
    if st.button("Ejecutar ciclo de mercado ahora",type="primary"):
        with st.spinner("Consultando Axiom Trending, CoinMarketCap, DexScreener y GeckoTerminal..."):
            try:
                result=cycle()
                st.success(f"Ciclo completado · Axiom: {result.get('axiom_imported',0)} tokens · estado: {result.get('axiom_status','desconocido')}")
            except Exception as e:st.error(str(e))
    if TELEGRAM_PUBLIC_ENABLED and st.button("Consultar canales públicos ahora"):
        with st.spinner("Leyendo las vistas públicas de Telegram sin iniciar sesión..."):
            try:
                result=public_telegram_cycle()
                st.success(f"Consulta completada. Nuevas llamadas detectadas: {result['new_posts']}")
            except Exception as e:st.error(str(e))
    st.caption("El proceso debe permanecer abierto para seguir recopilando datos. Telegram público no requiere cuenta, sesión ni cookies.")
st_autorefresh(interval=POLL_SECONDS*1000,key="refresh")
st.caption(f"Motor en segundo plano · Axiom Discover/Trending: {worker_status['axiom']} · Mercado: {worker_status['market']} · Telegram: {worker_status['telegram'] if TELEGRAM_PUBLIC_ENABLED else 'Desactivado'}")
tokens=db.tokens(); sig=db.signals(); calls=db.telegram_posts(); channels=db.telegram_channels(); stats=db.caller_stats()
a,b,c,d,e=st.columns(5);a.metric("Tokens",len(tokens));b.metric("Pools con liquidez",int((tokens.liquidity.fillna(0)>0).sum()) if len(tokens) else 0);c.metric("Axiom Trending",db.axiom_trending_count());d.metric("Señales técnicas",len(sig));e.metric("Calls Telegram",len(calls))
t1,t2,t3,t4,t5=st.tabs(["Ranking mercado","Tokens e indicadores","Telegram callers","Etapas actuales","Histórico señales técnicas"])
with t1:
    if tokens.empty:st.info("Todavía no hay tokens descubiertos.")
    else:
        view=tokens.copy()
        st.dataframe(view[["symbol","name","mint","dex","price","liquidity","volume24","buys5m","sells5m","source","url"]].sort_values("liquidity",ascending=False),use_container_width=True,hide_index=True)
    with st.expander("Tokens incorporados desde Axiom · Discover → Trending",expanded=False):
        axiom_rows=db.axiom_trending_list(500)
        st.caption("Se guardan todos los contratos vistos en las ventanas configuradas. El análisis técnico se procesa por tandas, priorizando los que llevan más tiempo esperando.")
        if axiom_rows.empty:
            st.info("Aún no se han importado tokens de Axiom. Comprueba las credenciales de Axiom en la configuración del entorno.")
        else:
            axiom_view=axiom_rows.rename(columns={"symbol":"Ticker","name":"Nombre","mint":"Contrato","periods":"Ventanas Axiom","first_seen":"Primera detección","last_seen":"Última aparición","last_scanned":"Último análisis","liquidity":"Liquidez USD","price":"Precio","source":"Fuente"})
            st.dataframe(axiom_view[["Ticker","Nombre","Contrato","Ventanas Axiom","Primera detección","Última aparición","Último análisis","Liquidez USD","Precio","Fuente"]],use_container_width=True,hide_index=True)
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
    st.write("Vista transitoria de los tokens que cumplen actualmente cada etapa. Desaparecen de estas tablas al avanzar, retroceder hasta observación o finalizar su ciclo.")
    active=db.active_signal_cycles()
    stage_groups=[
        ("ETAPA 1 · AGOTAMIENTO BAJISTA","Etapa 1 · Agotamiento bajista"),
        ("ETAPA 2 · PRESIÓN COMPRADORA","Etapa 2 · Presión compradora"),
        ("ALERTA · CRUCE MACD ALCISTA","Etapa 3 · Alerta MACD")
    ]
    for stage_code,stage_label in stage_groups:
        st.subheader(stage_label)
        part=active[active.current_stage==stage_code].copy() if not active.empty else active.copy()
        if part.empty:
            st.info("No hay tokens actualmente en esta etapa.")
        else:
            part["token"]=part.apply(lambda r: str(r.get("symbol") or r.get("name") or "Token"),axis=1)
            part["score_display"]=part.current_score.map(lambda v:f"{float(v):.2f}/100" if pd.notna(v) else "—")
            part["max_display"]=part.max_multiple.map(lambda v:f"{float(v):.2f}x" if pd.notna(v) else "—")
            part=part.rename(columns={"name":"Nombre","mint":"Contrato","started_at":"Entrada","score_display":"Puntuación","max_display":"Máximo desde entrada","url":"Mercado"})
            st.dataframe(
                part[["token","Nombre","Contrato","Puntuación","Entrada","Máximo desde entrada","Mercado"]].rename(columns={"token":"Token"}),
                use_container_width=True,hide_index=True,
                column_config={
                    "Token":st.column_config.TextColumn("Token"),
                    "Nombre":st.column_config.TextColumn("Nombre"),
                    "Contrato":st.column_config.TextColumn("Contrato"),
                    "Puntuación":st.column_config.TextColumn("Puntuación"),
                    "Entrada":st.column_config.TextColumn("Entrada"),
                    "Máximo desde entrada":st.column_config.TextColumn("Máximo desde entrada",help="Máximo múltiplo observado por el scanner desde el primer precio registrado al entrar en el mecanismo."),
                    "Mercado":st.column_config.LinkColumn("Gráfico",display_text="Abrir mercado")
                }
            )


    st.divider()
    st.subheader("Diagnóstico · tokens en observación")
    st.caption("Explica qué requisito técnico falta. Es una lectura informativa: no modifica etapas, puntuaciones ni entradas del motor.")

    candidates = tokens[tokens.liquidity.fillna(0) >= MIN_LIQUIDITY_USD].drop_duplicates("pool").head(MAX_TRACKED_POOLS).copy() if not tokens.empty else tokens.copy()
    diagnostic_rows = []
    for token in candidates.itertuples():
        state_row = db.state(token.mint)
        current_stage = state_row["stage"] if state_row else STAGE_WATCH
        if current_stage != STAGE_WATCH:
            continue
        token_name = token.symbol or token.name or token.mint
        if not isinstance(token.pool, str) or not token.pool:
            info = {"history":"Sin pool","timeframe":"—","bearish":"—","macd_exhaustion":"—","ema_convergence":"—","stoch":"—","cmf":"—","stage2":"—","reason":"No se ha identificado un pool válido"}
        else:
            token_candles = db.candles_5m(token.pool)
            info = diagnose(token_candles, db.candles_1m(token.pool))
        diagnostic_rows.append({
            "Token": token_name,
            "Contrato": token.mint,
            "Contexto bajista": info["bearish"],
            "MACD agotamiento": info["macd_exhaustion"],
            "EMA convergencia": info["ema_convergence"],
            "Stoch RSI": info["stoch"],
            "CMF": info["cmf"],
            "Etapa 2": info["stage2"],
            "Histórico": info["history"],
            "Temporalidad": info["timeframe"],
            "Motivo de no entrada": info["reason"]
        })

    if diagnostic_rows:
        diagnostic_df = pd.DataFrame(diagnostic_rows)
        st.dataframe(diagnostic_df, use_container_width=True, hide_index=True)
        st.caption(f"Mostrando {len(diagnostic_rows)} tokens en observación dentro del cupo de {MAX_TRACKED_POOLS} pools. El motor solo analiza pools con liquidez mínima de ${MIN_LIQUIDITY_USD:,.0f}; los demás tokens descubiertos no entran en este diagnóstico.")
    else:
        st.info("No hay tokens en observación dentro del conjunto de pools que el motor está analizando.")

with t5:
    st.write("Registro permanente de cada ciclo de señal. Si un token sale del mecanismo y vuelve a entrar, se crea un ciclo nuevo e independiente.")
    history=db.historical_signal_cycles()
    if history.empty:
        st.info("Todavía no hay ciclos históricos. Se registrarán cuando un token entre por primera vez en la Etapa 1.")
    else:
        history=history.copy()
        history["token"]=history.apply(lambda r:str(r.get("symbol") or r.get("name") or "Token"),axis=1)
        history["max_x"]=history.max_multiple.map(lambda v:f"{float(v):.2f}x" if pd.notna(v) else "—")
        history["entry_display"]=history.entry_price.map(lambda v:f"{float(v):.10g}" if pd.notna(v) else "—")
        history["max_price_display"]=history.max_price.map(lambda v:f"{float(v):.10g}" if pd.notna(v) else "—")
        history["score_display"]=history.current_score.map(lambda v:f"{float(v):.2f}" if pd.notna(v) else "—")
        history["estado"]=history.status.map(lambda v:"Activo" if v=="ACTIVE" else "Finalizado")
        st.dataframe(
            history.rename(columns={"mint":"Contrato","started_at":"Primera entrada","ended_at":"Salida","max_stage":"Etapa máxima","entry_display":"Precio de entrada","max_price_display":"Precio máximo","score_display":"Última puntuación","max_x":"Máximo histórico"})[
                ["token","Contrato","Primera entrada","Salida","estado","current_stage","Etapa máxima","Precio de entrada","Precio máximo","Máximo histórico","Última puntuación"]
            ].rename(columns={"token":"Token","estado":"Estado","current_stage":"Última etapa"}),
            use_container_width=True,hide_index=True,
            column_config={"Contrato":st.column_config.TextColumn("Contrato"),"Máximo histórico":st.column_config.TextColumn("Máximo histórico",help="Máximo múltiplo de precio observado desde la entrada en este ciclo." )}
        )
        st.caption("El máximo se calcula con los precios que el scanner consigue consultar durante sus ciclos; no equivale a un máximo tick a tick ni recupera movimientos anteriores a la entrada.")
        st.subheader("Detalle de progresión por ciclo")
        labels={f"#{int(r.id)} · {r.symbol or r.name or r.mint[:8]} · {r.started_at}":int(r.id) for r in history.itertuples()}
        chosen=st.selectbox("Seleccionar ciclo",list(labels),key="signal_history_cycle")
        events=db.signal_cycle_events(labels[chosen])
        if events.empty:
            st.info("Este ciclo todavía no tiene cambios de etapa registrados.")
        else:
            events=events.rename(columns={"ts":"Fecha","stage":"Etapa","score":"Puntuación","reason":"Detalle"})
            st.dataframe(events,use_container_width=True,hide_index=True)

