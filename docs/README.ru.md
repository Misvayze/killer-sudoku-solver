# Установка и первый запуск

[Главная](../README.md) · [Алгоритм](engineering.md) · [Сервер и поддержка](support.md)

Откройте терминал в каталоге `killer-sudoku-solver`, рядом с `pyproject.toml`. На Mac можно ввести `cd`, поставить пробел, перетащить папку в Terminal и нажать Enter. В Windows откройте папку в Проводнике и выберите «Открыть в терминале».

## Что потребуется

| Режим | Требования |
| --- | --- |
| Отдельные скриншоты | Python 3.10 или новее, Tesseract 5 с языком `eng`, зависимости из `pyproject.toml` |
| Ноутбук | Всё для скриншотов и дополнительный набор `notebook` |
| Бот на компьютере | Всё для скриншотов, токен BotFather и доступ к Telegram по HTTPS |
| Бот в Docker | Работающий Docker с Compose, токен и интернет. Движок OCR и Python входят в образ. |

Команды ниже рассчитаны на Python 3.12. Библиотеки устанавливаются в отдельное окружение. Для первой установки нужен доступ к пакетам. Обработка локального изображения после установки выполняется на компьютере.

## macOS

Если на Mac установлен Homebrew, можно поставить Python 3.12 и Tesseract одной командой. Если Python уже есть, проверьте его версию и используйте соответствующий интерпретатор. [Homebrew](https://brew.sh/) · [Python для macOS](https://www.python.org/downloads/macos/)

```bash
brew install python@3.12 tesseract
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
tesseract --list-langs
killer-sudoku solve examples/screenshot.png -o solution.png
open solution.png
```

При следующем запуске откройте ту же папку и выполните `source .venv/bin/activate`.

## Windows, PowerShell

Установите Python 3.12 и Tesseract с языком English. В примере указан стандартный путь. Если при установке выбрали другую папку, замените его. Если `tesseract --list-langs` уже работает и показывает `eng`, обе строки с `$env:TESSERACT_CMD` можно пропустить. [Python для Windows](https://www.python.org/downloads/windows/) · [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html)

```powershell
py -3.12 -m venv .venv
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
& $env:TESSERACT_CMD --list-langs
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\killer-sudoku.exe solve examples\screenshot.png -o solution.png
Start-Process .\solution.png
```

Переменная `$env:TESSERACT_CMD` действует в текущем окне PowerShell. Для постоянной работы добавьте папку с `tesseract.exe` в пользовательский PATH или настройте переменную через параметры Windows. При использовании PATH проверка языка выполняется командой `tesseract --list-langs`.

## Linux, Ubuntu или Debian

```bash
sudo apt update
sudo apt install python3 python3-venv tesseract-ocr tesseract-ocr-eng fonts-dejavu-core
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
tesseract --list-langs
killer-sudoku solve examples/screenshot.png -o solution.png
```

Перед созданием окружения убедитесь, что версия Python не ниже 3.10.

## Как понять, что всё работает

В корне проекта появится `solution.png`, а терминал сообщит о 32 группах и единственном решении. Первая строка — `9 2 6 4 1 5 3 7 8`. Для проверки второго поля и полного набора тестов выполните следующие команды в активированном окружении.

```bash
killer-sudoku solve examples/transparent.png -o solution.json
python -m unittest discover -s tests -v
```

В Windows для окружения без активации используйте `.\.venv\Scripts\killer-sudoku.exe` и `.\.venv\Scripts\python.exe` вместо коротких имён команд. Ожидаемый итог — `Ran 41 tests` и `OK`.

## Свой скриншот

Поддерживаются JPG, PNG и WebP. Используйте прямой снимок с полным полем, пустыми центрами клеток и тёмными пунктирными границами. Положите изображение в локальную папку `local`, которую Git игнорирует. Создайте её перед использованием.

```bash
mkdir local
killer-sudoku solve "local/my puzzle.jpg" -o local/answer.png
killer-sudoku solve "local/my puzzle.jpg" -o local/answer.json
```

Один вызов создаёт один файл. Без `-o` появится соседний файл с окончанием `.solution.png`. Успешный повторный запуск обновляет результат. На ошибке программа сохраняет прежний файл и возвращает ненулевой код завершения.

JSON содержит `grid` — девять строк ответа, и `cages` — группы с полями `sum` и `cells`. Ячейки нумеруются от 0 до 80 слева направо и сверху вниз. Например, 10 означает вторую строку и второй столбец.

## Jupyter

В терминале с активированным окружением выполните:

```bash
python -m pip install -e ".[notebook]"
jupyter lab
```

Либо в PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[notebook]"
.\.venv\Scripts\jupyter-lab.exe
```

Откройте [Killer_Sudoku_Bot.ipynb](../notebooks/Killer_Sudoku_Bot.ipynb) и выберите **Run All**. Для своего снимка задайте `IMAGE_PATH = root / "local/my puzzle.jpg"`. Переключатель `SAVE_PNG` сохраняет итоговую картинку, `START_BOT` запускает приём сообщений. Держите файл ноутбука в структуре проекта, чтобы работал импорт пакета и поиск примеров.

## Telegram

1. Откройте [BotFather](https://t.me/BotFather), отправьте `/newbot` и задайте имя и username. Сохраните выданный токен в менеджере паролей.
2. Запустите `killer-sudoku bot`. В PowerShell без активации — `.\.venv\Scripts\killer-sudoku.exe bot`. Вставьте токен в скрытое поле терминала. Команда также принимает переменную окружения `TELEGRAM_BOT_TOKEN`. Файл `.env` в этом проекте читает Docker Compose.
3. Откройте чат с ботом, отправьте `/start` и `examples/screenshot.png`. Сверьте первую строку ответа с примером. Для мелких цифр лучше отправить оригинал как файл.
4. Нажмите Ctrl+C, чтобы завершить процесс. Для запуска 24/7 используйте [инструкцию для сервера](support.md).
