#!/bin/bash
# SQLPlanLab - macOS Native Terminal Launcher
# Abre la app en una ventana de Terminal nativa

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Script to run in Terminal
SCRIPT='
cd '"$PROJECT_DIR"'
source venv/bin/activate
python app.py
exit
'

# Crear temp script
TEMP_SCRIPT="/tmp/cloudsqlops_launcher_$$.sh"
echo "$SCRIPT" > "$TEMP_SCRIPT"
chmod +x "$TEMP_SCRIPT"

# Abrir en Terminal nativa de macOS
open -a Terminal "$TEMP_SCRIPT"

# Cleanup después de 2 segundos
sleep 2 && rm -f "$TEMP_SCRIPT"
