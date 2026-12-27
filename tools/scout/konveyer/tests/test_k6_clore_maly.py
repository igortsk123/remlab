"""Малый образ к6 для Clore без весов + скачивание весов при старте (Z99, 22.12; ответ советника 310): узкие тесты без сети и без денег.
Охват условий советника: п. 1–3 (только Clore, скрипт не в образе, метка и отказ Salad), п. 4 (sha256), п. 5 (предел 15 мин → карантин), п. 6 (проверки), п. 7 (одинаковость), п. 9 (диск)."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from types import SimpleNamespace

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
TRELLIS = os.path.join(ROOT, 'tools/scout/salad/trellis')
SALAD = os.path.join(ROOT, 'tools/scout/salad')
CLORE = os.path.join(ROOT, 'tools/scout/clore')
SKRIPT = os.path.join(CLORE, 'k6_vesa_pri_starte.py')
IMYA_SKRIPTA = 'k6_vesa_pri_starte'


def _zagruzit():
    spec = importlib.util.spec_from_file_location('k6_vesa_pri_starte', SKRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _chitat(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def _worker():
    sys.path.insert(0, TRELLIS)
    import worker_trellis
    return worker_trellis


def _kod(text):
    return '\n'.join(s for s in text.splitlines() if not s.lstrip().startswith('#'))


def _driver():
    for p in (CLORE, SALAD, TRELLIS):
        if p not in sys.path:
            sys.path.insert(0, p)
    import clore_driver
    return clore_driver


def _kit():
    if SALAD not in sys.path:
        sys.path.insert(0, SALAD)
    import kit_driver
    return kit_driver


# ---- п. 7: одинаковость с Salad; п. 1–2: охват, скрипта в образе нет

def test_osnova_i_refy_te_zhe_chto_u_obraza_salad():
    maly, bolshoj = _chitat(os.path.join(TRELLIS, 'Dockerfile.k6-clore')), _chitat(os.path.join(TRELLIS, 'Dockerfile.k6'))
    osnova = lambda t: re.search(r'^ARG BASE=(\S+)', t, re.M).group(1)
    assert osnova(maly) == osnova(bolshoj), 'основа малого образа обязана совпадать с образом к6 для Salad (один digest)'
    for ref in (r'ComfyUI/archive/([0-9a-f]{40})\.tar\.gz', r'ComfyUI-3DPrintNodes/archive/([0-9a-f]{40})\.tar\.gz', r"pymeshfix==([\d.]+)"):
        assert re.search(ref, maly).group(1) == re.search(ref, bolshoj).group(1), ref
    w = _worker()
    assert w.COMFY_D3D_REF in maly and w.K6_NODES_REF in maly, 'ссылки образа = константы воркера'


def test_v_malom_obraze_net_vesov_net_flaga_dokachki_net_skripta_i_est_metka():
    maly = _chitat(os.path.join(TRELLIS, 'Dockerfile.k6-clore'))
    kod = _kod(maly)
    assert 'hf_hub_download' not in kod and 'snapshot_download' not in kod and '.safetensors' not in kod, 'веса в образ не кладём'
    assert 'ENV HF_HUB_OFFLINE=1' in kod, 'воркер читает кэш офлайн; сеть включает только скрипт скачки'
    assert '_FETCH' not in maly, 'флага докачки в образе нет — скачивает отдельный скрипт по ssh'
    assert IMYA_SKRIPTA not in kod and 'COPY' not in kod and 'ADD ' not in kod, 'скрипта скачки в образе нет: его привозит драйвер Clore'
    assert re.search(r'^LABEL remlab\.tolko_clore="1"', kod, re.M), 'метка «только Clore» — kit_driver отказывает такому образу на Salad'
    assert 'ЧЕРНОВИК' not in maly.splitlines()[0]


def test_shapka_dockerfile_nazyvaet_nastoyashchij_workflow_i_ves_22_6():
    shapka = '\n'.join(_chitat(os.path.join(TRELLIS, 'Dockerfile.k6-clore')).splitlines()[:16])
    assert 'build-k6clore-trial.yml' in shapka and 'build-k6-clore.yml' not in shapka
    assert os.path.isfile(os.path.join(ROOT, '.github/workflows/build-k6clore-trial.yml'))
    assert '22,6 ГиБ' in _chitat(SKRIPT) and '19,6' not in _chitat(SKRIPT)


def test_na_skript_ssylaetsya_tolko_clore():
    """Сторож путей (п. 2): под tools/scout/salad имени скрипта скачки нет нигде — ни в коде, ни в Dockerfile; в workflow — тоже."""
    nashli = []
    for korven, _, fajly in os.walk(SALAD):
        if '__pycache__' in korven:
            continue
        for f in fajly:
            p = os.path.join(korven, f)
            try:
                if IMYA_SKRIPTA in _chitat(p):
                    nashli.append(os.path.relpath(p, ROOT))
            except (UnicodeDecodeError, OSError):
                pass
    assert not nashli, nashli
    assert IMYA_SKRIPTA not in _chitat(os.path.join(ROOT, '.github/workflows/build-k6clore-trial.yml'))


# ---- п. 4: sha256 рядом с K6_REVS

def test_sha256_i_razmer_u_vseh_dvenadcati_vesov():
    w = _worker()
    sp = w.k6_vesa_sha()
    assert len(sp) == 12 and [x[:3] for x in sp] == list(w.k6_vesa()), 'тот же список и порядок, что у k6_vesa()'
    assert all(re.fullmatch(r'[0-9a-f]{64}', x[3]) and x[4] > 1000 for x in sp), 'sha256 — 64 hex, размер из метаданных HF'
    assert len({x[3] for x in sp}) == 12, 'у разных файлов разные sha256'
    assert set(w.K6_SHA256) == {(r, f) for r, f, _ in w.k6_vesa()}, 'лишних записей нет'
    assert 22 < sum(x[4] for x in sp) / 2 ** 30 < 23, 'вместе 22,6 ГиБ (учтено в rules/clore.json → k6_clore.vesa_gib)'


def test_spisok_iz_koda_dvenadcat_faylov_s_sha256():
    m, w = _zagruzit(), _worker()
    sp = m.spisok_iz_koda()
    assert len(sp) == 12 and [tuple(x) for x in sp] == list(w.k6_vesa_sha())
    assert all(len(x[2]) == 40 for x in sp), 'ревизия закреплена (полный коммит), не ветка'


# ---- скрипт скачки: sha256, предел, коды возврата

def _fabrika(tmp_path, raznoe=None):
    """Тестовая «сеть»: скачивание кладёт байты (плохие — для имён из `raznoe`), список — с настоящими sha256 и размерами."""
    dobrye = {f'v/{n}.safetensors': (n * 100).encode() for n in 'abc'}
    sp = [['A/b', fn, 'r' * 40, hashlib.sha256(b).hexdigest(), len(b)] for fn, b in dobrye.items()]
    chet = {}

    def skachat(repo, fajl, rev):
        chet[fajl] = chet.get(fajl, 0) + 1
        p = tmp_path / fajl.replace('/', '_')
        p.write_bytes((raznoe or {}).get(fajl, dobrye[fajl]))
        return str(p)
    return sp, skachat, chet


def test_vse_skachalis_sha_soshlis_rc0(tmp_path):
    m = _zagruzit()
    sp, skachat, chet = _fabrika(tmp_path)
    out = []
    assert m.kachat(sp, skachat=skachat, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None) == 0
    txt = '\n'.join(out)
    assert 'ZAMER веса' in txt and 'файлов 3 из 3' in txt and 'ZAMER sha256: подсчёт' in txt and 'sha256 сошлись' in txt
    assert all(n == 1 for n in chet.values()), 'каждый файл скачан один раз'


def test_sha256_ne_soshelsya_fajl_udalen_tri_popytki_rc1(tmp_path):
    m = _zagruzit()
    sp, skachat, chet = _fabrika(tmp_path, raznoe={'v/b.safetensors': b'x' * 100})              # размер тот же, байты чужие
    out = []
    assert m.kachat(sp, skachat=skachat, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None) == 1
    assert chet['v/b.safetensors'] == m.POPYTOK, 'после 3 попыток — отказ'
    assert not (tmp_path / 'v_b.safetensors').exists(), 'файл с чужим sha256 удалён, а не оставлен в кэше'
    assert any('ОТКАЗ' in s and 'sha256' in s and 'v/b.safetensors' in s for s in out) and not any('ZAMER готово' in s for s in out)


def test_razmer_ne_tot_i_plokhoy_fajl_s_pervoj_popytki_ispravlen(tmp_path):
    m = _zagruzit()
    sp, _, _ = _fabrika(tmp_path)
    plokho = {'n': 0}

    def skachat(repo, fajl, rev):
        p = tmp_path / fajl.replace('/', '_')
        if fajl == 'v/a.safetensors':
            plokho['n'] += 1
        p.write_bytes(b'q' if fajl == 'v/a.safetensors' and plokho['n'] == 1 else (fajl.split('/')[1][0] * 100).encode())
        return str(p)
    assert m.kachat(sp, skachat=skachat, proverit=lambda *a: 'ok', pechat=lambda s: None, sleep=lambda s: None) == 0 and plokho['n'] == 2, \
        'первая попытка с другим размером — повтор, вторая сошлась'


def test_predel_vremeni_rc3(tmp_path):
    m = _zagruzit()
    sp, skachat, _ = _fabrika(tmp_path)
    chasy = iter(range(0, 10 ** 6, 400))                                    # каждый вызов часов — +400 с: предел 900 с кончается раньше, чем скачаны все
    out = []
    assert m.kachat(sp, skachat=skachat, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None, clock=lambda: next(chasy), predel_s=900.0, potokov=1) == 3
    assert any('ОТКАЗ' in s for s in out) and m.PREDEL_S == 900.0, 'предел скачки — 15 мин'


def test_odin_fayl_ne_skachalsya_rc1_i_nazvan(tmp_path):
    m = _zagruzit()
    sp, skachat, _ = _fabrika(tmp_path)

    def plokhaya(repo, fajl, rev):
        if fajl.endswith('b.safetensors'):
            raise OSError('нет места на диске')
        return skachat(repo, fajl, rev)
    out = []
    assert m.kachat(sp, skachat=plokhaya, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None) == 1
    assert any('ОТКАЗ: не скачаны' in s and 'v/b.safetensors' in s for s in out)


def test_ofline_proverka_i_nevernyj_spisok(tmp_path):
    m = _zagruzit()
    sp, skachat, _ = _fabrika(tmp_path)

    def proverit(*a):
        raise FileNotFoundError('нет в кэше')
    assert m.kachat(sp, skachat=skachat, proverit=proverit, pechat=lambda s: None, sleep=lambda s: None) == 1
    assert m.kachat([], skachat=skachat, pechat=lambda s: None) == 2
    assert m.kachat([['A/b', 'v/a.safetensors', 'r' * 40]], skachat=skachat, pechat=lambda s: None) == 2, 'без sha256 и размера список не принимаем'


def test_skript_ne_chitaet_klyuchi_i_ne_pechataet_tokeny():
    telo = _chitat(SKRIPT).split('"""', 2)[2]
    for plokho in ('HF_TOKEN', 'token', 'TOKEN', 'API_KEY', 'subprocess', 'os.system'):
        assert plokho not in telo, plokho


# ---- п. 3: образ только для Clore — Salad отказывает до заказа группы

def _getter(metka):
    kit = _kit()
    seal = json.load(open(kit.RECIPE_PATH, encoding='utf-8'))['_seal']

    def get(path, headers):
        if '/blobs/' in path:
            return {'config': {'Labels': {kit.RECIPE_LABEL: seal, **({'remlab.tolko_clore': metka} if metka else {})}}}
        return {'config': {'size': 1000, 'digest': 'sha256:' + 'd' * 64}, 'layers': [{'size': 10 * 2 ** 30}]}
    return get


def test_obraz_k6_clore_na_salad_otkaz_a_dlya_clore_goden():
    kit = _kit()
    im = 'ghcr.io/o/n@sha256:' + 'a' * 64
    assert kit.check_image(im, None, getter=_getter(None), recipe_mode='refuse')[0]
    sal = kit.check_image(im, None, getter=_getter('1'), recipe_mode='refuse')
    assert not sal[0] and 'только для Clore' in sal[1], sal
    assert kit.check_image(im, None, getter=_getter('1'), recipe_mode='refuse', dlya='clore')[0]
    assert not kit.check_image(im, None, getter=_getter('1'), recipe_mode='warn')[0], 'и при warn — отказ'


def test_tag_k6_clore_v_tele_gruppy_salad_otkaz():
    kit = _kit()
    assert kit.tolko_clore_refusal('ghcr.io/o/mesh-pixal3d-trial:k6-clore-abc') and not kit.tolko_clore_refusal('ghcr.io/o/mesh-pixal3d-trial@sha256:' + 'a' * 64)
    assert kit.tolko_clore_refusal('x', {'remlab.tolko_clore': '1'}) and not kit.tolko_clore_refusal('x', {'remlab.tolko_clore': '0'})
    assert "tolko_clore_refusal((body.get('container') or {}).get('image')" in _chitat(os.path.join(SALAD, 'kit_driver.py')), 'создание группы Salad (api_retry) проверяет образ'


# ---- п. 5, 6б, 9: драйвер Clore

def test_nastrojki_k6_clore_predel_15_min_i_disk_ne_menshe_60():
    D = _driver()
    n = D.nastrojki()
    assert n['k6_clore']['ustanovka_max_min'] <= 15 and n['k6_clore']['vesa_gib'] == 22.6
    assert n['disk_min_gb'] >= 60, 'диск машины: образ ~10 + веса 22,6 + работа'
    assert n['k6_clore']['env']['HF_HUB_OFFLINE'] == '1'
    try:
        D._k6_clore({**n['k6_clore'], 'ustanovka_max_min': 16})
    except ValueError:
        pass
    else:
        raise AssertionError('предел скачки больше 15 мин не принимается')


TELO = {'container': {'environment_variables': {'KIT_WORKER_Z': '1'}, 'command': ['python3', '-u', '-c', 'print(1)']}}


def test_k6_fajly_skript_spisok_proverka_i_kod_vorkera():
    D = _driver()
    w = _worker()
    fl = dict(D.k6_fajly(TELO))
    assert set(fl) == {'/opt/w/k6_vesa_pri_starte.py', '/opt/w/k6_image_check.py', '/opt/w/vesa.json', '/opt/w/k6_rezhim', '/opt/w/worker_trellis.py'}
    assert fl['/opt/w/k6_vesa_pri_starte.py'] == open(SKRIPT, 'rb').read() and fl['/opt/w/k6_image_check.py'] == open(os.path.join(TRELLIS, 'k6_image_check.py'), 'rb').read()
    assert json.loads(fl['/opt/w/vesa.json']) == [list(x) for x in w.k6_vesa_sha()] and fl['/opt/w/k6_rezhim'] == b'k6'


def _telo(rezhim):
    return {'container': {**TELO['container'], 'environment_variables': {**TELO['container']['environment_variables'], 'PIXTEX_SHAPE_FROM': rezhim}}}


def test_k6t_vesa_trellis_vmesto_pixal3d_i_rezhim_fajlom():
    """Z116: задание k6t на образе k6-clore — машина качает веса к6т (TRELLIS.2 int8 вместо Pixal3D int8, sha256 с HF), проверка образа узнаёт режим из k6_rezhim."""
    D, w = _driver(), _worker()
    fl = dict(D.k6_fajly(_telo('k6t')))
    sp = json.loads(fl['/opt/w/vesa.json'])
    assert fl['/opt/w/k6_rezhim'] == b'k6t' and sp == [list(x) for x in w.k6_vesa_sha('k6t')] and len(sp) == 12
    fajly = {x[1] for x in sp}
    assert 'diffusion_models/trellis_2_int8_convrot.safetensors' in fajly and 'diffusion_models/pixal3d_int8_convrot.safetensors' not in fajly
    assert all(re.fullmatch(r'[0-9a-f]{64}', x[3]) and x[4] > 0 for x in sp)
    assert json.loads(dict(D.k6_fajly(_telo('k6')))['/opt/w/vesa.json']) == [list(x) for x in w.k6_vesa_sha()], 'к6 — прежний список'


def test_k6_clore_chuzhoj_rezhim_otkaz_do_zakaza():
    D = _driver()
    try:
        D.k6_fajly(_telo('comfy-d3d'))
    except D.CloreOtkaz as e:
        assert 'comfy-d3d' in str(e)
    else:
        raise AssertionError('образ k6-clore с чужим режимом должен отказывать до заказа')


def test_start_sh_rezhim_iz_fajla_do_proverki():
    sh = _chitat(os.path.join(CLORE, 'k6_clore_start.sh'))
    i0, i2 = sh.index('export PIXTEX_SHAPE_FROM="$(cat /opt/w/k6_rezhim'), sh.index('HF_HUB_OFFLINE=1 python3 /opt/w/k6_image_check.py')
    assert i0 < i2 and '|| echo k6)"' in sh


def test_start_sh_poryadok_skachka_polnaya_proverka_ofline_potom_ok():
    sh = _chitat(os.path.join(CLORE, 'k6_clore_start.sh'))
    i1, i2, i3 = sh.index('k6_vesa_pri_starte.py <'), sh.index('HF_HUB_OFFLINE=1 python3 /opt/w/k6_image_check.py'), sh.index('touch /opt/w/ustanovka.ok')
    assert i1 < i2 < i3 and 'set -eu -o pipefail' in sh, 'скачка → полная проверка без сети → метка «готово»; любой сбой обрывает скрипт'
    assert '--bez-vesov' not in _kod(sh), 'на машине — ПОЛНАЯ проверка, как в 4.2 Salad'


class _SSH:
    def __init__(self, itog):
        self.itog, self.zapisi = itog, []

    def run(self, cmd, stdin=None, timeout=120):
        self.zapisi.append((cmd, stdin))
        return (0, self.itog) if 'ustanovka.ok' in cmd else (0, '')


def _mashina(D, itog, posle_s=60):
    t = {'t': 1000.0}
    m = SimpleNamespace(ustanovleno=False, ust_t=None, zamery=[], ustanovka_idet=False, prichina=None, hod_t=0, say=lambda *a: None, clock=lambda: t['t'], ssh=_SSH(itog),
                        baza={**D.nastrojki()['k6_clore'], 'obraz': 'x', 'fajly': 'k6'}, telo_salad=TELO)
    D.CloreMashina.ustanovit(m)
    t['t'] += posle_s
    return m, D.CloreMashina.ustanovit(m)


def test_ustanovka_k6_fajly_uedut_po_ssh_do_skripta_i_gotovo():
    D = _driver()
    m, rez = _mashina(D, 'ok\nZAMER веса: 22000 МиБ за 200 с = 920 Мбит/с')
    imena = ' '.join(c for c, _ in m.ssh.zapisi)
    assert rez is True and m.ustanovleno and 'vesa.json' in imena and imena.index('vesa.json') < imena.index('ustanovka.sh')
    assert m.zamery == ['ZAMER веса: 22000 МиБ за 200 с = 920 Мбит/с']


def test_ustanovka_k6_sboj_i_predel_15_min_prichina_vesa_ne_skachany_karantin():
    D = _driver()
    m, rez = _mashina(D, 'sboy\nОТКАЗ: не скачаны или не сошлись: v/a.safetensors')
    assert rez is False and m.prichina == 'vesa_ne_skachany'
    m2, rez2 = _mashina(D, 'idet', posle_s=15 * 60 + 5)
    assert rez2 is False and m2.prichina == 'vesa_ne_skachany', 'за 15 мин не уложились — та же причина'
    assert 'vesa_ne_skachany' in D.SBOI_MASHINY and 'vesa_ne_skachany' in D.ZAMENYAEM, 'учёт — вина машины, берём другую'
    zapisano = {}
    bylo = D.uchest_sboy
    D.uchest_sboy = lambda papka, sid, pochemu, zakaz=None, **kw: zapisano.update(kw=kw, pochemu=pochemu) or 'karantin'
    try:
        obj = SimpleNamespace(sboy_uchten=False, prichina='vesa_ne_skachany', path='x', clock=lambda: 0, t0=0, chasy=1, papka='p', server={'id': 7}, oid=1, diagnoz_tekst=lambda: 'd')
        D.CloreMashina._uchest_prichinu(obj)
    finally:
        D.uchest_sboy = bylo
    assert zapisano['kw'].get('za_predel') is not True and 'веса к6' in zapisano['pochemu'], 'карантин, а не чёрный список'


def test_metka_obraza_chitaetsya_iz_reestra():
    D = _driver()
    assert D.metka_obraza('ghcr.io/o/n@sha256:' + 'a' * 64, None, getter=_getter('1')) == '1'
    assert D.metka_obraza('ghcr.io/o/n@sha256:' + 'a' * 64, None, getter=_getter(None)) == ''
    assert D.metka_obraza('не образ', None) is None, 'не прочитали — None (не запускаем), а не пусто'


def test_metku_ne_prochitali_ne_zapuskaem_obychnym_zapuskom():
    """Проверка советника, п. А: ошибка чтения реестра НЕ превращает образ k6-clore в обычный — код 2, причина в логе."""
    D = _driver()
    im = 'ghcr.io/o/n@sha256:' + 'a' * 64
    n_k6, slova = D.nastrojki()['k6_clore'], []

    def reestr_upal(path, headers):
        raise OSError('реестр не отвечает')
    baza, gib, rc = D.baza_k6_clore(im, None, 10.0, n_k6, getter=reestr_upal, say_fn=lambda *a: slova.append(' '.join(map(str, a))))
    assert (baza, rc) == (None, 2) and any('не прочитал' in s and 'без неё не запускаю' in s for s in slova), slova
    baza, gib, rc = D.baza_k6_clore(im, None, 10.0, n_k6, getter=_getter('1'))
    assert rc is None and baza['fajly'] == 'k6' and baza['obraz'] == im and gib == 10.0 + n_k6['vesa_gib']
    assert D.baza_k6_clore(im, None, 10.0, n_k6, getter=_getter(None)) == (None, 10.0, None), 'обычный образ — как раньше'
    slova.clear()
    assert D.baza_k6_clore(im, None, 10.0, None, getter=_getter('1'), say_fn=lambda *a: slova.append('x'))[2] == 2 and slova, 'k6-clore без настройки k6_clore — отказ'


# ---- п. 6а: проверка образа без весов; п. 1: рецепт без исключений; workflow

def test_proverka_bez_vesov_v_kode_i_workflow():
    chk = _chitat(os.path.join(TRELLIS, 'k6_image_check.py'))
    assert "'--bez-vesov' in sys.argv" in chk and 'def bez_vesov' in chk and 'torch.freeze' in chk and 'REF' in chk
    wf = _chitat(os.path.join(ROOT, '.github/workflows/build-k6clore-trial.yml'))
    assert '--network none' in wf and 'k6_image_check.py --bez-vesov' in wf and "'trial/k6-clore'" in wf and 'Dockerfile.k6-clore' in wf
    assert 'Dockerfile.k6"' not in wf and 'mesh-pixal3d-trial:k6-clore-osnova' in wf, 'тег основы Clore; образ Salad (тег k6) не трогается'


def test_dockerfile_prohodit_linter_recepta_bez_isklyucheniy():
    for args in (['--dockerfile', os.path.join(TRELLIS, 'Dockerfile.k6-clore')],
                 ['--dockerfile', os.path.join(TRELLIS, 'Dockerfile.k6-clore'), '--workflow', os.path.join(ROOT, '.github/workflows/build-k6clore-trial.yml')]):
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools/ops/image_recipe_check.py'), *args], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-400:] + r.stderr[-400:]


# ---- проверка советника, п. Б: свой порог входа для k6-clore

def _server(i, down):
    _driver()
    import podmena
    return podmena.server(i, down=down)


def test_porog_vhoda_k6_clore_otbiraet_medlennye_mashiny(tmp_path):
    D = _driver()
    n = D.nastrojki()
    assert n['k6_clore']['vhod_min_mbit'] >= 330 and n['k6_clore']['vhod_min_mbit'] > n['vhod_min_mbit'], 'порог k6-clore строже общего'
    # веса 22,6 ГиБ за 10 мин — около 320 Мбит/с; 134 Мбит/с (пакет 22.12) — 24 мин, в 15 мин не укладываются
    assert 22.6 * 2 ** 30 * 8 / (330 * 1e6) / 60 < 10.0 and 22.6 * 2 ** 30 * 8 / (134 * 1e6) / 60 > 15.0
    sp = [_server(1, 134), _server(2, 331), _server(3, 560), _server(4, 120)]
    papka = str(tmp_path)
    # порог входа отсеивает НЕбелые (белый проверен работой и не отсеивается); боевое tolko_belye=true (владелец TG 6732) его скрыло бы — отбор по порогу смотрим на копии настроек с false
    boevye_nast = D.NASTROJKI
    D.NASTROJKI = os.path.join(papka, 'clore-nast.json')
    with open(D.NASTROJKI, 'w', encoding='utf-8') as f:
        json.dump(dict(json.load(open(boevye_nast, encoding='utf-8')), tolko_belye=False), f)
    try:
        obshchij = sorted(s['id'] for s in D.vybrat_servery(sp, 9, papka=papka))
        strogij = sorted(s['id'] for s in D.vybrat_servery(sp, 9, papka=papka, vhod_min_mbit=n['k6_clore']['vhod_min_mbit']))
    finally:
        D.NASTROJKI = boevye_nast
    assert strogij == [2, 3] and set(strogij) < set(obshchij), (obshchij, strogij)
    try:
        D._k6_clore({**n['k6_clore'], 'vhod_min_mbit': 0})
    except ValueError:
        pass
    else:
        raise AssertionError('нулевой порог не принимается')


# ---- найдено пробой на 101321 (23.12): main трёллис-пробы подаёт проверку Salad, образ k6-clore отказывался до заказа

def test_trial_beryot_proverku_clore_a_ne_salad_ot_main(monkeypatch):
    """Как зовёт `trellis_trial.main`: run_auto(a, MG, BR, image_check=KD.check_image). Для образа k6-clore Salad-проверка отказывает; драйвер Clore обязан взять свою."""
    D = _driver()
    import kit_driver as KD
    import trellis_trial as TT
    vyzovy = []

    def proverka(image, auth=None, *a, dlya='salad', **kw):
        vyzovy.append(dlya)
        return (True, 'ok', 10.0) if dlya == 'clore' else (False, 'образ только для Clore (метка remlab.tolko_clore=1)', 0.0)

    class MG:
        @staticmethod
        def env_from_file(): pass

        @staticmethod
        def ghcr_auth(): return None

    class Klient:
        @staticmethod
        def marketplace(): return []

    def main_kak_u_trellis_trial():
        return TT.run_auto(SimpleNamespace(image='ghcr.io/o/n@sha256:' + 'a' * 64, apply=False), MG, None, image_check=KD.check_image)

    monkeypatch.setattr(KD, 'check_image', proverka)
    monkeypatch.setattr(D, 'metka_obraza', lambda *a, **kw: '')
    monkeypatch.setattr(TT, 'main', main_kak_u_trellis_trial)
    slova = []
    monkeypatch.setattr(D, 'say', lambda *a, **kw: slova.append(' '.join(map(str, a))))
    assert D.trial(['--image', 'x'], klient=lambda: Klient) == 0, slova
    assert vyzovy == ['clore'], vyzovy
