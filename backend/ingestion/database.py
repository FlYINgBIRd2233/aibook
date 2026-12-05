"""MySQL connection settings and lightweight .env loading."""

from __future__ import annotations

import os
from pathlib import Path

import pymysql
from novelscope_paths import PROJECT_ROOT


APP_ROOT = PROJECT_ROOT
ENV_FILE = APP_ROOT / "database" / ".env"


def load_env_file(path: Path = ENV_FILE) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key:
            os.environ.setdefault(key, value)


def connect():
    load_env_file()
    password = os.environ.get("DB_PASSWORD")
    if password is None:
        raise RuntimeError("DB_PASSWORD is missing; set it in the environment or aibook/database/.env")
    return pymysql.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ.get("DB_USER", "root"),
        password=password,
        database=os.environ.get("DB_NAME", "aibook_trend"),
        charset=os.environ.get("DB_CHARSET", "utf8mb4"),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
        connect_timeout=int(os.environ.get("DB_CONNECT_TIMEOUT", "10")),
    )
