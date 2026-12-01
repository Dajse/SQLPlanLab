#!/bin/bash

# SQLPlanLab - Run Application Script
# Ejecuta la aplicación PyQt6

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$PROJECT_DIR/venv"
VENV_PYTHON="$VENV_DIR/bin/python"

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${BLUE}🚀 SQLPlanLab - Starting Application${NC}"
echo ""

# Check if venv exists
if [ ! -x "$VENV_PYTHON" ]; then
    echo -e "${RED}❌ Virtual environment not found!${NC}"
    echo "Run: ./setup.sh"
    exit 1
fi

# Check if PyQt6 is installed (intérprete por ruta explícita,
# sin depender del PATH del shell)
"$VENV_PYTHON" -c "import PyQt6" 2>/dev/null
if [ $? -ne 0 ]; then
    echo -e "${RED}❌ PyQt6 not found!${NC}"
    echo "Installing PyQt6..."
    "$VENV_PYTHON" -m pip install -r "$PROJECT_DIR/python/requirements.txt"
fi

# OpenSSL para el driver ODBC (ver launch.sh): se hereda al worker SQL.
if [ -d "/opt/homebrew/opt/openssl@3/lib" ]; then
    export DYLD_LIBRARY_PATH="/opt/homebrew/opt/openssl@3/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
elif [ -d "/usr/local/opt/openssl@3/lib" ]; then
    export DYLD_LIBRARY_PATH="/usr/local/opt/openssl@3/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
fi

# Run the application
echo -e "${GREEN}✓ Starting SQLPlanLab...${NC}"
echo ""

exec "$VENV_PYTHON" "$PROJECT_DIR/app.py"
