# Development Guide

## Project Structure Overview

```
CloudSqlOps/
├── App/
│   └── CloudSqlOpsApp.swift           # @main app entry, TabView setup
├── Views/
│   └── MainViews.swift                # All 7 screen views
├── ViewModels/
│   ├── ConnectionManager.swift        # Azure SQL connection + Python bridge
│   ├── ProjectManager.swift           # Projects CRUD
│   └── QueryManager.swift             # Query execution & history
├── Models/
│   ├── Project.swift                  # Project, Server, Database models
│   ├── Query.swift                    # Query, QueryExecution, QueryResult
│   └── AuditLog.swift                 # AuditLogEntry, Statistics
└── Utilities/
    └── (future utilities & extensions)

python/
├── main.py                            # CLI entry point
├── azure_sql_connector.py             # ConnectionPool, SQL execution
├── query_validator.py                 # SQL validation, danger detection
├── cache_manager.py                   # Result caching with TTL
├── audit_logger.py                    # SQLite audit logging
├── config_manager.py                  # JSON configuration
├── error_handler.py                   # Centralized error handling
└── requirements.txt
```

## Code Patterns

### Swift: MVVM with @StateObject

```swift
@main
struct CloudSqlOpsApp: App {
    @StateObject private var connectionManager = ConnectionManager()
    @StateObject private var projectManager = ProjectManager()
    
    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(connectionManager)
                .environmentObject(projectManager)
        }
    }
}
```

### Swift: ViewModel with Published Properties

```swift
class ConnectionManager: NSObject, ObservableObject {
    @Published var isConnected = false
    @Published var currentServer: Server?
    
    func connect(server: Server) {
        DispatchQueue.global().async { [weak self] in
            // Background work
            DispatchQueue.main.async {
                self?.isConnected = true
            }
        }
    }
}
```

### Swift: Python Bridge

```swift
func executePythonScript(_ function: String, args: [String]) throws -> String {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    process.arguments = [pythonModule, function] + args
    
    let pipe = Pipe()
    process.standardOutput = pipe
    try process.run()
    process.waitUntilExit()
    
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    return String(data: data, encoding: .utf8) ?? ""
}
```

### Python: Module Interface

```python
def validate_syntax(sql: str) -> Dict[str, Any]:
    """Interfaz para Swift"""
    return QueryValidator.validate_syntax(sql)

if __name__ == "__main__":
    # Test
    result = validate_syntax("SELECT * FROM users")
    print(json.dumps(result))
```

## Development Workflow

### 1. Add a New View

```swift
// 1. Create file: Views/MyNewView.swift
struct MyNewView: View {
    @EnvironmentObject var manager: MyManager
    
    var body: some View {
        VStack {
            Text("Content here")
        }
    }
}

// 2. Add to TabView in CloudSqlOpsApp.swift
.tabItem {
    Label("My View", systemImage: "icon")
}
.tag(3)
```

### 2. Add a New ViewModel

```swift
// 1. Create file: ViewModels/MyManager.swift
class MyManager: NSObject, ObservableObject {
    @Published var data: [String] = []
    
    func loadData() {
        // Implementation
    }
}

// 2. Initialize in CloudSqlOpsApp
@StateObject private var myManager = MyManager()

// 3. Pass as environment object
.environmentObject(myManager)
```

### 3. Add a New Python Module

```python
# 1. Create file: python/my_module.py
class MyClass:
    def method(self):
        pass

def interface_function(arg):
    """Interfaz para Swift"""
    return MyClass().method()

# 2. Add to python/main.py
elif command == "my_command":
    result = interface_function(args[0])
    print(json.dumps(result))

# 3. Call from Swift
try pythonBridge?.executePythonScript("my_command", args: [arg])
```

## Testing Strategy

### Unit Tests (Python)

```python
import pytest
from query_validator import QueryValidator

def test_validate_syntax():
    result = QueryValidator.validate_syntax("SELECT * FROM users")
    assert result["valid"] == True
    assert result["type"] == "SELECT"
```

### Integration Tests (Swift)

```swift
@MainActor
func testConnectionFlow() async throws {
    let manager = ConnectionManager()
    manager.connect(server: testServer)
    
    try await Task.sleep(for: .seconds(1))
    XCTAssertTrue(manager.isConnected)
}
```

## Performance Optimization

### Connection Pooling
- Pool size: 5-10 connections
- Reuse eliminates 200-500ms connection overhead per query

### Result Caching
- Default TTL: 5 minutes
- Store in memory + disk
- Automatic expiration cleanup

### Async Operations
- All I/O in background threads
- UI updates on main thread
- Use @Published for reactive updates

### Lazy Loading
- Metadata loaded on-demand (not at startup)
- Database list only when server selected
- Query templates lazy-loaded

## Debugging

### Enable Python Logging

```bash
# In main.py
import logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)
```

### Print Python Output

```swift
let output = try pythonBridge?.executePythonScript("command", args: [])
print("Python output: \(output)")
```

### Xcode Breakpoints

1. Set breakpoint in Swift code (Cmd+\)
2. Run app (Cmd+R)
3. Step through execution

### Check SQLite Audit Log

```bash
sqlite3 ~/.config/sqlplanlab/audit.db
SELECT * FROM audit_log LIMIT 10;
```

## Code Style Guidelines

### Swift
- Use SwiftUI (not UIKit)
- Use @StateObject for instance managers
- Use @Published for reactive properties
- Use enum for error types
- Prefer struct over class (except ObservableObject)

### Python
- Use type hints (PEP 484)
- Docstrings for all functions
- Logging instead of print()
- Handle exceptions explicitly
- Interface functions at module level

## Common Tasks

### Add a New Configuration Option

1. Update `Config` struct in ProjectManager.swift
2. Add field to `config.json`
3. Add UI toggle in SettingsView
4. Update ConfigManager to save/load

### Add a New Error Type

1. Add to `ErrorHandler.ERROR_MAP`
2. Add suggestion to `SUGGESTIONS`
3. Create exception in error_handler.py
4. Update error_handler.swift to decode

### Add a New Query Template

1. Edit `config/config.json`
2. Add to `query_templates` array
3. Load in ProjectManager
4. Display in TemplateListView

## Build & Deployment

### Local Build
```bash
xcodebuild -scheme SQLPlanLab -configuration Debug build
```

### Release Build
```bash
xcodebuild -scheme SQLPlanLab -configuration Release build \
  -derivedDataPath build
```

### Code Signing
```bash
# Automatic with Apple ID
# Or manual with certificate
```

### Notarization (for distribution)
```bash
xcrun altool --notarize-app --file SQLPlanLab.app \
  --bundle-id com.pacifico.cloudsqlops \
  --username apple@pacifico.pe
```

## Resources

- [SwiftUI Documentation](https://developer.apple.com/documentation/swiftui/)
- [Python pyodbc](https://github.com/mkleehammer/pyodbc)
- [Azure SQL Connection Strings](https://docs.microsoft.com/sql/connect/python)
- [Xcode Build System](https://developer.apple.com/documentation/xcode/building-from-the-command-line-with-xcodebuild)

---

Happy coding! 🚀
