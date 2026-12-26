"""AD2-5 · п. 5: журнал решений и режимы пунктов (tools/direktor/ad2/resheniya.py). По умолчанию всё в тени; решение — строка
в файле и событие в базе; включение — время в журнал решений и строка в журнал испытания; строка сводки считает действия и тень."""
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402


@pytest.fixture
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_RESHENIYA', str(tmp_path / 'resheniya.jsonl'))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, srez(tmp_path / 'vhod'))
    return db, tmp_path


def test_ten_po_umolchaniyu_i_zapis(mir):
    db, tmp = mir
    assert {p: v for p, v in rs.rezhimy().items() if p not in rs.PO_UMOLCHANIYU} == {p: 'ten' for p in rs.PUNKTY if p not in rs.PO_UMOLCHANIYU}      # без файла: тень, кроме умолчаний 26.12
    assert {rs.rezhimy()[p] for p in rs.PO_UMOLCHANIYU} == {'vkl'}
    with s.tx(db) as c:
        z = rs.zapisat(c, 'p1', 'Z1 5 → 80 %', 'сдан SHA', 'hod.txt: «SHA abc123»', 'вернуть 5 % в zadachi.tsv')
        assert z['ten'] is True
        assert rs.stroka_svodki(c, '2000-01-01') == '🤖 решений за обход: 0 · в тени 1'
    zap = [json.loads(x) for x in open(tmp / 'resheniya.jsonl', encoding='utf-8')]
    assert zap[0]['chto'] == 'Z1 5 → 80 %' and zap[0]['otkat'].startswith('вернуть')
    with pytest.raises(s.Conflict):
        with s.tx(db) as c:
            rs.zapisat(c, 'p9', 'x', 'y', 'z', 'w')


@pytest.mark.parametrize('znachenie', ['5', None, 'VKL', 'on', '', ['vkl']])
def test_chuzhoe_znachenie_punkta_s_umolchaniem_vkl_eto_ten(mir, znachenie):
    """Пункт с умолчанием vkl (workers_v2, napravleniya6): записано в файле чужое значение (опечатка, null, регистр) — «ten» (безопасно), а не умолчание vkl; пункт, которого в файле нет, — vkl.
    Порча «чужое значение → умолчание» (rab2, 26.12) — красный."""
    db, tmp = mir
    (tmp / 'rezhimy.json').write_text(json.dumps({'workers_v2': znachenie, 'napravleniya6': znachenie, 'svodka_gotovoe': znachenie}), encoding='utf-8')
    r = rs.rezhimy()
    assert r['workers_v2'] == r['napravleniya6'] == r['svodka_gotovoe'] == 'ten'
    (tmp / 'rezhimy.json').write_text(json.dumps({'workers_v2': znachenie}), encoding='utf-8')
    r = rs.rezhimy()
    assert r['workers_v2'] == 'ten' and r['napravleniya6'] == 'vkl'                                   # не записан — умолчание; записан чужим — ten


def test_vklyuchenie_v_zhurnal_ispytaniya(mir):
    db, tmp = mir
    hod = tmp / 'hod.txt'
    rs.vklyuchit(db, 'p1', 'predlozhenie', 'директор 19.12 08:00', hod=str(hod))
    assert rs.rezhimy()['p1'] == 'predlozhenie' and rs.rezhimy()['p2'] == 'ten'
    assert 'ВКЛЮЧЕНИЕ p1 (прогресс) ten → predlozhenie' in hod.read_text(encoding='utf-8')
    with s.tx(db) as c:
        rs.zapisat(c, 'p1', 'Z1 5 → 80 %', 'сдан SHA', 'hod', 'вернуть')
        assert rs.stroka_svodki(c, '2000-01-01') == '🤖 решений за обход: 2 (прогресс 1, журнал решений 1)'
