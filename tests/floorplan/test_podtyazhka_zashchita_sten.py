"""Защита подтяжки по стенам мерой сайта — правило 5 (T-20261206-07, совет 265, владелец TG 3596 «подтяжка никогда не делает стену хуже»). $0, без сети и без чужих папок.
Настоящие планы — боевые замеры подтяжки НОВОГО плана прогона 100 (T-20261206-01), лежат в `tests/floorplan/fixtures/podtyazhka_zashchita/<лист>/`: `k0-plan.json` (ДО), `k1-plan.json` (ПОСЛЕ),
`k0-walls.csv` / `k1-walls.csv` (walls.csv замера сайта по каждому), `fit.json` (привязка замера). Лёгкий замер сайта заменён моделью «по стене»: стена итога берёт запись замера (класс, доля)
того из двух планов (ДО или ПОСЛЕ), на положение которого она ближе — настоящий замер каждой стены считается по её чернилам, и стена, лежащая как ДО, меряется как в ДО.
Лист-картинки нет: `dt` — плоский (доля «на чернилах» по своей мерке = 1, правило 2 молчит), правила 1 (угол), 3 (стыки) и 5 работают на настоящей геометрии.
Проверяется: hmao-3786559 (в замере подтяжки w10b сошла с линии, w1 ослабла — правило 5 их возвращает, остальное принято); kazan-11840138 (w_bay_r сошла с линии); лист без ухудшений — ничего не
откатано, один замер; сбой меры — план как ДО; не сошлось за `zamery_max` — весь лист как ДО; ключ ВЫКЛ — подтяжка как до T-07 (меру не зовёт лишний раз, поля `zamery` нет); сторож «сошла после подтяжки»;
защита первого чтения (`try_podtyazhka_novogo.zashchitit_pervoe`, `try_etazhi._zashchita_pervogo`)."""
import copy
import json
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_podtyazhka_posle as TPP  # noqa: E402
import try_podtyazhka_novogo as PN  # noqa: E402

PP = TPP.PP
FX = HERE / 'fixtures' / 'podtyazhka_zashchita'
VKL = dict(PP.load_rules(), zashchita_po_stenam=True)


def _fx(name):
    d = FX / name
    return {'do': json.loads((d / 'k0-plan.json').read_text(encoding='utf-8')), 'posle': json.loads((d / 'k1-plan.json').read_text(encoding='utf-8')),
            's0': PP.steny_sajta(d / 'k0-walls.csv'), 's1': PP.steny_sajta(d / 'k1-walls.csv'), 'fit': json.loads((d / 'fit.json').read_text(encoding='utf-8'))}


def _mera_po_stenam(do, posle, s0, s1, schetchik=None):
    """модель замера сайта: стена плана берёт запись k0 или k1 — по тому положению (ДО/ПОСЛЕ), к которому ближе; «на линии» листа — доля стен «на линии»."""
    wd, wp, k = PP._po_id(do), PP._po_id(posle), PP._k_cm(do)

    def mera(plan):
        if schetchik is not None:
            schetchik.append(1)
        st = {}
        for i, w in PP._po_id(plan).items():
            st[i] = list(s1[i] if PP.dvig_cm(w, wp[i], k) < PP.dvig_cm(w, wd[i], k) else s0[i])
        n = sum(1 for c, *_ in st.values() if c == 'на линии')
        return {'status': 'легло', 'na_linii': round(n / len(st), 3), 'steny': st}
    return mera


def _idi(f, mera, rules=None, fit=None):
    dt = np.zeros((4000, 4000), np.float32)
    return PP.podtyanut_posle(f['do'], f['posle'], None, fit or f['fit'], rules or VKL, dt=dt, proverki=TPP._vse_horosho, celostnost=TPP._celostnost_net, mera_sajta=mera)


def _vernuty(zh):
    return {s['id']: s for s in zh['steny'] if s['itog'] == 'vernuta'}


def _nikto_ne_ushel_s_linii(f, itog):
    """критерий задания: среди СДВИНУТЫХ в итоге стен нет такой, что «на линии» в k0 и не «на линии» в модели замера итога."""
    mera = _mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1'])
    st, k = mera(itog)['steny'], PP._k_cm(f['do'])
    wd = PP._po_id(f['do'])
    return [i for i, w in PP._po_id(itog).items() if PP.dvig_cm(wd[i], w, k) >= float(VKL['dvig_min_cm']) and f['s0'][i][0] == 'на линии' and st[i][0] != 'на линии']


def test_hmao_w10b_i_w1_vozvrashcheny_ostalnoe_prinyato():
    f = _fx('hmao-3786559')
    assert f['s0']['w10b'][0] == 'на линии' and f['s1']['w10b'][0] != 'на линии'        # данные: в замере подтяжки w10b сошла с линии (T-06 § 2)
    itog, zh = _idi(f, _mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1']))
    v = _vernuty(zh)
    assert 'w10b' in v and v['w10b']['pravilo5'] is True and 'мера сайта' in v['w10b']['prichina'], v
    assert 'w1' in v and v['w1']['pravilo5'] is True, v                                  # 0,95 → 0,82: доля упала больше 0,05
    assert zh['reshenie'] == 'chastichno' and zh['vernuto_po_sajtu'] == sum(1 for s in v.values() if s['pravilo5'])
    assert len(v) < zh['vernuto'] + 1 and sum(1 for s in zh['steny'] if s['itog'] == 'prinyata') > 0     # остальное принято: частичный итог, не откат листа
    assert _nikto_ne_ushel_s_linii(f, itog) == []
    assert zh['zamery']['n'] >= 2 and zh['zamery']['max'] == 3 and isinstance(zh['zamery']['sek'], float)
    assert all('sajt' in s and set(s['sajt']) == {'k0', 'k1', 'itog'} for s in zh['steny'])


def test_kazan_w_bay_r_vozvrashchena():
    f = _fx('kazan-11840138')
    assert f['s0']['w_bay_r'][0] == 'на линии' and f['s1']['w_bay_r'][0] != 'на линии'
    itog, zh = _idi(f, _mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1']))
    v = _vernuty(zh)
    assert 'w_bay_r' in v and v['w_bay_r']['pravilo5'] is True, v
    assert _nikto_ne_ushel_s_linii(f, itog) == []
    w0, wi = PP._po_id(f['do'])['w_bay_r'], PP._po_id(itog)['w_bay_r']
    assert PP.dvig_cm(w0, wi, PP._k_cm(f['do'])) < 1e-6 or all(abs(a - b) < 0.02 for p, q in zip(w0['from'] + w0['to'], wi['from'] + wi['to']) for a, b in [(p, q)])   # как нарисовано (концы — по стыкам)


def test_vyklyuchen_po_umolchaniyu_pravilo_5_ne_trogaet_mery():
    """ключ `zashchita_po_stenam` ВЫКЛ (умолчание в json) — как до T-07: меру листа зовут ровно два раза (ДО и итог), поля `zamery` нет, `sajt` в стенах нет."""
    assert PP.load_rules()['zashchita_po_stenam'] is False
    f = _fx('hmao-3786559')
    n = []
    itog, zh = _idi(f, _mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1'], n), rules=PP.load_rules())
    assert len(n) == 2 and 'zamery' not in zh and all('sajt' not in s for s in zh['steny']) and zh['vernuto_po_sajtu'] == 0


def test_list_bez_uhudshenij_nichego_ne_otkatano():
    """нет ухудшенных сдвинутых стен — ровно один замер итога (после замера ДО), итог правил 1–3 как есть."""
    do, posle = TPP._plan(w5x=2.06), TPP._plan(w5x=2.0)
    n = []

    def mera(plan):
        n.append(1)
        return {'status': 'легло', 'na_linii': 0.9, 'steny': {i: ['на линии', 0.9] for i in PP._po_id(plan)}}
    itog, zh = PP.podtyanut_posle(do, posle, None, TPP.FIT, VKL, dt=TPP._dt(), proverki=TPP._vse_horosho, celostnost=TPP._celostnost_net, mera_sajta=mera)
    assert zh['reshenie'] == 'prinyato' and zh['vernuto'] == 0 and zh['vernuto_po_sajtu'] == 0 and zh['zamery']['n'] == 1
    assert len(n) == 3                                                                   # ДО, итог (правило 5) и итог снова (финальная мера листа) — у настоящих вызывающих кэш по sha плана, замеров 2
    assert abs(TPP._w(itog, 'w5')['from'][0] - 2.0) < 1e-9


def test_stena_sdvinutaya_no_ne_hudshe_ne_vozvrashchaetsya_dazhe_pri_roste_dolei_u_sosedei():
    do, posle = TPP._plan(w5x=2.06), TPP._plan(w5x=2.0)

    def mera(plan):
        luchshe = abs(TPP._w(plan, 'w5')['from'][0] - 2.0) < 1e-9
        return {'status': 'легло', 'na_linii': 0.9, 'steny': {i: ['на линии', 0.92 if luchshe else 0.90] for i in PP._po_id(plan)}}
    itog, zh = PP.podtyanut_posle(do, posle, None, TPP.FIT, VKL, dt=TPP._dt(), proverki=TPP._vse_horosho, celostnost=TPP._celostnost_net, mera_sajta=mera)
    assert zh['vernuto'] == 0 and zh['reshenie'] == 'prinyato'


def test_sboj_mery_plan_kak_do():
    f = _fx('hmao-3786559')

    def mera(plan):
        raise RuntimeError('мера сайта не посчиталась')
    itog, zh = _idi(f, mera)
    assert zh['reshenie'] == 'otkat' and 'сбой' in zh['prichina'] and itog == f['do']


def test_mera_legkaya_systemexit_stanovitsya_runtimeerror(monkeypatch, tmp_path):
    """`kolonka_po_mestu` при сбое бросает SystemExit (мимо `except Exception` защиты) — лёгкий замер превращает его в RuntimeError: защита отвечает «план как ДО», а не роняет шаг."""
    import try_polnyj as TP
    monkeypatch.setattr(TP, 'kolonka_po_mestu', lambda *a, **k: (_ for _ in ()).throw(SystemExit('не проверено: rc=1')))
    mera, zamer = PN.mera_legkaya('snap', tmp_path, 'sheet.png', 'fit.json')
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась'):
        mera(TPP._plan())
    assert zamer == {}


def test_mera_bez_sten_otkaz_pri_somnenii():
    f = _fx('hmao-3786559')
    itog, zh = _idi(f, lambda plan: {'status': 'легло', 'na_linii': 0.9})
    assert zh['reshenie'] == 'otkat' and 'walls.csv' in zh['prichina'] and itog == f['do']


def test_ne_soshlos_za_zamery_max_ves_list_kak_do():
    """после отката одной стены мера находит ухудшенной ДРУГУЮ (каждый замер — новая жертва) — не сошлось за zamery_max: весь лист как ДО, число замеров = zamery_max."""
    f = _fx('hmao-3786559')
    k, wd, wp = PP._k_cm(f['do']), PP._po_id(f['do']), PP._po_id(f['posle'])
    sdvinutye = sorted(i for i in wd if PP.dvig_cm(wd[i], wp[i], k) >= 1.0)
    n = []

    def mera(plan):
        n.append(1)
        st = {i: ['на линии', 0.9] for i in wd}
        if len(n) >= 2:
            zhertva = sdvinutye[len(n) - 2]
            if PP.dvig_cm(wd[zhertva], PP._po_id(plan)[zhertva], k) >= 1.0:
                st[zhertva] = ['сдвинута', 0.1]
        return {'status': 'легло', 'na_linii': 0.9, 'steny': st}
    itog, zh = _idi(f, mera, rules=dict(VKL, zamery_max=2))
    assert zh['reshenie'] == 'otkat' and 'не сошлось за 2 замеров' in zh['prichina'] and itog == f['do']
    assert zh['zamery']['n'] == 2 and zh['zamery']['max'] == 2


def test_stena_huzhe_klass_rang_dolya_i_shum():
    R = VKL
    assert PP.stena_huzhe(['на линии', 0.9], ['сдвинута', 0.9], R)
    assert PP.stena_huzhe(['остаток подгонки', 0.6], ['неполная', 0.6], R) and 'ранг ниже' in PP.stena_huzhe(['остаток подгонки', 0.6], ['неполная', 0.6], R)
    assert PP.stena_huzhe(['на линии', 0.95], ['на линии', 0.82], R) == 'доля на чернилах 0.95 → 0.82'
    assert PP.stena_huzhe(['на линии', 0.95], ['на линии', 0.91], R) is None                # шум в пределах ne_huzhe
    assert PP.stena_huzhe(['на линии', 0.95], ['на линии', 0.95 - R['ne_huzhe']], R) is None   # ровно порог — не хуже
    assert PP.stena_huzhe(['сдвинута', 0.3], ['на линии', 0.9], R) is None                  # лучше
    assert PP.stena_huzhe(['на линии', 0.95], ['на линии', 0.5], dict(R, stena_dolya_po_sajtu=False)) is None
    assert PP.stena_huzhe(['на линии', 0.9], ['странный класс', 0.9], R)                    # неизвестный класс — хуже любого известного
    assert PP.stena_huzhe(['на линии', None], ['на линии', None], R) is None


def test_steny_sajta_iz_walls_csv(tmp_path):
    p = tmp_path / 'walls.csv'
    p.write_text('стена,класс,длина_px,доля_на_чернилах\nw1,на линии,100,0.93\nw2,сдвинута,50,\nitogo,,,0.5\n', encoding='utf-8')
    assert PP.steny_sajta(p) == {'w1': ['на линии', 0.93, None], 'w2': ['сдвинута', None, None]}          # третье — между_гранями (T-14)
    assert PP.steny_sajta(tmp_path / 'net.csv') == {}


def test_storozh_soshli_posle_tolko_pishet():
    k1 = {'w1': ['на линии', 0.9], 'w2': ['на линии', 0.9], 'w3': ['сдвинута', 0.2]}
    itog = {'w1': ['на линии', 0.9], 'w2': ['сдвинута', 0.3], 'w3': ['на линии', 0.9]}
    s = PP.soshli_posle(k1, itog, VKL)
    assert [x['id'] for x in s] == ['w2'] and s[0]['k1'] == ['на линии', 0.9] and s[0]['itog'] == ['сдвинута', 0.3]


def test_pervoe_chtenie_zashchitit_pervoe_vklyuchaet_pravilo_5_samo(monkeypatch):
    """`zashchitit_pervoe` включает правило 5 само (ключ первого чтения — в `podtyazhka.json`, а `zashchita_po_stenam` в `podtyazhka_posle.json` остаётся false), мера — подставленная,
    журнал с секундами; настоящая защита — на плоском `dt` (листа-картинки у плана нет)."""
    f = _fx('hmao-3786559')
    assert PP.load_rules()['zashchita_po_stenam'] is False
    videli = {}
    nastoyashchaya = PP.podtyanut_posle

    def obertka(do, posle, g, fit, rules=None, **kw):
        videli['zashchita_po_stenam'] = rules['zashchita_po_stenam']
        return nastoyashchaya(do, posle, g, fit, rules, dt=np.zeros((4000, 4000), np.float32), proverki=TPP._vse_horosho, celostnost=TPP._celostnost_net, **kw)
    monkeypatch.setattr(PP, 'podtyanut_posle', obertka)
    itog, zh, z = PN.zashchitit_pervoe(f['do'], f['posle'], None, f['fit'], 'fit.json', 'sheet.png', 'snap', Path('rab'), mera=_mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1']))
    assert videli == {'zashchita_po_stenam': True} and isinstance(zh['sek'], float) and z == {}
    assert 'w10b' in _vernuty(zh) and _nikto_ne_ushel_s_linii(f, itog) == []


def test_pervoe_chtenie_sboj_zashchity_plan_kak_do(monkeypatch, tmp_path):
    """`try_etazhi._zashchita_pervogo`: любой сбой (замер, файлы) — план как ДО (не как ПОСЛЕ), причина в журнале, исключение наружу не идёт."""
    import try_etazhi as TE
    monkeypatch.setattr(PN, 'zashchitit_pervoe', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('замер упал')))
    do, posle = TPP._plan(w5x=2.06), TPP._plan(w5x=2.0)
    (tmp_path / 'opus').mkdir()
    ctx = type('C', (), {'vdir': tmp_path})()
    itog, zh = TE._zashchita_pervogo(ctx, tmp_path / 'opus' / 'plan-clean.json', tmp_path / 'fit.json', do, posle, None, TPP.FIT, tmp_path / 'sheet.png', None)
    assert itog is do and zh['reshenie'] == 'otkat' and 'замер упал' in zh['prichina']


def test_pervoe_chtenie_podklyuchenie_ne_zovetsya_pri_vykl_klyuche():
    """ключ `podtyazhka_zashchita_pervogo` ВЫКЛ в `rules/podtyazhka.json` (и подключение стоит под ним ровно один раз)."""
    R = json.loads((HERE / '..' / '..' / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert R['podtyazhka_zashchita_pervogo'] is False
    src = (HERE / '..' / '..' / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    assert src.count("R.get('podtyazhka_zashchita_pervogo') is True") == 1


def test_ne_menyaet_vhod():
    f = _fx('hmao-3786559')
    do0, posle0 = copy.deepcopy(f['do']), copy.deepcopy(f['posle'])
    _idi(f, _mera_po_stenam(f['do'], f['posle'], f['s0'], f['s1']))
    assert f['do'] == do0 and f['posle'] == posle0


def test_storozh_soshli_pishet_v_zhurnal_ne_otkatyvaya(tmp_path):
    """`_storozh_soshli`: итог сайта (overlay/walls.csv рядом с итоговым планом) против замера выбранного плана — строка `soshla_posle` в журнал; нет файла — молча."""
    opus = tmp_path / "opus"
    (opus / "overlay").mkdir(parents=True)
    (opus / "overlay" / "walls.csv").write_text("стена,класс,длина_px,доля_на_чернилах\nw1,сдвинута,100,0.2\nw2,на линии,100,0.9\n", encoding="utf-8")
    zh = {"reshenie": "prinyato"}
    PN._storozh_soshli(opus, {"plan": str(opus / "plan-clean.json")}, {"w1": ["на линии", 0.9], "w2": ["на линии", 0.9]}, zh, PP.load_rules())
    assert [s["id"] for s in zh["soshla_posle"]] == ["w1"] and zh["reshenie"] == "prinyato"
    assert json.loads((opus / PN.DIR / PN.ZHURNAL).read_text(encoding="utf-8"))["soshla_posle"][0]["itog"] == ["сдвинута", 0.2, None]
    zh2 = {}
    PN._storozh_soshli(tmp_path / "net", {"plan": str(tmp_path / "net" / "plan-clean.json")}, {"w1": ["на линии", 0.9]}, zh2, PP.load_rules())
    assert zh2 == {}
