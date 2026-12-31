"""Z180-n13б (владелец 29.12 06:40, все 7 тем): боевой sessii.tsv — все семь направлений указывают на ЖИВЫЕ окна ведущих (сессия:окно),
каждое окно — на машине, где такая tmux-сессия есть; окна не повторяются. Файл читается как есть из git, без подмены."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_prinyal import KOD  # noqa: E402

REESTR = os.path.join(KOD, 'sessii.tsv')
# tmux-сессия → машина, где она живёт (проверено 29.12 06:40: common — remlab-c1..c4; algor — work:remlab-a1..a7; router — «рабочие»:r12, r13)
SESSIYA_MASHINA = {'common': 'common', 'work': 'algor', 'рабочие': 'router', 'rabochie': 'pakardev'}   # rabochie — с 31.12 ведущие v2, v7 (TG 1469)


def stroki():
    return [ln.rstrip('\n').split('\t') for ln in open(REESTR, encoding='utf-8') if ln.strip() and not ln.startswith('#')]


def test_sem_napravlenij_po_poryadku():
    assert [s[0] for s in stroki()] == ['1', '2', '3', '4', '5', '6', '7']


def test_kazhdyj_vedushchij_zhivoe_okno_sessiya_dvoetochie_okno():
    for n, mashina, okno in stroki():
        assert ':' in okno, f'направление {n}: «{okno}» — нет сессия:окно, поднялся бы менеджер menedzher-{n}, а не ведущий'
        sessiya, _, nazv = okno.partition(':')
        assert sessiya and nazv, f'направление {n}: пустая сессия или окно'


def test_sessiya_na_svoej_mashine():
    for n, mashina, okno in stroki():
        sessiya = okno.partition(':')[0]
        assert SESSIYA_MASHINA.get(sessiya) == mashina, f'направление {n}: сессия «{sessiya}» живёт на {SESSIYA_MASHINA.get(sessiya)}, а в реестре {mashina}'


def test_okna_ne_povtoryayutsya():
    okna = [(s[1], s[2]) for s in stroki()]
    assert len(set(okna)) == len(okna)


def test_reestr_chitaetsya_kodom_s_dvoetochiem(monkeypatch, tmp_path):
    sys.path.insert(0, KOD)
    import napr
    monkeypatch.delenv('NAPR_REESTR', raising=False)
    monkeypatch.setenv('NAPR_STATE_DIR', str(tmp_path / 'st'))
    r = {x['n']: x for x in napr.reestr_chitat()}
    assert sorted(r) == ['1', '2', '3', '4', '5', '6', '7']
    assert r['4']['okno'] == 'common:remlab-c1' and r['1']['okno'] == 'рабочие:r13' and r['2']['mashina'] == 'pakardev'
