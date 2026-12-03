<img src="Docs/IMG/logo.png" alt="SQLPlanLab" width="320">

# SQLPlanLab — Gestor y analizador SQL para Azure SQL

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

© 2026 Dajse Cespedes Salas — Publicado bajo [GPLv3](LICENSE).

Herramienta de escritorio (PyQt6) para ejecutar queries contra Azure SQL con
controles de seguridad, planes de ejecución en tabla y gráfico, análisis de
rendimiento y exportación de resultados, paquetes completos y reportes HTML.

## ⚡ Características

- **Ejecución segura**: vista previa acotada, confirmación en Producción,
  modo protegido con autorización recordada, timeout y auditoría SQLite.
- **Planes de ejecución**: botón 📋 PLAN junto a Run (estimado sin ejecutar;
  real con estadísticas), vista de tabla + gráfico con costos y avisos.
- **Resultados**: grillas virtuales, pestañas Results/Messages/Log/Plan,
  búsqueda y reemplazo en el editor, paginado a disco para consultas grandes.
- **Exportación**: vista previa a CSV/JSON/XLSX, un archivo por conjunto,
  todo completo sin límite, paquete ZIP (query+resultados+plan+mensajes) y
  reporte HTML autocontenido.
- **Proyectos y servidores**: panel de proyectos con carpetas, búsqueda y
  papelera; administración de servidores (`config.sh`) desde el diálogo de
  conexión con validación y prueba.

## 🖥️ Vistazo

![Conexión y servidores](Docs/IMG/Inicio.png)

![Editor y resultados](Docs/IMG/principal.png)

![Plan de ejecución: tabla, gráfico y XML](Docs/IMG/Plan.png)

## 🚀 Inicio rápido

```bash
./setup.sh          # verifica prerrequisitos (./setup.sh --check solo valida)
cp config/config.sh.example config/config.sh  # solo primera vez; edítalo con tus servidores
./launch.sh         # ejecuta la app (o: source venv/bin/activate && python app.py)
```

> `config/config.sh` contiene tus servidores reales y **no se sube a git**
> (está en `.gitignore`). El repo solo lleva la plantilla
> `config/config.sh.example` con datos genéricos.

Requiere: macOS con Homebrew, Xcode CLT, Python 3.14, OpenSSL 3, ODBC
Driver 18 y Azure CLI (`az login`).

## ⌨️ Atajos principales

| Atajo | Acción |
|-------|--------|
| Ctrl+Return | Ejecutar (Run) |
| Cmd+F | Buscar en el editor (× cierra) |
| Enter / Shift+Enter | Siguiente / anterior coincidencia |

## 📚 Documentación

Toda la documentación vive en [Docs/](Docs/):

| Documento | Contenido |
|-----------|-----------|
| [README_PYQT6.md](Docs/README_PYQT6.md) | Manual completo (fases, checklist, desarrollo, troubleshooting) |
| [QUICK_START.md](Docs/QUICK_START.md) | Arranque rápido |
| [SETUP.md](Docs/SETUP.md) | Instalación |
| [CONFIG_SERVERS.md](Docs/CONFIG_SERVERS.md) | Servidores y `config.sh` |
| [DEVELOPMENT.md](Docs/DEVELOPMENT.md) | Desarrollo |
| [PROJECT_STRUCTURE.md](Docs/PROJECT_STRUCTURE.md) | Estructura del proyecto |

## 📁 Estructura

```
app.py                  # Aplicación PyQt6
python/                 # Backend (ejecución, planes, exportación, config)
config/config.sh.example  # Plantilla de servidores (ENV|ALIAS|HOST|DB|SUB|RG); el config.sh real es local y no se versiona
launch.sh / run.sh      # Lanzadores (usan ./venv por ruta explícita)
setup.sh                # Prerrequisitos + entorno (./setup.sh --check)
venv/                   # Entorno Python del proyecto (no versionado)
captures/               # Capturas a disco (no versionado)
Docs/                   # Documentación
```

Datos de usuario en `~/.config/sqlplanlab/` (config, auditoría, caché, proyectos) —
no se versionan y se conservan al actualizar.
