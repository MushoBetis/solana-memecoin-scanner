# Guía práctica — Solana Memecoin Scanner

## 1. Qué hace y qué no hace

El programa prioriza CoinMarketCap DEX para descubrir pares Solana y consultar datos de mercado/velas; utiliza DexScreener si CoinMarketCap no encuentra el contrato y GeckoTerminal como respaldo de pools y OHLCV. También lee publicaciones visibles en las páginas públicas de cuatro canales de Telegram y cruza los contratos de Solana encontrados con los datos del mercado. Guarda la información en una base SQLite local y la presenta en un dashboard.

No compra ni vende tokens, no conecta wallets, no firma transacciones y no necesita claves privadas. Tampoco garantiza que detecte todos los lanzamientos ni todas las publicaciones.

## 2. Instalación en Windows

1. Descarga el ZIP y descomprímelo en una carpeta sencilla, por ejemplo `C:\SolanaScanner`.
2. Descarga Python 3.11 o posterior desde https://www.python.org/downloads/.
3. Durante la instalación de Python activa la casilla **Add Python to PATH**.
4. Abre la carpeta descomprimida y haz doble clic en `start.bat`.
5. La primera vez se crea el entorno virtual `.venv` y se descargan las librerías. No cierres la consola durante la instalación.
6. Cuando Streamlit arranque, el navegador debería abrir `http://localhost:8501`. Si no ocurre, escribe esa dirección manualmente.
7. Deja abierta la consola y evita que Windows suspenda el equipo si quieres que siga recopilando datos.

No hace falta API key para los endpoints públicos keyless de CoinMarketCap utilizados, DexScreener, GeckoTerminal ni para leer las páginas públicas de Telegram. La conexión a Internet sí es necesaria.

### Si Windows bloquea el archivo

Usa el botón derecho sobre `start.bat` → **Ejecutar**. Si SmartScreen muestra un aviso, comprueba que has descargado el ZIP de esta conversación y selecciona la opción para continuar si confías en el archivo. No ejecutes archivos de procedencia desconocida.

## 3. Frecuencia de actualización

- Mercado: cada 120 segundos por defecto.
- Telegram público: cada 300 segundos por defecto.
- GeckoTerminal: limitador conservador de 8 solicitudes por minuto.

En la barra lateral puedes forzar un ciclo de mercado o una consulta de los canales. La consulta de Telegram lee los cuatro feeds públicos de forma secuencial y con una pequeña pausa entre ellos.

## 4. Las pestañas del dashboard

### Ranking mercado

Es el universo de tokens y pools que el scanner ha conseguido descubrir, priorizando CoinMarketCap DEX. Mira especialmente:

- **Contrato (mint):** identificador real del token. Úsalo para evitar confundir monedas con el mismo ticker.
- **Liquidez:** profundidad disponible en el pool; una liquidez baja puede hacer que una salida mueva mucho el precio.
- **Volumen 24h:** actividad agregada reportada por la fuente indicada en la columna Fuente.
- **Buys/Sells 5m:** conteo de compras y ventas de la ventana de cinco minutos. Es una aproximación de presión, no un análisis de cada wallet.
- **Fuente:** permite saber si se descubrió por CoinMarketCap, DexScreener o GeckoTerminal.

El descubrimiento es parcial: perfiles/boosts recientes y nuevos pools no equivalen a un listado completo de todos los tokens de Solana.

### Tokens e indicadores

Selecciona un token para ver el contrato, el enlace de CoinMarketCap DEX (o DexScreener si CMC no lo encuentra), el gráfico OHLCV y los indicadores calculados con las velas disponibles.

- **EMA 9/21/50:** medias exponenciales rápidas, intermedias y lentas. EMA9 por encima de EMA21 puede indicar aceleración, pero en tokens ilíquidos también genera cruces falsos.
- **MACD:** compara medias exponenciales para observar dirección y aceleración del momentum. Puede retrasarse en movimientos explosivos.
- **RSI14:** mide fuerza relativa del movimiento. Un valor alto no significa automáticamente que haya que vender ni uno bajo que haya que comprar.
- **ATR14:** estima el rango medio de movimiento. Sirve para contextualizar volatilidad, no indica dirección.
- **Bollinger Width / BBWP:** anchura de las bandas y percentil de esa anchura respecto al histórico disponible. Un BBWP bajo señala compresión relativa; por sí solo no predice hacia dónde romperá el precio.
- **RVOL:** volumen de la última vela frente a su media reciente. Un valor elevado indica actividad relativa, pero puede deberse a una sola operación o a volumen artificial.
- **CMF20:** aproximación del flujo de dinero basada en el cierre dentro del rango de la vela y volumen.
- **MFI14:** combina precio y volumen para aproximar presión compradora/vendedora.

Los indicadores necesitan histórico. En pools recién creados, GeckoTerminal puede no disponer de suficientes velas y algunos valores aparecerán como “—”. BBWP es especialmente sensible a la longitud del histórico.

### Señales técnicas

La pestaña utiliza una máquina de estados estrictamente secuencial. Un token no puede saltarse etapas y retrocede a la etapa que todavía cumpla si pierde las condiciones de la actual.

1. **Etapa 1 · Agotamiento bajista**
   - Ruta principal: MACD de 15m como filtro de tendencia bajista y MACD/EMA de 5m para detectar agotamiento.
   - Ruta alternativa si falta histórico suficiente: filtro de 5m y detector de 1m. Esta ruta no se mezcla con la principal: se selecciona solo cuando la ruta 15m+5m no dispone del histórico cerrado mínimo.
   - MACD tiene un peso del 70% y prioridad sobre EMA (30%). El contexto bajista puede identificarse por cruce bajista reciente de MACD o, como alternativa, por cruce bajista de EMA 9/21.
   - El MACD puntúa dos o tres barras rojas consecutivas decrecientes; tres reciben más puntuación. También puntúa la proximidad del histograma a cero.
   - EMA 9/21 puntúa la convergencia y el giro ascendente de EMA 9. Una convergencia fuerte con giro alcista puede actuar como alternativa si MACD todavía no ofrece el agotamiento.
   - Los pesos 70/30 forman la puntuación; el avance no depende de un umbral fijo de 45 puntos. Los umbrales de señal siguen siendo provisionales y deben calibrarse con backtesting.

2. **Etapa 2 · Transición a presión compradora**
   - Stochastic RSI: nivel 1 sobreventa y recuperación bajo 20; nivel 2 salida de sobreventa y ascenso; nivel 3 cruce alcista %K sobre %D cerca de la zona baja.
   - CMF: nivel 1 deja de caer y se recupera todavía en negativo; nivel 2 continúa negativo pero reduce su distancia a cero; nivel 3 cruza por encima de cero y sigue aumentando.
   - Ambos indicadores deben avanzar en la misma dirección. Pueden estar en niveles distintos; la puntuación conjunta refleja el progreso de ambos.
   - El detector usa 5m en la ruta principal y 1m en la alternativa.

3. **Etapa 3 · Alerta MACD**
   - Requiere que el token haya alcanzado previamente la etapa 2.
   - Se activa cuando MACD cruza por encima de Signal en una vela cerrada de la temporalidad detectora.
   - No se exige que MACD cruce también por encima de cero.
   - Se envía una alerta a Telegram si el bot y el chat ID están configurados. La pestaña registra la fase aunque no haya bot conectado.
   - La alerta se vuelve a permitir si el token retrocede y más adelante completa de nuevo la secuencia.

**Datos:** el motor solicita velas OHLCV de 5 minutos y 1 minuto (hasta 500 por intervalo). CoinMarketCap es la fuente prioritaria; GeckoTerminal se usa como respaldo. Las velas de 15m se agregan desde 5m; las velas de 5m de la ruta alternativa se agregan desde 1m. Se almacenan por separado las velas 5m y 1m. El histórico insuficiente se muestra como “EN OBSERVACIÓN” con el detalle de las velas disponibles. Se descartan velas todavía abiertas para evitar señales intrabar.

**Importante:** es una primera implementación técnica, no una estrategia validada. Los umbrales, el comportamiento en tokens muy nuevos, la latencia de las fuentes y el rendimiento deben comprobarse con backtesting y observación en paper trading. La puntuación no es una probabilidad ni una recomendación de compra.

### Telegram callers

El prototipo consulta estos feeds públicos, sin iniciar sesión:

- `https://t.me/s/AlphaX100Callers`
- `https://t.me/s/the_defi_investor`
- `https://t.me/s/MemesDontLies`
- `https://t.me/s/kolsignal`

La vista web de Telegram es una ventana de publicaciones recientes, no un archivo completo. Si Telegram redirige a la ficha del canal, limita la consulta o cambia el HTML, el estado aparecerá como `preview_unavailable`, `rate_limited` o `network_error`. No se fuerza el acceso ni se intenta leer contenido privado.

Solo se relacionan automáticamente publicaciones que incluyen un contrato Solana reconocible. No se adivina la moneda a partir del ticker porque puede haber muchos tokens con el mismo símbolo.

El scanner intenta extraer:

- Canal, hora y enlace al post original.
- Contrato y ticker.
- Market cap, liquidez, volumen, holders y porcentaje Top 10 cuando aparecen en el mensaje.
- Primer precio capturado, precio actual y máximo múltiplo observado en sondeos posteriores.
- Puntuación y fase técnica cuando existe histórico OHLCV suficiente.

**Los datos de MC, liquidez, volumen, holders y Top 10 publicados por el caller son autodeclarados; no se consideran verificados on-chain.** Contrástalos con CoinMarketCap DEX, DexScreener y otras fuentes antes de confiar en ellos.

#### Filtros de las llamadas

- **Liquidez mínima:** utiliza primero la liquidez obtenida del mercado; si no está disponible, utiliza la cifra escrita en el mensaje. Si no hay ninguna, la llamada queda pendiente.
- **Puntuación técnica mínima:** aplica el score del scanner. Si todavía no hay velas suficientes, la llamada queda pendiente, no se interpreta como aprobada.
- **Top 10 máximo:** permite descartar concentraciones elevadas según el dato publicado por el caller. Si falta, queda pendiente.

Los estados **PASA FILTROS**, **PENDIENTE DE DATOS** y **DESCARTADA** son resultados mecánicos de esos controles. “PASA FILTROS” no significa que el token sea seguro ni que vaya a subir.

#### Cómo leer la calidad de un caller

La tabla resume llamadas con contrato capturado y muestra cuántas tienen precio de mercado registrado, porcentaje cuyo máximo observado llegó a 2x, promedio y mediana de múltiplos. Se cuenta una primera llamada por token y canal para evitar que varios mensajes del mismo token inflen artificialmente el número de observaciones.

Hay dos sesgos importantes:

1. **Latencia de captura:** el primer precio registrado puede ser posterior al precio que tenía el token al publicarse el mensaje. Revisa `capture_delay_min`.
2. **Máximo observado:** se calcula con sondeos periódicos. Puede perder máximos breves y no equivale al precio al que habrías podido vender.

Una muestra pequeña no permite concluir que un caller sea bueno o malo. Conviene acumular decenas o cientos de observaciones y comparar periodos y capitalizaciones similares.

### Limitaciones

Aquí se detallan los elementos que no están implementados o no han sido validados: concentración real de holders, historial del deployer, clusters de wallets, wash trading, buyer acceleration a nivel de trades y backtest histórico de DacityCoin/ApeonX.

## 5. Alertas a tu Telegram (opcional)

Esta función es distinta de leer los cuatro canales. Si quieres que el scanner te envíe sus propias alertas:

1. En Telegram busca `@BotFather` y crea un bot.
2. Copia el token que te entrega BotFather.
3. Inicia una conversación con tu bot y envíale `/start`.
4. Obtén tu chat ID con un método de consulta de bots de Telegram de confianza.
5. Abre `.env` con el Bloc de notas y completa `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`.
6. Guarda y reinicia `start.bat`.

Nunca compartas el token del bot públicamente. No introduzcas tu seed phrase ni claves privadas.

## 6. Datos, copias de seguridad y cierre

- Historial local: `data/scanner.db`.
- Configuración: `.env`.
- Para conservar el historial, copia `data/scanner.db` antes de actualizar o reemplazar la carpeta del proyecto.
- Para cerrar el programa, vuelve a la consola y pulsa `Ctrl+C` o cierra la ventana.

## 7. Solución de problemas

- **`py` no se reconoce:** reinstala Python desde python.org y activa **Add Python to PATH**; también puedes probar `python --version`.
- **No abre el navegador:** entra manualmente en `http://localhost:8501` y comprueba que la consola no muestre errores.
- **No hay tokens:** espera varios ciclos y revisa la conexión a Internet. La cobertura de descubrimiento no es exhaustiva.
- **Telegram no muestra un canal:** abre su enlace `t.me/s/...` en el navegador. Si tampoco muestra publicaciones sin iniciar sesión, el feed público puede no estar disponible. El dashboard guarda el error para cada canal.
- **Telegram devuelve HTTP 429:** se ha alcanzado un límite temporal. Espera y no reduzcas el intervalo de sondeo.
- **No hay score técnico:** el pool puede ser demasiado nuevo, tener poca liquidez o carecer de velas suficientes.
- **El dashboard deja de actualizar:** revisa que la consola siga abierta y que Windows no haya suspendido el PC.


#### Pruebas automáticas

Desde la carpeta `solana_memecoin_scanner_mvp`, ejecuta:

```bash
python -m unittest discover -s tests -v
```

Las pruebas offline verifican las dos rutas temporales, la agregación OHLCV, la exclusión de velas abiertas y que la máquina de estados no salte etapas y retroceda cuando corresponde. No sustituyen la prueba con datos reales ni un backtest.
