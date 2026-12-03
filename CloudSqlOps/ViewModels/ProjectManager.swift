import Foundation
import Combine

/// ViewModel para gestionar proyectos
class ProjectManager: NSObject, ObservableObject {
    @Published var projects: [Project] = []
    @Published var selectedProject: Project?
    @Published var isLoading = false
    @Published var errorMessage: String?
    
    private let configPath = "~/.config/sqlplanlab/config.json"
    
    override init() {
        super.init()
        loadProjects()
    }
    
    func loadProjects() {
        isLoading = true
        DispatchQueue.global().async { [weak self] in
            do {
                // Intentar cargar la configuración
                let config = try self?.loadConfig()
                
                DispatchQueue.main.async {
                    if let config = config {
                        self?.projects = config.projects
                        self?.errorMessage = nil
                    } else {
                        self?.projects = []
                        self?.errorMessage = "No se pudo cargar la configuración"
                    }
                    self?.isLoading = false
                }
            } catch {
                // Si falla, intentar inicializar la configuración
                print("Config no encontrado, intentando inicializar...")
                self?.initializeConfiguration { [weak self] success in
                    if success {
                        // Reintentar cargar después de inicializar
                        self?.loadProjects()
                    } else {
                        DispatchQueue.main.async {
                            self?.errorMessage = "Error inicializando configuración. Por favor ejecuta: python3 python/init_config.py"
                            self?.isLoading = false
                        }
                    }
                }
            }
        }
    }
    
    private func initializeConfiguration(completion: @escaping (Bool) -> Void) {
        DispatchQueue.global().async {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            
            // Obtener el directorio de la app
            if let resourcePath = Bundle.main.resourcePath {
                let initConfigPath = resourcePath.replacingOccurrences(
                    of: "CloudSqlOps.app/Contents/Resources",
                    with: "python/init_config.py"
                )
                process.arguments = [initConfigPath]
            }
            
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            
            do {
                try process.run()
                process.waitUntilExit()
                completion(process.terminationStatus == 0)
            } catch {
                print("Error ejecutando init_config.py: \(error)")
                completion(false)
            }
        }
    }
    
    func saveProject(_ project: Project) {
        if let index = projects.firstIndex(where: { $0.id == project.id }) {
            projects[index] = project
        } else {
            projects.append(project)
        }
        saveToFile()
    }
    
    func deleteProject(_ project: Project) {
        projects.removeAll { $0.id == project.id }
        saveToFile()
    }
    
    private func loadConfig() throws -> Config? {
        let expandedPath = (configPath as NSString).expandingTildeInPath
        let data = try Data(contentsOf: URL(fileURLWithPath: expandedPath))
        return try JSONDecoder().decode(Config.self, from: data)
    }
    
    private func saveToFile() {
        let config = Config(version: "1.0", defaultProject: selectedProject?.name, projects: projects)
        do {
            let data = try JSONEncoder().encode(config)
            let expandedPath = (configPath as NSString).expandingTildeInPath
            try data.write(to: URL(fileURLWithPath: expandedPath))
        } catch {
            errorMessage = "Error guardando proyectos: \(error.localizedDescription)"
        }
    }
}

struct Config: Codable {
    let version: String
    let defaultProject: String?
    let projects: [Project]
}
