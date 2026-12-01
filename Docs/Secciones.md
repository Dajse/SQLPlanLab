# Secciones del editor (📄 Query Editor)

Guía para ubicar cada elemento de la ventana principal y nombrarlo igual
entre nosotros. Nombres de código entre comillas simples.

## Mapa general

```text
===================== SQLPlanLab =====================
[S0] Pestañas: [Query Editor] [Audit Log] [Settings]
+----------+---------------+-------------------+------------+
| S1       | S2            | S3 Barra editor   | S9 ETAPAS  |
| PROYEC-  | BASE DE       | S4 Buscar (oculto)| mensajes + |
| TOS      | DATOS         | S5 Panel ejecución| historial  |
| filtro,  | botón +       +-------------------+ EJECUCIONES|
| ⤢ ⤡ ⇔,  | etiqueta      | S6 Barra result.  | [»]        |
| árbol,   | conexión,     | S7 Zona result.   |            |
| +Carpeta | filtro,       | S8 Aviso          |            |
| +Archivo | orden/grupo,  |                   |            |
| SQL      | árbol         |                   |            |
+----------+---------------+-------------------+------------+
Barra de estado: conexión actual
```

El área `Query Editor` es un divisor horizontal de 4 columnas: `S1 | S2 |
S3–S8 | S9`. `S3–S8` es a su vez un divisor vertical (editor arriba,
resultados abajo) que se redimensiona arrastrando. `S9` se oculta con el
botón `»` o con el toggle `Mostrar ejecuciones` del menú `Más`; el
cronómetro de `S3` también lo muestra/oculta al hacer clic.

## S0 — Pestañas principales y barra de estado

- Tres pestañas: `📄 Query Editor` (trabajo diario), `📋 Audit Log`
  (tabla Timestamp/Usuario/Servidor/Base de datos/Query/Estado/
  Duración/Filas), `⚙️ Settings` (límites, timeouts, limpieza de
  capturas). A la izquierda de las pestañas, con un espacio, los
  botones `S1` `S2` `S9` (muestran/ocultan esas secciones).
- Barra de estado inferior con la conexión activa.

## S1 — Panel PROYECTOS

- Título `📁 PROYECTOS` + botón `«` (oculta `S1`; se repone con
  el botón `S1` junto a la pestaña `Query Editor`).
- Filtro `🔍 Buscar en proyectos...`.
- Herramientas: `⤢` expandir todo, `⤡` contraer todo, `⇔` ancho +30%.
- Árbol de proyectos (`projects_tree`): carpetas y archivos `.sql`.
  Doble clic abre el archivo en `S5`; clic derecho abre el menú
  (nueva carpeta/archivo, renombrar, mostrar en Finder, eliminar).
- Botones `➕ Nueva Carpeta` y `📄 Nuevo Archivo SQL`.

## S2 — Panel BASE DE DATOS

- Botón `⚙️ Cambiar Conexión` y etiqueta de conexión (clicable: abre el
  detalle copiable; cambia de color según ambiente PROD/CERT/DEV).
- Título `📊 BASE DE DATOS` + botón `«` (oculta `S2`; se repone
  con el botón `S2` junto a la pestaña `Query Editor`), filtro `🔍 Filtrar lo ya cargado...`
  (solo filtra la caché local), combos de orden (`Nombre A-Z`,
  `Esquema · nombre`) y agrupación (`Por tipo`, `Por esquema`).
- Árbol de objetos (`database_tree`) con aviso `Cargando objetos...`.

## S3 — Barra del editor

De izquierda a derecha: `▶ RUN` (ejecuta la selección o todo),
`📋 PLAN` con menú (estimado sin ejecutar / real con estadísticas),
`Cancelar`, separador, `Format`, `Buscar`, `Analizar`, menú `Más`
(`Cargar a disco...`, `Abrir captura de disco...`, `Validate`,
`Clear Query`, `Mostrar ejecuciones`), separador y `⛶` (maximiza
el editor: oculta `S1`, `S2` y `S9`, y al salir restaura lo que
había), aviso `⚠️` (autorizar modo protegido, oculto por defecto),
`🛡️/🔓` modo protegido, cronómetro (clic = mostrar/ocultar `S9`),
política de límites, `⏳` carga.

## S4 — Buscar/Reemplazar del editor (oculto)

Se abre con `Buscar` o `Cmd+F`: campo `Buscar en SQL...`, estado,
`↑ ↓ ×`, y fila `Reemplazar:` (`Reemplazar`, `Todo`) tras pulsar `>`.

## S5 — Panel de ejecución

`query_editor`: área oscura donde se escribe el SQL del archivo actual.
Autoguardado cada 5 s. `Cmd+Enter` ejecuta.

## S6 — Barra de resultados

Vistas `Results Messages Log Plan` (conmutan `S7`), menú `Download`
(vista previa `.csv/.json/.xlsx`, por conjunto, todo completo, `.zip`,
reporte `.html`), `Copy` (copia la selección en TSV, o todo con
cabecera si no hay selección; `▾` elige con cabecera, sin cabecera
o todo; `Ctrl+C` en la grilla equivale a sin cabecera), `SQL` (abre la
pestaña SQL), `Total...` (conteo con consulta aparte), `Limpiar`,
paginación de disco `◀ Pag. n/m ▶ Filas: n Actualizar` (solo visible
con captura en disco), y búsqueda `Buscar en resultados... ↑ ↓`.

## S7 — Zona de resultados

Cuatro vistas más la pestaña `SQL`:

| Vista | Contenido |
|---|---|
| `Results` | Grillas `Result N (filas)`; una pestaña por conjunto |
| `Messages` | Mensajes PRINT y resumen (`results_text`) |
| `Log` | Bitácora con hora (`messages_log`) |
| `Plan` | Plan de ejecución gráfico (`plan_widget`) |
| `SQL` | SQL enviado al servidor (solo lectura) + pie |

Pie de la pestaña `SQL` (dos líneas): línea 1 con líneas,
caracteres, comentarios y filas del resultado; línea 2 con
`Archivo: <carpeta>/<archivo>` o `sesión libre (sin archivo)`.
Botones `Copiar SQL` e `Ir a origen` (selecciona el archivo en `S1`
y lo carga en `S5`; si ya no existe muestra el error en el Log).

## S8 — Aviso de resultados

`results_notice`: una línea bajo `S7` con el estado
(vista previa, páginas de disco, totales, duración `hh:mm:ss.mmm`).
Texto seleccionable.

## S9 — Panel ETAPAS / MENSAJES SISTEMA / EJECUCIONES

- `ETAPAS` + total (arriba del todo): barra de 4 fichas pegadas
  (`Conectar`, `Ejecutar`, `Respuesta`, `Presentar`), letra pequeña,
  cada una con su color y cronómetro. La ficha activa se enciende;
  al terminar todo queda en verde con su duración, en ámbar si fue
  parcial (`⚠ Parcial`) y en rojo la etapa donde falló (`❌ Error`,
  `⏱ Timeout`, `⛔ Cancelada`). El total muestra `En curso…` o el
  estado final con su tiempo. Se reinicia con cada ejecución y con
  `Limpiar`; nunca queda colgada.
- `MENSAJES SISTEMA` + `Limpiar`: lista de mensajes en orden de
  aparición (`app_messages_list`).
- `EJECUCIONES` (sin botón: ocultar se hace con `S9` junto a la
  pestaña `Query Editor`, con `»`, con `Mostrar ejecuciones` del
  menú `Más` o con el cronómetro de `S3`):
  archivo SQL actual (`history_source`), lista de capturas
  (`execution_list`, doble clic carga la captura), metadato de la
  seleccionada y botón `Actualizar historial`.
- Botón de borde `»/«` para mostrar u ocultar el panel.

## Nombres acordados

- `Panel de ejecución` = `S5` (donde se escribe el SQL).
- `Panel de resultados` = `S6 + S7 + S8`.
- `Pestaña SQL` = vista `SQL` de `S7` con su `pie`.
- `Ir a origen` = botón que lleva del `SQL` ejecutado a su archivo
  en `S1` y lo carga en `S5`.
- `Árbol de proyectos` = árbol de `S1`.
- `Historial / ejecuciones` = `S9`.
