"""`tools/scout/konveyer/shag_chasti.py` — шаг «chasti» (З6): части PartLLM для цвета по частям, без Salad (запуск подменяется `dop['chasti_zapusk']`).
Нужны numpy и trimesh (job конвейера с шагом цвета)."""
import json
import os
import re
import types
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, REPO)
np = pytest.importorskip('numpy')
trimesh = pytest.importorskip('trimesh')

from tools.scout.konveyer import kodom as KD  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import run as RUN  # noqa: E402
from tools.scout.konveyer import shag_chasti as S  # noqa: E402
from tools.scout.konveyer import shag_cvet as CV  # noqa: E402
from tools.scout.konveyer import vzamen_clore as VZ  # noqa: E402

N_GRANEJ = 12                                                    # коробка trimesh: 12 треугольников


def _tovar(tmp_path, nomer='112923:123456'):
    d = tmp_path / nomer.replace(':', '_')
    d.mkdir()
    glb = str(d / 'glb_forma.glb')
    trimesh.creation.box((1, 1, 1)).export(glb)
    return K.Tovar(nomer=nomer, papka=str(d), fayly={'glb_forma': glb})


def _kont(tmp_path, **dop):
    return K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'chasti_obraz': 'ghcr.io/x/mesh-parts-trial@sha256:test', 'chasti_stop_pauza_s': 0, **dop})


class Zapusk:
    """Подмена драйвера: на «start» кладёт faces.npy и meta.json по номерам из items.json, на «--stop-only» считает гашение."""
    def __init__(self, metki=None, rc=0, kladyom=True, names=('seat', 'leg'), cost=0.03):
        self.vyzovy, self.metki, self.rc, self.kladyom, self.names, self.cost = [], metki, rc, kladyom, list(names), cost

    def __call__(self, cmd, log, env=None, cwd=None):
        self.vyzovy.append(cmd)
        if '--stop-only' in cmd:
            return 0
        out = cmd[cmd.index('--out') + 1]
        items = json.load(open(cmd[cmd.index('--items') + 1], encoding='utf-8'))
        if self.kladyom:
            for it in items:
                d = os.path.join(out, it['sid'])
                os.makedirs(d, exist_ok=True)
                lab = self.metki if self.metki is not None else np.array([0] * 6 + [1] * 6, np.int32)
                np.save(os.path.join(d, 'faces.npy'), lab)
                json.dump({'names': self.names, 'rc': 0}, open(os.path.join(d, 'meta.json'), 'w'))
        json.dump({'cost_usd_est': self.cost, 'group': 'g'}, open(os.path.join(out, 'summary.json'), 'w'))
        return self.rc


def _otmetka(t):
    return json.load(open(os.path.join(t.papka, 'chasti', 'chasti.json'), encoding='utf-8'))


def test_uspeh_chasti_lozhatsya_v_papku_tovara_a_vtoroj_raz_iz_kesha(tmp_path):
    t, z = _tovar(tmp_path), Zapusk()
    r = S.run(t, _kont(tmp_path, chasti_zapusk=z)).proverit()
    assert r.status == 'proshla' and r.chisla['chastej'] == 2 and r.dollary == pytest.approx(0.03), r
    d = os.path.join(t.papka, 'chasti')
    assert sorted(os.listdir(d)) == ['chasti.json', 'faces.npy', 'mesh.glb', 'names.json']
    assert json.load(open(os.path.join(d, 'names.json'), encoding='utf-8')) == {'0': 'seat', '1': 'leg'}
    assert _otmetka(t)['po_chastyam'] is True
    start, stop = z.vyzovy
    assert '--apply' in start and '--stop-only' in stop and start[start.index('--model') + 1] == 'partllm' and '--cap' in start
    assert CV._chasti_tovara(t, _kont(tmp_path)) == {'mesh': os.path.join(d, 'mesh.glb'), 'faces': os.path.join(d, 'faces.npy'), 'names': os.path.join(d, 'names.json')}
    z2 = Zapusk()
    r2 = S.run(t, _kont(tmp_path, chasti_zapusk=z2)).proverit()
    assert r2.status == 'proshla' and r2.chisla.get('iz_kesha') and not z2.vyzovy and r2.dollary == 0.0, r2


def test_forma_izmenilas_chasti_schitayutsya_zanovo(tmp_path):
    t = _tovar(tmp_path)
    S.run(t, _kont(tmp_path, chasti_zapusk=Zapusk()))
    trimesh.creation.box((2, 1, 1)).export(t.fayly['glb_forma'])                     # форма другая — старые метки не годятся
    z = Zapusk()
    assert S.run(t, _kont(tmp_path, chasti_zapusk=z)).status == 'proshla' and z.vyzovy


def test_obraz_ne_zadan_salad_ne_zapuskaem_cvet_ne_po_chastyam(tmp_path, monkeypatch):
    _orig = S.pravila
    monkeypatch.setattr(S, 'pravila', lambda path=None: {**_orig(path), 'obraz': ''})              # в правилах digest уже записан (З6): «не задан» проверяем подменой
    t, z = _tovar(tmp_path), Zapusk()
    k = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'chasti_zapusk': z})
    r = S.run(t, k).proverit()
    assert r.status == 'ne_provereno' and r.prichina.startswith('цвет не по частям: образ PartLLM не задан') and not z.vyzovy and r.dollary == 0.0, r
    assert _otmetka(t)['po_chastyam'] is False
    assert CV._pometka_bez_chastej(t).startswith('цвет не по частям: образ')


def test_obraz_v_pravilah_digest_partllm():
    """З6: в rules/chasti.json — полный digest образа mesh-parts-trial (не тег): иначе Salad возьмёт «что-то другое»."""
    import re
    assert re.fullmatch(r'ghcr\.io/igortsk123/mesh-parts-trial@sha256:[0-9a-f]{64}', S.pravila()['obraz']), S.pravila()['obraz']


def test_shagi_k1_bez_chasti():
    """Приёмка 317 п.5 + директор 13.12: shagi.json (запуск к1 по умолчанию) БЕЗ chasti — иначе с образом PartLLM готовые товары к1 перекрасятся за деньги.
    chasti — только в shagi-k3.json и shagi-k4.json (cvet_k2 частей не читает — в k2 шаг не нужен); shagi-k1.json не заводим."""
    papka = os.path.dirname(os.path.abspath(S.__file__))
    cfg = {n: json.load(open(os.path.join(papka, f), encoding='utf-8')) for n, f in (('k1', 'shagi.json'), ('k2', 'shagi-k2.json'), ('k3', 'shagi-k3.json'), ('k4', 'shagi-k4.json'))}
    assert 'chasti' not in cfg['k1']['poryadok'] and 'chasti' not in cfg['k1']['shagi'] and 'chasti' not in cfg['k1']['obyazatelnye']
    assert 'chasti' not in cfg['k2']['poryadok']
    for k in ('k3', 'k4'):
        p = cfg[k]['poryadok']
        assert p.index('forma') < p.index('chasti') < p.index('cvet') and 'chasti' not in cfg[k]['obyazatelnye'], k
    a, b = cfg['k3']['shagi']['chasti'], cfg['k4']['shagi']['chasti']          # вход разный: у к4 перед частями стоят швы (З15)
    assert (a['modul'], a['mashina'], a['ocenka_dollary']) == (b['modul'], b['mashina'], b['ocenka_dollary'])
    assert not os.path.exists(os.path.join(papka, 'shagi-k1.json'))


def test_rol_tovara_idet_v_items_dlya_drajvera(tmp_path):
    """Драйвер частей без роли в строке входа товар не берёт («не 3D»): роль — из inputs.json вырезок (dop.vyrezki), как у gen к4."""
    t, z = _tovar(tmp_path), Zapusk()
    vyr = tmp_path / 'vyrezki'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({t.nomer: {'role': 'диван', 'name': 'x'}}), encoding='utf-8')
    assert S.run(t, _kont(tmp_path, chasti_zapusk=z, vyrezki=str(vyr))).status == 'proshla'
    items = json.load(open(next(c[c.index('--items') + 1] for c in z.vyzovy if '--items' in c), encoding='utf-8'))
    assert items[0]['role'] == 'диван' and items[0]['sid'] == t.nomer.replace(':', '_', 1)


@pytest.mark.parametrize('metki, chast', [(np.zeros(N_GRANEJ, np.int32), 'частей 1'), (np.array([0] * 2 + [1] * 2 + [-1] * 8, np.int32), 'грани с частью'), (np.zeros(5, np.int32), 'меток 5, граней в форме 12')])
def test_plohie_metki_ne_brak_tovara_a_cvet_ne_po_chastyam(tmp_path, metki, chast):
    t = _tovar(tmp_path)
    r = S.run(t, _kont(tmp_path, chasti_zapusk=Zapusk(metki=metki))).proverit()
    assert r.status == 'ne_provereno' and r.prichina.startswith('цвет не по частям:') and chast in r.prichina, r.prichina        # НЕ ne_proshla: иначе run.py остановит товар
    assert not os.path.exists(os.path.join(t.papka, 'chasti', 'faces.npy')) and _otmetka(t)['po_chastyam'] is False


def test_driver_ne_otdal_metok_gashenie_vse_ravno(tmp_path):
    t, z = _tovar(tmp_path), Zapusk(kladyom=False, rc=2, cost=0.0)
    r = S.run(t, _kont(tmp_path, chasti_zapusk=z)).proverit()
    assert r.status == 'ne_provereno' and 'по товару ответа нет' in r.prichina and '(rc=2)' in r.prichina
    assert '--stop-only' in z.vyzovy[-1]


@pytest.mark.parametrize('stroka, est', [
    ('14:48:06 готовой группы нет (trial-parts-partllm-z6r2: не готова) — новую НЕ создаю', 'ждёт ресурса: машину не дали: готовая группа занята'),
    ('Traceback: KeyError price', 'по товару ответа нет: Traceback: KeyError price'),
    ('14:48:06 готовой группы нет (группы trial-parts-partllm-k3 нет) — новую НЕ создаю', 'группа частей не создана: trial-parts-partllm-k3')])
def test_zapusk_ne_sostoyalsya_chestnaya_prichina_i_vyvod_u_tovara(tmp_path, stroka, est):
    """Банкетка к5 (14.12): PartLLM не запускался, а причина говорила «не отдал метки»; вывод драйвера не оставался у товара."""
    t = _tovar(tmp_path)

    def zapusk(cmd, log, env=None, cwd=None):
        with open(log, 'a', encoding='utf-8') as f:
            f.write('вывод гашения\n' if '--stop-only' in cmd else stroka + '\n')
        return 0 if '--stop-only' in cmd else 2
    r = S.run(t, _kont(tmp_path, chasti_zapusk=zapusk)).proverit()
    assert r.status == 'ne_provereno' and est in r.prichina and 'не отдал метки' not in r.prichina, r.prichina
    with open(os.path.join(t.papka, 'chasti', 'drajver.log'), encoding='utf-8') as f:
        assert f.read() == stroka + '\n'
    zz = {'chasti': {'status': r.status, 'prichina': r.prichina, 'chisla': r.chisla},
          'cvet': {'status': 'proshla', 'prichina': '', 'chisla': {'zamenyaet': ['chasti']}}}
    it = K.schitat_itog(zz, ['cvet'], 'a', 'a')
    assert it['status'] == 'ne_provereno' and est in it['prichina']


def test_driver_upal_gashenie_vse_ravno(tmp_path):
    t, vyzovy = _tovar(tmp_path), []

    def zapusk(cmd, log, env=None, cwd=None):
        vyzovy.append(cmd)
        if '--stop-only' in cmd:
            return 0
        raise RuntimeError('сеть')
    r = S.run(t, _kont(tmp_path, chasti_zapusk=zapusk)).proverit()
    assert r.status == 'ne_provereno' and 'драйвер упал: RuntimeError' in r.prichina and '--stop-only' in vyzovy[-1]


def test_model_iz_koda_chastej_net_ne_primenyaetsya(tmp_path):
    t = _tovar(tmp_path)
    json.dump({'role': 'картина', 'sm': [60, 80, 2.5]}, open(os.path.join(t.papka, KD.ZAPIS), 'w'))
    z = Zapusk()
    r = S.run(t, _kont(tmp_path, chasti_zapusk=z)).proverit()
    assert r.status == 'ne_primenyaetsya' and not z.vyzovy and S.bez_mashiny(t)


def test_shag_odnoj_pachkoj_i_noda_ne_dolshe_predela():
    """13.12: 26 товаров двумя пачками по 13 — образ 17,4 ГиБ качался дважды. Одна пачка на шаг, но не дольше, чем драйвер держит ноду, и не больше 60 мин."""
    R = S.pravila()
    assert len(S._porcii(list(range(26)), R['pachka_max'])) == 1
    with open(os.path.join(REPO, 'tools', 'scout', 'salad', 'parts', 'parts_trial.py'), encoding='utf-8') as f:
        predel_min = int(re.search(r"'--max-min', type=int, default=(\d+)", f.read())[1])
    assert R['pachka_max'] * R['sekund_na_model'] / 60 + 5 <= predel_min <= 60      # 5 мин — от running до первого задания, с запасом


def test_pachki_po_pachka_max_i_potolok_na_pachku(tmp_path, monkeypatch):
    R = {**S.pravila(), 'pachka_max': 2}
    monkeypatch.setattr(S, 'pravila', lambda path=None: R)
    ts = [_tovar(tmp_path, f'112923:12345{i}') for i in range(5)]
    z = Zapusk()
    rez = S.run_paket(ts, _kont(tmp_path, chasti_zapusk=z))
    assert all(r.status == 'proshla' for r in rez.values()) and len(rez) == 5
    starty = [c for c in z.vyzovy if '--apply' in c]
    assert len(starty) == 3 and sum(float(c[c.index('--cap') + 1]) for c in starty) <= 5.0 + 2e-3
    assert sorted(int(c[c.index('--max-meshes') + 1]) for c in starty) == [1, 2, 2]


def test_bez_potolka_drajveru_uhodit_bolshoe_chislo_i_bez_probnogo_predela(tmp_path):
    t, z = _tovar(tmp_path), Zapusk()
    k = _kont(tmp_path, chasti_zapusk=z)
    k.potolok, k.potracheno = K.BEZ_POTOLKA, 500.0
    assert S.run(t, k).status == 'proshla'
    start = next(c for c in z.vyzovy if '--apply' in c)
    assert float(start[start.index('--cap') + 1]) == K.BEZ_PREDELA_DRAJVERU and '--probe-cap' not in start


def test_potolok_denciej_ne_hvataet_cvet_ne_po_chastyam_bez_zapuska(tmp_path):
    t, z = _tovar(tmp_path), Zapusk()
    k = _kont(tmp_path, chasti_zapusk=z)
    k.potracheno = 4.99
    r = S.run(t, k)
    assert r.status == 'ne_provereno' and 'потолок денег' in r.prichina and not z.vyzovy


def test_obertka_heavy_slot_v_komande_i_ne_v_gashenii(tmp_path):
    z = Zapusk()
    S.run(_tovar(tmp_path), _kont(tmp_path, chasti_zapusk=z))
    start, stop = z.vyzovy
    assert start[:2] == ['bash', 'tools/ops/heavy-slot.sh'] and start[2].startswith('chasti-') and '--prio' in start and '--' in start
    assert 'heavy-slot.sh' not in ' '.join(stop)


def test_cvet_pishet_pometku_i_hesh_chastej_menyaet_vhod_tolko_kogda_oni_est(tmp_path):
    t = _tovar(tmp_path)
    k = _kont(tmp_path)
    cfg = {'modul': 'tools.scout.konveyer.shag_cvet', 'vhod': ['glb_forma'], 'versiya': '1'}
    sys.modules.pop('tools.scout.konveyer.shag_cvet', None)
    import tools.scout.konveyer.shag_cvet as CV2                                       # noqa: F401 — run.py ищет модуль шага в sys.modules
    bez = RUN.vhod_shaga('cvet', cfg, '1', t, None, k)
    assert CV2.dop_vhod(t, k) is None
    S.run(t, _kont(tmp_path, chasti_zapusk=Zapusk()))
    s_chastyami = RUN.vhod_shaga('cvet', cfg, '1', t, None, k)
    assert s_chastyami != bez and CV2.dop_vhod(t, k)
    cfg2 = {**cfg, 'modul': 'tools.scout.konveyer.net_takogo'}
    assert RUN.vhod_shaga('cvet', cfg2, '1', t, None, k) == RUN.vhod_shaga('cvet', cfg2, '1', t, None, k)


def test_shagi_json_chasti_pered_cvetom_i_ne_obyazatelnyj():
    cfg = json.load(open(os.path.join(HERE, '..', 'shagi-k4.json'), encoding='utf-8'))
    p = cfg['poryadok']
    assert p.index('forma') < p.index('chasti') < p.index('cvet')
    assert 'chasti' not in cfg['obyazatelnye'] and cfg['shagi']['chasti']['mashina'] is True and cfg['shagi']['chasti']['vhod'] == ['glb_shvy' if 'shvy' in p else 'glb_forma']


def test_komanda_gruppa_reuse_v_zapuske_i_gashenii():
    """Совет 320 ❓1: в правилах задана готовая группа — и запуск, и гашение идут с --reuse <имя> (иначе гасится не та); пустая — как раньше."""
    R = S.pravila()
    assert R.get('gruppa')
    start, stop = S.komanda(R, {}, 'items.json', 'out', 'sfx', 0.5, 1)
    assert start[start.index('--reuse') + 1] == R['gruppa'] and stop[stop.index('--reuse') + 1] == R['gruppa']
    start, stop = S.komanda(R, {'chasti_gruppa': ''}, 'items.json', 'out', 'sfx', 0.5, 1)
    assert '--reuse' not in start and '--reuse' not in stop
    start, stop = S.komanda(R, {'chasti_gruppa': 'trial-drugaya'}, 'items.json', 'out', 'sfx', 0.5, 1)
    assert start[start.index('--reuse') + 1] == 'trial-drugaya' and stop[stop.index('--reuse') + 1] == 'trial-drugaya'


def test_k4_svoya_gruppa_chasti_iz_shagi_k4(tmp_path):
    """Совет 321: shagi-k4.json несёт dop.chasti_gruppa — отдельную группу; run.py кладёт её в dop (--dop главнее), у к2 (без частей) её нет."""
    from tools.scout.konveyer import kontrakt as KK
    from tools.scout.konveyer import run as RUN
    cfg = {f: RUN.zagruzit_konfig(os.path.join(os.path.dirname(RUN.__file__), f)) for f in ('shagi.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json')}
    g4 = cfg['shagi-k4.json']['dop']['chasti_gruppa']
    assert g4 and g4 != S.pravila()['gruppa']
    assert 'chasti_gruppa' not in (cfg['shagi-k2.json'].get('dop') or {})
    assert g4 not in (cfg['shagi.json']['dop']['chasti_gruppa'], cfg['shagi-k3.json']['dop']['chasti_gruppa'])
    for iz_fajla, zhdem in (({}, g4), ({'chasti_gruppa': 'trial-svoya'}, 'trial-svoya')):
        kontekst = KK.Kontekst(papka_progona=str(tmp_path / zhdem), suho=True, dop=dict(iz_fajla))
        RUN.vypolnit([], kontekst, cfg['shagi-k4.json'], log=lambda s: None)
        assert kontekst.dop['chasti_gruppa'] == zhdem
    start, stop = S.komanda(S.pravila(), {'chasti_gruppa': g4}, 'i.json', 'out', 'sfx', 0.5, 1)
    assert start[start.index('--reuse') + 1] == g4 and stop[stop.index('--reuse') + 1] == g4


@pytest.mark.parametrize('fajl, forma_est, shvy_est, iz_shaga', [
    ('shagi-k3.json', True, False, 'glb_forma'),           # форма прошла проверки — части по ней
    ('shagi-k3.json', False, False, 'glb_syroy'),          # «на глаз»: forma файла не дала — идёт форма генератора
    ('shagi-k4.json', True, True, 'glb_shvy'),             # после швов кодом (З15)
    ('shagi-k4.json', True, False, 'glb_forma'),           # шаг швов файла не дал
    ('shagi-k4.json', False, False, 'glb_syroy'),
])
def test_chasti_poluchaet_formu_ot_predydushchih_shagov(tmp_path, fajl, forma_est, shvy_est, iz_shaga):
    nomer, fayly, pachka = '112923:777', {}, []

    def shag(klyuch, est=True, razmer=1):
        def f(t, k):
            if klyuch == 'rgba':
                put = t.novyj_put(klyuch)
                os.makedirs(os.path.dirname(put), exist_ok=True)
                open(put, 'wb').write(b'png')
            elif not est:
                return K.ne_provereno('глазом')
            else:
                put = t.novyj_put(klyuch)
                os.makedirs(os.path.dirname(put), exist_ok=True)
                trimesh.creation.box((razmer, 1, 1)).export(put)
                fayly[klyuch] = K.sha_fayla(put)
            return K.Rezultat('proshla', vyhod={klyuch: put})
        return f, '1'

    zapusk = Zapusk()

    def zapomnit(cmd, log, env=None, cwd=None):
        if '--apply' in cmd:
            pachka.extend(K.sha_fayla(it['path']) for it in json.load(open(cmd[cmd.index('--items') + 1], encoding='utf-8')))
        return zapusk(cmd, log, env, cwd)

    cfg = RUN.zagruzit_konfig(os.path.join(os.path.dirname(RUN.__file__), fajl))
    cfg['poryadok'] = cfg['obyazatelnye'] = [i for i in cfg['poryadok'] if i in ('put', 'gen', 'forma', 'shvy', 'chasti')]
    podmena = {'put': shag('rgba'), 'gen': shag('glb_syroy', razmer=2), 'forma': shag('glb_forma', forma_est, razmer=3), 'shvy': shag('glb_shvy', shvy_est, razmer=4)}
    kontekst = _kont(tmp_path, chasti_zapusk=zapomnit, zamok_tovarov=False)
    r = RUN.vypolnit([nomer], kontekst, cfg, podmena, log=lambda s: None)
    assert pachka == [fayly[iz_shaga]], (r['po_shagam'], sorted(fayly))
    assert r['po_shagam']['chasti'] == {'proshla': 1}


def test_chasti_bez_formy_govorit_chto_vhoda_net(tmp_path):
    """gen ничего не дал (не запускался, машина не поднялась) — «нет входа … glb_forma» значит именно это, а не разрыв связки."""
    cfg = RUN.zagruzit_konfig(os.path.join(os.path.dirname(RUN.__file__), 'shagi-k3.json'))
    cfg['poryadok'] = cfg['obyazatelnye'] = ['gen', 'chasti']
    cfg['shagi']['gen']['vhod'] = []
    zapusk = Zapusk()
    kontekst = _kont(tmp_path, chasti_zapusk=zapusk, zamok_tovarov=False)
    RUN.vypolnit(['112923:778'], kontekst, cfg, {'gen': (lambda t, k: K.ne_provereno('машина не поднялась'), '1')}, log=lambda s: None)
    with open(os.path.join(K.papka_tovara(kontekst.papka_progona, '112923:778'), 'pasport.json'), encoding='utf-8') as f:
        z = {x['imya']: x for x in json.load(f)['shagi']}['chasti']
    assert z['prichina'] == 'нет входа от предыдущих шагов: glb_forma' and not zapusk.vyzovy



def test_platnyj_drajver_ne_nasleduet_chuzhoj_slot(tmp_path, monkeypatch):
    """13.12: прогон под heavy-slot без --prio — вложенная обёртка своего билета не брала, и драйвер частей отказывал «приоритет None, нужен 2»."""
    vyzovy = []
    monkeypatch.setattr(S.subprocess, 'run', lambda cmd, **kw: vyzovy.append({k: v for k, v in kw['env'].items() if k != 'HEAVY_SLOT_OTKAZ'}) or types.SimpleNamespace(returncode=0))   # метка отказа слота — своя на запуск
    monkeypatch.setenv('HEAVY_SLOT_HELD', '123')
    env = {'HEAVY_SLOT_HELD': '123', 'X': '1'}
    S.zapusk_po_umolchaniyu(['slot', '--apply'], str(tmp_path / 'a.log'), env, str(tmp_path))
    S.zapusk_po_umolchaniyu(['drajver', '--stop-only'], str(tmp_path / 'a.log'), env, str(tmp_path))
    assert vyzovy == [{'X': '1'}, env] and env['HEAVY_SLOT_HELD'] == '123'


@pytest.mark.parametrize('stopped_by, est, net', [('stopped_outside', 'не дошёл: машины погашены', 'не отдал метки'), ('no_machine', 'ждёт ресурса: машину не дали', 'не отдал метки')])
def test_pachku_pogasili_snaruzhi_ne_doshyol(tmp_path, stopped_by, est, net):
    t = _tovar(tmp_path)

    def zapusk(cmd, log, env=None, cwd=None):
        if '--stop-only' in cmd:
            return 0
        json.dump({'stopped_by': stopped_by, 'cost_usd_est': 0, 'jobs': {}}, open(os.path.join(cmd[cmd.index('--out') + 1], 'summary-g.json'), 'w'))
        return 1
    r = S.run(t, _kont(tmp_path, chasti_zapusk=zapusk)).proverit()
    assert r.status == 'ne_provereno' and est in r.prichina and net not in r.prichina
    if stopped_by == 'no_machine':                                  # ожидание ресурса читается по началу причины, код выхода в паспорт не идёт
        assert r.prichina.startswith(est) and 'rc=' not in r.prichina, r.prichina
        metka = json.load(open(os.path.join(S._papka_chastej(t), 'chasti.json'), encoding='utf-8'))
        assert not metka['po_chastyam'] and metka['prichina'].startswith('цвет не по частям: ' + est)          # шаг цвета показывает ту же причину


def test_staryj_pasport_gotov_pri_obryve_chitaetsya_kak_ne_provereno(tmp_path):
    from tools.scout.konveyer import pasport as P
    z = {'chasti': {'imya': 'chasti', 'status': 'ne_provereno', 'prichina': 'PartLLM не отдал метки (rc=2)', 'chisla': {'dollary': 0.0}},
         'cvet': {'imya': 'cvet', 'status': 'proshla', 'prichina': '', 'vhod_sha': 'x', 'chisla': {'zamenyaet': ['chasti']}}}
    d = {'skhema': 1, 'nomer': '1:2', 'versiya_koda': 'x', 'vhod': {}, 'put': {}, 'gen': {}, 'shagi': list(z.values()), 'popytki': [],
         'dollary_vsego': 0, 'itog': {'status': 'gotovo', 'prichina': ''}}
    assert P.proverit_pasport(d)                                    # как записан — противоречие
    P.chestnyj_itog(d)
    assert not P.proverit_pasport(d) and d['itog']['status'] == 'ne_provereno' and 'не отдал метки' in d['itog']['prichina']


def test_u_konvejerov_s_chastyami_svoi_gruppy_salad():
    """Одна общая группа на всех: пачка к5 упиралась в чужую и выходила без частей (банкетка, 14.12). Каждый конвейер с частями держит свою (директор)."""
    obshchaya = S.pravila()['gruppa']
    gruppy = {}
    for n, fajl in (('k1', 'shagi.json'), ('k3', 'shagi-k3.json'), ('k4', 'shagi-k4.json'), ('k5', 'shagi-k5.json')):
        with open(os.path.join(os.path.dirname(HERE), fajl), encoding='utf-8') as f:
            gruppy[n] = json.load(f)['dop']['chasti_gruppa']
    assert gruppy == {n: f'trial-parts-partllm-{n}' for n in ('k1', 'k3', 'k4', 'k5')} and obshchaya not in gruppy.values()


class ZapuskNetSalad(Zapusk):
    """Salad машину не даёт (сводка no_machine), Clore (`clore_driver.py parts`) — делает."""
    def __call__(self, cmd, log, env=None, cwd=None):
        if any(str(c).endswith('clore_driver.py') for c in cmd) or '--stop-only' in cmd:
            return super().__call__(cmd, log, env, cwd)
        self.vyzovy.append(cmd)
        json.dump({'stopped_by': 'no_machine', 'cost_usd_est': 0, 'jobs': {}}, open(os.path.join(cmd[cmd.index('--out') + 1], 'summary-g.json'), 'w'))
        return 1


def test_chasti_v_zamene_tolko_s_lyogkim_obrazom():
    """Настоящий rules/clore.json: части в замене есть, и идут открытым базовым образом — закрытый 17 ГБ на Clore не встаёт (директор 14.12)."""
    scout = os.path.dirname(os.path.dirname(HERE))
    with open(os.path.join(scout, 'rules', 'clore.json'), encoding='utf-8') as f:
        d = json.load(f)
    assert 'chasti' in d['vzamen_shagi'] and 'chasti' in VZ.vzamen_shagi()
    assert d['chasti_baza']['obraz'].startswith('pytorch/pytorch:') and os.path.isfile(os.path.join(scout, d['chasti_baza']['skript']))


def test_shag_vne_spiska_zameny_zhdyot_salad(tmp_path, monkeypatch):
    monkeypatch.setattr(VZ, 'vzamen_shagi', lambda: ['gen', 'forma_t2'])
    t, z, stroki, log = _tovar(tmp_path), ZapuskNetSalad(), [], []
    kont = _kont(tmp_path, chasti_zapusk=z, koshelek_clore=5.0, stroka_direktoru=stroki.append)
    r = RUN._vyzvat_paket(S.run_paket, [types.SimpleNamespace(nomer=t.nomer, tovar=t)], kont, lambda *a: VZ.zamenit(*a, log=log.append, shag='chasti'))[t.nomer]
    assert r.status == 'ne_provereno' and not r.chisla.get('vzamen') and not stroki, r
    assert not any(str(c).endswith('clore_driver.py') for cmd in z.vyzovy for c in cmd), z.vyzovy
    assert 'для «chasti» выключена' in '\n'.join(log)


def test_salad_ne_dal_mashinu_chasti_uhodyat_na_clore(tmp_path):
    t, z, stroki = _tovar(tmp_path), ZapuskNetSalad(), []
    kont = _kont(tmp_path, chasti_zapusk=z, koshelek_clore=5.0, stroka_direktoru=stroki.append, ploshchadka='clore')   # `ploshchadka` к3/к4 — про покраску
    out = RUN._vyzvat_paket(S.run_paket, [types.SimpleNamespace(nomer=t.nomer, tovar=t)], kont, lambda *a: VZ.zamenit(*a, log=lambda x: None, shag='chasti'))
    r = out[t.nomer]
    zapuski = [c for c in z.vyzovy if '--stop-only' not in c]
    assert r.status == 'proshla' and r.chisla['vzamen'] and r.dollary_clore == r.dollary == 0.03 and not stroki, r
    assert len(zapuski) == 2 and 'parts' in zapuski[1] and '--reuse' not in zapuski[1] and '--running-min' not in zapuski[1], zapuski
    assert not any(str(c).endswith('clore_driver.py') for c in zapuski[0]) and zapuski[0][zapuski[0].index('--running-min') + 1] == '30', zapuski[0]
    papki = [c[c.index('--out') + 1] for c in zapuski]
    assert papki[0] != papki[1], papki                                    # оба захода в одну минуту: ответ Salad не читается как ответ Clore
    assert _otmetka(t)['po_chastyam']


def test_salad_ne_pogashen_clore_ne_zakazyvaem(tmp_path):
    """Команда гашения Salad не прошла — группа могла остаться жить: Clore не заказываем, иначе платим за обе (otvet-62 §4)."""
    class NeGasitsya(ZapuskNetSalad):
        def __call__(self, cmd, log, env=None, cwd=None):
            if '--stop-only' in cmd:
                self.vyzovy.append(cmd)
                return 1
            return super().__call__(cmd, log, env, cwd)
    t, z, stroki = _tovar(tmp_path), NeGasitsya(), []
    kont = _kont(tmp_path, chasti_zapusk=z, koshelek_clore=5.0, stroka_direktoru=stroki.append)
    r = RUN._vyzvat_paket(S.run_paket, [types.SimpleNamespace(nomer=t.nomer, tovar=t)], kont, lambda *a: VZ.zamenit(*a, log=lambda x: None, shag='chasti'))[t.nomer]
    assert not any(str(c).endswith('clore_driver.py') for cmd in z.vyzovy for c in cmd), z.vyzovy
    assert r.status == 'ne_provereno' and not r.chisla.get('vzamen') and 'гашение группы не подтверждено' in r.prichina, r
    assert r.chisla['ne_pogashena'] is True and len(stroki) == 1 and 'гашение группы не подтверждено' in stroki[0], (r.chisla, stroki)


def test_gashenie_ne_podtverzhdeno_stroka_direktoru_srazu(tmp_path):
    """Части посчитались, а группу погасить не вышло — она стоит денег: строка директору сразу, не дожидаясь отказов (otvet-64)."""
    class NeGasitsya(Zapusk):
        def __call__(self, cmd, log, env=None, cwd=None):
            rc = super().__call__(cmd, log, env, cwd)
            return 1 if '--stop-only' in cmd else rc
    stroki = []
    r = S.run(_tovar(tmp_path), _kont(tmp_path, chasti_zapusk=NeGasitsya(), stroka_direktoru=stroki.append)).proverit()
    assert r.status == 'proshla' and r.chisla['ne_pogashena'] is True, r
    assert len(stroki) == 1 and 'гашение группы не подтверждено' in stroki[0] and 'части' in stroki[0], stroki


def test_stroka_o_gashenii_molchit_tolko_pri_podmene_svoego_drajvera(tmp_path, monkeypatch):
    """clore_v_pasporta подменяет zapusk (формы из готовых файлов), а части идут на настоящей машине — строка о них обязана уйти."""
    from tools.scout.konveyer import pamyat as PM
    from tools.scout.konveyer import vzamen_clore as VZ
    ushlo = []
    monkeypatch.setattr(VZ, 'soobschit', lambda dop, stroka: ushlo.append(stroka) or '')
    kt = _kont(tmp_path, zapusk=print)
    kt.dop.pop('chasti_zapusk', None)
    PM.ne_pogashena(kt, 'части', 'chasti_zapusk')
    PM.ne_pogashena(kt, 'gen')
    assert len(ushlo) == 1 and 'части' in ushlo[0], ushlo


def test_ustanovka_na_clore_ne_proshla_chasti_zhdut_salad(tmp_path):
    """GitHub, HF или PyG не отдали пакеты — это не ответ PartLLM: товар ждёт Salad, директору строка «части ждут Salad» (otvet-62 §4)."""
    class NeStavitsya(ZapuskNetSalad):
        def __call__(self, cmd, log, env=None, cwd=None):
            if any(str(c).endswith('clore_driver.py') for c in cmd) and '--stop-only' not in cmd:
                self.vyzovy.append(cmd)
                json.dump({'stopped_by': 'ustanovka_ne_proshla', 'cost_usd_est': 0.11, 'jobs': {}}, open(os.path.join(cmd[cmd.index('--out') + 1], 'summary-c.json'), 'w'))
                return 1
            return super().__call__(cmd, log, env, cwd)
    t, stroki = _tovar(tmp_path), []
    kont = _kont(tmp_path, chasti_zapusk=NeStavitsya(), koshelek_clore=5.0, stroka_direktoru=stroki.append)
    r = RUN._vyzvat_paket(S.run_paket, [types.SimpleNamespace(nomer=t.nomer, tovar=t)], kont, lambda *a: VZ.zamenit(*a, log=lambda x: None, shag='chasti'))[t.nomer]
    assert r.chisla['zhdut_salad'] is True, r.chisla
    assert r.status == 'ne_provereno' and 'части ждут Salad' in r.prichina and r.prichina.count('ждёт ресурса') == 1 and r.dollary_clore == 0.11, r
    assert len(stroki) == 1 and 'части ждут Salad' in stroki[0] and 'товаров 1' in stroki[0], stroki


def test_clore_bez_podhodyashchej_mashiny_eto_ozhidanie_a_ne_brak(tmp_path):
    t = _tovar(tmp_path)

    def zapusk(cmd, log, env=None, cwd=None):
        if '--stop-only' in cmd:
            return 0
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, 'a', encoding='utf-8') as f:
            f.write('12:00:00 подходящей машины нет\n')
        return 1
    r = S.run(t, _kont(tmp_path, chasti_zapusk=zapusk, chasti_ploshchadka='clore')).proverit()
    assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: машину не дали: на Clore подходящей машины нет'), r.prichina
