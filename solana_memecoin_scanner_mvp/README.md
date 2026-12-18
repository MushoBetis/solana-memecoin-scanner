# Solana Memecoin Scanner MVP — Windows, gratuito y sin wallet

Dashboard local para investigar tokens/pools de Solana, estudiar indicadores y contrastar calls de cuatro canales públicos de Telegram. No firma transacciones ni ejecuta operaciones.

## Fuentes

- **CoinMarketCap DEX (prioritario):** descubrimiento de pares Solana activos, datos de mercado y velas OHLCV de 5 minutos mediante la API pública keyless.
- **DexScreener (alternativa):** perfiles/boosts y datos de pares cuando CoinMarketCap no encuentra un contrato.
- **GeckoTerminal (respaldo):** nuevos pools y velas OHLCV cuando no hay datos suficientes en CoinMarketCap.
- **Telegram público:** páginas oficiales `https://t.me/s/<canal>` de AlphaX100Callers, the_defi_investor, MemesDontLies y kolsignal. No requiere iniciar sesión, cuenta, cookies, bot, API ID ni API hash.
- **Telegram bot propio (opcional):** solo para enviarte alertas del scanner; es independiente de la lectura de los cuatro canales.

La vista web de Telegram solo expone una ventana de publicaciones recientes, no un archivo completo ni una API con SLA. Puede redirigir, limitar solicitudes o cambiar el HTML. El scanner registra el estado de cada canal para que puedas ver cuáles están siendo leídos correctamente.

## Instalación rápida

1. Descarga y descomprime el ZIP en una carpeta como `C:\SolanaScanner`.
2. Instala Python 3.11 o superior desde https://www.python.org/downloads/ y marca **Add Python to PATH**.
3. Ejecuta `start.bat` con doble clic. Se crea `.venv`, se instalan dependencias y se abre Streamlit.
4. Si el navegador no se abre, visita `http://localhost:8501`.
5. Mantén abierta la consola. Si cierras la consola o el PC se suspende, la recopilación se detiene.

La primera instalación necesita conexión a Internet para instalar librerías y consultar las fuentes. No hace falta API key para los endpoints públicos keyless de CoinMarketCap utilizados, DexScreener, GeckoTerminal ni la vista pública de Telegram.

Consulta también `GUIA_INSTALACION_Y_USO.md`, incluido en el ZIP, para una guía detallada de instalación, indicadores, filtros, callers y solución de problemas.

## Uso del dashboard

- **Ranking mercado:** tokens encontrados y sus datos de liquidez, volumen, compras/ventas y fuente. El universo no es exhaustivo.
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
- `MAX_TRACKED_POOLS=12`: máximo de pools consultados por ciclo.
- `GECKO_CALLS_PER_MINUTE=8`: limitador conservador compartido por las consultas a CoinMarketCap y GeckoTerminal.

Para recibir alertas en tu propio Telegram, crea un bot con BotFather y añade `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` a `.env`. No es necesario para leer los cuatro canales.

## Cómo interpreta la calidad de callers

El scanner guarda canal, fecha, URL, contrato, ticker y métricas publicadas en el mensaje cuando se pueden extraer. Contrasta primero los contratos con CoinMarketCap DEX y, si no están indexados, con DexScreener. Registra el primer precio que logra capturar, precio actual y máximo múltiplo observado en sondeos posteriores.

**Importante:** el precio inicial no es necesariamente el precio exacto de publicación. La latencia entre publicación y captura se conserva mediante `entry_captured_at`; `max_multiple` es el máximo que el programa alcanzó a observar, no el máximo real del mercado ni un retorno ejecutable. Las estadísticas cuentan una primera llamada por token y canal para evitar inflar la muestra con publicaciones repetidas; solo representan las llamadas capturadas por este prototipo, no todo el historial del canal. No compares callers con muestras pequeñas como si fueran conclusiones fiables.

## Datos y privacidad

- Base local: `data/scanner.db` (SQLite). Haz una copia si quieres conservar el historial.
- No se conecta ninguna wallet, no se firma nada y no se ejecutan compras/ventas.
- No introduzcas seed phrases, claves privadas ni credenciales de exchange.
- Las consultas públicas de Telegram son solicitudes web normales a `t.me/s/`; el scraper no inicia sesión ni elude controles de acceso.

## Limitaciones conocidas

- No es un feed en tiempo real garantizado; los canales públicos solo muestran una ventana reciente y algunos pueden no exponer preview.
- La captura solo relaciona automáticamente publicaciones con contrato Solana identificable. La cobertura de CoinMarketCap DEX tampoco es exhaustiva y el scanner recurre a DexScreener cuando falta un contrato. Tickers ambiguos quedan fuera.
- El máximo múltiplo depende del sondeo y puede perder picos breves.
- No están implementados/validados: concentración completa de holders, historial del deployer, clusters de wallets, wash trading, buyer acceleration a nivel de trades, backtest DacityCoin/ApeonX y calibración estadística de scores.
- CMF/MFI y BBWP son aproximaciones dependientes de la calidad y longitud del histórico OHLCV. El motor secuencial de señales técnicas es una primera implementación heurística; sus umbrales deben validarse con histórico antes de considerarlo fiable.
- No es asesoramiento financiero ni promete rentabilidad.


## Motor técnico secuencial (versión experimental)

El motor técnico utiliza dos rutas de temporalidad:

- **Principal: 15m + 5m.** El contexto bajista se evalúa en velas de 15 minutos y el agotamiento se detecta en velas de 5 minutos.
- **Alternativa: 5m + 1m.** Solo se activa cuando no hay histórico cerrado suficiente para la ruta principal. El contexto se evalúa en 5 minutos y el detector en 1 minuto.

El sistema solicita y almacena velas de 5m y 1m. Las velas de 15m y las de 5m de la ruta alternativa se agregan desde datos OHLCV de menor intervalo. Solo se evalúan velas cerradas.

La progresión es estrictamente secuencial: Observación → Etapa 1 (agotamiento bajista) → Etapa 2 (confluencia Stoch RSI + CMF en dirección compradora) → Etapa 3 (cruce MACD alcista confirmado). Si las condiciones de la etapa actual desaparecen, el token retrocede a la etapa más avanzada cuyas condiciones siga cumpliendo. La alternativa de 1m no permite saltarse etapas.

### Pruebas offline

Desde la carpeta `solana_memecoin_scanner_mvp` ejecuta:

```bash
python -m unittest discover -s tests -v
```

Las pruebas comprueban agregación OHLCV, selección de rutas, exclusión de velas abiertas y progresión/regresión secuencial. No sustituyen una validación con datos reales de mercado ni un backtest.
