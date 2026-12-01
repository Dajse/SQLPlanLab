import Foundation

/// Modelo para registro de auditoría
struct AuditLogEntry: Codable, Identifiable {
    var id = UUID()
    let timestamp: String
    let user: String
    let server: String
    let database: String
    let query: String
    let status: String // "SUCCESS", "ERROR", "TIMEOUT"
    let duration: Double
    let affectedRows: Int
    var errorMessage: String?
    let environment: String // "Dev", "Cert", "Prod"
    
    enum CodingKeys: String, CodingKey {
        case timestamp, user, server, database, query, status, duration
        case affectedRows = "affected_rows"
        case errorMessage = "error_message"
        case environment
    }
}

/// Modelo para estadísticas
struct Statistics: Codable {
    let totalQueries: Int
    let successfulQueries: Int
    let failedQueries: Int
    let averageDuration: Double
    let totalRowsAffected: Int
    let lastExecutionTime: String
    
    var successRate: Double {
        guard totalQueries > 0 else { return 0 }
        return Double(successfulQueries) / Double(totalQueries) * 100
    }
}
