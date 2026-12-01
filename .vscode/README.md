# VS Code + CloudSqlOps Mac

## 📦 Configuración de VS Code

Este proyecto está configurado para trabajar con VS Code + Xcode. Aunque VS Code no puede compilar/ejecutar apps de Swift directamente, hemos creado tareas y configuraciones para facilitar el desarrollo.

## 🚀 Inicio Rápido

### 1. Abrir Proyecto en VS Code
```bash
code ~/Tools/SQLPlanLab
```

### 2. Instalar Extensiones Recomendadas
VS Code te sugerirá instalar las extensiones en `.vscode/extensions.json`:
- **Python** (ms-python.python)
- **Pylance** (ms-python.vscode-pylance)
- **Swift** (ms-vscode.swift)
- **Copilot** (GitHub.copilot)

### 3. Ejecutar Tareas en VS Code

Abre la paleta de comandos: `Cmd + Shift + P`

```
> Tasks: Run Task
```

Selecciona una de estas opciones:

#### **Build (Swift)**
- `Build CloudSqlOps (Debug)` - Compilar en modo Debug
- `Build CloudSqlOps (Release)` - Compilar Release
- `Clean Build Folder` - Limpiar build

#### **Test (Python)**
- `Test Python Modules` - Ejecutar pytest
- `Run Python Main` - Ejecutar script Python
- `Format Python Code` - Black formatter

#### **Setup**
- `Install pyodbc (con ODBC Driver)` - Instalar pyodbc cuando necesites

## 🎯 Workflow Recomendado

### Desarrollo de Backend (Python)
```bash
# En VS Code:
1. Cmd + Shift + P → "Tasks: Run Task"
2. Selecciona "Test Python Modules" o "Run Python Main"
3. Ve resultados en panel integrado
```

### Desarrollo de Frontend (Swift)
```bash
# En Xcode:
1. Abre: open CloudSqlOps/CloudSqlOps.xcodeproj
2. Cmd + R para compilar y ejecutar
3. O usa "Build CloudSqlOps (Debug)" desde VS Code
```

### Depuración de Python
```bash
# En VS Code:
1. Ve a Run → Debug Python
2. O presiona F5
3. Adjunta breakpoints en el código
```

## 📂 Estructura de Carpetas Reconocidas

```
.vscode/
├── tasks.json        ← Tareas de compilación & testing
├── launch.json       ← Configuración de debugging
├── settings.json     ← Configuración del workspace
└── extensions.json   ← Extensiones recomendadas
```

## ⌨️ Atajos Útiles

| Atajo | Acción |
|-------|--------|
| **Cmd + Shift + P** | Paleta de comandos |
| **Cmd + Shift + B** | Ejecutar tarea de build |
| **F5** | Iniciar debugging |
| **Cmd + K, Cmd + O** | Abrir carpeta |
| **Cmd + '** | Toggle terminal |

## 🔧 Troubleshooting

### "xcodebuild: command not found"
```bash
# Instala las herramientas de línea de comandos de Xcode
xcode-select --install
```

### "pytest: command not found"
```bash
# Instala pytest en el venv
source venv/bin/activate
pip install pytest
```

### Swift extension no funciona bien
```bash
# Reinstala la extensión de Swift
# O abre el proyecto en Xcode: open CloudSqlOps/CloudSqlOps.xcodeproj
```

## 📖 Documentación Relacionada

- [README.md](../README.md) - Overview del proyecto
- [DEVELOPMENT.md](../DEVELOPMENT.md) - Guía de desarrollo
- [SETUP.md](../SETUP.md) - Instrucciones de setup

## 💡 Tips

1. **Edita Swift en VS Code**: El syntax highlighting funciona bien, pero para compilar necesitas Xcode
2. **Python debugging**: Usa VS Code para debugging de módulos Python
3. **Terminal integrado**: Usa `Cmd + '` para abrir terminal y ejecutar comandos
4. **Paleta de comandos**: Es tu mejor amigo - `Cmd + Shift + P`

---

**¡Happy coding!** 🚀
