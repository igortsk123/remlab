"""Z232: забракованные человеком модели не идут на сайт ни через демо, ни через каталог конфигуратора (Z224 §3 В/Б, слово владельца 840).

Единый список — `room_bindings.rejected_sql()/rejected_ids()`; демо вычитает его из индекса прода (`prod_index`), каталог читает файл,
который выгружает `mesh_rejected_export.py` тем же запросом. Здесь — на подставных строках «из базы», без базы и без сети.
"""
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import mesh_queue  # noqa: E402
import mesh_rejected_export as EXP  # noqa: E402
import room_bindings as RB  # noqa: E402

INDEX = {'1_clean', '2_rejected', '3_kane', '4_cut'}      # индекс прода (накопительный)


def fake_db(rows):
    """Подменная `mesh_queue.db`: на запрос единого списка — строки `rows` (как ответит база), на запрос мягкого карантина — пусто."""
    def db(q, quiet=True):
        return [[s] for s in rows] if 'last_rev' in q else []
    return db


@pytest.fixture
def без_сети(monkeypatch):
    def boom(*a, **k):
        raise OSError('нет сети')
    monkeypatch.setattr(urllib.request, 'urlopen', boom)      # прод «не ответил» → запасной список fallback()


def индекс(monkeypatch, rows):
    monkeypatch.setattr(mesh_queue, 'db', fake_db(rows))
    return RB.prod_index(lambda: set(INDEX))


# ── 1–2. запрос: один, три источника ─────────────────────────────────────────────────────────────────────────────

def test_запрос_един_и_берёт_три_источника():
    q = RB.rejected_sql()
    assert "mesh_status='rejected'" in q                                   # брак человека на товаре
    assert 'distinct on (sku)' in q and 'created desc' in q and "status='owner_reject'" in q   # действующий отказ = ПОСЛЕДНЯЯ ревизия
    assert 'mesh_quarantine' in q and RB.hard_sql() in q                   # жёсткий карантин — то же условие, что у привязки
    assert q.startswith('select sku from (') and q.count(' union ') == 2   # один запрос из трёх частей, не три копии условия


def test_ids_через_подчёркивание_и_пустые_строки_отброшены():
    assert RB.rejected_ids(lambda q: [['112923:10'], ['5:x_y'], [None], []]) == {'112923_10', '5_x_y'}


def test_ошибка_базы_не_глотается_в_rejected_ids():
    def db(q):
        raise RuntimeError('нет таблицы')
    with pytest.raises(RuntimeError):
        RB.rejected_ids(db)


# ── 3–5. демо: prod_index вычитает список ────────────────────────────────────────────────────────────────────────

def test_забракованная_без_карантина_вычтена_чистая_остаётся(без_сети, monkeypatch, capsys):
    got = индекс(monkeypatch, ['2:rejected'])                              # products.rejected, строки карантина нет
    assert got == {'1_clean', '3_kane', '4_cut'} and '2_rejected' not in got
    assert '1_clean' in got and got.quarantined == {'2_rejected'}
    assert 'карантин/брак: моделей убрано из демо 1' in capsys.readouterr().out


def test_owner_reject_при_ready_как_стеллаж_кейн_вычтена(без_сети, monkeypatch):
    got = индекс(monkeypatch, ['3:kane'])                                  # products.mesh_status=ready, но последняя ревизия owner_reject
    assert '3_kane' not in got and got == {'1_clean', '2_rejected', '4_cut'}


def test_все_три_источника_вместе_чистая_ready_остаётся(без_сети, monkeypatch):
    got = индекс(monkeypatch, ['2:rejected', '3:kane', '4:cut'])
    assert got == {'1_clean'} and got.quarantined == {'2_rejected', '3_kane', '4_cut'}


def test_база_не_ответила_предупреждение_а_не_тишина(без_сети, monkeypatch, capsys):
    def db(q, quiet=True):
        raise RuntimeError('нет базы')
    monkeypatch.setattr(mesh_queue, 'db', db)
    got = RB.prod_index(lambda: set(INDEX))
    assert got == INDEX                                                    # поведение демо прежнее: без базы не падает …
    assert 'WARN:карантин/брак не прочитан' in capsys.readouterr().out     # … но про дыру говорит громко


def test_параметр_quarantine_работает_как_прежде(без_сети, monkeypatch):
    monkeypatch.setattr(mesh_queue, 'db', fake_db([]))
    assert RB.prod_index(lambda: {'x', 'y'}, quarantine=lambda: {'y'}) == {'x'}


# ── 6–8. выгрузка для каталога ────────────────────────────────────────────────────────────────────────────────────

def test_выгрузка_пишет_отсортированный_список_со_временем(tmp_path):
    now = datetime(2026, 12, 29, 19, 0, 5, tzinfo=timezone.utc)
    p = tmp_path / 'd' / 'mesh-rejected.json'
    body = EXP.write(str(p), ['b_2', 'a_1', 'b_2', None, ''], now)
    d = json.loads(p.read_text(encoding='utf-8'))
    assert d == body and d['ids'] == ['a_1', 'b_2'] and d['count'] == 2 and d['generatedAt'] == '2026-12-29T19:00:05Z'
    assert not [f for f in p.parent.iterdir() if f.name.endswith('.tmp')]  # временного файла не осталось


def test_пустой_список_не_пишем_старый_файл_цел(tmp_path):
    p = tmp_path / 'mesh-rejected.json'
    EXP.write(str(p), ['a_1'])
    before = p.read_text(encoding='utf-8')
    with pytest.raises(ValueError):
        EXP.write(str(p), [])
    assert p.read_text(encoding='utf-8') == before


def test_main_сбой_базы_код_1_файл_не_тронут(tmp_path, monkeypatch, capsys):
    p = tmp_path / 'mesh-rejected.json'
    monkeypatch.setattr(RB, 'rejected_ids', lambda db=None: (_ for _ in ()).throw(RuntimeError('нет базы')))
    assert EXP.main(['--out', str(p)]) == 1 and not p.exists()
    assert 'выгрузка забракованных не удалась' in capsys.readouterr().err
    monkeypatch.setattr(RB, 'rejected_ids', lambda db=None: {'a_1'})
    assert EXP.main(['--out', str(p)]) == 0 and json.loads(p.read_text(encoding='utf-8'))['ids'] == ['a_1']


def test_свежесть_в_выгрузке_ровно_сутки_у_читателя():
    """Договор двух сторон: писатель ставит `generatedAt` в UTC с секундами — читатель (`catalogue-select.mjs`) разбирает `Date.parse`."""
    s = EXP.payload(['a_1'], datetime.now(timezone.utc) - timedelta(hours=1))['generatedAt']
    assert datetime.strptime(s, '%Y-%m-%dT%H:%M:%SZ')
