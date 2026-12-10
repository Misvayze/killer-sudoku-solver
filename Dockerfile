FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_THREAD_LIMIT=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 sudoku \
    && useradd --uid 10001 --gid sudoku --create-home sudoku

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install . \
    && tesseract --list-langs | grep -Fx eng

USER sudoku
ENTRYPOINT ["killer-sudoku"]
CMD ["--help"]
