# настройки Superset, секреты из переменных окружения
import os

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]
# служебная база Superset (пользователи, графики, дашборды)
# хранится в SQLite на томе superset_data
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db"

BABEL_DEFAULT_LOCALE = "ru"
LANGUAGES = {"ru": {"flag": "ru", "name": "Русский"},
             "en": {"flag": "us", "name": "English"}}

FEATURE_FLAGS = {"DASHBOARD_NATIVE_FILTERS": True}
# кэш запросов на 5 минут
DATA_CACHE_CONFIG = {"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300}

# числа по-русски: 12 345,6
D3_FORMAT = {"decimal": ",", "thousands": " ", "grouping": [3],
             "currency": ["", ""]}
