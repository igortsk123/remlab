"""T-20261207-04 (а): прямая Claude остаётся прямой и после шага 1 (`etazhi/styki.py:derzhat`, `try_etazhi._pryamo_posle_shaga`)."""
import sys
from pathlib import Path

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP / 'etazhi'))
sys.path.insert(0, str(FP))

import plastilin as PL  # noqa: E402
import pryamye_linii as PR  # noqa: E402
import styki as ST  # noqa: E402
import try_etazhi as TE  # noqa: E402

R = PL.load_rules()


def plan(*steny, openings=()):
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b)} for i, a, b in steny], 'openings': [dict(o) for o in openings], 'rooms': []}]}


def stena(p, i):
    w = next(w for w in p['levels'][0]['walls'] if w['id'] == i)
    return [round(float(x), 2) for x in w['from']], [round(float(x), 2) for x in w['to']]


def porcha(a, b):
    return PR.schet(a, b, 1.0, R)['narusheniya']


CLAUDE = plan(('v', (0, 0), (0, 600)), ('h', (0, 600), (500, 600)), ('p', (500, 600), (500, 0)), ('t', (0, 0), (500, 0)))


def test_povorot_shagom_1_otkatyvaetsya_a_parallelnyj_sdvig_ostaetsya():
    posle = plan(('v', (0, 0), (9, 600)), ('h', (9, 600), (500, 600)), ('p', (510, 600), (510, 0)), ('t', (0, 0), (510, 0)))
    posle['levels'][0]['walls'][1]['to'] = [510, 600]                       # правая стена сдвинута параллельно на 10 см, соседи дотянуты
    assert porcha(CLAUDE, posle)
    out, zh = ST.derzhat(CLAUDE, posle, 1.0, R)
    assert porcha(CLAUDE, out) == [] and [x['stena'] for x in zh['pryamye_otkaty']] == ['v']
    assert stena(out, 'v') == ([0.0, 0.0], [0.0, 600.0])
    assert stena(out, 'p') == ([510.0, 600.0], [510.0, 0.0])                # честный сдвиг шага 1 не потерян


def test_nechego_otkatyvat_plan_tot_zhe():
    posle = plan(('v', (6, 0), (6, 600)), ('h', (6, 600), (500, 600)), ('p', (500, 600), (500, 0)), ('t', (6, 0), (500, 0)))
    out, zh = ST.derzhat(CLAUDE, posle, 1.0, R)
    assert out is posle and not any(zh.values())


def test_stenu_cheloveka_ne_trogaem():
    posle = plan(('v', (0, 0), (9, 600)), ('h', (9, 600), (500, 600)), ('p', (500, 600), (500, 0)), ('t', (0, 0), (500, 0)))
    out, zh = ST.derzhat(CLAUDE, posle, 1.0, R, bez=['v'])
    assert stena(out, 'v') == ([0.0, 0.0], [9.0, 600.0]) and not zh['pryamye_otkaty']


def test_vyklyuchatel(monkeypatch):
    posle = plan(('v', (0, 0), (9, 600)), ('h', (9, 600), (500, 600)), ('p', (500, 600), (500, 0)), ('t', (0, 0), (500, 0)))
    fit = {'scale_px_per_unit_cm': 1.0}
    assert R['vkl_pl_pryamoe_ostaetsya'] is False
    assert TE._pryamo_posle_shaga(CLAUDE, posle, fit, ()) == (posle, None)
    monkeypatch.setattr(PL, 'load_rules', lambda *a, **kw: dict(R, vkl_pl_pryamoe_ostaetsya=True))
    out, zh = TE._pryamo_posle_shaga(CLAUDE, posle, fit, ())
    assert out is not posle and porcha(CLAUDE, out) == [] and zh['pryamye_otkaty']


def _ploho(*ids_na_linii_pri_povorote):
    """поддельный замер: названная стена на линии, только пока она повёрнута (x конца 9), прочие — на линии всегда."""
    def na_linii(p):
        vse = {w['id'] for w in p['levels'][0]['walls']}
        povernuta = stena(p, 'v')[1][0] == 9.0
        return vse - (set() if povernuta else set(ids_na_linii_pri_povorote))
    return na_linii


POVOROT = plan(('v', (0, 0), (9, 600)), ('h', (9, 600), (500, 600)), ('p', (500, 600), (500, 0)), ('t', (0, 0), (500, 0)))


def test_povorot_na_liniyu_ostaetsya():
    out, zh = ST.derzhat(CLAUDE, POVOROT, 1.0, R, na_linii=_ploho('v'))
    assert stena(out, 'v') == ([0.0, 0.0], [9.0, 600.0])
    assert zh['povorot_na_chernila'] == [{'uroven': 0, 'stena': 'v'}] and not zh['pryamye_otkaty'] and not zh['ostalis']
    assert [x for x in porcha(CLAUDE, out) if x['tip'] in ST.STYKI] == []


def test_povorot_mimo_linii_otkatyvaetsya():
    out, zh = ST.derzhat(CLAUDE, POVOROT, 1.0, R, na_linii=lambda p: {'h', 'p', 't'})           # повёрнутая стена не на линии ни так, ни так
    assert stena(out, 'v') == ([0.0, 0.0], [0.0, 600.0]) and zh['povorot_na_chernila'] == []


def test_na_linii_i_s_uglom_claude_otkatyvaetsya():
    out, zh = ST.derzhat(CLAUDE, POVOROT, 1.0, R, na_linii=lambda p: {'v', 'h', 'p', 't'})
    assert stena(out, 'v') == ([0.0, 0.0], [0.0, 600.0]) and zh['povorot_na_chernila'] == []


def test_povorot_cenoj_drugih_sten_otkatyvaetsya():
    def na_linii(p):
        return {'v'} if stena(p, 'v')[1][0] == 9.0 else {'h', 'p', 't'}                          # повернув, теряем три соседние
    out, zh = ST.derzhat(CLAUDE, POVOROT, 1.0, R, na_linii=na_linii)
    assert stena(out, 'v') == ([0.0, 0.0], [0.0, 600.0]) and zh['povorot_na_chernila'] == []
