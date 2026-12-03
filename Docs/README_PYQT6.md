# SQLPlanLab Mac - PyQt6 Edition 🚀

**Herramienta de escritorio moderna** para ejecutar queries SQL contra Azure SQL con controles de seguridad, caché y auditoría.

## ✅ Status

- **Framework**: PyQt6 (reemplazó Swift para mejor compatibilidad VS Code)
- **Language**: Python 3.14
- **Plataforma**: macOS, Windows, Linux
- **Phase**: 🔨 **Phase 2A - Backend Integration**

---

## 🎯 Quick Start

### 1️⃣ Setup (Primera vez)
```bash
cd SQLPlanLab
chmod +x setup.sh
./setup.sh
```

### 2️⃣ Ejecutar la Aplicación

**Opción A: Desde VS Code Terminal** ⭐ (Recomendado)
```bash
source venv/bin/activate
python app.py
```

**Opción B: Usar launcher script**
```bash
./launch.sh
```

**Opción C: Crear app bundle para distribución**
```bash
./create_xcode_project.sh
```

---

## ⚡ Características Implementadas

### 🔒 Security Features
- ✅ Validación estática de delimitadores y advertencias para operaciones destructivas (no sustituye la validación del motor SQL Server)
- ✅ Auditoría SQLite (timestamp, user, server, query, status)
- ✅ Confirmación obligatoria para Producción
- ✅ Preview de cambios (UPDATE/DELETE preview)
- ✅ Timeout de queries (30s default, incluye conexión y lectura)
- ⏳ Retry automático con exponential backoff

### 🚀 Performance Features
- ✅ Result caching (5 minutos TTL, configurable)
- ✅ Connection pooling (5-10 conexiones reutilizables)
- ✅ Ejecución asíncrona de consultas en procesos aislados
- ✅ Lazy loading de metadata para categorías y columnas del árbol de base de datos

### Protección de consultas grandes en la aplicación de escritorio

- Con la configuración predeterminada, la grilla muestra una **vista previa**:
  el límite de filas se configura en Settings (1.000 por defecto).
  En este modo el máximo interno es
  **1.000 filas por conjunto**, **200 columnas por conjunto**, y un presupuesto
  **global** de **50.000 celdas** y **8 MiB de datos UTF-8** compartido entre hasta
  **20 conjuntos**.
  El primer límite alcanzado detiene la lectura. Una consulta con más de 200
  columnas se rechaza con un mensaje para seleccionar menos columnas.
- Las filas se leen una a una; la grilla usa un modelo virtual, sin un objeto
  visual por celda. Los resultados anteriores se liberan antes de otra ejecución
  y no se guardan en caché.
- Cada consulta corre en un proceso independiente. **Cancelar** termina ese
  proceso sin bloquear la interfaz; no se permite una segunda consulta simultánea.
  Cerrar la ventana también cancela y espera la terminación del proceso.
- El timeout en **Settings** se aplica a la siguiente consulta y cubre
  autenticación, conexión, ejecución y lectura: **30 segundos** por defecto
  (1–3.600 segundos, persistente). También se configura el timeout ODBC.
- Las celdas se abrevian a **4.096 caracteres**. La sesión SQL usa
  `SET TEXTSIZE 16384` para limitar textos/binarios grandes antes de su descarga.
  TEXTSIZE se expresa en **bytes**, no en filas ni caracteres: afecta tipos
  compatibles como varchar(max), nvarchar(max), varbinary(max), text, ntext e
  image, no todos los tipos SQL (por ejemplo, no es un límite general de XML).
  La abreviación local a 4.096 caracteres es independiente y puede recortar antes.
  Este ajuste puede recortar valores aunque se devuelvan pocas filas; la grilla
  siempre lo advierte. No es apropiada para recuperar definiciones o LOB completos.
- Un vigilante comprueba la memoria máxima del proceso SQL cada 100 ms y lo
  termina si supera **256 MiB** en macOS/Linux. Es una protección reactiva, no
  una reserva ni un límite estricto impuesto por el SO: una asignación nativa
  individual puede superar temporalmente el umbral. El límite de 8 MiB corresponde
  a los datos de la vista previa, no a toda la memoria de Python/Qt/ODBC.
- El aviso **RESULTADO RECORTADO** permanece junto a cada grilla; la auditoría
  distingue resultados parciales, errores, cancelaciones y timeout. Copiar y
  exportar incluyen **solo la vista previa**, nunca las filas omitidas.
  Copiar usa la grilla seleccionada; CSV exporta los conjuntos en bloques y
  JSON los agrupa en `result_sets` y XLSX usa una hoja por conjunto.
- Los resultados se muestran en **Results / Messages**, con una grilla estilo
  Azure (cabeceras, selección por celda y filas numeradas) por conjunto.
  La actividad de la aplicación está en una pestaña **Log** junto a **Messages**;
  ya no ocupa un panel fijo debajo de los resultados.
  Para un SELECT independiente se detiene el cursor al completar la vista previa;
  no se descarta toda la tabla mediante `nextset()`. En batches o procedimientos
  se usa `nextset()` para recuperar otros conjuntos: ese avance puede requerir
  descartar filas restantes y sigue sujeto al timeout.
  Si se agota el presupuesto global se informa de conjuntos no
  cargados y se cancela el cursor.
  No se reescribe el SQL con
  `TOP` ni se aplica `SET ROWCOUNT`, para no limitar inadvertidamente un
  `UPDATE`/`DELETE`. Al agotar el presupuesto/cancelar se interrumpe el cursor: las sentencias
  posteriores de un batch podrían no ejecutarse. La conexión conserva el
  autocommit existente; cancelar **no revierte cambios ya confirmados**.
- El botón muestra **RUN (section)** cuando hay texto seleccionado y ejecuta
  únicamente esa selección, también con Cmd+Enter o captura automática.
  Al quitar la selección vuelve a **RUN** y ejecuta el script completo.
- En Run protegido, `GO` en una línea independiente separa bloques explícitos.
  Se ejecutan en orden en la misma conexión; si un bloque produce un error SQL,
  se conservan los resultados recibidos y se intenta el siguiente. **Messages**
  muestra el número de bloque, sus líneas en el editor, el detalle que devuelva
  el controlador y el resumen de cada bloque. La línea exacta del error solo se
  conoce si SQL Server la informa; puede ser relativa al bloque o a un procedimiento.
  Se admiten hasta 100 bloques y se mantienen los límites globales de resultados.
  El timeout, la cancelación o los límites pueden impedir ejecutar bloques posteriores.
  `GO` no es una transacción ni revierte escrituras; las variables locales no
  se comparten entre bloques. Sin `GO` el script se envía como un único batch:
  un error de compilación puede impedir que SQL Server devuelva cualquier resultado.
  No se dividen ni reejecutan automáticamente sentencias separadas por `;`.
  Por ejemplo, para ejecutar consultas independientes:

  ```sql
  SELECT 'a';
  GO
  EXEC sp_helpindex 'dbo.MiTabla';
  GO
  SELECT name FROM sys.tables;
  ```

  Una llamada a `sp_helpindex` que no es la primera sentencia de un batch
  requiere `EXEC`; separarla con `GO` también la convierte en un batch nuevo.
- El contador **HH:MM:SS** permanece visible y se actualiza durante ejecución
  y conteo; conserva la duración al finalizar. La carga de metadata tiene un
  indicador independiente.
- La primera fila y actualizaciones acotadas se publican durante la lectura.
  Si hay timeout, error o cancelación, se conservan las filas ya recibidas por
  la interfaz, marcadas como parciales y con total desconocido. No hay garantía
  de filas antes de que SQL Server las envíe: conexión, bloqueos, joins y
  ordenamientos pueden consumir el timeout antes de la primera fila.

### Analizar antes de ejecutar

- **Analizar** identifica fuentes estáticas del SQL y presenta el informe en
  **Messages**, sin ejecutar la sentencia ni hacer `COUNT` sobre sus datos.
  Conserva las grillas existentes.
- Consulta catálogos para mostrar filas aproximadas de tablas, cantidad y
  listado de campos, índices, espacio reservado de datos/índices y última
  actualización disponible de alguna estadística.
  [`sys.partitions.rows`](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-partitions-transact-sql)
  es una estimación; se consideran heap/índice clustered, sin sumar otra vez
  las filas de cada índice no clustered.
- Las cifras corresponden al objeto completo, **no** al resultado de WHERE,
  JOIN o agrupaciones. No es un plan de ejecución ni una predicción de duración.
  Los permisos de metadata pueden ocultar objetos o estadísticas.
- Análisis estático, no exhaustivo: hasta 200.000 caracteres, 50 objetos y
  200 campos listados por objeto. SQL dinámico, funciones, temporales y nombres
  remotos pueden no resolverse; se informan las limitaciones detectadas.
  No expande dependencias de vistas ni sinónimos.

### Captura a disco y páginas

- **Run** mantiene la vista previa protegida por defecto. Con más de 1.000
  registros, sin límite de filas o con control porcentual de RAM, cambia
  automáticamente a captura paginada en disco **desde el inicio**, antes de
  acumular datos en RAM. No espera a llenar la memoria para volcarla.
  También puedes usar **Más → Cargar a disco...**. La captura requiere
  un único SELECT independiente; no acepta
  batches, procedimientos ni escrituras. La validación estática es conservadora,
  no una frontera de seguridad: utiliza permisos SQL de solo lectura.
- Elige un archivo local nuevo `.cloudsql`; nunca se sobrescribe uno existente.
  Se guarda incrementalmente en SQLite, sin acumular la tabla en RAM.
  **Más → Abrir captura...** permite consultarlo después sin conexión SQL.
- Las capturas automáticas se crean en la subcarpeta `captures/` junto a `app.py`,
  independientemente de la carpeta desde la que se lance la aplicación, con nombres
  únicos y permisos `0600`; su ruta se informa en Log. Persisten hasta que el
  usuario las elimine. Guardar millones de filas requiere espacio y tiempo.
  La carpeta se crea con permisos `0700` cuando no existe. Si no se puede escribir,
  se informa del error y no se inicia la captura; no se usa otra ruta silenciosamente.
  Las capturas antiguas en `~/.cloudsqlops/captures` no se mueven ni eliminan:
  siguen accesibles mediante Abrir captura. La ubicación manual sigue siendo elegible.
- El panel derecho **EJECUCIONES** muestra las capturas a disco del archivo SQL
  abierto en Proyecto, con formato **aaaaMMdd-HH:MM:SS (rows:####)**, más nuevas
  primero. La asociación usa la ruta completa del archivo SQL al iniciar la
  captura y persiste en `captures/history.sqlite`; cambiar de archivo durante
  una ejecución no cambia su propietario. Run protegido no genera historial.
  Las ejecuciones sin archivo SQL quedan agrupadas bajo **Sin archivo SQL**.
  Se muestran las 500 más recientes por archivo, sin cargar sus resultados en RAM.
  El listado relee solo la metadata confirmada de cada captura en un proceso
  auxiliar, para recuperar filas/estado aunque la aplicación se haya cerrado
  antes de actualizar el catálogo; si no puede releerla, indica el problema y
  conserva el último estado registrado.
- Al seleccionar una ejecución se muestran su ruta, filas guardadas, estado
  y motivo de interrupción. **Doble clic** abre su captura sin conexión SQL y
  restaura las grillas paginadas y los mensajes de esa ejecución. Una captura
  interrumpida conserva lo confirmado; una ejecución que falló antes de crear
  resultados puede aparecer en el historial, pero no tendrá grilla recuperable.
  Las capturas previas a esta funcionalidad no tienen asociación: se siguen
  abriendo mediante **Más → Abrir captura de disco...**. Mover/renombrar un SQL
  no migra su asociación anterior.
- El panel se redimensiona arrastrando el separador, se oculta con **Ocultar**
  (o plegando el separador) y se restaura con el botón **«** que permanece en
  el borde derecho, o con **Más → Mostrar ejecuciones**. El separador tiene
  mayor área de arrastre; el panel puede estrecharse y recupera un ancho
  utilizable incluso después de plegarlo completamente.
- **Settings → Limpiar archivos de captures...** pide confirmación antes de
  eliminar los `.cloudsql` de esa carpeta y sus entradas de historial.
  No elimina proyectos, archivos SQL, subcarpetas, enlaces simbólicos ni
  capturas manuales fuera de `captures/`. No es borrado seguro criptográfico.
  Se bloquea mientras hay consultas, lecturas, exportaciones u operaciones de
  historial activas. Si se elimina la captura abierta, se limpia también la
  grilla; los fallos de borrado se informan y no se presentan como éxito total.
- En **Settings → Guardar Configuración** se guardan y restauran al reiniciar:
  - **Limitar registros**: 1.000 por defecto, hasta 2.000.000.000 configurables.
    Desmarcar significa **sin límite de filas**, no sin límites de seguridad.
    El mismo límite se aplica a Run y a la captura manual. En batches protegidos
    es por conjunto; los presupuestos globales pueden recortar antes.
  - **Limitar espacio de captura**: 512 MiB por defecto, configurable entre
    16 MiB y 1 TiB, o desmarcado sin tope de archivo configurado.
  - **Limitar RAM del sistema**: opcional, 80% recomendado; acepta 10–95%,
    incluido 90%. En macOS se mide RAM activa + cableada + ocupada por compresión
    respecto de RAM física; no es la suma de memoria virtual ni necesariamente
    coincide con el indicador de presión de Activity Monitor. En Linux se usa
    MemAvailable/MemTotal. No es el porcentaje exclusivo de SQLPlanLab.
  - Timeout de consulta 30 s; timeout de captura **600 s** (30–86.400 s).
  Los cambios se aplican a ejecuciones nuevas **después de Guardar**.
  La barra del editor indica límite de filas activo o sin límite, y RAM si aplica.
  Se retiraron controles decorativos que no aplicaban sus valores; las
  protecciones internas, auditoría, coloreado y numeración permanecen activos.
- Si los ajustes de Run requieren disco pero el script contiene varios
  SELECT, EXEC u otras sentencias incompatibles con captura, se ofrece
  **ejecutar el script completo en modo protegido**, con confirmación y
  **No** seleccionado por defecto. Conserva los ajustes guardados y el umbral
  de RAM; aplica hasta 1.000 filas por resultado (o el límite menor configurado)
  y los presupuestos globales existentes, sin captura ni historial.
  EXEC y escrituras pueden tener efectos en el servidor; cancelar no revierte
  cambios confirmados. No se extrae ni ejecuta automáticamente solo un SELECT.
  Los rechazos de Run abren Log para que no parezca que el botón no responde.
  La autorización se recuerda por archivo y contenido SQL, también al reiniciar:
  los siguientes Run del mismo script no repiten el popup. Cambiar el SQL o
  ejecutar desde otro archivo requiere una nueva confirmación. Los editores
  sin archivo comparten una identidad de sesión libre, diferenciada por contenido.
  Solo se guardan hashes de la ruta y del SQL, no el texto del script.
  Junto a **Más** aparece un icono de advertencia cuando se utiliza este modo;
  pulsarlo vuelve a abrir el popup **sin ejecutar SQL**. Elegir No allí retira
  la autorización y el siguiente Run vuelve a preguntar. Si falla el guardado,
  se informa y no se recuerda la confirmación; la ejecución ya autorizada sí
  puede continuar. Las protecciones y la ausencia de historial no cambian.
- La escritura de configuración es atómica; si falla, se informa y se conserva
  la política anterior. Los valores se validan al guardar y al restaurar.
- Se detiene al alcanzar
  un límite o si quedan menos de **512 MiB libres**. La reserva para páginas
  SQLite y journal puede detener la captura antes del tamaño máximo.
  El control porcentual se muestrea aproximadamente cada medio segundo, también
  mientras el servidor no entrega filas. Si el sistema alcanza el umbral aun
  usando disco, la ejecución se detiene y lo confirmado permanece recuperable.
  Un fallo de medición se informa y detiene la consulta, no desactiva el control.
  Se mantiene además el vigilante del proceso de **256 MiB**: elegir 90% no
  autoriza a este proceso a consumir esa cantidad. Son protecciones reactivas,
  no un límite duro del SO; ninguna garantiza evitar un pico nativo instantáneo.
- Entre **Anterior / Siguiente** aparece **Pag.**, editable: escribe un número
  y pulsa Enter para saltar directamente; se muestra también el total de páginas
  de las filas ya confirmadas. Durante una captura ese total puede crecer.
  No se reejecuta SQL ni se descargan todas las páginas anteriores.
- **Filas:** permite cambiar los registros solicitados por página (1–10.000;
  500 por defecto). Confirma con Enter o al salir del campo; vuelve a la primera
  página y recalcula el total. Es una preferencia de la sesión, no cambia el
  límite de captura ni modifica el archivo.
  El tamaño efectivo se reduce por el presupuesto de **50.000 celdas**.
  Si se alcanzan **8 MiB** antes de completar una página lógica, se indica
  **Fragmento** y Siguiente continúa esa misma página sin omitir filas.
  Por ello el número de página puede mantenerse al avanzar entre fragmentos.
  **Actualizar** relee la posición actual.
  Solo una página queda cargada; la numeración conserva su posición en el archivo.
  **Buscar, copiar y Download operan sobre la página visible**, no sobre toda
  la captura. Limpiar la grilla no elimina el archivo.
- En capturas SQL nuevas, antes del SELECT se comprueba `@@TEXTSIZE = 16384`;
  si el servidor no lo confirma se informa y no se ejecuta el SELECT.
  Messages distingue ese valor verificado del límite local de caracteres.
  LOCAL-Dev no tiene servidor y se etiqueta como no verificado; las capturas
  anteriores tampoco se presentan como verificadas. La comprobación previa
  no garantiza el valor en sesiones internas de servidores remotos o funciones.
  El aviso es preventivo: no significa que todas las celdas estén truncadas ni
  establece un límite de registros. Los valores ya recortados no se recuperan
  al cambiar de página; es necesario volver a consultar si se necesitan completos.
- Se distingue la cantidad guardada de una captura completa o parcial.
  Solo una lectura terminada sin límites conoce el total del SELECT; alcanzar
  exactamente el límite de filas se considera parcial sin comprobar otra fila.
  Se confirman datos tras la primera fila y cada 100 filas o aproximadamente
  medio segundo de lectura. Timeout/cancelación conservan las filas confirmadas;
  las aún no confirmadas pueden perderse. Una interrupción abrupta de toda la
  aplicación puede dejar el estado en curso, mostrado como incompleto al reabrir.
- Son **valores de visualización**, no un respaldo de fidelidad completa:
  mantienen los límites TEXTSIZE/celdas, no los LOB completos ni tipos originales.
  El archivo contiene datos potencialmente sensibles, **no está cifrado** y
  se crea con permisos `0600` en macOS. El usuario administra su almacenamiento
  y eliminación; no lo guardes en ubicaciones compartidas o sincronizadas
  sin la autorización correspondiente.

### Árbol de objetos y total de filas

- Expande **Tablas**, **Vistas**, **Procedimientos** o **Funciones** para cargar
  los objetos visibles según los permisos del usuario. Expande un objeto para
  ver sus columnas y tipos. La carga es independiente de la consulta, usa
  procesos aislados, páginas de 200 elementos y timeout de 30 segundos.
- Cuando hay más objetos aparece **Cargar más...** (doble clic). El árbol mantiene
  como máximo 5.000 nodos de objetos/columnas; cambiar conexión libera lo anterior
  e ignora las respuestas de la conexión anterior. LOCAL-Dev sigue siendo una
  simulación, no una conexión real.
- Cada grilla distingue **filas visibles** de **Total**. Si se terminó de leer el
  conjunto sin recorte, el total es conocido (incluyendo cero). Si hay recorte,
  el total aparece como **desconocido**: no se inventa usando `cursor.rowcount`.
- Selecciona una grilla y pulsa **Calcular total...**. Para un SELECT simple se
  propone `SELECT COUNT_BIG(*)` con el mismo FROM/WHERE, sin ORDER BY. Revisa
  los filtros antes de aceptar. El conteo se ejecuta con los mismos botones
  Cancelar, timeout y protección de memoria; solo descarga un entero.
- Para batches, procedimientos, CTE, DISTINCT, TOP, agrupaciones o paginación,
  escribe un `SELECT COUNT_BIG(*) AS total FROM ...` independiente equivalente
  al conjunto seleccionado. Puedes contar una subconsulta con columnas nombradas.
  Nunca se reejecuta automáticamente un batch con escrituras para contar.
  La validación local es conservadora y no sustituye permisos de solo lectura
  en SQL Server.
- Un conteo independiente puede ser costoso en el servidor y refleja un momento
  distinto de la vista previa. El aviso lo indica y la auditoría guarda el SQL
  de conteo. Su exactitud respecto a los filtros depende de la consulta confirmada.
- El pie de resultados muestra también **Tiempo: HH:MM:SS.mmm** de la ejecución.
  Los textos de estado (pie, aviso, metadata de ejecución y Settings) son
  seleccionables para copiarlos.
- Haz clic en la etiqueta de conexión sobre el árbol (ej. `SFSC-Dev-01 | ...`)
  para ver Alias, Servidor, Base de datos, Ambiente, Subscription y Resource
  group con botones **Copiar** / **Copiar todo**. La contraseña nunca se muestra.

Estas protecciones corresponden al editor de escritorio lanzado con `app.py`.
El ejecutor CLI `python/sql_executor.py` y el connector legacy conservan sus
comportamientos de exportación; no tienen estos límites de vista previa.

### Editor SQL y descargas

- Coloreado incremental de palabras SQL, comentarios, cadenas, identificadores,
  números y variables. No reescribe el SQL, no lo valida contra el servidor ni
  modifica el cursor. Reconoce comentarios anidados y cadenas multilínea.
  Las líneas individuales de más de 16.384 caracteres se muestran sin colorear
  para acotar el trabajo síncrono del resaltador.
- **Enter** conserva la indentación actual. **Format** formatea todas las
  sentencias en un proceso separado; no se reformatea automáticamente mientras
  escribes. El cambio es deshacible en una operación y conserva aproximadamente
  la posición del cursor. Si editas o cambias el documento durante el formateo,
  se descarta la respuesta anterior.
- Format acepta hasta 200.000 caracteres y tiene timeout de 5 segundos. Al
  superar el límite o fallar, el SQL original se conserva y se informa en Log.
- Barras compactas sobre el editor y los resultados, sin botones duplicados
  debajo de la grilla. **Más** conserva Validate y Clear Query; **Download**
  agrupa los tres formatos. Los controles que no caben en ventanas estrechas
  pasan al menú de desbordamiento de la barra. El contador y Cancelar permanecen
  disponibles durante la ejecución. El separador permite ajustar editor/grilla.
- Los números de línea se dibujan en un margen externo: no forman parte del
  SQL, no se copian ni exportan, y solo se pintan las líneas visibles. El margen
  ajusta su ancho al número de líneas y al tamaño de fuente.
- **Buscar** o **Cmd+F** con foco en el editor abre la búsqueda SQL.
  **Enter / Shift+Enter** recorren coincidencias y **Esc** cierra el buscador.
  La búsqueda es literal, sin distinguir mayúsculas y con vuelta al inicio/final;
  no modifica ni reformatea el documento.
- El buscador de la barra de resultados recorre **solo la grilla seleccionada**
  usando Enter, Shift+Enter o las flechas. Espera 200 ms al escribir y procesa
  hasta 250 celdas por bloque, cediendo el control a la interfaz entre bloques.
  Indica la fila/columna encontrada o la ausencia de coincidencias.
  Cambiar de grilla o limpiar resultados cancela la búsqueda anterior.
  No filtra ni cambia totales, exportaciones o consultas; Messages/Log no son
  parte de la búsqueda de grilla.
- **Download → .csv / .json / .xlsx** descarga todos los conjuntos
  de la vista previa, nunca vuelven a consultar SQL ni recuperan las filas
  recortadas. CSV usa bloques, JSON conserva `result_sets` con los indicadores
  de recorte y XLSX genera una hoja `Result N` por conjunto, con celdas de texto
  (no evalúa valores como fórmulas). CSV contiene valores sin transformación:
  ten precaución al abrir datos no confiables en hojas de cálculo.
- La escritura se hace fuera de la interfaz, con timeout de 30 segundos y una
  sola exportación simultánea. El destino se reemplaza solo al finalizar; ante
  fallos se limpia el temporal y se informa en Log. Puedes seguir consultando
  mientras se exporta; cerrar la ventana espera a que finalice la exportación.
  Formateo y exportación reutilizan el vigilante reactivo de memoria de 256 MiB.
  XLSX requiere `openpyxl`, incluido en las dependencias del proyecto.

Pruebas locales sin acceder a Azure ni a una base de datos:

```bash
QT_QPA_PLATFORM=offscreen venv/bin/python -m unittest discover -s python -p 'test_*preview*.py' -v
```

### 📊 UI/UX Features
- ✅ 3 Tabs: Query Editor, Audit Log, Settings
- ✅ 4-Panel Layout: Projects, Servers, Query, Results
- ✅ Resaltado SQL incremental en tiempo real sin reescribir el documento mientras se edita
- ✅ Numeración externa de líneas y búsqueda literal en SQL/resultados
- ✅ Formateo de todas las sentencias SQL con preservación aproximada de la posición del cursor
- ✅ Formateo en proceso aislado para no bloquear la interfaz
- ✅ Resultados en grilla SQL y mensajes de ejecución separados
- ✅ Real-time message logging
- ✅ Indicador de actividad en cabecera para consultas y carga del árbol de objetos
- ✅ Status bar con connection status
- ✅ Resultados en pestañas Messages/Results/Log, con una grilla independiente por conjunto dentro del presupuesto de memoria y exportación CSV/JSON/XLSX de vistas previas
- ✅ Consultas con varias sentencias: CSV separa vistas previas en bloques y JSON las agrupa en `result_sets`

---

## 📁 Project Structure

```
SQLPlanLab/
├── app.py                    # 🆕 Main PyQt6 application (510 lines)
├── launch.sh                 # 🆕 Launcher script for macOS
├── setup.sh                  # Initial setup & venv
├── python/                   # Backend modules
│   ├── config_manager.py     # JSON config + defaults
│   ├── query_validator.py    # SQL validation & formatting
│   ├── cache_manager.py      # Result caching (memory + disk)
│   ├── audit_logger.py       # SQLite audit trail
│   ├── azure_sql_connector.py # Connection pooling (pyodbc)
│   ├── error_handler.py      # Centralized error handling
│   ├── main.py              # CLI bridge
│   └── requirements.txt      # Python dependencies
├── config/
│   └── config.json          # 3 example projects + settings
├── .vscode/                 # VS Code integration
│   ├── launch.json          # Debug configurations
│   ├── tasks.json           # Build & run tasks
│   ├── settings.json        # Workspace settings
│   └── extensions.json      # Recommended extensions
└── venv/                    # Python virtual environment (created by setup.sh)
```

---

## 🔧 Configuración

### config.json
Ubicación: `~/.config/sqlplanlab/config.json` (legado `~/.cloudsqlops/` se migra solo al arrancar)

Estructura:
```json
{
  "settings": {
    "confirmProductionQueries": true,
    "showChangePreview": true,
    "enableAuditLog": true,
    "enableCache": true,
    "queryTimeout": 30,
    "cacheExpiry": 300
  },
  "projects": [
    {
      "name": "Production Systems",
      "servers": [
        {
          "name": "PROD-SQL-01",
          "host": "prod-server.database.windows.net",
          "environment": "Prod",
          "port": 1433
        }
      ]
    }
  ]
}
```

---

## 📋 Implementation Checklist

**Phase 1: Architecture & UI** ✅ (10/10 complete)
- [x] Design specification
- [x] Backend modules (6 modules)
- [x] PyQt6 UI layout
- [x] Configuration system
- [x] Audit logging
- [x] Error handling

**Phase 2A: UI-Backend Integration** 🔨 (In Progress)
- [ ] Wire Execute button → ConnectionPool
- [x] Wire Validate button → QueryValidator
- [x] Wire Format button → format_sql()
- [ ] Results display (table/text modes)
- [ ] Server selection & connection
- [ ] Status bar updates

**Phase 2B: Database Connectivity** ⏳
- [ ] Install ODBC Driver 17
- [ ] pyodbc configuration
- [ ] Test Azure SQL connection
- [ ] Query execution flow

**Phase 2C: Complete All Screens** ⏳
- [ ] Production confirmation dialog
- [ ] Change preview dialog
- [ ] Audit log viewer
- [ ] Error display screen

**Phase 3: Testing** ⏳
- [ ] Unit tests for backend modules
- [ ] Integration tests
- [ ] Performance testing
- [ ] Security testing

**Phase 4: Polish & Release** ⏳
- [ ] Dark/Light theme
- [ ] Keyboard shortcuts
- [ ] Code signing
- [ ] .app bundling
- [ ] v1.0 release

---

## 🛠️ Development

### Añadir nuevas features

**1. Crear nuevo método en backend** (`python/`)
```python
# python/new_feature.py
class NewFeature:
    def do_something(self):
        return "result"
```

**2. Importar en app.py**
```python
from new_feature import NewFeature
```

**3. Wire en UI**
```python
# En app.py
self.feature = NewFeature()
button.clicked.connect(lambda: self.on_feature_click())
```

### Testing Backend
```bash
source venv/bin/activate
python -c "from query_validator import QueryValidator; print(QueryValidator.validate_syntax('SELECT * FROM users'))"
```

### Debugging
```bash
source venv/bin/activate
python -m pdb app.py  # Run with debugger
```

---

## 🐛 Troubleshooting

### ❌ "ModuleNotFoundError: No module named 'config_manager'"
```bash
# Asegúrate que estás en el directorio correcto
cd SQLPlanLab
source venv/bin/activate
python app.py
```

### ❌ PyQt6 no se ve en macOS
```bash
# Asegúrate que estás en VS Code terminal o use:
./launch.sh
```

### ❌ Virtual environment no encontrado
```bash
# Ejecuta setup.sh
chmod +x setup.sh
./setup.sh
```

---

## 📚 Next Steps

1. **Test Query Editor**: Ejecuta la app y valida una query de prueba
2. **Connect to Database**: Instala ODBC Driver y prueba conexión
3. **Execute Queries**: Implementa full query execution flow
4. **Add Confirmations**: Production dialogs + previews
5. **Complete UI**: Las 7 pantallas del design

---

## 📖 Documentation

- [Setup Guide](SETUP.md)
- [Quick Start](QUICK_START.md)
- [Server Configuration](CONFIG_SERVERS.md)
- [Development Guide](DEVELOPMENT.md)
- [Project Structure](PROJECT_STRUCTURE.md)

---

## 🎨 UI Preview

**Tab 1: Query Editor**
```
┌─ Projects ─┬─ Servers ─┬─────── Query Editor ──────────┐
│  📁 Prod   │  🔴 PROD1 │ SELECT * FROM users          │
│  📁 Dev    │  🟢 DEV1  │ WHERE id > 100                │
│            │           │                              │
│            │           │ [Execute] [Validate] [Format]│
│            │           │                              │
│            │           │ 📊 RESULTS (45 rows, 5 cols)│
│            │           │ ┌────────────────────────┐   │
│            │           │ │ ID │ Name │ Email │    │   │
│            │           │ ├────────────────────────┤   │
│            │           │ │ 1  │ John │ j@... │    │   │
│            │           │ └────────────────────────┘   │
└────────────┴───────────┴──────────────────────────────┘
```

---

## 📞 Support

Contacta: [tu-email@company.com]

**Last Updated**: 2026-07-09  
**Status**: Phase 2A - Backend Integration in Progress
