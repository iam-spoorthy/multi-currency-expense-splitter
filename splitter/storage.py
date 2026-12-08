import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .models import Database


class JsonStore:
    """Single-file JSON store. Mutations are serialized with a lock and written atomically.

    Only safe for a single server process; multiple processes would overwrite each other.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> Database:
        if not self.path.exists():
            return Database()
        return Database.model_validate_json(self.path.read_text(encoding="utf-8"))

    def _write(self, db: Database) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(db.model_dump(mode="json"), f, indent=2)
        os.replace(tmp, self.path)

    def load(self) -> Database:
        with self._lock:
            return self._read()

    @contextmanager
    def transaction(self) -> Iterator[Database]:
        with self._lock:
            db = self._read()
            yield db
            self._write(db)
