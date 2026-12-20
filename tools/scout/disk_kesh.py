"""Файловый кэш `{ключ: [значение, время]}` между заданиями (T-20261219-tur-za-11-min): проверка плиток и вердикт картин (`opus_dekor`),
габариты мешей декора (`flat215_demo._mesh_extents`). Один класс на все кэши — поведение записи одно.

Запись — под замком `flock` с подмешиванием того, что успел записать другой процесс, и подменой файла (`trial_bundle.write_atomic`):
два задания не теряют записи друг друга и не видят половину файла. Нет файла / не читается / не пишется — как будто кэша нет
(значение считается по-старому). Путь — функцией: окружение читается при каждом обращении (тесты подменяют его на временную папку)."""
import fcntl
import json
import os
import time


class DiskCache:
    def __init__(self, path_fn):
        self._path_fn = path_fn
        self._data: dict | None = None
        self._new: dict = {}

    def _path(self):
        p = self._path_fn()
        return p or None

    @staticmethod
    def _read(path) -> dict:
        try:
            with open(path, encoding='utf-8') as f:
                got = json.load(f)
        except (OSError, ValueError):
            return {}
        return got.get('v1') if isinstance(got, dict) and isinstance(got.get('v1'), dict) else {}

    def get(self, key):
        """→ (значение, время записи) или None."""
        if self._data is None:
            p = self._path()
            self._data = self._read(p) if p else {}
        got = self._new.get(key) or self._data.get(key)
        return tuple(got) if isinstance(got, list) and len(got) == 2 else None

    def put(self, key, value) -> None:
        self._new[key] = [value, round(time.time())]

    def flush(self, keep=lambda key, rec: True) -> None:
        p = self._path()
        if not p or not self._new:
            return
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + '.lock', 'a') as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                cur = self._read(p)
                for k, rec in self._new.items():
                    old = cur.get(k)
                    if not (isinstance(old, list) and len(old) == 2 and old[0] and not rec[0]):      # «есть» сильнее «нет»: поздний «нет» чужого задания «есть» не затирает
                        cur[k] = rec
                cur = {k: v for k, v in cur.items() if isinstance(v, list) and len(v) == 2 and keep(k, v)}
                import trial_bundle as TB
                TB.write_atomic(p, {'v1': cur})
            self._data, self._new = cur, {}
        except (OSError, ValueError, ImportError):
            pass
