"""Configuration of service log levels."""

import logging
import threading


class LoggingService:
    LEVELS = {
        "error": logging.ERROR,
        "warning": logging.WARNING,
        "info": logging.INFO,
    }

    def __init__(self, app_logger, access_logger):
        self._app_logger = app_logger
        self._access_logger = access_logger
        self._lock = threading.Lock()

    def apply_level(self, level):
        value = self.LEVELS[level]
        with self._lock:
            self._set_level(value)

    def save_level(self, db, level):
        value = self.LEVELS[level]
        with self._lock:
            db.execute(
                "INSERT INTO bureau_settings (key, value) VALUES ('log_level', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (level,),
            )
            db.commit()
            self._set_level(value)

    def _set_level(self, value):
        logging.getLogger().setLevel(value)
        self._app_logger.setLevel(value)
        self._access_logger.setLevel(value)

    def load_level(self, db):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'log_level'"
        ).fetchone()
        level = row["value"] if row else None
        if level not in self.LEVELS:
            raise ValueError("livello log configurato non valido")
        return level
