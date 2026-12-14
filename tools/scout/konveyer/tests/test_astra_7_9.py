"""Замечания Astra 7 и 9 (14.12): рычаг переделки меняет именно ту операцию, чей результат чинит; форма к5 — файл, пропажу которого видно."""
import ast
import json
import os

import numpy as np
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import povtor as V
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_chasti as C
from tools.scout.konveyer import shag_gen_k3 as K3

trimesh = pytest.importorskip('trimesh')

SHAGI = os.path.join(os.path.dirname(__file__), '..')
WORKER = os.path.join(SHAGI, '..', 'salad', 'trellis', 'worker_trellis.py')
NOMER = '112923:4931844241000074255'
K_ = '112923_4931844241000074255'


def _shag(fayl, imya):
    with open(os.path.join(SHAGI, fayl), encoding='utf-8') as f:
        return json.load(f)['shagi'][imya]


def _tovar(tmp_path, **popytka):
    d = tmp_path / K_
    d.mkdir(exist_ok=True)
    glb = str(d / 'glb_forma.glb')
    trimesh.creation.box((1, 1, 1)).export(glb)
    t = K.Tovar(nomer=NOMER, papka=str(d), fayly={'glb_forma': glb})
    t.popytka = dict(popytka)
    return t


# ---------- 7: «пересчитать части» ----------

def _pasport_cveta(s_chastyami):
    from tools.scout.konveyer import pasport as P
    d = P.novyj(NOMER, 'test')
    d['shagi'] = [{'imya': 'cvet', 'status': 'ne_proshla', 'prichina': 'ΔE 9 по части «обивка»', 'chisla': {'n': 1}}]
    if s_chastyami:
        d['shagi'].insert(0, {'imya': 'chasti', 'status': 'proshla', 'prichina': '', 'chisla': {}})
    return d


@pytest.mark.parametrize('s_chastyami, shag', [(True, 'chasti'), (False, 'cvet')])
def test_pereschet_chastej_vozvrashchaet_na_shag_chastej_esli_on_est(tmp_path, s_chastyami, shag):
    r = V.reshit(_pasport_cveta(s_chastyami), K.Kontekst(papka_progona=str(tmp_path), potolok=5.0))
    assert r.rychag == 'pereschet_chastej' and r.shag_vozvrata == shag


@pytest.mark.parametrize('fayl', ['shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json'])
def test_povtor_chastej_menyaet_hesh_shaga_chastej_a_pervaya_popytka_net(tmp_path, fayl):
    cfg = _shag(fayl, 'chasti')
    assert R.popytka_shaga(cfg, _tovar(tmp_path)) == {} == R.popytka_shaga(cfg, _tovar(tmp_path, chasti_po_materialam=False))
    assert R.popytka_shaga(cfg, _tovar(tmp_path, chasti_po_materialam=True)) == {'chasti_po_materialam': True}


def test_povtor_chastej_zovyot_segmentaciyu_zanovo_a_potom_berjot_iz_kesha(tmp_path):
    zapuski = []

    def zapusk(cmd, log, env=None, cwd=None):
        if '--stop-only' in cmd:
            return 0
        zapuski.append(cmd)
        out = cmd[cmd.index('--out') + 1]
        with open(cmd[cmd.index('--items') + 1], encoding='utf-8') as f:
            for it in json.load(f):
                d = os.path.join(out, it['sid'])
                os.makedirs(d, exist_ok=True)
                np.save(os.path.join(d, 'faces.npy'), np.array([0] * 6 + [1] * 6, np.int32))
                with open(os.path.join(d, 'meta.json'), 'w') as m:
                    json.dump({'names': ['seat', 'leg'], 'rc': 0}, m)
        with open(os.path.join(out, 'summary.json'), 'w') as f:
            json.dump({'cost_usd_est': 0.01, 'group': 'g'}, f)
        return 0

    t = _tovar(tmp_path)
    kont = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'chasti_obraz': 'ghcr.io/x/parts@sha256:t', 'chasti_stop_pauza_s': 0, 'chasti_zapusk': zapusk})
    assert C.run(t, kont).status == 'proshla' and len(zapuski) == 1
    assert C.run(t, kont).chisla.get('iz_kesha') and len(zapuski) == 1
    t.popytka = {'chasti_po_materialam': True}
    assert C.run(t, kont).status == 'proshla' and len(zapuski) == 2      # переделка: сегментация заново
    assert C.run(t, kont).chisla.get('iz_kesha') and len(zapuski) == 2   # второй раз за неё не платим


# ---------- 7: зерно текстуры к3/к5 ----------

@pytest.mark.parametrize('fayl', ['shagi-k3.json', 'shagi-k5.json'])
def test_zerno_tekstury_menyaet_hesh_gen_a_pervaya_popytka_net(tmp_path, fayl):
    cfg = _shag(fayl, 'gen')
    assert R.popytka_shaga(cfg, _tovar(tmp_path, seed_tekstury_plus=0)) == {}
    assert R.popytka_shaga(cfg, _tovar(tmp_path, seed_tekstury_plus=1)) == {'seed_tekstury_plus': 1}


def _kraska_na_zerne(tmp_path, otvet):
    """Подставной драйвер покраски: GLB и сводка, где воркер называет `tex_seed` = otvet(seed задания). → (запуски, красить(plus))."""
    zapuski = []

    def zapusk(cmd, *a):
        if '--stop-only' in cmd:
            return 0
        out, formy = cmd[cmd.index('--out') + 1], cmd[cmd.index('--shape-dir') + 1]
        seed = cmd[cmd.index('--seed') + 1]
        zapuski.append((seed, out, sorted(os.listdir(formy))))
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, f'{K_}-1024-{seed}-0-tex.glb'), 'wb') as f:
            f.write(b'kraska' + seed.encode())
        with open(os.path.join(out, 'summary-t.json'), 'w', encoding='utf-8') as f:
            json.dump({'jobs': [{'sku': NOMER, 'status': 'done', 'metrics': otvet(int(seed))}], 'by_sku': {NOMER: {'status': 'done'}}}, f)
        return 0

    t = _tovar(tmp_path)
    rgba = os.path.join(t.papka, 'rgba.png')
    with open(rgba, 'wb') as f:
        f.write(b'png')
    kont = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'zapusk': zapusk, 'gen_stop_pauza_s': 0})

    def krasit(plus):
        x = {'tovar': t, 'nomer': NOMER, 'k': K_, 'var': '', 'seed': 42, 'seed_kraski': K3.SEED_KRASKI + plus, 'rgba': rgba,
             'row': {'role': 'стул'}, 'forma': t.fayly['glb_forma'], 'dollary': 0.0}
        K3._krasit(kont, [x], 5.0)
        return x

    return zapuski, krasit


def test_povtor_tekstury_menyaet_zerno_zadaniya_i_sohranyaet_formu(tmp_path):
    zapuski, vsyo = _kraska_na_zerne(tmp_path, lambda seed: {'tex_seed': K3.ZERNO_GRAFA + seed - 43})
    krasit = lambda plus: vsyo(plus)['pokr']

    pervaya = krasit(0)
    assert pervaya and krasit(0) and [z[0] for z in zapuski] == ['43']              # та же форма и зерно — краска из прошлого запуска
    vtoraya = krasit(1)
    assert [z[0] for z in zapuski] == ['43', '44'] and zapuski[0][1] != zapuski[1][1] and zapuski[0][2] == zapuski[1][2]
    with open(vtoraya, 'rb') as f:
        assert f.read() == b'kraska44'                                             # не прежний файл под новым именем


@pytest.mark.parametrize('otvet', [{}, {'tex_seed': K3.ZERNO_GRAFA}, {'tex_seed': None}])
def test_obraz_bez_sdviga_zerna_ne_prinimaetsya_i_vtoroj_raz_ne_oplachivaetsya(tmp_path, otvet):
    zapuski, krasit = _kraska_na_zerne(tmp_path, lambda seed: otvet)
    assert krasit(0)['pokr']                                                      # обычная покраска сверки не требует
    x = krasit(1)
    assert x['pokr'] is None and 'образ без сдвига зерна' in x['bez_sdviga'] and len(zapuski) == 2
    x = krasit(1)
    assert x['pokr'] is None and 'образ без сдвига зерна' in x['bez_sdviga'] and len(zapuski) == 2
    assert krasit(2)['bez_sdviga'] and len(zapuski) == 3                          # следующее зерно — новый запуск


def _vorker():
    with open(WORKER, encoding='utf-8') as f:
        uzly = [n for n in ast.parse(f.read()).body
                if (isinstance(n, ast.FunctionDef) and n.name in ('comfy_vbmv_graph', 'vbmv_zerno'))
                or (isinstance(n, ast.Assign) and any(getattr(t, 'id', '') == 'VBMV_SEED_ZADANIYA' for t in n.targets))]
    ns = {}
    exec(compile(ast.Module(body=uzly, type_ignores=[]), 'vbmv', 'exec'), ns)
    return ns


def test_vorker_sdvigaet_zerno_grafa_tolko_u_peredelki():
    w = _vorker()
    assert w['VBMV_SEED_ZADANIYA'] == K3.SEED_KRASKI
    zerno = lambda params: w['vbmv_zerno'](w['comfy_vbmv_graph']('x'), params)
    kak_v_fajle = w['comfy_vbmv_graph']('x')['27']['inputs']['seed']
    assert zerno({}) == zerno({'seed': 42}) == zerno({'seed': 43}) == kak_v_fajle
    assert zerno({'seed': 44}) == kak_v_fajle + 1


# ---------- 9: форма к5 — выход шага ----------

def _k5(tmp_path):
    from tools.scout.konveyer import shag_forma_k5 as F5
    vyrezki = tmp_path / 'vyrezki'
    vyrezki.mkdir()
    (vyrezki / 'inputs.json').write_text(json.dumps({NOMER: {'role': 'стул'}}), encoding='utf-8')
    zapuski = []

    def zapusk(cmd, log, env, cwd):
        if '--out' in cmd and '--stop-only' not in cmd:
            zapuski.append(cmd)
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, K_ + '-clean-official-x2.sdecim.glb'), 'wb') as f:
                f.write(b'forma')
        return 0

    t = _tovar(tmp_path)
    rgba = os.path.join(t.papka, 'rgba.png')
    with open(rgba, 'wb') as f:
        f.write(b'png')
    t.fayly = {'rgba': rgba}
    kont = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=1.0, dop={'vyrezki': str(vyrezki), 'ploshchadka': 'clore', 'clore_konvejer': 'k5', 'zapusk': zapusk})
    return F5, t, kont, zapuski


def _chitat(put):
    with open(put, 'rb') as f:
        return f.read()


def test_forma_k5_obyavlena_vyhodom_shaga(tmp_path):
    F5, t, kont, zapuski = _k5(tmp_path)
    assert F5.dop_vhod(t, kont) is None                                   # ещё не считалась — в хеш не входит
    r = F5.run_paket([t], kont)[NOMER]
    r.proverit()
    assert r.vyhod == {'forma_t2': F5.put_formy(t, kont)} and F5.dop_vhod(t, kont) is None


@pytest.mark.parametrize('beda', ['udalyon', 'isporchen'])
def test_propavshaya_forma_k5_vozvrashchaetsya_iz_originala_besplatno(tmp_path, beda):
    F5, t, kont, zapuski = _k5(tmp_path)
    F5.run_paket([t], kont)
    dst = F5.put_formy(t, kont)
    if beda == 'udalyon':
        os.remove(dst)
    else:
        with open(dst, 'wb') as f:
            f.write(b'obryvok')
    assert F5.dop_vhod(t, kont) is None and _chitat(dst) == b'forma' and len(zapuski) == 1


def test_formu_k5_ne_vernut_vhod_shaga_drugoj_i_ona_zakazyvaetsya_snova(tmp_path):
    F5, t, kont, zapuski = _k5(tmp_path)
    F5.run_paket([t], kont)
    dst = F5.put_formy(t, kont)
    with open(dst + '.vhod.json', encoding='utf-8') as f:
        os.remove(json.load(f)['iz'])
    os.remove(dst)
    assert F5.dop_vhod(t, kont) == {'forma_propala': True}
    assert F5.run_paket([t], kont)[NOMER].status == 'proshla' and len(zapuski) == 2 and _chitat(dst) == b'forma'
    assert F5.dop_vhod(t, kont) is None
