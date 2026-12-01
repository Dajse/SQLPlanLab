# ⌨️ GUÍA RÁPIDA - SQLPlanLab

## 🎮 Atajos de Teclado

| Atajo | Acción |
|-------|--------|
| `Cmd + Enter` | Ejecutar Query ▶️ |
| `Cmd + K` | Validar Query ✓ |
| `Cmd + F` | Formatear SQL 📋 |
| `Cmd + L` | Limpiar Editor 🗑️ |
| `Cmd + D` | Desconectar ❌ |
| `Tab` | Cambiar entre paneles |
| `Cmd + 1` | Tab Query Editor 📄 |
| `Cmd + 2` | Tab Audit Log 📋 |
| `Cmd + 3` | Tab Settings ⚙️ |

---

## 🖱️ Click Actions

### Projects Panel (izquierda)
- **Single Click**: Seleccionar proyecto y cargar servidores
- **Double Click**: No aplicable
- **Botón "Connect"**: Conectar al servidor seleccionado
- **Botón "Disconnect"**: Desconectar del servidor actual

### Servers Panel (centro)
- **Single Click**: Ver info del servidor en panel inferior
- **Double Click**: Conectar automáticamente
- **Botón "−"**: Colapsar panel (más espacio para editor)
- **Botón "+"**: Expandir panel de servidores

### Query Editor (derecha)
- **Type SQL**: Editar queries
- **Botón "Execute"**: Ejecutar (con validación automática)
- **Botón "Validate"**: Solo validar sin ejecutar
- **Botón "Format"**: Reformatear SQL
- **Botón "Clear"**: Borrar todo

### Results
- **"Table"**: Ver resultados como tabla (HTML)
- **"Text"**: Ver resultados como texto (TSV)
- **"Messages"**: Ver log de operaciones
- **"Copy"**: Copiar al portapapeles
- **"Export"**: Descargar como CSV

---

## 🔐 PROD SAFETY FEATURES

### ⚠️ Producción (🔴 Red Servers)
1. ✅ **Confirmación obligatoria**: Popup antes de ejecutar
2. ✅ **Warnings**: Detecta DELETE/UPDATE sin WHERE
3. ✅ **Audit trail**: Todas las operaciones registradas
4. ✅ **Preview**: Ver filas antes de actualizar (próxima)

### 🔷 Development (🟢 Green Servers)
- Sin confirmación adicional
- Warnings mostrados pero sin bloqueo
- Auditoría habilitada igual

---

## 📋 FLUJOS TÍPICOS

### Flujo A: Ejecutar SELECT
```
1. Selecciona proyecto (left panel)
2. Elige servidor (center panel, double-click)
3. Escribe: SELECT * FROM users WHERE id > 10
4. Click "Execute" ▶️
5. Resultados en tabla o texto
```

### Flujo B: Query Peligrosa en PROD
```
1. Conectado a 🔴 PROD-SQL-01
2. Escribe: DELETE FROM logs
3. Click "Validate" → ⚠️ Warning: DELETE sin WHERE
4. Click "Execute" → ⚠️ Popup PROD: "Continue?"
5. Click "Yes" → Ejecuta con audit trail
```

### Flujo C: Ver Auditoría
```
1. Click Tab "📋 Audit Log"
2. Filtrar por Status: "Success"
3. Ver tabla con detalles
4. Click "Export" → Descarga CSV
5. Click "Refresh" → Recarga logs
```

### Flujo D: Configurar Seguridad
```
1. Click Tab "⚙️ Settings"
2. Marcar/desmarcar opciones:
   ☑️ Require confirmation for Production
   ☑️ Show preview before UPDATE/DELETE
   ☑️ Enable audit logging
3. Click "💾 Save Settings"
```

---

## 💡 TIPS & TRICKS

### Panel Colapsable
- **Colapsar**: Click "−" para más espacio en editor
- **Expandir**: Click "+" para ver servidores de nuevo
- **Tamaño**: Se restaura automáticamente

### Results Display
- **Table Mode**: Ideal para visualizar filas
- **Text Mode**: Ideal para copiar/exportar
- **Messages**: Ver log de timestamps

### Query Formatting
- Click "📋 Format" automáticamente:
  - Indenta SELECT, FROM, WHERE
  - Uppercase KEYWORDS
  - Alineación profesional

### Keyboard Efficiency
- `Cmd+Enter` ejecuta directamente (sin botón)
- `Cmd+K` valida sin ejecutar
- Tab mueve entre campos

---

## 🎯 STATUS INDICATORS

### Status Bar (abajo)
- **🟢 Connected to [SERVER]**: Conectado correctamente
- **🔴 Disconnected**: Sin conexión
- Muestra: Servidor, Ambiente (PROD/DEV)

### Server Colors
- **🔴 Red Circle**: Production (requiere confirmación)
- **🟢 Green Circle**: Development/Testing (normal)

### Audit Status (tabla Audit Log)
- **🟢 Verde**: Query ejecutada successfully
- **🟡 Amarillo**: Query con warnings
- **🔴 Rojo**: Query falló

---

## 🔧 CONFIGURACIÓN

### Security Settings
```
✓ Require confirmation for Production queries
  → Popup antes de ejecutar DELETE/UPDATE/DROP en PROD

✓ Show preview before UPDATE/DELETE
  → Muestra filas que se van a cambiar (próxima)

✓ Enable audit logging
  → Registra todas las operaciones

✓ Block dangerous operations
  → Previene DELETE sin WHERE sin confirmación
```

### Performance Settings
```
Query timeout: 30 segundos (5-300s)
  → Cancela queries que tardan más

Cache TTL: 300 segundos (1-60min)
  → Guarda resultados por tiempo

Connection Pool: 5 conexiones (1-20)
  → Mejora performance reutilizando conexiones

Enable result caching: ON
  → Cachea resultados para queries repetidas
```

---

## 🆘 TROUBLESHOOTING

### "Please connect to a server first"
→ Tienes que hacer double-click en un servidor para conectar

### "This is a PRODUCTION server!"
→ Esto es normal, popup de confirmación para PROD

### Query "SELECT" devuelve "Syntax Error"
→ Haz click en "Validate" para ver el error exacto

### Resultados no aparecen
→ Intenta cambiar Display mode (Table → Text → Messages)

### Panel de servidores desapareció
→ Click "+" en la esquina superior del panel central

---

## 📊 INFORMACIÓN ÚTIL

### Estructura de Proyectos
- **Production Systems**: Servidores de PROD (🔴)
- **Development**: Servidores de DEV (🟢)
- **Certification**: Servidores de CERT (🟢)

### Cada Servidor Contiene
- Name: Identificador
- Host: FQDN (prod-server.database.windows.net)
- Port: 1433 (SQL Server)
- Environment: Prod/Dev/Cert

---

**Last Updated**: 2026-07-14  
**Version**: Phase 2A  
**Status**: Complete ✅
