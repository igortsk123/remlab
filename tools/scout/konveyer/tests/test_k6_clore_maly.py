"""Малый образ к6 для Clore без весов + скачивание весов при старте (Z99, 22.12): узкие тесты без сети и без денег."""
import importlib.util
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
TRELLIS = os.path.join(ROOT, 'tools/scout/salad/trellis')
SKRIPT = os.path.join(ROOT, 'tools/scout/clore/k6_vesa_pri_starte.py')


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


def test_osnova_i_refy_te_zhe_chto_u_obraza_salad():
    maly, bolshoj = _chitat(os.path.join(TRELLIS, 'Dockerfile.k6-clore')), _chitat(os.path.join(TRELLIS, 'Dockerfile.k6'))
    osnova = lambda t: re.search(r'^ARG BASE=(\S+)', t, re.M).group(1)
    assert osnova(maly) == osnova(bolshoj), 'основа малого образа обязана совпадать с образом к6 для Salad (один digest)'
    for ref in (r'ComfyUI/archive/([0-9a-f]{40})\.tar\.gz', r'ComfyUI-3DPrintNodes/archive/([0-9a-f]{40})\.tar\.gz', r"pymeshfix==([\d.]+)"):
        assert re.search(ref, maly).group(1) == re.search(ref, bolshoj).group(1), ref
    w = _worker()
    assert w.COMFY_D3D_REF in maly and w.K6_NODES_REF in maly, 'ссылки образа = константы воркера'


def test_v_malom_obraze_net_vesov_i_net_flaga_dokachki():
    maly = _chitat(os.path.join(TRELLIS, 'Dockerfile.k6-clore'))
    kod = '\n'.join(s for s in maly.splitlines() if not s.lstrip().startswith('#'))
    assert 'hf_hub_download' not in kod and 'snapshot_download' not in kod and '.safetensors' not in kod, 'веса в образ не кладём'
    assert 'ENV HF_HUB_OFFLINE=1' in kod, 'воркер читает кэш офлайн; сеть включает только скрипт скачивания'
    assert '_FETCH' not in maly, 'флага докачки в образе нет — скачивает отдельный скрипт по ssh'
    assert 'ЧЕРНОВИК' in maly.splitlines()[0], 'пока нет слова советника, Dockerfile помечен черновиком'


def test_spisok_iz_koda_dvenadcat_faylov_ot_vorkera():
    m, w = _zagruzit(), _worker()
    sp = m.spisok_iz_koda()
    assert len(sp) == 12 and [tuple(x) for x in sp] == list(w.k6_vesa())
    assert all(len(x[2]) == 40 for x in sp), 'ревизия закреплена (полный коммит), не ветка'


def test_vse_skachalis_rc0(tmp_path):
    m = _zagruzit()
    def skachat(repo, fajl, rev):
        p = tmp_path / fajl.replace('/', '_'); p.write_bytes(b'x' * 1024); return str(p)
    out = []
    sp = [['A/b', 'v/a.safetensors', 'r' * 40], ['A/b', 'v/c.safetensors', 'r' * 40]]
    assert m.kachat(sp, skachat=skachat, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None) == 0
    txt = '\n'.join(out)
    assert 'ZAMER веса' in txt and 'файлов 2 из 2' in txt and 'ZAMER готово' in txt


def test_odin_fayl_ne_skachalsya_rc1_i_nazvan(tmp_path):
    m = _zagruzit()
    chet = {'n': 0}
    def skachat(repo, fajl, rev):
        if fajl.endswith('b.safetensors'):
            chet['n'] += 1; raise OSError('нет места на диске')
        p = tmp_path / 'a'; p.write_bytes(b'x'); return str(p)
    out = []
    rc = m.kachat([['A/b', 'v/a.safetensors', 'r' * 40], ['A/b', 'v/b.safetensors', 'r' * 40]], skachat=skachat, proverit=lambda *a: 'ok', pechat=out.append, sleep=lambda s: None)
    assert rc == 1 and chet['n'] == m.POPYTOK, 'три попытки, потом отказ'
    assert any('ОТКАЗ: не скачаны' in s and 'v/b.safetensors' in s for s in out) and not any('ZAMER готово' in s for s in out)


def test_ofline_proverka_i_pustoj_spisok(tmp_path):
    m = _zagruzit()
    def skachat(repo, fajl, rev):
        p = tmp_path / 'a'; p.write_bytes(b'x'); return str(p)
    def proverit(*a):
        raise FileNotFoundError('нет в кэше')
    assert m.kachat([['A/b', 'v/a.safetensors', 'r' * 40]], skachat=skachat, proverit=proverit, pechat=lambda s: None, sleep=lambda s: None) == 1
    assert m.kachat([], skachat=skachat, proverit=proverit, pechat=lambda s: None) == 2


def test_skript_ne_chitaet_klyuchi_i_ne_pechataet_tokeny():
    kod = _chitat(SKRIPT)
    telo = kod.split('"""', 2)[2]
    for plokho in ('HF_TOKEN', 'token', 'TOKEN', 'API_KEY', 'subprocess', 'os.system'):
        assert plokho not in telo, plokho
