import Foundation
import Combine

/// ViewModel para gestionar queries
class QueryManager: NSObject, ObservableObject {
    @Published var currentQuery: Query?
    @Published var queryHistory: [QueryExecution] = []
    @Published var isExecuting = false
    @Published var executionProgress: Double = 0
    @Published var errorMessage: String?
    
    private let connectionManager: ConnectionManager
    
    init(connectionManager: ConnectionManager) {
        self.connectionManager = connectionManager
    }
    
    func executeQuery(_ query: Query, server: Server) {
        guard connectionManager.isConnected else {
            errorMessage = "No hay conexión a base de datos"
            return
        }
        
        // Si es Producción, mostrar confirmación
        if server.environment == "Prod" && server.requiresConfirmation {
            // TODO: Mostrar diálogo de confirmación
            return
        }
        
        isExecuting = true
        executionProgress = 0
        
        DispatchQueue.global().async { [weak self] in
            do {
                let startTime = Date()
                let result = try self?.connectionManager.execute(query: query.content)
                let duration = Date().timeIntervalSince(startTime)
                
                DispatchQueue.main.async {
                    self?.isExecuting = false
                    self?.executionProgress = 1.0
                    
                    let execution = QueryExecution(
                        timestamp: ISO8601DateFormatter().string(from: Date()),
                        duration: Int(duration * 1000),
                        rowsAffected: 0, // TODO: obtener del resultado
                        status: "SUCCESS"
                    )
                    
                    self?.queryHistory.append(execution)
                    self?.currentQuery = query
                }
            } catch {
                DispatchQueue.main.async {
                    self?.isExecuting = false
                    self?.errorMessage = error.localizedDescription
                    
                    let execution = QueryExecution(
                        timestamp: ISO8601DateFormatter().string(from: Date()),
                        duration: 0,
                        rowsAffected: 0,
                        status: "ERROR",
                        errorMessage: error.localizedDescription
                    )
                    
                    self?.queryHistory.append(execution)
                }
            }
        }
    }
    
    func validateQuery(_ sql: String) -> Bool {
        // TODO: Llamar a query_validator.py
        return !sql.isEmpty
    }
}

extension ConnectionManager {
    func execute(query: String) throws -> QueryResult {
        // TODO: Implementar
        throw NSError(domain: "NotImplemented", code: 0)
    }
}
