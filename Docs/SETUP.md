# Getting Started Guide

## Prerequisites

- macOS 12.0 or later
- Xcode 14.0 or later
- Python 3.9 or later
- Azure SQL Server access
- ODBC Driver 17 for SQL Server

## Installation Steps

### 1. Install System Dependencies

```bash
# Install ODBC Driver for SQL Server (required for pyodbc)
brew tap microsoft/mssql-release https://github.com/Microsoft/homebrew-mssql-release
brew install mssql-tools

# Verify installation
which sqlcmd
```

### 2. Setup Python Environment

```bash
cd ~/Tools/SQLPlanLab

# Create virtual environment
python3 -m venv venv

# Activate it
source venv/bin/activate

# Install dependencies
pip install -r python/requirements.txt

# Verify installation
python -c "import pyodbc; print('pyodbc installed successfully')"
```

### 3. Configure Azure SQL Credentials

Edit `config/config.json` and update server connections with your Azure SQL credentials:

```json
{
  "projects": [
    {
      "name": "My Project",
      "servers": [
        {
          "name": "my-server",
          "environment": "Prod",
          "host": "myserver.database.windows.net",
          "databases": ["MyDatabase"],
          "requiresConfirmation": true
        }
      ]
    }
  ]
}
```

### 4. Build & Run in Xcode

```bash
# Open project
open CloudSqlOps/CloudSqlOps.xcodeproj

# Build & Run
Cmd + R

# Or build via command line
xcodebuild -scheme SQLPlanLab -configuration Debug build
```

## Troubleshooting

### Python Module Not Found
```bash
# Ensure venv is activated
source venv/bin/activate

# Reinstall dependencies
pip install -r python/requirements.txt
```

### ODBC Connection Error
```bash
# Verify ODBC driver installation
odbcinst -j

# If missing, install via Homebrew
brew install mssql-tools
```

### Xcode Build Errors
```bash
# Clean build folder
Cmd + Shift + K

# Delete derived data
rm -rf ~/Library/Developer/Xcode/DerivedData

# Rebuild
Cmd + B
```

## Next Steps

1. **Configure Servers**: Edit `config/config.json` with your Azure SQL servers
2. **Test Connection**: Use F2 to test connectivity
3. **Create Queries**: Use F1 to create new queries
4. **View Results**: Execute queries and explore results in 3 modes
5. **Check Audit Log**: PANTALLA 005 to view execution history

## Keyboard Shortcuts Quick Reference

| Key | Action |
|-----|--------|
| Cmd+Enter | Execute Query |
| Cmd+E | Execute |
| Cmd+V | Validate Query |
| F1 | New Query |
| F2 | Test Connection |
| F3 | Format SQL |
| F5 | Clear Results |
| Cmd+S | Save Query |
| Cmd+, | Settings |

## Support

For issues or questions:
1. Check [README.md](../README.md) for overview
2. Review [CONFIG_SERVERS.md](CONFIG_SERVERS.md) for server configuration
3. Review [README_PYQT6.md](README_PYQT6.md) for the full manual

---

Happy querying! 🎉
