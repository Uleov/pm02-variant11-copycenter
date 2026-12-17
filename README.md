# Вариант 11. Заказы и расход бумаги в копицентре (ПМ.02)

## Среда и версии
- Python 3.12.10 (стандартная библиотека: `sqlite3`, `http.server`, `urllib`, `tkinter`, `unittest`, `csv`, `json`)
- Внешние пакеты для запуска приложений и тестов не требуются.

## Структура проекта
- `shared/` — общее расчётное ядро (`calc.py`), модели (`models.py`), HTTP-клиент (`http_client.py`)
- `db/` — скрипты создания и обновления БД (`schema_v1.sql`, `migrate_v2.sql`, `database.py`, `seed.py`), снимок `snapshot_v1.db`, рабочая `copycenter.db`, массовая `mass_v2.db`
- `api/` — локальный HTTP API сервис (`server.py`, `service.py`)
- `client_a/` — проект A «Заказы на тираж» (`app.py`, экраны A1–A4)
- `client_b/` — проект B «Производственный стол» (`app.py`, экраны B1–B4 и панель диагностики)
- `client_c/` — проект C «Контроль тиража» (`app.py`, экраны C1–C4)
- `csv_data/` — тестовые файлы `input.csv` и `invalid.csv`
- `tests/` — 30 автоматических проверок (`test_unit.py`, `test_api_db.py`, `test_ui.py`, `test_e2e.py`)
- `defect_copy/` — копия контрольного дефекта Ф-26 (`calc_buggy.py`, `check_defect.py`)
- `k4_change/` — копия очного изменения К4 (`calc_before.py`, `calc_after.py`, `test_k4.py`)
- `Отчет.docx` — отчёт по практике

## Команды запуска
Все команды выполняются из корневой папки проекта (на Windows с `PYTHONIOENCODING=utf-8`):

1. Инициализация, миграция и сброс учебной базы (создаёт `snapshot_v1.db`, обновляет `copycenter.db` до V2 и генерирует `mass_v2.db` на 159 событий):
```powershell
python db/seed.py --mode all --seed 42
```

2. Запуск локального HTTP API сервиса:
```powershell
python api/server.py --db db/copycenter.db --port 8765
```

3. Запуск трёх отдельных клиентов (в разных окнах терминала):
```powershell
python client_a/app.py --api http://127.0.0.1:8765 --client C4
python client_b/app.py --api http://127.0.0.1:8765 --role master
python client_c/app.py --api http://127.0.0.1:8765
```

4. Запуск всех автоматических тестов (30 тестов + 2 теста К4):
```powershell
python -m unittest discover -s tests -v
python -m unittest k4_change/test_k4.py -v
python defect_copy/check_defect.py
```
