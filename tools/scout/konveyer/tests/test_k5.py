"""Конвейер 5 без машин: команда шага формы, адрес формы, покраска не зовётся без формы TRELLIS.2."""
import json
import os

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_forma_k5 as F5
from tools.scout.konveyer import shag_gen_k3 as K3
from tools.scout.konveyer import shag_gen_k5 as G5

NOMER = '112923:4931844241000074255'
K_ = '112923_4931844241000074255'


def _sreda(tmp_path, zapusk):
    vyrezki = tmp_path / 'vyrezki'
    vyrezki.mkdir()
    (vyrezki / 'inputs.json').write_text(json.dumps({NOMER: {'role': 'стул'}}), encoding='utf-8')
    papka = tmp_path / 'progon' / K_
    papka.mkdir(parents=True)
    rgba = papka / 'r.png'
    rgba.write_bytes(b'png')
    t = K.Tovar(nomer=NOMER, papka=str(papka), fayly={'rgba': str(rgba)})
    k = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=1.0, dop={'vyrezki': str(vyrezki), 'ploshchadka': 'clore', 'clore_konvejer': 'k5', 'zapusk': zapusk})
    return t, k


def test_konfig_k5_forma_pered_pokraskoj():
    c = R.zagruzit_konfig(os.path.join(os.path.dirname(R.__file__), 'shagi-k5.json'))
    assert c['poryadok'].index('forma_t2') == c['poryadok'].index('gen') - 1
    assert c['shagi']['gen']['modul'].endswith('shag_gen_k5')
    assert c['dop']['clore_konvejer'] == 'k5' and c['dop']['clore_mashin'] == 1 and c['dop']['clore_derzhat'] is True     # владелец: машину не отпускать
    from tools.scout.konveyer import shag_gen as G
    assert G.drajver_trellis(c['dop'])[-2:] == ['--derzhat', '1']


def test_forma_zovet_shablon_trellis2_bez_pokraski(tmp_path):
    komandy = []

    def zapusk(cmd, log, env, cwd):
        komandy.append(cmd)
        if '--out' in cmd and '--stop-only' not in cmd:
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, K_ + '-clean-official-x2.sdecim.glb'), 'wb') as f:
                f.write(b'forma')
            with open(os.path.join(out, K_ + '-clean-official-x2.sraw.glb'), 'wb') as f:
                f.write(b'syraya')
        return 0

    t, k = _sreda(tmp_path, zapusk)
    r = F5.run_paket([t], k)[NOMER]
    assert r.status == 'proshla', r.prichina
    cmd = komandy[0]
    assert cmd[cmd.index('--tex-align') + 1] == 'official+x2'
    assert 'PIXTEX_SHAPE_FROM=comfy' in cmd and 'PIXTEX_SHAPE_FROM=comfy-vbmv' not in cmd
    assert 'PIXTEX_FORMA_TOLKO_ITOG=1' in cmd              # с машины — только итоговая сетка, не сырые по 200–680 МБ
    assert F5.vneshnij_vhod(t, k)['env'] == list(F5.ENV_FORMA) and 'PIXTEX_FORMA_TOLKO_ITOG=1' not in F5.ENV_FORMA   # готовые формы не пересчитываются
    assert os.path.isfile(os.path.join(cmd[cmd.index('--shape-dir') + 1], K_ + '-1024-42-0.clean.glb'))
    with open(F5.put_formy(t, k), 'rb') as f:
        assert f.read() == b'forma'                       # после DecimateMesh, не сырая
    n = len(komandy)
    assert F5.run_paket([t], k)[NOMER].status == 'proshla' and len(komandy) == n      # второй раз не платим


def test_disk_polon_ne_brak_k5(tmp_path, disk_polon):
    """TG 2671: heavy-slot не запустил драйвер формы к5 — «ждёт ресурса», не брак и не «TRELLIS.2 не вернул сетку»."""
    from tools.scout.konveyer import shag_gen as G
    t, k = _sreda(tmp_path, G.zapusk_po_umolchaniyu)
    k.dop['gen_python'] = '/bin/true'
    r = R._vyzvat_paket(F5.run_paket, [type('S', (), {'nomer': NOMER, 'tovar': t})()], k)[NOMER]
    assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: ') and 'диск' in r.prichina, r


def test_forma_bez_setki_ne_provereno(tmp_path):
    t, k = _sreda(tmp_path, lambda cmd, log, env, cwd: 0)
    r = F5.run_paket([t], k)[NOMER]
    assert r.status == 'ne_provereno' and 'не вернул сетку' in r.prichina


def test_salad_ne_dal_mashinu_forma_k5_uhodit_na_clore(tmp_path):
    from tools.scout.konveyer import vzamen_clore as VZ
    komandy, stroki = [], []

    def zapusk(cmd, log, env, cwd):
        if '--stop-only' in cmd:
            return 0
        komandy.append(cmd)
        out = cmd[cmd.index('--out') + 1]
        os.makedirs(out, exist_ok=True)
        if not any(str(c).endswith('clore_driver.py') for c in cmd):
            with open(os.path.join(out, 'summary-g.json'), 'w', encoding='utf-8') as f:
                json.dump({'stopped_by': 'no_machine', 'cost_usd_est': 0, 'jobs': []}, f)
            return 1
        with open(os.path.join(out, K_ + '-clean-official-x2.sdecim.glb'), 'wb') as f:
            f.write(b'forma')
        return 0

    t, k = _sreda(tmp_path, zapusk)
    k.dop.update({'ploshchadka': 'salad', 'koshelek_clore': 5.0, 'vzamen_clore': True, 'stroka_direktoru': stroki.append})
    st = [type('S', (), {'nomer': NOMER, 'tovar': t})()]
    r = R._vyzvat_paket(F5.run_paket, st, k, lambda *a: VZ.zamenit(*a, log=lambda x: None, shag='forma_t2'))[NOMER]
    assert r.status == 'proshla' and r.chisla['vzamen'] and len(komandy) == 2 and not stroki, (r, komandy)


def test_bez_formy_pokraska_k3_ne_zovetsya(tmp_path, monkeypatch):
    t, k = _sreda(tmp_path, lambda *a: 0)
    monkeypatch.setattr(K3, 'run_paket', lambda *a: (_ for _ in ()).throw(AssertionError('к3 заказал бы Hunyuan')))
    r = G5.run_paket([t], k)[NOMER]
    assert r.status == 'ne_provereno' and 'TRELLIS.2' in r.prichina


def test_forma_podlozhena_k3_i_brak_priemki(tmp_path, monkeypatch):
    t, k = _sreda(tmp_path, lambda *a: 0)
    forma = F5.put_formy(t, k)
    os.makedirs(os.path.dirname(forma), exist_ok=True)
    with open(forma, 'wb') as f:
        f.write(b'forma')
    vidno = {}

    def k3(tovary, kontekst):
        vidno['forma'] = K3._gotovaya_forma_hy(kontekst, K_, '')
        return {x.nomer: K.Rezultat(status='proshla', pasport={'gen': {'vetka': 'pokraska'}}) for x in tovary}

    monkeypatch.setattr(K3, 'run_paket', k3)
    r = G5.run_paket([t], k)[NOMER]
    with open(vidno['forma'], 'rb') as f:
        assert f.read() == b'forma'
    assert r.pasport['gen']['vetka'].startswith('форма TRELLIS.2') and 'forma_godna' not in r.chisla
    k.dop['k5_godna_pochemu'] = {NOMER: 'решил директор'}
    assert G5.run_paket([t], k)[NOMER].chisla['forma_godna'] == 'решил директор'
    k.dop['k5_forma_brak'] = {NOMER: K.sha_fayla(forma)[:12]}
    assert G5.vneshnij_vhod(t, k)['forma_brak'] is True
    assert G5.run_paket([t], k)[NOMER].status == 'ne_proshla'
