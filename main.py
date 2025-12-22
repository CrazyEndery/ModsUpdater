import sys
import logging
from PyQt6.QtWidgets import QApplication
from gui import ModsManagerApp

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

if __name__ == "__main__":
    try:
        app = QApplication(sys.argv)
        window = ModsManagerApp()
        window.show()
        sys.exit(app.exec())
    except Exception as e:
        logging.error(f"Критическая ошибка: {e}", exc_info=True)
        sys.exit(1)
