# ⚙️ CONFIGURACIÓN DE SERVIDORES

## 🔐 Autenticación

Dos métodos (se eligen en el diálogo de conexión):

- **Azure CLI (`az login`)**: predeterminado, sin contraseñas.
- **Usuario y contraseña de SQL Server**: se piden en el diálogo, viajan
  solo en memoria al worker y **se borran al desconectar**; jamás se
  guardan en `config.sh`, `config.json` ni en la auditoría.

## 📍 Ubicación del Archivo

```
config/config.json
```

**Ruta completa:**
```
~/Tools/SQLPlanLab/config/config.json
```

---

## 🎯 Tres Formas de Configurar

### 1️⃣ **FORMA FÁCIL: Script Interactivo** ✨ (Recomendado)

```bash
cd SQLPlanLab
chmod +x config_servers.sh
./config_servers.sh
```

Menú:
```
1) List all servers         → Ver todos los servidores
2) Add new server          → Agregar nuevo servidor
3) Edit server             → Editar existente
4) Delete server           → Eliminar servidor
5) View config.json        → Ver archivo JSON
6) Exit                    → Salir
```

---

### 2️⃣ **FORMA RÁPIDA: Editar JSON Directamente**

**Opción A: Desde VS Code**
```bash
code config/config.json
```

**Opción B: Desde Terminal**
```bash
nano config/config.json
# o
vim config/config.json
```

---

### 3️⃣ **FORMA MANUAL: Python Script**

```bash
python3 << 'EOF'
import json

# Load config
with open('config/config.json', 'r') as f:
    config = json.load(f)

# Add new server to Development project
new_server = {
    "id": "dev-sql-02",
    "name": "SQL-DEV-02",
    "environment": "Dev",
    "host": "sql-dev-02.database.windows.net",
    "port": 1433,
    "databases": ["NewDB", "TestDB"],
    "requiresConfirmation": False,
    "timeout": 30,
    "favorite": False,
    "isConnected": False
}

# Find project and add server
for project in config['projects']:
    if project['name'] == 'Development':
        project['servers'].append(new_server)
        break

# Save
with open('config/config.json', 'w') as f:
    json.dump(config, f, indent=2)

print("✅ Servidor agregado!")
EOF
```

---

## 📋 ESTRUCTURA JSON

### Proyecto
```json
{
  "name": "Production Systems",           // Nombre del proyecto
  "description": "Servidores de Producción",
  "created": "2025-01-10T00:00:00Z",
  "favorite": true,                       // Proyecto favorito
  "servers": [ ... ]
}
```

### Servidor (dentro de proyecto)
```json
{
  "id": "prod-sql-01",                    // ID único (para código)
  "name": "SQL-PROD-01",                  // Nombre visible en UI
  "environment": "Prod",                  // Prod, Dev, o Cert
  "host": "sql-prod-01.database.windows.net",
  "port": 1433,                           // Puerto SQL Server
  "databases": ["MasterDB", "AnalyticsDB"],
  "requiresConfirmation": true,           // Require confirmación
  "timeout": 30,                          // Query timeout (segundos)
  "favorite": true,                       // Marcado como favorito
  "isConnected": false                    // Status actual
}
```

---

## 🔴 ENVIRONMENTS

### 🔴 **Prod** (Rojo)
- Requiere confirmación obligatoria
- `"requiresConfirmation": true`
- Warnings para operaciones peligrosas
- Auditoría completa

### 🟢 **Dev** (Verde)
- Sin confirmación extra
- `"requiresConfirmation": false`
- Warnings mostrados pero permitidos
- Auditoría habilitada igual

### 🟣 **Cert** (Púrpura)
- Similar a Prod
- `"requiresConfirmation": true`
- Para testing antes de producción

---

## ✅ EJEMPLOS

### Ejemplo 1: Agregar Servidor a Development

**Archivo:** `config/config.json`

Busca:
```json
{
  "name": "Development",
  "servers": [
    {
      "id": "dev-sql-01",
      ...
    }          ← Agregar COMA aquí
  ]
}
```

Agrega:
```json
,
{
  "id": "dev-sql-02",
  "name": "SQL-DEV-02",
  "environment": "Dev",
  "host": "my-dev-server.database.windows.net",
  "port": 1433,
  "databases": ["DevDB", "TestDB"],
  "requiresConfirmation": false,
  "timeout": 30,
  "favorite": false,
  "isConnected": false
}
```

---

### Ejemplo 2: Crear Nuevo Proyecto

Agrega en la sección `projects`:

```json
,
{
  "name": "QA Testing",
  "description": "Servidores de QA",
  "created": "2026-07-14T00:00:00Z",
  "favorite": false,
  "servers": [
    {
      "id": "qa-sql-01",
      "name": "SQL-QA-01",
      "environment": "Dev",
      "host": "qa-server.database.windows.net",
      "port": 1433,
      "databases": ["QA_DB"],
      "requiresConfirmation": false,
      "timeout": 30,
      "favorite": true,
      "isConnected": false
    }
  ]
}
```

---

## 🔍 CAMBIOS IMPORTANTES

### Database Connection Details
```json
"host": "prod-server.database.windows.net",  // ← FQDN required
"port": 1433,                                 // ← SQL Server port
```

### Seguridad
```json
"requiresConfirmation": true,    // En PROD: confirmación obligatoria
"timeout": 30,                   // Query timeout (5-300 segundos)
```

### UI
```json
"favorite": true,                // Aparece marcado con ⭐
"isConnected": false             // Status actual (auto-actualizado)
```

---

## 🧪 VALIDACIÓN

### Verificar JSON válido
```bash
python3 -m json.tool config/config.json
```

### Ver toda la configuración
```bash
cat config/config.json | python3 -m json.tool
```

### Contar servidores
```bash
python3 << 'EOF'
import json
with open('config/config.json') as f:
    config = json.load(f)
total = sum(len(p['servers']) for p in config['projects'])
print(f"Total servers: {total}")
EOF
```

---

## ⚠️ TIPS IMPORTANTES

### ✅ CORRECTO
```json
{
  "name": "Server1",
  "host": "server.database.windows.net"
}
```

### ❌ INCORRECTO (sin comas)
```json
{
  "name": "Server1"
  "host": "server.database.windows.net"
}
```

### ✅ CORRECTO (con puerto)
```json
"host": "server.database.windows.net",
"port": 1433,
```

### ⚠️ CUIDADO CON COMAS
```json
"servers": [
  { "id": "1", ... },    ← COMA aquí
  { "id": "2", ... }     ← SIN COMA aquí (último)
]
```

---

## 🚀 DESPUÉS DE CAMBIAR

1. Guarda el archivo (`Cmd+S`)
2. **Reinicia la app:**
   ```bash
   ./open_app.sh
   ```
3. Verás los nuevos servidores en el panel izquierdo

---

## 📱 EN LA APP

Después de configurar, verás:

```
SQLPlanLab
├── 📁 Production Systems
│   ├── 🔴 SQL-PROD-01
│   └── 🔴 SQL-PROD-02
├── 📁 Development
│   ├── 🟢 SQL-DEV-01
│   └── 🟢 SQL-DEV-02 (nuevo)
└── 📁 Certification
    └── 🟣 SQL-CERT-01
```

---

## 📞 SOPORTE

### El servidor no aparece
- [ ] ¿Guardaste el archivo?
- [ ] ¿Reiniciaste la app?
- [ ] ¿El JSON es válido? (revisar con python3 -m json.tool)

### Error de conexión
- [ ] Verifica que el `host` sea correcto
- [ ] Intenta ping: `ping server.database.windows.net`

### La app se cierra
- [ ] Error en JSON (coma faltante, etc)
- [ ] Usa `python3 -m json.tool config/config.json` para validar

---

**Last Updated**: 2026-07-14  
**Location**: `config/config.json`
**Servidores reales**: `config/config.sh` (local, no se versiona — ver `config/config.sh.example`)  
**Version**: 1.0
