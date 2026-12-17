"""AD2 · C: теневой обход из базы (tools/direktor/ad2/c_obhod.py, T-20261217-ai-director-2 C). Подставной срез из test_ad2_import.
Проверяем: legacy → director.plan даёт только archive_or_revise (комплект не ведёт непересмотренные задачи); расхождение % — conflict;
сводка комплекта собирается из базы без главных (D02 — только legacy); построчная сверка с /plan и реестром ловит подложенные ошибки
(%, раздел, знак, лишняя и пропавшая задача, шапка) и молчит на совпадающих."""
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (там же remlab_tmp.use и путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import c_obhod  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import store as s  # noqa: E402

NOW = datetime(2026, 12, 17, 21, 47, tzinfo=timezone.utc)
REESTR = ('Z1\tНочь\tпокрасить\t5\tр6\t1\t-\n'
          'Z2\tНочь\tправка\t100\tв main\t2\t-\n'
          'Z3\tПотом\tочередная\t0\tочередь\t3\t-\n')
SVODKA = ('*Обход 21:44 чт · открыто задач 2, готовность 2 %*\n'
          '🎨 к5 · x\n'
          '*Ночь*\n'
          '⏳ 1\\. покрасить — 5 %\n'
          '✅ 2\\. правка — 100 %\n'
          '*Потом*\n'
          '🕓 3\\. очередная — 0 %\n')


def baza(tmp_path, reestr=REESTR, svodka=SVODKA):
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text(reestr, encoding='utf-8')
    (vhod / 'svodka-obhoda.md').write_text(svodka, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    with s.tx(db, True) as c:
        zad, snap, seq = c_obhod.snimok(c, NOW)
    return zad, snap, seq


def test_legacy_tolko_peresmotr_i_svodka_iz_bazy(tmp_path):
    zad, snap, seq = baza(tmp_path)
    assert {step for _, step, _ in c_obhod.D.plan(snap)} == {'archive_or_revise'}
    assert snap.order == () and snap.mode == 'shadow'
    x = c_obhod.vypusk(zad, snap, seq, NOW.isoformat())
    t = c_obhod.bulletin.render(x, NOW)
    assert t.splitlines()[0].startswith('*Обход чт 21:47 · план 2 %') and '⭐' not in t


def test_conflict_po_dvum_protsentam(tmp_path):
    zad, snap, _ = baza(tmp_path, svodka=SVODKA.replace('покрасить — 5 %', 'покрасить — 9 %'))
    assert {i.task: i.signal for i in snap.items}['Z1'] == 'conflict'


def test_sverka_molchit_na_sovpadayushchem(tmp_path):
    zad, _, _ = baza(tmp_path)
    bad, _ = c_obhod.sverka(zad, SVODKA, REESTR, set())
    assert [b for b in bad if 'источника' not in b and '🕓' not in b] == []


def test_sverka_lovit_podlozhennoe(tmp_path):
    zad, _, _ = baza(tmp_path)
    plohaya = (SVODKA.replace('готовность 2 %', 'готовность 50 %').replace('покрасить — 5 %', 'покрасить — 7 %')
               .replace('✅ 2', '⏳ 2').replace('🕓 3\\. очередная — 0 %\n', '') + '⏳ 9\\. чужая — 1 %\n')
    bad, _ = c_obhod.sverka(zad, plohaya, REESTR, set())
    tekst = '\n'.join(bad)
    for ozhid in ('шапка', 'Z1 7 %', 'Z2 знак ⏳', 'Z3 (0 %) нет в сводке', 'Z9 нет в базе'):
        assert ozhid in tekst, (ozhid, bad)
    bad2, _ = c_obhod.sverka(zad, SVODKA.replace('*Ночь*', '*Утро*'), REESTR, set())
    assert any('в разделе «Утро»' in b for b in bad2)
    bad3, _ = c_obhod.sverka(zad, SVODKA.replace('✅ 2\\. правка — 100 %\n', ''), REESTR, {'Z2'})
    assert not any('Z2' in b for b in bad3)          # ✅ показан раньше — скрыт по правилу
