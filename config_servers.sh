#!/bin/bash
# SQLPlanLab - Server Configuration Tool
# Herramienta interactiva para gestionar servidores

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_FILE="$PROJECT_DIR/config/config.json"

# Colors
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${BLUE}🔧 SQLPlanLab - Server Configuration Tool${NC}\n"

# Check if config file exists
if [ ! -f "$CONFIG_FILE" ]; then
    echo -e "${RED}❌ Config file not found: $CONFIG_FILE${NC}"
    exit 1
fi

# Menu
show_menu() {
    echo -e "${YELLOW}What do you want to do?${NC}"
    echo "1) List all servers"
    echo "2) Add new server"
    echo "3) Edit server"
    echo "4) Delete server"
    echo "5) View config.json"
    echo "6) Exit"
    echo ""
    read -p "Select option (1-6): " option
}

list_servers() {
    echo -e "\n${BLUE}📊 Servers by Project:${NC}\n"
    
    python3 << 'PYTHON_END'
import json

with open('config/config.json', 'r') as f:
    config = json.load(f)

for project in config['projects']:
    env_icon = "🔴" if "Prod" in project['name'] else "🟢"
    print(f"{env_icon} {project['name']}")
    for server in project['servers']:
        env_icon = "🔴" if server['environment'] == "Prod" else "🟢"
        fav = "⭐" if server['favorite'] else "  "
        print(f"   {fav} {env_icon} {server['name']} ({server['host']})")
    print()
PYTHON_END
}

add_server() {
    echo -e "\n${BLUE}➕ Add New Server${NC}\n"
    
    # List projects
    python3 << 'PYTHON_END'
import json

with open('config/config.json', 'r') as f:
    config = json.load(f)

print("Available projects:")
for i, project in enumerate(config['projects'], 1):
    print(f"{i}) {project['name']}")
PYTHON_END
    
    read -p "Select project number: " project_num
    
    read -p "Server ID (e.g., prod-sql-03): " server_id
    read -p "Server name (e.g., SQL-PROD-03): " server_name
    read -p "Environment (Prod/Dev/Cert): " environment
    read -p "Host (e.g., server.database.windows.net): " host
    read -p "Port (default 1433): " port
    read -p "Databases (comma-separated, e.g., DB1,DB2): " databases
    read -p "Require confirmation? (true/false): " require_conf
    read -p "Mark as favorite? (true/false): " favorite
    
    port=${port:-1433}
    
    # Python script to add server
    python3 << PYTHON_END
import json
import sys

config_file = 'config/config.json'
project_idx = int($project_num) - 1
db_list = [db.strip() for db in "$databases".split(',')]

with open(config_file, 'r') as f:
    config = json.load(f)

new_server = {
    "id": "$server_id",
    "name": "$server_name",
    "environment": "$environment",
    "host": "$host",
    "port": $port,
    "databases": db_list,
    "requiresConfirmation": $require_conf.lower() == 'true',
    "timeout": 30,
    "favorite": $favorite.lower() == 'true',
    "isConnected": False
}

config['projects'][project_idx]['servers'].append(new_server)

with open(config_file, 'w') as f:
    json.dump(config, f, indent=2)

print("✅ Server added successfully!")
PYTHON_END
}

view_config() {
    echo -e "\n${BLUE}📄 Config File Content:${NC}\n"
    cat "$CONFIG_FILE" | python3 -m json.tool | head -100
}

list_servers
show_menu

case $option in
    1) list_servers ;;
    2) add_server ;;
    3) echo "Edit functionality coming soon"; exit 0 ;;
    4) echo "Delete functionality coming soon"; exit 0 ;;
    5) view_config ;;
    6) echo "Goodbye!"; exit 0 ;;
    *) echo "Invalid option"; exit 1 ;;
esac

echo -e "\n${GREEN}✅ Done!${NC}"
