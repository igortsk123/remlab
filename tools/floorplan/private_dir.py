"""Z118 (владелец TG 4596–4598): закрытая папка проекта `remlab-private` — промпты /try и прочее «как мы делаем», чего не должно быть в публичном репо.

Где лежит: переменная `REMLAB_PRIVATE_DIR` (путь к рабочей копии закрытого репо), иначе `<корень проекта>/private/` (в .gitignore). Нет ни того, ни другого —
всё читается из репо, как раньше (запасной путь до удаления файлов из репо, Z118 Э0–Э2). Внутри закрытой папки пути ТЕ ЖЕ, что в репо:
`private/tools/floorplan/prompty/opus/v19.md` ↔ `tools/floorplan/prompty/opus/v19.md` — поэтому читателю достаточно указать путь относительно корня репо.

Файл отдельный и без зависимостей: его грузят по пути (prompty_aktivnye, читатели промптов, сборщик снимка), а не через пакет."""
import os
from pathlib import Path

ENV = 'REMLAB_PRIVATE_DIR'
REPO = Path(__file__).resolve().parents[2]


def private_root():
    """Корень закрытой папки или None. Переменная задана, а папки нет — ошибка (молча читать из репо нельзя: путь опечатан)."""
    e = os.environ.get(ENV)
    if e:
        p = Path(e).expanduser()
        if not p.is_dir():
            raise ValueError('%s=%s — такой папки нет' % (ENV, e))
        return p
    p = REPO / 'private'
    return p if p.is_dir() else None


def put(rel: str) -> Path:
    """Путь файла/папки `rel` (от корня репо): есть в закрытой папке — оттуда, иначе из репо."""
    root = private_root()
    if root is not None and (root / rel).exists():
        return root / rel
    return REPO / rel


def istochnik(rel: str) -> str:
    """'private' или 'repo' — откуда `put(rel)` возьмёт файл (для журнала и MANIFEST снимка)."""
    root = private_root()
    return 'private' if root is not None and (root / rel).exists() else 'repo'
