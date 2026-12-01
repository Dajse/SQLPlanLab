import Foundation

/// Modelo para representar un Proyecto
struct Project: Codable, Identifiable {
    var id = UUID()
    let name: String
    let description: String
    let created: String
    var servers: [Server] = []
    var isFavorite: Bool = false
    
    enum CodingKeys: String, CodingKey {
        case name, description, created, servers
        case isFavorite = "favorite"
    }
}

/// Modelo para representar un Servidor
struct Server: Codable, Identifiable {
    var id: String
    let name: String
    let environment: String
    let host: String
    var databases: [String] = []
    var requiresConfirmation: Bool = false
    var timeout: Int = 30
    var isFavorite: Bool = false
    var isConnected: Bool = false
    var subscriptionId: String = ""
    var resourceGroup: String = ""
    
    enum CodingKeys: String, CodingKey {
        case id, name, environment, host, databases, timeout
        case requiresConfirmation, isFavorite = "favorite"
        case subscriptionId, resourceGroup
    }
}

/// Modelo para representar una Base de Datos
struct Database: Codable, Identifiable {
    let id: String
    let name: String
    var isConnected: Bool = false
    var tables: [DBObject] = []
    var views: [DBObject] = []
    var storedProcedures: [DBObject] = []
    var functions: [DBObject] = []
}

/// Modelo para objetos de BD (Tablas, Vistas, SPs, Functions)
struct DBObject: Codable, Identifiable {
    let id: String
    let name: String
    let type: String // "TABLE", "VIEW", "STORED_PROC", "FUNCTION"
    var isExpanded: Bool = false
    var requiresPermission: Bool = false
    var isLarge: Bool = false
}
