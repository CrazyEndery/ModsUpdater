import os
import logging
from typing import List, Optional, Dict
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from PyQt6.QtCore import QThread, pyqtSignal

from api import get_latest_mod_version, get_mod_info

logger = logging.getLogger(__name__)
MODS_FOLDER = "./mods"
REQUEST_TIMEOUT = 30
MAX_WORKERS = 8

# Используем User-Agent для скачивания
HEADERS = {
    "User-Agent": "ModsUpdater/1.0 (https://github.com)"
}

class DownloadWorker(QThread):
    """Рабочий класс для скачивания модов многопоточно"""
    
    log_message = pyqtSignal(str)
    overall_progress = pyqtSignal(int)
    finished_with_result = pyqtSignal(int, list)
    
    def __init__(self, mods: List[str], minecraft_version: Optional[str], loader: str, parent=None):
        super().__init__(parent)
        self.mods = mods
        self.minecraft_version = minecraft_version
        self.loader = loader
        self._stop_flag = False
    
    def run(self):
        """Выполнить загрузку модов"""
        try:
            os.makedirs(MODS_FOLDER, exist_ok=True)
            downloaded = 0
            failed: List[Dict] = []
            total = len(self.mods)
            
            if total == 0:
                self.log_message.emit("❌ Список модов пуст")
                self.finished_with_result.emit(0, [])
                return
            
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                futures = {
                    executor.submit(
                        self._download_single_mod,
                        mod_id,
                        self.minecraft_version,
                        self.loader
                    ): mod_id for mod_id in self.mods
                }
                
                for future in as_completed(futures):
                    if self._stop_flag:
                        break
                    
                    mod_id = futures[future]
                    try:
                        success, error = future.result(timeout=60)
                        if success:
                            downloaded += 1
                            self.log_message.emit(f"✅ {mod_id}")
                        else:
                            failed.append({
                                "mod_id": mod_id,
                                "mod_name": mod_id,
                                "error": error
                            })
                            self.log_message.emit(f"❌ {mod_id}: {error}")
                    except Exception as e:
                        failed.append({
                            "mod_id": mod_id,
                            "mod_name": mod_id,
                            "error": str(e)
                        })
                        self.log_message.emit(f"❌ {mod_id}: Ошибка - {e}")
                    
                    progress = int((downloaded + len(failed)) / total * 100)
                    self.overall_progress.emit(progress)
            
            self.log_message.emit(f"\n📊 Результат: {downloaded} скачано, {len(failed)} ошибок")
            self.finished_with_result.emit(downloaded, failed)
        
        except Exception as e:
            logger.error(f"Критическая ошибка при скачивании: {e}", exc_info=True)
            self.log_message.emit(f"❌ Критическая ошибка: {e}")
            self.finished_with_result.emit(0, [])
    
    def _download_single_mod(
        self,
        mod_id: str,
        minecraft_version: Optional[str],
        loader: str
    ) -> tuple:
        """Загрузить один мод"""
        try:
            # Получаем информацию о моде
            mod_info = get_mod_info(mod_id)
            if not mod_info:
                return False, "Мод не найден на Modrinth"
            
            # Получаем последнюю подходящую версию
            version_info, latest_mc_version = get_latest_mod_version(
                mod_id,
                minecraft_version=minecraft_version,
                loader=loader
            )
            
            if not version_info:
                return False, f"Нет версий для {loader} {minecraft_version or 'любой'}"
            
            # Получаем файл для скачивания
            files = version_info.get("files", [])
            if not files:
                return False, "Нет файлов для загрузки"
            
            # Берем первый файл
            file_info = files[0]
            download_url = file_info.get("url")
            filename = file_info.get("filename")
            
            if not download_url or not filename:
                return False, "Неполная информация о файле"
            
            # Скачиваем файл
            response = requests.get(download_url, timeout=REQUEST_TIMEOUT, headers=HEADERS)
            if response.status_code != 200:
                return False, f"Ошибка HTTP {response.status_code}"
            
            # Сохраняем файл
            file_path = os.path.join(MODS_FOLDER, filename)
            with open(file_path, "wb") as f:
                f.write(response.content)
            
            logger.info(f"✅ Скачан мод {mod_id} версия {version_info.get('version_number')}")
            return True, None
        
        except requests.Timeout:
            return False, "Timeout при скачивании"
        except requests.RequestException as e:
            return False, f"Ошибка запроса: {str(e)[:50]}"
        except IOError as e:
            return False, f"Ошибка диска: {str(e)[:50]}"
        except Exception as e:
            logger.error(f"Ошибка при скачивании мода {mod_id}: {e}")
            return False, f"Ошибка: {str(e)[:50]}"
    
    def stop(self):
        """Остановить скачивание"""
        self._stop_flag = True
        self.log_message.emit("⏹️ Скачивание остановлено")
