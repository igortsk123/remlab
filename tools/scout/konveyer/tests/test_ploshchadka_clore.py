"""Площадка конвейера «salad | clore» (T-20261213-clore-driver, владелец TG 5941/5949). Ни сети, ни заказов, ни денег.
Главное: команда, которую собирает шаг конвейера (к4 — форма и краска, к3 — краска), идёт через настоящий `clore_driver.trial` → `trellis_trial.main` → `run()`
на подмене площадки, ssh и воркера: один заказ на пачку, модели на месте, заказ снят, гашение шага подтверждено.
    python3 -m pytest tools/scout/konveyer/tests/test_ploshchadka_clore.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
SCOUT = os.path.join(ROOT, 'tools', 'scout')
sys.path.insert(0, ROOT)
for _p in (SCOUT, os.path.join(SCOUT, 'clore'), os.path.join(SCOUT, 'salad'), os.path.join(SCOUT, 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.append(_p)
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_ploshchadka_clore')

import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402
import kit_driver as KD  # noqa: E402
import podmena as PD  # noqa: E402
import trellis_trial as TT  # noqa: E402

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import shag_gen_k3 as G3  # noqa: E402
from tools.scout.konveyer import shag_gen_k4 as G4  # noqa: E402

IMG = 'ghcr.io/x/mesh@sha256:' + 'a' * 64
NOMERA = [f'112923:50000000000000000{i:02d}' for i in range(8)]


@pytest.fixture
def ploshchadka(monkeypatch, tmp_path):
    """Подмена площадки и запуск шага через настоящий драйвер Clore. Реестр образов, ключи и сеть не трогаются."""
    mg = PD.BaseMG()
    monkeypatch.setitem(sys.modules, 'migrate_groups', mg)
    monkeypatch.setitem(sys.modules, 'bench_run', types.ModuleType('bench_run'))
    monkeypatch.setattr(KD, 'check_image', lambda image, auth=None, **kw: (True, '', 22.0))
    monkeypatch.setattr(D, 'metka_obraza', lambda *a, **kw: '')      # реестр не трогаем: обычный образ (метки k6-clore нет); не прочитали метку — драйвер не запускает (код 2)
    for imya in ('SALAD_API_KEY', 'HF_TOKEN'):
        monkeypatch.setenv(imya, 'do-testa')
    monkeypatch.delenv('SALAD_ALERT_FILE', raising=False)
    k = PD.Chasy()
    c = PD.FakeClore(k)
    ssh = PD.FakeSSHMulti(c)
    PD.FakeGW.stoit, PD.FakeGW.bases = False, []
    papka = str(tmp_path / 'clore')
    os.makedirs(papka, exist_ok=True)
    with open(os.path.join(papka, 'belyj-spisok.txt'), 'w', encoding='utf-8') as f:     # Clore — только белый список (владелец TG 6732): серверы подмены 7–10 — «белые»
        f.write(''.join(f'{s["id"]}\t27.12\tподмена\n' for s in c.servers))
    komandy, kody = [], []

    def zapusk(cmd, log, env, cwd):
        komandy.append(list(cmd))
        os.makedirs(os.path.dirname(log), exist_ok=True)
        assert cmd[2:4] == [G.CLORE_DRAJVER, 'trial'], cmd[:4]
        kody.append(D.trial(cmd[4:], klient=lambda: c, hf_head=lambda p, t: 200,
                            mashina_kw=dict(ssh_factory=ssh, papka=papka, storozh_start=lambda p: None, gateway_cls=PD.FakeGW, clock=k, sleep=k.sleep,
                                            pub='ssh-ed25519 AAAA test', say_fn=lambda *x: None, puls=False)))
        return kody[-1]

    return types.SimpleNamespace(c=c, ssh=ssh, k=k, papka=papka, zapusk=zapusk, komandy=komandy, kody=kody)


def vhod(tmp_path, nomera):
    """Вырезки с меткой происхождения, как их проверяет драйвер."""
    papka = tmp_path / 'vyrezki'
    papka.mkdir()
    rows = {}
    for nomer in nomera:
        png = TT.CORIGIN.placeholder_png(TT.CORIGIN.example())
        p = papka / (nomer.replace(':', '_') + '.rgba.png')
        p.write_bytes(png)
        rows[nomer] = {'role': 'диван', 'name': 'тест', 'input_png_sha256': K.sha_fayla(str(p)), 'origin': TT.CORIGIN.example()}
    (papka / 'inputs.json').write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
    return str(papka), rows


def kontekst(tmp_path, **dop):
    progon = tmp_path / 'progon'
    progon.mkdir(exist_ok=True)
    return K.Kontekst(papka_progona=str(progon), versiya_koda='t', dop=dop, potolok=15.0)


def tovary(kt, vyr, nomera):
    out = []
    for n in nomera:
        t = K.Tovar(n, K.papka_tovara(kt.papka_progona, n))
        os.makedirs(t.papka, exist_ok=True)
        dst = t.novyj_put('rgba')
        shutil.copyfile(os.path.join(vyr, n.replace(':', '_') + '.rgba.png'), dst)
        t.fayly['rgba'] = dst
        out.append(t)
    return out


def zakazano(c):
    """Сколько заказов на пачку: `parallel_zakaz` из rules/clore.json (владелец TG 6782), но не больше свободных серверов подмены."""
    return min(D.nastrojki()['parallel_zakaz'], len(c.servers))


def odna_rabotaet_ostalnye_snyaty(p):
    """Суть «по N»: заказано N, воркер запущен на одной машине, все заказы сняты, чужой заказ на месте."""
    n = zakazano(p.c)
    zapuski = [x for x in p.ssh.cmds if 'nohup' in x]
    return (len(p.c.bodies) == n and sorted(p.c.cancels) == [501 + i for i in range(n)] and [o['id'] for o in p.c.orders] == [1]
            and len(zapuski) == len(p.kody) // 2)


def bez_sekretov(c):
    telo = json.dumps(c.bodies)
    return all(x not in telo for x in ('hf_test', 'SEKRET-SALAD', 'PAROL-GHCR', 'TRIAL_WORKER'))


def test_k4_shag_cherez_clore(ploshchadka, tmp_path):
    vyr, _ = vhod(tmp_path, NOMERA[:2])
    kt = kontekst(tmp_path, ploshchadka='clore', vyrezki=vyr, gen_image=IMG, zapusk=ploshchadka.zapusk, gen_stop_pauza_s=0)      # групп Salad нет — и не нужно
    res = G4.run_paket(tovary(kt, vyr, NOMERA[:2]), kt)
    assert [res[n].status for n in NOMERA[:2]] == ['proshla', 'proshla'], [res[n].prichina for n in NOMERA[:2]]
    assert ploshchadka.kody == [0, 0]                                       # замер и гашение
    start, stop = ploshchadka.komandy
    assert '--reuse' not in start and '--reuse' not in stop and '--stop-only' in stop
    assert odna_rabotaet_ostalnye_snyaty(ploshchadka), (ploshchadka.c.cancels, len(ploshchadka.c.bodies))
    assert {b['image'] for b in ploshchadka.c.bodies} == {IMG} and bez_sekretov(ploshchadka.c)
    gen = res[NOMERA[0]].pasport['gen']
    assert gen['pogashena'] and gen['paket'] == 2 and res[NOMERA[0]].dollary > 0
    assert res[NOMERA[0]].dollary_clore == res[NOMERA[0]].dollary, 'деньги Clore помечены: в потолок Salad не идут'
    env_sh = ploshchadka.ssh.files['/opt/w/env.sh'].decode()
    assert 'export MODEL=wangp' in env_sh and 'TRIAL_WANGP_BOOT_Z' in env_sh
    start_sh = ploshchadka.ssh.files['/opt/w/start.sh'].decode()
    assert '/proc/1/environ' in start_sh and '--system-site-packages' in start_sh and 'boot_wangp.py boot' in start_sh
    assert subprocess.run(['bash', '-n'], input=start_sh, text=True).returncode == 0


def test_k3_kraska_cherez_clore_odnoj_mashinoj(ploshchadka, tmp_path):
    vyr, rows = vhod(tmp_path, NOMERA)
    kt = kontekst(tmp_path, ploshchadka='clore', zapusk=ploshchadka.zapusk, obhod={n: 'одно фото' for n in NOMERA})   # обход принимает шаг put
    spisok = []
    for t in tovary(kt, vyr, NOMERA):
        k = t.nomer.replace(':', '_', 1)
        forma = os.path.join(t.papka, k + '.forma.glb')
        G.cube_glb(forma)
        spisok.append({'tovar': t, 'nomer': t.nomer, 'k': k, 'rgba': t.fayl('rgba'), 'row': rows[t.nomer], 'forma': forma, 'dollary': 0.0})
    G3._krasit(kt, spisok, 15.0)
    assert all(x['pokr'] for x in spisok), ploshchadka.kody
    assert ploshchadka.kody == [0, 0]     # 8 товаров: на Salad — две машины, на Clore — одна рабочая (заказов по parallel_zakaz, остальные снимаются)
    assert all(G.CLORE_DRAJVER in c for c in ploshchadka.komandy), ploshchadka.komandy      # покраска к3 не уходит с Clore на Salad
    assert odna_rabotaet_ostalnye_snyaty(ploshchadka) and bez_sekretov(ploshchadka.c)
    assert 'export PIXTEX_SHAPE_FROM=comfy-vbmv' in ploshchadka.ssh.files['/opt/w/env.sh'].decode()
    assert sum(x['dollary'] for x in spisok) > 0


def test_salad_po_umolchaniyu():
    start, stop = G4.komanda({}, 'stage', ['1:2'], 'out', 's1', 1.0, 42, 'trial-a')
    assert start[2] == G.TRELLIS and stop[2] == G.TRELLIS and start[start.index('--reuse') + 1] == 'trial-a' and stop[-2:] == ['--reuse', 'trial-a']
    assert G.drajver_trellis({}) == [G.TRELLIS] and G.drajver_trellis({'ploshchadka': 'salad'}) == [G.TRELLIS]


def test_klyuch_v_nastrojkah_konvejerov():
    def dop(imya):
        with open(os.path.join(SCOUT, 'konveyer', imya), encoding='utf-8') as f:
            return json.load(f).get('dop') or {}
    assert [dop(x).get('ploshchadka') for x in ('shagi.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json')] == [None, None, 'clore', 'clore']


def test_k1_na_clore_bez_klyuchej_salad():
    dop = {'ploshchadka': 'clore', 'gen_reuse': 'trial-a', 'gen_tier': 'high', 'gen_node_wait_min': 30, 'gen_create_wait_min': 40, 'clore_cena_max_h': 0.5}
    start, stop = G.komanda('odno', dop, 'stage', ['1:2'], 'out', 's1', 1.0, 'fit')
    assert start[2:6] == [G.CLORE_DRAJVER, 'trial', '--cena-max-h', '0.5'] and stop[2:6] == start[2:6]
    assert not {'--reuse', '--tier', '--node-wait-min', '--create-wait-min'} & set(start)
    assert '--max-min' not in start                                            # на Clore предела времени прогона нет (TG 5910)
    with pytest.raises(ValueError, match='только low'):               # на Salad тот же тариф — отказ
        G.komanda('odno', {'gen_reuse': 'trial-a', 'gen_tier': 'high'}, 'stage', ['1:2'], 'out', 's1', 1.0, 'fit')
    start, _ = G.komanda('odno', {'gen_reuse': 'trial-a', 'gen_tier': 'low'}, 'stage', ['1:2'], 'out', 's1', 1.0, 'fit')
    assert '--reuse' in start and '--tier' not in start and start[start.index('--max-min') + 1] == '100'


def test_opechatka_v_ploshchadke_ne_zapuskaet_nichego(tmp_path):
    vyr, _ = vhod(tmp_path, NOMERA[:1])
    zapuski = []
    kt = kontekst(tmp_path, ploshchadka='Clore', vyrezki=vyr, gen_image=IMG, gen_gruppy=['trial-a'], zapusk=lambda *a: zapuski.append(a))
    t = tovary(kt, vyr, NOMERA[:1])
    for modul in (G, G3, G4):
        r = modul.run_paket(t, kt)[NOMERA[0]]
        assert r.status == 'ne_provereno' and 'площадка' in r.prichina, (modul.__name__, r.prichina)
    assert not zapuski


def test_clore_derzhat_iz_nastroek():
    baza = {'ploshchadka': 'clore', 'clore_konvejer': 'k5'}
    assert G.drajver_trellis(dict(baza, clore_derzhat=True))[-2:] == ['--derzhat', '1'] and G.drajver_trellis(dict(baza, clore_derzhat='true'))[-2:] == ['--derzhat', '1']
    assert '--derzhat' not in G.drajver_trellis(baza) and '--derzhat' not in G.drajver_trellis(dict(baza, clore_derzhat='false'))
    with pytest.raises(ValueError):
        G.drajver_trellis(dict(baza, clore_derzhat='да'))


def test_potolok_zakaza_clore():
    assert G.potolok_clore(0.07, 15.0) == 0.5 and G.potolok_clore(3.0, 15.0) == 3.0 and G.potolok_clore(0.07, 0.2) == 0.2
    assert G.potolok_clore(0.0, 0.0) == 0.0 and G.potolok_clore(0.0, 0.0, platno=True) == 0.5, 'платный прогон на Clore под общим потолком не стоит'


def test_k3_potolok_ischerpan_kraska_na_clore_idet_a_forma_na_salad_net(ploshchadka, tmp_path):
    vyr, rows = vhod(tmp_path, NOMERA)
    kt = kontekst(tmp_path, ploshchadka='clore', zapusk=ploshchadka.zapusk, obhod={n: 'одно фото' for n in NOMERA})
    kt.potolok, kt.clore_platno = 0.0, True                              # общий счёт срезал потолок в ноль
    spisok = []
    for t in tovary(kt, vyr, NOMERA):
        k = t.nomer.replace(':', '_', 1)
        forma = os.path.join(t.papka, k + '.forma.glb')
        G.cube_glb(forma)
        spisok.append({'tovar': t, 'nomer': t.nomer, 'k': k, 'var': '', 'seed': 42, 'rgba': t.fayl('rgba'), 'row': rows[t.nomer], 'forma': forma, 'dollary': 0.0})
    bez_formy = [dict(x, forma=None) for x in spisok]
    assert G3._formy_hy(kt, bez_formy, kt.ostatok()) == 0 and not ploshchadka.kody and not ploshchadka.c.bodies, 'форма на Salad не заказана'
    otkaz = G3._odna_poza(kt, bez_formy[0])
    assert otkaz.status == 'ne_provereno' and 'потолок денег' in otkaz.prichina
    G3._krasit(kt, spisok, kt.ostatok())
    assert all(x['pokr'] for x in spisok) and odna_rabotaet_ostalnye_snyaty(ploshchadka), ploshchadka.kody


def test_stop_only_snimaet_tolko_svoj_progon(tmp_path):
    k = PD.Chasy()
    c = PD.FakeClore(k)
    papka = str(tmp_path)
    for sid, suf in ((7, 's1'), (8, 's2')):
        c.create_order({'renting_server': sid})
        D.zapisat_json(os.path.join(papka, f'zakaz-trial-wangp-{suf}-{int(k())}.json'), {'order_id': None, 'server': sid, 't0': k()})
    assert D.snyat_po_imeni('trial-wangp-s1', papka, lambda: c) == 0
    assert c.cancels == [501] and [o['si'] for o in c.orders] == [999, 8]
    assert D.snyat_po_imeni('trial-wangp-s1', papka, lambda: pytest.fail('снимать нечего — клиент не нужен')) == 0

    def ne(oid, prichina=None):
        raise CA.CloreError('cancel_order: HTTP 200 code 3 server_busy')
    c.cancel_order = ne
    assert D.snyat_po_imeni('trial-wangp-s2', papka, lambda: c) == 1


def nastrojki(imya):
    with open(os.path.join(SCOUT, 'konveyer', imya), encoding='utf-8') as f:
        return dict(json.load(f)['dop'])


def test_k3_i_k4_idut_odnovremenno_u_kazhdogo_svoj_schet_mashin(tmp_path):
    """Ворота Clore — на конвейер, а не на образ (у покраски к3 и у к4 он один): к3 — до 3 машин, к4 — 1, друг другу не мешают (владелец TG 5995)."""
    k = PD.Chasy()
    c = PD.FakeClore(k)
    k3, k4 = nastrojki('shagi-k3.json'), nastrojki('shagi-k4.json')
    assert G.drajver_trellis(k3)[1:] == ['trial', '--konvejer', 'k3', '--mashin', '3']
    assert G.drajver_trellis(k4)[1:] == ['trial', '--konvejer', 'k4', '--mashin', '1']

    def vzyat(dop, sid, imya):
        """Как `CloreMashina.sozdat`: ворота под замком, состояние, заказ."""
        osnova = dop['clore_konvejer']
        try:
            with D.zamok(str(tmp_path)):
                D.proverit_vorota(str(tmp_path), osnova, c.my_orders(), k(), G.clore_mashin(dop))
                D.zapisat_json(str(tmp_path / f'zakaz-{imya}.json'), {'osnova': osnova, 'order_id': None, 'server': sid, 't0': k()})
        except D.CloreOtkaz as e:
            return str(e)
        c.create_order({'renting_server': sid})
        D.zapisat_json(str(tmp_path / f'zakaz-{imya}.json'), {'osnova': osnova, 'order_id': c.orders[-1]['id'], 'server': sid, 't0': k()})   # номер из my_orders
        return ''

    assert vzyat(k4, 7, 'k4-a') == ''
    assert [vzyat(k3, 8, 'k3-a'), vzyat(k3, 9, 'k3-b'), vzyat(k3, 10, 'k3-c')] == ['', '', '']          # к4 занят — к3 всё равно берёт три
    assert 'заняты: 3 из 3' in vzyat(k3, 11, 'k3-d') and 'заняты: 1 из 1' in vzyat(k4, 12, 'k4-b')
    assert len(c.bodies) == 4
    c.cancel_order(502)                                                      # одна машина к3 снята без работы — замена разрешена, хотя заказов уже три
    assert vzyat(k3, 11, 'k3-d') == ''


def test_konvejer_dohodit_do_vorot_mashiny(ploshchadka, tmp_path):
    vyr, _ = vhod(tmp_path, NOMERA[:2])
    kt = kontekst(tmp_path, **nastrojki('shagi-k4.json'), vyrezki=vyr, gen_image=IMG, zapusk=ploshchadka.zapusk, gen_stop_pauza_s=0)
    res = G4.run_paket(tovary(kt, vyr, NOMERA[:2]), kt)
    assert [res[n].status for n in NOMERA[:2]] == ['proshla', 'proshla'], [res[n].prichina for n in NOMERA[:2]]
    sostoyaniya = [D.chitat_json(os.path.join(ploshchadka.papka, x), {}) for x in os.listdir(ploshchadka.papka) if x.startswith('zakaz-') and x.endswith('.json')]
    assert [x.get('osnova') for x in sostoyaniya if not x.get('sosed')] == ['k4']          # рабочий заказ один; соседние заказы «по N» — с меткой sosed


def test_k3_delit_krasku_ne_bolshe_chem_na_tri_mashiny(tmp_path):
    vyr, _ = vhod(tmp_path, NOMERA)
    komandy = []
    for nomerov, mashin in ((8, 2), (16, 3), (3, 1)):
        komandy.clear()
        kt = kontekst(tmp_path, **nastrojki('shagi-k3.json'), zapusk=lambda cmd, *a: komandy.append(list(cmd)), gen_stop_pauza_s=0)
        spisok = [{'nomer': f'1:{i}', 'k': f'1_{i}', 'rgba': os.path.join(vyr, NOMERA[0].replace(':', '_') + '.rgba.png'), 'row': {}, 'dollary': 0.0,
                   'forma': os.path.join(vyr, 'inputs.json'), 'tovar': types.SimpleNamespace(papka=str(tmp_path / f't{nomerov}-{i}'))} for i in range(nomerov)]
        G3._krasit(kt, spisok, 15.0)
        zamery = [x for x in komandy if '--stop-only' not in x]
        assert len(zamery) == mashin, (nomerov, len(zamery))
        assert all(x[x.index('--konvejer') + 1] == 'k3' and x[x.index('--mashin') + 1] == '3' for x in komandy)
        komandy.clear()
        for x in spisok:
            x['tovar'].papka += '-malo'
        G3._krasit(kt, spisok, 0.6)                                          # остатка мало: потолки одновременных заказов в сумме не больше его
        assert sum(float(x[x.index('--cap') + 1]) for x in komandy if '--stop-only' not in x) <= 0.6 + 0.01 * mashin
        assert len({x[x.index('--suffix') + 1] for x in zamery}) == mashin


def test_neskolko_foto_na_clore_vidno_kak_ne_podklyucheno():
    from tools.scout.konveyer import dorogi as DG
    pr = 'не подключено: путь «несколько фото» на Clore (драйвер mv — только Salad), нужна ploshchadka=salad'
    with open(os.path.join(SCOUT, 'konveyer', 'shag_gen.py'), encoding='utf-8') as f:
        assert pr in f.read()
    d = DG.dorogi([{'put': {'put': 'mv'}, 'shagi': [{'imya': 'put', 'status': 'proshla'}, {'imya': 'gen', 'status': 'ne_provereno', 'prichina': pr}]},
                   {'put': {'put': 'odno'}, 'shagi': [{'imya': 'put', 'status': 'proshla'}, {'imya': 'gen', 'status': 'proshla'}]}])
    assert [(x['doroga'], x['shag'], x['prichina'][:14]) for x in DG.oborvannye(d)] == [('несколько фото', 'gen', 'не подключено:')]

