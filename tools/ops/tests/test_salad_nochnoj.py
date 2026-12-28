"""Z163-n1 · ночные ворота Salad (tools/scout/salad/salad_nochnoj.py): вторая живая машина или > порога за сутки → ❗ в ХОД и в файл для бота; ничего не гасим.
Поддельные API Salad и Clore, временные папки; ни одного живого вызова и ни одного ключа."""
import json
import os
import sys

SALAD = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'scout', 'salad'))
CLORE = os.path.normpath(os.path.join(SALAD, '..', 'clore'))
for p in (SALAD, CLORE):
    if p not in sys.path:
        sys.path.insert(0, p)
import salad_nochnoj as N  # noqa: E402
import salad_schetchik as S  # noqa: E402

T0 = 1_800_000_000.0
RULES = {'max_mashin_zhivyh': 1, 'max_usd_sutki': 5, 'povtor_h': 2}


def gruppa(name, running=1, status='running'):
    return {'name': name, 'priority': 'high', 'current_state': {'status': status, 'instance_status_counts': {'running_count': running}},
            'container': {'resources': {'gpu_classes': []}}}


def api(*gruppy, padaet=False):
    def get(path):
        if padaet:
            raise OSError('сеть')
        if path.endswith('/containers'):
            return {'items': list(gruppy)}
        return {'items': []}
    return get


def hod_v(spisok):
    def f(text, now, path=None):
        spisok.append(text)
        return True
    return f


def prog(tmp_path, now, *gruppy, hod, clore=None, padaet=False, cena=0.1):
    return N.tik(now=now, d=str(tmp_path), rules=RULES, get=api(*gruppy, padaet=padaet), clore=clore or (lambda: {'ok': False, 'prichina': 'нет'}), hod=hod,
                 price_rules=lambda name: cena)


def test_odna_mashina_tiho_i_fajl_zapisan(tmp_path):
    hod = []
    r = prog(tmp_path, T0, gruppa('g1'), hod=hod_v(hod))
    assert r['itog']['vorota'] == {} and hod == []
    d = json.load(open(tmp_path / 'salad-clore.json', encoding='utf-8'))
    assert d['salad']['machines'] == 1 and d['salad']['running'] == 1 and abs(d["salad"]["usd_h"] - 0.1) < 1e-9 and d['v'] == 1


def test_vtoraya_zhivaya_mashina_trevoga_v_hod_i_fajl_povtor_raz_v_2_chasa(tmp_path):
    hod = []
    r = prog(tmp_path, T0, gruppa('g1'), gruppa('g2'), hod=hod_v(hod))
    assert 'mashin' in r['itog']['vorota'] and len(hod) == 1 and 'живых машин 2 при допустимых 1' in hod[0] and 'ничего не гашу' in hod[0]
    prog(tmp_path, T0 + 600, gruppa('g1'), gruppa('g2'), hod=hod_v(hod))
    assert len(hod) == 1                                                       # тот же вид — не чаще раза в 2 ч
    d = json.load(open(tmp_path / 'salad-clore.json', encoding='utf-8'))
    assert 'mashin' in d['vorota']                                             # а в файле для бота ворота видны всегда, пока в силе
    prog(tmp_path, T0 + 3 * 3600, gruppa('g1'), gruppa('g2'), hod=hod_v(hod))
    assert len(hod) == 2                                                       # через 3 часа — снова
    prog(tmp_path, T0 + 3 * 3600 + 600, gruppa('g1'), hod=hod_v(hod))
    r = prog(tmp_path, T0 + 3 * 3600 + 1200, gruppa('g1'), gruppa('g2'), hod=hod_v(hod))
    assert len(hod) == 3                                                       # вернулось в норму → сброс → новая беда сразу


def test_machiny_v_zakaze_tozhe_zhivye(tmp_path):
    hod = []
    r = prog(tmp_path, T0, gruppa('g1'), gruppa('g2', running=0, status='deploying'), hod=hod_v(hod))
    assert 'mashin' in r['itog']['vorota']                                     # группа «создаётся» — деньги ещё не идут, но она уже вторая


def test_bolshe_5_dollarov_za_sutki(tmp_path):
    hod = []
    for i in range(144):                                                       # сутки тиков по 10 минут при 0,9 $/ч ≈ 21 $
        S.add_row({'at': T0 - 86400 + i * 600, 'usd_h': 0.9, 'ok': True, 'machines': 1}, str(tmp_path))
    r = prog(tmp_path, T0, gruppa('g1'), hod=hod_v(hod), cena=0.9)
    assert 'sutki' in r['itog']['vorota'] and 'при пороге 5 $/сутки' in hod[0]
    assert 'mashin' not in r['itog']['vorota']


def test_temp_bolshe_5_dollarov_v_sutki_trevoga_srazu_bez_istorii(tmp_path):
    """Одна машина, истории нет (за сутки 0), цена 0,3 $/ч = 7,2 $/сутки > 5 → ❗ в первом же тике, не через 17 часов; 0,2 $/ч = 4,8 — тихо."""
    hod = []
    r = prog(tmp_path, T0, gruppa('g1'), hod=hod_v(hod), cena=0.3)
    assert 'tempo' in r['itog']['vorota'] and 'sutki' not in r['itog']['vorota'] and len(hod) == 1
    assert '7.20 $/сутки при пороге 5' in hod[0] and 'Ничего не гашу' in hod[0]
    prog(tmp_path, T0 + 600, gruppa('g1'), hod=hod_v(hod), cena=0.3)
    assert len(hod) == 1                                                       # не чаще раза в 2 ч
    prog(tmp_path, T0 + 1200, gruppa('g1'), hod=hod_v(hod), cena=0.2)
    assert 'tempo' not in json.load(open(tmp_path / 'salad-clore.json', encoding='utf-8'))['vorota']   # цена упала — в норму, сброс
    r2 = prog(tmp_path, T0 + 1800, gruppa('g1'), hod=hod_v(hod), cena=0.3)
    assert 'tempo' in r2['itog']['vorota'] and len(hod) == 2                   # новая беда — сразу
    hod2 = []
    r3 = prog(tmp_path / 'ok', T0, gruppa('g1'), hod=hod_v(hod2), cena=0.2)
    assert r3['itog']['vorota'] == {} and hod2 == []                           # 4,8 $/сутки ≤ 5 — тихо


def test_temp_ne_dublirujet_sutki_i_vtoruyu_mashinu_ne_zameshchaet(tmp_path):
    hod = []
    for i in range(144):
        S.add_row({'at': T0 - 86400 + i * 600, 'usd_h': 0.9, 'ok': True, 'machines': 1}, str(tmp_path))
    r = prog(tmp_path, T0, gruppa('g1'), hod=hod_v(hod), cena=0.9)
    assert 'sutki' in r['itog']['vorota'] and 'tempo' not in r['itog']['vorota']
    hod2 = []
    r2 = prog(tmp_path / 'b', T0, gruppa('g1'), gruppa('g2'), hod=hod_v(hod2), cena=0.1)
    assert set(r2['itog']['vorota']) == {'mashin'} and len(hod2) == 1          # две дешёвые машины (4,8 $/сутки): вторая — ❗, темп молчит


def test_api_ne_otvetil_ne_vydaem_lozhnyh_mashin_a_slepota_cherez_3_tika(tmp_path):
    hod = []
    for i in range(3):
        r = prog(tmp_path, T0 + i * 600, hod=hod_v(hod), padaet=True)
    assert 'mashin' not in r['itog']['vorota'] and 'slepota' in r['itog']['vorota'] and len(hod) == 1 and r['itog']['salad']['ok'] is False


def test_pismo_a7_vladeltsu_ne_ukhodit_i_gruppy_bolshe_razresheno_ne_shlyom(tmp_path):
    hod = []
    r = prog(tmp_path, T0, gruppa('g1'), hod=hod_v(hod))                       # одна машина; у a7 без файла разрешения «разрешено 0» → ❗ gruppy — у нас его нет
    assert 'gruppy' not in r['itog']['vorota'] and r['v_hod'] == []


def test_clore_chitaetsya_bez_pobochnogo_i_sboj_ne_valit_tik():
    class Fake:
        def __init__(self, key):
            assert key == 'k'

        def my_orders(self):
            return [{'id': 1, 'price': 3.5}, {'id': 2, 'price': 1.0}]

        def wallets(self):
            return {'USD-Blockchain': 12.5}

    c = N.clore_chitat({'CLORE_API_KEY': 'k'}, klass=Fake)
    assert c == {'ok': True, 'zakazov': 2, 'balans_usd': 12.5, 'usd_sutki': 4.5, 'cena_chitaetsya': True}
    assert N.clore_chitat({}, klass=Fake)['ok'] is False
    Fake.my_orders = lambda self: (_ for _ in ()).throw(RuntimeError('секрет-ключ'))
    r = N.clore_chitat({'CLORE_API_KEY': 'k'}, klass=Fake)
    assert r['ok'] is False and 'секрет' not in json.dumps(r, ensure_ascii=False)


def test_clore_bez_zakazov_ne_vydumyvaet_cenu():
    class Fake:
        def __init__(self, key):
            pass

        def my_orders(self):
            return [{'id': 1}]

        def wallets(self):
            raise RuntimeError('x')

    c = N.clore_chitat({'CLORE_API_KEY': 'k'}, klass=Fake)
    assert c['ok'] and c['zakazov'] == 1 and c['usd_sutki'] is None and c['cena_chitaetsya'] is False and c['balans_usd'] is None


def test_tolko_chtenie_nichego_ne_gasit():
    kod = open(N.__file__, encoding='utf-8').read()
    for zapret in ('cancel_order', 'create_order', 'set_order_hours', '/stop', '/start', 'method=', 'urlopen', 'os.remove', 'unlink', 'rmtree'):
        assert zapret not in kod, zapret


def test_klyuchej_v_fajle_net(tmp_path, monkeypatch):
    monkeypatch.setenv('SALAD_API_KEY', 'SEKRETSALAD123')
    hod = []
    prog(tmp_path, T0, gruppa('g1'), gruppa('g2'), hod=hod_v(hod))
    vse = ' '.join(open(os.path.join(tmp_path, f), encoding='utf-8').read() for f in os.listdir(tmp_path)) + ' '.join(hod)
    assert 'SEKRETSALAD123' not in vse


def test_pravila_lezhat_v_json_a_ne_v_kode():
    r = N.load_rules()
    assert r['max_mashin_zhivyh'] == 1 and r['max_usd_sutki'] == 5 and r['povtor_h'] == 2
