"""Command-line entry points for local solves and Telegram long polling."""

import argparse
import getpass
import json
import os
import sys
import tempfile
from pathlib import Path

from .errors import OcrUnavailable, PuzzleError
from .pipeline import solve_image
from .telegram_bot import TelegramError, run_bot


def save_result(result, target):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
            temporary = Path(output.name)
            if target.suffix.lower() == ".json":
                text = json.dumps(result.as_dict(), ensure_ascii=False, indent=2) + "\n"
                output.write(text.encode("utf-8"))
            else:
                result.image.save(output, format="PNG")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="killer-sudoku", description="Killer Sudoku from screenshots")
    sub = parser.add_subparsers(dest="command", required=True)
    local = sub.add_parser("solve", help="Recognize a board and return its unique solution")
    local.add_argument("image", type=Path, help="Input JPG, PNG or WebP")
    local.add_argument("-o", "--output", type=Path, help="Output .png or .json (default: <stem>.solution.png)")
    sub.add_parser("bot", help="Run the Telegram photo-to-solution bot")
    args = parser.parse_args(argv)
    try:
        if args.command == "bot":
            token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
            if not token and sys.stdin.isatty():
                token = getpass.getpass("Токен от BotFather: ").strip()
            if not token:
                raise TelegramError("Задай TELEGRAM_BOT_TOKEN перед запуском бота.")
            run_bot(token)
        else:
            if not args.image.is_file():
                raise PuzzleError(f"Файл не найден: {args.image}")
            target = args.output or args.image.with_name(args.image.stem + ".solution.png")
            if target.suffix.lower() not in {".png", ".json"}:
                raise PuzzleError("Для результата выбери расширение .png или .json.")
            if target.resolve() == args.image.resolve():
                raise PuzzleError("Укажи путь результата, отличный от исходного изображения.")
            result = solve_image(args.image)
            save_result(result, target)
            print(f"{len(result.groups)} cages, 81 cells, unique solution. {target}")
        return 0
    except KeyboardInterrupt:
        return 130
    except (PuzzleError, OcrUnavailable, TelegramError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
