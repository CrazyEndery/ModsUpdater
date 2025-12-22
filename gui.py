import os
import subprocess
import logging
from typing import List, Optional
import requests
from concurrent.futures import ThreadPoolExecutor
from queue import Queue, Empty
from PyQt6.QtCore import Qt, QThread, QSize, pyqtSignal, QObject
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QTextEdit, QLabel, QComboBox,
    QMessageBox, QProgressBar, QGridLayout,
    QScrollArea, QFrame,
)
from PyQt6.QtGui import QPixmap, QFont

from downloader import DownloadWorker, MODS_FOLDER
from api import get_all_minecraft_versions, get_mod_info

logger = logging.getLogger(__name__)

MODS_LIST_FILE = "./ModsList.txt"

# КРИТИЧНО! Modrinth API требует User-Agent в заголовках
HEADERS = {
    "User-Agent": "ModsUpdater/3.2.0 (https://github.com)"
}


def load_mods_list() -> List[str]:
    """Загрузить список модов из файла ModsList.txt"""
    if not os.path.exists(MODS_LIST_FILE):
        logger.warning(f"Файл {MODS_LIST_FILE} не найден")
        return []

    mods: List[str] = []
    try:
        with open(MODS_LIST_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    mods.append(line)

        seen = set()
        unique_mods = []
        for mod in mods:
            if mod not in seen:
                seen.add(mod)
                unique_mods.append(mod)

        logger.info(f"Загружено {len(unique_mods)} уникальных модов")
        return unique_mods
    except IOError as e:
        logger.error(f"Ошибка чтения файла {MODS_LIST_FILE}: {e}")
        return []
    except Exception as e:
        logger.error(f"Неожиданная ошибка при загрузке списка модов: {e}")
        return []


class VersionLoaderWorker(QObject):
    """Рабочий класс для загрузки версий в отдельном потоке"""
    finished = pyqtSignal()
    versions_loaded = pyqtSignal(list)

    def load_versions(self):
        """Загрузить версии Minecraft"""
        try:
            versions = get_all_minecraft_versions()
            self.versions_loaded.emit(versions if versions else ["1.20.1"])
        except Exception as e:
            logger.error(f"Ошибка загрузки версий: {e}")
            self.versions_loaded.emit(["1.20.1"])
        finally:
            self.finished.emit()


class ModsLoaderWorker(QObject):
    """Рабочий класс для загрузки модов в отдельном потоке с многопоточностью"""
    finished = pyqtSignal()
    progress = pyqtSignal(int, int)
    mod_loaded = pyqtSignal(str, dict)
    error_occurred = pyqtSignal(str)

    def __init__(self, mods: List[str], max_workers: int = 8):
        super().__init__()
        self.mods = mods
        self.max_workers = max_workers

    def load_single_mod(self, mod_id: str) -> tuple:
        """Загрузить информацию об одном моде"""
        try:
            mod_info = get_mod_info(mod_id)
            return mod_id, mod_info
        except Exception as e:
            logger.error(f"Ошибка загрузки информации о моде {mod_id}: {e}")
            return mod_id, None

    def load_mods(self):
        """Загрузить информацию о модах многопоточно"""
        try:
            total = len(self.mods)

            if total == 0:
                self.finished.emit()
                return

            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = {
                    executor.submit(self.load_single_mod, mod_id): mod_id
                    for mod_id in self.mods
                }

                loaded_count = 0
                for future in futures:
                    try:
                        mod_id, mod_info = future.result(timeout=30)

                        if mod_info:
                            self.mod_loaded.emit(mod_id, mod_info)

                        loaded_count += 1
                        self.progress.emit(loaded_count, total)
                    except Exception as e:
                        logger.warning(f"Ошибка при загрузке мода: {e}")
                        loaded_count += 1
                        self.progress.emit(loaded_count, total)

        except Exception as e:
            logger.error(f"Ошибка в потоке загрузки модов: {e}")
            self.error_occurred.emit(str(e))
        finally:
            self.finished.emit()


class IconLoaderWorker(QObject):
    """Рабочий класс для загрузки иконок из очереди с многопоточностью"""
    icon_loaded = pyqtSignal(str, QPixmap)
    finished = pyqtSignal()
    
    def __init__(self, max_workers: int = 4):
        super().__init__()
        self.queue = Queue()
        self.running = True
        self.max_workers = max_workers
        self.executor = ThreadPoolExecutor(max_workers=max_workers)

    def add_to_queue(self, mod_id: str, icon_url: str):
        """Добавить иконку в очередь"""
        self.queue.put((mod_id, icon_url))

    def load_single_icon(self, mod_id: str, icon_url: str):
        """Загрузить одну иконку"""
        try:
            if not icon_url:
                return

            logger.debug(f"⏳ Загружаем иконку для {mod_id}...")
            
            response = requests.get(icon_url, timeout=5, headers=HEADERS)
            
            if response.status_code == 200:
                pixmap = QPixmap()
                if pixmap.loadFromData(response.content):
                    # Масштабируем до нужного размера
                    scaled = pixmap.scaledToWidth(
                        100, Qt.TransformationMode.SmoothTransformation
                    )
                    self.icon_loaded.emit(mod_id, scaled)
                    logger.debug(f"✅ Иконка загружена для {mod_id}")
                else:
                    logger.warning(f"Не удалось создать QPixmap для {mod_id}")
            else:
                logger.warning(f"HTTP {response.status_code} при загрузке иконки {mod_id}")
        except Exception as e:
            logger.debug(f"Не удалось загрузить иконку для {mod_id}: {e}")

    def process_queue(self):
        """Обрабатывать иконки из очереди многопоточно"""
        pending_futures = []
        
        while self.running:
            try:
                # Пытаемся получить новую иконку из очереди
                try:
                    mod_id, icon_url = self.queue.get(timeout=0.5)
                    # Добавляем задачу в пул потоков
                    future = self.executor.submit(self.load_single_icon, mod_id, icon_url)
                    pending_futures.append(future)
                except Empty:
                    pass
                
                # Проверяем завершённые задачи (неблокирующая проверка)
                pending_futures = [f for f in pending_futures if not f.done()]
                
            except Exception as e:
                logger.error(f"Ошибка в потоке загрузки иконок: {e}")

    def stop(self):
        """Остановить рабочий"""
        self.running = False
        self.executor.shutdown(wait=False)
        self.finished.emit()


class ModCard(QFrame):
    """Карточка мода с логотипом и названием"""

    def __init__(self, mod_id: str, mod_info: dict, parent=None):
        super().__init__(parent)

        self.mod_id = mod_id
        self.mod_info = mod_info
        self.selected = False

        self.setFrameStyle(QFrame.Shape.StyledPanel | QFrame.Shadow.Raised)
        self.setLineWidth(1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(QSize(120, 160))
        self.setMaximumSize(QSize(120, 160))

        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

        # Логотип - БЕЗ placeholder, пусто изначально
        self.logo_label = QLabel()
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_label.setMinimumSize(QSize(100, 100))
        self.logo_label.setText("⏳")  # Временный значок загрузки
        self.logo_label.setStyleSheet("font-size: 48px;")
        layout.addWidget(self.logo_label)

        # Название мода
        name = mod_info.get("title", mod_id)
        self.name_label = QLabel(name)
        self.name_label.setFont(QFont("Arial", 8, QFont.Weight.Bold))
        self.name_label.setWordWrap(True)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.name_label)

        self.setLayout(layout)
        self._update_style()

    def set_icon(self, pixmap: QPixmap):
        """Установить иконку когда она загружена"""
        if pixmap and not pixmap.isNull():
            self.logo_label.setPixmap(pixmap)
            self.logo_label.setText("")  # Убираем значок загрузки
            logger.debug(f"✅ Иконка обновлена для {self.mod_id}")

    def mousePressEvent(self, event):
        """Обработка клика"""
        self.selected = not self.selected
        self._update_style()

    def _update_style(self):
        """Обновить стиль в зависимости от состояния"""
        if self.selected:
            self.setStyleSheet("""
                QFrame {
                    background-color: #32b8c6;
                    border: 2px solid #00ffff;
                    border-radius: 8px;
                }
            """)
        else:
            self.setStyleSheet("""
                QFrame {
                    background-color: #1a1a1a;
                    border: 1px solid #333;
                    border-radius: 8px;
                }
            """)

    def is_selected(self):
        return self.selected


class ModsManagerApp(QMainWindow):
    """Главное окно приложения для управления модами Minecraft"""

    def __init__(self):
        super().__init__()

        self.downloader: Optional[DownloadWorker] = None
        self._mods: List[str] = []
        self.mod_cards: dict = {}
        self._selected_mods: set = set()

        self.version_loader_thread: Optional[QThread] = None
        self.mods_loader_thread: Optional[QThread] = None
        self.icon_loader_thread: Optional[QThread] = None
        
        self.version_loader_worker: Optional[VersionLoaderWorker] = None
        self.mods_loader_worker: Optional[ModsLoaderWorker] = None
        self.icon_loader_worker: Optional[IconLoaderWorker] = None

        self.setWindowTitle("🎮 Minecraft Mods Manager")
        self.resize(1400, 900)

        self._setup_ui()
        self._setup_icon_loader()
        self._load_versions_async()
        self._load_mods_async()

    def _setup_ui(self):
        """Инициализация интерфейса"""
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout()
        central.setLayout(main_layout)

        top_layout = QHBoxLayout()
        main_layout.addLayout(top_layout)

        top_layout.addWidget(QLabel("📦 Версия Minecraft:"))
        self.version_combo = QComboBox()
        self.version_combo.setMinimumWidth(200)
        self.version_combo.addItem("Загрузка...")
        top_layout.addWidget(self.version_combo)

        top_layout.addWidget(QLabel("⚙️ Лоадер:"))
        self.loader_combo = QComboBox()
        self.loader_combo.addItems(["fabric", "forge", "quilt"])
        top_layout.addWidget(self.loader_combo)

        top_layout.addStretch()

        buttons_layout = QHBoxLayout()
        top_layout.addLayout(buttons_layout)

        self.btn_download = QPushButton("⬇️ Скачать моды")
        self.btn_download.clicked.connect(self.on_download_clicked)
        buttons_layout.addWidget(self.btn_download)

        self.btn_delete = QPushButton("🗑️ Удалить")
        self.btn_delete.clicked.connect(self.on_delete_clicked)
        buttons_layout.addWidget(self.btn_delete)

        self.btn_open_folder = QPushButton("📁 Папка")
        self.btn_open_folder.clicked.connect(self.on_open_folder_clicked)
        buttons_layout.addWidget(self.btn_open_folder)

        main_layout.addWidget(QLabel("📋 Доступные моды:"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea {
                background-color: #1a1a1a;
                border: 1px solid #333;
            }
        """)

        self.mods_container = QWidget()
        self.mods_grid = QGridLayout()
        self.mods_grid.setSpacing(10)
        self.mods_grid.setContentsMargins(10, 10, 10, 10)
        self.mods_container.setLayout(self.mods_grid)
        scroll.setWidget(self.mods_container)
        main_layout.addWidget(scroll)

        progress_layout = QHBoxLayout()
        main_layout.addLayout(progress_layout)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setMaximumHeight(30)
        progress_layout.addWidget(self.progress_bar)

        main_layout.addWidget(QLabel("📝 Лог:"))
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(150)
        main_layout.addWidget(self.log)

        self._apply_styles()

    def _apply_styles(self):
        """Применить стили"""
        style = """
            QMainWindow {
                background-color: #1a1a1a;
                color: #f5f5f5;
            }
            QLabel {
                color: #f5f5f5;
                font-weight: bold;
            }
            QComboBox {
                background-color: #2a2a2a;
                color: #f5f5f5;
                border: 1px solid #32b8c6;
                border-radius: 4px;
                padding: 5px;
                min-height: 25px;
            }
            QComboBox QAbstractItemView {
                background-color: #2a2a2a;
                color: #f5f5f5;
                selection-background-color: #32b8c6;
            }
            QPushButton {
                background-color: #32b8c6;
                color: #000;
                border: none;
                border-radius: 4px;
                padding: 8px 16px;
                font-weight: bold;
                font-size: 13px;
                min-height: 28px;
            }
            QPushButton:hover {
                background-color: #2fa8b6;
            }
            QPushButton:pressed {
                background-color: #267a83;
            }
            QTextEdit {
                background-color: #0a0a0a;
                color: #00ff00;
                border: 1px solid #333;
                font-family: monospace;
                font-size: 12px;
            }
            QProgressBar {
                background-color: #2a2a2a;
                border: 1px solid #333;
                border-radius: 4px;
                text-align: center;
                color: #f5f5f5;
            }
            QProgressBar::chunk {
                background-color: #32b8c6;
            }
            QScrollBar:vertical {
                background-color: #1a1a1a;
                width: 12px;
                border: 1px solid #333;
            }
            QScrollBar::handle:vertical {
                background-color: #32b8c6;
                border-radius: 6px;
            }
        """
        self.setStyleSheet(style)

    def _setup_icon_loader(self):
        """Инициализировать загрузчик иконок"""
        # Используем 4 рабочих потока для параллельной загрузки иконок
        self.icon_loader_worker = IconLoaderWorker(max_workers=4)
        self.icon_loader_thread = QThread()
        self.icon_loader_thread.setObjectName("IconLoaderThread")
        
        self.icon_loader_worker.moveToThread(self.icon_loader_thread)
        self.icon_loader_worker.icon_loaded.connect(self._on_icon_loaded)
        
        # Запускаем обработку очереди при старте потока
        self.icon_loader_thread.started.connect(self.icon_loader_worker.process_queue)
        
        self.icon_loader_thread.start()

    def _load_versions_async(self):
        """Загрузить версии Minecraft асинхронно"""
        self.log.append("⏳ Загрузка версий Minecraft...")

        self.version_loader_worker = VersionLoaderWorker()
        self.version_loader_thread = QThread()
        self.version_loader_thread.setObjectName("VersionLoaderThread")

        self.version_loader_worker.moveToThread(self.version_loader_thread)
        self.version_loader_thread.started.connect(self.version_loader_worker.load_versions)
        self.version_loader_worker.versions_loaded.connect(self._on_versions_loaded)
        self.version_loader_worker.finished.connect(self._cleanup_version_thread)

        self.version_loader_thread.start()

    def _on_versions_loaded(self, versions: List[str]):
        """Обработчик загрузки версий"""
        try:
            self.version_combo.clear()
            if versions:
                for version in versions:
                    self.version_combo.addItem(version)
                self.log.append(f"✅ Загружено {len(versions)} версий")
            else:
                self.version_combo.addItem("1.20.1")
                self.log.append("⚠️ Версии не загружены, используется 1.20.1")
        except Exception as e:
            logger.error(f"Ошибка при добавлении версий: {e}")
            self.version_combo.addItem("1.20.1")

    def _cleanup_version_thread(self):
        """Очистить поток загрузки версий"""
        try:
            if self.version_loader_thread:
                self.version_loader_thread.quit()
                self.version_loader_thread.wait(2000)
                self.version_loader_thread.deleteLater()
                self.version_loader_thread = None

            if self.version_loader_worker:
                self.version_loader_worker.deleteLater()
                self.version_loader_worker = None
        except Exception as e:
            logger.error(f"Ошибка при очистке потока версий: {e}")

    def _load_mods_async(self):
        """Загрузить моды асинхронно с многопоточностью"""
        self._mods = load_mods_list()

        if not self._mods:
            self.log.append("❌ Файл ModsList.txt не найден или пуст")
            return

        self.log.append(f"⏳ Загружаем {len(self._mods)} модов (8 потоков)...")

        self.mods_loader_worker = ModsLoaderWorker(self._mods, max_workers=8)
        self.mods_loader_thread = QThread()
        self.mods_loader_thread.setObjectName("ModsLoaderThread")

        self.mods_loader_worker.moveToThread(self.mods_loader_thread)
        self.mods_loader_thread.started.connect(self.mods_loader_worker.load_mods)
        self.mods_loader_worker.mod_loaded.connect(self._on_mod_loaded)
        self.mods_loader_worker.progress.connect(self._on_mods_progress)
        self.mods_loader_worker.finished.connect(self._cleanup_mods_thread)

        self.mods_loader_thread.start()

    def _on_mod_loaded(self, mod_id: str, mod_info: dict):
        """Обработчик загрузки одного мода - добавляем в UI и ставим иконку в очередь"""
        try:
            # 8 столбцов
            row = len(self.mod_cards) // 8
            col = len(self.mod_cards) % 8

            card = ModCard(mod_id, mod_info)
            self.mod_cards[mod_id] = card
            self.mods_grid.addWidget(card, row, col)

            # Добавляем иконку в очередь на загрузку (НЕ БЛОКИРУЕТ UI!)
            icon_url = mod_info.get("icon_url")
            if icon_url and self.icon_loader_worker:
                self.icon_loader_worker.add_to_queue(mod_id, icon_url)

        except Exception as e:
            logger.error(f"Ошибка при добавлении карточки мода {mod_id}: {e}")

    def _on_icon_loaded(self, mod_id: str, pixmap: QPixmap):
        """Обработчик успешной загрузки иконки"""
        try:
            if mod_id in self.mod_cards:
                self.mod_cards[mod_id].set_icon(pixmap)
        except Exception as e:
            logger.error(f"Ошибка при установке иконки для {mod_id}: {e}")

    def _on_mods_progress(self, loaded: int, total: int):
        """Обработчик прогресса загрузки модов"""
        try:
            if total > 0:
                percent = int(loaded / total * 100)
                if percent % 20 == 0 or loaded == total:
                    self.log.append(f"⏳ Загружено {loaded}/{total} модов ({percent}%)")
        except Exception as e:
            logger.error(f"Ошибка при обновлении прогресса: {e}")

    def _cleanup_mods_thread(self):
        """Очистить поток загрузки модов"""
        try:
            self.log.append(f"✅ Загружено {len(self.mod_cards)} модов (иконки загружаются параллельно в фоне - 4 потока)")
            if self.mods_loader_thread:
                self.mods_loader_thread.quit()
                self.mods_loader_thread.wait(2000)
                self.mods_loader_thread.deleteLater()
                self.mods_loader_thread = None

            if self.mods_loader_worker:
                self.mods_loader_worker.deleteLater()
                self.mods_loader_worker = None
        except Exception as e:
            logger.error(f"Ошибка при очистке потока модов: {e}")

    def on_download_clicked(self):
        """Обработчик кнопки скачивания"""
        try:
            if self.downloader and self.downloader.isRunning():
                QMessageBox.warning(self, "Скачивание", "Скачивание уже выполняется!")
                return

            self._selected_mods.clear()
            for mod_id, card in self.mod_cards.items():
                if card.is_selected():
                    self._selected_mods.add(mod_id)

            mods_to_download = list(self._selected_mods) if self._selected_mods else self._mods

            if not mods_to_download:
                QMessageBox.warning(self, "Скачивание", "Список модов пуст!")
                return

            mc_version = self.version_combo.currentText().strip() or None
            if mc_version == "Загрузка...":
                mc_version = None

            loader = self.loader_combo.currentText().strip() or "fabric"

            self.progress_bar.setValue(0)
            self.log.clear()

            self.downloader = DownloadWorker(mods_to_download, mc_version, loader, self)
            self.downloader.log_message.connect(self._append_log)
            self.downloader.overall_progress.connect(self.progress_bar.setValue)
            self.downloader.finished_with_result.connect(self._on_download_finished)
            self.downloader.start()

            self._append_log(f"🚀 Скачивание {len(mods_to_download)} модов...")
        except Exception as e:
            logger.error(f"Ошибка при запуске скачивания: {e}")
            QMessageBox.critical(self, "Ошибка", f"Ошибка при скачивании: {e}")

    def _append_log(self, text: str):
        """Добавить текст в лог"""
        try:
            self.log.append(text)
            self.log.verticalScrollBar().setValue(
                self.log.verticalScrollBar().maximum()
            )
        except Exception as e:
            logger.error(f"Ошибка при добавлении текста в лог: {e}")

    def _on_download_finished(self, downloaded: int, failed: list):
        """Обработчик завершения скачивания"""
        try:
            if failed:
                self.log.append("\n⚠️ Не скачано:")
                for err in failed:
                    mod_name = err.get("mod_name") or err.get("mod_id")
                    self.log.append(f" • {mod_name}")

            QMessageBox.information(
                self,
                "✅ Готово",
                f"Скачано: {downloaded}\nОшибок: {len(failed)}"
            )
        except Exception as e:
            logger.error(f"Ошибка при завершении скачивания: {e}")

    def on_delete_clicked(self):
        """Обработчик удаления модов"""
        try:
            if not os.path.isdir(MODS_FOLDER):
                QMessageBox.information(self, "Удаление", "Папка с модами не найдена!")
                return

            self._selected_mods.clear()
            for mod_id, card in self.mod_cards.items():
                if card.is_selected():
                    self._selected_mods.add(mod_id)

            mods_to_delete = list(self._selected_mods) if self._selected_mods else None

            if not mods_to_delete:
                QMessageBox.information(self, "Удаление", "Выберите моды для удаления")
                return

            deleted = 0
            for fname in os.listdir(MODS_FOLDER):
                full = os.path.join(MODS_FOLDER, fname)
                for mod_id in mods_to_delete:
                    if mod_id.lower() in fname.lower():
                        try:
                            os.remove(full)
                            deleted += 1
                            logger.info(f"Удален файл {fname}")
                        except Exception as e:
                            logger.error(f"Ошибка при удалении {fname}: {e}")
                        break

            QMessageBox.information(self, "✅ Удаление", f"Удалено файлов: {deleted}")
        except Exception as e:
            logger.error(f"Ошибка при удалении модов: {e}")
            QMessageBox.critical(self, "Ошибка", f"Ошибка при удалении: {e}")

    def on_open_folder_clicked(self):
        """Открыть папку с модами"""
        try:
            if not os.path.isdir(MODS_FOLDER):
                os.makedirs(MODS_FOLDER, exist_ok=True)

            path = os.path.abspath(MODS_FOLDER)

            if os.name == "nt":
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            logger.error(f"Ошибка при открытии папки: {e}")
            QMessageBox.critical(self, "Ошибка", f"Ошибка при открытии папки: {e}")

    def closeEvent(self, event):
        """Обработчик закрытия окна"""
        try:
            if self.version_loader_thread and self.version_loader_thread.isRunning():
                self.version_loader_thread.quit()
                self.version_loader_thread.wait(2000)

            if self.mods_loader_thread and self.mods_loader_thread.isRunning():
                self.mods_loader_thread.quit()
                self.mods_loader_thread.wait(2000)

            if self.icon_loader_worker:
                self.icon_loader_worker.stop()
            
            if self.icon_loader_thread and self.icon_loader_thread.isRunning():
                self.icon_loader_thread.quit()
                self.icon_loader_thread.wait(2000)

            if self.downloader and self.downloader.isRunning():
                self.downloader.stop()
                self.downloader.quit()
                self.downloader.wait(2000)

            logger.info("Приложение закрывается")
            super().closeEvent(event)
        except Exception as e:
            logger.error(f"Ошибка при закрытии приложения: {e}")
            super().closeEvent(event)
