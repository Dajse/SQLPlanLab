#!/bin/bash
#
# SQLPlanLab Mac - Setup & Prerequisites
# Valida todos los prerrequisitos e instala los faltantes solo con confirmación.
#
# Uso:
#   ./setup.sh           Interactivo (pregunta antes de instalar)
#   ./setup.sh --check   Solo valida, no instala ni modifica nada
#   ./setup.sh --yes     Instala faltantes sin preguntar
#

CHECK_ONLY=0
AUTO_YES=0
for arg in "$@"; do
    case "$arg" in
        --check) CHECK_ONLY=1 ;;
        --yes) AUTO_YES=1 ;;
        -h|--help)
            echo "Uso: ./setup.sh [--check] [--yes]"
            echo "  --check   Solo valida prerrequisitos, sin cambios"
            echo "  --yes     Instala faltantes sin pedir confirmación"
            exit 0
            ;;
        *) echo "⚠️  Opción desconocida: $arg (usa --help)"; exit 1 ;;
    esac
done

# --- Colores (tolerantes a terminales sin color) ---
if [ -t 1 ]; then
    GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
else
    GREEN=''; RED=''; YELLOW=''; BLUE=''; NC=''
fi
ok()   { echo -e "  ${GREEN}✓${NC} $1"; }
fail() { echo -e "  ${RED}✗${NC} $1"; }
warn() { echo -e "  ${YELLOW}!${NC} $1"; }
step() { echo -e "${BLUE}==>${NC} $1"; }

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
PYTHON_DIR="$SCRIPT_DIR/python"
VENV_DIR="$SCRIPT_DIR/venv"
REQ_FILE="$SCRIPT_DIR/python/requirements.txt"

# Prefijo Homebrew según arquitectura (permite override con HOMEBREW_PREFIX)
if [ -n "${HOMEBREW_PREFIX:-}" ]; then
    BREW_PREFIX="$HOMEBREW_PREFIX"
elif [ "$(uname -m)" = "arm64" ]; then
    BREW_PREFIX="/opt/homebrew"
else
    BREW_PREFIX="/usr/local"
fi

MISSING=()   # etiquetas legibles de lo que falta
ACTIONS=()    # comandos propuestos (solo informativo)

missing() { MISSING+=("$1"); ACTIONS+=("$2"); }

echo ""
echo "🔍 SQLPlanLab - Verificación de prerrequisitos"
echo "================================================="
echo ""

# ---------------------------------------------------------------- 1. macOS
step "1. Sistema operativo"
if [ "$(uname)" = "Darwin" ]; then
    ok "macOS $(sw_vers -productVersion 2>/dev/null || echo '?') ($(uname -m))"
else
    fail "No es macOS ($(uname)). Este setup es para Mac."
    missing "Sistema macOS" "usar una Mac con Apple Silicon o Intel"
fi
echo ""

# --------------------------------------------------------------- 2. Homebrew
step "2. Homebrew"
if command -v brew &> /dev/null; then
    ok "brew $(brew --version 2>/dev/null | head -n 1)"
    BREW_PREFIX="$(brew --prefix)"
else
    fail "Homebrew no encontrado"
    missing "Homebrew" '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
fi
echo ""

# ------------------------------------------------- 3. Xcode Command Line Tools
step "3. Xcode Command Line Tools"
if xcode-select -p &> /dev/null; then
    ok "Xcode CLT ($(xcode-select -p))"
else
    fail "Xcode Command Line Tools no instaladas"
    missing "Xcode CLT" "xcode-select --install"
fi
echo ""

# ------------------------------------------------------------------ 4. Python
step "4. Python 3"
if command -v python3 &> /dev/null; then
    PY_VER="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
    PY_MAJOR="$(python3 -c 'import sys; print(sys.version_info[0])')"
    PY_MINOR="$(python3 -c 'import sys; print(sys.version_info[1])')"
    if [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -ge 9 ]; then
        ok "python3 $PY_VER"
        if [ "$PY_MINOR" -lt 14 ]; then
            warn "Recomendado Python 3.14 (el venv del proyecto usa 3.14)"
        fi
    else
        fail "python3 $PY_VER (se requiere 3.9+)"
        missing "Python 3.9+" "brew install python@3.14"
    fi
    if ! python3 -m venv --help &> /dev/null; then
        fail "módulo venv no disponible"
        missing "módulo venv" "brew install python@3.14"
    fi
else
    fail "python3 no encontrado"
    missing "Python 3" "brew install python@3.14"
fi
echo ""

# ----------------------------------------------------------------- 5. OpenSSL
step "5. OpenSSL (requerido por el driver ODBC de SQL Server)"
if [ -d "$BREW_PREFIX/opt/openssl@3" ] || [ -d "$BREW_PREFIX/opt/openssl" ]; then
    ok "OpenSSL 3 ($BREW_PREFIX/opt/openssl@3)"
else
    fail "OpenSSL 3 no encontrado en $BREW_PREFIX/opt"
    missing "OpenSSL 3" "brew install openssl@3"
fi
echo ""

# ------------------------------------------------- 6. ODBC Driver + unixODBC
step "6. ODBC Driver 18 for SQL Server"
if command -v odbcinst &> /dev/null && odbcinst -q -d 2>/dev/null | grep -q "ODBC Driver 18 for SQL Server"; then
    ok "ODBC Driver 18 registrado en odbcinst"
else
    fail "ODBC Driver 18 no encontrado"
    missing "msodbcsql18" "brew tap microsoft/mssql-release https://github.com/Microsoft/homebrew-mssql-release && HOMEBREW_NO_ENV_FILTERING=1 ACCEPT_EULA=Y brew install msodbcsql18"
fi
if command -v odbcinst &> /dev/null; then
    ok "unixODBC (odbcinst disponible)"
else
    fail "unixODBC (odbcinst) no encontrado"
    missing "unixODBC" "brew install unixodbc"
fi
echo ""

# --------------------------------- 6b. Carga real de libssl como el worker SQL
step "6b. Carga de OpenSSL por el driver (igual que el worker SQL)"
SSL_LOAD_OK=1
if [ -x "$VENV_DIR/bin/python" ]; then
    SSL_TEST_OUT=$(PYTHONPATH="$PYTHON_DIR" "$VENV_DIR/bin/python" -c 'import ctypes, pyodbc; ctypes.CDLL("libssl.3.dylib"); import sql_executor; ctypes.CDLL("libssl.3.dylib"); assert pyodbc.drivers(), "sin drivers"' 2>&1)
    if [ $? -eq 0 ]; then
        ok "el worker SQL puede cargar OpenSSL y ver los drivers"
    else
        fail "el worker SQL NO puede cargar libssl.3 (mismo error que en la app)"
        echo "$SSL_TEST_OUT" | tail -n 3 | sed 's/^/    /'
        warn "launch.sh/run.sh ya fuerzan la ruta de brew; si persiste, revisa variables DYLD_* en tu shell"
        SSL_LOAD_OK=0
    fi
else
    warn "sin venv: se validará tras crearlo"
fi
echo ""

# --------------------------------------------------------------- 7. sqlcmd
step "7. Herramientas SQL (sqlcmd, opcional)"
if command -v sqlcmd &> /dev/null; then
    ok "sqlcmd disponible"
else
    warn "sqlcmd no encontrado (opcional, útil para diagnóstico)"
    missing "mssql-tools18 (opcional)" "HOMEBREW_NO_ENV_FILTERING=1 ACCEPT_EULA=Y brew install mssql-tools18"
fi
echo ""

# ---------------------------------------------------------------- 8. Azure CLI
step "8. Azure CLI (autenticación)"
if command -v az &> /dev/null; then
    ok "az CLI ($(az version --output tsv --query '\"azure-cli\"' 2>/dev/null || echo instalada))"
    if az account show &> /dev/null; then
        ok "sesión activa: $(az account show --query name -o tsv 2>/dev/null)"
    else
        warn "sin sesión: ejecuta 'az login' antes de conectar"
    fi
else
    fail "Azure CLI no encontrada"
    missing "Azure CLI" "brew install azure-cli (+ luego 'az login')"
fi
echo ""

# ------------------------------------------------- 9. Entorno virtual Python
step "9. Entorno virtual del proyecto (./venv)"
if [ -x "$VENV_DIR/bin/python" ]; then
    ok "venv existente ($("$VENV_DIR/bin/python" --version 2>&1))"
else
    warn "venv no existe, se creará"
    missing "venv del proyecto" "python3 -m venv venv"
fi
echo ""

# ------------------------------------------------------- Resumen y confirmación
echo "================================================="
if [ "${#MISSING[@]}" -eq 0 ]; then
    echo -e "${GREEN}Todo en orden.${NC}"
else
    echo "Faltantes (${#MISSING[@]}):"
    for i in "${!MISSING[@]}"; do
        echo "  $((i+1)). ${MISSING[$i]}"
        echo "     → ${ACTIONS[$i]}"
    done
    echo ""
fi

if [ "$CHECK_ONLY" -eq 1 ]; then
    echo "(modo --check: sin cambios)"
    [ "${#MISSING[@]}" -eq 0 ] && [ "${SSL_LOAD_OK:-1}" -eq 1 ]
    exit $?
else
    echo -e "${GREEN}Todo en orden o confirmado. Continuando con la instalación...${NC}"
fi

if [ "${#MISSING[@]}" -gt 0 ] && [ "$AUTO_YES" -ne 1 ]; then
    echo ""
    read -r -p "¿Instalar los faltantes ahora? [S/n] " answer
    case "$answer" in
        ""|[Ss]*|*[Ss][Ii]*) ;;
        *) echo "Cancelado. Instala manualmente con los comandos de arriba."; exit 1 ;;
    esac
fi

# ------------------------------------------------------- Fase de instalación
install_brew_pkg() {
    # $1 = etiqueta, $2... = comando brew
    local label="$1"; shift
    if command -v brew &> /dev/null; then
        step "Instalando $label..."
        if "$@"; then ok "$label instalado"; else fail "falló: $*"; return 1; fi
    else
        fail "brew no disponible: instala Homebrew primero"
        return 1
    fi
}

FAILED=0
needs() { local want="$1"; local i; for i in "${!MISSING[@]}"; do [ "${MISSING[$i]}" = "$want" ] && return 0; done; return 1; }

if needs "Xcode CLT"; then
    step "Instalando Xcode Command Line Tools (abre el instalador de Apple)..."
    xcode-select --install || true
    echo "Completa el instalador y vuelve a correr ./setup.sh"
fi

if needs "Homebrew"; then
    step "Instalando Homebrew (puede pedir tu contraseña)..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" || FAILED=1
fi

if needs "Python 3" || needs "Python 3.9+" || needs "módulo venv"; then
    install_brew_pkg "Python 3.14" brew install python@3.14 || FAILED=1
fi

if needs "OpenSSL 3"; then
    install_brew_pkg "OpenSSL 3" brew install openssl@3 || FAILED=1
fi

if needs "msodbcsql18"; then
    if ! brew tap | grep -q "microsoft/mssql-release"; then
        brew tap microsoft/mssql-release https://github.com/Microsoft/homebrew-mssql-release || FAILED=1
    fi
    step "Instalando msodbcsql18 (acepta el EULA de Microsoft)..."
    HOMEBREW_NO_ENV_FILTERING=1 ACCEPT_EULA=Y brew install msodbcsql18 || FAILED=1
fi

if needs "unixODBC"; then
    install_brew_pkg "unixODBC" brew install unixodbc || FAILED=1
fi

if needs "mssql-tools18 (opcional)"; then
    step "Instalando mssql-tools18 (acepta el EULA de Microsoft)..."
    HOMEBREW_NO_ENV_FILTERING=1 ACCEPT_EULA=Y brew install mssql-tools18 || FAILED=1
fi

if needs "Azure CLI"; then
    install_brew_pkg "Azure CLI" brew install azure-cli || FAILED=1
fi

# ------------------------------------------------- 10. Dependencias Python
step "10. Dependencias Python en ./venv"
if [ ! -x "$VENV_DIR/bin/python" ]; then
    python3 -m venv "$VENV_DIR" && ok "venv creado" || { fail "no se pudo crear el venv"; FAILED=1; }
fi
if [ -f "$REQ_FILE" ] && [ -x "$VENV_DIR/bin/python" ]; then
    "$VENV_DIR/bin/python" -m pip install --upgrade pip -q || warn "no se pudo actualizar pip"
    if "$VENV_DIR/bin/python" -m pip install -r "$REQ_FILE"; then
        ok "dependencias instaladas"
    else
        fail "falló pip install -r python/requirements.txt"; FAILED=1
    fi
else
    fail "no se encontró $REQ_FILE"
    FAILED=1
fi
echo ""

# ------------------------------------------------------- 11. Directorios
step "11. Directorios de usuario"
mkdir -p ~/.config/sqlplanlab/cache ~/.config/sqlplanlab/backups && ok "~/.config/sqlplanlab/{cache,backups}"
echo ""

# --------------------------------------- 11b. Config local de servidores
step "11b. Config local de servidores (no versionada)"
if [ -f "$SCRIPT_DIR/config/config.sh" ]; then
    ok "config/config.sh existe (local, no se sube a git)"
elif [ -f "$SCRIPT_DIR/config/config.sh.example" ]; then
    cp "$SCRIPT_DIR/config/config.sh.example" "$SCRIPT_DIR/config/config.sh" \
        && ok "config.sh creado desde config.sh.example (edítalo con tus servidores)" \
        || { fail "no se pudo crear config/config.sh"; FAILED=1; }
else
    fail "falta config/config.sh.example (plantilla)"
    FAILED=1
fi
echo ""

# ------------------------------------------------------- 12. Verificación
step "12. Verificación final"
VERIFY_FAILED=0
"$VENV_DIR/bin/python" -c "import PyQt6" 2>/dev/null && ok "PyQt6" || { fail "PyQt6"; VERIFY_FAILED=1; }
"$VENV_DIR/bin/python" -c "import pyodbc; print('drivers:', pyodbc.drivers())" 2>/dev/null \
    || { fail "pyodbc o drivers ODBC"; VERIFY_FAILED=1; }
"$VENV_DIR/bin/python" -c "import sqlparse, yaml, cryptography, requests" 2>/dev/null \
    && ok "sqlparse/PyYAML/cryptography/requests" || { fail "librerías Python"; VERIFY_FAILED=1; }
echo ""

if [ "$FAILED" -ne 0 ] || [ "$VERIFY_FAILED" -ne 0 ]; then
    echo -e "${RED}Setup incompleto. Revisa los errores de arriba y vuelve a correr ./setup.sh${NC}"
    exit 1
fi

echo -e "${GREEN}Setup completo 🎉${NC}"
echo ""
echo "Ejecuta la app con:  ./launch.sh   (o: source venv/bin/activate && python app.py)"
