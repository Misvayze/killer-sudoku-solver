# Killer Sudoku Vision

Send a screenshot to a Telegram bot and get the completed board back. The Python pipeline reads the dashed outlines and tiny clue sums, reconstructs all 81 cells, and returns a solution only after it has ruled out a second one. The same pipeline runs locally from a terminal or a notebook.

![An empty Killer Sudoku screenshot next to the verified solution with blue digits](docs/assets/before-after.jpg)

[Русский README](docs/README.ru.md) · [Demo notebook](notebooks/Killer_Sudoku_Bot.ipynb) · [Engineering notes and evaluation (RU)](docs/engineering.md) · [Portfolio case study (PDF, RU)](docs/Killer_Sudoku_Portfolio.pdf)

## Try the included board

With Python 3.10+ and Tesseract 5 with English data installed, open the repository root (the directory containing `pyproject.toml`) in a terminal. In an activated virtual environment, run:

```bash
python -m pip install .
killer-sudoku solve examples/screenshot.png -o solution.png
```

The PNG keeps the original clues visible and places a blue digit in each cell. Export the recognized cages and the completed grid for inspection with:

```bash
killer-sudoku solve examples/transparent.png -o solution.json
```

The repository includes the expected answer for each image. The transparent example uses a different puzzle with 34 cages. [Example inputs and reference JSON](examples/)

| On your computer | Install the OCR engine |
| --- | --- |
| macOS with Homebrew | `brew install tesseract` |
| Ubuntu or Debian | `sudo apt install tesseract-ocr tesseract-ocr-eng` |
| Windows | Install Tesseract with English data. Add its directory to PATH or set `TESSERACT_CMD` to the full path of `tesseract.exe`. |

To check the language data, run `tesseract --list-langs` and look for `eng`. [Tesseract installation guide](https://tesseract-ocr.github.io/tessdoc/Installation.html)

## Telegram and Docker

Create a bot with [BotFather](https://t.me/BotFather). For an interactive local run, enter `killer-sudoku bot` and paste the token at the hidden prompt. The bot replies to a photo or a PNG/JPEG/WebP image document. Sending the original as a file preserves fine print.

If recognition leaves a missing or inconsistent sum, the bot can show an enlarged cell with the clue outlined in red. Reply directly to that photo with the correct sum. The bot rechecks the board and asks about another clue if needed. The OCR score comes from Tesseract and is uncalibrated. A score of 80 does not imply 80% accuracy.

To check a specific cage, attach the caption `/check 1 2` to the input image. The numbers are the row and column of any cell inside the cage, counted from 1 on the upright board. On `examples/screenshot.png`, reply with `12`. Send `/cancel` to stop. Pending reviews are stored in memory for up to 10 minutes per prompt, one per sender and chat, with a limit of 16 across the bot. A restart clears the reviews.

On a server with Docker Compose, copy `.env.example` to `.env`, set `TELEGRAM_BOT_TOKEN` in that file, then run:

```bash
docker compose up -d --build
docker compose logs -f bot
```

Use `docker compose down` to stop. The container includes Python, the OCR engine, English data and a font. It runs as an unprivileged user. Long polling needs outbound HTTPS access to Telegram. Run one polling process per bot token.

## Look inside

| Part | How it works |
| --- | --- |
| Normalize the lighting | Detect light clues on dark backgrounds and compensate for uneven brightness using a local estimate of the background. |
| Locate the board | Check the major grid lines, correct perspective when needed, then use the clue positions to undo quarter turns. |
| Recover the cages | A local contrast measurement finds dashes on 144 shared edges. Flood fill joins connected cells. Cage color is optional. |
| Read the clues | Tesseract reads the sheet and retries uncertain digits in isolation. If the clues conflict, the solver tries additional thresholds and ranks observed sums by votes and confidence. |
| Verify the answer | Digit domains shrink under Sudoku and cage constraints. Search branches on the smallest remaining domain and stops if it finds a second solution. |

Use an unfilled 9×9 board with dashed outlines and a clue in the top-left cell of each cage. Keep all four corners visible. The solver returns an upright, light-background board even when the input is rotated or uses a dark theme. The JSON coordinates follow this upright orientation.

The image tests use two reference puzzles with simulated shadows, rotations and changes in contrast. Real phone photos, strong blur and very small clues can still cause recognition failures. A unique answer validates the *recognized* puzzle. Exact image-to-reference tests check the recognition itself. The bot requests a clearer image when more than a third of the clues are missing. Manual sum review assumes the cage boundaries are correct.

## Reproduce the checks

```bash
python -m unittest discover -s tests -v
```

The suite compares **every cell assignment, cage sum and solved digit** on two reference puzzles. It also exercises image transformations, inconsistent or ambiguous puzzles, CLI output and the Telegram HTTP exchange using an in-memory transport. The test suite uses the installed Tesseract binary and runs without a Telegram token.

For the notebook, install `python -m pip install -e ".[notebook]"` and run `jupyter lab` from the repository root. CI is configured to test the package on Linux, macOS and Windows, execute the demonstration notebook on Linux, and compare both reference outputs from a Docker container. [Workflow](.github/workflows/ci.yml)
