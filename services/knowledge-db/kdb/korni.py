"""Z118 волна 2В: где лежит корпус базы знаний `remlab_knowledge_db_v1/` — один источник пути для kdb и его тестов.

Корпус может лежать в закрытой папке проекта (`REMLAB_PRIVATE_DIR` или `<репо>/private/`, см. tools/floorplan/private_dir.py): путь внутри тот же,
что в репо. Есть там папка `remlab_knowledge_db_v1` — читаем оттуда целиком, нет — из репо, как раньше (запасной путь до удаления из репо).
Переменная задана, а папки нет — ошибка (молча читать из репо нельзя). Файл private_dir.py грузится по пути, без пакета; нет его рядом (старая копия) — репо.
Корпуса нет НИ в закрытой папке, НИ в репо — ошибка `FileNotFoundError` «нет корпуса: ни …, ни …» при первом же импорте: читатели не падают дальше
невнятным «нет входных пакетов». Путь к корпусу строится только здесь: сторож — tests/test_korni.py (`test_put_k_korpusu_tolko_cherez_korni`)."""
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
NAME = "remlab_knowledge_db_v1"


def _kb_root(repo_root: Path = REPO_ROOT) -> Path:
    pd = repo_root / "tools" / "floorplan" / "private_dir.py"
    zakrytaya = None
    if pd.is_file():
        spec = importlib.util.spec_from_file_location("remlab_private_dir", pd)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        kandidat = Path(mod.put(NAME))        # закрытая папка, если корпус там есть, иначе путь репо
        root = mod.private_root()
        zakrytaya = (root / NAME) if root is not None else None
        if kandidat.exists():
            return kandidat
    v_repo = repo_root / NAME
    if v_repo.exists():
        return v_repo
    raise FileNotFoundError(
        "нет корпуса базы знаний: ни %s, ни %s (закрытая папка не подключена: задайте REMLAB_PRIVATE_DIR или положите корпус в <репо>/private/%s)"
        % (zakrytaya if zakrytaya is not None else "<закрытая папка не найдена>", v_repo, NAME))


KB_ROOT = _kb_root()
