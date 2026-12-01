import SwiftUI

struct ProjectListView: View {
    @EnvironmentObject var projectManager: ProjectManager
    @State private var searchText = ""
    
    var filteredProjects: [Project] {
        if searchText.isEmpty {
            return projectManager.projects
        }
        return projectManager.projects.filter { 
            $0.name.lowercased().contains(searchText.lowercased())
        }
    }
    
    var body: some View {
        VStack(spacing: 0) {
            // Search
            HStack {
                Image(systemName: "magnifyingglass")
                TextField("Buscar...", text: $searchText)
                    .textFieldStyle(.roundedBorder)
            }
            .padding()
            
            // Project List
            List {
                ForEach(filteredProjects) { project in
                    HStack {
                        Image(systemName: project.isFavorite ? "star.fill" : "star")
                            .foregroundColor(project.isFavorite ? .yellow : .gray)
                        
                        VStack(alignment: .leading) {
                            Text(project.name)
                                .font(.body)
                            Text(project.description)
                                .font(.caption)
                                .foregroundColor(.gray)
                        }
                        
                        Spacer()
                        
                        Text("\(project.servers.count) servidores")
                            .font(.caption)
                            .foregroundColor(.gray)
                    }
                    .contentShape(Rectangle())
                    .onTapGesture {
                        projectManager.selectedProject = project
                    }
                }
            }
            
            // Actions
            HStack {
                Button(action: {}) {
                    Label("Nuevo", systemImage: "plus")
                        .font(.caption)
                }
                .buttonStyle(.bordered)
                
                Spacer()
            }
            .padding()
        }
    }
}

struct ServerConnectionView: View {
    @EnvironmentObject var connectionManager: ConnectionManager
    @EnvironmentObject var projectManager: ProjectManager
    
    var body: some View {
        VStack(spacing: 0) {
            Text("SERVIDORES")
                .font(.caption)
                .fontWeight(.bold)
                .padding()
                .frame(maxWidth: .infinity, alignment: .leading)
            
            if let project = projectManager.selectedProject {
                List {
                    ForEach(project.servers) { server in
                        DisclosureGroup(
                            isExpanded: .constant(true),
                            content: {
                                ForEach(server.databases, id: \.self) { database in
                                    HStack {
                                        Image(systemName: "cylinder.split.1x2")
                                        Text(database)
                                        Spacer()
                                        Image(systemName: "checkmark.circle.fill")
                                            .foregroundColor(.green)
                                    }
                                    .padding(.vertical, 4)
                                }
                            },
                            label: {
                                HStack {
                                    Text(server.environment == "Prod" ? "🔴" : "🟢")
                                    Text(server.name)
                                    Spacer()
                                    Text(server.environment)
                                        .font(.caption)
                                        .foregroundColor(.gray)
                                }
                            }
                        )
                    }
                }
            } else {
                Text("Selecciona un proyecto")
                    .foregroundColor(.gray)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            }
        }
    }
}

struct QueryEditorView: View {
    @State private var queryText = ""
    @State private var selectedTab = 0
    
    var body: some View {
        VStack(spacing: 0) {
            // Tabs
            HStack {
                Text("📄 Query_UserAnalysis.sql")
                    .font(.caption)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(Color.blue)
                    .cornerRadius(4)
                
                Spacer()
                
                Button(action: {}) {
                    Image(systemName: "xmark")
                        .font(.caption)
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal)
            .padding(.vertical, 4)
            
            Divider()
            
            // Editor
            TextEditor(text: $queryText)
                .font(.system(.body, design: .monospaced))
                .padding()
            
            Divider()
            
            // Buttons
            HStack {
                Button(action: {}) {
                    Label("Ejecutar", systemImage: "play.fill")
                }
                .buttonStyle(.bordered)
                .keyboardShortcut("e", modifiers: .command)
                
                Button(action: {}) {
                    Label("Validar", systemImage: "checkmark.circle")
                }
                .buttonStyle(.bordered)
                
                Spacer()
            }
            .padding()
            
            // Results
            VStack(spacing: 0) {
                HStack {
                    Text("RESULTADOS")
                        .font(.caption)
                        .fontWeight(.bold)
                    
                    Button("📊 Tabla") { selectedTab = 0 }
                        .buttonStyle(.plain)
                    
                    Button("📝 Texto") { selectedTab = 1 }
                        .buttonStyle(.plain)
                    
                    Button("💬 Mensajes") { selectedTab = 2 }
                        .buttonStyle(.plain)
                    
                    Spacer()
                }
                .padding()
                
                if selectedTab == 0 {
                    Text("Tabla de resultados")
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                        .foregroundColor(.gray)
                } else if selectedTab == 1 {
                    Text("Resultados en modo texto")
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                        .foregroundColor(.gray)
                } else {
                    Text("Mensajes de ejecución")
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                        .foregroundColor(.gray)
                }
            }
            .border(Color.gray, width: 0.5)
        }
    }
}

struct SettingsView: View {
    var body: some View {
        VStack {
            Form {
                Section(header: Text("🔒 Seguridad")) {
                    Toggle("Requerir confirmación en Prod", isOn: .constant(true))
                    Toggle("Mostrar preview antes de ejecutar", isOn: .constant(true))
                    Toggle("Registrar auditoría", isOn: .constant(true))
                }
                
                Section(header: Text("🚀 Performance")) {
                    Toggle("Cache de resultados", isOn: .constant(true))
                    Stepper("Timeout (segundos)", value: .constant(30), in: 10...300, step: 10)
                    Stepper("Límite de filas", value: .constant(10000), in: 100...100000, step: 100)
                }
            }
        }
    }
}

#Preview {
    ProjectListView()
        .environmentObject(ProjectManager())
}
