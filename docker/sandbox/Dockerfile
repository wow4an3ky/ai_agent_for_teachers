# Образ песочницы для запуска кода студентов.
# Сборка:  docker build -t academic-sandbox:latest docker/sandbox
# Нужен интернет только при сборке; при запуске у контейнера нет сети.
FROM python:3.12-slim

RUN pip install --no-cache-dir "pytest>=8,<9"
# Если лабораторные используют сторонние библиотеки, добавьте их здесь, например:
# RUN pip install --no-cache-dir numpy pandas matplotlib

WORKDIR /work
