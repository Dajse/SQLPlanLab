import Foundation
import Combine

/// ViewModel para gestionar conexiones a servidores
class ConnectionManager: NSObject, ObservableObject {
    @Published var isConnected = false
    @Published var currentServer: Server?
    @Published var currentDatabase: String?
    @Published var statusMessage = "Desconectado"
    @Published var connectionStatus: ConnectionStatus = .disconnected
    @Published var errorMessage: String?
    @Published var detailedMessage: String?
    
    private var pythonBridge: PythonBridge?
    private var retryCount = 0
    private let maxRetries = 3
    
    override init() {
        super.init()
        pythonBridge = PythonBridge()
    }
    
    func connect(server: Server, database: String) {
        self.currentServer = server
        self.currentDatabase = database
        
        DispatchQueue.main.async {
            self.statusMessage = "Conectando a \(server.environment)|\(server.name)..."
            self.connectionStatus = .connecting
            self.detailedMessage = "Servidor: \(server.host) | BD: \(database)"
        }
        
        DispatchQueue.global().async { [weak self] in
            do {
                let result = try self?.pythonBridge?.connect(
                    server: server.host,
                    database: database,
                    timeout: server.timeout
                )
                
                DispatchQueue.main.async {
                    if result == true {
                        self?.isConnected = true
                        self?.connectionStatus = .connected
                        self?.statusMessage = "✓ Conectado: \(server.environment)|\(server.name)|\(server.host)|\(database)"
                        self?.detailedMessage = "Subscription: \(server.subscriptionId) | RG: \(server.resourceGroup)"
                        self?.errorMessage = nil
                        self?.retryCount = 0
                    } else {
                        self?.handleConnectionError(server: server, database: database)
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    self?.errorMessage = "Error de conexión: \(error.localizedDescription)"
                    self?.handleConnectionError(server: server, database: database)
                }
            }
        }
    }
    
    func disconnect() {
        pythonBridge?.disconnect()
        isConnected = false
        connectionStatus = .disconnected
        statusMessage = "Desconectado"
        detailedMessage = nil
        currentServer = nil
        currentDatabase = nil
    }
    
    func testConnection(server: Server) {
        statusMessage = "Probando conexión a \(server.name)..."
        connectionStatus = .connecting
        
        DispatchQueue.global().async { [weak self] in
            do {
                let result = try self?.pythonBridge?.testConnection(host: server.host)
                DispatchQueue.main.async {
                    if result == true {
                        self?.statusMessage = "✓ Conexión exitosa a \(server.name)"
                        self?.detailedMessage = "Servidor \(server.host) está disponible"
                        self?.connectionStatus = .connected
                    } else {
                        self?.statusMessage = "✗ Conexión fallida a \(server.name)"
                        self?.detailedMessage = "No se puede alcanzar el servidor \(server.host)"
                        self?.connectionStatus = .error
                    }
                }
            } catch {
                DispatchQueue.main.async {
                    self?.statusMessage = "✗ Error en prueba de conexión"
                    self?.detailedMessage = "Error: \(error.localizedDescription)"
                    self?.connectionStatus = .error
                }
            }
        }
    }
    
    private func handleConnectionError(server: Server? = nil, database: String? = nil) {
        if retryCount < maxRetries {
            retryCount += 1
            let delay = retryCount == 1 ? 2.0 : (retryCount == 2 ? 5.0 : 10.0)
            connectionStatus = .retrying
            statusMessage = "⚠ Reintentando conexión... (\(retryCount)/\(maxRetries))"
            detailedMessage = "Próximo intento en \(Int(delay)) segundos"
            
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                if let server = self?.currentServer ?? server, 
                   let database = self?.currentDatabase ?? database {
                    self?.connect(server: server, database: database)
                }
            }
        } else {
            isConnected = false
            connectionStatus = .error
            statusMessage = "✗ Conexión fallida"
            if let server = currentServer {
                detailedMessage = "No se pudo conectar a \(server.environment)|\(server.name) después de \(maxRetries) intentos"
            }
            errorMessage = "Error de conexión: Verifica el servidor, credenciales y conectividad de red"
            retryCount = 0
        }
    }
}

enum ConnectionStatus {
    case disconnected
    case connecting
    case connected
    case retrying
    case error
}

/// Bridge para comunicación con Python
class PythonBridge {
    private let pythonPath = "/usr/bin/python3"
    
    func connect(server: String, database: String, timeout: Int) throws -> Bool {
        let result = try executePythonScript("connect", args: [server, database, "\(timeout)"])
        return result.contains("success")
    }
    
    func disconnect() {
        try? executePythonScript("disconnect", args: [])
    }
    
    func testConnection(host: String) throws -> Bool {
        let result = try executePythonScript("test_connection", args: [host])
        return result.contains("success")
    }
    
    func executeQuery(sql: String, timeout: Int = 30) throws -> String {
        return try executePythonScript("execute_query", args: [sql, "\(timeout)"])
    }
    
    private func executePythonScript(_ function: String, args: [String]) throws -> String {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: pythonPath)
        
        let pythonModule = FileManager.default.fileExists(atPath: "/path/to/python/main.py") ?
            "/path/to/python/main.py" : "./python/main.py"
        
        process.arguments = [pythonModule, function] + args
        
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        
        try process.run()
        process.waitUntilExit()
        
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        return String(data: data, encoding: .utf8) ?? ""
    }
}
