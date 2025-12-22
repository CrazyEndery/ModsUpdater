import requests
import logging
from typing import List, Dict, Optional, Tuple

logger = logging.getLogger(__name__)
MODRINTH_API_URL = "https://api.modrinth.com/v2"
REQUEST_TIMEOUT = 10

# КРИТИЧНО! Modrinth API требует User-Agent в заголовках
HEADERS = {
    "User-Agent": "ModsUpdater/1.0 (https://github.com)"
}

def get_mod_info(mod_id: str) -> Optional[Dict]:
    """Получить информацию о моде"""
    if not mod_id or not isinstance(mod_id, str):
        return None
    
    try:
        url = f"{MODRINTH_API_URL}/project/{mod_id}"
        response = requests.get(url, timeout=REQUEST_TIMEOUT, headers=HEADERS)
        if response.status_code == 200:
            data = response.json()
            logger.debug(f"✅ Мод {mod_id} загружен (иконка: {data.get('icon_url', 'нет')})")
            return data
        else:
            logger.warning(f"Мод {mod_id} не найден (код {response.status_code})")
            return None
    except Exception as e:
        logger.error(f"Ошибка при получении инфо о моде {mod_id}: {e}")
        return None

def get_all_mod_versions(mod_id: str) -> List[Dict]:
    """Получить все версии мода"""
    if not mod_id or not isinstance(mod_id, str):
        return []
    
    try:
        url = f"{MODRINTH_API_URL}/project/{mod_id}/version"
        response = requests.get(url, timeout=REQUEST_TIMEOUT, headers=HEADERS)
        if response.status_code == 200:
            return response.json()
        else:
            logger.warning(f"Версии мода {mod_id} не найдены (код {response.status_code})")
            return []
    except Exception as e:
        logger.error(f"Ошибка при получении версий мода {mod_id}: {e}")
        return []

def get_latest_mod_version(
    mod_id: str,
    minecraft_version: Optional[str] = None,
    loader: Optional[str] = "fabric",
) -> Tuple[Optional[Dict], Optional[str]]:
    """Получить последнюю подходящую версию мода"""
    if not mod_id or not isinstance(mod_id, str):
        return None, None
    
    try:
        versions = get_all_mod_versions(mod_id)
        if not versions:
            return None, None
        
        latest_mc_version = None
        for version in versions:
            if version.get("game_versions"):
                try:
                    latest_mc_version = max(version["game_versions"])
                    break
                except (ValueError, TypeError):
                    continue
        
        filtered_versions: List[Dict] = []
        for version in versions:
            if minecraft_version:
                game_versions = version.get("game_versions", [])
                if minecraft_version not in game_versions:
                    continue
            
            if loader:
                loaders = version.get("loaders", [])
                if loader not in loaders:
                    continue
            
            filtered_versions.append(version)
        
        if filtered_versions:
            try:
                filtered_versions.sort(
                    key=lambda v: v.get("date_published", ""),
                    reverse=True
                )
                return filtered_versions[0], latest_mc_version
            except Exception as e:
                logger.error(f"Ошибка сортировки версий мода {mod_id}: {e}")
                return filtered_versions[0] if filtered_versions else None, latest_mc_version
        
        return None, latest_mc_version
    except Exception as e:
        logger.error(f"Ошибка при получении последней версии мода {mod_id}: {e}")
        return None, None

def get_all_minecraft_versions() -> List[str]:
    """Получить все доступные версии Minecraft с Modrinth"""
    try:
        # ПРАВИЛЬНЫЙ endpoint - /tag/game_version
        url = f"{MODRINTH_API_URL}/tag/game_version"
        logger.info(f"Запрашиваем версии по URL: {url}")
        
        response = requests.get(url, timeout=REQUEST_TIMEOUT, headers=HEADERS)
        logger.info(f"API ответил с кодом: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            
            if not data or not isinstance(data, list):
                logger.warning("Пустой список версий, используем fallback")
                fallback = ["1.21.1", "1.21", "1.20.5", "1.20.4", "1.20.1", "1.20", "1.19.2", "1.19", "1.18.2"]
                return fallback
            
            # API возвращает список объектов с полем 'version'
            # Извлекаем версии из объектов
            versions_list = []
            for item in data:
                if isinstance(item, dict):
                    version = item.get("version")
                    if version and isinstance(version, str):
                        versions_list.append(version)
                elif isinstance(item, str):
                    # На случай если API вернёт строки
                    versions_list.append(item)
            
            if not versions_list:
                logger.warning("После извлечения версий список пуст, используем fallback")
                fallback = ["1.21.1", "1.21", "1.20.5", "1.20.4", "1.20.1", "1.20", "1.19.2", "1.19", "1.18.2"]
                return fallback
            
            # Фильтруем версии - оставляем только "нормальные" версии
            filtered_versions = []
            for v in versions_list:
                if not isinstance(v, str):
                    continue
                # Исключаем слишком длинные строки и явно неправильные версии
                if len(v) > 20:
                    continue
                # Пропускаем версии с очень странными названиями
                if v.count('.') > 3:
                    continue
                # Пропускаем версии с буквами (кроме стандартных suffix'ов)
                if not v[0].isdigit():
                    continue
                filtered_versions.append(v)
            
            if not filtered_versions:
                logger.warning("После фильтрации версий осталось 0, используем fallback")
                fallback = ["1.21.1", "1.21", "1.20.5", "1.20.4", "1.20.1", "1.20", "1.19.2", "1.19", "1.18.2"]
                return fallback
            
            # Сортируем версии правильно
            try:
                def parse_version(v):
                    try:
                        # Разделяем версию на части и преобразуем в числа
                        parts = v.split('.')
                        return tuple(int(p) if p.isdigit() else 0 for p in parts[:3])
                    except (ValueError, AttributeError):
                        return (0, 0, 0)
                
                filtered_versions.sort(key=parse_version, reverse=True)
            except Exception as e:
                logger.warning(f"Не удалось отсортировать версии: {e}")
                filtered_versions.sort(reverse=True)
            
            logger.info(f"✅ Загружено {len(filtered_versions)} версий Minecraft")
            return filtered_versions
        else:
            logger.warning(f"API вернул код {response.status_code} при получении версий")
            fallback = ["1.21.1", "1.21", "1.20.5", "1.20.4", "1.20.1", "1.20", "1.19.2", "1.19", "1.18.2"]
            return fallback
    except Exception as e:
        logger.error(f"Ошибка при получении версий Minecraft: {e}")
        fallback = ["1.21.1", "1.21", "1.20.5", "1.20.4", "1.20.1", "1.20", "1.19.2", "1.19", "1.18.2"]
        return fallback
