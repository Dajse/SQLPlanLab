"""
SQLPlanLab - Main Application Entry Point (PyQt6) - V2
Gestor de Queries SQL para Azure SQL con nueva arquitectura UI

Copyright (C) 2026 Dajse Cespedes Salas
Publicado bajo la GNU General Public License v3.0 (ver LICENSE).
"""
import sys
import copy
import json
import os
import csv
import logging
import shutil
import time
import tempfile
import sqlite3
import hashlib
from datetime import datetime
from pathlib import Path

CAPTURES_DIRECTORY = Path(__file__).resolve().parent / "captures"
APP_ICON_PATH = Path(__file__).resolve().parent / "Docs" / "IMG" / "logo.png"
MAX_APP_MESSAGES = 300

# Atributos que la app delega a la pestaña de sesión activa (fachada para
# compatibilidad y para que cada pestaña conserve su propio estado).
TAB_ATTRS = frozenset({
    "current_file", "_dirty_files", "_last_duration", "_query_started",
    "results_mode", "_result_search",
    "_disk_path", "_disk_rows", "_disk_start", "_disk_end",
    "_result_sets", "_result_context",
    "_query_started_wall", "_query_ended_wall",
})

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QGroupBox,
    QTabWidget, QSplitter, QListWidget, QListWidgetItem, QTextEdit, QPlainTextEdit,
    QTableWidget, QPushButton, QLineEdit, QLabel,
    QComboBox, QSpinBox, QCheckBox, QMessageBox, QDialog, QFrame,
    QHeaderView, QAbstractItemView, QTreeWidget, QTreeWidgetItem, QFileDialog,
    QInputDialog, QMenu, QTableView, QToolBar, QToolButton, QSizePolicy, QScrollArea, QStyle
)
from PyQt6.QtCore import (
    Qt, QTimer, pyqtSignal, QThread, QObject, QSize, QUrl,
    QAbstractTableModel, QModelIndex, QProcess, QEvent
)
from PyQt6.QtGui import QFont, QColor, QBrush, QIcon, QPixmap, QTextCursor, QActionGroup, QKeySequence, QShortcut, QDesktopServices, QTextDocument, QTextOption

# Suprimir logs INFO de azure-identity y sql_executor
logging.getLogger('azure.identity').setLevel(logging.WARNING)
logging.getLogger('root').setLevel(logging.WARNING)

# Import backend modules
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'python'))

try:
    from config_manager import ConfigManager
    from query_validator import QueryValidator
    from cache_manager import CacheManager
    from audit_logger import AuditLogger
    from error_handler import ErrorHandler
    from python.result_preview import MAX_OUTPUT_BYTES
    from python.database_metadata import CATEGORIES
    from python.query_count import suggest_count_query, validate_count_query, select_statement
    from python.query_preview_worker import clean_worker_stderr
    from python.query_settings import DEFAULTS as QUERY_DEFAULTS, validate_settings
    from python.sql_editor import SqlEditor, MAX_FORMAT_CHARS
    from python.capture_history import register_capture, update_capture
    from python.plan_view import PlanWidget
    from python.app_paths import (
        MIGRATABLE_ENTRIES as USER_DATA_ENTRIES,
        display_path as display_user_path,
        projects_dir as default_projects_dir,
        remember_data_dir as remember_user_data_dir,
        resolve_data_dir as resolve_user_data_dir,
    )
except ImportError as e:
    print(f"Error importing modules: {e}")
    print(f"Python path: {sys.path}")
    sys.exit(1)


class ResultsModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.columns = []
        self.rows = []
        self.row_offset = 0

    def replace(self, columns, rows):
        self.beginResetModel()
        self.columns = columns
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (
            Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole
        ):
            return self.rows[index.row()][index.column()]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal:
                return self.columns[section]
            return str(section + 1 + self.row_offset)
        return None


class ServerEditDialog(QDialog):
    """Formulario para agregar o editar un servidor de config.sh"""

    def __init__(self, config_manager, parent=None, entry=None, taken_aliases=()):
        super().__init__(parent)
        self.config = config_manager
        self.old_alias = (entry or {}).get("alias")
        self.taken_aliases = list(taken_aliases or [])
        self.entry = None
        self.setWindowTitle("✏️ Editar servidor" if entry else "➕ Nuevo servidor")
        self.setModal(True)
        form = QFormLayout(self)
        self.env_combo = QComboBox()
        self.env_combo.addItems(["PROD", "CERT", "DEV"])
        form.addRow("Ambiente:", self.env_combo)
        self.alias_input = QLineEdit()
        self.alias_input.setPlaceholderText("Nombre corto (único)")
        form.addRow("Alias:", self.alias_input)
        self.host_input = QLineEdit()
        self.host_input.setPlaceholderText("servidor.database.windows.net")
        form.addRow("Host:", self.host_input)
        self.database_input = QLineEdit()
        self.database_input.setPlaceholderText("Base de datos por defecto")
        form.addRow("Base de datos:", self.database_input)
        self.subscription_input = QLineEdit()
        self.subscription_input.setPlaceholderText("Opcional")
        form.addRow("Suscripción:", self.subscription_input)
        self.resource_group_input = QLineEdit()
        self.resource_group_input.setPlaceholderText("Opcional")
        form.addRow("Resource group:", self.resource_group_input)
        if entry:
            index = self.env_combo.findText(entry.get("env", "DEV"))
            self.env_combo.setCurrentIndex(index if index >= 0 else 2)
            self.alias_input.setText(entry.get("alias", ""))
            self.host_input.setText(entry.get("host", ""))
            self.database_input.setText(entry.get("database", ""))
            self.subscription_input.setText(entry.get("subscription", ""))
            self.resource_group_input.setText(entry.get("resource_group", ""))
        buttons = QHBoxLayout()
        save_btn = QPushButton("💾 Guardar")
        save_btn.setStyleSheet("QPushButton { background-color: #4CAF50; color: white; "
                               "padding: 8px; border-radius: 4px; font-weight: bold; }")
        save_btn.clicked.connect(self.save_entry)
        buttons.addWidget(save_btn)
        cancel_btn = QPushButton("✗ Cancelar")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        form.addRow(buttons)

    def save_entry(self):
        """Validar y aceptar. Los errores se muestran sin cerrar el formulario."""
        try:
            self.entry = self.config.validate_server_fields(
                self.env_combo.currentText(), self.alias_input.text(),
                self.host_input.text(), self.database_input.text(),
                self.subscription_input.text(), self.resource_group_input.text(),
                taken_aliases=self.taken_aliases, current_alias=self.old_alias)
        except ValueError as error:
            QMessageBox.warning(self, "Datos no válidos", str(error))
            return
        self.accept()


class ServerConnectionDialog(QDialog):
    """Ventana flotante para seleccionar servidor y conectar"""
    
    def __init__(self, config_manager, parent=None, config_sh_path=None):
        super().__init__(parent)
        self.config = config_manager
        self.config_sh_path = config_sh_path
        self.result_data = None
        self.setWindowTitle("🖥️ Seleccionar Servidor")
        self.setModal(True)
        self.setGeometry(400, 200, 600, 380)

        # Cargar servidores desde config.sh
        self.servers_data = self.config.load_servers_from_config_sh(self.config_sh_path)
        
        self.setup_ui()
        self.load_defaults()
    
    def setup_ui(self):
        """Setup dialog UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)

        # Logo de la aplicación
        if APP_ICON_PATH.exists():
            logo_pixmap = QPixmap(str(APP_ICON_PATH))
            if not logo_pixmap.isNull():
                logo_label = QLabel()
                logo_label.setPixmap(
                    logo_pixmap.scaledToHeight(64, Qt.TransformationMode.SmoothTransformation)
                )
                logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(logo_label)

        # Servidor
        layout.addWidget(QLabel("🖥️ Servidor:"))
        self.server_combo = QComboBox()
        self.server_combo.blockSignals(True)
        self.server_combo.addItems([s["alias"] for s in self.servers_data["servers"]])
        self.server_combo.blockSignals(False)
        self.server_combo.currentIndexChanged.connect(self.on_server_changed)
        self.server_combo.setStyleSheet("QComboBox { padding: 8px; color: #1565c0; font-weight: bold; }")
        layout.addWidget(self.server_combo)
        
        # Información del servidor
        self.server_info_label = QLabel("")
        self.server_info_label.setStyleSheet("QLabel { background: #e3f2fd; color: #0d47a1; padding: 10px; border: 2px solid #1976d2; border-radius: 4px; font-weight: bold; }")
        layout.addWidget(self.server_info_label)

        # Administración de servidores (config.sh)
        manage_layout = QHBoxLayout()
        self.add_btn = QPushButton("➕ Agregar")
        self.add_btn.clicked.connect(self.add_server)
        manage_layout.addWidget(self.add_btn)
        self.edit_btn = QPushButton("✏️ Editar")
        self.edit_btn.clicked.connect(self.edit_server)
        manage_layout.addWidget(self.edit_btn)
        self.delete_btn = QPushButton("🗑️ Eliminar")
        self.delete_btn.clicked.connect(self.delete_server)
        manage_layout.addWidget(self.delete_btn)
        self.default_btn = QPushButton("⭐ Default")
        self.default_btn.setToolTip("Marcar el servidor actual como predeterminado")
        self.default_btn.clicked.connect(self.set_default_server)
        manage_layout.addWidget(self.default_btn)
        layout.addLayout(manage_layout)
        
        # Base de datos
        layout.addWidget(QLabel("📊 Base de Datos:"))
        self.database_combo = QComboBox()
        self.database_combo.setStyleSheet("QComboBox { padding: 8px; color: #1565c0; font-weight: bold; }")
        layout.addWidget(self.database_combo)
        
        # Método de autenticación
        layout.addWidget(QLabel("🔐 Autenticación:"))
        self.auth_combo = QComboBox()
        self.auth_combo.addItem("Azure CLI (az login)", "azure")
        self.auth_combo.addItem("Usuario y contraseña de SQL Server", "sql")
        self.auth_combo.currentIndexChanged.connect(self.on_auth_changed)
        layout.addWidget(self.auth_combo)

        self.sql_user_input = QLineEdit()
        self.sql_user_input.setPlaceholderText("Usuario SQL (no se guarda en disco)")
        layout.addWidget(self.sql_user_input)
        self.sql_password_input = QLineEdit()
        self.sql_password_input.setPlaceholderText("Contraseña (solo memoria, se borra al desconectar)")
        self.sql_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.sql_password_input)

        # Auth info
        self.auth_info_label = QLabel("🔓 Usando: az cli (credentials locales)")
        self.auth_info_label.setStyleSheet("QLabel { background: #f3e5f5; color: #4a148c; padding: 8px; border: 1px solid #7b1fa2; border-radius: 4px; font-size: 11px; }")
        layout.addWidget(self.auth_info_label)
        
        # Test connection status
        self.test_status_label = QLabel("")
        self.test_status_label.setStyleSheet("QLabel { padding: 8px; }")
        layout.addWidget(self.test_status_label)
        
        # Botones
        btn_layout = QHBoxLayout()
        
        test_btn = QPushButton("🔗 Test Connection")
        test_btn.setStyleSheet("QPushButton { background-color: #FF9800; color: white; padding: 10px; border-radius: 4px; font-weight: bold; }")
        test_btn.clicked.connect(self.test_connection)
        btn_layout.addWidget(test_btn)
        
        connect_btn = QPushButton("✓ Conectar")
        connect_btn.setStyleSheet("QPushButton { background-color: #4CAF50; color: white; padding: 10px; border-radius: 4px; font-weight: bold; }")
        connect_btn.clicked.connect(self.on_connect)
        btn_layout.addWidget(connect_btn)
        
        cancel_btn = QPushButton("✗ Cancelar")
        cancel_btn.setStyleSheet("QPushButton { background-color: #f44336; color: white; padding: 10px; border-radius: 4px; font-weight: bold; }")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)
        
        layout.addLayout(btn_layout)
    
    def load_defaults(self):
        """Cargar defaults desde config.sh"""
        self.on_auth_changed()
        default_alias = self.servers_data["default_alias"]
        default_db = self.servers_data["default_database"]
        
        if default_alias:
            index = self.server_combo.findText(default_alias)
            if index >= 0:
                self.server_combo.setCurrentIndex(index)
        
        if default_db:
            index = self.database_combo.findText(default_db)
            if index >= 0:
                self.database_combo.setCurrentIndex(index)
        
        self.on_server_changed()
    
    def on_auth_changed(self):
        """Mostrar usuario/contraseña solo para autenticación SQL."""
        is_sql = self.auth_combo.currentData() == "sql"
        self.sql_user_input.setVisible(is_sql)
        self.sql_password_input.setVisible(is_sql)
        if is_sql:
            self.auth_info_label.setText("🔓 Usando: usuario y contraseña de SQL Server "
                                         "(solo memoria, no se guarda)")
        else:
            self.auth_info_label.setText("🔓 Usando: az cli (credentials locales)")

    def on_server_changed(self):
        """Al cambiar servidor, actualizar bases de datos"""
        alias = self.server_combo.currentText()
        
        # Buscar servidor
        server = None
        for s in self.servers_data["servers"]:
            if s["alias"] == alias:
                server = s
                break
        
        if server:
            # Mostrar información
            info = f"🖥️ {server['alias']} | {server['host']}\n"
            info += f"📍 Ambiente: {server['env']} | RG: {server['resource_group']}"
            self.server_info_label.setText(info)

            # Actualizar databases
            self.database_combo.clear()
            self.database_combo.addItem(server["database"])
            # Aquí se pueden agregar más BDs si se desea
        else:
            self.server_info_label.setText("Sin servidores. Agrega uno con ➕ Agregar.")
            self.database_combo.clear()
        self.update_manage_buttons()

    def selected_server(self):
        """Servidor actualmente seleccionado o None."""
        alias = self.server_combo.currentText()
        for server in self.servers_data["servers"]:
            if server["alias"] == alias:
                return server
        return None

    def update_manage_buttons(self):
        """Habilitar administración solo cuando hay un servidor seleccionado."""
        has_server = self.selected_server() is not None
        self.edit_btn.setEnabled(has_server)
        self.delete_btn.setEnabled(has_server)
        self.default_btn.setEnabled(has_server)

    def refresh_servers(self, keep_alias=None):
        """Recargar config.sh y reconstruir el combo preservando la selección."""
        self.servers_data = self.config.load_servers_from_config_sh(self.config_sh_path)
        self.server_combo.blockSignals(True)
        self.server_combo.clear()
        self.server_combo.addItems([s["alias"] for s in self.servers_data["servers"]])
        self.server_combo.blockSignals(False)
        self.load_defaults()
        if keep_alias:
            index = self.server_combo.findText(keep_alias)
            if index >= 0:
                self.server_combo.setCurrentIndex(index)

    def add_server(self):
        """Agregar un servidor nuevo a config.sh."""
        taken = [s["alias"] for s in self.servers_data["servers"]]
        dialog = ServerEditDialog(self.config, self, taken_aliases=taken)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            saved = self.config.add_server_to_config_sh(dialog.entry, self.config_sh_path)
        except ValueError as error:
            QMessageBox.warning(self, "No se pudo guardar", str(error))
            return
        self.refresh_servers(keep_alias=saved["alias"])
        self.test_status_label.setText(f"✅ Servidor agregado: {saved['alias']}")

    def edit_server(self):
        """Editar el servidor seleccionado en config.sh."""
        server = self.selected_server()
        if server is None:
            return
        taken = [s["alias"] for s in self.servers_data["servers"]]
        dialog = ServerEditDialog(self.config, self, entry=server, taken_aliases=taken)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            saved = self.config.update_server_in_config_sh(
                server["alias"], dialog.entry, self.config_sh_path)
        except ValueError as error:
            QMessageBox.warning(self, "No se pudo guardar", str(error))
            return
        self.refresh_servers(keep_alias=saved["alias"])
        self.test_status_label.setText(f"✅ Servidor actualizado: {saved['alias']}")

    def delete_server(self):
        """Eliminar el servidor seleccionado de config.sh con confirmación."""
        server = self.selected_server()
        if server is None:
            return
        answer = QMessageBox.question(
            self, "Eliminar servidor",
            f"¿Eliminar el servidor '{server['alias']}' ({server['host']}) de config.sh?\n"
            "Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            removed = self.config.remove_server_from_config_sh(
                server["alias"], self.config_sh_path)
        except ValueError as error:
            QMessageBox.warning(self, "No se pudo eliminar", str(error))
            return
        self.refresh_servers()
        self.test_status_label.setText(f"🗑️ Servidor eliminado: {removed['alias']}")

    def set_default_server(self):
        """Marcar el servidor actual como predeterminado en config.sh."""
        server = self.selected_server()
        if server is None:
            return
        try:
            default = self.config.set_default_server_in_config_sh(
                server["alias"], self.database_combo.currentText() or None,
                self.config_sh_path)
        except ValueError as error:
            QMessageBox.warning(self, "No se pudo guardar", str(error))
            return
        self.refresh_servers(keep_alias=default["alias"])
        self.test_status_label.setText(f"⭐ Predeterminado: {default['alias']}")
    
    def test_connection(self):
        """Test database connection usando Azure CLI"""
        self.test_status_label.setText("⏳ Probando conexión...")
        self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #ff9800; font-weight: bold; }")
        QApplication.processEvents()
        
        try:
            # Buscar servidor seleccionado
            server = None
            alias = self.server_combo.currentText()
            for s in self.servers_data["servers"]:
                if s["alias"] == alias:
                    server = s
                    break
            
            if not server:
                self.test_status_label.setText("❌ Error: Servidor no encontrado")
                self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
                return
            
            # Verificación: si es LOCAL-Dev o localhost, es local
            host_lower = server["host"].strip().lower()
            is_local = alias == "LOCAL-Dev" or host_lower in ["localhost", "127.0.0.1"]
            
            if is_local:
                # Para LOCAL, no necesita autenticación
                self.test_status_label.setText("✅ Conexión local exitosa")
                self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #2e7d32; font-weight: bold; }")
            elif self.auth_combo.currentData() == "sql":
                # Usuario/contraseña de SQL Server: login real sin guardar nada
                sql_user = self.sql_user_input.text().strip()
                sql_password = self.sql_password_input.text()
                if not sql_user or not sql_password:
                    self.test_status_label.setText("❌ Ingresa usuario y contraseña para probar")
                    self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
                    return
                try:
                    from sql_executor import create_sql_auth_connection
                    probe = create_sql_auth_connection(
                        server["host"], self.database_combo.currentText() or server["database"],
                        sql_user, sql_password, login_timeout=10, attempts=1)
                    probe.close()
                    self.test_status_label.setText(f"✅ Login SQL exitoso en {server['host']}")
                    self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #2e7d32; font-weight: bold; }")
                except Exception as e:
                    self.test_status_label.setText(f"❌ Login SQL fallido: {str(e)[:200]}")
                    self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
            else:
                # Para Azure, usar credenciales de az cli
                import subprocess
                try:
                    # Obtener token de Azure CLI
                    result = subprocess.run(
                        ["az", "account", "get-access-token", "--query", "accessToken", "-o", "tsv"],
                        capture_output=True,
                        text=True,
                        timeout=10
                    )
                    
                    if result.returncode == 0 and result.stdout.strip():
                        self.test_status_label.setText(f"✅ Autenticado en Azure - {server['host']}")
                        self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #2e7d32; font-weight: bold; }")
                    else:
                        self.test_status_label.setText("❌ No autenticado en Azure CLI. Ejecuta: az login")
                        self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
                
                except FileNotFoundError:
                    self.test_status_label.setText("❌ Azure CLI no encontrado. Instala: brew install azure-cli")
                    self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
                except Exception as e:
                    self.test_status_label.setText(f"❌ Error: {str(e)}")
                    self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
        
        except Exception as e:
            self.test_status_label.setText(f"❌ Error: {str(e)}")
            self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
    
    def on_connect(self):
        """Conectar al servidor seleccionado"""
        server_alias = self.server_combo.currentText()
        database = self.database_combo.currentText()
        auth_method = self.auth_combo.currentData() or "azure"

        # Buscar datos completos del servidor
        for s in self.servers_data["servers"]:
            if s["alias"] == server_alias:
                self.result_data = {
                    "alias": server_alias,
                    "host": s["host"],
                    "database": database,
                    "env": s["env"],
                    "subscription": s["subscription"],
                    "resource_group": s["resource_group"],
                    "auth_method": auth_method,
                }
                if auth_method == "sql":
                    sql_user = self.sql_user_input.text().strip()
                    sql_password = self.sql_password_input.text()
                    if not sql_user or not sql_password:
                        self.test_status_label.setText("❌ Ingresa usuario y contraseña de SQL Server")
                        self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
                        self.result_data = None
                        return
                    # La contraseña vive solo en memoria (current_connection)
                    # y se borra al desconectar; jamás se guarda en disco.
                    self.result_data["sql_user"] = sql_user
                    self.result_data["sql_password"] = sql_password
                break

        if self.result_data is None:
            self.test_status_label.setText("❌ Sin servidor seleccionado")
            self.test_status_label.setStyleSheet("QLabel { padding: 8px; color: #c62828; font-weight: bold; }")
            return

        self.accept()


def clean_entry_name(name):
    """Validate a project/file name. Raises ValueError; never allows path escapes."""
    text = (name or "").strip()
    if not text:
        raise ValueError("El nombre está vacío.")
    if len(text) > 100:
        raise ValueError("Nombre demasiado largo (máximo 100 caracteres).")
    if text in (".", "..") or "/" in text or "\\" in text:
        raise ValueError("Nombre no válido: sin rutas, '/' ni '..'.")
    return text


PROJECTS_BASE_WIDTH = 216  # 180 + 20%: sección de proyectos más ancha por defecto
PROJECTS_WIDE_FACTOR = 1.3  # el botón ⇔ Ancho expande 30% y vuelve al base


def reveal_in_file_manager(path):
    """Mostrar un archivo en el administrador del sistema. Retorna True si se lanzó."""
    if not path or not os.path.isfile(path):
        return False
    target = os.path.abspath(path)
    if sys.platform == "darwin":
        return QProcess.startDetached("open", ["-R", target])
    return QDesktopServices.openUrl(
        QUrl.fromLocalFile(os.path.dirname(target)))


def safe_child_path(base_dir, name):
    """Join a validated entry name onto base_dir, verifying no escape."""
    clean = clean_entry_name(name)
    base = os.path.abspath(base_dir)
    path = os.path.abspath(os.path.join(base, clean))
    if path != base and not path.startswith(base + os.sep):
        raise ValueError("Ruta fuera del área de proyectos.")
    return path


def project_display_path(path, projects_dir):
    """Ruta corta para mostrar: relativa a proyectos, ~/... bajo home, absoluta si no."""
    target = os.path.abspath(path or "")
    base = os.path.abspath(projects_dir or "")
    if base and (target == base or target.startswith(base + os.sep)):
        return os.path.relpath(target, base)
    home = os.path.abspath(os.path.expanduser("~"))
    if target == home:
        return "~"
    if target.startswith(home + os.sep):
        return "~" + target[len(home):]
    return target


class ProjectTreeWidget(QTreeWidget):
    """Árbol de proyectos SQL (panel izquierdo)."""

    def __init__(self, parent=None, projects_dir=None):
        super().__init__(parent)
        self.setHeaderLabel("📁 PROYECTOS")
        self.projects_dir = os.path.abspath(
            projects_dir or default_projects_dir())
        os.makedirs(self.projects_dir, exist_ok=True)
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.load_projects()

    def _iter_project_dirs(self):
        try:
            entries = sorted(os.scandir(self.projects_dir), key=lambda e: e.name.casefold())
        except OSError as error:
            print(f"Error loading projects: {error}")
            return
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                yield entry.name, entry.path

    def _is_inside_projects(self, path):
        target = os.path.abspath(path)
        return target.startswith(self.projects_dir + os.sep)

    def _insert_project_item(self, name, path):
        item = QTreeWidgetItem()
        item.setText(0, f"📁 {name}")
        item.setData(0, Qt.ItemDataRole.UserRole, ("project", path))
        self.addTopLevelItem(item)
        return item

    def _insert_file_item(self, project_item, name, path):
        child = QTreeWidgetItem()
        child.setText(0, f"📄 {name}")
        child.setData(0, Qt.ItemDataRole.UserRole, ("file", path))
        project_item.addChild(child)
        project_item.setExpanded(True)
        return child

    def load_projects(self):
        """Recarga completa desde disco (solo inicio o Actualizar)."""
        self.clear()
        for project_name, project_path in self._iter_project_dirs():
            project_item = self._insert_project_item(project_name, project_path)
            try:
                files = sorted(
                    (entry.name for entry in os.scandir(project_path)
                     if entry.is_file(follow_symlinks=False) and entry.name.endswith(".sql")),
                    key=str.casefold)
            except OSError as error:
                print(f"Error loading project files: {error}")
                continue
            for sql_file in files:
                self._insert_file_item(project_item, sql_file,
                                       os.path.join(project_path, sql_file))

    def find_project_item(self, project_path):
        target = os.path.abspath(project_path)
        for index in range(self.topLevelItemCount()):
            item = self.topLevelItem(index)
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data and os.path.abspath(data[1]) == target:
                return item
        return None

    def find_file_item(self, file_path):
        target = os.path.abspath(file_path)
        for index in range(self.topLevelItemCount()):
            project = self.topLevelItem(index)
            for row in range(project.childCount()):
                child = project.child(row)
                data = child.data(0, Qt.ItemDataRole.UserRole)
                if data and os.path.abspath(data[1]) == target:
                    return child
        return None

    @staticmethod
    def project_item_of(item):
        """Top-level project for any tree item (None when outside the tree)."""
        while item is not None and item.parent() is not None:
            item = item.parent()
        return item

    def create_project(self, name):
        """Create a project folder with a targeted insert. Returns (path, created)."""
        project_path = safe_child_path(self.projects_dir, name)
        if os.path.isdir(project_path):
            item = self.find_project_item(project_path)
            if item is not None:
                self.setCurrentItem(item)
            return project_path, False
        os.makedirs(project_path)
        item = self._insert_project_item(os.path.basename(project_path), project_path)
        self.setCurrentItem(item)
        return project_path, True

    def create_sql_file(self, project_item, filename):
        """Create a .sql file with a targeted insert. Returns (path, created)."""
        project_path = project_item.data(0, Qt.ItemDataRole.UserRole)[1]
        if not self._is_inside_projects(project_path):
            raise ValueError("Proyecto fuera del área de proyectos.")
        name = clean_entry_name(filename)
        if not name.endswith(".sql"):
            name += ".sql"
        file_path = safe_child_path(project_path, name)
        if os.path.exists(file_path):
            item = self.find_file_item(file_path)
            if item is not None:
                self.setCurrentItem(item)
            return file_path, False
        with open(file_path, "w", encoding="utf-8") as handle:
            handle.write("-- Nuevo query SQL\n")
        child = self._insert_file_item(project_item, name, file_path)
        self.setCurrentItem(child)
        return file_path, True

    def rename_item(self, item, new_name):
        """Rename a file or project on disk and in the tree.

        Returns (kind, old_path, new_path). Project renames refresh the
        stored paths of every child file.
        """
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not data or len(data) != 2:
            raise ValueError("Elemento desconocido.")
        kind, old_path = data
        if kind not in ("file", "project"):
            raise ValueError("Elemento desconocido.")
        old_abs = os.path.abspath(old_path)
        if not self._is_inside_projects(old_abs) or old_abs == os.path.abspath(self.projects_dir):
            raise ValueError("Ruta fuera del área de proyectos.")
        name = clean_entry_name(new_name)
        if kind == "file" and not name.endswith(".sql"):
            name += ".sql"
        parent_dir = os.path.dirname(old_abs)
        new_abs = os.path.abspath(os.path.join(parent_dir, name))
        if not new_abs.startswith(os.path.abspath(self.projects_dir) + os.sep):
            raise ValueError("Ruta fuera del área de proyectos.")
        if os.path.lexists(new_abs):
            raise ValueError("Ya existe un elemento con ese nombre.")
        os.rename(old_abs, new_abs)
        prefix = "📄 " if kind == "file" else "📁 "
        item.setText(0, prefix + name)
        item.setData(0, Qt.ItemDataRole.UserRole, (kind, new_abs))
        if kind == "project":
            for row in range(item.childCount()):
                child = item.child(row)
                child_data = child.data(0, Qt.ItemDataRole.UserRole)
                if child_data and len(child_data) == 2:
                    child_old = os.path.abspath(child_data[1])
                    child_new = new_abs + child_old[len(old_abs):]
                    child.setData(0, Qt.ItemDataRole.UserRole, (child_data[0], child_new))
        self.setCurrentItem(item)
        return kind, old_abs, new_abs

    def delete_item(self, item):
        """Delete a file or project from disk and tree. Returns (kind, path)."""
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data or len(data) != 2:
            raise ValueError("Elemento desconocido.")
        kind, path = data
        if not self._is_inside_projects(path):
            raise ValueError("Ruta fuera del área de proyectos.")
        if kind == "file":
            if not os.path.isfile(path):
                raise ValueError("El archivo ya no existe.")
            os.remove(path)
        elif kind == "project":
            if not os.path.isdir(path):
                raise ValueError("La carpeta ya no existe.")
            shutil.rmtree(path)
        else:
            raise ValueError("Elemento desconocido.")
        parent = item.parent()
        if parent is None:
            self.takeTopLevelItem(self.indexOfTopLevelItem(item))
        else:
            parent.removeChild(item)
        return kind, path

    def apply_filter(self, text):
        """Show only matching projects/files; empty text shows everything."""
        needle = (text or "").casefold().strip()
        for index in range(self.topLevelItemCount()):
            project = self.topLevelItem(index)
            if not needle:
                project.setHidden(False)
                for row in range(project.childCount()):
                    project.child(row).setHidden(False)
                continue
            project_match = needle in project.text(0).casefold()
            any_child = False
            for row in range(project.childCount()):
                child = project.child(row)
                match = needle in child.text(0).casefold()
                child.setHidden(not match and not project_match)
                any_child = any_child or match
            project.setHidden(not project_match and not any_child)

class DatabaseTreeWidget(QTreeWidget):
    """Árbol de objetos de base de datos"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderLabel("📊 BASE DE DATOS")
        self.current_connection = None
        self.process = None
        self.pending = []
        self.node_count = 0
        self.generation = 0
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self._on_metadata_timeout)
        self.group_mode = "type"
        self.sort_order = "name"
        self.name_filter = ""
        self._meta_cache = {}
        self._timed_out = False
        self.itemExpanded.connect(self.load_expanded_item)
        self.itemDoubleClicked.connect(self.load_more)

    loadingChanged = pyqtSignal(bool)
    message = pyqtSignal(str)
    
    def set_filter(self, text):
        """Filtrar por nombre sobre la caché local (sin ir al servidor)."""
        self.name_filter = (text or "").strip()
        self._render_visible()

    def set_order(self, order):
        """Orden del servidor: name (A-Z) o schema (esquema, nombre)."""
        if order in ("name", "schema") and order != self.sort_order:
            self.sort_order = order
            self._reload_objects()

    def set_group(self, mode):
        """Agrupación raíz: type (Tablas/...) o schema (Esquemas/...)."""
        if mode in ("type", "schema") and mode != self.group_mode:
            self.group_mode = mode
            self._reload_objects()

    def _base_request(self):
        return {"order": self.sort_order}

    def load_database_objects(self, connection_info):
        """Cargar objetos de la BD"""
        self.current_connection = connection_info
        self._reload_objects()

    def _reload_objects(self):
        """Reconstruir raíces con filtro/orden/agrupación vigentes."""
        if not self.current_connection:
            return
        self.generation += 1
        self.pending.clear()
        self.cancel_loading()
        self.clear()
        self.node_count = 0
        self._meta_cache = {}
        self._timed_out = False
        if self.group_mode == "schema":
            root = QTreeWidgetItem(["Esquemas"])
            root.setData(0, Qt.ItemDataRole.UserRole,
                         dict(self._base_request(), category="schemas", after=[""]))
            root.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            self.addTopLevelItem(root)
            root.setExpanded(True)
        else:
            for category, (label, _) in CATEGORIES.items():
                item = QTreeWidgetItem([label])
                item.setData(0, Qt.ItemDataRole.UserRole,
                             dict(self._base_request(), category=category, after=["", "", 0]))
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                self.addTopLevelItem(item)

    def load_expanded_item(self, item):
        request = item.data(0, Qt.ItemDataRole.UserRole)
        if request and not item.data(0, Qt.ItemDataRole.UserRole + 1):
            if request.get("category") == "schema_types":
                self._insert_type_children(item, request.get("schema", ""), request)
                item.setData(0, Qt.ItemDataRole.UserRole + 1, True)
            else:
                self.request_page(item, request)

    def _insert_type_children(self, parent, schema, base_request):
        """Tipos de objeto dentro de un esquema (local, sin servidor)."""
        for category, (label, _) in CATEGORIES.items():
            child = QTreeWidgetItem([label])
            child.setData(0, Qt.ItemDataRole.UserRole,
                          {"category": category, "schema": schema,
                           "after": ["", "", 0],
                           "order": base_request.get("order", "name")})
            child.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            parent.addChild(child)

    def load_more(self, item, column):
        request = item.data(0, Qt.ItemDataRole.UserRole)
        if request and (request.get("more") or request.get("retry")):
            parent = item.parent()
            parent.takeChild(parent.indexOfChild(item))
            self.request_page(parent, request)

    def _cache_key(self, request):
        return (request.get("category"), request.get("schema"),
                request.get("order", "name"), request.get("object_id"))

    def _initial_after(self, category):
        if category == "columns":
            return 0
        if category == "schemas":
            return [""]
        return ["", "", 0]

    def _is_fresh_request(self, request):
        return not request.get("more") and request.get("after") == self._initial_after(
            request.get("category"))

    def request_page(self, item, request):
        if self.node_count >= 5000:
            self.message.emit("Limite de 5.000 objetos/columnas en el arbol; reconecta para liberarlos.")
            return
        if any(target is item for target, _, _ in self.pending):
            return
        item.setData(0, Qt.ItemDataRole.UserRole + 1, True)
        self._timed_out = False
        if self._is_fresh_request(request):
            entry = self._meta_cache.get(self._cache_key(request))
            if entry and entry["complete"]:
                self._render_children(item, request)
                return
        self.pending.append((item, request, self.generation))
        placeholder = QTreeWidgetItem(["⏳ Cargando..."])
        placeholder.setDisabled(True)
        item.addChild(placeholder)
        self.start_next_page()

    def _on_metadata_timeout(self):
        self._timed_out = True
        self.cancel_loading()

    def _remember_page(self, request, result):
        """Guardar página en caché local (tope de 5.000 nodos)."""
        entry = self._meta_cache.setdefault(
            self._cache_key(request), {"items": [], "complete": False})
        room = 5000 - self.node_count
        fresh = [list(row) for row in result["items"][:max(room, 0)]]
        entry["items"].extend(fresh)
        self.node_count += len(fresh)
        entry["complete"] = not result["has_more"]
        if len(fresh) < len(result["items"]):
            entry["complete"] = True
            self.message.emit("Arbol limitado a 5.000 nodos; quedan objetos sin cargar.")
        return entry

    def _matches_filter(self, text):
        needle = self.name_filter.casefold()
        return not needle or needle in (text or "").casefold()

    def _row_text(self, request, row):
        if request["category"] == "columns":
            _, name, sql_type, length, nullable = row
            return f"{name} ({sql_type}, longitud {length}, {'NULL' if nullable else 'NOT NULL'})"
        if request["category"] == "schemas":
            return row[1]
        _, schema, name, _object_type = row
        return f"{schema}.{name}"

    def _build_child(self, parent, request, row):
        category = request["category"]
        if category == "columns":
            child = QTreeWidgetItem([self._row_text(request, row)])
        elif category == "schemas":
            _, name = row
            child = QTreeWidgetItem([name])
            child.setData(0, Qt.ItemDataRole.UserRole,
                          {"category": "schema_types", "schema": name,
                           "order": request.get("order", "name")})
            child.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        else:
            object_id, _schema, _name, _object_type = row
            child = QTreeWidgetItem([self._row_text(request, row)])
            child.setData(0, Qt.ItemDataRole.UserRole,
                          {"category": "columns", "object_id": object_id, "after": 0})
            child.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        parent.addChild(child)
        return child

    def _render_children(self, parent, request, error=None):
        """Dibujar hijos desde la caché aplicando el filtro local."""
        while parent.childCount():
            parent.takeChild(0)
        if error is not None:
            retry = QTreeWidgetItem(["❌ Reintentar carga... (doble clic)"])
            retry.setData(0, Qt.ItemDataRole.UserRole, dict(request, retry=True))
            parent.addChild(retry)
            return
        entry = self._meta_cache.get(self._cache_key(request))
        items = entry["items"] if entry else []
        shown = 0
        for row in items:
            if not self._matches_filter(self._row_text(request, row)):
                continue
            self._build_child(parent, request, row)
            shown += 1
        if entry and not entry["complete"]:
            more = QTreeWidgetItem(["Cargar mas... (doble clic)"])
            more.setData(0, Qt.ItemDataRole.UserRole,
                         dict(request, after=self._last_after(request), more=True))
            parent.addChild(more)
        elif shown == 0:
            if self.name_filter and entry and entry["items"]:
                parent.addChild(QTreeWidgetItem(
                    [f"Sin coincidencias para '{self.name_filter}' en lo cargado"]))
            elif not (entry and entry["items"]):
                parent.addChild(QTreeWidgetItem(["Sin objetos visibles"]))

    def _last_after(self, request):
        entry = self._meta_cache.get(self._cache_key(request))
        if not entry or not entry["items"]:
            return request.get("after")
        category = request.get("category")
        row = entry["items"][-1]
        if category == "columns":
            return row[0]
        if category == "schemas":
            return [row[1]]
        return [row[2], row[1], row[0]]

    def _render_visible(self):
        """Reaplicar el filtro local a todo lo ya cargado (sin servidor)."""
        def walk(item):
            request = item.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(request, dict) and request.get("category") not in (
                    None, "schema_types") and not request.get("more") and not request.get("retry"):
                if item.childCount() or item.isExpanded():
                    self._render_children(item, request)
            for row in range(item.childCount()):
                walk(item.child(row))
        for index in range(self.topLevelItemCount()):
            walk(self.topLevelItem(index))

    @staticmethod
    def _parse_metadata_output(raw):
        """Último documento JSON final del worker.

        El worker puede emitir líneas extra de protocolo (stage, progress)
        antes del resultado; json.loads sobre todo el stdout fallaría con
        "Extra data". Se toma el último documento que no sea protocolo.
        """
        result = None
        for line in (raw or b"").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except ValueError:
                continue
            if isinstance(parsed, dict) and "progress" not in parsed and "stage" not in parsed:
                result = parsed
        if result is None:
            raise ValueError("Respuesta de metadata no válida: sin documento final.")
        return result

    def _finish_page(self, item, request, generation, output, errors, failure, code):
        """Resolver una página del worker: caché + render o reintento visible."""
        timed_out, self._timed_out = self._timed_out, False
        self.timeout.stop()
        self.process = None
        if generation == self.generation:
            try:
                if failure:
                    raise ValueError(failure[0])
                if code != 0:
                    if timed_out:
                        raise ValueError("La carga superó 30 s; filtra por nombre o reintenta.")
                    raise ValueError(clean_worker_stderr(
                        errors.decode("utf-8", errors="replace")))
                result = self._parse_metadata_output(bytes(output))
                if "error" in result:
                    raise ValueError(result["error"])
                self._remember_page(request, result)
                self._render_children(item, request)
            except (ValueError, KeyError, TypeError) as error:
                self._render_children(item, request, error=str(error))
                self.message.emit(f"Error cargando objetos: {error}")
        self.loadingChanged.emit(False)
        self.start_next_page()

    def start_next_page(self):
        if self.process is not None or not self.pending:
            return
        item, request, generation = self.pending.pop(0)
        process = QProcess(self)
        self.process = process
        output = bytearray()
        errors = bytearray()
        failure = []
        payload = dict(self.current_connection, **request, operation="metadata", timeout=30)

        def started():
            try:
                process.write(json.dumps(payload).encode("utf-8"))
                process.closeWriteChannel()
            except RuntimeError:
                return

        def read_output():
            chunk = bytes(process.readAllStandardOutput())
            if len(output) + len(chunk) > 1024 * 1024:
                failure.append("Respuesta de metadata demasiado grande.")
                process.kill()
            else:
                output.extend(chunk)

        def read_errors():
            errors.extend(bytes(process.readAllStandardError())[-4096:])
            del errors[:-4096]

        def finished(code, exit_status):
            read_output()
            read_errors()
            process.deleteLater()
            self._finish_page(item, request, generation, bytes(output),
                              bytes(errors), failure, code)

        process.setProgram(sys.executable)
        process.setArguments([os.path.join(os.path.dirname(__file__), "python",
                                          "query_preview_worker.py")])
        process.started.connect(started)
        process.readyReadStandardOutput.connect(read_output)
        process.readyReadStandardError.connect(read_errors)
        process.finished.connect(finished)
        process.errorOccurred.connect(lambda error: finished(-1, QProcess.ExitStatus.CrashExit)
                                     if error == QProcess.ProcessError.FailedToStart else None)
        self.loadingChanged.emit(True)
        self.timeout.start(30000)
        process.start()

    def append_page(self, parent, request, result):
        """Compat: guardar página en caché y dibujar desde ella."""
        self._remember_page(request, result)
        self._render_children(parent, request)

    def cancel_loading(self):
        self.pending.clear()
        if self.process is not None:
            self.process.kill()


class ClickableLabel(QLabel):
    clicked = pyqtSignal()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class ElapsedLabel(ClickableLabel):
    """Contador HH:MM:SS: al pasar el mouse muestra '>' con la duración
    desarrollada y al pulsar alterna el panel de ejecuciones."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hours = self._minutes = self._seconds = 0
        self._hover = False
        self._refresh()

    def set_elapsed(self, hours, minutes, seconds):
        self._hours, self._minutes, self._seconds = hours, minutes, seconds
        self._refresh()

    def enterEvent(self, event):
        self._hover = True
        self._refresh()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self._refresh()
        super().leaveEvent(event)

    @staticmethod
    def _unit(value, singular, plural):
        return f"{value} {singular if value == 1 else plural}"

    def _compact(self):
        return f"{self._hours:02d}:{self._minutes:02d}:{self._seconds:02d}"

    def _verbose(self):
        return (f"{self._unit(self._hours, 'hora', 'horas')}, "
                f"{self._unit(self._minutes, 'minuto', 'minutos')}, "
                f"{self._unit(self._seconds, 'segundo', 'segundos')}")

    def _refresh(self):
        self.setText(f"> {self._verbose()}" if self._hover else self._compact())


def create_compact_toolbar(title):
    toolbar = QToolBar(title)
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QSize(14, 14))
    toolbar.setStyleSheet("""
        QToolBar { spacing: 2px; padding: 1px; border: 0; }
        QToolButton, QPushButton { padding: 3px 6px; border: 0;
                                  border-radius: 2px; font-size: 11px; }
        QToolButton:hover, QPushButton:hover { background: #505050; color: white; }
        QToolButton:checked { background: #0078d4; color: white; }
        QLineEdit { padding: 2px 4px; font-size: 11px; }
    """)
    return toolbar


def add_toolbar_spacer(toolbar):
    spacer = QWidget()
    spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    toolbar.addWidget(spacer)


def dropdown_button_style(selector):
    """Botones con flecha: cara tintada y aire a la derecha para el indicador."""
    return (
        f"{selector} {{ background: #eef3f8; border: 1px solid #c8d0d8; "
        f"border-radius: 4px; color: #243746; font-weight: bold; padding: 4px 8px; "
        f"padding-right: 22px; }} "
        f"{selector}:hover {{ background: #dbe7f3; }} "
        f"{selector}:pressed {{ background: #c9d9ea; }}")


def add_toolbar_menu(toolbar, text, menu):
    button = QToolButton(toolbar)
    button.setText(text)
    button.setMenu(menu)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setStyleSheet(dropdown_button_style("QToolButton"))
    toolbar.addWidget(button)
    return button


def bind_shortcut(widget, key, callback):
    sequence = QKeySequence(key)
    shortcut = QShortcut(sequence, widget)
    shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    shortcut.activated.connect(callback)


class QuerySessionTab(QWidget):
    """Una sesion de trabajo: editor (S3-S5) + resultados (S6-S8) + historial (S9).

    Cada pestana es independiente: su propio SQL, ejecuciones, resultados,
    capturas y panel de historial. Los servicios globales (conexion, arboles,
    configuracion, auditoria) viven en la app y se alcanzan por ``self._app``.
    """
    def __init__(self, app):
        super().__init__()
        self._app = app
        self.tab_name = ""
        self._autosave_enabled = False
        self.results_mode = "table"
        self.current_file = None
        self.file_position_cache = {}
        self._dirty_files = []
        self.query_process = None
        self._last_duration = None
        self._query_started_wall = None
        self._query_ended_wall = None
        self._query_context = {}
        self._result_context = None
        self._last_transitions = None
        self.messages_mode = "live"
        self.messages_stage = None
        self._stages_follow = False
        self.editor_process = None
        self.export_process = None
        self.page_process = None
        self.history_process = None
        self.cleanup_process = None
        self._close_after_document = False
        self._close_after_query = False
        self._disk_path = None
        self._disk_context = None
        self._disk_generation = 0
        self._disk_start = 0
        self._disk_end = 0
        self._disk_history = []
        self._disk_rows = 0
        self._disk_state = ""
        self._disk_pending_reason = None
        self.query_timer = QTimer(self)
        self.query_timer.setSingleShot(True)
        self.query_timer.timeout.connect(self.on_query_timeout)
        self._query_output = bytearray()
        self._query_errors = bytearray()
        self._query_stop_reason = ""
        self._result_sets = []
        self._result_context = None
        self._executed_sql = ""
        self._executed_sql_source = None
        self.saved_executions = []
        self._saved_seq = 0
        self._stage_status = ["idle"] * len(self.STAGE_DEFS)
        self._stage_start = [None] * len(self.STAGE_DEFS)
        self._stage_end = [None] * len(self.STAGE_DEFS)
        self._stages_total_start = None
        self._stages_total_end = None
        self._stage_outcome = None
        self._elapsed_color_index = 0
        self._elapsed_last_second = -1
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(200)
        self.elapsed_timer.timeout.connect(self.update_elapsed_time)
        self._build_ui()

    @property
    def current_connection(self):
        for collection in self._app.collections:
            if self in collection.tabs:
                return collection.connection
        return self._app.current_connection

    @property
    def config(self):
        return self._app.config

    @property
    def audit(self):
        return self._app.audit

    def is_busy(self):
        """True si hay una consulta o lectura auxiliar en curso."""
        return any(process is not None for process in (
            self.query_process, self.page_process, self.export_process,
            self.history_process, self.editor_process, self.cleanup_process))

    def is_modified(self):
        """True si el SQL fue editado sin guardar (o el script en memoria no está vacío)."""
        if self.current_file:
            return self.current_file in self._dirty_files
        return bool(self.query_editor.toPlainText().strip())

    def is_reusable(self):
        """Una pestaña se reutiliza si no ejecuta nada ni fue modificada."""
        return not self.is_busy() and not self.is_modified()

    WORKER_ATTRS = ("query_process", "page_process", "export_process",
                    "history_process", "editor_process", "cleanup_process")

    def shutdown_workers(self):
        """Detener workers vivos antes de destruir la pestaña.

        Destruir un tab con un QProcess en curso provoca slots sobre objetos
        ya borrados y PyQt6 lo convierte en abort. Se mata primero (su
        `finished` corre con la pestaña aún viva) y luego se libera la ref.
        """
        for attribute in self.WORKER_ATTRS:
            try:
                process = getattr(self, attribute, None)
            except RuntimeError:
                process = None
            if process is None:
                continue
            try:
                alive = process.state() != QProcess.ProcessState.NotRunning
            except RuntimeError:
                alive = False
            if alive:
                try:
                    process.kill()
                except RuntimeError:
                    pass
            try:
                if getattr(self, attribute, None) is process:
                    setattr(self, attribute, None)
            except RuntimeError:
                pass
        for timer in (getattr(self, "query_timer", None),
                      getattr(self, "elapsed_timer", None)):
            try:
                if timer is not None:
                    timer.stop()
            except RuntimeError:
                pass

    def _refresh_title(self):
        """Título con marca: ▶ en ejecución, ● modificado sin guardar."""
        if self.is_busy():
            suffix = " ▶"
        elif self.is_modified():
            suffix = " ●"
        else:
            suffix = ""
        index = self._app.session_tabs.indexOf(self)
        if index >= 0:
            self._app.session_tabs.setTabText(index, self.tab_name + suffix)

    def load_file_into_tab(self, file_path):
        """Cargar un SQL en esta misma pestaña (reutilización)."""
        target = str(Path(file_path))
        with open(target, 'r', encoding='utf-8') as handle:
            content = handle.read()
        self.current_file = target
        self.query_editor.setPlainText(content)
        if target in self._dirty_files:
            self._dirty_files.remove(target)
        self.tab_name = Path(target).name
        self._apply_autosave_default()
        self._refresh_title()
        self._app._refresh_window_title()
        self.log_message(f"📄 Abierto: {Path(target).parent.name}/{Path(target).name}")

    def _build_ui(self):
        # ===== QUERY EDITOR SECTION =====
        editor_section = QWidget()
        editor_layout = QVBoxLayout(editor_section)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(0)

        self.editor_toolbar = create_compact_toolbar("SQL")
        self.execute_btn = QPushButton("▶ RUN")
        self.execute_btn.setToolTip("Ejecutar script completo (Cmd+Enter)")
        self.execute_btn.clicked.connect(self.execute_query)
        self.editor_toolbar.addWidget(self.execute_btn)
        self.plan_btn = QPushButton("📋 PLAN")
        self.plan_btn.setToolTip("Plan estimado sin ejecutar (clic) · Plan real con estadísticas (▼)")
        self.plan_btn.setStyleSheet(dropdown_button_style("QPushButton"))
        self.plan_btn.clicked.connect(lambda: self.execute_plan("estimated"))
        plan_menu = QMenu(self)
        plan_menu.addAction("Plan estimado (sin ejecutar la consulta)",
                            lambda: self.execute_plan("estimated"))
        plan_menu.addAction("Plan real + estadísticas (ejecuta la consulta)",
                            lambda: self.execute_plan("actual"))
        self.plan_btn.setMenu(plan_menu)
        self.editor_toolbar.addWidget(self.plan_btn)
        self.cancel_btn = QPushButton("Cancelar")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_query)
        self.editor_toolbar.addWidget(self.cancel_btn)
        self.editor_toolbar.addSeparator()
        self.editor_toolbar.addAction("Format", self.format_query)
        self.editor_toolbar.addAction("Buscar", self.open_editor_search)
        self.editor_toolbar.addAction("Analizar", self.analyze_current_query)
        editor_menu = QMenu(self)
        editor_menu.addAction("Cargar a disco...", self.capture_query_to_disk)
        editor_menu.addAction("Abrir captura de disco...", self.open_disk_capture)
        editor_menu.addAction("Validate", self.validate_query)
        editor_menu.addAction("Clear Query", self.clear_query)
        editor_menu.addSeparator()
        editor_menu.addAction("Comentar/Descomentar (Ctrl+/)",
                              lambda checked=False: self.query_editor.toggle_comment())
        editor_menu.addAction("Duplicar línea (Ctrl+Mayús+D)",
                              lambda checked=False: self.query_editor.duplicate_lines())
        editor_menu.addAction("Eliminar línea (Ctrl+Mayús+K)",
                              lambda checked=False: self.query_editor.delete_lines())
        self.history_toggle = editor_menu.addAction("Mostrar ejecuciones")
        self.history_toggle.setCheckable(True)
        self.history_toggle.setChecked(True)
        self.history_toggle.toggled.connect(self.set_history_visible)
        add_toolbar_menu(self.editor_toolbar, "Más", editor_menu)
        self.editor_toolbar.addSeparator()
        self.save_btn = QPushButton("Guardar")
        self.save_btn.setToolTip("Guardar el script (Cmd+S): en el archivo actual, en un proyecto o en disco")
        self.save_btn.clicked.connect(self.save_script)
        self.save_btn.setStyleSheet(
            "QPushButton { background: #e8f5e9; border: 1px solid #2e7d32; "
            "border-radius: 4px; color: #1b5e20; font-weight: bold; padding: 4px 10px; } "
            "QPushButton:hover { background: #c8e6c9; } "
            "QPushButton:pressed { background: #a5d6a7; }")
        self.editor_toolbar.addWidget(self.save_btn)
        self.autosave_toggle = QToolButton()
        self.autosave_toggle.setText("Auto")
        self.autosave_toggle.setCheckable(True)
        self.autosave_toggle.setChecked(False)
        self.autosave_toggle.setToolTip("Auto-guardado de este script (por defecto apagado fuera de proyectos)")
        self.autosave_toggle.toggled.connect(self.set_autosave_enabled)
        self.autosave_toggle.setStyleSheet(
            "QToolButton { background: #e8f5e9; border: 1px solid #2e7d32; "
            "border-radius: 4px; color: #1b5e20; padding: 4px 8px; } "
            "QToolButton:hover { background: #c8e6c9; } "
            "QToolButton:checked { background: #2e7d32; color: #ffffff; font-weight: bold; }")
        self.editor_toolbar.addWidget(self.autosave_toggle)
        bind_shortcut(self, QKeySequence.StandardKey.Save, self.save_script)
        self.protected_warning_button = QToolButton()
        self.protected_warning_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning))
        self.protected_warning_button.setToolTip(
            "Modo protegido: sin captura ni historial. Pulsa para autorizar la ejecución.")
        self.protected_warning_button.setAccessibleName("Advertencia de ejecucion protegida")
        self.protected_warning_button.clicked.connect(self.authorize_protected_script)
        self.protected_warning_action = self.editor_toolbar.addWidget(self.protected_warning_button)
        self.protected_warning_action.setVisible(False)
        stored_mode = self.config.get("settings.protected_mode", True)
        self.protected_enabled = stored_mode if isinstance(stored_mode, bool) else True
        self.protected_toggle = QToolButton()
        self.protected_toggle.setCheckable(True)
        self.protected_toggle.setChecked(self.protected_enabled)
        self.protected_toggle.toggled.connect(self.set_protected_enabled)
        self._refresh_protected_toggle()
        self.editor_toolbar.addWidget(self.protected_toggle)
        add_toolbar_spacer(self.editor_toolbar)
        self.elapsed_label = ElapsedLabel()
        elapsed_font = QFont("Monaco", 14)
        elapsed_font.setBold(True)
        self.elapsed_label.setFont(elapsed_font)
        self.elapsed_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.elapsed_label.setToolTip("Clic para mostrar/ocultar el panel de ejecuciones")
        self.elapsed_label.clicked.connect(self.toggle_history_from_elapsed)
        self._elapsed_color_index = 0
        self._elapsed_last_second = -1
        self._set_elapsed_frame("#9e9e9e")
        self.editor_toolbar.addWidget(self.elapsed_label)
        self.policy_label = QLabel()
        self.policy_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.editor_toolbar.addWidget(self.policy_label)
        self.loading_label = QLabel("⏳")
        self.loading_label.setStyleSheet("color: #FF9800; font-size: 14px;")
        self.loading_label.setVisible(False)
        self.editor_toolbar.addWidget(self.loading_label)
        self.metadata_label = QLabel("Cargando objetos...")
        self.metadata_label.setVisible(False)
        self.editor_toolbar.addWidget(self.metadata_label)
        editor_layout.addWidget(self.editor_toolbar)

        self.editor_find_panel = QWidget()
        find_panel_layout = QVBoxLayout(self.editor_find_panel)
        find_panel_layout.setContentsMargins(0, 0, 0, 0)
        find_panel_layout.setSpacing(0)
        find_row = QWidget()
        find_layout = QHBoxLayout(find_row)
        find_layout.setContentsMargins(4, 2, 4, 2)
        self.replace_toggle_btn = QToolButton()
        self.replace_toggle_btn.setText(">")
        self.replace_toggle_btn.setToolTip("Mostrar reemplazar")
        self.replace_toggle_btn.clicked.connect(self.toggle_replace_row)
        find_layout.addWidget(self.replace_toggle_btn)
        self.editor_find_input = QLineEdit()
        self.editor_find_input.setPlaceholderText("Buscar en SQL...")
        self.editor_find_input.setClearButtonEnabled(True)
        find_layout.addWidget(self.editor_find_input, 1)
        self.editor_find_status = QLabel()
        find_layout.addWidget(self.editor_find_status)
        for label, callback in (
            ("↑", lambda: self.find_in_editor(True)),
            ("↓", self.find_in_editor),
            ("×", self.close_editor_search),
        ):
            button = QToolButton()
            button.setText(label)
            button.setToolTip({"↑": "Anterior (Shift+Enter)", "↓": "Siguiente (Enter)",
                               "×": "Cerrar búsqueda (Esc)"}[label])
            button.clicked.connect(lambda checked=False, callback=callback: callback())
            find_layout.addWidget(button)
        find_panel_layout.addWidget(find_row)
        self.editor_replace_row = QWidget()
        replace_layout = QHBoxLayout(self.editor_replace_row)
        replace_layout.setContentsMargins(4, 2, 4, 2)
        replace_label = QLabel("Reemplazar:")
        replace_layout.addWidget(replace_label)
        self.editor_replace_input = QLineEdit()
        self.editor_replace_input.setPlaceholderText("Reemplazo...")
        self.editor_replace_input.setClearButtonEnabled(True)
        replace_layout.addWidget(self.editor_replace_input, 1)
        self.replace_one_btn = QPushButton("Reemplazar")
        self.replace_one_btn.setToolTip("Reemplaza la coincidencia actual y pasa a la siguiente")
        self.replace_one_btn.clicked.connect(self.replace_current_in_editor)
        replace_layout.addWidget(self.replace_one_btn)
        self.replace_all_btn = QPushButton("Todo")
        self.replace_all_btn.setToolTip("Reemplaza todas las coincidencias")
        self.replace_all_btn.clicked.connect(self.replace_all_in_editor)
        replace_layout.addWidget(self.replace_all_btn)
        find_panel_layout.addWidget(self.editor_replace_row)
        self.editor_replace_row.hide()
        editor_layout.addWidget(self.editor_find_panel)
        self.editor_find_panel.hide()
        
        self.query_editor = SqlEditor()
        self.query_editor.setFont(QFont("Monaco", 11))
        self.query_editor.setStyleSheet("QPlainTextEdit { border: 1px solid #555; background: #1e1e1e; color: #d4d4d4; }")
        self.query_editor.setPlaceholderText("Enter your SQL query here... (Cmd+Enter to execute)")
        self.query_editor.textChanged.connect(self.mark_file_dirty)  # Auto-save trigger
        self.query_editor.textChanged.connect(self._hide_protected_warning)
        self.query_editor.selectionChanged.connect(self.update_run_scope)
        editor_layout.addWidget(self.query_editor)
        self.editor_find_timer = QTimer(self)
        self.editor_find_timer.setSingleShot(True)
        self.editor_find_timer.setInterval(200)
        self.editor_find_timer.timeout.connect(self.find_in_editor)
        self.editor_find_input.textChanged.connect(lambda text: self.editor_find_timer.start())
        self.editor_find_input.returnPressed.connect(self.find_in_editor)
        self.editor_replace_input.returnPressed.connect(self.replace_current_in_editor)
        self.query_editor.textChanged.connect(self.refresh_editor_search_status)
        bind_shortcut(editor_section, QKeySequence.StandardKey.Find, self.open_editor_search)
        bind_shortcut(editor_section, "Ctrl+/", self.query_editor.toggle_comment)
        bind_shortcut(editor_section, "Ctrl+Shift+D", self.query_editor.duplicate_lines)
        bind_shortcut(editor_section, "Ctrl+Shift+K", self.query_editor.delete_lines)
        bind_shortcut(self.editor_find_input, "Shift+Return", lambda: self.find_in_editor(True))
        bind_shortcut(self.editor_find_panel, "Esc", self.close_editor_search)
        bind_shortcut(editor_section, "Ctrl+Return", self.execute_query)
        
        # ===== RESULTS SECTION =====
        results_section = QWidget()
        results_layout = QVBoxLayout(results_section)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.setSpacing(0)
        self.results_toolbar = create_compact_toolbar("Resultados")
        self.result_view_actions = QActionGroup(self)
        for index, title in enumerate(("Results", "Messages", "Log", "Plan")):
            action = self.results_toolbar.addAction(title)
            action.setCheckable(True)
            self.result_view_actions.addAction(action)
            action.triggered.connect(lambda checked, index=index: self.result_tabs.setCurrentIndex(index))
        self.result_view_actions.actions()[0].setChecked(True)
        self.results_toolbar.addSeparator()
        export_menu = QMenu(self)
        for kind in ("csv", "json", "xlsx"):
            export_menu.addAction(f"Vista previa (.{kind})",
                                 lambda checked=False, kind=kind: self.export_results(kind))
        sets_menu = QMenu("Por conjunto (vista previa)", self)
        for kind in ("csv", "json", "xlsx"):
            sets_menu.addAction(f"Carpeta .{kind}",
                                lambda checked=False, kind=kind: self.export_sets(kind))
        export_menu.addMenu(sets_menu)
        full_menu = QMenu("Todo (completo)", self)
        for kind in ("csv", "json", "xlsx"):
            full_menu.addAction(f"Completo .{kind}",
                                lambda checked=False, kind=kind: self.export_full(kind))
        export_menu.addMenu(full_menu)
        export_menu.addSeparator()
        export_menu.addAction("Paquete completo (.zip)", self.export_bundle)
        export_menu.addAction("Reporte (.html)", self.export_html_report)
        add_toolbar_menu(self.results_toolbar, "Download", export_menu)
        self.copy_button = QToolButton()
        self.copy_button.setText("Copy")
        self.copy_button.setToolTip("Copiar la selección (o todo con cabecera si no hay selección)")
        self.copy_button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.copy_button.clicked.connect(lambda checked=False: self.copy_results("auto"))
        self.copy_button.setStyleSheet(dropdown_button_style("QToolButton"))
        copy_menu = QMenu(self)
        copy_menu.addAction("Copiar con cabecera",
                            lambda checked=False: self.copy_results("header"))
        copy_menu.addAction("Copiar sin cabecera",
                            lambda checked=False: self.copy_results("plain"))
        copy_menu.addAction("Copiar todo",
                            lambda checked=False: self.copy_results("all"))
        self.copy_button.setMenu(copy_menu)
        self.results_toolbar.addWidget(self.copy_button)
        sql_view_action = self.results_toolbar.addAction("SQL")
        sql_view_action.setCheckable(True)
        sql_view_action.setToolTip("Ver el SQL enviado al servidor para el resultado actual (solo lectura)")
        self.result_view_actions.addAction(sql_view_action)
        sql_view_action.triggered.connect(lambda checked=False: self.result_tabs.setCurrentIndex(4))
        self.count_btn = self.results_toolbar.addAction("Total...", self.count_results)
        self.count_btn.setToolTip("Calcular total con una consulta independiente")
        self.count_btn.setEnabled(False)
        self.results_toolbar.addAction("Limpiar", self.clear_results)
        self.disk_previous = self.results_toolbar.addAction("◀", self.previous_disk_page)
        self.disk_previous.setToolTip("Pagina anterior de la captura en disco")
        self.disk_page_spin = QSpinBox()
        self.disk_page_spin.setRange(1, 1)
        self.disk_page_spin.setPrefix("Pag. ")
        self.disk_page_spin.setKeyboardTracking(False)
        self.disk_page_spin.setToolTip("Escribe la pagina y pulsa Enter para ir directamente")
        self.disk_page_spin.setFixedWidth(125)
        self.disk_page_action = self.results_toolbar.addWidget(self.disk_page_spin)
        self.disk_page_spin.editingFinished.connect(self.go_to_disk_page)
        self.disk_page_total = QLabel("/ 1")
        self.disk_total_action = self.results_toolbar.addWidget(self.disk_page_total)
        self.disk_next = self.results_toolbar.addAction("▶", self.next_disk_page)
        self.disk_next.setToolTip("Pagina siguiente de la captura en disco")
        self.disk_page_size = QSpinBox()
        self.disk_page_size.setRange(1, 10000)
        self.disk_page_size.setValue(500)
        self.disk_page_size.setPrefix("Filas: ")
        self.disk_page_size.setKeyboardTracking(False)
        self.disk_page_size.setToolTip(
            "Registros solicitados por pagina (1-10000). "
            "Siempre se mantienen los limites de 50.000 celdas y 8 MiB.")
        self.disk_size_action = self.results_toolbar.addWidget(self.disk_page_size)
        self.disk_page_size.editingFinished.connect(self.change_disk_page_size)
        self._disk_effective_page_size = 500
        self._disk_requested_page_size = 500
        self.disk_refresh = self.results_toolbar.addAction("Actualizar", lambda: self.refresh_disk_page())
        for action in (self.disk_previous, self.disk_next, self.disk_refresh,
                       self.disk_page_action, self.disk_total_action, self.disk_size_action):
            action.setVisible(False)
        add_toolbar_spacer(self.results_toolbar)
        self.results_find_input = QLineEdit()
        self.results_find_input.setPlaceholderText("Buscar en resultados...")
        self.results_find_input.setToolTip("Búsqueda literal en la grilla seleccionada; solo filas cargadas")
        self.results_find_input.setFixedWidth(165)
        self.results_find_input.setClearButtonEnabled(True)
        self.results_toolbar.addWidget(self.results_find_input)
        self.results_find_previous = self.results_toolbar.addAction("↑", lambda: self.search_results(True))
        self.results_find_previous.setToolTip("Coincidencia anterior")
        self.results_find_next = self.results_toolbar.addAction("↓", self.search_results)
        self.results_find_next.setToolTip("Coincidencia siguiente")
        self.results_find_status = QLabel()
        self.results_find_status.setMinimumWidth(85)
        self.results_toolbar.addWidget(self.results_find_status)
        results_layout.addWidget(self.results_toolbar)
        self.results_find_timer = QTimer(self)
        self.results_find_timer.setSingleShot(True)
        self.results_find_timer.setInterval(200)
        self.results_find_timer.timeout.connect(lambda: self.search_results(reset=True))
        self.results_scan_timer = QTimer(self)
        self.results_scan_timer.setSingleShot(True)
        self.results_scan_timer.timeout.connect(self.scan_result_search)
        self._result_search = None
        self.results_find_input.textChanged.connect(self.schedule_result_search)
        self.results_find_input.returnPressed.connect(self.search_results)
        bind_shortcut(self.results_find_input, "Shift+Return", lambda: self.search_results(True))
        bind_shortcut(results_section, QKeySequence.StandardKey.Find,
                           self.results_find_input.setFocus)

        self.results_notice = QLabel("Vista previa: maximo 1.000 filas y 8 MiB.")
        self.results_notice.setWordWrap(True)
        self.results_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.results_notice.setStyleSheet("QLabel { padding: 2px 4px; font-size: 11px; }")
        self.result_tabs = QTabWidget()
        self.result_tabs.setDocumentMode(True)
        self.result_tabs.tabBar().hide()
        self.result_grids = QTabWidget()
        self.result_grids.setDocumentMode(True)
        self.result_grids.tabBar().hide()
        self.result_tabs.addTab(self.result_grids, "Results")
        self.result_grids.currentChanged.connect(self.activate_result)
        self.result_grids.tabBar().tabBarDoubleClicked.connect(
            lambda index: self.show_result_origin() if index >= 0 else None)
        self.results_table, self.results_model = self.create_result_grid([], [])
        self.result_grids.addTab(self.results_table, "R1 (0)")
        results_layout.addWidget(self.result_tabs, 1)
        
        # Results text
        self.results_text = QTextEdit()
        self.results_text.setReadOnly(True)
        self.results_text.setFont(QFont("Monaco", 10))
        self.results_text.setStyleSheet("QTextEdit { border: 1px solid #ccc; }")
        self.result_tabs.addTab(self.results_text, "Messages")
        
        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 0, 0, 0)
        footer_row.setSpacing(4)
        footer_row.addWidget(self.results_notice, 1)
        self.footer_expand_btn = QToolButton()
        self.footer_expand_btn.setText("⤢")
        self.footer_expand_btn.setToolTip("Ampliar pie de resultados (ver detalle completo)")
        self.footer_expand_btn.clicked.connect(self.show_footer_details)
        footer_row.addWidget(self.footer_expand_btn)
        results_layout.addLayout(footer_row)

        # ===== RESIZABLE SPLITTER: EDITOR vs RESULTS =====
        vertical_splitter = QSplitter(Qt.Orientation.Vertical)
        vertical_splitter.addWidget(editor_section)
        vertical_splitter.addWidget(results_section)
        vertical_splitter.setSizes([280, 420])
        vertical_splitter.setCollapsible(0, False)
        vertical_splitter.setCollapsible(1, False)
        
        
        # Messages log
        self.messages_log = QTextEdit()
        self.messages_log.setReadOnly(True)
        self.messages_log.document().setMaximumBlockCount(1000)
        self.messages_log.setFont(QFont("Monaco", 9))
        self.messages_log.setStyleSheet("QTextEdit { border: 1px solid #1976d2; background-color: #e3f2fd; color: #0d47a1; font-weight: bold; padding: 5px; }")
        self.result_tabs.addTab(self.messages_log, "Log")
        self.plan_widget = PlanWidget()
        self.result_tabs.addTab(self.plan_widget, "Plan")
        self.executed_sql_tab = QWidget()
        sql_tab_layout = QVBoxLayout(self.executed_sql_tab)
        sql_tab_layout.setContentsMargins(0, 0, 0, 0)
        sql_tab_layout.setSpacing(0)
        self.executed_sql_view = QPlainTextEdit()
        self.executed_sql_view.setReadOnly(True)
        self.executed_sql_view.setFont(QFont("Monaco", 10))
        self.executed_sql_view.setStyleSheet("QPlainTextEdit { border: 1px solid #ccc; }")
        self.executed_sql_view.setPlaceholderText(
            "Sin SQL ejecutado. Ejecuta una consulta para ver aquí lo enviado al servidor.")
        sql_tab_layout.addWidget(self.executed_sql_view, 1)
        sql_footer = QWidget()
        sql_footer_layout = QHBoxLayout(sql_footer)
        sql_footer_layout.setContentsMargins(4, 4, 4, 4)
        self.executed_sql_info = QLabel("Sin SQL ejecutado.")
        self.executed_sql_info.setWordWrap(True)
        self.executed_sql_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.executed_sql_info.setStyleSheet("QLabel { padding: 2px 4px; font-size: 11px; }")
        sql_footer_layout.addWidget(self.executed_sql_info, 1)
        self.executed_sql_copy_btn = QPushButton("Copiar SQL")
        self.executed_sql_copy_btn.setToolTip("Copiar al portapapeles el SQL mostrado (solo lectura)")
        self.executed_sql_copy_btn.clicked.connect(self.copy_executed_sql)
        sql_footer_layout.addWidget(self.executed_sql_copy_btn)
        self.goto_origin_btn = QPushButton("Ir a origen")
        self.goto_origin_btn.setToolTip("Abrir en el panel de ejecución el archivo del que salió este SQL")
        self.goto_origin_btn.clicked.connect(self.goto_sql_origin)
        sql_footer_layout.addWidget(self.goto_origin_btn)
        sql_tab_layout.addWidget(sql_footer)
        self.result_tabs.addTab(self.executed_sql_tab, "SQL")
        self.result_tabs.currentChanged.connect(self.on_result_view_changed)
        self._app.database_tree.loadingChanged.connect(self.metadata_label.setVisible)
        self._app.database_tree.message.connect(self.log_message)
        self.history_panel = QWidget()
        self.history_panel.setMinimumWidth(0)
        self.history_panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        history_layout = QVBoxLayout(self.history_panel)
        history_layout.setContentsMargins(5, 5, 5, 5)
        stages_heading = QHBoxLayout()
        self.stages_follow_btn = QPushButton("ETAPAS")
        self.stages_follow_btn.setFlat(True)
        self.stages_follow_btn.setCheckable(True)
        self.stages_follow_btn.setStyleSheet(
            "QPushButton { text-align: left; font-weight: bold; border: none; padding: 0; }"
            "QPushButton:hover { text-decoration: underline; }")
        self.stages_follow_btn.setToolTip(
            "Seguimiento automático: muestra el log de cada etapa y al terminar vuelve a mensajes")
        self.stages_follow_btn.toggled.connect(self.set_stages_follow)
        stages_heading.addWidget(self.stages_follow_btn)
        self.stages_total = QLabel("Sin ejecución.")
        self.stages_total.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        stages_heading.addWidget(self.stages_total, 1)
        history_layout.addLayout(stages_heading)
        self.stages_row = QHBoxLayout()
        self.stages_row.setContentsMargins(0, 0, 0, 0)
        self.stages_row.setSpacing(0)
        self.stage_chips = []
        for definition in self.STAGE_DEFS:
            chip = QLabel()
            chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chip.setWordWrap(True)
            chip.setMinimumWidth(40)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.installEventFilter(self)
            self.stages_row.addWidget(chip, 1)
            self.stage_chips.append(chip)
        self._refresh_stage_tips()
        history_layout.addLayout(self.stages_row)
        messages_heading = QHBoxLayout()
        self.messages_title_btn = QPushButton("MENSAJES SISTEMA")
        self.messages_title_btn.setFlat(True)
        self.messages_title_btn.setStyleSheet(
            "QPushButton { text-align: left; font-weight: bold; border: none; padding: 0; }"
            "QPushButton:hover { text-decoration: underline; }")
        self.messages_title_btn.setToolTip("Volver a los mensajes en vivo")
        self.messages_title_btn.clicked.connect(self.show_live_messages)
        messages_heading.addWidget(self.messages_title_btn)
        clear_messages_btn = QPushButton("Limpiar")
        clear_messages_btn.setToolTip("Limpiar la lista de mensajes del sistema")
        clear_messages_btn.clicked.connect(self.clear_app_messages)
        messages_heading.addWidget(clear_messages_btn)
        history_layout.addLayout(messages_heading)
        self.app_messages_list = QListWidget()
        self.app_messages_list.setToolTip("Mensajes del sistema en orden de aparición")
        history_layout.addWidget(self.app_messages_list, 1)
        history_layout.addWidget(QLabel("EJECUCIONES"))
        saved_buttons = QHBoxLayout()
        saved_buttons.setContentsMargins(0, 0, 0, 0)
        self.save_result_btn = QPushButton("Guardar Resultado")
        self.save_result_btn.setToolTip(
            "Guardar los resultados actuales de esta pestaña (resultados, mensajes, log y plan)")
        self.save_result_btn.clicked.connect(self.save_current_result)
        saved_buttons.addWidget(self.save_result_btn, 1)
        self.delete_saved_btn = QPushButton("Eliminar")
        self.delete_saved_btn.setToolTip("Eliminar el resultado guardado seleccionado")
        self.delete_saved_btn.clicked.connect(self.delete_saved_execution)
        self.delete_saved_btn.setEnabled(False)
        saved_buttons.addWidget(self.delete_saved_btn)
        history_layout.addLayout(saved_buttons)
        self.execution_list = QListWidget()
        self.execution_list.setToolTip(
            "Resultados guardados de esta pestaña (doble clic para cargarlos en la vista)")
        self.execution_list.itemDoubleClicked.connect(self.open_saved_execution)
        self.execution_list.currentItemChanged.connect(self.show_saved_metadata)
        history_layout.addWidget(self.execution_list, 1)
        self.execution_metadata = QLabel("Sin resultados guardados. Usa Guardar Resultado tras una ejecución.")
        self.execution_metadata.setWordWrap(True)
        self.execution_metadata.setTextFormat(Qt.TextFormat.PlainText)
        self.execution_metadata.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        history_layout.addWidget(self.execution_metadata)
        self.content_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.content_splitter.addWidget(vertical_splitter)
        self.content_splitter.addWidget(self.history_panel)
        self.content_splitter.setHandleWidth(7)
        self.content_splitter.setCollapsible(0, False)
        self.content_splitter.setCollapsible(1, True)
        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setSizes([1050, 250])
        self._history_panel_width = 250
        self.content_splitter.splitterMoved.connect(self.sync_history_visibility)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.addWidget(self.content_splitter)
        self.update_run_scope()
        self._render_stages()
        QTimer.singleShot(0, self.refresh_saved_list)
    def mark_file_dirty(self):
        """Marcar archivo como modificado y guardar posición"""
        if self.current_file and self.current_file not in self._dirty_files:
            self._dirty_files.append(self.current_file)
            self._refresh_title()
        elif not self.current_file:
            self._refresh_title()
    
    def _is_project_file(self):
        """True si el archivo actual vive dentro del área de proyectos."""
        if not self.current_file:
            return False
        try:
            return bool(self._app.projects_tree._is_inside_projects(self.current_file))
        except (AttributeError, OSError, ValueError):
            return False

    def _wants_autosave(self):
        """Solo se auto-guarda con el check activado (proyectos lo activan solos)."""
        return bool(self._autosave_enabled) and bool(self.current_file)

    def set_autosave_enabled(self, enabled):
        """Check Auto: activar o pausar el auto-guardado de este script."""
        self._autosave_enabled = bool(enabled)
        self._sync_autosave_toggle()
        state = "activado" if self._autosave_enabled else "pausado"
        self.log_message(f"Auto-guardado {state} para esta pestaña.")

    def _sync_autosave_toggle(self):
        if getattr(self, "autosave_toggle", None) is None:
            return
        self.autosave_toggle.blockSignals(True)
        self.autosave_toggle.setChecked(bool(self._autosave_enabled))
        self.autosave_toggle.blockSignals(False)

    def _apply_autosave_default(self):
        """Al abrir o guardar: proyectos lo activan, disco lo deja apagado."""
        self._autosave_enabled = self._is_project_file()
        self._sync_autosave_toggle()

    def perform_auto_save(self):
        """Guardar archivos marcados como dirty"""
        if self._dirty_files:
            for file_path in self._dirty_files[:]:
                if os.path.exists(file_path):
                    try:
                        content = self.query_editor.toPlainText()
                        with open(file_path, 'w', encoding='utf-8') as f:
                            f.write(content)
                        # Remover de la lista de dirty files
                        self._dirty_files.remove(file_path)
                    except Exception as e:
                        logging.error(f"Error auto-saving {file_path}: {e}")
            self._refresh_title()

    def save_script(self):
        """Guardar el script: en su archivo, en un proyecto o en disco (Cmd+S)."""
        content = self.query_editor.toPlainText()
        if self.current_file and os.path.isfile(self.current_file):
            try:
                with open(self.current_file, 'w', encoding='utf-8') as handle:
                    handle.write(content)
            except OSError as error:
                self.log_message(f"❌ No se pudo guardar: {error}")
                return
            if self.current_file in self._dirty_files:
                self._dirty_files.remove(self.current_file)
            self._refresh_title()
            self.log_message(f"💾 Guardado: {Path(self.current_file).parent.name}/"
                             f"{Path(self.current_file).name}")
            return
        if not content.strip():
            self.log_message("Sin contenido para guardar.")
            return
        destination, ok = QInputDialog.getItem(
            self, "Guardar script", "Destino:",
            ["Guardar en proyecto...", "Exportar a disco (.sql)..."],
            0, False)
        if not ok:
            return
        if destination.startswith("Guardar en proyecto"):
            self._save_script_to_project(content)
        else:
            self._save_script_to_disk(content)

    def _save_script_to_project(self, content):
        """Guardar el script nuevo dentro de una carpeta de proyecto."""
        tree = self._app.projects_tree
        target = None
        for item in tree.selectedItems():
            candidate = tree.project_item_of(item)
            data = candidate.data(0, Qt.ItemDataRole.UserRole) if candidate else None
            if data and data[0] == "project":
                target = candidate
                break
        if target is None:
            names, items = [], []
            for index in range(tree.topLevelItemCount()):
                project = tree.topLevelItem(index)
                data = project.data(0, Qt.ItemDataRole.UserRole) or (None, None)
                if data[0] == "project":
                    names.append(project.text(0)[2:] if project.text(0).startswith("📁 ") else project.text(0))
                    items.append(project)
            if not items:
                self.log_message("❌ No hay carpetas de proyecto; crea una primero.")
                return
            chosen, ok = QInputDialog.getItem(self, "Guardar en proyecto",
                                              "Carpeta:", names, 0, False)
            if not ok:
                return
            target = items[names.index(chosen)]
        filename, ok = QInputDialog.getText(self, "Guardar en proyecto",
                                            "Nombre del archivo (.sql):",
                                            text=self.tab_name + ".sql")
        if not ok:
            return
        try:
            path, created = tree.create_sql_file(target, filename)
        except (ValueError, OSError) as error:
            self.log_message(f"❌ No se pudo guardar en el proyecto: {error}")
            return
        try:
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(content)
        except OSError as error:
            self.log_message(f"❌ No se pudo guardar: {error}")
            return
        self.current_file = path
        self.tab_name = Path(path).name
        self._autosave_enabled = True
        self._sync_autosave_toggle()
        self._refresh_title()
        self._app._refresh_window_title()
        self._app._select_project_item(path)
        verb = "creado y guardado" if created else "guardado (ya existía)"
        self.log_message(f"💾 Script {verb}: {Path(path).parent.name}/{Path(path).name}")

    def _save_script_to_disk(self, content):
        """Exportar el script nuevo a cualquier ruta .sql del disco."""
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Exportar script (.sql)",
            os.path.expanduser("~/Downloads/" + (self.tab_name or "script") + ".sql"),
            "SQL (*.sql)")
        if not file_path:
            return
        if not file_path.lower().endswith(".sql"):
            file_path += ".sql"
        try:
            with open(file_path, 'w', encoding='utf-8') as handle:
                handle.write(content)
        except OSError as error:
            self.log_message(f"❌ No se pudo exportar: {error}")
            return
        self.current_file = file_path
        self.tab_name = Path(file_path).name
        self._autosave_enabled = False
        self._sync_autosave_toggle()
        self._refresh_title()
        self._app._refresh_window_title()
        self.log_message(f"💾 Script exportado (auto-guardado apagado): {file_path}")

    def open_editor_search(self):
        self.editor_find_panel.show()
        selection = self.query_editor.textCursor().selectedText()
        if selection and len(selection) <= 256 and "\u2029" not in selection:
            self.editor_find_input.setText(selection)
        self.editor_find_input.setFocus()
        self.editor_find_input.selectAll()

    def close_editor_search(self):
        self.editor_find_timer.stop()
        self.editor_find_panel.hide()
        self.query_editor.setFocus()

    def refresh_editor_search_status(self):
        """Actualiza Coincidencia/Sin coincidencias al editar, sin mover el cursor."""
        if self.editor_find_panel.isHidden() or not self.editor_find_input.text():
            return
        found = self.query_editor.document().find(self.editor_find_input.text(), 0)
        self.editor_find_status.setText(
            "Coincidencia" if not found.isNull() else "Sin coincidencias")

    def find_in_editor(self, backwards=False):
        self.editor_find_timer.stop()
        text = self.editor_find_input.text()
        found = self.query_editor.find_text(text, backwards)
        self.editor_find_status.setText(
            "" if not text else "Coincidencia" if found else "Sin coincidencias")
        return found

    def toggle_replace_row(self):
        """Desplegar o plegar la fila de reemplazar bajo la búsqueda."""
        if self.editor_replace_row.isHidden():
            self.editor_replace_row.show()
            self.replace_toggle_btn.setText("∨")
            self.replace_toggle_btn.setToolTip("Ocultar reemplazar")
            self.editor_replace_input.setFocus()
        else:
            self.editor_replace_row.hide()
            self.replace_toggle_btn.setText(">")
            self.replace_toggle_btn.setToolTip("Mostrar reemplazar")

    def replace_current_in_editor(self):
        """Reemplaza la coincidencia actual y avanza a la siguiente."""
        text = self.editor_find_input.text()
        if not text:
            self.editor_find_status.setText("Escribe el texto a buscar")
            return
        self.query_editor.replace_current(text, self.editor_replace_input.text())
        self.find_in_editor()

    def replace_all_in_editor(self):
        """Reemplaza todas las coincidencias e informa el conteo."""
        text = self.editor_find_input.text()
        if not text:
            self.editor_find_status.setText("Escribe el texto a buscar")
            return
        count = self.query_editor.replace_all(text, self.editor_replace_input.text())
        self.editor_find_status.setText(
            f"{count} reemplazo(s)" if count else "Sin coincidencias")

    def schedule_result_search(self, *_):
        self.results_scan_timer.stop()
        self._result_search = None
        self.results_find_status.clear()
        if self.results_find_input.text() and self.result_tabs.currentIndex() == 0:
            self.results_find_timer.start()
        else:
            self.results_find_timer.stop()

    def on_result_view_changed(self, index):
        self.result_view_actions.actions()[index].setChecked(True)
        for control in (self.results_find_input, self.results_find_previous, self.results_find_next):
            control.setEnabled(index == 0)
        self.schedule_result_search()

    def search_results(self, backwards=False, reset=False):
        self.results_find_timer.stop()
        self.results_scan_timer.stop()
        self._result_search = None
        text = self.results_find_input.text().casefold()
        model = self.results_model
        if not text or self.result_tabs.currentIndex() != 0:
            self.results_find_status.clear()
            return
        total = model.rowCount() * model.columnCount()
        if not total:
            self.results_find_status.setText("Sin coincidencias")
            return
        current = self.results_table.currentIndex()
        step = -1 if backwards else 1
        start = total - 1 if backwards else 0
        if current.isValid() and not reset:
            start = (current.row() * model.columnCount() + current.column() + step) % total
        self._result_search = {
            "model": model, "text": text, "position": start, "step": step, "remaining": total,
        }
        self.results_find_status.setText("Buscando...")
        self.results_scan_timer.start(0)

    def scan_result_search(self):
        state = self._result_search
        if state is None or state["model"] is not self.results_model:
            return
        model = self.results_model
        columns = model.columnCount()
        total = model.rowCount() * columns
        deadline = time.monotonic() + 0.003
        # Yield between bounded chunks rather than scanning every cell on a keystroke.
        for _ in range(min(250, state["remaining"])):
            row, column = divmod(state["position"], columns)
            value = model.rows[row][column]
            if state["text"] in str(value).casefold():
                index = model.index(row, column)
                self.results_table.setCurrentIndex(index)
                self.results_table.scrollTo(index)
                self.results_find_status.setText(f"Fila {row + 1}:{column + 1}")
                self._result_search = None
                return
            state["remaining"] -= 1
            state["position"] = (state["position"] + state["step"]) % total
            if time.monotonic() >= deadline:
                break
        if state["remaining"]:
            self.results_scan_timer.start(0)
        else:
            self.results_find_status.setText("Sin coincidencias")
            self._result_search = None
    
    def toggle_history_from_elapsed(self):
        """El contador de tiempo actúa como toggle del panel de ejecuciones."""
        self.history_toggle.setChecked(not self.history_toggle.isChecked())

    def set_history_visible(self, visible):
        sizes = self.content_splitter.sizes()
        if not visible and sizes[1] > 0:
            self._history_panel_width = sizes[1]
        self.history_panel.setVisible(visible)
        if visible and sizes[1] == 0:
            width = min(self._history_panel_width, max(100, sizes[0] // 2))
            sizes[1] = width
            sizes[0] = max(1, sizes[0] - width)
            self.content_splitter.setSizes(sizes)
        self._app.sync_history_chrome(self)

    def sync_history_visibility(self, position, index):
        width = self.content_splitter.sizes()[1]
        if width:
            self._history_panel_width = width
        elif self.history_toggle.isChecked():
            self.history_toggle.setChecked(False)
    
    def update_query_policy_label(self):
        settings = self._app._saved_query_settings
        text = f"Limite: {settings['rows']:,}" if settings["limit_rows"] else "Sin limite de filas"
        if settings["ram_enabled"]:
            text += f" | RAM {settings['ram_percent']}%"
        self.policy_label.setText(text)
        self.policy_label.setToolTip(
            "Politica guardada para nuevas ejecuciones. Los limites de paginas, "
            "timeout, disco y seguridad siguen activos.")

    def update_run_scope(self):
        selected = self.query_editor.textCursor().hasSelection()
        self.execute_btn.setText("▶ RUN (section)" if selected else "▶ RUN")
        self.execute_btn.setToolTip(
            "Ejecutar solo la selección (Cmd+Enter)" if selected
            else "Ejecutar script completo (Cmd+Enter)")

    def query_for_run(self):
        cursor = self.query_editor.textCursor()
        return cursor.selection().toPlainText() if cursor.hasSelection() else self.query_editor.toPlainText()

    def execute_query(self):
        """Execute query against database using sql_executor motor"""
        if self.cleanup_process is not None:
            self.log_message("Espera a que termine la limpieza de capturas.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        if self.query_process is not None:
            self.log_message("⚠️ Ya hay una consulta en ejecución. Cancélala antes de ejecutar otra.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        if not self.current_connection:
            self.log_message("❌ No hay conexión activa. Haz clic en 'Conectar' primero.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        
        query_text = self.query_for_run()
        if not query_text.strip():
            self.log_message("❌ La query está vacía")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        settings = self._app._saved_query_settings
        protected_fallback = False
        if not settings["limit_rows"] or settings["rows"] > 1000 or settings["ram_enabled"]:
            if len(query_text) > 200_000:
                self.log_message("❌ Captura automatica limitada a 200.000 caracteres SQL.")
                self.result_tabs.setCurrentWidget(self.messages_log)
                return
            try:
                select_statement(query_text)
            except ValueError as error:
                reason = self.protected_block_reason(query_text)
                self.log_message(f"⚠️ La captura a disco requiere un SELECT independiente. {error}")
                self.result_tabs.setCurrentWidget(self.messages_log)
                if self.protected_enabled and not self.confirm_protected_script():
                    self.log_message("Run no ejecutado: modo protegido sin autorización. "
                                     "Usa el icono ⚠️ junto a Más para autorizar.")
                    self.set_results_footer("error", "Run no ejecutado: modo protegido sin autorización "
                                                f"({reason}). Detalle en Log.")
                    self._show_protected_warning(reason)
                    return
                protected_fallback = True
            if not protected_fallback:
                self.capture_query_to_disk(automatic=True)
                return
        self.clear_results()
        self.start_sql_task(dict(self.current_connection, query=query_text, operation="preview",
                                 timeout=settings["timeout"],
                                 preview_rows=min(settings["rows"], 1000)
                                 if settings["limit_rows"] else 1000,
                                 max_transitions=settings["max_transitions"],
                                 ram_percent=settings["ram_percent"] if settings["ram_enabled"] else 0))
        if protected_fallback:
            scope = "selección" if self.query_editor.textCursor().hasSelection() else "script completo"
            if self.protected_enabled:
                self.log_message(f"Modo protegido confirmado: {scope}, hasta 1.000 filas por "
                                 "resultado; sin captura ni historial. Ajustes conservados.")
            else:
                self.log_message(f"Modo protegido desactivado: ejecutando {scope} sin autorización, "
                                 "hasta 1.000 filas por resultado; sin captura ni historial.")

    def execute_plan(self, mode="estimated"):
        """Obtener el plan de ejecución sin modificar datos.

        estimated: SHOWPLAN_XML, no ejecuta la consulta.
        actual: STATISTICS XML, ejecuta la consulta e incluye contadores reales.
        """
        if mode not in ("estimated", "actual"):
            self.log_message(f"❌ Modo de plan no válido: {mode}.")
            return
        if self.cleanup_process is not None:
            self.log_message("Espera a que termine la limpieza de capturas.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        if self.query_process is not None:
            self.log_message("⚠️ Ya hay una consulta en ejecución. Cancélala antes de pedir el plan.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        if not self.current_connection:
            self.log_message("❌ No hay conexión activa. Haz clic en 'Conectar' primero.")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        query_text = self.query_for_run()
        if not query_text.strip():
            self.log_message("❌ La query está vacía")
            self.result_tabs.setCurrentWidget(self.messages_log)
            return
        self.plan_widget.reset()
        self.start_sql_task(dict(self.current_connection, query=query_text, operation="plan",
                                 plan_mode=mode,
                                 timeout=self._app._saved_query_settings["timeout"]))

    def show_plan_result(self, result, context):
        """Mostrar el plan devuelto por el worker en la pestaña Plan."""
        plan = result.get("plan")
        if not isinstance(plan, dict):
            raise ValueError("Respuesta de plan no válida.")
        self.plan_widget.show_plan(plan)
        mode = plan.get("mode", "estimated")
        statements = len(plan.get("statements", []))
        scope = "selección" if self.query_editor.textCursor().hasSelection() else "script completo"
        if mode == "estimated":
            kind = f"Plan estimado de {scope} ({statements} statement(s)); consulta no ejecutada."
        else:
            kind = (f"Plan real + estadísticas de {scope} ({statements} statement(s)); "
                    "la consulta SI se ejecutó.")
        self.set_results_footer("success", kind, self._query_context)
        for message in result.get("messages", []):
            self.log_message(message)
        self.result_tabs.setCurrentIndex(3)

    def confirm_protected_script(self):
        """Autorización de modo protegido sin ventanas emergentes.

        Retorna True solo si ya existe una autorización guardada para este
        archivo y contenido; en caso contrario publica el aviso como mensaje
        informativo en MENSAJES SISTEMA y retorna False (Run no ejecuta).
        """
        sql = self.query_for_run().strip()
        if not sql:
            return False
        source = str(Path(self.current_file).resolve()) if self.current_file else "<unsaved>"
        source_key = hashlib.sha256(source.encode("utf-8")).hexdigest()
        sql_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        self.protected_warning_action.setVisible(True)
        self.protected_warning_button.setToolTip(
            "⚠️ Bloqueado: %s. Pulsa para autorizar la ejecución." % self.protected_block_reason(sql))
        confirmations = self.config.get("settings.protected_scripts", {})
        if not isinstance(confirmations, dict):
            self.log_message("Confirmaciones de scripts no validas; se requiere autorizar nuevamente.")
            confirmations = {}
        if confirmations.get(source_key) == sql_hash:
            self.log_message("🛡️ Autorización recordada: script protegido ya autorizado.")
            return True
        scope = "solo la selección" if self.query_editor.textCursor().hasSelection() else "el script completo"
        self.log_message("🛡️ Este script no es compatible con captura a disco (solo SELECT independiente).")
        self.log_message(f"🛡️ Run detenido: se requiere autorización para ejecutar {scope} "
                         "en modo protegido (máx. 1.000 filas, sin captura ni historial).")
        self.log_message("🛡️ La autorización se recuerda por archivo y contenido; si cambia el SQL "
                         "se pedirá de nuevo. Autorízalo con el icono ⚠️ junto a Más y vuelve a pulsar Run.")
        self.log_message("🛡️ ATENCIÓN: EXEC y las sentencias de escritura se enviarán al servidor; "
                         "la cancelación no revierte cambios ya confirmados.")
        return False

    def protected_block_reason(self, query_text):
        """Motivo corto por el que el script cae en modo protegido."""
        sql = (query_text or "").strip()
        if len(sql) > 200_000:
            return "supera 200.000 caracteres"
        try:
            select_statement(sql)
        except ValueError as error:
            return str(error)
        return "el preview supera 1.000 filas o usa % de RAM"

    def set_protected_enabled(self, enabled):
        """Activar/desactivar el modo protegido (persiste en configuración)."""
        self.protected_enabled = bool(enabled)
        self.protected_toggle.blockSignals(True)
        self.protected_toggle.setChecked(self.protected_enabled)
        self.protected_toggle.blockSignals(False)
        self._refresh_protected_toggle()
        self.config.set("settings.protected_mode", self.protected_enabled)
        if self.protected_enabled:
            self.log_message("🛡️ Modo protegido activado: los scripts no capturables pedirán autorización.")
        else:
            self.log_message("🔓 Modo protegido desactivado: se ejecutará sin pedir autorización "
                             "(límites de vista previa conservados).")

    def _refresh_protected_toggle(self):
        if self.protected_enabled:
            self.protected_toggle.setText("🛡️")
            self.protected_toggle.setToolTip("Modo protegido activado (clic para desactivar).")
        else:
            self.protected_toggle.setText("🔓")
            self.protected_toggle.setToolTip("Modo protegido desactivado (clic para activar).")

    def _show_protected_warning(self, reason):
        self.protected_warning_action.setVisible(True)
        self.protected_warning_button.setToolTip(
            "⚠️ Bloqueado: %s. Pulsa para autorizar la ejecución." % reason)

    def _hide_protected_warning(self):
        self.protected_warning_action.setVisible(False)
        self.protected_warning_button.setToolTip(
            "Modo protegido: sin captura ni historial. Pulsa para autorizar la ejecución.")

    def authorize_protected_script(self):
        """Autorizar modo protegido para el contenido actual (sin diálogo)."""
        sql = self.query_for_run().strip()
        if not sql:
            self.log_message("❌ No hay SQL para autorizar.")
            return
        source = str(Path(self.current_file).resolve()) if self.current_file else "<unsaved>"
        source_key = hashlib.sha256(source.encode("utf-8")).hexdigest()
        sql_hash = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        if not self.config.save_protected_script_confirmation(source_key, sql_hash, True):
            self.log_message("❌ No se pudo guardar la autorización del script.")
            return
        self.log_message("✅ Modo protegido autorizado para este archivo y contenido. Vuelve a pulsar Run.")

    def analyze_current_query(self):
        if self.query_process is not None or not self.current_connection:
            self.log_message("Analizar requiere conexion activa y ninguna consulta en curso.")
            return
        sql = self.query_editor.toPlainText().strip()
        if not sql:
            self.log_message("No hay SQL para analizar.")
            return
        self.start_sql_task(dict(self.current_connection, query=sql, operation="analysis",
                                 timeout=self._app._saved_query_settings["timeout"]))
        self.result_tabs.setCurrentIndex(1)

    def capture_query_to_disk(self, automatic=False):
        if self.cleanup_process is not None:
            self.log_message("Espera a que termine la limpieza de capturas.")
            return
        if self.query_process is not None or not self.current_connection:
            self.log_message("Cargar a disco requiere conexion activa y ninguna consulta en curso.")
            return
        sql = (self.query_for_run() if automatic else self.query_editor.toPlainText()).strip()
        if not sql or len(sql) > 200_000:
            self.log_message("La captura requiere un SELECT independiente (maximo 200.000 caracteres).")
            return
        try:
            select_statement(sql)
        except ValueError as error:
            self.log_message(f"❌ Captura no valida: {error}")
            return
        try:
            if automatic:
                folder = CAPTURES_DIRECTORY
                os.makedirs(folder, mode=0o700, exist_ok=True)
                descriptor, path = tempfile.mkstemp(prefix="results_", suffix=".cloudsql",
                                                    dir=folder)
            else:
                path, _ = QFileDialog.getSaveFileName(
                    self, "Nueva captura local (solo SELECT; puede contener datos sensibles)",
                    os.path.expanduser("~/Downloads/results_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                                       + ".cloudsql"), "SQLPlanLab (*.cloudsql)")
                if not path:
                    return
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
            try:
                register_capture(CAPTURES_DIRECTORY, path, self.current_file)
            except (OSError, sqlite3.Error) as error:
                os.unlink(path)
                self.log_message(f"No se pudo registrar la captura: {error}")
                return
        except OSError as error:
            self.log_message(f"No se pudo crear captura nueva (no se sobrescriben archivos): {error}")
            return
        self.clear_results()
        self._disk_path = path
        self._disk_context = dict(self.current_connection, query=sql)
        self._disk_state = "running"
        settings = self._app._saved_query_settings
        self.start_sql_task(dict(self.current_connection, query=sql, operation="disk", path=path,
                                 disk_bytes=settings["disk_mib"] * 1024 * 1024
                                 if settings["limit_disk"] else 0,
                                 disk_rows=settings["rows"] if settings["limit_rows"] else 0,
                                 ram_percent=settings["ram_percent"] if settings["ram_enabled"] else 0,
                                 timeout=settings["disk_timeout"]))
        self.log_message(f"Captura local: {path}. Datos acotados; no es copia integra de LOB.")

    def open_disk_capture(self):
        if self.query_process is not None:
            self.log_message("Espera o cancela la consulta antes de abrir una captura.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir captura local", "",
                                              "SQLPlanLab (*.cloudsql)")
        if path:
            self.load_disk_capture(path)

    def load_disk_capture(self, path):
        if any(process is not None for process in (
                self.query_process, self.cleanup_process, self.page_process)):
            self.log_message("Espera o cancela la consulta/lectura/limpieza antes de abrir una captura.")
            return
        if not Path(path).is_file():
            self.log_message(f"No existe la captura guardada: {path}")
            return
        self.clear_results()
        self._last_duration = None
        self._disk_path = path
        self._disk_context = None
        self._disk_state = "partial"
        self.refresh_disk_page()

    # ===== RESULTADOS GUARDADOS (EJECUCIONES por pestaña) =====
    # Cada snapshot congela todo lo relacionado a la ejecución: resultados,
    # mensajes, log, plan y SQL ejecutado. Vive en memoria, asociado a la
    # pestaña: si la pestaña es de un archivo SQL se asocia al archivo,
    # si es libre se asocia a la sesión (colección/pestaña). Al cerrar la
    # pestaña o colección los guardados se pierden (con aviso previo).

    SAVED_SAFE_CONNECTION_KEYS = ("alias", "host", "database", "env",
                                  "auth_method", "sql_user")

    def _saved_association(self):
        """Asociación del guardado: archivo SQL o sesión libre."""
        if self.current_file:
            return {"kind": "file", "file": self.current_file,
                    "label": f"Archivo: {display_user_path(self.current_file)}"}
        collection = ""
        try:
            for known in self._app.collections:
                if self in known.tabs:
                    collection = known.name
                    break
        except (AttributeError, RuntimeError):
            collection = ""
        return {"kind": "session", "file": None,
                "label": f"Sesión: {collection or '?'} / {self.tab_name}"}

    def _saved_server_label(self, server):
        server = server or {}
        if not server.get("alias"):
            return "Sin conexión"
        return f"{server.get('alias')} | {server.get('database', '')} ({server.get('env', '')})"

    def save_current_result(self):
        """Guardar los resultados actuales de la pestaña como un item."""
        if self.is_busy():
            self.log_message("⚠️ Espera a que termine la operación en curso antes de guardar.")
            return False
        has_results = bool(self._result_sets)
        has_text = bool((self.results_text.toPlainText() or "").strip())
        has_plan = self.plan_widget._plan is not None
        has_sql = bool((self._executed_sql or "").strip())
        if not (has_results or has_text or has_plan or has_sql):
            self.log_message("Nada que guardar: ejecuta una consulta primero.")
            return False
        try:
            connection = self._result_context or self.current_connection or {}
            snapshot = {
                "id": self._saved_seq,
                "name": datetime.now().strftime("%Y%m%d-%H:%M:%S"),
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "association": self._saved_association(),
                "server": {key: connection.get(key)
                           for key in self.SAVED_SAFE_CONNECTION_KEYS
                           if connection.get(key)},
                "sql": self.query_editor.toPlainText(),
                "executed_sql": self._executed_sql or "",
                "result_sets": copy.deepcopy(self._result_sets or []),
                "results_text": self.results_text.toPlainText(),
                "log_text": self.messages_log.toPlainText(),
                "plan": copy.deepcopy(self.plan_widget._plan),
                "rows": (sum(len(preview.get("rows", []))
                             for preview in (self._result_sets or []))
                         if not self._disk_path else self._disk_rows),
                "from_disk_page": bool(self._disk_path),
            }
        except (ValueError, TypeError, AttributeError) as error:
            self.log_message(f"❌ No se pudo guardar el resultado: {error}")
            return False
        self._saved_seq += 1
        rows = snapshot["rows"]
        snapshot["name"] = f"{snapshot['name']} (rows:{rows})"
        self.saved_executions.append(snapshot)
        self.refresh_saved_list(select_id=snapshot["id"])
        self.log_message(f"💾 Resultado guardado: {snapshot['name']}. "
                         "Se pierde al cerrar la pestaña o colección.")
        return True

    def refresh_saved_list(self, select_id=None):
        """Reconstruir la lista EJECUCIONES desde los guardados de la pestaña."""
        if getattr(self, "_close_after_document", False) or getattr(self, "_close_after_query", False):
            return
        if select_id is None:
            current = self.execution_list.currentItem()
            if current is not None:
                try:
                    select_id = current.data(Qt.ItemDataRole.UserRole).get("id")
                except (AttributeError, RuntimeError):
                    select_id = None
        self.execution_list.blockSignals(True)
        try:
            self.execution_list.clear()
            for snapshot in self.saved_executions:
                item = QListWidgetItem(snapshot["name"])
                item.setData(Qt.ItemDataRole.UserRole, snapshot)
                sql_first = (snapshot.get("executed_sql") or snapshot.get("sql") or "").splitlines()
                item.setToolTip(
                    f"Guardado · {snapshot['association']['label']}\n"
                    f"{(sql_first[0][:120] if sql_first else 'sin SQL')}")
                self.execution_list.addItem(item)
                if select_id is not None and snapshot.get("id") == select_id:
                    self.execution_list.setCurrentItem(item)
        finally:
            self.execution_list.blockSignals(False)
        self.show_saved_metadata(self.execution_list.currentItem())

    def show_saved_metadata(self, item, previous=None):
        """Detalle del resultado guardado seleccionado."""
        has_selection = item is not None
        try:
            self.delete_saved_btn.setEnabled(bool(has_selection))
        except RuntimeError:
            pass
        if item is None:
            self.execution_metadata.setText(
                "Sin resultados guardados. Usa Guardar Resultado tras una ejecución.")
            return
        try:
            snapshot = item.data(Qt.ItemDataRole.UserRole)
        except RuntimeError:
            return
        sql = (snapshot.get("executed_sql") or snapshot.get("sql") or "")
        sql_preview = "\n".join(sql.splitlines()[:3])[:300]
        self.execution_metadata.setText(
            f"Guardado | {snapshot.get('name', '')} | filas: {snapshot.get('rows', 0)}\n"
            f"{snapshot['association']['label']}\n"
            f"Servidor: {self._saved_server_label(snapshot.get('server'))}\n"
            f"{sql_preview}")

    def _render_saved_previews(self, previews):
        """Reconstruir las grillas desde resultados guardados (solo vista)."""
        self.result_grids.blockSignals(True)
        try:
            while self.result_grids.count():
                widget = self.result_grids.widget(0)
                self.result_grids.removeTab(0)
                widget.deleteLater()
            for index, preview in enumerate(previews or []):
                table, _ = self.create_result_grid(preview.get("columns", []),
                                                   preview.get("rows", []))
                self.result_grids.addTab(table, self.result_grid_title(index, preview))
                tip = self.result_grid_tooltip(preview)
                if tip:
                    self.result_grids.setTabToolTip(index, tip)
            if not previews:
                table, model = self.create_result_grid([], [])
                self.result_grids.addTab(table, "Sin resultados")
                self.results_table, self.results_model = table, model
        finally:
            self.result_grids.blockSignals(False)
        self.activate_result(0)

    def open_saved_execution(self, item):
        """Cargar un resultado guardado en la vista (doble clic; no toca el editor)."""
        try:
            snapshot = item.data(Qt.ItemDataRole.UserRole)
        except RuntimeError:
            return
        self._result_sets = copy.deepcopy(snapshot.get("result_sets") or [])
        self._result_context = dict(snapshot.get("server") or {})
        if snapshot.get("executed_sql"):
            self._result_context["query"] = snapshot["executed_sql"]
        self._render_saved_previews(self._result_sets)
        self.results_text.setPlainText(snapshot.get("results_text", ""))
        try:
            self.messages_log.setPlainText(snapshot.get("log_text", ""))
        except RuntimeError:
            pass
        plan = snapshot.get("plan")
        try:
            if plan:
                self.plan_widget.show_plan(copy.deepcopy(plan))
            else:
                self.plan_widget.reset()
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            self.plan_widget.reset()
            self.log_message(f"⚠️ El plan guardado no se pudo mostrar: {error}")
        self.set_executed_sql(snapshot.get("executed_sql", ""),
                              (snapshot.get("association") or {}).get("file"))
        self.log_message(f"📂 Resultado guardado cargado: {snapshot.get('name', '')} "
                         "(vista; el editor no se modificó).")

    def delete_saved_execution(self):
        """Eliminar el resultado guardado seleccionado."""
        item = self.execution_list.currentItem()
        if item is None:
            self.log_message("Selecciona un resultado guardado para eliminarlo.")
            return False
        try:
            snapshot = item.data(Qt.ItemDataRole.UserRole)
            saved_id = snapshot.get("id")
            name = snapshot.get("name", "")
        except RuntimeError:
            return False
        self.saved_executions = [entry for entry in self.saved_executions
                                 if entry.get("id") != saved_id]
        self.refresh_saved_list()
        self.log_message(f"🗑️ Resultado guardado eliminado: {name}.")
        return True



    def record_capture_state(self, path, metadata):
        try:
            update_capture(CAPTURES_DIRECTORY, path, metadata["rows"],
                           metadata["state"], metadata.get("reason", ""))
        except (OSError, sqlite3.Error) as error:
            self.log_message(f"No se pudo actualizar el historial de la captura: {error}")

    def update_disk_controls(self):
        for action in (self.disk_previous, self.disk_next, self.disk_refresh,
                       self.disk_page_action, self.disk_total_action, self.disk_size_action):
            action.setVisible(bool(self._disk_path))
        self.disk_previous.setEnabled(self.page_process is None and self._disk_start > 0)
        self.disk_next.setEnabled(self.page_process is None and self._disk_end > self._disk_start
                                  and self._disk_end < self._disk_rows)
        self.disk_refresh.setEnabled(self.page_process is None)
        self.disk_page_spin.setEnabled(self.page_process is None)
        self.disk_page_size.setEnabled(self.page_process is None)
        if self.page_process is None:
            self.disk_page_size.setValue(self._disk_requested_page_size)
        pages = max(1, (self._disk_rows + self._disk_effective_page_size - 1)
                    // self._disk_effective_page_size)
        self.disk_page_spin.setMaximum(pages)
        self.disk_page_spin.setValue(self._disk_start // self._disk_effective_page_size + 1)
        self.disk_page_total.setText(f"/ {pages}")
        if self._disk_path:
            self.count_btn.setEnabled(False)

    def refresh_disk_page(self, start=None, history=None):
        if not self._disk_path:
            return
        if self.page_process is not None:
            return
        generation = self._disk_generation
        start = self._disk_start if start is None else start
        page_size = self.disk_page_size.value()
        interrupted = self._disk_pending_reason
        def loaded(result):
            if generation != self._disk_generation:
                return
            self._disk_start, self._disk_end = result["start"], result["end"]
            self._disk_effective_page_size = result["page_size"]
            self._disk_requested_page_size = page_size
            if history is not None:
                self._disk_history = history
            self._disk_rows = max(self._disk_rows, result["disk"]["rows"])
            if interrupted:
                self._disk_pending_reason = None
            self.display_result_sets(result, self._disk_context or {})
            self.results_model.row_offset = self._disk_start
            self.results_model.headerDataChanged.emit(
                Qt.Orientation.Vertical, 0, max(0, self.results_model.rowCount() - 1))
            state = result["disk"]["state"]
            if state == "running" and (self.query_process is None
                                       or self._query_context.get("operation") != "disk"):
                state = "interrumpida/incompleta"
            page_status = ("running" if state == "running"
                           else "success" if state == "complete" else "partial")
            self.set_results_footer(
                page_status,
                f"Disco: filas {self._disk_start + 1 if self._disk_end else 0}-{self._disk_end}"
                f" | guardadas: {self._disk_rows} | {state}"
                f" | pagina {result['page']}/{result['pages']}"
                f" | hasta {result['page_size']} filas/pagina"
                + (" | Fragmento por limite de 8 MiB; ▶ continua sin omitir filas."
                   if result["page_fragment"] else "")
                + " | Valores acotados (detalle en Messages)."
                f" {result['disk']['reason']}",
                getattr(self, "_disk_context", None) or getattr(self, "_query_context", None))
            self.update_disk_controls()
            self.refresh_sql_footer()
            if ((CAPTURES_DIRECTORY / "history.sqlite").exists()
                    and (result["disk"]["state"] != "running" or self.query_process is not None)):
                self.record_capture_state(self._disk_path, result["disk"])
            if result["disk"]["state"] == "running" and self.query_process is None:
                self.results_notice.setText(self.footer_full_text()
                                            + " Usa Actualizar para releer el estado guardado.")
                self.results_notice.setToolTip(self.results_notice.text())
                if self._disk_state == "complete":
                    QTimer.singleShot(0, self.refresh_disk_page)
            if self._disk_pending_reason and not interrupted:
                QTimer.singleShot(0, self.refresh_disk_page)
        self.start_document_worker("page_process", "disk_results.py",
                                   {"path": self._disk_path, "start": start,
                                    "page_size": page_size,
                                    "interrupted": interrupted}, loaded, 5000)
        self.update_disk_controls()

    def previous_disk_page(self):
        if self.page_process is None and self._disk_start > 0:
            if self._disk_history:
                self.refresh_disk_page(self._disk_history[-1], self._disk_history[:-1])
            else:
                size = self._disk_effective_page_size
                target = (self._disk_start - 1) // size * size
                self.refresh_disk_page(target, [])

    def next_disk_page(self):
        if self.page_process is None and self._disk_end > self._disk_start and self._disk_end < self._disk_rows:
            self.refresh_disk_page(self._disk_end, (self._disk_history + [self._disk_start])[-1000:])

    def go_to_disk_page(self):
        if self.page_process is None and self._disk_path:
            start = (self.disk_page_spin.value() - 1) * self._disk_effective_page_size
            if start != self._disk_start:
                self.refresh_disk_page(start, [])

    def change_disk_page_size(self):
        if (self.page_process is None and self._disk_path
                and self.disk_page_size.value() != self._disk_requested_page_size):
            self.refresh_disk_page(0, [])

    def create_result_grid(self, columns, rows):
        table = QTableView()
        model = ResultsModel(table)
        model.replace(columns, rows)
        table.setModel(model)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.horizontalHeader().setDefaultSectionSize(160)
        table.horizontalHeader().setMinimumSectionSize(60)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setMinimumSectionSize(20)
        table.verticalHeader().setDefaultSectionSize(22)
        table.setWordWrap(False)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setFont(QFont("Menlo", 10))
        table.setStyleSheet("""
            QTableView { background: #ffffff; alternate-background-color: #f5f9fc;
                         color: #242424; gridline-color: #e1e5ea; border: 1px solid #c8d0d8;
                         selection-background-color: #cce8ff; selection-color: #182b3a; }
            QHeaderView::section { background: #eef3f8; color: #243746; padding: 3px;
                                  border: 0px; border-right: 1px solid #d4dce5;
                                  border-bottom: 2px solid #0078d4; font-weight: bold; }
        """)
        bind_shortcut(table, QKeySequence.StandardKey.Copy,
                           lambda: self.copy_results("plain"))
        table.doubleClicked.connect(lambda *args, table=table: self.show_result_origin(table))
        table.verticalHeader().sectionDoubleClicked.connect(
            lambda *args, table=table: self.show_result_origin(table))
        table.horizontalHeader().sectionDoubleClicked.connect(
            lambda *args, table=table: self.show_result_origin(table))
        return table, model

    @staticmethod
    def format_duration(seconds):
        milliseconds = int(round(max(0.0, seconds) * 1000))
        hours, rest = divmod(milliseconds, 3_600_000)
        minutes, rest = divmod(rest, 60_000)
        return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d}.{rest % 1000:03d}"

    def duration_suffix(self):
        duration = getattr(self, "_last_duration", None)
        if duration is None:
            return ""
        return f" | Tiempo: {self.format_duration(duration)}"

    FOOTER_STATUS = {
        "success": ("✅", "Completada"),
        "partial": ("⚠️", "Parcial"),
        "error": ("❌", "Error"),
        "timeout": ("⏱️", "Timeout"),
        "cancelled": ("⛔", "Cancelada"),
        "running": ("⏳", "Ejecutando"),
        "info": ("ℹ️", "Listo"),
    }

    def _footer_account(self, context):
        """Cuenta y modo de ingreso para el pie: local, SQL o Entra ID."""
        context = context or {}
        host = str(context.get("host") or "").lower()
        alias = context.get("alias") or ""
        is_local = alias == "LOCAL-Dev" or host in ("localhost", "127.0.0.1")
        if is_local:
            return "local-user", "local"
        sql_user = context.get("sql_user")
        if sql_user:
            return str(sql_user), context.get("auth_method") or "SQL"
        auth = context.get("auth_method")
        if auth:
            return "Entra ID", str(auth)
        return "azure-user", "Azure"

    def _footer_context(self, context=None):
        if context is not None:
            return context
        for candidate in (getattr(self, "_result_context", None),
                          getattr(self, "_query_context", None)):
            if candidate:
                return candidate
        connection = getattr(self, "current_connection", None)
        return connection or {}

    def set_results_footer(self, status, detail, context=None):
        """Pie en 2 líneas estilo SSMS: estado | servidor/BD | cuenta/modo | tiempo."""
        context = self._footer_context(context)
        icon, label = self.FOOTER_STATUS.get(status, self.FOOTER_STATUS["info"])
        alias = context.get("alias") or "sin conexión"
        host = context.get("host") or "—"
        database = context.get("database") or "—"
        env = context.get("env")
        server = f"🖥️ {alias} ({host}) · 🗄️ {database}" + (f" ({env})" if env else "")
        account, mode = self._footer_account(context)
        duration = getattr(self, "_last_duration", None)
        elapsed = (f"⏱️ Tiempo: {self.format_duration(duration)}"
                   if duration is not None else "⏱️ Tiempo: —")
        head = f"{icon} {label} | {server} | 👤 {account} ({mode}) | {elapsed}"
        text = head if not (detail or "").strip() else head + "\n" + detail.strip()
        self.results_notice.setText(text)
        self.results_notice.setToolTip(text)
        return text

    def footer_full_text(self):
        """Texto completo del pie para el cuadro ampliado."""
        return self.results_notice.text() if hasattr(self, "results_notice") else ""

    def show_footer_details(self):
        """Abrir el pie completo en un cuadro emergente con texto seleccionable."""
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QTextEdit, QDialogButtonBox
        dialog = QDialog(self)
        dialog.setWindowTitle("Detalle del pie de resultados")
        dialog.setMinimumSize(560, 220)
        layout = QVBoxLayout(dialog)
        view = QTextEdit(dialog)
        view.setReadOnly(True)
        view.setFont(QFont("Monaco", 10))
        view.setPlainText(self.footer_full_text())
        layout.addWidget(view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.open()

    EXECUTION_LABELS = {
        "preview": "Consulta",
        "disk": "Captura a disco",
        "plan": "Plan",
        "analysis": "Análisis",
        "full_export": "Exportación completa",
        "count": "Conteo",
    }

    EXECUTION_STATUS_HEADLINE = {
        "success": "✅ Comando(s) completado(s) correctamente.",
        "partial": "⚠️ Comando completado con advertencias (resultado parcial).",
        "error": "❌ El comando no se completó.",
        "timeout": "⏱ El comando no se completó (timeout).",
        "cancelled": "⛔ El comando no se completó (cancelado por el usuario).",
    }

    @staticmethod
    def format_wall(moment):
        """Fecha/hora local con milisegundos, estilo SSMS. '—' si no hay dato."""
        if moment is None:
            return "—"
        try:
            return moment.strftime("%Y-%m-%d %H:%M:%S") + f".{moment.microsecond // 1000:03d}"
        except (AttributeError, ValueError):
            return "—"

    def _execution_label(self, context):
        operation = (context or {}).get("operation", "preview")
        return self.EXECUTION_LABELS.get(operation, str(operation or "Consulta"))

    def _connection_summary(self, context):
        context = context or {}
        alias = context.get("alias") or "sin alias"
        host = context.get("host") or "—"
        database = context.get("database") or "—"
        return f"Servidor: {alias} ({host}) · Base de datos: {database}"

    def preview_result_log(self, result, status, row_count):
        """Línea de Log al cerrar un preview, con contador de transiciones."""
        icon = {'error': '❌', 'partial': '⚠️'}.get(status, '✅')
        text = (f"{icon} {len(self._result_sets)} conjuntos, {row_count} filas visibles"
                f" en {self.format_duration(self._last_duration)}.")
        transitions = (result or {}).get("transitions")
        if isinstance(transitions, int):
            limit = ((getattr(self, "_query_context", None) or {}).get("max_transitions")
                     or 100)
            text += f" Transiciones: {transitions}/{limit}."
        return text

    def execution_summary_lines(self, status, context=None, row_count=0, error_msg=None):
        """Bloque de líneas estilo SSMS para la pestaña Messages."""
        context = context if context is not None else getattr(self, "_query_context", {}) or {}
        start_wall = getattr(self, "_query_started_wall", None)
        end_wall = getattr(self, "_query_ended_wall", None)
        duration = getattr(self, "_last_duration", None)
        headline = self.EXECUTION_STATUS_HEADLINE.get(
            status, self.EXECUTION_STATUS_HEADLINE["error"])
        operation = (context or {}).get("operation", "preview")
        lines = [f"{self._execution_label(context)}: {headline}"]
        if operation == "preview":
            sets = len(getattr(self, "_result_sets", []) or [])
            if sets:
                lines.append(f"({sets} conjunto(s), {row_count} fila(s) visible(s) en vista previa)")
            else:
                lines.append(f"({row_count} fila(s) afectada(s), sin grilla de resultados)")
        elif operation == "disk":
            lines.append(f"(captura a disco: {row_count} fila(s) guardada(s))")
        elif operation == "full_export":
            lines.append(f"(exportación: {row_count} fila(s))")
        elif operation == "count":
            lines.append(f"(total: {row_count} fila(s), consulta de conteo separada)")
        elif operation == "plan":
            lines.append(f"({row_count} nodo(s) de plan)")
        elif operation == "analysis":
            lines.append("(análisis de catálogo, no es un conteo del SELECT)")
        else:
            lines.append(f"({row_count} fila(s))")
        lines.append(f"Inicio: {self.format_wall(start_wall)}")
        lines.append(f"Fin: {self.format_wall(end_wall)}")
        if duration is None:
            lines.append("Duración: —")
        else:
            lines.append(f"Duración: {self.format_duration(duration)}")
        lines.append(self._connection_summary(context))
        if error_msg and status in ("error", "timeout", "cancelled", "partial"):
            lines.append(f"Detalle: {str(error_msg)[:500]}")
            causa, accion = self.explain_error(error_msg)
            lines.append(f"Causa probable: {causa}")
            lines.append(f"Acción sugerida: {accion}")
        return lines

    @staticmethod
    def explain_error(error_msg):
        """Causa probable y acción sugerida en lenguaje entendible."""
        text = str(error_msg or "")
        lowered = text.lower()
        if "terminated by the server" in lowered or "hy000" in lowered:
            return ("El servidor cortó la conexión a mitad de la lectura "
                    "(límite de recursos, cierre por inactividad o conmutación).",
                    "Reintenta la ejecución; si se repite, corre en ventana de menor carga, "
                    "reduce el alcance o revisa los límites del servicio/BD.")
        if "timeout" in lowered:
            return ("La espera superó el timeout configurado (incluye conexión y lectura).",
                    "Sube el timeout en Ajustes, acota el query o usa captura a disco.")
        if "256 mib" in lowered or "256 miB".lower() in lowered:
            return ("El resultado superó los 256 MiB de memoria del proceso SQL.",
                    "Baja las filas del preview, filtra columnas pesadas o usa captura a disco.")
        if "ram" in lowered and ("porcent" in lowered or "percent" in lowered):
            return ("El proceso superó el porcentaje de RAM permitido.",
                    "Reduce filas/límites o sube el % de RAM en Ajustes.")
        if "demasiado grande" in lowered or "too large" in lowered:
            return ("La respuesta excede el tamaño máximo permitido por la app.",
                    "Página con captura a disco o exporta por conjuntos en lugar del preview.")
        if "cancelad" in lowered:
            return ("La ejecución fue cancelada por el usuario.",
                    "Vuelve a ejecutar cuando quieras; lo ya confirmado en el servidor no se revierte.")
        if "inesperadamente" in lowered or "crashexit" in lowered or "crashed" in lowered:
            return ("El proceso SQL terminó de forma inesperada.",
                    "Reintenta; si persiste, simplifica el query y revisa el Log para el detalle.")
        if "inconvenientes en" in lowered or "stopped" in lowered or "error" in lowered:
            return ("Uno o más bloques devolvieron error del motor o del controlador.",
                    "Lee el Detalle de arriba (bloque y líneas), corrige ese bloque y reejecuta.")
        return ("No se pudo clasificar el error automáticamente.",
                "Copia el Detalle de arriba y revísalo contra el Log; reintenta acotando el query.")

    def publish_execution_summary(self, status, context=None, row_count=0, error_msg=None):
        """Anexar el resumen SSMS a Messages y dejar una línea en el Log."""
        context = context if context is not None else getattr(self, "_query_context", {}) or {}
        lines = self.execution_summary_lines(status, context, row_count, error_msg)
        text = "\n".join(lines)
        existing = self.results_text.toPlainText() if hasattr(self, "results_text") else ""
        if existing.strip() and not existing.strip().startswith("⏳ Ejecutando"):
            self.results_text.setPlainText(existing.rstrip() + "\n\n" + text)
        else:
            self.results_text.setPlainText(text)
        start = self.format_wall(getattr(self, "_query_started_wall", None))
        end = self.format_wall(getattr(self, "_query_ended_wall", None))
        duration = getattr(self, "_last_duration", None)
        elapsed = self.format_duration(duration) if duration is not None else "—"
        headline = self.EXECUTION_STATUS_HEADLINE.get(
            status, self.EXECUTION_STATUS_HEADLINE["error"])
        self.log_message(f"{headline} | Inicio: {start} | Fin: {end} "
                         f"| Duración: {elapsed} | {self._connection_summary(context)}")
        return lines

    @staticmethod
    def result_block_label(preview):
        """Etiqueta corta del bloque GO que produjo el resultado, o cadena vacía."""
        block = (preview or {}).get("block") or {}
        lines = block.get("lines") or []
        if not isinstance(block.get("number"), int) or len(lines) != 2:
            return ""
        return f"B{block['number']} L{lines[0]}-{lines[1]}"

    def result_grid_title(self, index, preview):
        """Título mínimo (R + filas); el detalle del bloque vive en el tooltip."""
        return f"R{index + 1} ({len(preview['rows'])})"

    @staticmethod
    def result_grid_tooltip(preview):
        """Detalle para el hover: bloque, líneas, posición y fragmento SQL."""
        block = (preview or {}).get("block") or {}
        label = block.get("label")
        if not isinstance(block.get("number"), int) or not label:
            return ""
        tip = label
        if isinstance(block.get("pos"), int) and isinstance(block.get("of_block"), int):
            tip += f" · conjunto {block['pos']} de {block['of_block']}"
        snippet = (block.get("snippet") or "")[:120]
        if snippet:
            tip += f"\n{snippet}"
        lines = block.get("lines") or []
        if len(lines) == 2:
            tip += f"\nDoble clic (grilla o pestaña) para ver líneas {lines[0]}-{lines[1]} en SQL"
        return tip

    def show_result_origin(self, table=None):
        """Seleccionar en la pestaña SQL el bloque que produjo la grilla actual."""
        table = table if table is not None else self.results_table
        try:
            index = self.result_grids.indexOf(table)
            if index < 0 or index >= len(self._result_sets):
                raise IndexError(index)
            preview = self._result_sets[index]
            block = preview.get("block") or {}
            lines = block.get("lines") or []
            start, end = int(lines[0]), int(lines[1])
        except (ValueError, IndexError, TypeError, KeyError):
            self.log_message("Este resultado no trae información de bloque.")
            return
        if not self._executed_sql:
            self.log_message("Sin SQL ejecutado para ubicar el bloque.")
            return
        if self.result_grids.currentIndex() != index:
            self.result_grids.setCurrentIndex(index)
        document = self.executed_sql_view.document()
        last = max(0, document.blockCount() - 1)
        start_block = document.findBlockByNumber(max(0, min(start - 1, last)))
        end_block = document.findBlockByNumber(max(0, min(end - 1, last)))
        cursor = self.executed_sql_view.textCursor()
        cursor.setPosition(start_block.position())
        cursor.setPosition(end_block.position() + len(end_block.text()),
                           QTextCursor.MoveMode.KeepAnchor)
        self.executed_sql_view.setTextCursor(cursor)
        self.executed_sql_view.ensureCursorVisible()
        self.executed_sql_view.setFocus()
        self.result_tabs.setCurrentIndex(4)
        self.log_message(f"📍 {block.get('label', 'Bloque')} seleccionado en la pestaña SQL.")

    def activate_result(self, index):
        if index < 0:
            return
        table = self.result_grids.widget(index)
        if isinstance(table, QTableView):
            self.results_table = table
            self.results_model = table.model()
        if index < len(self._result_sets):
            result = self._result_sets[index]
            total = result.get("total_rows")
            label = str(total) if total is not None else "desconocido (Calcular total...)"
            notice = f"Resultado {index + 1}: {len(result['rows'])} filas visibles | Total: {label}."
            block_label = self.result_block_label(result)
            if block_label:
                block = result.get("block") or {}
                notice += f" {block.get('label', block_label)}."
                if (isinstance(block.get("pos"), int)
                        and isinstance(block.get("of_block"), int)
                        and block["of_block"] > 1):
                    notice += f" Conjunto {block['pos']} de {block['of_block']}."
                notice += " Doble clic en la grilla o su pestaña para verlo en SQL."
            if result["truncated"]:
                notice += f" RESULTADO RECORTADO: {result['reason']}."
            if result["shortened_cells"]:
                notice += f" {result['shortened_cells']} celdas abreviadas."
            if self._result_context and self._result_context.get("alias") != "LOCAL-Dev":
                notice += " Textos/binarios limitados a 16 KiB; celdas a 4.096 caracteres."
            if result.get("count_query"):
                notice += " Total de consulta separada; los datos pueden haber cambiado."
            if getattr(self, "_results_stopped", ""):
                notice += f" {self._results_stopped}"
            status = self._stage_outcome
            if status not in ("success", "partial", "error", "timeout", "cancelled"):
                status = ("partial" if (result["truncated"] or result["shortened_cells"]
                                        or getattr(self, "_results_stopped", ""))
                          else "success")
            self.set_results_footer(status, notice)
        if hasattr(self, "count_btn"):
            self.count_btn.setEnabled(bool(self._result_sets) and self.query_process is None)
        self.result_grids.tabBar().setVisible(self.result_grids.count() > 1)
        self.schedule_result_search()
        self.update_disk_controls()

    def display_result_sets(self, result, context):
        self.result_grids.blockSignals(True)
        while self.result_grids.count():
            widget = self.result_grids.widget(0)
            self.result_grids.removeTab(0)
            widget.deleteLater()
        self._result_sets = result["result_sets"]
        self._result_context = dict(context)
        self._results_stopped = result.get("stopped", "")
        for index, preview in enumerate(self._result_sets):
            table, _ = self.create_result_grid(preview["columns"], preview["rows"])
            self.result_grids.addTab(table, self.result_grid_title(index, preview))
            tip = self.result_grid_tooltip(preview)
            if tip:
                self.result_grids.setTabToolTip(index, tip)
        if not self._result_sets:
            table, _ = self.create_result_grid([], [])
            self.result_grids.addTab(table, "Sin resultados")
        self.result_grids.blockSignals(False)
        self.activate_result(0)
        messages = list(result.get("messages", []))
        messages.append(f"{len(self._result_sets)} conjuntos; {result['affected_rows']} filas afectadas.")
        if self._results_stopped:
            messages.append(self._results_stopped)
        self.results_text.setPlainText("\n".join(messages))
        self.refresh_sql_footer()
        self.show_results_mode("table" if self._result_sets else "text")

    def restore_state(self, tabdata, connection):
        """Restaurar SQL y resultados guardados (solo lectura hasta reconectar)."""
        tabdata = tabdata or {}
        self.query_editor.setPlainText(tabdata.get("sql", ""))
        self.current_file = tabdata.get("current_file")
        if tabdata.get("tab_name"):
            self.tab_name = tabdata["tab_name"]
        self._result_sets = tabdata.get("result_sets") or []
        self._result_context = dict(connection or {})
        if tabdata.get("result_query"):
            self._result_context["query"] = tabdata["result_query"]
        self._results_stopped = ""
        self._render_saved_previews(self._result_sets)
        self.results_text.setPlainText(tabdata.get("results_text", ""))
        self.saved_executions = [dict(entry) for entry in (tabdata.get("saved_executions") or [])
                                 if isinstance(entry, dict)]
        ids = [entry.get("id") for entry in self.saved_executions
               if isinstance(entry.get("id"), int)]
        self._saved_seq = (max(ids) + 1) if ids else 0
        self.refresh_saved_list()
        self.refresh_sql_footer()
        self._refresh_title()

    def count_results(self):
        if self._disk_path:
            self.log_message("El conteo SQL no aplica a una pagina de captura; consulta las filas guardadas.")
            return
        if self.query_process is not None or not self._result_sets or not self._result_context:
            self.log_message("⚠️ El conteo requiere un resultado y ninguna consulta en ejecución.")
            return
        index = self.result_grids.currentIndex()
        suggested = ""
        explanation = "Usa SELECT COUNT_BIG(*) AS total FROM ... con los mismos filtros."
        if len(self._result_sets) == 1:
            try:
                suggested = suggest_count_query(self._result_context["query"])
            except ValueError as error:
                explanation = str(error)
        sql, accepted = QInputDialog.getMultiLineText(
            self, f"Contar resultado {index + 1}",
            f"{explanation}\nConsulta separada: puede ser costosa y los datos pueden cambiar.\n"
            "Para varios resultados escribe el conteo del conjunto seleccionado; no se reejecutará el batch.",
            suggested,
        )
        if not accepted:
            return
        try:
            sql = validate_count_query(sql)
        except ValueError as error:
            self.log_message(f"❌ Conteo no válido: {error}")
            return
        self.start_sql_task(dict(self._result_context, query=sql, operation="count",
                                 result_index=index, timeout=self._app._saved_query_settings["timeout"]))

    def start_sql_task(self, context):
        if context.get("operation") in ("preview", "disk", "plan", "analysis", "full_export"):
            self.clear_executed_sql()
            self.set_executed_sql(context.get("query", ""), self.current_file)
        self._stages_begin()
        self._query_context = context
        self._query_started = time.monotonic()
        self._query_started_wall = datetime.now()
        self._query_ended_wall = None
        self._last_duration = None
        self._last_transitions = None
        self._query_stop_reason = ""
        self._query_final = None
        self._partial_result = None
        self._query_output.clear()
        self._query_errors.clear()
        self.execute_btn.setEnabled(False)
        self.plan_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self._app.connection_btn.setEnabled(False)
        self.count_btn.setEnabled(False)
        self.start_loading_animation()
        self.elapsed_label.set_elapsed(0, 0, 0)
        self._elapsed_color_index = 0
        self._elapsed_last_second = -1
        self._set_elapsed_frame(self.ELAPSED_FRAME_COLORS[0])
        self.elapsed_timer.start()
        if context["operation"] == "count":
            notice = "Calculando total..."
        elif context["operation"] == "full_export":
            notice = "Exportando TODO (completo, sin límite)..."
        elif context["operation"] == "plan":
            notice = ("Obteniendo plan real + estadísticas..."
                      if context.get("plan_mode") == "actual"
                      else "Obteniendo plan estimado (sin ejecutar)...")
        else:
            notice = "Ejecutando vista previa limitada..."
        self.set_results_footer("running", notice, context)
        self.log_message(f"⏳ Ejecutando {context['operation']} en {context['host']}... "
                         f"| Inicio: {self.format_wall(self._query_started_wall)}")
        self.results_text.setPlainText(
            f"⏳ Ejecutando {self._execution_label(context)}...\n"
            f"Inicio: {self.format_wall(self._query_started_wall)}\n"
            f"{self._connection_summary(context)}")
        process = QProcess(self)
        self.query_process = process
        process.setProgram(sys.executable)
        process.setArguments([os.path.join(os.path.dirname(__file__), "python",
                                          "query_preview_worker.py")])
        process.started.connect(self.send_query_request)
        process.readyReadStandardOutput.connect(self.read_query_output)
        process.readyReadStandardError.connect(self.read_query_errors)
        process.finished.connect(self.on_query_finished)
        process.errorOccurred.connect(self.on_query_process_error)
        self.query_timer.start(context["timeout"] * 1000)
        process.start()
        self._refresh_title()

    def send_query_request(self):
        if self.query_process is not None:
            try:
                self.query_process.write(json.dumps(self._query_context).encode("utf-8"))
                self.query_process.closeWriteChannel()
            except RuntimeError:
                return

    def read_query_output(self):
        if self.query_process is None:
            return
        pending_preview = None
        while self.query_process.bytesAvailable():
            self._query_output.extend(bytes(self.query_process.read(65536)))
            while b"\n" in self._query_output:
                line, _, remaining = self._query_output.partition(b"\n")
                self._query_output = bytearray(remaining)
                if len(line) > MAX_OUTPUT_BYTES:
                    self.stop_query("error", "Respuesta SQL demasiado grande; consulta detenida.")
                    return
                try:
                    result = json.loads(line)
                    if "stage" in result:
                        self._on_worker_stage(result.get("stage"))
                    elif "progress" in result:
                        self._stages_progress_seen()
                        progress = result["progress"]
                        if "disk" in progress:
                            self._disk_rows = progress["disk"]["rows"]
                            if self._disk_rows and not self._result_sets:
                                self.refresh_disk_page(0)
                            self.update_disk_controls()
                        else:
                            self._partial_result = progress
                            pending_preview = progress
                    else:
                        self._query_final = result
                        self._stages_final_seen()
                except (ValueError, KeyError, TypeError) as error:
                    self.stop_query("error", f"Respuesta SQL no valida: {error}")
                    return
            if len(self._query_output) > MAX_OUTPUT_BYTES:
                self.stop_query("error", "Respuesta SQL demasiado grande; consulta detenida.")
                return
        if pending_preview is not None:
            try:
                self.display_result_sets(pending_preview, self._query_context)
            except (ValueError, KeyError, TypeError) as error:
                self.stop_query("error", f"Respuesta SQL no valida: {error}")

    def read_query_errors(self):
        if self.query_process is not None:
            chunk = bytes(self.query_process.readAllStandardError())
            self._query_errors.extend(chunk[-65536:])
            del self._query_errors[:-65536]

    def stop_query(self, status, reason):
        if self.query_process is not None and not self._query_stop_reason:
            self._query_stop_reason = reason
            self._query_stop_status = status
            self.cancel_btn.setEnabled(False)
            self.query_process.kill()

    def cancel_query(self):
        self.stop_query("cancelled", "Consulta cancelada por el usuario.")

    def on_query_timeout(self):
        self.stop_query("timeout", "Consulta detenida por timeout (incluye conexión y lectura).")

    def on_query_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.on_query_finished(-1, QProcess.ExitStatus.CrashExit)

    def on_query_finished(self, exit_code, exit_status):
        if self.query_process is None:
            return
        self.query_timer.stop()
        self._last_duration = time.monotonic() - self._query_started
        self._query_ended_wall = datetime.now()
        self.read_query_output()
        self.read_query_errors()
        status = "error"
        error_msg = None
        row_count = 0
        try:
            if self._query_stop_reason:
                status = self._query_stop_status
                raise RuntimeError(self._query_stop_reason)
            if exit_status != QProcess.ExitStatus.NormalExit:
                raise RuntimeError("El proceso SQL terminó inesperadamente.")
            if exit_code == 3:
                raise RuntimeError("Consulta detenida: el proceso SQL excedió 256 MiB de memoria.")
            if exit_code == 4:
                raise RuntimeError(self._query_errors.decode("utf-8", errors="replace")[-2000:]
                                   or "Consulta detenida por limite porcentual de RAM.")
            if not self._query_output and self._query_final is None:
                detail = self._query_errors.decode("utf-8", errors="replace")[-2000:]
                raise RuntimeError(detail or self.query_process.errorString())
            result = self._query_final if self._query_final is not None else json.loads(self._query_output)
            if exit_code != 0 or "error" in result:
                raise RuntimeError(result.get("error", "Falló la ejecución SQL."))
            if self._query_context["operation"] == "analysis":
                self.results_text.setPlainText(result["analysis"])
                self.result_tabs.setCurrentIndex(1)
                status = "success"
                self.set_results_footer(status, "Analisis de catalogo completado; no es un conteo del SELECT.",
                                         self._query_context)
            elif self._query_context["operation"] == "plan":
                self.show_plan_result(result, self._query_context)
                row_count = sum(len(statement.get("nodes", []))
                                for statement in result["plan"]["statements"])
                status = "success"
            elif self._query_context["operation"] == "full_export":
                detail = result["full_export"]
                row_count = detail["rows"]
                complete = (detail.get("capture_state", "complete") == "complete"
                            and detail.get("state") == "complete")
                status = "success" if complete else "partial"
                self.set_results_footer(
                    status,
                    f"Exportación completa: {row_count} filas en {detail['path']}. "
                    f"{detail.get('reason', '')}", self._query_context)
                for message in result.get("messages", []):
                    self.log_message(message)
            elif self._query_context["operation"] == "disk":
                self._disk_state = result["disk"]["state"]
                self._disk_rows = result["disk"]["rows"]
                row_count = self._disk_rows
                status = "success" if self._disk_state == "complete" else "partial"
                self.set_results_footer(status, f"Captura {self._disk_state}: {row_count} filas. "
                                                f"{result['disk']['reason']}", self._query_context)
                self.log_message(f"Captura {self._disk_state}: {row_count} filas. {result['disk']['reason']}")
                self.record_capture_state(self._disk_path, result["disk"])
            elif self._query_context["operation"] == "count":
                index = self._query_context["result_index"]
                self._result_sets[index]["total_rows"] = result["total_rows"]
                self._result_sets[index]["count_query"] = self._query_context["query"]
                row_count = result["total_rows"]
                status = "success"
                self.result_grids.setCurrentIndex(index)
                self.activate_result(index)
                self.log_message(f"✅ Total resultado {index + 1}: {row_count} (consulta de conteo separada).")
            else:
                self.display_result_sets(result, self._query_context)
                row_count = sum(len(preview["rows"]) for preview in self._result_sets)
                error_count = result.get("error_count", 0)
                if error_count and not self._result_sets:
                    status = "error"
                elif result.get("stopped") or any(
                    preview["truncated"] or preview["shortened_cells"]
                    for preview in self._result_sets
                ):
                    status = "partial"
                else:
                    status = "success"
                if error_count:
                    error_msg = result["stopped"]
                    self.log_message(f"⚠️ {error_msg}")
                self._last_transitions = result.get("transitions")
                self.log_message(self.preview_result_log(result, status, row_count))
                if not self._result_sets:
                    row_count = result["affected_rows"]
                    self.set_results_footer(status, f"Operación sin grilla: {row_count} filas afectadas. "
                                                    f"{result.get('stopped', '')}", self._query_context)
        except (ValueError, KeyError, TypeError, RuntimeError) as error:
            error_msg = str(error)
            if self._query_context["operation"] == "disk":
                self._disk_state = "partial"
                self._disk_pending_reason = error_msg
                row_count = self._disk_rows
                self.record_capture_state(self._disk_path, {
                    "rows": row_count, "state": "partial", "reason": error_msg})
            if self._partial_result:
                preserved = (" Se conservan las filas recibidas." if self._partial_result["result_sets"]
                             else " Se conserva la información recibida.")
                partial = dict(self._partial_result, stopped=error_msg + preserved)
                for preview in partial["result_sets"]:
                    if preview.get("reason") == "lectura en curso; resultado parcial":
                        preview.update(truncated=True, total_rows=None, reason=error_msg)
                self.display_result_sets(partial, self._query_context)
                row_count = sum(len(preview["rows"]) for preview in partial["result_sets"])
            else:
                self.set_results_footer(status, error_msg + " No se recibieron filas nuevas."
                                        if self._query_context["operation"] == "preview" else error_msg,
                                        self._query_context)
            self.log_message(f"{'⚠️' if status in ('timeout', 'cancelled') else '❌'} {error_msg[:2000]}")
        finally:
            self._stages_finish(status)
            context = self._query_context
            self.audit.log_query_execution(
                user=("local-user" if context["alias"] == "LOCAL-Dev"
                      else context.get("sql_user") or "azure-user"),
                server=context["host"], database=context["database"],
                query=context["query"], status=status,
                duration=time.monotonic() - self._query_started,
                affected_rows=row_count, error_msg=error_msg,
                environment=context.get("env", "Dev"),
            )
            try:
                self.publish_execution_summary(status, context, row_count, error_msg)
            except (AttributeError, ValueError, TypeError):
                pass
            self.query_process.deleteLater()
            self.query_process = None
            self._query_output.clear()
            self._query_errors.clear()
            self._query_context = {}
            self._query_final = None
            self._partial_result = None
            self.execute_btn.setEnabled(True)
            self.plan_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            self._app.connection_btn.setEnabled(True)
            self.count_btn.setEnabled(bool(self._result_sets))
            if context["operation"] == "disk":
                self.refresh_disk_page()
            self.update_disk_controls()
            self.stop_loading_animation()
            self.elapsed_timer.stop()
            self.update_elapsed_time()
            self._set_elapsed_frame("#9e9e9e")
            self._refresh_title()
            if getattr(self, "_close_after_query", False):
                QTimer.singleShot(0, self._app.close)

    def validate_query(self):
        """Validate query"""
        self.log_message("✓ Validating query...")
    
    def format_query(self):
        if self.editor_process is not None:
            self.log_message("El formateo anterior sigue en curso.")
            return
        if self.query_editor.document().characterCount() > MAX_FORMAT_CHARS + 1:
            self.log_message("SQL demasiado grande para formatear (maximo 200.000 caracteres).")
            return
        query = self.query_editor.toPlainText()
        revision = self.query_editor.document().revision()
        position = self.query_editor.textCursor().position()

        def apply_format(result):
            if self.query_editor.document().revision() != revision:
                self.log_message("SQL editado durante el formateo; se descarto el resultado.")
                return
            cursor = self.query_editor.textCursor()
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(result["sql"])
            cursor.endEditBlock()
            cursor.setPosition(min(position, self.query_editor.document().characterCount() - 1))
            self.query_editor.setTextCursor(cursor)
            self.log_message("SQL formateado. Deshacer restaura el texto anterior.")

        self.start_document_worker("editor_process", "editor_worker.py",
                                   {"query": query}, apply_format, 5000)

    def start_document_worker(self, attribute, script, request, on_success, timeout_ms):
        payload = json.dumps(request, ensure_ascii=False).encode("utf-8")
        process = QProcess(self)
        setattr(self, attribute, process)
        output = bytearray()
        errors = bytearray()
        failure = []
        timer = QTimer(process)
        timer.setSingleShot(True)

        def abort(reason):
            failure.append(reason)
            process.kill()

        def read_output():
            chunk = bytes(process.readAllStandardOutput())
            if len(output) + len(chunk) > MAX_OUTPUT_BYTES:
                abort("Respuesta demasiado grande del proceso auxiliar.")
            else:
                output.extend(chunk)

        def read_error():
            errors.extend(bytes(process.readAllStandardError()))
            del errors[:-4096]

        finished = False

        def finish(*args):
            nonlocal finished
            if finished:
                return
            finished = True
            timer.stop()
            try:
                read_output()
                read_error()
            except RuntimeError:
                return
            if getattr(self, attribute, None) is process:
                setattr(self, attribute, None)
            try:
                if failure:
                    raise ValueError(failure[0])
                if process.exitCode() != 0:
                    message = json.loads(output).get("error") if output else None
                    raise ValueError(message or errors.decode("utf-8", errors="replace") or
                                     "Fallo del proceso auxiliar.")
                result = json.loads(output)
                if "error" in result:
                    raise ValueError(result["error"])
                on_success(result)
            except (ValueError, KeyError, TypeError) as error:
                self.log_message(f"❌ {error}")
                if attribute == "cleanup_process":
                    self._app.settings_status.setText(f"Error al limpiar capturas: {error}")
            finally:
                temporary = request.get("temporary")
                if temporary and os.path.exists(temporary):
                    try:
                        os.unlink(temporary)
                    except OSError as error:
                        self.log_message(f"❌ No se pudo limpiar el archivo temporal: {error}")
            process.deleteLater()
            if attribute == "page_process":
                self.update_disk_controls()
            if attribute == "cleanup_process":
                self._app.clean_captures_btn.setEnabled(True)
            self._refresh_title()
            if getattr(self, "_close_after_document", False):
                QTimer.singleShot(0, self._app.close)

        def started():
            try:
                timer.start(timeout_ms)
                process.write(payload)
                process.closeWriteChannel()
            except RuntimeError:
                return

        process.started.connect(started)
        process.readyReadStandardOutput.connect(read_output)
        process.readyReadStandardError.connect(read_error)
        process.finished.connect(finish)
        process.errorOccurred.connect(
            lambda error: (failure.append(process.errorString()), finish())
            if error == QProcess.ProcessError.FailedToStart else None)
        timer.timeout.connect(lambda: abort("Timeout del proceso auxiliar."))
        process.setProgram(sys.executable)
        process.setArguments([str(Path(__file__).parent / "python" / script)])
        process.start()
        self._refresh_title()
    
    def clear_query(self):
        """Clear query editor"""
        self.query_editor.clear()
        self.log_message("🗑️ Query cleared")
    
    def show_results_mode(self, mode):
        """Cambiar modo de resultados"""
        self.results_mode = mode
        self.result_tabs.setCurrentIndex(0 if mode == "table" else 1)
    
    def clear_results(self):
        """Limpiar tabla de resultados"""
        if self.query_process is not None:
            self.log_message("⚠️ Espera o cancela la consulta antes de limpiar resultados.")
            return
        self._disk_generation += 1
        self._disk_path = None
        self._disk_context = None
        self._disk_start = self._disk_end = self._disk_rows = 0
        self._disk_history.clear()
        self._disk_pending_reason = None
        self.update_disk_controls()
        self._result_sets = []
        self._result_context = None
        self._results_stopped = ""
        self.result_grids.blockSignals(True)
        while self.result_grids.count():
            widget = self.result_grids.widget(0)
            self.result_grids.removeTab(0)
            widget.deleteLater()
        self.results_table, self.results_model = self.create_result_grid([], [])
        self.result_grids.addTab(self.results_table, "R1 (0)")
        self.result_grids.blockSignals(False)
        self.result_grids.tabBar().hide()
        self.schedule_result_search()
        self.count_btn.setEnabled(False)
        self.results_text.clear()
        self.plan_widget.reset()
        self.clear_executed_sql()
        self._stages_reset()
        self.set_results_footer("info", "Vista previa: maximo 1.000 filas y 8 MiB.")
        self.log_message("🗑️ Resultados limpios")
    
    def start_loading_animation(self):
        """Mostrar indicador de carga"""
        self.loading_label.setVisible(True)
    
    def stop_loading_animation(self):
        """Ocultar indicador de carga"""
        self.loading_label.setVisible(False)

    # Colores del marco del tiempo de ejecución mientras hay una consulta en curso.
    ELAPSED_FRAME_COLORS = ("#0078d4", "#0097a7", "#2e7d32", "#ef6c00")

    # Etapas de ejecución para la barra de S9: nombre, etiqueta y color activo.
    STAGE_DEFS = (
        {"key": "connect", "label": "Conectar", "color": "#1976d2"},
        {"key": "execute", "label": "Ejecutar", "color": "#ef6c00"},
        {"key": "receive", "label": "Respuesta", "color": "#7b1fa2"},
        {"key": "present", "label": "Presentar", "color": "#2e7d32"},
    )
    STAGE_INFO = {
        "connect": ("Conectar",
                    "Abre la conexión: red, autenticación (Entra ID/SQL) y base de datos.",
                    "Dónde: red y servidor. El cliente solo inicia el apretón de manos."),
        "execute": ("Ejecutar",
                    "Envía el batch; el motor lo compila y lo pone en marcha.",
                    "Dónde: servidor. El cliente espera el primer resultado."),
        "receive": ("Respuesta",
                    "Lee filas y mensajes del driver mientras el servidor produce.",
                    "Dónde: servidor → red → cliente."),
        "present": ("Presentar",
                    "Arma grillas, Messages y pie con lo recibido.",
                    "Dónde: cliente (tu equipo)."),
    }
    STAGE_OUTCOME_TEXT = {
        "ok": "✔ Lista",
        "partial": "⚠ Parcial",
        "error": "❌ Error",
        "timeout": "⏱ Timeout",
        "cancelled": "⛔ Cancelada",
    }

    def _set_elapsed_frame(self, color):
        """Pinta el rectángulo que enmarca el tiempo de ejecución."""
        self.elapsed_label.setStyleSheet(
            f"QLabel {{ border: 2px solid {color}; border-radius: 4px; "
            f"padding: 2px 6px; background: #ffffff; color: #212121; }}"
        )

    def update_elapsed_time(self):
        self._tick_stages()
        total = int(time.monotonic() - self._query_started)
        hours, rest = divmod(total, 3600)
        minutes, seconds = divmod(rest, 60)
        self.elapsed_label.set_elapsed(hours, minutes, seconds)
        if self.elapsed_timer.isActive() and total != self._elapsed_last_second:
            self._elapsed_last_second = total
            self._elapsed_color_index = (self._elapsed_color_index + 1) % len(self.ELAPSED_FRAME_COLORS)
            self._set_elapsed_frame(self.ELAPSED_FRAME_COLORS[self._elapsed_color_index])
    
    def copy_results(self, mode="auto"):
        """Copiar la grilla visible en formato tabla (TSV).

        mode: auto (selección si la hay, si no todo con cabecera),
        header (alcance actual con cabecera), plain (alcance actual
        sin cabecera) o all (todo con cabecera, ignora la selección).
        """
        import io
        model = self.results_model
        selected = set()
        selection_model = self.results_table.selectionModel()
        if selection_model is not None and mode != "all":
            for index in selection_model.selectedIndexes():
                selected.add((index.row(), index.column()))
        if selected:
            rows = sorted({row for row, _ in selected})
            columns = sorted({column for _, column in selected})
            cells = [[model.rows[row][column] for column in columns] for row in rows]
            header = [model.columns[column] for column in columns]
            scope = f"selección ({len(rows)}x{len(columns)})"
        else:
            cells = [list(row) for row in model.rows]
            header = list(model.columns)
            scope = "todo"
        with_header = mode in ("all", "header") or (mode == "auto" and not selected)
        output = io.StringIO()
        writer = csv.writer(output, delimiter="\t")
        if with_header:
            writer.writerow(header)
        writer.writerows(cells)
        QApplication.clipboard().setText(output.getvalue())
        if not cells and not header:
            self.log_message("Sin celdas para copiar.")
        elif with_header:
            self.log_message(f"📋 Copiado {scope} con cabecera; no incluye las filas recortadas.")
        else:
            self.log_message(f"📋 Copiado {scope} sin cabecera; no incluye las filas recortadas.")

    @staticmethod
    def executed_sql_stats(sql):
        """Contar líneas, caracteres y comentarios del SQL mostrado."""
        text = sql or ""
        lines = text.splitlines()
        dash_comments = sum(1 for line in lines if line.strip().startswith("--"))
        block_comments = text.count("/*")
        return {
            "lines": len(lines),
            "chars": len(text),
            "dash_comments": dash_comments,
            "block_comments": block_comments,
        }

    def executed_sql_result_rows(self):
        """Filas del resultado actual para el pie de la pestaña SQL."""
        if getattr(self, "_disk_path", None):
            return self._disk_rows
        return sum(len(preview.get("rows", [])) for preview in (self._result_sets or []))

    def set_executed_sql(self, sql, source=None):
        """Guardar el SQL enviado al servidor y mostrarlo (solo lectura)."""
        self._executed_sql = sql or ""
        self._executed_sql_source = source
        self.executed_sql_view.setPlainText(self._executed_sql)
        self.refresh_sql_footer()

    def clear_executed_sql(self):
        """Limpiar la pestaña SQL (se llama antes de cada ejecución)."""
        self._executed_sql = ""
        self._executed_sql_source = None
        self.executed_sql_view.clear()
        self.executed_sql_info.setText("Sin SQL ejecutado.")

    def refresh_sql_footer(self):
        """Actualizar el pie con líneas, comentarios, filas y archivo de origen."""
        if not self._executed_sql:
            self.executed_sql_info.setText("Sin SQL ejecutado.")
            return
        stats = self.executed_sql_stats(self._executed_sql)
        source = self._executed_sql_source
        if source:
            origin = f"{Path(source).parent.name}/{Path(source).name}"
        else:
            origin = "sesión libre (sin archivo)"
        self.executed_sql_info.setText(
            f"Líneas: {stats['lines']} | Caracteres: {stats['chars']} | "
            f"Comentarios: {stats['dash_comments']} línea(s) --, "
            f"{stats['block_comments']} bloque(s) /* */ | "
            f"Filas resultado: {self.executed_sql_result_rows()}\n"
            f"Archivo: {origin}")
        self.executed_sql_info.setToolTip(str(source) if source else "")

    def copy_executed_sql(self):
        """Copiar al portapapeles el SQL de la pestaña SQL."""
        if not self._executed_sql:
            self.log_message("Sin SQL ejecutado para copiar.")
            return
        QApplication.clipboard().setText(self._executed_sql)
        self.log_message("📋 SQL ejecutado copiado.")

    def goto_sql_origin(self):
        """Cargar en el panel de ejecución el archivo origen del SQL mostrado."""
        source = self._executed_sql_source
        if not source:
            self.log_message("El SQL actual no tiene archivo de origen (sesión libre).")
            return
        path = Path(source)
        if not path.is_file():
            self.log_message(f"❌ No existe el archivo de origen: {source}")
            return
        self._app.open_file_in_tab(str(path))

    def _stages_reset(self):
        """Dejar la barra de etapas en reposo (sin ejecución)."""
        count = len(self.STAGE_DEFS)
        self._stage_status = ["idle"] * count
        self._stage_start = [None] * count
        self._stage_end = [None] * count
        self._stages_total_start = None
        self._stages_total_end = None
        self._stage_outcome = None
        self._render_stages()

    def _stages_begin(self):
        """Reiniciar la barra al arrancar una ejecución: Conectar activa."""
        self._stages_reset()
        now = time.monotonic()
        self._stages_total_start = now
        self._stage_status[0] = "active"
        self._stage_start[0] = now
        self._render_stages()

    def _stage_active_index(self):
        for index, status in enumerate(self._stage_status):
            if status == "active":
                return index
        return None

    def _stage_complete(self, index, when=None):
        """Marcar una etapa como terminada (conserva su inicio real)."""
        moment = time.monotonic() if when is None else when
        if self._stage_status[index] in ("done", "failed", "warn"):
            return
        if self._stage_start[index] is None:
            self._stage_start[index] = moment
        self._stage_end[index] = moment
        self._stage_status[index] = "done"

    def _stage_activate(self, index, when=None):
        """Avanzar hasta una etapa; lo anterior queda terminado al instante."""
        moment = time.monotonic() if when is None else when
        if self._stage_outcome is not None:
            return
        current = self._stage_active_index()
        if current is not None and index <= current:
            return
        for past in range(index):
            self._stage_complete(past, moment)
        if self._stage_status[index] == "idle":
            self._stage_status[index] = "active"
            self._stage_start[index] = moment
        self._render_stages()

    def _on_worker_stage(self, name):
        """Evento del worker: solo 'connected' (conexión establecida)."""
        if self._stage_outcome is not None:
            return
        if name == "connected":
            self._stage_complete(0)
            self._stage_activate(1)

    def _stages_progress_seen(self):
        """Primeros datos en curso: la ejecución ya corre, llega respuesta."""
        if self._stage_outcome is not None:
            return
        self._stage_activate(2)

    def _stages_final_seen(self):
        """Resultado final recibido: pasa a formateo y presentación."""
        if self._stage_outcome is not None:
            return
        self._stage_complete(2)
        self._stage_activate(3)

    def _stages_finish(self, outcome):
        """Cerrar la barra en un estado terminal real: nunca queda colgada.

        outcome: success | partial | error | timeout | cancelled.
        """
        if outcome == "success":
            outcome = "ok"
        if self._stage_outcome is not None:
            return
        now = time.monotonic()
        if self._stages_total_start is None:
            self._stages_total_start = now
        active = self._stage_active_index()
        if outcome == "ok":
            for index in range(len(self.STAGE_DEFS)):
                self._stage_complete(index, now)
        elif outcome == "partial":
            for index in range(3):
                self._stage_complete(index, now)
            if self._stage_start[3] is None:
                self._stage_start[3] = now
            self._stage_end[3] = now
            self._stage_status[3] = "warn"
        else:
            target = active if active is not None else 0
            if self._stage_start[target] is None:
                self._stage_start[target] = now
            self._stage_end[target] = now
            self._stage_status[target] = "failed"
        self._stages_total_end = now
        self._stage_outcome = outcome
        self._render_stages()
        if self.stages_follow():
            self._stages_follow = False
            self._sync_follow_button()
            self.show_live_messages()

    def _stage_elapsed(self, index, now):
        start = self._stage_start[index]
        if start is None:
            return 0.0
        end = self._stage_end[index]
        return max(0.0, (end if end is not None else now) - start)

    def _render_stages(self):
        """Pintar las 4 fichas y el total según el estado real."""
        if not getattr(self, "stage_chips", None):
            return
        now = time.monotonic()
        symbols = {"idle": "○", "active": "●", "done": "✔",
                   "failed": "✖", "warn": "⚠"}
        last = len(self.STAGE_DEFS) - 1
        for index, definition in enumerate(self.STAGE_DEFS):
            status = self._stage_status[index]
            elapsed = self.format_duration(self._stage_elapsed(index, now))
            text = f"{symbols[status]} {definition['label']}\n{elapsed}"
            self.stage_chips[index].setText(text)
            if index == 0:
                corners = ("border-top-left-radius: 4px; border-bottom-left-radius: 4px; "
                           "border-top-right-radius: 0px; border-bottom-right-radius: 0px;")
            elif index == last:
                corners = ("border-top-right-radius: 4px; border-bottom-right-radius: 4px; "
                           "border-top-left-radius: 0px; border-bottom-left-radius: 0px;")
            else:
                corners = "border-radius: 0px;"
            base = "font-size: 10px; padding: 2px; " + corners
            if status == "active":
                color = definition["color"]
                style = (f"QLabel {{ border: 2px solid {color}; color: {color}; "
                         f"background: #ffffff; {base}"
                         f"font-weight: bold; }}")
            elif status == "done":
                style = ("QLabel { border: 1px solid #2e7d32; color: #1b5e20; "
                         f"background: #e8f5e9; {base}" + "}")
            elif status == "failed":
                style = ("QLabel { border: 2px solid #c62828; color: #ffffff; "
                         f"background: #c62828; {base}"
                         f"font-weight: bold; }}")
            elif status == "warn":
                style = ("QLabel { border: 2px solid #f9a825; color: #7a5c00; "
                         f"background: #fff8e1; {base}"
                         f"font-weight: bold; }}")
            else:
                style = ("QLabel { border: 1px solid #9e9e9e; color: #9e9e9e; "
                         f"background: transparent; {base}" + "}")
            self.stage_chips[index].setStyleSheet(style)
        if self._stage_outcome is not None:
            total = self.format_duration(
                max(0.0, (self._stages_total_end or now)
                    - (self._stages_total_start or now)))
            self.stages_total.setText(
                f"{self.STAGE_OUTCOME_TEXT[self._stage_outcome]} {total}")
        elif self._stages_total_start is not None:
            total = self.format_duration(max(0.0, now - self._stages_total_start))
            self.stages_total.setText(f"En curso… {total}")
        else:
            self.stages_total.setText("Sin ejecución.")
        self._follow_active_stage()

    def _tick_stages(self):
        """Refrescar cronómetros mientras hay una ejecución en curso."""
        if (self.query_process is not None and self._stage_outcome is None
                and self._stages_total_start is not None):
            self._render_stages()

    def _refresh_stage_tips(self):
        """Tooltip estático por etapa: qué hace y dónde trabaja + pista de clic."""
        for index, definition in enumerate(self.STAGE_DEFS):
            info = self.STAGE_INFO.get(definition["key"])
            if info is None or index >= len(self.stage_chips):
                continue
            label, what, where = info
            self.stage_chips[index].setToolTip(
                f"{label}\n{what}\n{where}\nClic para ver el detalle de la ejecución.")

    def eventFilter(self, watched, event):
        """Clic en una ficha de etapa → su log en el panel de mensajes."""
        try:
            chips = getattr(self, "stage_chips", []) or []
        except (AttributeError, RuntimeError):
            return False
        if (event is not None and event.type() == QEvent.Type.MouseButtonPress
                and watched in chips):
            button = getattr(event, "button", lambda: None)()
            if button == Qt.MouseButton.LeftButton:
                self._on_stage_chip_clicked(chips.index(watched))
                return True
        return super().eventFilter(watched, event)

    def _on_stage_chip_clicked(self, index):
        """Clic manual en una ficha: muestra su log y toma el control del seguimiento."""
        self.show_stage_detail(self.STAGE_DEFS[index]["key"])
        if getattr(self, "_stages_follow", False):
            self._stages_follow = False
            self._sync_follow_button()

    def stages_follow(self):
        """True si el seguimiento automático de etapas está activo."""
        return bool(getattr(self, "_stages_follow", False))

    def set_stages_follow(self, enabled):
        """Activar/desactivar el seguimiento: el panel sigue a la etapa en curso."""
        self._stages_follow = bool(enabled)
        self._sync_follow_button()
        if self._stages_follow:
            active = self._stage_active_index()
            if active is None and self._stages_total_start is not None:
                active = 0
            if active is not None:
                self.show_stage_detail(self.STAGE_DEFS[active]["key"])
        elif getattr(self, "messages_mode", "live") == "stage":
            self.show_live_messages()

    def _sync_follow_button(self):
        button = getattr(self, "stages_follow_btn", None)
        if button is None:
            return
        following = self.stages_follow()
        button.blockSignals(True)
        button.setChecked(following)
        button.blockSignals(False)
        button.setText("● ETAPAS" if following else "ETAPAS")

    def _follow_active_stage(self):
        """Con seguimiento activo, mostrar el log de la etapa en curso."""
        if not self.stages_follow() or self._stage_outcome is not None:
            return
        active = self._stage_active_index()
        if active is None:
            return
        key = self.STAGE_DEFS[active]["key"]
        if self.messages_stage != key or self.messages_mode != "stage":
            self.show_stage_detail(key)

    def _stage_line_state(self, index):
        """Estado legible de una etapa: símbolo, etiqueta y tiempo acumulado."""
        symbols = {"idle": "○ en espera", "active": "● en curso", "done": "✔ lista",
                   "failed": "✖ error", "warn": "⚠ parcial"}
        status = self._stage_status[index] if index < len(self._stage_status) else "idle"
        return (f"{symbols.get(status, status)} · "
                f"{self.format_duration(self._stage_elapsed(index, time.monotonic()))}")

    def stage_detail_lines(self, key):
        """Log conciso de una etapa para el panel de mensajes."""
        order = [definition["key"] for definition in self.STAGE_DEFS]
        label = dict((definition["key"], definition["label"]) for definition in self.STAGE_DEFS).get(key, key)
        context = self._footer_context()
        lines = [f"🔍 Detalle etapa: {label}"]
        if all(value is None for value in (self._stages_total_start, self._query_started_wall)):
            lines.append("Sin ejecución registrada en esta pestaña.")
            info = self.STAGE_INFO.get(key)
            if info:
                lines.extend([info[1], info[2]])
            return lines
        lines.append(f"Operación: {self._execution_label(context)} | "
                     f"{self._connection_summary(context)}")
        if key in order:
            lines.append(f"Estado: {self._stage_line_state(order.index(key))}")
        if key == "connect":
            account, mode = self._footer_account(context)
            lines.append(f"Destino: {context.get('alias') or '—'} ({context.get('host') or '—'}) · "
                         f"BD: {context.get('database') or '—'} · Cuenta: {account} ({mode})")
        elif key == "execute":
            query = (getattr(self, "_query_context", {}) or {}).get("query", "")
            lines.append(f"Inicio: {self.format_wall(self._query_started_wall)}")
            lines.append(f"Timeout: {(getattr(self, '_query_context', {}) or {}).get('timeout', '—')} s")
            if query.strip():
                lines.append(f"SQL: {query.strip()[:200]}")
        elif key == "receive":
            sets = getattr(self, "_result_sets", []) or []
            rows = sum(len(preview.get("rows", [])) for preview in sets)
            lines.append(f"Conjuntos: {len(sets)} · Filas visibles: {rows}")
            limit = ((getattr(self, "_query_context", None) or {}).get("max_transitions")
                     or 100)
            seen = None
            partial = getattr(self, "_partial_result", None) or {}
            if isinstance(partial.get("transitions"), int):
                seen = partial["transitions"]
            elif isinstance(getattr(self, "_last_transitions", None), int):
                seen = self._last_transitions
            if seen is not None:
                lines.append(f"Transiciones: {seen}/{limit}")
            stopped = getattr(self, "_results_stopped", "")
            if stopped:
                lines.append(f"Nota: {stopped[:300]}")
                causa, accion = self.explain_error(stopped)
                lines.append(f"Causa probable: {causa}")
                lines.append(f"Acción sugerida: {accion}")
            elif self.query_process is not None:
                lines.append("Leyendo del servidor… mira Messages para el avance en vivo.")
        elif key == "present":
            sets = getattr(self, "_result_sets", []) or []
            lines.append(f"Grillas: {len(sets)} · Pie: {self.footer_full_text().splitlines()[0][:160]}")
        return lines

    def show_stage_detail(self, key):
        """Mostrar el log de una etapa donde hoy viven los mensajes del sistema."""
        self.messages_mode = "stage"
        self.messages_stage = key
        self.messages_title_btn.setText("◀ MENSAJES SISTEMA")
        self.app_messages_list.clear()
        for line in self.stage_detail_lines(key):
            item = QListWidgetItem(line)
            item.setToolTip(line)
            color = self.app_message_color(line)
            if color is not None:
                item.setForeground(QBrush(color))
            self.app_messages_list.addItem(item)
        self.app_messages_list.scrollToTop()

    def show_live_messages(self):
        """Volver a los mensajes en vivo (incluye lo llegado durante el detalle)."""
        self.messages_mode = "live"
        self.messages_stage = None
        self.messages_title_btn.setText("MENSAJES SISTEMA")
        self._rebuild_app_messages()

    def _rebuild_app_messages(self):
        """Reconstruir la lista desde el Log (límite de mensajes)."""
        self.app_messages_list.clear()
        if not hasattr(self, "messages_log"):
            return
        for raw in self.messages_log.toPlainText().splitlines()[-MAX_APP_MESSAGES:]:
            text = raw.strip()
            if not text:
                continue
            body = text[11:].strip() if text.startswith("[") and "]" in text[:12] else text
            item = QListWidgetItem(text)
            item.setToolTip(body)
            color = self.app_message_color(body)
            if color is not None:
                item.setForeground(QBrush(color))
            self.app_messages_list.addItem(item)
        self.app_messages_list.scrollToBottom()

    @staticmethod
    def sanitize_export_stem(text):
        """Nombre seguro para archivos: sin separadores ni reservados."""
        cleaned = "".join("_" if char in '/\\:*?"<>|' else char
                          for char in str(text or "").strip())
        return cleaned or "servidor"

    def export_server_name(self):
        """Alias de la conexión del resultado (o activa) para nombrar archivos."""
        for candidate in (getattr(self, "_result_context", None),
                          getattr(self, "_query_context", None),
                          getattr(self, "current_connection", None)):
            if candidate and candidate.get("alias"):
                return self.sanitize_export_stem(candidate.get("alias"))
        return "servidor"

    def default_export_filename(self, extension):
        """<servidor>-aaaammdd_hhmmss.<ext> para las exportaciones."""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"{self.export_server_name()}-{stamp}.{extension.lstrip('.')}"

    def build_export_dialog(self, caption, default_path, file_filter):
        """Diálogo propio ancho con nombre editable (copiar/pegar)."""
        dialog = QFileDialog(self, caption, str(Path(default_path).parent))
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setNameFilter(file_filter)
        dialog.selectFile(Path(default_path).name)
        dialog.resize(960, 620)
        dialog.setMinimumWidth(760)
        for edit in dialog.findChildren(QLineEdit):
            edit.setReadOnly(False)
            edit.setMinimumWidth(420)
        return dialog

    def export_save_path(self, caption, default_path, file_filter):
        """Pedir ruta de guardado; ("", "") si se cancela."""
        dialog = self.build_export_dialog(caption, default_path, file_filter)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = dialog.selectedFiles()
            if selected:
                return selected[0], dialog.selectedNameFilter()
        return "", ""

    def export_results(self, kind=None):
        """Export results"""
        if self.export_process is not None:
            self.log_message("Ya hay una exportacion en curso.")
            return
        if kind not in ("csv", "json", "xlsx"):
            kind = None
        default_kind = kind or "csv"
        default_path = os.path.join(os.path.expanduser("~/Downloads"),
                                    self.default_export_filename(default_kind))
        file_path, selected_format = self.export_save_path(
            "Exportar vistas previas", default_path,
            f"{kind.upper()} (*.{kind})" if kind else "CSV (*.csv);;JSON (*.json);;XLSX (*.xlsx)"
        )
        if not file_path:
            return
        suffix = Path(file_path).suffix.lower().lstrip(".")
        kind = kind or (suffix if suffix in ("csv", "json", "xlsx") else
                        "xlsx" if "xlsx" in selected_format.lower() else
                        "json" if "json" in selected_format.lower() else "csv")
        if suffix != kind:
            file_path += "." + kind
        previews = self._result_sets or [
            {"columns": self.results_model.columns, "rows": self.results_model.rows}
        ]
        # Snapshot before starting: clearing/rerunning a query must not change this export.
        try:
            descriptor, temporary = tempfile.mkstemp(
                dir=Path(file_path).parent, suffix="." + kind)
            os.close(descriptor)
        except OSError as error:
            self.log_message(f"❌ Error al exportar: {error}")
            return
        request = {"path": file_path, "kind": kind, "previews": previews, "temporary": temporary}
        self.log_message(f"Exportando .{kind}: solo vistas previas cargadas.")
        self.start_document_worker(
            "export_process", "result_export.py", request,
            lambda result: self.log_message(
                f"✅ Vista previa exportada a: {file_path}; no es una exportación completa."),
            30000,
        )

    def _export_previews_payload(self):
        """Vistas previas cargadas (o la grilla actual si no hay ejecuciones)."""
        return self._result_sets or [
            {"columns": self.results_model.columns, "rows": self.results_model.rows}
        ]

    def _export_temp_file(self, file_path, suffix):
        try:
            descriptor, temporary = tempfile.mkstemp(
                dir=Path(file_path).parent, suffix=suffix)
            os.close(descriptor)
            return temporary
        except OSError as error:
            self.log_message(f"❌ Error al exportar: {error}")
            return None

    def export_sets(self, kind):
        """Un archivo por result set en una carpeta (vistas previas)."""
        if self.export_process is not None:
            self.log_message("Ya hay una exportacion en curso.")
            return
        if kind not in ("csv", "json", "xlsx"):
            self.log_message(f"❌ Formato no soportado: {kind}.")
            return
        directory = QFileDialog.getExistingDirectory(
            self, f"Carpeta para un archivo por resultado (.{kind})",
            os.path.expanduser("~/Downloads"))
        if not directory:
            return
        request = {"mode": "sets", "kind": kind, "dir": directory,
                   "prefix": self.default_export_filename(kind).rsplit(".", 1)[0],
                   "previews": self._export_previews_payload()}
        self.log_message(f"Exportando por conjunto .{kind}: solo vistas previas cargadas.")
        self.start_document_worker(
            "export_process", "result_export.py", request,
            lambda result: self.log_message(
                f"✅ {len(result.get('files', []))} archivos .{kind} en: {directory}"),
            30000,
        )

    def export_bundle(self):
        """Paquete ZIP: query + resultados + plan + mensajes + meta."""
        if self.export_process is not None:
            self.log_message("Ya hay una exportacion en curso.")
            return
        default_path = os.path.join(os.path.expanduser("~/Downloads"),
                                        self.default_export_filename("zip"))
        file_path, _ = self.export_save_path(
            "Paquete completo (.zip)", default_path, "ZIP (*.zip)")
        if not file_path:
            return
        if not file_path.lower().endswith(".zip"):
            file_path += ".zip"
        temporary = self._export_temp_file(file_path, ".zip")
        if temporary is None:
            return
        connection = self.current_connection or {}
        request = {"mode": "bundle", "path": file_path, "temporary": temporary,
                   "bundle": {
                       "query": self.query_editor.toPlainText()[:200000],
                       "connection": {key: connection.get(key, "") for key in
                                      ("alias", "host", "database", "env")},
                       "exported_at": datetime.now().isoformat(timespec="seconds"),
                       "duration_s": self._last_duration,
                       "notice": self.results_notice.text(),
                       "previews": self._export_previews_payload(),
                       "plan": getattr(self.plan_widget, "_plan", None) or {},
                       "messages": self.messages_log.toPlainText().splitlines()[-500:],
                   }}
        self.log_message("📦 Exportando paquete completo...")
        self.start_document_worker(
            "export_process", "result_export.py", request,
            lambda result: self.log_message(f"✅ Paquete completo en: {file_path}"),
            60000,
        )

    def export_html_report(self):
        """Reporte HTML autocontenido: resumen + grillas + plan + mensajes."""
        if self.export_process is not None:
            self.log_message("Ya hay una exportacion en curso.")
            return
        default_path = os.path.join(os.path.expanduser("~/Downloads"),
                                        self.default_export_filename("html"))
        file_path, _ = self.export_save_path(
            "Reporte (.html)", default_path, "HTML (*.html)")
        if not file_path:
            return
        if not file_path.lower().endswith((".html", ".htm")):
            file_path += ".html"
        temporary = self._export_temp_file(file_path, ".html")
        if temporary is None:
            return
        connection = self.current_connection or {}
        request = {"mode": "html", "path": file_path, "temporary": temporary,
                   "report": {
                       "query": self.query_editor.toPlainText()[:200000],
                       "connection": {key: connection.get(key, "") for key in
                                      ("alias", "host", "database", "env")},
                       "exported_at": datetime.now().isoformat(timespec="seconds"),
                       "duration_s": self._last_duration,
                       "notice": self.results_notice.text(),
                       "previews": self._export_previews_payload(),
                       "plan": getattr(self.plan_widget, "_plan", None) or {},
                       "messages_tab": self.results_text.toPlainText(),
                       "messages": self.messages_log.toPlainText().splitlines()[-500:],
                   }}
        self.log_message("📄 Exportando reporte HTML...")
        self.start_document_worker(
            "export_process", "result_export.py", request,
            lambda result: self.log_message(f"✅ Reporte HTML en: {file_path}"),
            60000,
        )

    def export_full(self, kind):
        """Exportar TODO (completo, sin límite) re-ejecutando el SELECT actual."""
        if self.query_process is not None:
            self.log_message("⚠️ Ya hay una consulta en ejecución. Cancélala antes de exportar todo.")
            return
        if self.export_process is not None:
            self.log_message("Ya hay una exportacion en curso.")
            return
        if kind not in ("csv", "json", "xlsx"):
            self.log_message(f"❌ Formato no soportado: {kind}.")
            return
        if not self.current_connection:
            self.log_message("❌ No hay conexión activa. Haz clic en 'Conectar' primero.")
            return
        query_text = self.query_for_run()
        if not query_text.strip():
            self.log_message("❌ La query está vacía")
            return
        default_path = os.path.join(os.path.expanduser("~/Downloads"),
                                        self.default_export_filename(kind))
        file_path, _ = self.export_save_path(
            f"Exportar TODO (completo, .{kind})", default_path,
            f"{kind.upper()} (*.{kind})")
        if not file_path:
            return
        if not file_path.lower().endswith(f".{kind}"):
            file_path += f".{kind}"
        temporary = self._export_temp_file(file_path, f".{kind}")
        if temporary is None:
            return
        settings = self._app._saved_query_settings
        self.start_sql_task(dict(
            self.current_connection, query=query_text, operation="full_export",
            kind=kind, path=file_path, temporary=temporary, timeout=600,
            ram_percent=settings["ram_percent"] if settings["ram_enabled"] else 0))

    def log_message(self, message):
        """Log a message"""
        cursor = self.messages_log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        timestamp = datetime.now().strftime("%H:%M:%S")
        cursor.insertText(f"[{timestamp}] {message}\n")
        self.messages_log.setTextCursor(cursor)
        self.append_app_message(message, timestamp)

    def append_app_message(self, message, timestamp=None):
        """Agregar mensaje a la sección MENSAJES en orden de aparición."""
        messages_list = getattr(self, "app_messages_list", None)
        if messages_list is None:
            return
        if getattr(self, "messages_mode", "live") == "stage":
            return
        stamp = timestamp or datetime.now().strftime("%H:%M:%S")
        item = QListWidgetItem(f"[{stamp}] {message}")
        item.setToolTip(message)
        color = self.app_message_color(message)
        if color is not None:
            item.setForeground(QBrush(color))
        messages_list.addItem(item)
        while messages_list.count() > MAX_APP_MESSAGES:
            messages_list.takeItem(0)
        messages_list.scrollToBottom()

    @staticmethod
    def app_message_color(message):
        """Color según tipo de mensaje (None = color por defecto)."""
        text = (message or "").strip()
        if text.startswith(("❌", "⛔")) or "Traceback" in text:
            return QColor("#c62828")
        if text.startswith("⚠️"):
            return QColor("#b26a00")
        if text.startswith("✅"):
            return QColor("#2e7d32")
        if text.startswith(("⏳", "🔍", "📋", "⭐", "📁", "🗑️", "🔃", "🛡️", "📄", "🔗", "🖥️", "👤")):
            return QColor("#1565c0")
        return None

    def clear_app_messages(self):
        """Limpiar la lista de mensajes del aplicativo."""
        if getattr(self, "messages_mode", "live") == "stage":
            self.show_live_messages()
            return
        if getattr(self, "app_messages_list", None) is not None:
            self.app_messages_list.clear()
            self.log_message("🗑️ Mensajes limpiados")


class SessionCollection:
    """Agrupa pestañas de sesión bajo una misma conexión (solo en memoria)."""

    def __init__(self, name):
        self.name = name
        self.connection = None
        self.tabs = []
        self.current = 0

    def label(self):
        conn = self.connection or {}
        base = f"📁 {self.name}"
        if conn.get("alias"):
            base += f" — {conn['alias']}"
            if conn.get("env"):
                base += f" ({conn['env']})"
        else:
            base += " — sin conexión"
        count = len(self.tabs)
        base += f" · {count} pestaña" + ("" if count == 1 else "s")
        return base

    @staticmethod
    def conn_key(connection):
        if not connection:
            return None
        return (connection.get("host"), connection.get("database"),
                connection.get("alias"))

class CloudSqlOpsApp(QMainWindow):
    """Main application window"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SQLPlanLab - Azure SQL Query Manager")
        self.setGeometry(100, 100, 1800, 1000)
        if APP_ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(APP_ICON_PATH)))
        
        # Initialize backend managers
        # (ConfigManager migra ~/.cloudsqlops -> ~/.config/sqlplanlab al iniciar.)
        self.config = ConfigManager()
        self.cache = CacheManager()
        self.audit = AuditLogger()
        
        # Colecciones de sesiones (cada una con su propia conexión)
        self.collections = []
        self.active_collection = None
        self._collection_counter = 0
        self._tree_conn_key = None
        self._switching_collection = False
        self._projects_width = PROJECTS_BASE_WIDTH
        self._database_width = 220
        self._editor_maximized = False
        self._maximized_memory = {}
        self._script_counter = 0
        self._tabs_ready = False

        # Setup UI: arranque directo al editor, sesión desconectada.
        # La conexión se abre a demanda con el botón ⚙️ Conexión.
        self.setup_ui()
        self.setup_auto_save()
    
    def setup_ui(self):
        """Setup the main UI"""
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()

        session_container = QWidget()
        session_layout = QHBoxLayout(session_container)
        session_layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # ===== LEFT PANEL: PROJECTS TREE =====
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(5, 5, 5, 5)
        
        projects_heading = QHBoxLayout()
        projects_heading.setContentsMargins(0, 0, 0, 0)
        projects_heading.addWidget(QLabel("📁 PROYECTOS"), 1)
        self.hide_projects_btn = QToolButton()
        self.hide_projects_btn.setText("«")
        self.hide_projects_btn.setToolTip("Ocultar panel de proyectos (S1)")
        self.hide_projects_btn.clicked.connect(lambda: self.set_projects_visible(False))
        projects_heading.addWidget(self.hide_projects_btn)
        left_layout.addLayout(projects_heading)
        self.project_filter = QLineEdit()
        self.project_filter.setPlaceholderText("🔍 Buscar en proyectos...")
        self.project_filter.setClearButtonEnabled(True)
        self.project_filter.setToolTip("Filtra carpetas y archivos por nombre")
        left_layout.addWidget(self.project_filter)
        tree_tools = QHBoxLayout()
        tree_tools.setContentsMargins(0, 0, 0, 0)
        self.expand_all_btn = QPushButton("⤢")
        self.expand_all_btn.setToolTip("Expandir todo")
        self.expand_all_btn.setFixedWidth(44)
        tree_tools.addWidget(self.expand_all_btn)
        self.collapse_all_btn = QPushButton("⤡")
        self.collapse_all_btn.setToolTip("Contraer todo")
        self.collapse_all_btn.setFixedWidth(44)
        tree_tools.addWidget(self.collapse_all_btn)
        self.projects_wide_btn = QPushButton("⇔")
        self.projects_wide_btn.setCheckable(True)
        self.projects_wide_btn.setToolTip("Ancho +30% (clic de nuevo para volver)")
        self.projects_wide_btn.setFixedWidth(44)
        tree_tools.addWidget(self.projects_wide_btn)
        left_layout.addLayout(tree_tools)
        self.projects_tree = ProjectTreeWidget()
        self.projects_tree.itemDoubleClicked.connect(self.on_project_item_selected)
        self.projects_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.projects_tree.customContextMenuRequested.connect(self.show_project_context_menu)
        self.project_filter.textChanged.connect(self.projects_tree.apply_filter)
        self.expand_all_btn.clicked.connect(lambda: self.projects_tree.expandAll())
        self.collapse_all_btn.clicked.connect(lambda: self.projects_tree.collapseAll())
        self.projects_wide_btn.toggled.connect(self.set_projects_wide)
        left_layout.addWidget(self.projects_tree)
        
        # Crear carpeta button
        new_project_btn = QPushButton("➕ Nueva Carpeta")
        new_project_btn.clicked.connect(self.create_new_project)
        left_layout.addWidget(new_project_btn)
        
        # Agregar archivo button
        new_file_btn = QPushButton("📄 Nuevo Archivo SQL")
        new_file_btn.clicked.connect(self.create_new_sql_file)
        left_layout.addWidget(new_file_btn)
        

        # ===== MIDDLE PANEL: COLECCIONES + DATABASE TREE =====
        middle_panel = QWidget()
        middle_layout = QVBoxLayout(middle_panel)
        middle_layout.setContentsMargins(5, 5, 5, 5)

        middle_layout.addWidget(QLabel("📚 COLECCIONES DE SESIONES"))
        self.collections_list = QListWidget()
        self.collections_list.setMaximumHeight(120)
        self.collections_list.setToolTip("Cada colección agrupa pestañas bajo su propia conexión")
        self.collections_list.currentRowChanged.connect(self._on_collection_selected)
        middle_layout.addWidget(self.collections_list)
        self.collections_toolbar = QHBoxLayout()
        self.collections_toolbar.setContentsMargins(0, 0, 0, 0)
        self.collections_toolbar.setSpacing(2)
        compact_style = ("QToolButton { border: 1px solid transparent; border-radius: 4px; "
                         "padding: 2px; font-size: 13px; }"
                         "QToolButton:hover { background: #e8eaed; border: 1px solid #dadce0; }")

        def collection_tool(text, name, tooltip, slot, blue=False):
            button = QToolButton()
            button.setText(text)
            button.setObjectName(name)
            button.setToolTip(tooltip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(30, 26)
            if blue:
                button.setStyleSheet("QToolButton { background-color: #2196F3; color: white; "
                                     "border-radius: 4px; padding: 2px; font-size: 13px; font-weight: bold; }"
                                     "QToolButton:hover { background-color: #1e88e5; }")
            else:
                button.setStyleSheet(compact_style)
            button.clicked.connect(slot)
            self.collections_toolbar.addWidget(button)
            return button

        self.new_collection_btn = collection_tool(
            "+", "new_collection_btn", "Nueva colección (+): crear una colección de sesiones",
            self.new_collection)
        collection_tool("−", "delete_collection_btn",
                        "Eliminar la colección activa (sus pestañas se cierran)",
                        self.delete_collection)
        # Connection button (cambia la conexión de la colección activa)
        self.connection_btn = collection_tool(
            "⚙", "connection_btn", "Conexión (⚙): cambiar la conexión de la colección activa",
            self.show_connection_dialog, blue=True)
        collection_tool("💾", "save_sessions_btn",
                        "Guardar (💾): guardar todas las sesiones con su estado y resultados",
                        self.save_sessions)
        self.collections_toolbar.addStretch(1)
        middle_layout.addLayout(self.collections_toolbar)

        # Database tree
        database_heading = QHBoxLayout()
        database_heading.setContentsMargins(0, 0, 0, 0)
        database_heading.addWidget(QLabel("📊 BASE DE DATOS"), 1)
        self.hide_database_btn = QToolButton()
        self.hide_database_btn.setText("«")
        self.hide_database_btn.setToolTip("Ocultar panel de base de datos (S2)")
        self.hide_database_btn.clicked.connect(lambda: self.set_database_visible(False))
        database_heading.addWidget(self.hide_database_btn)
        middle_layout.addLayout(database_heading)
        self.db_filter_input = QLineEdit()
        self.db_filter_input.setPlaceholderText("🔍 Filtrar lo ya cargado...")
        self.db_filter_input.setClearButtonEnabled(True)
        self.db_filter_input.setToolTip("Filtra por nombre sobre la caché local (no consulta al servidor)")
        middle_layout.addWidget(self.db_filter_input)
        db_options_row = QHBoxLayout()
        db_options_row.setContentsMargins(0, 0, 0, 0)
        self.db_sort_combo = QComboBox()
        self.db_sort_combo.addItem("Nombre A-Z", "name")
        self.db_sort_combo.addItem("Esquema · nombre", "schema")
        self.db_sort_combo.setToolTip("Orden de los objetos")
        db_options_row.addWidget(self.db_sort_combo)
        self.db_group_combo = QComboBox()
        self.db_group_combo.addItem("Por tipo", "type")
        self.db_group_combo.addItem("Por esquema", "schema")
        self.db_group_combo.setToolTip("Agrupación raíz del árbol")
        db_options_row.addWidget(self.db_group_combo)
        middle_layout.addLayout(db_options_row)
        self.database_tree = DatabaseTreeWidget()
        middle_layout.addWidget(self.database_tree)
        self.db_filter_input.textChanged.connect(self.database_tree.set_filter)
        self.db_sort_combo.currentIndexChanged.connect(
            lambda: self.database_tree.set_order(self.db_sort_combo.currentData()))
        self.db_group_combo.currentIndexChanged.connect(
            lambda: self.database_tree.set_group(self.db_group_combo.currentData()))

        # ===== BLOC DE NOTAS TEMPORAL (debajo de S2, colapsable) =====
        notes_heading = QHBoxLayout()
        notes_heading.setContentsMargins(0, 0, 0, 0)
        self.notes_toggle_btn = QPushButton("📝 Notas ▲")
        self.notes_toggle_btn.setToolTip("Mostrar / ocultar el bloc de notas temporal (no se guarda en disco)")
        self.notes_toggle_btn.clicked.connect(self.toggle_notes_panel)
        notes_heading.addWidget(self.notes_toggle_btn, 1)
        self.notes_clear_btn = QPushButton("Limpiar")
        self.notes_clear_btn.setToolTip("Vaciar el bloc de notas")
        self.notes_clear_btn.clicked.connect(self.clear_notes)
        self.notes_clear_btn.setVisible(False)
        notes_heading.addWidget(self.notes_clear_btn)
        middle_layout.addLayout(notes_heading)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            "Bloc temporal (no se guarda): pega SQL enormes, tablas, fragmentos...")
        self.notes_edit.setFont(QFont("Monaco", 10))
        self.notes_edit.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.notes_edit.setVisible(False)
        middle_layout.addWidget(self.notes_edit, 1)
        # ===== BARRA BUSCAR / REEMPLAZAR DENTRO DE LA NOTA (igual que editor SQL) =====
        self.notes_search_bar = QWidget()
        notes_search_layout = QVBoxLayout(self.notes_search_bar)
        notes_search_layout.setContentsMargins(0, 0, 0, 0)
        notes_search_layout.setSpacing(0)
        notes_find_row = QWidget()
        notes_find_layout = QHBoxLayout(notes_find_row)
        notes_find_layout.setContentsMargins(4, 2, 4, 2)
        notes_find_layout.setSpacing(4)
        self.notes_replace_toggle_btn = QToolButton()
        self.notes_replace_toggle_btn.setText(">")
        self.notes_replace_toggle_btn.setToolTip("Mostrar reemplazar")
        self.notes_replace_toggle_btn.clicked.connect(self.toggle_notes_replace_row)
        notes_find_layout.addWidget(self.notes_replace_toggle_btn)
        self.notes_find_input = QLineEdit()
        self.notes_find_input.setPlaceholderText("🔍 Buscar en notas... (Ctrl+F)")
        self.notes_find_input.setClearButtonEnabled(True)
        self.notes_find_input.setToolTip("Texto a buscar dentro del bloc de notas")
        notes_find_layout.addWidget(self.notes_find_input, 1)
        self.notes_find_status = QLabel()
        notes_find_layout.addWidget(self.notes_find_status)
        self.notes_find_prev_btn = QToolButton()
        self.notes_find_prev_btn.setText("↑")
        self.notes_find_prev_btn.setToolTip("Anterior (Shift+Enter)")
        self.notes_find_prev_btn.clicked.connect(lambda checked=False: self.find_in_notes(True))
        notes_find_layout.addWidget(self.notes_find_prev_btn)
        self.notes_find_next_btn = QToolButton()
        self.notes_find_next_btn.setText("↓")
        self.notes_find_next_btn.setToolTip("Siguiente (Enter)")
        self.notes_find_next_btn.clicked.connect(lambda checked=False: self.find_in_notes())
        notes_find_layout.addWidget(self.notes_find_next_btn)
        self.notes_find_close_btn = QToolButton()
        self.notes_find_close_btn.setText("×")
        self.notes_find_close_btn.setToolTip("Cerrar búsqueda (Esc)")
        self.notes_find_close_btn.clicked.connect(lambda checked=False: self.close_notes_search())
        notes_find_layout.addWidget(self.notes_find_close_btn)
        notes_search_layout.addWidget(notes_find_row)
        self.notes_replace_row = QWidget()
        notes_replace_layout = QHBoxLayout(self.notes_replace_row)
        notes_replace_layout.setContentsMargins(4, 2, 4, 2)
        notes_replace_layout.setSpacing(4)
        notes_replace_layout.addWidget(QLabel("Reemplazar:"))
        self.notes_replace_input = QLineEdit()
        self.notes_replace_input.setPlaceholderText("Reemplazo...")
        self.notes_replace_input.setClearButtonEnabled(True)
        self.notes_replace_input.setToolTip("Texto de reemplazo")
        notes_replace_layout.addWidget(self.notes_replace_input, 1)
        self.notes_replace_btn = QPushButton("Reemplazar")
        self.notes_replace_btn.setToolTip("Reemplaza la coincidencia actual y pasa a la siguiente")
        self.notes_replace_btn.clicked.connect(self.replace_current_in_notes)
        notes_replace_layout.addWidget(self.notes_replace_btn)
        self.notes_replace_all_btn = QPushButton("Todo")
        self.notes_replace_all_btn.setToolTip("Reemplaza todas las coincidencias")
        self.notes_replace_all_btn.clicked.connect(self.replace_all_in_notes)
        notes_replace_layout.addWidget(self.notes_replace_all_btn)
        notes_search_layout.addWidget(self.notes_replace_row)
        self.notes_replace_row.hide()
        self.notes_search_bar.setVisible(False)
        middle_layout.addWidget(self.notes_search_bar)
        self.notes_find_timer = QTimer(self)
        self.notes_find_timer.setSingleShot(True)
        self.notes_find_timer.setInterval(200)
        self.notes_find_timer.timeout.connect(lambda: self.find_in_notes(False))
        self.notes_find_input.textChanged.connect(lambda _text: self.notes_find_timer.start())
        self.notes_find_input.returnPressed.connect(lambda: self.find_in_notes(False))
        self.notes_replace_input.returnPressed.connect(self.replace_current_in_notes)
        self.notes_edit.textChanged.connect(self.refresh_notes_search_status)
        bind_shortcut(self.notes_edit, QKeySequence.StandardKey.Find, self.open_notes_search)
        bind_shortcut(self.notes_search_bar, QKeySequence.StandardKey.Find, self.open_notes_search)
        bind_shortcut(self.notes_find_input, "Shift+Return", lambda: self.find_in_notes(True))
        bind_shortcut(self.notes_search_bar, "Esc", self.close_notes_search)

        self._projects_panel = left_panel
        self._database_panel = middle_panel
        splitter.addWidget(left_panel)
        splitter.addWidget(middle_panel)
        self.session_tabs = QTabWidget()
        self.session_tabs.setDocumentMode(True)
        self.session_tabs.setTabsClosable(True)
        self.session_tabs.tabCloseRequested.connect(self.close_session_tab)
        self.session_tabs.currentChanged.connect(self._on_session_changed)
        splitter.addWidget(self.session_tabs)
        splitter.setHandleWidth(7)
        splitter.setCollapsible(0, True)
        splitter.setCollapsible(1, True)
        splitter.setCollapsible(2, False)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([PROJECTS_BASE_WIDTH, 220, 1050])
        self.workspace_splitter = splitter
        session_layout.addWidget(splitter)
        self.history_show_button = QToolButton()
        self.history_show_button.setCheckable(True)
        self.history_show_button.setChecked(True)
        self.history_show_button.setText("»")
        self.history_show_button.setToolTip("Mostrar / ocultar historial de ejecuciones")
        self.history_show_button.toggled.connect(self._toggle_current_history)
        session_layout.addWidget(self.history_show_button, 0, Qt.AlignmentFlag.AlignTop)
        self.tabs.addTab(session_container, "📄 Query Editor")

        tabs_corner = QWidget()
        corner_layout = QHBoxLayout(tabs_corner)
        corner_layout.setContentsMargins(2, 0, 10, 0)
        corner_layout.setSpacing(3)
        self.panel_s1_toggle = QToolButton(tabs_corner)
        self.panel_s1_toggle.setText("S1")
        self.panel_s1_toggle.setCheckable(True)
        self.panel_s1_toggle.setChecked(True)
        self.panel_s1_toggle.setToolTip("Mostrar / ocultar panel de proyectos (S1)")
        self.panel_s1_toggle.toggled.connect(self.set_projects_visible)
        corner_layout.addWidget(self.panel_s1_toggle)
        self.panel_s2_toggle = QToolButton(tabs_corner)
        self.panel_s2_toggle.setText("S2")
        self.panel_s2_toggle.setCheckable(True)
        self.panel_s2_toggle.setChecked(True)
        self.panel_s2_toggle.setToolTip("Mostrar / ocultar panel de base de datos (S2)")
        self.panel_s2_toggle.toggled.connect(self.set_database_visible)
        corner_layout.addWidget(self.panel_s2_toggle)
        self.panel_s9_toggle = QToolButton(tabs_corner)
        self.panel_s9_toggle.setText("S9")
        self.panel_s9_toggle.setCheckable(True)
        self.panel_s9_toggle.setChecked(True)
        self.panel_s9_toggle.setToolTip("Mostrar / ocultar panel de ejecuciones (S9)")
        self.panel_s9_toggle.toggled.connect(self._toggle_current_history)
        corner_layout.addWidget(self.panel_s9_toggle)
        self.editor_maximize_btn = QToolButton(tabs_corner)
        self.editor_maximize_btn.setText("⛶")
        self.editor_maximize_btn.setCheckable(True)
        self.editor_maximize_btn.setChecked(False)
        self.editor_maximize_btn.setToolTip("Maximizar editor: oculta S1, S2 y S9 (clic de nuevo para restaurar)")
        self.editor_maximize_btn.toggled.connect(self.set_editor_maximized)
        corner_layout.addWidget(self.editor_maximize_btn)
        self.connection_info_label = ClickableLabel("🔴 Desconectado")
        self.connection_info_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.connection_info_label.setToolTip("Conexión de la colección activa (clic para ver detalles)")
        self.connection_info_label.clicked.connect(self.show_connection_details)
        self.connection_info_label.setStyleSheet("QLabel { background: #ffe0e0; padding: 1px 8px; border: 1px solid #ff6b6b; border-radius: 4px; font-size: 12px; }")
        corner_layout.addWidget(self.connection_info_label)
        self.tabs.setCornerWidget(tabs_corner, Qt.Corner.TopLeftCorner)

        self.tabs.addTab(self.create_audit_tab(), "📋 Audit Log")
        self.tabs.addTab(self.create_settings_tab(), "⚙️ Settings")

        layout.addWidget(self.tabs)

        self.status_label = self.statusBar()
        self.update_status()
        self._collection_counter += 1
        first = SessionCollection(f"Colección {self._collection_counter}")
        self.collections.append(first)
        self.active_collection = first
        self._new_session_tab(title="script1")
        self._tabs_ready = True
        self.update_connection_info()
        self._tree_conn_key = SessionCollection.conn_key(self.current_connection)
        self._refresh_collections_list()
        self._sync_panel_toggles()
        if not self.restore_sessions():
            if os.path.exists(self.sessions_file_path()):
                self.log_message("⚠️ No se pudieron cargar las sesiones guardadas; inicio desde cero.")
            else:
                self.log_message("ℹ️ Sin sesiones guardadas: inicio desde cero.")

    def setup_auto_save(self):
        """Configurar auto-guardado de archivos .sql cada 5 segundos"""
        self.auto_save_timer = QTimer()
        self.auto_save_timer.timeout.connect(self._autosave_all)
        self.auto_save_timer.start(5000)  # 5 segundos

    def _autosave_all(self):
        """Guardar los pendientes de las pestañas con auto-guardado activado."""
        for tab in self.all_session_tabs():
            if not tab._wants_autosave():
                continue
            try:
                tab.perform_auto_save()
            except OSError as error:
                tab.log_message(f"❌ No se pudo auto-guardar: {error}")

    # ===== PESTAÑAS DE SESION =====
    @property
    def current_connection(self):
        """Conexión de la colección activa (cada colección tiene la suya)."""
        if self.active_collection is not None:
            return self.active_collection.connection
        return None

    @current_connection.setter
    def current_connection(self, value):
        if self.active_collection is not None:
            self.active_collection.connection = value

    def session_tabs_list(self):
        """Pestañas de sesión reales (sin el botón +)."""
        tabs = []
        for index in range(self.session_tabs.count()):
            widget = self.session_tabs.widget(index)
            if isinstance(widget, QuerySessionTab):
                tabs.append(widget)
        return tabs

    def active_tab(self):
        """Pestaña de sesión actual (o la primera si cae en +)."""
        widget = self.session_tabs.currentWidget()
        if isinstance(widget, QuerySessionTab):
            return widget
        tabs = self.session_tabs_list()
        return tabs[0] if tabs else None

    def _new_session_tab(self, title=None, select=True):
        """Crear una pestaña vacía (script en memoria)."""
        if getattr(self, "_creating_tab", False):
            return None
        self._creating_tab = True
        try:
            self._script_counter += 1
            name = title or f"script{self._script_counter}"
            tab = QuerySessionTab(self)
            tab.tab_name = name
            tab.update_query_policy_label()
            plus_index = self._plus_index()
            if plus_index < 0:
                plus = QWidget()
                plus.setObjectName("plus_tab")
                self.session_tabs.addTab(plus, "+")
                plus_index = self.session_tabs.count() - 1
            self.session_tabs.insertTab(plus_index, tab, name)
            if self.active_collection is not None and tab not in self.active_collection.tabs:
                self.active_collection.tabs.append(tab)
            if select:
                self.session_tabs.setCurrentWidget(tab)
            self._refresh_collections_list()
            return tab
        finally:
            self._creating_tab = False

    def _plus_index(self):
        for index in range(self.session_tabs.count()):
            widget = self.session_tabs.widget(index)
            if widget is not None and widget.objectName() == "plus_tab":
                return index
        return -1

    def close_session_tab(self, index):
        """Cerrar una pestaña (con resguardos de ejecución y sin guardar)."""
        widget = self.session_tabs.widget(index)
        if widget is None or widget.objectName() == "plus_tab":
            return
        if not isinstance(widget, QuerySessionTab):
            self.session_tabs.removeTab(index)
            widget.deleteLater()
            return
        if widget.is_busy():
            widget.log_message("⚠️ Cancela la operación en curso antes de cerrar la pestaña.")
            return
        if widget._autosave_enabled:
            widget.perform_auto_save()
        if ((widget.current_file is None and widget.query_editor.toPlainText().strip())
                or (widget.current_file and widget.is_modified())):
            answer = QMessageBox.question(
                self, "Cerrar pestaña",
                f"La pestaña '{widget.tab_name}' tiene cambios sin guardar. ¿Cerrar de todos modos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        if widget.saved_executions:
            count = len(widget.saved_executions)
            answer = QMessageBox.question(
                self, "Cerrar pestaña",
                f"La pestaña '{widget.tab_name}' tiene {count} resultado(s) guardado(s) "
                "que se perderán (incluido el SQL de la pestaña). ¿Cerrar de todos modos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.session_tabs.removeTab(index)
        if self.active_collection is not None and widget in self.active_collection.tabs:
            self.active_collection.tabs.remove(widget)
        widget.deleteLater()
        if not self.session_tabs_list():
            self._new_session_tab()
        self._refresh_window_title()
        self._refresh_collections_list()

    def _on_session_changed(self, index):
        widget = self.session_tabs.widget(index)
        if widget is not None and widget.objectName() == "plus_tab":
            self._new_session_tab()
            return
        if self.active_collection is not None and isinstance(widget, QuerySessionTab):
            try:
                self.active_collection.current = self.active_collection.tabs.index(widget)
            except ValueError:
                self.active_collection.current = 0
        self._refresh_window_title()
        self._sync_panel_toggles()
        self._refresh_collections_list()
        if self._editor_maximized and isinstance(widget, QuerySessionTab):
            widget.set_history_visible(False)

    # ===== COLECCIONES DE SESIONES =====
    def new_collection(self):
        """Crear una colección vacía (sin conexión) y pasar a ella."""
        self._collection_counter += 1
        collection = SessionCollection(f"Colección {self._collection_counter}")
        self.collections.append(collection)
        self._show_collection(collection)
        self.log_message(f"📁 Colección creada: {collection.name} (sin conexión; usa ⚙️ Conexión).")
        return collection

    def delete_collection(self):
        """Eliminar la colección activa; si era la única, nace una nueva desde cero."""
        victim = self.active_collection or self.collections[-1]
        saved = sum(len(getattr(tab, "saved_executions", []) or []) for tab in victim.tabs)
        if saved:
            answer = QMessageBox.question(
                self, "Eliminar colección",
                f"La colección '{victim.name}' tiene {saved} resultado(s) guardado(s) "
                "que se perderán (incluido el SQL de sus pestañas). ¿Eliminar de todos modos?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.collections.remove(victim)
        for tab in list(victim.tabs):
            tab.shutdown_workers()
            index = self.session_tabs.indexOf(tab)
            if index >= 0:
                self.session_tabs.removeTab(index)
            tab.deleteLater()
        victim.tabs = []
        if not self.collections:
            self._collection_counter += 1
            self.collections.append(SessionCollection(f"Colección {self._collection_counter}"))
        self._show_collection(self.collections[0])
        self.log_message(f"🗑️ Colección eliminada: {victim.name}.")

    # Claves de conexión que sí se guardan (sql_password vive solo en memoria).
    SESSION_CONNECTION_KEYS = ("alias", "host", "database", "env", "subscription",
                               "resource_group", "auth_method", "sql_user")

    def sessions_file_path(self):
        """Ruta de sesiones guardadas (~/.config/sqlplanlab/sessions.json)."""
        try:
            config_file = getattr(getattr(self, "config", None), "config_file", "")
            if isinstance(config_file, str) and config_file:
                return os.path.join(os.path.dirname(os.path.abspath(config_file)),
                                     "sessions.json")
        except (AttributeError, TypeError, ValueError):
            pass
        return os.path.expanduser(
            os.path.join("~", ".config", "sqlplanlab", "sessions.json"))

    def sessions_snapshot(self):
        """Foto serializable de colecciones, SQL y resultados (sin secretos)."""
        collections = []
        for collection in self.collections:
            connection = {key: (collection.connection or {}).get(key)
                          for key in self.SESSION_CONNECTION_KEYS
                          if (collection.connection or {}).get(key)}
            tabs = []
            for tab in collection.tabs:
                tabs.append({
                    "tab_name": tab.tab_name,
                    "current_file": tab.current_file,
                    "sql": tab.query_editor.toPlainText(),
                    "results_text": tab.results_text.toPlainText(),
                    "result_sets": tab._result_sets,
                    "result_query": (tab._result_context or {}).get("query", ""),
                    "affected_rows": sum(len(preview.get("rows", []))
                                         for preview in (tab._result_sets or [])),
                    "saved_executions": tab.saved_executions,
                })
            collections.append({
                "name": collection.name,
                "connection": connection,
                "current": collection.current,
                "tabs": tabs,
            })
        active = self.collections.index(self.active_collection) if self.active_collection in self.collections else 0
        return {"version": 1, "collections": collections, "active": active}

    def save_sessions(self):
        """Guardar todas las sesiones con su estado y resultados."""
        try:
            for collection in self.collections:
                collection.tabs = [tab for tab in self.session_tabs_list()
                                   if tab in collection.tabs] or collection.tabs
                if collection is self.active_collection:
                    collection.tabs = self.session_tabs_list()
                    current = self.active_tab()
                    collection.current = collection.tabs.index(current) if current in collection.tabs else 0
            path = self.sessions_file_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self.sessions_snapshot(), handle, ensure_ascii=False, default=str)
            self.log_message(f"💾 Sesiones guardadas: {path}. Al abrir la app se restaura el trabajo.")
            return True
        except (OSError, ValueError, TypeError) as error:
            self.log_message(f"❌ No se pudieron guardar las sesiones: {error}")
            return False

    def restore_sessions(self):
        """Restaurar colecciones, SQL y resultados guardados (sin contraseñas)."""
        try:
            with open(self.sessions_file_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except ValueError:
            self._backup_corrupt_sessions()
            return False
        except OSError:
            return False
        collections = data.get("collections") if isinstance(data, dict) else None
        if not collections:
            return False
        for tab in self.all_session_tabs():
            tab.shutdown_workers()
            index = self.session_tabs.indexOf(tab)
            if index >= 0:
                self.session_tabs.removeTab(index)
            tab.deleteLater()
        self.collections = []
        self.active_collection = None
        self._collection_counter = 0
        for entry in collections:
            self._collection_counter += 1
            collection = SessionCollection(entry.get("name") or f"Colección {self._collection_counter}")
            collection.connection = dict(entry.get("connection") or {})
            collection.current = entry.get("current") or 0
            self.collections.append(collection)
        active_index = data.get("active", 0) if isinstance(data.get("active"), int) else 0
        target = self.collections[min(active_index, len(self.collections) - 1)]
        for collection, entry in zip(self.collections, collections):
            self.active_collection = collection
            for index in reversed(range(self.session_tabs.count())):
                widget = self.session_tabs.widget(index)
                if widget is not None and widget.objectName() != "plus_tab":
                    self.session_tabs.removeTab(index)
            collection.tabs = []
            for tabdata in entry.get("tabs") or []:
                tab = self._new_session_tab(title=tabdata.get("tab_name") or "script")
                if tab is None:
                    continue
                tab.restore_state(tabdata, collection.connection)
            collection.current = min(collection.current, max(0, len(collection.tabs) - 1))
            if not collection.tabs:
                self._new_session_tab()
        self._show_collection(target)
        self.log_message("📂 Sesiones restauradas. Reconecta (⚙️ Conexión) para ejecutar: "
                         "las contraseñas no se guardan.")
        return True

    def _backup_corrupt_sessions(self):
        """Mover sesiones ilegibles a backups/ para no bloquear arranques."""
        try:
            path = self.sessions_file_path()
            backup_dir = os.path.join(os.path.dirname(path), "backups")
            os.makedirs(backup_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            target = os.path.join(backup_dir, f"sessions-{stamp}.json.corrupto")
            os.replace(path, target)
            self.log_message(f"⚠️ Sesiones guardadas corruptas; respaldo en {target} e inicio desde cero.")
        except OSError as error:
            self.log_message(f"⚠️ Sesiones guardadas corruptas y sin respaldo ({error}); inicio desde cero.")

    def _maintenance_blocked(self):
        """Motivo por el que el mantenimiento debe esperar, o "" si puede seguir."""
        for tab in self.all_session_tabs():
            if tab.is_busy():
                return f"Hay operaciones en curso ({tab.tab_name}); espera o cancélalas."
        try:
            tree_busy = self.database_tree.process is not None
        except (AttributeError, RuntimeError):
            tree_busy = False
        if tree_busy:
            return "El árbol de base de datos está cargando; espera."
        return ""

    def _maintenance_status(self, message):
        self.settings_status.setText(message)
        self.log_message(message)

    def reset_collections(self):
        """Volver a una sola colección limpia (con confirmación)."""
        blocked = self._maintenance_blocked()
        if blocked:
            self._maintenance_status(f"⚠️ {blocked}")
            return False
        saved = sum(len(getattr(tab, "saved_executions", []) or [])
                      for tab in self.all_session_tabs())
        extra = (f" Hay {saved} resultado(s) guardado(s) que también se perderán."
                 if saved else "")
        answer = QMessageBox.question(
            self, "Restablecer colecciones",
            "Se eliminarán TODAS las colecciones y se creará una nueva desde cero. "
            f"El trabajo no guardado en disco se pierde.{extra} "
            "Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            for tab in self.all_session_tabs():
                tab.shutdown_workers()
                index = self.session_tabs.indexOf(tab)
                if index >= 0:
                    self.session_tabs.removeTab(index)
                tab.deleteLater()
            self.collections = []
            self.active_collection = None
            self._collection_counter += 1
            fresh = SessionCollection(f"Colección {self._collection_counter}")
            self.collections.append(fresh)
            self._show_collection(fresh)
            self._maintenance_status("🗑️ Colecciones restablecidas: una nueva desde cero.")
            return True
        except (AttributeError, RuntimeError) as error:
            self._maintenance_status(f"❌ No se pudieron restablecer las colecciones: {error}")
            return False
        finally:
            if not self.collections:
                self._collection_counter += 1
                self.collections.append(SessionCollection(f"Colección {self._collection_counter}"))
                self._show_collection(self.collections[0])

    def clear_execution_history(self):
        """Borrar el historial de ejecuciones a disco (con confirmación)."""
        blocked = self._maintenance_blocked()
        if blocked:
            self._maintenance_status(f"⚠️ {blocked}")
            return False
        answer = QMessageBox.question(
            self, "Borrar historial",
            "Se eliminarán el historial de ejecuciones a disco (history.sqlite) y "
            "los resultados guardados de todas las pestañas. "
            "Las capturas .cloudsql NO se tocan. Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        catalog = CAPTURES_DIRECTORY / "history.sqlite"
        try:
            catalog.unlink(missing_ok=True)
        except OSError as error:
            self._maintenance_status(f"❌ No se pudo borrar el historial: {error}")
            return False
        for tab in self.all_session_tabs():
            tab.saved_executions = []
            tab.refresh_saved_list()
        self._maintenance_status("🗑️ Historial de ejecuciones borrado "
                                 "(catálogo a disco y resultados guardados).")
        return True

    def clear_temp_data(self):
        """Vaciar caché y temporales sueltos (con confirmación)."""
        blocked = self._maintenance_blocked()
        if blocked:
            self._maintenance_status(f"⚠️ {blocked}")
            return False
        answer = QMessageBox.question(
            self, "Limpiar temporales",
            "Se vaciará la caché de la app y los archivos temporales sueltos. "
            "Sesiones, historial, capturas y proyectos NO se tocan.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        removed = 0
        base = os.path.dirname(self.sessions_file_path())
        cache_dir = os.path.join(base, "cache")
        try:
            if os.path.isdir(cache_dir):
                for entry in os.scandir(cache_dir):
                    if entry.is_file(follow_symlinks=False):
                        os.unlink(entry.path)
                        removed += 1
            if os.path.isdir(str(CAPTURES_DIRECTORY)):
                for entry in os.scandir(str(CAPTURES_DIRECTORY)):
                    if entry.is_file(follow_symlinks=False) and entry.name.endswith(".tmp"):
                        os.unlink(entry.path)
                        removed += 1
        except OSError as error:
            self._maintenance_status(f"❌ No se pudieron limpiar los temporales: {error}")
            return False
        self._maintenance_status(f"🗑️ Temporales limpiados: {removed} archivo(s).")
        return True

    def delete_all_projects(self):
        """Eliminar TODOS los proyectos con doble validación."""
        blocked = self._maintenance_blocked()
        if blocked:
            self._maintenance_status(f"⚠️ {blocked}")
            return False
        projects_dir = os.path.abspath(self.projects_tree.projects_dir)
        try:
            entries = os.listdir(projects_dir)
        except OSError as error:
            self._maintenance_status(f"❌ No se pudo leer la carpeta de proyectos: {error}")
            return False
        answer = QMessageBox.question(
            self, "Eliminar proyectos",
            f"Se eliminarán TODOS los proyectos ({len(entries)}) de:\n{projects_dir}\n\n"
            "Las pestañas conservan su texto como no guardado. Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            self.log_message("Eliminación de proyectos cancelada.")
            return False
        text, ok = QInputDialog.getText(
            self, "Doble confirmación",
            "Escribe ELIMINAR para confirmar el borrado total:")
        if not ok or text.strip() != "ELIMINAR":
            self.log_message("Eliminación de proyectos cancelada (falta la segunda confirmación).")
            return False
        try:
            for entry in os.scandir(projects_dir):
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path)
                else:
                    os.unlink(entry.path)
        except OSError as error:
            self._maintenance_status(f"❌ No se pudieron eliminar los proyectos: {error}")
            return False
        for tab in self.all_session_tabs():
            if tab.current_file and os.path.abspath(tab.current_file).startswith(projects_dir + os.sep):
                old = tab.current_file
                tab.current_file = None
                if old in tab._dirty_files:
                    tab._dirty_files.remove(old)
                tab._refresh_title()
        self.projects_tree.load_projects()
        self._maintenance_status(f"🗑️ Proyectos eliminados: {len(entries)}.")
        return True

    def session_collections(self):
        return list(self.collections)

    def all_session_tabs(self):
        """Todas las pestañas de todas las colecciones (visibles o no)."""
        tabs = []
        for collection in self.collections:
            tabs.extend(tab for tab in collection.tabs if tab not in tabs)
        for tab in self.session_tabs_list():
            if tab not in tabs:
                tabs.append(tab)
        return tabs

    def _refresh_collections_list(self):
        """Pintar la lista de colecciones con su conexión y pestañas."""
        if not hasattr(self, "collections_list"):
            return
        self.collections_list.blockSignals(True)
        try:
            self.collections_list.clear()
            for collection in self.collections:
                item = QListWidgetItem(collection.label())
                connection = collection.connection or {}
                if connection.get("alias"):
                    background, foreground = self.env_colors(connection.get("env"))
                    item.setBackground(QBrush(QColor(background)))
                    item.setForeground(QBrush(QColor(foreground)))
                self.collections_list.addItem(item)
            if self.active_collection in self.collections:
                self.collections_list.setCurrentRow(self.collections.index(self.active_collection))
        finally:
            self.collections_list.blockSignals(False)

    def _on_collection_selected(self, row):
        if row < 0 or row >= len(self.collections) or self._switching_collection:
            return
        self._show_collection(self.collections[row])

    def _show_collection(self, collection, select_tab=None):
        """Mostrar las pestañas de una colección sin tocar las demás (siguen corriendo)."""
        if collection not in self.collections:
            return
        previous = self.active_collection
        if previous is not None and previous is not collection:
            previous.tabs = self.session_tabs_list()
            current = self.active_tab()
            previous.current = previous.tabs.index(current) if current in previous.tabs else 0
        self.active_collection = collection
        self._switching_collection = True
        try:
            self.session_tabs.blockSignals(True)
            while self.session_tabs_list():
                self.session_tabs.removeTab(self.session_tabs.indexOf(self.session_tabs_list()[0]))
            for tab in collection.tabs:
                plus_at = self._plus_index()
                if plus_at < 0:
                    self.session_tabs.addTab(tab, tab.tab_name)
                else:
                    self.session_tabs.insertTab(plus_at, tab, tab.tab_name)
                tab._refresh_title()
            if not collection.tabs:
                self._new_session_tab()
                return
            target = collection.tabs[select_tab] if isinstance(select_tab, int) and 0 <= select_tab < len(collection.tabs) else collection.tabs[min(collection.current, len(collection.tabs) - 1)]
            self.session_tabs.setCurrentWidget(target)
        finally:
            self.session_tabs.blockSignals(False)
            self._switching_collection = False
        self._refresh_window_title()
        self.update_connection_info()
        self._maybe_reload_tree()
        self._refresh_collections_list()
        self._sync_panel_toggles()
        active = self.active_tab()
        if active is not None:
            self.sync_history_chrome(active)
        if self._editor_maximized and active is not None:
            active.set_history_visible(False)

    def _maybe_reload_tree(self):
        """Recargar el árbol S2 solo si cambió la conexión."""
        key = SessionCollection.conn_key(self.current_connection)
        if key == self._tree_conn_key:
            return
        self._tree_conn_key = key
        if self.current_connection:
            self.database_tree.load_database_objects(self.current_connection)
        else:
            self.database_tree.clear()

    def _refresh_window_title(self):
        base = "SQLPlanLab"
        tab = self.active_tab()
        title = f"{base} - {tab.tab_name}" if tab is not None else base
        if self.active_collection is not None:
            title += f" [{self.active_collection.name}]"
        if self.current_connection:
            title += f" - {self.current_connection['alias']} ({self.current_connection['env']})"
        self.setWindowTitle(title)

    def open_file_in_tab(self, file_path, force_new=False):
        """Abrir un SQL: enfoca su pestaña, reutiliza la actual si está
        intacta (sin ejecutar ni modificar) o abre una nueva con marca.
        Con force_new=True (Abrir del menú contextual) siempre abre otra
        pestaña nueva, aunque el archivo ya esté abierto o la actual esté
        intacta, para conservar resultados y permitir ejecuciones paralelas."""
        target = str(Path(file_path))
        if not force_new:
            for collection in self.collections:
                for tab in collection.tabs:
                    if tab.current_file and os.path.abspath(tab.current_file) == os.path.abspath(target):
                        if collection is not self.active_collection:
                            self._show_collection(collection)
                        self.session_tabs.setCurrentWidget(tab)
                        self._select_project_item(target)
                        return tab
        try:
            with open(target, 'r', encoding='utf-8') as handle:
                content = handle.read()
        except OSError as error:
            tab = self.active_tab()
            if tab is not None:
                tab.log_message(f"❌ No se pudo abrir el archivo: {error}")
            return None
        current = self.active_tab()
        if not force_new and current is not None and current.is_reusable():
            current.load_file_into_tab(target)
            self._select_project_item(target)
            return current
        tab = self._new_session_tab(title=Path(target).name)
        tab.current_file = target
        tab.query_editor.setPlainText(content)
        if target in tab._dirty_files:
            tab._dirty_files.remove(target)
        tab.tab_name = Path(target).name
        tab._apply_autosave_default()
        tab._refresh_title()
        self._refresh_window_title()
        tab.log_message(f"📄 Abierto: {Path(target).parent.name}/{Path(target).name}")
        self._select_project_item(target)
        return tab

    def _select_project_item(self, file_path):
        """Seleccionar el archivo en el árbol (revela S1 si hace falta)."""
        if self._editor_maximized:
            self.set_editor_maximized(False)
        self.set_projects_visible(True)
        item = self.projects_tree.find_file_item(str(file_path))
        if item is None:
            return
        parent = item.parent()
        if parent is not None:
            self.projects_tree.expandItem(parent)
        self.projects_tree.setCurrentItem(item)
        self.projects_tree.scrollToItem(item)

    def _toggle_current_history(self, checked=None):
        tab = self.active_tab()
        if tab is None:
            return
        if checked is None:
            tab.history_toggle.setChecked(not tab.history_toggle.isChecked())
        else:
            tab.history_toggle.setChecked(bool(checked))

    def sync_history_chrome(self, tab):
        """Botón » y toggle S9 reflejan la pestaña activa."""
        if tab is not self.active_tab():
            return
        visible = not tab.history_panel.isHidden()
        self.history_show_button.blockSignals(True)
        self.history_show_button.setChecked(visible)
        self.history_show_button.setText("»" if visible else "«")
        self.history_show_button.blockSignals(False)
        self._sync_panel_toggles()

    def log_message(self, message):
        """Bitácora de la app: va a la pestaña activa."""
        tab = self.active_tab()
        if tab is not None:
            tab.log_message(message)

    format_duration = QuerySessionTab.format_duration
    app_message_color = QuerySessionTab.app_message_color

    def _active_tab_or_none(self):
        try:
            tabs = object.__getattribute__(self, "session_tabs")
        except AttributeError:
            return None
        if tabs is None:
            return None
        widget = tabs.currentWidget()
        return widget if isinstance(widget, QuerySessionTab) else None

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        tab = self._active_tab_or_none()
        if tab is not None and hasattr(tab, name):
            return getattr(tab, name)
        raise AttributeError(f"{type(self).__name__} has no attribute {name!r}")

    def __setattr__(self, name, value):
        if name in TAB_ATTRS:
            try:
                ready = object.__getattribute__(self, "_tabs_ready")
            except AttributeError:
                ready = False
            if ready:
                tab = self._active_tab_or_none()
                if tab is not None:
                    setattr(tab, name, value)
                    return
        object.__setattr__(self, name, value)

    def _sync_panel_toggles(self):
        """Reflejar qué paneles están visibles en los botones S1/S2/S9."""
        current = self.active_tab()
        for toggle, panel in ((self.panel_s1_toggle, self._projects_panel),
                              (self.panel_s2_toggle, self._database_panel)):
            toggle.blockSignals(True)
            toggle.setChecked(not panel.isHidden())
            toggle.setEnabled(not self._editor_maximized)
            toggle.blockSignals(False)
        if getattr(self, "panel_s9_toggle", None) is not None:
            self.panel_s9_toggle.blockSignals(True)
            self.panel_s9_toggle.setChecked(
                current.history_toggle.isChecked() if current is not None else True)
            self.panel_s9_toggle.setEnabled(not self._editor_maximized)
            self.panel_s9_toggle.blockSignals(False)
        self.history_show_button.blockSignals(True)
        self.history_show_button.setChecked(
            current.history_toggle.isChecked() if current is not None else True)
        self.history_show_button.setEnabled(not self._editor_maximized)
        self.history_show_button.blockSignals(False)
        self.editor_maximize_btn.blockSignals(True)
        self.editor_maximize_btn.setChecked(self._editor_maximized)
        self.editor_maximize_btn.blockSignals(False)

    def _set_splitter_panel_visible(self, panel, index, visible, width_attr, default_width):
        """Ocultar o reponer un panel del divisor guardando su ancho."""
        if panel.isHidden() == (not visible):
            self._sync_panel_toggles()
            return
        if visible:
            panel.show()
            width = max(120, int(getattr(self, width_attr) or default_width))
            sizes = self.workspace_splitter.sizes()
            sizes[index] = width
            sizes[2] = max(1, sizes[2] - width)
            self.workspace_splitter.setSizes(sizes)
        else:
            sizes = self.workspace_splitter.sizes()
            if len(sizes) > index and sizes[index] > 0:
                setattr(self, width_attr, sizes[index])
            panel.hide()
        self._sync_panel_toggles()

    def set_projects_visible(self, visible):
        """Mostrar / ocultar el panel de proyectos (S1)."""
        self._set_splitter_panel_visible(
            self._projects_panel, 0, bool(visible),
            "_projects_width", PROJECTS_BASE_WIDTH)

    def toggle_notes_panel(self):
        """Desplegar o colapsar el bloc de notas temporal bajo S2."""
        visible = not self.notes_edit.isVisible()
        self.notes_edit.setVisible(visible)
        self.notes_clear_btn.setVisible(visible)
        if not visible:
            self.notes_search_bar.setVisible(False)
            self.notes_find_timer.stop()
        self.notes_toggle_btn.setText("📝 Notas ▼" if visible else "📝 Notas ▲")
        if visible:
            self.notes_edit.setFocus()

    def open_notes_search(self):
        """Mostrar la barra de búsqueda de notas (Ctrl+F), como el editor SQL."""
        if not self.notes_edit.isVisible():
            self.toggle_notes_panel()
        self.notes_search_bar.show()
        selection = self.notes_edit.textCursor().selectedText()
        if selection and len(selection) <= 256 and "\u2029" not in selection:
            self.notes_find_input.setText(selection)
        self.notes_find_input.setFocus()
        self.notes_find_input.selectAll()

    def close_notes_search(self):
        """Ocultar la barra de búsqueda de notas y volver al texto (Esc)."""
        self.notes_find_timer.stop()
        self.notes_search_bar.hide()
        self.notes_edit.setFocus()

    def toggle_notes_replace_row(self):
        """Desplegar o plegar la fila de reemplazar, igual que el editor SQL."""
        if self.notes_replace_row.isHidden():
            self.notes_replace_row.show()
            self.notes_replace_toggle_btn.setText("∨")
            self.notes_replace_toggle_btn.setToolTip("Ocultar reemplazar")
            self.notes_replace_input.setFocus()
        else:
            self.notes_replace_row.hide()
            self.notes_replace_toggle_btn.setText(">")
            self.notes_replace_toggle_btn.setToolTip("Mostrar reemplazar")

    def clear_notes(self):
        """Vaciar el bloc de notas (solo memoria, nada que guardar)."""
        self.notes_edit.clear()

    def find_in_notes(self, backwards=False):
        """Buscar texto dentro del bloc de notas, con vuelta al inicio/fin."""
        self.notes_find_timer.stop()
        text = self.notes_find_input.text()
        if not text:
            self.notes_find_status.setText("")
            return False
        flags = (QTextDocument.FindFlag.FindBackward if backwards
                 else QTextDocument.FindFlag(0))
        cursor = self.notes_edit.textCursor()
        start = cursor.selectionStart() if backwards else cursor.selectionEnd()
        found = self.notes_edit.document().find(text, start, flags)
        if found.isNull():
            boundary = (self.notes_edit.document().characterCount() - 1
                        if backwards else 0)
            found = self.notes_edit.document().find(text, boundary, flags)
        if found.isNull():
            self.notes_find_status.setText("Sin coincidencias")
            return False
        self.notes_edit.setTextCursor(found)
        self.notes_edit.ensureCursorVisible()
        self.notes_find_status.setText("Coincidencia")
        return True

    def refresh_notes_search_status(self):
        """Actualiza Coincidencia/Sin coincidencias al editar, sin mover el cursor."""
        if self.notes_search_bar.isHidden() or not self.notes_find_input.text():
            return
        found = self.notes_edit.document().find(self.notes_find_input.text(), 0)
        self.notes_find_status.setText(
            "Coincidencia" if not found.isNull() else "Sin coincidencias")

    def replace_current_in_notes(self):
        """Reemplaza la coincidencia actual de la nota y avanza a la siguiente."""
        text = self.notes_find_input.text()
        if not text:
            self.notes_find_status.setText("Escribe el texto a buscar")
            return
        cursor = self.notes_edit.textCursor()
        if cursor.hasSelection() and cursor.selectedText() == text:
            cursor.insertText(self.notes_replace_input.text() or "")
            self.notes_edit.setTextCursor(cursor)
        self.find_in_notes(False)

    def replace_all_in_notes(self):
        """Reemplaza todas las coincidencias de la nota e informa el conteo."""
        text = self.notes_find_input.text()
        if not text:
            self.notes_find_status.setText("Escribe el texto a buscar")
            return
        replacement = self.notes_replace_input.text() or ""
        cursor = QTextCursor(self.notes_edit.document())
        cursor.beginEditBlock()
        count = 0
        try:
            found = self.notes_edit.document().find(text, 0)
            while not found.isNull():
                found.insertText(replacement)
                count += 1
                found = self.notes_edit.document().find(text, found.position())
        finally:
            cursor.endEditBlock()
        self.notes_edit.ensureCursorVisible()
        self.notes_find_status.setText(
            f"{count} reemplazo(s)" if count else "Sin coincidencias")

    def set_database_visible(self, visible):
        """Mostrar / ocultar el panel de base de datos (S2)."""
        self._set_splitter_panel_visible(
            self._database_panel, 1, bool(visible),
            "_database_width", 220)

    def set_editor_maximized(self, maximized):
        """Maximizar el editor: oculta S1, S2 y S9; restaura al salir."""
        maximized = bool(maximized)
        if maximized == self._editor_maximized:
            self._sync_panel_toggles()
            return
        self._editor_maximized = maximized
        current = self.active_tab()
        history_checked = current.history_toggle.isChecked() if current is not None else True
        if maximized:
            self._maximized_memory = {
                "projects": not self._projects_panel.isHidden(),
                "database": not self._database_panel.isHidden(),
                "history": history_checked,
            }
            self.set_projects_visible(False)
            self.set_database_visible(False)
            if current is not None:
                if history_checked:
                    current.history_toggle.setChecked(False)
                else:
                    current.set_history_visible(False)
        else:
            memory = self._maximized_memory or {}
            if memory.get("projects", True):
                self.set_projects_visible(True)
            if memory.get("database", True):
                self.set_database_visible(True)
            current = self.active_tab()
            if current is not None and memory.get("history", True) != current.history_toggle.isChecked():
                current.history_toggle.setChecked(memory.get("history", True))
        self._maximized_memory = {} if not maximized else self._maximized_memory
        self._sync_panel_toggles()

    def set_projects_wide(self, wide):
        """Expandir 30% la sección de proyectos o volver a su ancho original."""
        sizes = self.workspace_splitter.sizes()
        if len(sizes) < 3:
            return
        target = round(PROJECTS_BASE_WIDTH * PROJECTS_WIDE_FACTOR) if wide else PROJECTS_BASE_WIDTH
        delta = target - sizes[0]
        sizes[0] = target
        sizes[2] = max(1, sizes[2] - delta)
        self.workspace_splitter.setSizes(sizes)

    def create_audit_tab(self):
        """Create audit log tab"""
        container = QWidget()
        layout = QVBoxLayout(container)
        
        layout.addWidget(QLabel("📋 AUDIT LOG"))
        
        self.audit_table = QTableWidget()
        self.audit_table.setColumnCount(8)
        self.audit_table.setHorizontalHeaderLabels(["Timestamp", "User", "Server", "Database", "Query", "Status", "Duration (ms)", "Rows"])
        layout.addWidget(self.audit_table)
        
        return container
    
    @staticmethod
    def _settings_hint(text):
        """Texto secundario gris para las secciones de configuración."""
        hint = QLabel(text)
        hint.setWordWrap(True)
        hint.setStyleSheet("QLabel { color: #5f6368; font-size: 11px; }")
        return hint

    def create_settings_tab(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        title = QLabel("⚙️ Configuración")
        title.setStyleSheet("QLabel { font-size: 15px; font-weight: bold; }")
        layout.addWidget(title)
        layout.addWidget(self._settings_hint(
            "Se aplican a nuevas ejecuciones después de Guardar."))
        saved = self.config.get("settings.query", {})
        try:
            self._saved_query_settings = validate_settings(saved)
        except ValueError as error:
            self._saved_query_settings = dict(QUERY_DEFAULTS)
            QTimer.singleShot(0, lambda message=str(error): self.log_message(
                f"❌ {message} Se usan limites protectores; revisa Configuracion."))
        for tab in self.all_session_tabs():
            tab.update_query_policy_label()

        preview_group = QGroupBox("Vista previa y ejecución")
        preview_form = QFormLayout(preview_group)
        self.limit_rows_check = QCheckBox("Limitar registros (desmarcado = sin limite de filas)")
        self.limit_rows_check.setChecked(self._saved_query_settings["limit_rows"])
        self.disk_rows_spin = QSpinBox()
        self.disk_rows_spin.setRange(1, 2_000_000_000)
        self.disk_rows_spin.setValue(self._saved_query_settings["rows"])
        self.disk_rows_spin.setToolTip("Filas por resultado en vista previa")
        preview_form.addRow(self.limit_rows_check, self.disk_rows_spin)
        timeout_row = QHBoxLayout()
        timeout_row.setContentsMargins(0, 0, 0, 0)
        self.timeout_spin = QSpinBox()
        self.timeout_unit = QComboBox()
        self.timeout_unit.addItem("Segundos", 1)
        self.timeout_unit.addItem("Minutos", 60)
        self.timeout_unit.addItem("Horas", 3600)
        self.timeout_unit.setToolTip("Unidad del tiempo de espera (máximo 24 horas)")
        timeout_row.addWidget(self.timeout_spin, 1)
        timeout_row.addWidget(self.timeout_unit, 0)
        self._timeout_factor = 1
        self._set_timeout_controls(self._saved_query_settings["timeout"])
        self.timeout_unit.currentIndexChanged.connect(self._convert_timeout_unit)
        preview_form.addRow(QLabel("Query Timeout:"), timeout_row)
        self.transitions_spin = QSpinBox()
        self.transitions_spin.setRange(10, 2000)
        self.transitions_spin.setValue(self._saved_query_settings["max_transitions"])
        self.transitions_spin.setToolTip("Saltos máximos entre resultados por batch")
        preview_form.addRow(QLabel("Transiciones: máximo por batch"), self.transitions_spin)
        preview_group.setLayout(preview_form)
        layout.addWidget(preview_group)

        disk_group = QGroupBox("Captura a disco y recursos")
        disk_form = QFormLayout(disk_group)
        self.limit_disk_check = QCheckBox("Limitar espacio de captura en disco")
        self.limit_disk_check.setChecked(self._saved_query_settings["limit_disk"])
        self.disk_size_spin = QSpinBox()
        self.disk_size_spin.setRange(16, 1_048_576)
        self.disk_size_spin.setValue(self._saved_query_settings["disk_mib"])
        self.disk_size_spin.setToolTip("Tope de la captura en disco (MiB)")
        disk_form.addRow(self.limit_disk_check, self.disk_size_spin)
        self.ram_limit_check = QCheckBox("Limitar RAM del sistema (%)")
        self.ram_limit_check.setChecked(self._saved_query_settings["ram_enabled"])
        self.ram_percent_spin = QSpinBox()
        self.ram_percent_spin.setRange(10, 95)
        self.ram_percent_spin.setValue(self._saved_query_settings["ram_percent"])
        self.ram_percent_spin.setToolTip("Umbral de RAM del sistema (recomendado 80%)")
        disk_form.addRow(self.ram_limit_check, self.ram_percent_spin)
        self.disk_timeout_spin = QSpinBox()
        self.disk_timeout_spin.setRange(30, 86400)
        self.disk_timeout_spin.setValue(self._saved_query_settings["disk_timeout"])
        self.disk_timeout_spin.setToolTip("Tiempo máximo de una captura a disco (segundos)")
        disk_form.addRow(QLabel("Captura: timeout segundos"), self.disk_timeout_spin)
        disk_group.setLayout(disk_form)
        layout.addWidget(disk_group)
        layout.addWidget(self._settings_hint(
            "Sin limite / mas de 1.000 filas / control RAM: Run usa disco desde el inicio "
            "para SELECT independientes, con paginas configurables (500 filas por defecto).\n"
            "RAM = uso activo + cableado + comprimido del sistema en macOS. "
            "Si el umbral persiste aun usando disco, se cancela.\n"
            f"Las capturas automaticas permanecen en {CAPTURES_DIRECTORY}, sin cifrar. "
            "Auditoria y protecciones internas permanecen activas; resultados sin cache."))
        for check, spin in ((self.limit_rows_check, self.disk_rows_spin),
                            (self.limit_disk_check, self.disk_size_spin),
                            (self.ram_limit_check, self.ram_percent_spin)):
            spin.setEnabled(check.isChecked())
            check.toggled.connect(spin.setEnabled)

        data_group = QGroupBox("Datos de usuario")
        data_form = QFormLayout(data_group)
        self.data_dir_label = QLabel(display_user_path(resolve_user_data_dir()))
        self.data_dir_label.setToolTip(resolve_user_data_dir())
        self.data_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        data_form.addRow(QLabel("Carpeta actual:"), self.data_dir_label)
        data_dir_row = QHBoxLayout()
        data_dir_row.setContentsMargins(0, 0, 0, 0)
        self.data_dir_edit = QLineEdit(resolve_user_data_dir())
        self.data_dir_edit.setPlaceholderText("~/.config/sqlplanlab")
        self.data_dir_edit.setToolTip("Carpeta de config, sesiones, auditoría, caché y proyectos ($HOME se abrevia al mostrar)")
        self.data_dir_edit.setClearButtonEnabled(True)
        data_dir_row.addWidget(self.data_dir_edit, 1)
        browse_data_btn = QPushButton("Examinar...")
        browse_data_btn.setToolTip("Elegir la carpeta de datos de usuario")
        browse_data_btn.clicked.connect(self.browse_data_dir)
        data_dir_row.addWidget(browse_data_btn)
        apply_data_btn = QPushButton("Aplicar")
        apply_data_btn.setToolTip("Mover los datos a la nueva carpeta y recordarla (reinicia la app para usarla)")
        apply_data_btn.clicked.connect(self.apply_data_dir)
        data_dir_row.addWidget(apply_data_btn)
        data_form.addRow(QLabel("Nueva carpeta:"), data_dir_row)
        data_group.setLayout(data_form)
        layout.addWidget(data_group)
        layout.addWidget(self._settings_hint(
            "La carpeta de datos guarda config, sesiones, auditoría, caché y proyectos. "
            "Aplicar mueve los archivos, recuerda la ruta y pide reiniciar la app."))

        files_group = QGroupBox("Archivos y mantenimiento")
        files_layout = QVBoxLayout(files_group)
        self.clean_captures_btn = QPushButton("Limpiar archivos de captures...")
        self.clean_captures_btn.clicked.connect(self.clean_capture_files)
        files_layout.addWidget(self.clean_captures_btn)
        files_layout.addWidget(self._settings_hint(
            "Cada acción pide confirmación y se bloquea con operaciones en curso."))
        for label_text, name, button_text, tooltip, slot in (
            ("Colecciones: volver a una sola limpia", "reset_collections_btn",
             "🗑️ Restablecer", "Eliminar todas las colecciones y crear una nueva desde cero",
             self.reset_collections),
            ("Historial de ejecuciones guardado", "clear_history_btn",
             "🗑️ Borrar historial", "Eliminar el historial de ejecuciones a disco",
             self.clear_execution_history),
            ("Datos temporales (caché)", "clear_temp_btn",
             "🗑️ Limpiar temporales", "Vaciar la caché y los temporales sueltos",
             self.clear_temp_data),
            ("Proyectos (doble confirmación)", "delete_projects_btn",
             "🗑️ Eliminar proyectos", "Eliminar TODOS los proyectos; pide doble confirmación",
             self.delete_all_projects),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label_text), 1)
            button = QPushButton(button_text)
            button.setObjectName(name)
            button.setToolTip(tooltip)
            button.clicked.connect(lambda checked=False, slot=slot: slot())
            row.addWidget(button)
            files_layout.addLayout(row)
        files_group.setLayout(files_layout)
        layout.addWidget(files_group)
        self.settings_status = QLabel("")
        self.settings_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        layout.addWidget(self.settings_status)
        layout.addStretch()
        save_btn = QPushButton("💾 Guardar Configuración")
        save_btn.clicked.connect(self.save_settings)
        save_btn.setStyleSheet("QPushButton { background-color: #4CAF50; color: white; padding: 10px; border-radius: 4px; font-weight: bold; }")
        layout.addWidget(save_btn)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(container)
        return scroll

    def timeout_seconds(self):
        """Timeout configurado, siempre en segundos (máximo 24 h)."""
        factor = self.timeout_unit.currentData() if hasattr(self, "timeout_unit") else 1
        return int(self.timeout_spin.value() * (factor or 1))

    def _set_timeout_controls(self, seconds):
        """Mostrar unos segundos guardados en la mejor unidad exacta."""
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = 30
        seconds = min(max(seconds, 1), 86400)
        factor = 1
        for candidate in (3600, 60):
            if seconds % candidate == 0:
                factor = candidate
                break
        self._timeout_factor = factor
        self.timeout_unit.blockSignals(True)
        self.timeout_spin.blockSignals(True)
        try:
            self.timeout_unit.setCurrentIndex(max(0, self.timeout_unit.findData(factor)))
            self.timeout_spin.setRange(1, 86400 // factor)
            self.timeout_spin.setValue(max(1, seconds // factor))
        finally:
            self.timeout_unit.blockSignals(False)
            self.timeout_spin.blockSignals(False)

    def _convert_timeout_unit(self):
        """Al cambiar de unidad, convertir el valor actual sin perder tiempo."""
        factor = self.timeout_unit.currentData() or 1
        seconds = min(max(int(self.timeout_spin.value() * self._timeout_factor), 1), 86400)
        self._timeout_factor = factor
        self.timeout_spin.blockSignals(True)
        try:
            self.timeout_spin.setRange(1, 86400 // factor)
            self.timeout_spin.setValue(min(max(round(seconds / factor), 1), 86400 // factor))
        finally:
            self.timeout_spin.blockSignals(False)

    def save_settings(self):
        values = validate_settings({
            "limit_rows": self.limit_rows_check.isChecked(),
            "rows": self.disk_rows_spin.value(),
            "limit_disk": self.limit_disk_check.isChecked(),
            "disk_mib": self.disk_size_spin.value(),
            "ram_enabled": self.ram_limit_check.isChecked(),
            "ram_percent": self.ram_percent_spin.value(),
            "timeout": self.timeout_seconds(),
            "disk_timeout": self.disk_timeout_spin.value(),
            "max_transitions": self.transitions_spin.value(),
        })
        if not self.config.save_query_settings(values):
            self.settings_status.setText("Error al guardar; se conservan los ajustes anteriores.")
            self.log_message("❌ No se pudo guardar la configuracion.")
            return
        self._saved_query_settings = values
        for tab in self.all_session_tabs():
            tab.update_query_policy_label()
        self.settings_status.setText("Configuracion guardada. Se aplica a nuevas ejecuciones.")
        self.log_message("✅ Configuracion guardada.")

    def browse_data_dir(self):
        """Elegir con diálogo la carpeta de datos de usuario."""
        chosen = QFileDialog.getExistingDirectory(
            self, "Carpeta de datos de usuario",
            self.data_dir_edit.text().strip() or resolve_user_data_dir())
        if chosen:
            self.data_dir_edit.setText(chosen)

    def apply_data_dir(self):
        """Mover los datos a la nueva carpeta, recordarla y pedir reinicio."""
        new_dir = os.path.abspath(
            os.path.expanduser(self.data_dir_edit.text().strip()))
        if not new_dir or new_dir == os.path.abspath(os.path.expanduser("~")):
            self.settings_status.setText("Carpeta no válida.")
            return
        current = resolve_user_data_dir()
        if os.path.abspath(new_dir) == os.path.abspath(current):
            self.settings_status.setText("Sin cambios: ya usas esa carpeta.")
            return
        try:
            os.makedirs(new_dir, mode=0o700, exist_ok=True)
            moved = []
            for entry in USER_DATA_ENTRIES:
                src = os.path.join(current, entry)
                dst = os.path.join(new_dir, entry)
                if os.path.lexists(src) and not os.path.lexists(dst):
                    shutil.move(src, dst)
                    moved.append(entry)
            remember_user_data_dir(new_dir)
        except OSError as error:
            self.settings_status.setText(f"No se pudo aplicar la carpeta: {error}")
            self.log_message(f"❌ No se pudo mover la carpeta de datos: {error}")
            return
        self.data_dir_label.setText(display_user_path(new_dir))
        self.data_dir_label.setToolTip(new_dir)
        detail = f" ({', '.join(moved)})" if moved else " (sin archivos que mover)"
        self.settings_status.setText(
            f"Carpeta de datos actualizada a {display_user_path(new_dir)}{detail}. "
            "Reinicia la app para usarla.")
        self.log_message(
            f"📁 Carpeta de datos -> {new_dir}{detail}. Reinicia la app.")

    def show_connection_dialog(self):
        """Mostrar diálogo de conexión (para la colección activa)."""
        dialog = ServerConnectionDialog(self.config, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.current_connection = dialog.result_data
            self.update_connection_info()
            self.database_tree.load_database_objects(self.current_connection)
            self._tree_conn_key = SessionCollection.conn_key(self.current_connection)
            self._refresh_collections_list()
            self._refresh_window_title()
            self.log_message(f"✅ Conectado a {self.current_connection['alias']} ({self.current_connection['database']})")
    
    # Colores por ambiente (PROD rojo, CERT amarillo, resto verde).
    ENV_COLORS = {
        "PROD": ("#ffcdd2", "#c62828"),
        "CERT": ("#fff9c4", "#f57f17"),
        "DEV": ("#c8e6c9", "#2e7d32"),
    }

    @classmethod
    def env_colors(cls, env):
        """(fondo, texto) según ambiente; DEV por defecto."""
        return cls.ENV_COLORS.get(str(env or "").upper(), cls.ENV_COLORS["DEV"])

    def update_connection_info(self):
        """Actualizar label de conexión"""
        if self.current_connection:
            info = f"✅ {self.current_connection['alias']} | {self.current_connection['database']} ({self.current_connection['env']})"
            color, text_color = self.env_colors(self.current_connection.get('env'))

            self.connection_info_label.setText(info)
            self.connection_info_label.setStyleSheet(f"QLabel {{ background: {color}; color: {text_color}; padding: 1px 8px; border: 1px solid {text_color}; border-radius: 4px; font-weight: bold; font-size: 12px; }}")
            self._refresh_window_title()
            # Actualizar status bar
            self.statusBar().showMessage(f"✅ Conectado: {self.current_connection['alias']} | {self.current_connection['database']}")
        else:
            self.connection_info_label.setText("🔴 Desconectado")
            self.connection_info_label.setStyleSheet("QLabel { background: #ffebee; color: #b71c1c; padding: 1px 8px; border: 1px solid #b71c1c; border-radius: 4px; font-weight: bold; font-size: 12px; }")
            self.statusBar().showMessage("🔴 Desconectado")

    def connection_detail_rows(self):
        connection = self.current_connection or {}
        fields = [
            ("Alias", "alias"),
            ("Servidor", "host"),
            ("Base de datos", "database"),
            ("Ambiente", "env"),
            ("Subscription", "subscription"),
            ("Resource group", "resource_group"),
            ("Autenticación", "auth_method"),
            ("Usuario SQL", "sql_user"),
            # Nota: sql_password jamás se incluye (solo memoria, no se muestra).
        ]
        return [(label, str(connection.get(key))) for label, key in fields if connection.get(key)]

    def show_connection_details(self):
        if not self.current_connection:
            QMessageBox.information(self, "Datos de conexión", "Sin conexión activa.")
            return
        rows = self.connection_detail_rows()
        dialog = QDialog(self)
        dialog.setWindowTitle("Datos de conexión")
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)
        clipboard = QApplication.clipboard()
        for label_text, value in rows:
            row = QHBoxLayout()
            label = QLabel(f"{label_text}:")
            label.setMinimumWidth(110)
            field = QLineEdit(value)
            field.setReadOnly(True)
            field.setObjectName(f"connection_field_{label_text}")
            copy_button = QPushButton("Copiar")
            copy_button.clicked.connect(lambda _=False, text=value: clipboard.setText(text))
            row.addWidget(label)
            row.addWidget(field, 1)
            row.addWidget(copy_button)
            layout.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        copy_all = QPushButton("Copiar todo")
        all_text = "\n".join(f"{label}: {value}" for label, value in rows)
        copy_all.clicked.connect(lambda: clipboard.setText(all_text))
        close_button = QPushButton("Cerrar")
        close_button.clicked.connect(dialog.close)
        buttons.addWidget(copy_all)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self.connection_details_dialog = dialog
        dialog.show()

    def show_project_context_menu(self, position):
        """Menú contextual del árbol de proyectos (clic derecho)."""
        item = self.projects_tree.itemAt(position)
        menu = QMenu(self)
        if item is None:
            menu.addAction("➕ Nueva carpeta", self.create_new_project)
            menu.addAction("↕ Expandir todo", self.projects_tree.expandAll)
            menu.addAction("↕ Contraer todo", self.projects_tree.collapseAll)
            menu.addSeparator()
            menu.addAction("🔃 Actualizar", self.projects_tree.load_projects)
        else:
            data = item.data(0, Qt.ItemDataRole.UserRole) or (None, None)
            if data[0] == "project":
                menu.addSection("Carpeta")
                menu.addAction("📄 Nuevo archivo SQL",
                               lambda: self.create_new_sql_file(item))
                menu.addAction("✏️ Renombrar carpeta",
                               lambda: self.rename_project_item(item))
                menu.addAction("🔍 Mostrar en Finder",
                               lambda: self.open_in_finder(item))
                menu.addSeparator()
                menu.addAction("🗑️ Eliminar carpeta",
                               lambda: self.delete_project_item(item))
            elif data[0] == "file":
                menu.addSection("Archivo")
                menu.addAction("📂 Abrir",
                               lambda: self.open_project_file_new_tab(item))
                menu.addAction("✏️ Renombrar archivo",
                               lambda: self.rename_project_item(item))
                menu.addAction("🔍 Mostrar en Finder",
                               lambda: self.open_in_finder(item))
                menu.addSeparator()
                menu.addAction("🗑️ Eliminar archivo",
                               lambda: self.delete_project_item(item))
            else:
                return
        menu.exec(self.projects_tree.viewport().mapToGlobal(position))

    def on_project_item_selected(self, item, column):
        """Al hacer doble click en archivo SQL: enfoca su pestaña si ya
        está abierto (sin duplicar pestañas)."""
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data[0] == "file":
            try:
                self.open_file_in_tab(data[1])
            except Exception as e:
                self.log_message(f"❌ Error al abrir archivo: {str(e)}")

    def open_project_file_new_tab(self, item):
        """Abrir del menú contextual (clic derecho): siempre en pestaña nueva."""
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not data or data[0] != "file":
            return None
        try:
            return self.open_file_in_tab(data[1], force_new=True)
        except Exception as e:
            self.log_message(f"❌ Error al abrir archivo: {str(e)}")
            return None

    def create_new_project(self):
        """Crear nueva carpeta de proyecto (diálogo con padre real)."""
        name, ok = QInputDialog.getText(self, "Nueva Carpeta", "Nombre del proyecto:")
        if not ok:
            return
        try:
            path, created = self.projects_tree.create_project(name)
        except (ValueError, OSError) as error:
            self.log_message(f"❌ No se pudo crear la carpeta: {error}")
            return
        if created:
            self.log_message(f"📁 Carpeta creada: {self.project_display_path(path)}")
        else:
            self.log_message(f"📁 La carpeta ya existía: {self.project_display_path(path)}")

    def create_new_sql_file(self, item=None):
        """Crear nuevo archivo SQL en el proyecto dado o seleccionado."""
        if isinstance(item, bool):
            # Conectado directo a clicked(bool): el flag no es un item.
            item = None
        selected = self.projects_tree.selectedItems()
        target = item if item is not None else (selected[0] if selected else None)
        if target is None:
            self.log_message("❌ Selecciona un proyecto primero")
            return
        project_item = self.projects_tree.project_item_of(target)
        data = project_item.data(0, Qt.ItemDataRole.UserRole) if project_item else None
        if not data or data[0] != "project":
            self.log_message("❌ Selecciona un proyecto (carpeta)")
            return
        filename, ok = QInputDialog.getText(self, "Nuevo archivo SQL",
                                            "Nombre del archivo (.sql):")
        if not ok:
            return
        try:
            path, created = self.projects_tree.create_sql_file(project_item, filename)
        except (ValueError, OSError) as error:
            self.log_message(f"❌ No se pudo crear el archivo: {error}")
            return
        self.open_file_in_tab(path)
        if created:
            self.log_message(f"✅ Archivo SQL creado: {self.project_display_path(path)}")
        else:
            self.log_message(f"📄 El archivo ya existía (no se sobrescribió): "
                             f"{self.project_display_path(path)}")

    def open_in_finder(self, item):
        """Revelar el archivo o carpeta del proyecto en Finder."""
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(data, (tuple, list)) or len(data) != 2:
            self.log_message("❌ Selecciona un archivo o carpeta para mostrar en Finder.")
            return
        kind, path = data
        if kind not in ("file", "project") or not path:
            self.log_message("❌ Selecciona un archivo o carpeta para mostrar en Finder.")
            return
        shown = self.project_display_path(path)
        if kind == "project":
            if os.path.isdir(path) and QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
                self.log_message(f"🔍 Carpeta mostrada en Finder: {shown}")
            else:
                self.log_message(f"❌ No se pudo mostrar en Finder: {shown}")
            return
        if reveal_in_file_manager(path):
            self.log_message(f"🔍 Mostrado en Finder: {shown}")
        else:
            self.log_message(f"❌ No se pudo mostrar en Finder: {shown}")

    def delete_project_item(self, item):
        """Eliminar carpeta o archivo con confirmación."""
        data = item.data(0, Qt.ItemDataRole.UserRole) or (None, None)
        kind, path = data
        label = "la carpeta y todo su contenido" if kind == "project" else "el archivo"
        shown = self.project_display_path(path)
        answer = QMessageBox.question(
            self, "Eliminar",
            f"¿Eliminar {label}?\n{shown}\nEsta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        affected = [tab for tab in self.all_session_tabs()
                    if tab.current_file and (tab.current_file == path
                                             or tab.current_file.startswith(path + os.sep))]
        for tab in affected:
            if tab.is_busy():
                self.log_message("❌ Hay una operación en curso sobre lo que quieres eliminar.")
                return
        try:
            _, deleted_path = self.projects_tree.delete_item(item)
        except (ValueError, OSError) as error:
            self.log_message(f"❌ No se pudo eliminar: {error}")
            return
        for collection in self.collections:
            for widget in [tab for tab in collection.tabs
                           if tab.current_file and (tab.current_file == deleted_path
                                                    or tab.current_file.startswith(deleted_path + os.sep))]:
                collection.tabs.remove(widget)
                if self.session_tabs.indexOf(widget) >= 0:
                    self.session_tabs.removeTab(self.session_tabs.indexOf(widget))
                widget.deleteLater()
        if not self.session_tabs_list():
            self._new_session_tab()
        self._refresh_window_title()
        self.log_message(f"🗑️ Eliminado: {self.project_display_path(deleted_path)}")

    def project_display_path(self, path):
        """Ruta corta del archivo: relativa a proyectos, sin el home."""
        projects_dir = getattr(self.projects_tree, "projects_dir", "")
        return project_display_path(path, projects_dir)

    def rename_project_item(self, item=None):
        """Renombrar archivo o carpeta del árbol con validación."""
        selected = self.projects_tree.selectedItems()
        target = item if item is not None else (selected[0] if selected else None)
        if target is None:
            self.log_message("❌ Selecciona un archivo o carpeta para renombrar")
            return
        data = target.data(0, Qt.ItemDataRole.UserRole) or (None, None)
        if not data or data[0] not in ("file", "project"):
            self.log_message("❌ Selecciona un archivo o carpeta para renombrar")
            return
        current = target.text(0)
        current = current[2:] if current[:2] in ("📄 ", "📁 ") else current
        name, ok = QInputDialog.getText(self, "Renombrar",
                                        "Nuevo nombre:", text=current)
        if not ok:
            return
        try:
            kind, old_path, new_path = self.projects_tree.rename_item(target, name)
        except (ValueError, OSError) as error:
            self.log_message(f"❌ No se pudo renombrar: {error}")
            return
        self._sync_open_path_after_rename(old_path, new_path)
        self.log_message(f"✏️ Renombrado ({kind}): "
                         f"{self.project_display_path(old_path)} → "
                         f"{self.project_display_path(new_path)}")

    def _sync_open_path_after_rename(self, old_path, new_path):
        """Actualiza las pestañas abiertas y pendientes si vivían en la ruta renombrada."""
        for tab in self.all_session_tabs():
            if tab.current_file:
                if tab.current_file == old_path:
                    tab.current_file = new_path
                elif tab.current_file.startswith(old_path + os.sep):
                    tab.current_file = new_path + tab.current_file[len(old_path):]
                else:
                    continue
                tab.tab_name = Path(tab.current_file).name
                tab._refresh_title()
                fixed = []
                for pending in tab._dirty_files:
                    if pending == old_path:
                        fixed.append(new_path)
                    elif pending.startswith(old_path + os.sep):
                        fixed.append(new_path + pending[len(old_path):])
                    else:
                        fixed.append(pending)
                tab._dirty_files = fixed

    def clean_capture_files(self):
        if any(tab.is_busy() for tab in self.all_session_tabs()):
            message = "Espera a que terminen las operaciones antes de limpiar capturas."
            self.settings_status.setText(message)
            self.log_message(message)
            return
        answer = QMessageBox.question(
            self, "Eliminar capturas guardadas",
            f"Se eliminaran permanentemente los archivos .cloudsql de:\n{CAPTURES_DIRECTORY}\n\n"
            "Tambien desapareceran sus ejecuciones del historial. Los archivos SQL y las "
            "capturas guardadas fuera de esta carpeta no se eliminan. Esta accion no se puede deshacer.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.clean_captures_btn.setEnabled(False)
        self.settings_status.setText("Limpiando capturas...")

        def cleaned(result):
            for tab in self.all_session_tabs():
                if tab._disk_path and not Path(tab._disk_path).exists():
                    tab.clear_results()
                tab.refresh_saved_list()
            message = f"Capturas eliminadas: {result['removed']}."
            if result["errors"]:
                message = "Limpieza parcial. " + message + " Errores: " + "; ".join(result["errors"])
            self.settings_status.setText(message)
            self.log_message(message)

        self.start_document_worker("cleanup_process", "capture_history.py",
                                   {"operation": "clean", "folder": str(CAPTURES_DIRECTORY)},
                                   cleaned, 60000)

    def closeEvent(self, event):
        busy = [tab for tab in self.all_session_tabs() if tab.is_busy()]
        if busy:
            tab = busy[0]
            for collection in self.collections:
                if tab in collection.tabs and collection is not self.active_collection:
                    self._show_collection(collection)
                    break
            if self.session_tabs.indexOf(tab) >= 0:
                self.session_tabs.setCurrentWidget(tab)
            if tab.query_process is not None:
                tab._close_after_query = True
                tab.cancel_query()
            else:
                for attribute in ("page_process", "editor_process", "history_process"):
                    process = getattr(tab, attribute)
                    if process is not None:
                        tab._close_after_document = True
                        process.kill()
                        break
                else:
                    tab.log_message("Espera a que termine la operación antes de cerrar.")
            event.ignore()
            return
        if self.database_tree.process is not None:
            self.database_tree.cancel_loading()
            event.ignore()
            QTimer.singleShot(50, self.close)
            return
        super().closeEvent(event)

    def update_status(self):
        """Update status bar"""
        if self.current_connection:
            status = f"✅ {self.current_connection['alias']} | {self.current_connection['database']}"
        else:
            status = "🔴 Disconnected"
        self.statusBar().showMessage(status)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SQLPlanLab")
    if APP_ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(APP_ICON_PATH)))
    window = CloudSqlOpsApp()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
