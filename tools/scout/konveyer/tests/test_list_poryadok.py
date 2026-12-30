"""Z1672: лист (`list.py`) не зависит от порядка прогона — `tools/assets` в sys.path ставится перед каждым импортом sides_sheet, а не побочным эффектом
импорта модуля. Почему: conftest этой папки зовёт `monkeypatch.syspath_prepend`; откат возвращает sys.path к снимку и стирает всё, что добавил первый
импорт `list` внутри теста, — а `list` уже в sys.modules и путь второй раз не ставит (красный `test_na_list_jpg_slovo_vladelca` после `test_zashchita_progona`)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import list as L  # noqa: E402


def _bez_assets(monkeypatch):
    """Как после отката monkeypatch.syspath_prepend: модуль `list` загружен, tools/assets из sys.path пропал, sides_sheet не импортирован."""
    monkeypatch.setattr(sys, 'path', [p for p in sys.path if os.path.abspath(p) != L.ASSETS])
    monkeypatch.delitem(sys.modules, 'sides_sheet', raising=False)
    assert L.ASSETS not in sys.path


def test_ryad_sveta_tura_ne_zavisit_ot_sys_path(monkeypatch):
    _bez_assets(monkeypatch)
    y0, y1 = L.ryad_sveta_tura(900, 200)
    assert 0 < y1 - y0 <= 200 and 'sides_sheet' in sys.modules


def test_pomoshchnik_stavit_put_pered_importom(monkeypatch):
    _bez_assets(monkeypatch)
    SS = L._sides_sheet()
    assert SS.__name__ == 'sides_sheet' and os.path.dirname(os.path.abspath(SS.__file__)) == L.ASSETS


def test_vse_importy_sides_sheet_v_list_idut_cherez_pomoshchnika():
    """Общее правило: прямой `import sides_sheet` в list.py (кроме самого помощника) вернёт зависимость от порядка."""
    kod = open(L.__file__, encoding='utf-8').read().replace('import sides_sheet  # noqa: PLC0415\n    return sides_sheet', '')
    assert 'import sides_sheet' not in kod
