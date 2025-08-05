import requests
import os
import concurrent.futures
from typing import List, Dict, Optional, Tuple

MODRINTH_API_URL = "https://api.modrinth.com/v2"
MODS_FOLDER = "./mods"
MODS_LIST_FILE = "./ModsList.txt"


def load_mods_list() -> List[str]:
    if not os.path.exists(MODS_LIST_FILE):
        print(f"❌ Файл {MODS_LIST_FILE} не найден! Создайте файл с списком модов.")
        print("Пример содержимого:")
        print("sodium\niris\nlithium\nstarlight")
        return []

    with open(MODS_LIST_FILE, 'r', encoding='utf-8') as f:
        mods = []
        for line in f.readlines():
            line = line.strip()
            if line and not line.startswith('#'):
                mods.append(line)

    return list(dict.fromkeys(mods))



def get_mod_info(mod_id: str) -> Optional[Dict]:
    url = f"{MODRINTH_API_URL}/project/{mod_id}"
    response = requests.get(url)
    return response.json() if response.status_code == 200 else None



def get_all_mod_versions(mod_id: str) -> List[Dict]:
    url = f"{MODRINTH_API_URL}/project/{mod_id}/version"
    response = requests.get(url)
    return response.json() if response.status_code == 200 else []



def get_latest_mod_version(mod_id: str, minecraft_version: Optional[str] = None, loader: Optional[str] = "fabric") -> \
Tuple[Optional[Dict], Optional[str]]:
    """
    Получает информацию о версии мода.
    Возвращает (версия, последняя_поддерживаемая_версия_Minecraft).
    """
    versions = get_all_mod_versions(mod_id)
    if not versions:
        return None, None

    # Находим последнюю поддерживаемую версию Minecraft из всех версий мода
    latest_mc_version = None
    for version in versions:
        if version.get("game_versions"):
            # Берем самую новую версию Minecraft из доступных
            latest_mc_version = max(version["game_versions"])
            break

    # Фильтруем версии по нужной версии Minecraft и лоадеру
    filtered_versions = []
    for version in versions:
        if minecraft_version and minecraft_version not in version.get("game_versions", []):
            continue
        if loader and loader not in version.get("loaders", []):
            continue
        filtered_versions.append(version)

    if filtered_versions:
        # Сортируем по дате публикации (новые версии первыми)
        filtered_versions.sort(key=lambda v: v["date_published"], reverse=True)
        return filtered_versions[0], latest_mc_version

    return None, latest_mc_version


def download_mod_file(download_url: str, filename: str) -> bool:
    """Скачивает файл мода."""
    try:
        os.makedirs(MODS_FOLDER, exist_ok=True)
        filepath = os.path.join(MODS_FOLDER, filename)

        response = requests.get(download_url, stream=True)
        response.raise_for_status()

        with open(filepath, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        print(f"Ошибка при скачивании {filename}: {e}")
        return False



def process_mod(mod_id: str, minecraft_version: Optional[str], loader: Optional[str]) -> Tuple[bool, Dict]:
    mod_info = get_mod_info(mod_id)
    if not mod_info:
        return False, {"mod_id": mod_id, "error": "Мод не найден", "latest_mc_version": None}

    mod_version, latest_mc_version = get_latest_mod_version(mod_id, minecraft_version, loader)
    if not mod_version:
        return False, {
            "mod_id": mod_id,
            "mod_name": mod_info.get("title", mod_id),
            "error": "Не найдена подходящая версия",
            "requested_mc_version": minecraft_version,
            "latest_mc_version": latest_mc_version
        }
    mod_name = mod_version["name"]
    mod_file = mod_version["files"][0]
    download_url = mod_file["url"]
    filename = mod_file["filename"]

    if download_mod_file(download_url, filename):
        print(f"✅ Мод {mod_name} успешно скачан!")
        return True, {}
    else:
        return False, {
            "mod_id": mod_id,
            "mod_name": mod_name,
            "error": "Ошибка загрузки",
            "requested_mc_version": minecraft_version,
            "latest_mc_version": latest_mc_version
        }


def download_mods_concurrently(mod_list: List[str], minecraft_version: Optional[str] = None, loader: Optional[str] = "fabric") -> Tuple[int, List[Dict]]:
    downloaded_count = 0
    failed_mods = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        futures = [executor.submit(process_mod, mod_id, minecraft_version, loader) for mod_id in mod_list]

        for future in concurrent.futures.as_completed(futures):
            success, result = future.result()
            if success:
                downloaded_count += 1
            else:
                print(f"❌ Ошибка: {result.get('error')} для мода {result.get('mod_id', 'unknown')}")
                failed_mods.append(result)

    return downloaded_count, failed_mods


if __name__ == "__main__":
    mods_to_download = load_mods_list()
    if not mods_to_download:
        input("Нажмите Enter для выхода...")
        exit(1)

    print(f"🔍 Загружен список из {len(mods_to_download)} модов из файла {MODS_LIST_FILE}")
    print("Список модов:\n", "\n ".join(mods_to_download))

    # Параметры скачивания
    minecraft_version = input("Введите версию Minecraft (например 1.20.1, оставьте пустым для любой): ") or None
    loader_input = input("Введите лоадер (fabric/forge/quilt, оставьте пустым для fabric): ").strip()
    loader = loader_input if loader_input else "fabric"

    print("\n--- Начало скачивания модов ---")
    downloaded, failed = download_mods_concurrently(mods_to_download, minecraft_version, loader)

    print("\n--- Результат ---")
    print(f"📥 Скачано модов: {downloaded}/{len(mods_to_download)}")

    if failed:
        print("\n❌ Не удалось скачать следующие моды:")
        for error in failed:
            if error["error"] == "Мод не найден":
                print(f"- {error['mod_id']} (мод не существует)")
            elif error["error"] == "Не найдена подходящая версия":
                print(
                    f"- {error['mod_name']} (требуется: {error['requested_mc_version']}, последняя доступная: {error['latest_mc_version']})")
            else:
                print(f"- {error['mod_name']} (ошибка загрузки)")
    else:
        print("\n🎉 Все моды успешно скачаны!")