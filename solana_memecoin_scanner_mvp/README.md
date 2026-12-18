# Solana Memecoin Scanner MVP — Windows, gratuito y sin wallet

Dashboard local para investigar tokens/pools de Solana, estudiar indicadores y contrastar calls de cuatro canales públicos de Telegram. No firma transacciones ni ejecuta operaciones.

## Fuentes

- **Axiom Discover → Trending (prioritario para descubrir candidatos):** consulta periódicamente las ventanas 5m, 1h, 6h, 24h y 7d de la cuenta Axiom autenticada. Cada contrato se guarda aunque no supere el filtro general de liquidez; los candidatos se procesan por tandas con una cola justa. La API de Trending requiere sesión/token de Axiom.
- **CoinMarketCap DEX (prioritario para datos de mercado y velas):** descubrimiento complementario de pares Solana activos, datos de mercado y velas OHLCV de 5 minutos mediante la API pública keyless.
- **DexScreener (alternativa):** perfiles/boosts y datos de pares cuando CoinMarketCap no encuentra un contrato.
- **GeckoTerminal (respaldo):** nuevos pools y velas OHLCV cuando no hay datos suficientes en CoinMarketCap.
- **Telegram público:** páginas oficiales `https://t.me/s/<canal>` de AlphaX100Callers, MemesDontLies y kolsignal. No requiere iniciar sesión, cuenta, cookies, bot, API ID ni API hash.
- **Telegram bot propio (opcional):** solo para enviarte alertas del scanner; es independiente de la lectura de los cuatro canales.

La vista web de Telegram solo expone una ventana de publicaciones recientes, no un archivo completo ni una API con SLA. Puede redirigir, limitar solicitudes o cambiar el HTML. El scanner registra el estado de cada canal para que puedas ver cuáles están siendo leídos correctamente.

## Instalación rápida

1. Descarga y descomprime el ZIP en una carpeta como `C:\SolanaScanner`.
2. Instala Python 3.11 o superior desde https://www.python.org/downloads/ y marca **Add Python to PATH**.
3. Ejecuta `start.bat` con doble clic. Se crea `.venv`, se instalan dependencias y se abre Streamlit.
4. Si el navegador no se abre, visita `http://localhost:8501`.
5. Mantén abierta la consola. Si cierras la consola o el PC se suspende, la recopilación se detiene.

La primera instalación necesita conexión a Internet para instalar librerías y consultar las fuentes. Axiom Trending necesita credenciales de sesión de una cuenta Axiom; CoinMarketCap DEX, DexScreener, GeckoTerminal y la vista pública de Telegram se consultan mediante sus endpoints/vistas públicas.

Consulta también `GUIA_INSTALACION_Y_USO.md`, incluido en el ZIP, para una guía detallada de instalación, indicadores, filtros, callers y solución de problemas.

## Uso del dashboard

- **Ranking mercado:** tokens encontrados y sus datos de liquidez, volumen, compras/ventas y fuente. Los contratos vistos en Axiom Trending aparecen también en el desplegable específico, incluso cuando aún no tienen pool analizable.
- **Tokens e indicadores:** selecciona un contrato para consultar el gráfico OHLCV y RSI, ATR, BBWP, RVOL, CMF, MFI y EMAs. Se priorizan las velas de CoinMarketCap; GeckoTerminal se utiliza como alternativa cuando CMC no devuelve histórico.
- **Señales técnicas:** motor secuencial de tres etapas: agotamiento bajista (MACD 70% + EMA 30%), transición compradora (CMF y Stochastic RSI en la misma dirección) y alerta por cruce alcista del MACD confirmado al cierre de vela. Usa 1h→30m y, si falta histórico, 30m→5m. Los tokens retroceden cuando dejan de cumplir su etapa. El avance de etapa 1 admite MACD o una convergencia EMA fuerte; etapa 2 exige confluencia direccional de ambos osciladores.
- **Telegram callers:** estado de lectura por canal, llamadas con contrato, métricas observadas y enlaces al mensaje original. Los mensajes sin dirección de contrato no se asocian automáticamente por ticker.
- **Guía de uso:** explicación paso a paso disponible dentro de la propia aplicación.
- **Limitaciones:** lista de funciones que aún no están implementadas o verificadas.

## Configuración opcional

Al arrancar por primera vez se copia `.env.example` a `.env`. Puedes ajustar:

- `POLL_SECONDS=120`: intervalo de mercado.
- `TELEGRAM_POLL_SECONDS=300`: intervalo de lectura de los cuatro canales (mínimo 180 s).
- `TELEGRAM_PUBLIC_ENABLED=true`: activa/desactiva la lectura pública.
- `MIN_LIQUIDITY_USD=5000`: filtro mínimo de liquidez.
- `MAX_TRACKED_POOLS=12`: máximo de pools consultados por ciclo. Los tokens Axiom tienen prioridad y se recorren por tandas, sin abandonar los que llevan más tiempo esperando.
- `AXIOM_TRENDING_ENABLED=true`: activa la consulta de Axiom Discover → Trending.
- `AXIOM_TRENDING_PERIODS=5m,1h,6h,24h,7d`: ventanas de Trending consultadas en cada ciclo.
- `AXIOM_ACCESS_TOKEN` y `AXIOM_REFRESH_TOKEN`: tokens de sesión Axiom. En local se configuran en `.env`; en Streamlit Community Cloud, en **App → Settings → Secrets** con formato TOML, por ejemplo `AXIOM_ACCESS_TOKEN = \"...\"` y `AXIOM_REFRESH_TOKEN = \"...\"`. No los subas a GitHub ni los compartas en el chat.
- `AXIOM_STORAGE_DIR=data/axiom_auth`: almacenamiento local cifrado del SDK para la sesión y su renovación.
- `GECKO_CALLS_PER_MINUTE=8`: limitador conservador compartido por las consultas a CoinMarketCap y GeckoTerminal.

Para recibir alertas en tu propio Telegram, crea un bot con BotFather y añade `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` a `.env`. No es necesario para leer los cuatro canales.

## Cómo interpreta la calidad de callers

El scanner guarda canal, fecha, URL, contrato, ticker y métricas publicadas en el mensaje cuando se pueden extraer. Contrasta primero los contratos con CoinMarketCap DEX y, si no están indexados, con DexScreener. Registra el primer precio que logra capturar, precio actual y máximo múltiplo observado en sondeos posteriores.

**Importante:** el precio inicial no es necesariamente el precio exacto de publicación. La latencia entre publicación y captura se conserva mediante `entry_captured_at`; `max_multiple` es el máximo que el programa alcanzó a observar, no el máximo real del mercado ni un retorno ejecutable. Las estadísticas cuentan una primera llamada por token y canal para evitar inflar la muestra con publicaciones repetidas; solo representan las llamadas capturadas por este prototipo, no todo el historial del canal. No compares callers con muestras pequeñas como si fueran conclusiones fiables.

## Datos y privacidad

- Base local: `data/scanner.db` (SQLite). Haz una copia si quieres conservar el historial.
- No se conecta ninguna wallet, no se firma nada y no se ejecutan compras/ventas.
- No introduzcas seed phrases, claves privadas ni credenciales de exchange. Los tokens de sesión de Axiom son credenciales privadas: guárdalos solo en `.env` local o en Secrets del alojamiento; el repositorio ignora la carpeta local de autenticación. No pegues esos valores en conversaciones ni en archivos públicos.
- Las consultas públicas de Telegram son solicitudes web normales a `t.me/s/`; el scraper no inicia sesión ni elude controles de acceso.

## Limitaciones conocidas

- Axiom Trending depende de una API de sesión no pública y de un SDK comunitario; la disponibilidad, autenticación, nombres de campos y ventanas admitidas pueden cambiar. El scanner registra errores y no trata respuestas antiguas en caché como nuevas apariciones.
- El scanner consulta las cinco ventanas de Axiom en cada ciclo de mercado; el límite de análisis técnico se mantiene en `MAX_TRACKED_POOLS` por ciclo. Todos los contratos importados quedan registrados, pero si aparecen muchos candidatos, tardarán varios ciclos en recibir su análisis técnico.
- No es un feed en tiempo real garantizado; los canales públicos solo muestran una ventana reciente y algunos pueden no exponer preview.
- La captura solo relaciona automáticamente publicaciones con contrato Solana identificable. La cobertura de CoinMarketCap DEX tampoco es exhaustiva y el scanner recurre a DexScreener cuando falta un contrato. Tickers ambiguos quedan fuera.
- El máximo múltiplo depende del sondeo y puede perder picos breves.
- No están implementados/validados: concentración completa de holders, historial del deployer, clusters de wallets, wash trading, buyer acceleration a nivel de trades, backtest DacityCoin/ApeonX y calibración estadística de scores.
- CMF/MFI y BBWP son aproximaciones dependientes de la calidad y longitud del histórico OHLCV. El motor secuencial de señales técnicas es una primera implementación heurística; sus umbrales deben validarse con histórico antes de considerarlo fiable.
- No es asesoramiento financiero ni promete rentabilidad.
