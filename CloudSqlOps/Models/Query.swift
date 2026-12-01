import Foundation

/// Modelo para representar una Query
struct Query: Codable, Identifiable {
    var id = UUID()
    let name: String
    var content: String
    let created: String
    var lastModified: String
    var isFavorite: Bool = false
    var isModified: Bool = false
    var lastExecution: QueryExecution?
    var tags: [String] = []
    
    enum CodingKeys: String, CodingKey {
        case name, content, created, lastModified, tags
        case isFavorite = "favorite"
        case isModified
    }
}

/// Modelo para representar la ejecución de una query
struct QueryExecution: Codable {
    let timestamp: String
    let duration: Int // milisegundos
    let rowsAffected: Int
    let status: String // "SUCCESS", "ERROR", "TIMEOUT"
    var errorMessage: String?
    var server: String?
    var database: String?
}

/// Modelo para resultados de query
struct QueryResult: Codable {
    let columns: [String]
    let rows: [[String: AnyCodable]]
    let rowCount: Int
    let duration: Int
    let status: String
    
    var isEmpty: Bool {
        rows.isEmpty
    }
}

/// Wrapper para valores que pueden ser de cualquier tipo
enum AnyCodable: Codable {
    case null
    case bool(Bool)
    case int(Int)
    case double(Double)
    case string(String)
    case array([AnyCodable])
    case object([String: AnyCodable])
    
    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        
        if container.decodeNil() {
            self = .null
        } else if let bool = try? container.decode(Bool.self) {
            self = .bool(bool)
        } else if let int = try? container.decode(Int.self) {
            self = .int(int)
        } else if let double = try? container.decode(Double.self) {
            self = .double(double)
        } else if let string = try? container.decode(String.self) {
            self = .string(string)
        } else if let array = try? container.decode([AnyCodable].self) {
            self = .array(array)
        } else if let object = try? container.decode([String: AnyCodable].self) {
            self = .object(object)
        } else {
            throw DecodingError.dataCorruptedError(in: container, debugDescription: "Cannot decode AnyCodable")
        }
    }
    
    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        
        switch self {
        case .null:
            try container.encodeNil()
        case .bool(let value):
            try container.encode(value)
        case .int(let value):
            try container.encode(value)
        case .double(let value):
            try container.encode(value)
        case .string(let value):
            try container.encode(value)
        case .array(let value):
            try container.encode(value)
        case .object(let value):
            try container.encode(value)
        }
    }
}
