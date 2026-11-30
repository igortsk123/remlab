"""Общая и жилая — ВЗЯТОЙ квартиры на листе с несколькими квартирами (директор router 30.11; try_etazhi.obshchaya_kvartiry, правило
labels_try/kvartira-vybor.json obshchaya_kvartiry). Листы — те же, что в test_labels8b (spb-10463179, kazan-10643283), таблица — настоящий KT.build.
До правки: spb — обе квартиры с общей 56,5 (объявление), kazan — обе 46,62 (жилая кв. 1 из итога листа)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / 'tools' / 'floorplan', Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import komnaty_tablica as KT  # noqa: E402
import test_labels8b as TL  # noqa: E402  — те же ответы читателя листов
import try_etazhi as te  # noqa: E402

R = json.loads(te.KVARTIRA_VYBOR.read_text(encoding='utf-8'))


def _var(src, obyav):
    _, kv = te.odna_kvartira(src, obyav)
    return te.varianty_kvartir(src, kv, lambda s: KT.build(s, [], person_text='', listing_text=obyav, chitatel=None, person_parsed=None, edits=None), obyav)


def _itog(v):
    d = te.sverka_doc(v['tab'])
    return d['total']['cell']['v'], d['total']['cell']['why'], d['total']['living']


def test_spb_kazhdaya_kvartira_svoya_obshchaya():
    var = _var(TL.SPB_10463179, TL.SPB_OBYAVLENIE)
    (o1, w1, z1), (o2, w2, z2) = (_itog(v) for v in var['varianty'])
    assert (o1, o2) == (39.6, 39.9)                                  # было 56,5 у обеих (объявление — чужая квартира)
    assert w1 == w2 == R['obshchaya_kvartiry_tekst']
    assert (z1, z2) == (30.1, 28.9)                                   # жилая — её жилые строки
    assert all(v['tab']['obshchaya']['ploshchad']['kvartira']['bylo'] == 56.5 for v in var['varianty'])


def test_kazan_kazhdaya_kvartira_svoya_obshchaya():
    var = _var(TL.KAZAN_10643283, TL.KAZAN_OBYAVLENIE)
    (o1, _w1, z1), (o2, _w2, z2) = (_itog(v) for v in var['varianty'])
    assert (o1, o2) == (83.35, 40.38)                                 # было 46,62 у обеих
    assert z1 == 46.62 and z2 == 19.52                                # жилая кв. 1 = напечатанная на листе 46,62


def _tab(obshchaya, src='plan', stroki=((10.0, 'living', False), (5.0, 'kitchen', False), (3.0, 'balcony', True))):
    return {'stroki': [{'nomer': i, 'tip': t, 'ulica': u, **{p: {'znach': v if p == 'ploshchad' else None, 'src': 'plan' if p == 'ploshchad' else None,
                                                                 'zhyoltoe': None} for p in KT.POLYA}}
                       for i, (v, t, u) in enumerate(stroki)],
            'obshchaya': {'nazvanie': 'Общая площадь', 'ploshchad': {'znach': obshchaya, 'src': src, 'zhyoltoe': KT.ZH_OBSH}, 'zhilaya': None},
            'pereprosy': [{'vid': 'summa', 'summa': 15.0, 'obshchaya': obshchaya}]}


def test_sintetika_chuzhaya_obshchaya_zamenena():
    t = _tab(56.5)
    assert te.obshchaya_kvartiry(t, {'vzyata': 1}) == {'bylo': 56.5, 'stalo': 15.0, 'zhilaya': 10.0}   # балкон не в сумме
    assert t['obshchaya']['ploshchad']['src'] == 'calc' and not t['pereprosy']


def test_minus_kontrol():
    t = _tab(15.5)                                                    # общая сходится с суммой (≤ 10 %) — как была
    assert te.obshchaya_kvartiry(t, {'vzyata': 1}) is None and t['obshchaya']['ploshchad']['znach'] == 15.5 and t['pereprosy']
    t = _tab(56.5)                                                    # одна квартира на листе (kv None) — как была
    assert te.obshchaya_kvartiry(t, None) is None and t['obshchaya']['ploshchad']['znach'] == 56.5
    for src in ('ruki', 'person'):                                    # правка руками и слова человека — главнее
        t = _tab(56.5, src=src)
        assert te.obshchaya_kvartiry(t, {'vzyata': 1}) is None and t['obshchaya']['ploshchad']['znach'] == 56.5
    t = _tab(56.5)                                                    # правило выключено — как была
    assert te.obshchaya_kvartiry(t, {'vzyata': 1}, dict(R, obshchaya_kvartiry=False)) is None
    one = {'plan': 'yes', 'rooms': [{'name': 'Кухня', 'area_text': '9,8', 'area_m2': 9.8, 'pt': [200, 300]}], 'dims': [], 'totals': []}
    out, kv = te.odna_kvartira(one, 'Общая площадь 56,5 м²')          # лист с одной квартирой: kv None — правило не зовётся
    assert kv is None and out is one
    d = te.sverka_doc(_tab(56.5))                                     # без правки — прежняя пометка общей
    assert d['total']['cell']['v'] == 56.5 and d['total']['cell']['why'] != R['obshchaya_kvartiry_tekst']


def test_masshtab_ot_obshchej_kvartiry(tmp_path):
    t = _tab(56.5)
    te.obshchaya_kvartiry(t, {'vzyata': 1})
    (tmp_path / 'komnaty.json').write_text(json.dumps(t), encoding='utf-8')
    assert te.obshchaya_dlya_masshtaba(tmp_path) == 15.0
    import listing
    assert listing.total_area('Общая площадь %s м²' % te._m2(15.0))['m2'] == 15.0     # build_result отдаёт её decide_scale текстом
    (tmp_path / 'komnaty.json').write_text(json.dumps(_tab(56.5)), encoding='utf-8')
    assert te.obshchaya_dlya_masshtaba(tmp_path) is None                                # −контроль: общая не заменена — масштаб как раньше
    assert te.obshchaya_dlya_masshtaba(tmp_path / 'net') is None
