"""Z118 волна 2В: где лежит корпус базы знаний `remlab_knowledge_db_v1/` — один источник пути для kdb и его тестов.

Корпус может лежать в закрытой папке проекта (`REMLAB_PRIVATE_DIR` или `<репо>/private/`, см. tools/floorplan/private_dir.py): путь внутри тот же,
что в репо. Есть там папка `remlab_knowledge_db_v1` — читаем оттуда целиком, нет — из репо, как раньше (запасной путь до удаления из репо).
Переменная задана, а папки нет — ошибка (молча читать из репо нельзя). Файл private_dir.py грузится по пути, без пакета; нет его рядом (старая копия) — репо."""
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
NAME = "remlab_knowledge_db_v1"


def _kb_root() -> Path:
    pd = REPO_ROOT / "tools" / "floorplan" / "private_dir.py"
    if not pd.is_file():
        return REPO_ROOT / NAME
    spec = importlib.util.spec_from_file_location("remlab_private_dir", pd)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return Path(mod.put(NAME))


KB_ROOT = _kb_root()
