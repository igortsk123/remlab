"""Тесты правила замены второго прохода (T-20261205-28). Без листа и замера: подставные планы и оценки."""
import copy
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import zamena as Z  # noqa: E402


def kvartira(area=(12.0, 9.0), okna=2, vhod=True, zamknut=True):
    """прямоугольник 4×5 м из 4 наружных стен + перегородка → 2 комнаты, подписи площади `area`."""
    w = [
        {'id': 'a', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'b', 'from': [4, 0], 'to': [4, 5], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'c', 'from': [4, 5], 'to': [0, 5], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'd', 'from': [0, 5], 'to': [0, 0], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'p', 'from': [0, 3], 'to': [4, 3], 'kind': 'interior', 'thickness': 0.1},
    ]
    if not zamknut:
        w = [x for x in w if x['id'] != 'd']
    op = [{'id': 'win%d' % i, 'wall': 'a', 'type': 'window', 'offset': 0.5 + 1.5 * i, 'width': 1.0} for i in range(okna)]
    if vhod:
        op.append({'id': 'd_entrance', 'wall': 'c', 'type': 'door', 'offset': 1.0, 'width': 0.9})
    rooms = [{'id': 'r1', 'name': '1', 'area': area[0], 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]]},
             {'id': 'r2', 'name': '2', 'area': area[1], 'polygon': [[0, 3], [4, 3], [4, 5], [0, 5]]}]
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L1', 'walls': w, 'openings': op, 'rooms': rooms}]}


FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}
def ocenka_v3(horoshij, kind='floor_plan', status='легло'):
    """оценка в формате `zamena.ocenit` (мерка В3 с меткой)."""
    n = 9 if horoshij else 3
    return {'mera': 'В3', 'kind': kind, 'status': status, 'horoshij': horoshij, 'mesto_verno': status == 'легло', 'sten_na_linii': n, 'sten': 10, 'na_linii': n / 10}


def imena(prov):
    return {p['imya']: p['proshla'] for p in prov}


def test_ploshchad_i_oshibka():
    assert Z.ploshchad_m2([[0, 0], [4, 0], [4, 3], [0, 3]]) == pytest.approx(12.0)
    e = Z.oshibka_ploshchadej(kvartira(area=(12.0, 10.0)))   # полигоны 12 и 8 м²
    assert e['n'] == 2 and e["srednyaya"] == pytest.approx(0.1)
    p = kvartira(area=(12.0, 8.0))
    p['units'] = 'cm'
    p['levels'][0]['rooms'][0]['polygon'] = [[0, 0], [400, 0], [400, 300], [0, 300]]
    p['levels'][0]['rooms'][1]['polygon'] = [[0, 300], [400, 300], [400, 500], [0, 500]]
    assert Z.oshibka_ploshchadej(p)['srednyaya'] == pytest.approx(0.0)


def test_kontur():
    assert Z.kontur(kvartira())['zamknut'] is True
    k = Z.kontur(kvartira(zamknut=False))
    assert k['zamknut'] is False and k['vislyachih'] == 2
    p = kvartira()
    p['levels'][0]['walls'][1]['from'] = [4.1, 0.05]            # стык в пределах допуска — всё ещё замкнут
    assert Z.kontur(p)['zamknut'] is True
    p['levels'][0]['walls'][1]['from'] = [4.6, 0.0]             # щель 0,6 м — висячие концы
    assert Z.kontur(p)['zamknut'] is False


def test_vhod():
    assert Z.vhod_est(kvartira()) and not Z.vhod_est(kvartira(vhod=False))


def test_okna_px_i_pokrytie():
    a = Z.okna_px(kvartira(okna=2), FIT)
    assert len(a) == 2 and a[0][0] == pytest.approx(10 + 100.0) and a[0][1] == pytest.approx(10.0) and a[0][2] == pytest.approx(100.0)
    assert Z.okna_pokryto(a, a) == 1.0
    assert Z.okna_pokryto(a, a[:1]) == pytest.approx(0.5)
    assert Z.okna_pokryto(a, []) == 0.0
    assert Z.okna_pokryto([], []) == 1.0


def test_proverki_vse_prohodyat():
    star, nov = kvartira(area=(12.0, 9.0)), kvartira(area=(12.0, 8.0))
    assert all(imena(Z.proverki(star, nov, FIT, FIT)).values())
    assert [p['imya'] for p in Z.proverki(star, nov, FIT, FIT)] == ['комнат', 'площади', 'масштаб', 'контур', 'вход', 'окна']


def test_forma_ploshchadej():
    f = Z.forma_ploshchadej(kvartira(area=(12.0, 8.0)))
    assert f['n'] == 2 and f['mediana'] == pytest.approx(1.0) and f['razbros'] == pytest.approx(0.0)
    f = Z.forma_ploshchadej(kvartira(area=(10.5, 7.0)))                                  # ровный сдвиг +14 %: форма та же
    assert f['mediana'] == pytest.approx(12 / 10.5) and f['razbros'] == pytest.approx(0.0)
    assert Z.forma_ploshchadej(kvartira(area=(12.0, 9.0)))['razbros'] == pytest.approx(0.0588, abs=1e-3)
    p = kvartira()
    for r in p['levels'][0]['rooms']:
        r.pop('area')
    assert Z.forma_ploshchadej(p) == {'n': 0, 'mediana': None, 'razbros': None, 'otnosheniya': []}


def test_ploshchadi_po_forme_a_ne_po_srednemu():
    star = kvartira(area=(12.0, 9.0))
    sdvig = Z.proverki(star, kvartira(area=(10.5, 7.0)), FIT, FIT)                       # ровный сдвиг толщиной стены не штрафуется
    assert imena(sdvig)['площади'] is True and imena(sdvig)['масштаб'] is True
    shir = Z.proverki(star, kvartira(area=(12.0, 4.0)), FIT, FIT)                        # одна комната вдвое не то — форма сломана
    assert imena(shir)['площади'] is False
    mash = Z.proverki(star, kvartira(area=(24.0, 16.0)), FIT, FIT)                       # форма ровная, но масштаб ×2
    assert imena(mash)['площади'] is True and imena(mash)['масштаб'] is False
    with pytest.raises(TypeError):                                                        # порогов из правил нет: источник один — zamena.json
        Z.proverki(star, kvartira(area=(12.0, 8.0)), FIT, FIT, por={'masshtab_min': 1.2})


def test_okna_tolko_na_stenah_na_linii():
    star = kvartira(okna=2)
    nov = kvartira(okna=0)
    assert imena(Z.proverki(star, nov, FIT, FIT))['окна'] is False                       # без классов — все окна нынешнего в эталоне
    assert imena(Z.proverki(star, nov, FIT, FIT, klassy_star={'a': 'на линии'}))['окна'] is False
    assert imena(Z.proverki(star, nov, FIT, FIT, klassy_star={'a': 'неполная'}))['окна'] is False
    assert imena(Z.proverki(star, nov, FIT, FIT, klassy_star={'a': 'выдуманная'}))['окна'] is True      # окна на «выдуманной» стене в эталон не идут
    assert imena(Z.proverki(star, nov, FIT, FIT, klassy_star={}))['окна'] is True                       # класса нет — стена не проверена
    p = Z.proverki(star, nov, FIT, FIT, klassy_star={'a': 'сдвинута'})
    assert imena(p)['окна'] is True


def test_proverki_kazhdaya_lovit():
    star = kvartira()
    odna = copy.deepcopy(star)
    odna['levels'][0]['rooms'] = odna['levels'][0]['rooms'][:1]
    assert imena(Z.proverki(star, odna, FIT, FIT))['комнат'] is False
    assert imena(Z.proverki(odna, star, FIT, FIT))['комнат'] is True                 # комнат больше — можно
    assert imena(Z.proverki(star, kvartira(area=(20.0, 20.0)), FIT, FIT))['площади'] is False
    bez = kvartira()
    for r in bez['levels'][0]['rooms']:
        r.pop('area')
    assert imena(Z.proverki(star, bez, FIT, FIT))['площади'] is False               # подписи потеряны
    assert imena(Z.proverki(bez, star, FIT, FIT))['площади'] is True                # у нынешнего подписей нет — неприменимо
    assert imena(Z.proverki(star, kvartira(zamknut=False), FIT, FIT))['контур'] is False
    assert imena(Z.proverki(star, kvartira(vhod=False), FIT, FIT))['вход'] is False
    assert imena(Z.proverki(star, kvartira(okna=0), FIT, FIT))['окна'] is False
    assert imena(Z.proverki(kvartira(okna=0), star, FIT, FIT))['окна'] is True      # окон не было — терять нечего


def test_okna_bez_privyazki_otkaz():
    """нет привязки у нынешнего или нового — окна не сверены → проверка не прошла (отказ при сомнении, совет 260 п. 3), даже если окна те же."""
    for fs, fn in ((None, None), (FIT, None), (None, FIT)):
        p = Z.proverki(kvartira(okna=2), kvartira(okna=2), fs, fn)
        assert imena(p)['окна'] is False and 'нет привязки' in [x for x in p if x['imya'] == 'окна'][0]['podrobno']
    assert imena(Z.proverki(kvartira(okna=2), kvartira(okna=2), FIT, FIT))['окна'] is True


def test_komnatnost_obyavleniya_razbor():
    assert Z.komnatnost_obyavleniya('Продаётся 2-комнатная квартира, общая 54 м²') == 2
    assert Z.komnatnost_obyavleniya('комнат: 3; общая 70') == 3
    assert Z.komnatnost_obyavleniya('Студия 25 м²') is None
    assert Z.komnatnost_obyavleniya('') is None and Z.komnatnost_obyavleniya('квартира у метро') is None
    assert Z.komnatnost_obyavleniya('квартира', {'komnat_obyavl': 4}) == 4          # из правил
    assert Z.komnatnost_obyavleniya('2-комнатная', {'komnat_obyavl': 4}) == 4       # правила первее текста


def _s_imenami(imena_):
    p = kvartira()
    p['levels'][0]['rooms'] = [{'id': 'r%d' % i, 'name': n, 'polygon': [[0, 0], [1, 0], [1, 1]]} for i, n in enumerate(imena_)]
    return p


def test_komnatnost_proverka():
    nov = _s_imenami(['Спальня', 'Гостиная', 'Кухня', 'Санузел', 'Коридор'])
    star = _s_imenami(['Спальня', 'Кухня'])
    assert Z.zhilyh_komnat(nov) == 2
    assert Z.komnatnost_proverka(star, nov, 2)['proshla'] is True
    assert Z.komnatnost_proverka(star, nov, 3)['proshla'] is False
    d = Z.komnatnost_proverka(star, nov, None)
    assert d['proshla'] is True and 'нет данных' in d['podrobno']                         # нет числа — не провал
    d = Z.komnatnost_proverka(star, _s_imenami(['1', '2', '3']), 3)
    assert d['proshla'] is True and 'нет данных' in d['podrobno']                         # имена «1, 2, 3» не читаются — не провал
    assert Z.zhilyh_komnat(_s_imenami(['Гостиная-кухня', 'Спальня', 'С/у'])) == 2


def vhod_r3(plan, horoshij, status='легло', kind='floor_plan', **kw):
    """вход `reshit` в боевой форме: оценка В3 (`zamena.ocenit`), привязка; по умолчанию — подставная FIT (ключ fit=None убирает привязку)."""
    d = {'plan': plan, 'ocenka': ocenka_v3(horoshij, kind, status), 'fit': FIT, 'celostnost': []}
    d.update(kw)
    return d


def test_reshit_forma_r3_na_podstavnyh_planah():
    star, nov = kvartira(), kvartira(area=(12.0, 8.0))
    ok, pochemu, prov = Z.reshit(vhod_r3(star, False, 'не легло'), vhod_r3(nov, True), {}, '')
    assert ok is True and isinstance(pochemu, str) and pochemu.startswith('заменён')
    assert all(set(p) == {'kod', 'ok', 'tekst'} and isinstance(p['kod'], str) and isinstance(p['ok'], bool) and isinstance(p['tekst'], str) for p in prov)
    assert [p['kod'] for p in prov] == ['ne_3d', 'staryj_nehoroshij', 'novyj_horoshij', 'komnat', 'ploshchadi', 'masshtab', 'kontur', 'vhod', 'okna', 'komnatnost']
    ok, pochemu, prov = Z.reshit(vhod_r3(star, True), vhod_r3(nov, True), {}, '')
    assert ok is False and pochemu.startswith('не заменён') and 'хорош' in pochemu             # хорошие не трогаем
    ok, pochemu, prov = Z.reshit(vhod_r3(star, False), vhod_r3(nov, False), None, '')
    assert ok is False and 'novyj_horoshij' in pochemu
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False), vhod_r3(kvartira(vhod=False), True), {}, '')
    assert ok is False and 'vhod' in pochemu
    kz = vhod_r3(nov, True, celostnost=[{'kod': 'kontur_ne_zamknut', 'n': 1}])
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False), kz, {}, '')
    assert ok is False and 'kontur' in pochemu                                                    # строгая целостность r3 тоже учитывается
    ok, pochemu, prov = Z.reshit(vhod_r3(star, False), vhod_r3(kvartira(area=(12.0, 4.0)), True), {'ploshchad_dopusk': 5.0, 'masshtab_min': 0.0, 'okna_dolya_min': 0.0}, '')
    assert ok is False and 'ploshchadi' in pochemu                                                # пороги из правил не читаются: источник один — zamena.json (совет 260 п. 4)


def test_reshit_net_otsenki_v3_otkaz():
    """правка 1 (совет 260): оценка не в мерке В3 — отказ, а не «нехороший»; пустая оценка нынешнего — не открытая дверь."""
    star, nov = kvartira(), kvartira(area=(12.0, 8.0))
    t27 = {'horoshij': True, 'status': 'легло', 'na_linii': 0.9}                                 # формат старой оценки T-27 (доля стен overlay.json)
    for o_star, o_nov in ((ocenka_v3(False), t27), (t27, ocenka_v3(True)), ({}, ocenka_v3(True)), (None, ocenka_v3(True)),
                          (ocenka_v3(False), {}), (ocenka_v3(False), dict(ocenka_v3(True), mera='на_линии')),
                          (dict(ocenka_v3(False), horoshij='нет'), ocenka_v3(True)), (ocenka_v3(False), dict(ocenka_v3(True), horoshij=1)),
                          (ocenka_v3(False), {k: v for k, v in ocenka_v3(True).items() if k != 'kind'})):
        ok, pochemu, prov = Z.reshit(vhod_r3(star, False, ocenka=o_star), vhod_r3(nov, True, ocenka=o_nov), {}, '')
        assert ok is False and pochemu == 'не заменён: нет оценки В3' and prov[0]['kod'] == 'mera' and prov[0]['ok'] is False, (o_star, o_nov)
    old_bez = vhod_r3(star, False)
    del old_bez['ocenka']
    assert Z.reshit(old_bez, vhod_r3(nov, True), {}, '')[0] is False                              # ключа нет совсем
    o = ocenka_v3(True)
    assert Z.ocenka_v3_ok(o) and not Z.ocenka_v3_ok(dict(o, mera='В2'))


def test_reshit_3d_i_bez_privyazki_otkaz():
    """правка 3 (совет 260): 3D — не заменён (как в таблице); нет привязки у нынешнего или нового — окна не сверены, не заменён."""
    star, nov = kvartira(), kvartira(area=(12.0, 8.0))
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False, kind='render_3d'), vhod_r3(nov, True), {}, '')
    assert ok is False and pochemu == 'не заменён: 3D-картинка'                                   # вид нынешнего — из его оценки
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False), vhod_r3(nov, True, kind='render_3d'), {}, '')
    assert ok is False and pochemu == 'не заменён: 3D-картинка'
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False, kind='floor_plan'), vhod_r3(nov, True), {}, '')
    assert ok is True                                                                            # контроль: тот же вход с планом проходит
    ok, pochemu, _ = Z.reshit(dict(vhod_r3(star, False), kind='render_3d'), vhod_r3(nov, True), {}, '')
    assert ok is False and '3D' in pochemu                                                        # old.kind явный
    for fo, fn in ((None, FIT), (FIT, None), (None, None)):
        ok, pochemu, prov = Z.reshit(vhod_r3(star, False, fit=fo), vhod_r3(nov, True, fit=fn), {}, '')
        assert ok is False and 'okna' in pochemu and 'нет привязки' in [p for p in prov if p['kod'] == 'okna'][0]['tekst']
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False, klassy={'a': 'выдуманная'}), vhod_r3(nov, True), {}, '')
    assert ok is True                                                                             # klassy нынешнего принимаются (окна на «выдуманных» стенах не идут)


def test_reshit_komnatnost_iz_obyavleniya():
    star, nov = _s_imenami(['Спальня', 'Кухня']), _s_imenami(['Спальня', 'Гостиная', 'Кухня'])
    for p in (star, nov):
        p['levels'][0]['walls'] = kvartira()['levels'][0]['walls']
        p['levels'][0]['openings'] = kvartira()['levels'][0]['openings']
    ok, pochemu, prov = Z.reshit(vhod_r3(star, False), vhod_r3(nov, True), {}, '3-комнатная квартира')
    k = [p for p in prov if p['kod'] == 'komnatnost'][0]
    assert k['ok'] is False and ok is False and 'komnatnost' in pochemu                           # объявление: 3, жилых 2
    ok, pochemu, prov = Z.reshit(vhod_r3(star, False), vhod_r3(nov, True), {}, 'квартира у метро')
    assert [p for p in prov if p['kod'] == 'komnatnost'][0]['ok'] is True


T17 = Path('/home/pakar/remlab-logs/T-20261205-17/perestroenie')
T25 = Path('/home/pakar/remlab-logs/T-20261205-28')


def _nastoyashchie(name):
    import json
    sl = T17 / 'chestnyj/sluchai.json'
    a = T17 / 'pachki/pilot' / name / 'A.plan.json'
    if not (sl.is_file() and a.is_file()):
        pytest.skip('нет данных пилота p3 на этой машине')
    c = next(c for c in json.loads(sl.read_text(encoding='utf-8')) if c['vid'] == 'list' and c['name'] == name)
    rd = lambda p: json.loads(Path(p).read_text(encoding='utf-8'))  # noqa: E731
    return rd(c['planI']), rd(c['fit']), rd(a), rd(a.with_name('A.fit.json'))


def _klassy_nyneshnego(name):
    """классы стен нынешнего плана листа — из мерки T-63 (`res.json`, план И), как в tablica.py."""
    import glob
    import json
    sl = T17 / 'chestnyj/sluchai.json'
    c = next(c for c in json.loads(sl.read_text(encoding='utf-8')) if c['vid'] == 'list' and c['name'] == name)
    for f in glob.glob('/home/pakar/remlab-logs/T-20261204-63/out-full/**/res.json', recursive=True):
        R = json.loads(Path(f).read_text(encoding='utf-8'))
        for k in (c['id'], c['id'] + '-I', c['id'] + '-i'):
            if k in R:
                return R[k]['I']['steny']
    pytest.skip('нет мерки T-63 для %s' % name)


def test_reshit_na_nastoyashchih_planah_pilota():
    """вызов в форме r3 на НАСТОЯЩИХ планах (нынешний planI и план А пилота p3), оценки — как в таблице пилота: E-L04 заменить, 004 — нет (площади), 047 — хороший."""
    old, fo, new, fn = _nastoyashchie('E-L04-kazan-11850656')
    ok, pochemu, prov = Z.reshit(vhod_r3(old, False, fit=fo), vhod_r3(new, True, fit=fn), {}, '')
    assert ok is True, (pochemu, prov)
    assert {p['kod'] for p in prov} >= {'komnat', 'ploshchadi', 'kontur', 'vhod', 'okna', 'komnatnost'}
    old, fo, new, fn = _nastoyashchie('004-spb-13979517')
    ok, pochemu, prov = Z.reshit(vhod_r3(old, False, fit=fo), vhod_r3(new, True, fit=fn), {}, '')
    assert ok is False and 'ploshchadi' in pochemu
    assert [p for p in prov if p['kod'] == 'ploshchadi'][0]['ok'] is False
    old, fo, new, fn = _nastoyashchie('047-msk-14289476')
    ok, pochemu, _ = Z.reshit(vhod_r3(old, True, fit=fo), vhod_r3(new, True, fit=fn), {}, '')
    assert ok is False and pochemu.startswith('не заменён')
    old, fo, new, fn = _nastoyashchie('E-L04-kazan-11850656')
    ok2, pochemu2, _ = Z.reshit(vhod_r3(old, False, fit=None), vhod_r3(new, True, fit=None), {}, '')   # без привязок — окна не сверены, отказ
    assert ok2 is False and 'okna' in pochemu2


def test_reshit_sovpadaet_s_tablicej_pilota():
    """таблица пилота (`tablica-pilot.tsv`, T-28) считана через `reshit`; `reshit` на тех же планах и оценках даёт те же «заменить» на всех нехороших листах."""
    import csv
    import json
    tab = T25 / 'tablica-pilot.tsv'
    if not tab.is_file():
        pytest.skip('нет tablica-pilot.tsv')
    n = 0
    for r in csv.DictReader(tab.open(encoding='utf-8'), delimiter='\t'):
        if r['нынешний_В3'] != '0' or r['заменить'] == 'сбой' or r['причина'].endswith('3D-картинка'):
            continue
        old, fo, new, fn = _nastoyashchie(r['лист'])
        ok, pochemu, _ = Z.reshit(vhod_r3(old, False, fit=fo, klassy=_klassy_nyneshnego(r['лист'])), vhod_r3(new, r['А_В3'] == '1', fit=fn), {}, '')
        assert ok == (r['заменить'] == 'да'), (r['лист'], pochemu, r['причина'])
        n += 1
    assert n >= 8


def test_reshit_edinstvennaya_funkciya_resheniya():
    """таблица и бой — одна функция (совет 260 п. 2): `reshenie` из модуля убрана; хорошие не трогаем, оба нехорошие — нет, плохая проверка — нет."""
    assert not hasattr(Z, 'reshenie')
    star = kvartira()
    assert Z.reshit(vhod_r3(star, True), vhod_r3(star, True), {}, '')[0] is False
    assert Z.reshit(vhod_r3(star, False), vhod_r3(star, False), {}, '')[0] is False
    ok, pochemu, _ = Z.reshit(vhod_r3(star, False), vhod_r3(kvartira(vhod=False), True), {}, '')
    assert ok is False and 'vhod' in pochemu
    assert Z.reshit(vhod_r3(star, False), vhod_r3(star, True), {}, '')[0] is True


def test_opredelenie_to_zhe_chto_na_sajte():
    """замена опирается на horoshij.ocenka: на листе «не легло» новый не может быть хорошим."""
    import horoshij as H
    steny = {str(i): 'на линии' for i in range(10)}
    novye = [{'id': str(i), 'klass': 'на линии', 'dlina_cm': 300} for i in range(10)]
    plan = kvartira()
    plan['levels'][0]['walls'] = [{'id': str(i), 'from': [0, i], 'to': [1, i], 'kind': 'interior'} for i in range(10)]
    assert H.ocenka('floor_plan', 'легло', steny, novye, plan=plan, vkl_d=True, opredelenie='В3')['horoshij'] is True
    assert H.ocenka('floor_plan', 'не легло', steny, novye, plan=plan, vkl_d=True, opredelenie='В3')['horoshij'] is False
