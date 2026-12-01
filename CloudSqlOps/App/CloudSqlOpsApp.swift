import SwiftUI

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
        .windowStyle(.automatic)
        .commands {
            CommandGroup(replacing: .appInfo) {
                Button("About CloudSqlOps") {
                    showAbout()
                }
            }
        }
    }
    
    private func showAbout() {
        // TODO: Mostrar ventana About
    }
}

struct ContentView: View {
    @EnvironmentObject var connectionManager: ConnectionManager
    @EnvironmentObject var projectManager: ProjectManager
    @State private var selectedTab: Int = 0
    
    var body: some View {
        VStack(spacing: 0) {
            // Header
            HStack {
                Text("⚙ CloudSqlOps")
                    .font(.headline)
                    .fontWeight(.bold)
                
                Spacer()
                
                Text("🟢 \(connectionManager.statusMessage)")
                    .font(.caption)
                    .foregroundColor(.green)
                
                Divider()
            }
            .padding()
            .background(Color(.controlBackgroundColor))
            
            TabView(selection: $selectedTab) {
                // Tab 1: Query Editor
                HStack(spacing: 0) {
                    ProjectListView()
                        .frame(width: 200)
                        .border(Color.gray, width: 1)
                    
                    ServerConnectionView()
                        .frame(width: 250)
                        .border(Color.gray, width: 1)
                    
                    QueryEditorView()
                        .frame(maxWidth: .infinity)
                }
                .tabItem {
                    Label("Editor", systemImage: "square.and.pencil")
                }
                .tag(0)
                
                // Tab 2: Settings
                SettingsView()
                    .tabItem {
                        Label("Configuración", systemImage: "gear")
                    }
                    .tag(1)
            }
            
            // Status Bar
            StatusBar()
                .environmentObject(connectionManager)
                .border(Color.gray, width: 0.5)
        }
    }
}

struct StatusBar: View {
    @EnvironmentObject var connectionManager: ConnectionManager
    
    var statusColor: Color {
        switch connectionManager.connectionStatus {
        case .connected:
            return .green
        case .error:
            return .red
        case .retrying:
            return .orange
        case .connecting:
            return .yellow
        case .disconnected:
            return .gray
        }
    }
    
    var body: some View {
        VStack(spacing: 4) {
            // Primera línea: Status e información del servidor
            HStack(spacing: 12) {
                // Indicador visual
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                
                // Estado principal
                Text(connectionManager.statusMessage)
                    .font(.caption)
                    .fontWeight(.semibold)
                    .lineLimit(1)
                
                Spacer()
                
                // Usuario
                Text("👤 cespedesd")
                    .font(.caption)
            }
            
            // Segunda línea: Detalles (Subscription, RG, etc)
            if let detailedMessage = connectionManager.detailedMessage {
                HStack(spacing: 12) {
                    Spacer()
                        .frame(width: 8)
                    
                    Text(detailedMessage)
                        .font(.caption2)
                        .foregroundColor(.secondary)
                        .lineLimit(1)
                    
                    Spacer()
                }
            }
            
            // Tercera línea: Mensaje de error (si existe)
            if let errorMessage = connectionManager.errorMessage {
                HStack(spacing: 12) {
                    Spacer()
                        .frame(width: 8)
                    
                    Image(systemName: "exclamationmark.triangle.fill")
                        .font(.caption2)
                        .foregroundColor(.orange)
                    
                    Text(errorMessage)
                        .font(.caption2)
                        .foregroundColor(.orange)
                        .lineLimit(2)
                    
                    Spacer()
                }
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(Color(.controlBackgroundColor))
        .font(.caption)
    }
}

#Preview {
    ContentView()
        .environmentObject(ConnectionManager())
        .environmentObject(ProjectManager())
}
