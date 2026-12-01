#!/bin/bash
# SQLPlanLab - macOS App Launcher
# Ejecuta la aplicación en modo GUI nativo

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_PYTHON="$PROJECT_DIR/venv/bin/python"

# Intérprete por ruta explícita: no depende del PATH del shell
# (pyenv/conda/alias pueden hacer que `python` apunte a otro lado).
if [ ! -x "$VENV_PYTHON" ]; then
    echo "❌ No se encontró el intérprete del entorno virtual:"
    echo "   $VENV_PYTHON"
    echo "Ejecuta: ./setup.sh"
    exit 1
fi

if ! "$VENV_PYTHON" -c "import PyQt6" 2>/dev/null; then
    echo "❌ PyQt6 no está instalado en el venv."
    echo "Ejecuta: ./setup.sh"
    exit 1
fi

# Exportar variables de Python
export PYTHONUNBUFFERED=1
export QT_QPA_PLATFORM=cocoa

# OpenSSL para el driver ODBC de SQL Server: el driver carga libssl por
# nombre y en algunos contextos no la encuentra; se fuerza la ruta de brew.
if [ -d "/opt/homebrew/opt/openssl@3/lib" ]; then
    export DYLD_LIBRARY_PATH="/opt/homebrew/opt/openssl@3/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
elif [ -d "/usr/local/opt/openssl@3/lib" ]; then
    export DYLD_LIBRARY_PATH="/usr/local/opt/openssl@3/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
fi

# Ejecutar app
exec "$VENV_PYTHON" "$PROJECT_DIR/app.py"
