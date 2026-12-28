"""Z167-n13: упаковка «как несжатый» — ШАГ конвейера (настройка `upak_kak_nesz`), а не скрипт: `shag_upak.run` переключается настройкой (dop графа / --dop), не кодом по товару;
`upak_kak_nesz.upakovat` = сжать на три цели → автоприёмка против входа → самый лёгкий прошедший → dst (+ телефонная копия общей `_telefon`). Графы k6/k6t: упаковка и «цвет не менять» — настройками.
Проверки (PROVERKI) гоняются на настоящих модулях и на мутантах (MUTANTY — по одному изменению исходника; красная проверка = мутант пойман).
  python3 tools/scout/konveyer/tests/test_upak_shag_nesz.py     (нужны numpy/PIL/scipy — на cpu1 и в CI)"""
from __future__ import annotations

import importlib
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(KON, '..', '..', '..'))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, 'tools', 'assets'))
sys.path.insert(0, os.path.join(REPO, 'tools', 'scout'))
sys.path.insert(0, os.path.join(REPO, 'tools', 'scout', 'tests'))
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_upak_shag_nesz')

PAKET = 'tools.scout.konveyer'
K = importlib.import_module(PAKET + '.kontrakt')
U0 = importlib.import_module(PAKET + '.shag_upak')
UN0 = importlib.import_module(PAKET + '.upak_kak_nesz')
PUT_U, PUT_UN = os.path.join(KON, 'shag_upak.py'), os.path.join(KON, 'upak_kak_nesz.py')
NOMER = '112923:736557'


def _tovar(d, **fayly):
    papka = os.path.join(d, '112923_736557')
    os.makedirs(papka, exist_ok=True)
    pu = {}
    for imya, soderzhimoe in fayly.items():
        f = os.path.join(papka, K.IMYA_FAYLA[imya])
        open(f, 'wb').write(soderzhimoe)
        pu[imya] = f
    return K.Tovar(NOMER, papka, pu, razresheno=None)


class _Pod:
    """Подмены: замер «криво» не читает подставные GLB; метка и доворот не нужны."""
    def __init__(self):
        from tools.scout.konveyer import krivo as KR
        self.KR, self.old = KR, (KR.dovorot_fajla, KR.izmerit)

    def __enter__(self):
        self.KR.dovorot_fajla, self.KR.izmerit = (lambda *a, **k: (None, '')), (lambda *a, **k: {})

    def __exit__(self, *a):
        self.KR.dovorot_fajla, self.KR.izmerit = self.old


def _glb(d, imya, n):
    p = os.path.join(d, imya)
    open(p, 'wb').write(b'g' * n)
    return p


def _szhat_podmena(ves):
    """ves {цель: байты | None}; None — «не влезло»."""
    def f(src, papka, predel=5_000_000, **kw):
        os.makedirs(papka, exist_ok=True)
        r = {'granej_vhod': 600000, 'varianty': {}}
        for cel, b in ves.items():
            put = os.path.join(papka, f'szhatyj-{int(cel) // 1000}k.glb')
            if b is None:
                r['varianty'][str(cel)] = {'status': 'ne_proshla', 'prichina': 'bolshe_predela', 'bajt': 6_000_000, 'put': put}
            else:
                open(put, 'wb').write(b'z' * b)
                r['varianty'][str(cel)] = {'status': 'proshla', 'bajt': b, 'q': 95, 'granej': int(cel), 'put': put, 'jpeg_bez_perekodirovki': True}
        return r
    return f


def _priemka_podmena(prochli, vybor):
    def f(src, papka, rab=None, **kw):
        kad = {'a000': {'ssim': 0.99, 'de_med': 0.4, 'de_p95': 1.0, 'iou': 0.9998, 'svetloe_pyatno': 0.0, 'temnoe_pyatno': 0.0}}
        v = {}
        for k in prochli:
            put = os.path.join(papka, f'szhatyj-{k}.glb')
            v[k] = {'put': put, 'bajt': os.path.getsize(put), 'vse_kadry_prochli': prochli[k], 'plohie_kadry': [] if prochli[k] else ['a000:ssim'], 'kadry': kad}
        return {'varianty': v, 'vybor': {'vybran': vybor, 'status': 'proshla' if vybor else 'ne_proshla'}}
    return f


def _bez_telefona(dst):
    return {'used': 'none', 'reason': 'тест'}


def proverka_pereklyuchatel(U, UN):
    assert U.kak_nesz(K.Kontekst('x', dop={'upak_kak_nesz': True})) is True
    assert U.kak_nesz(K.Kontekst('x', dop={})) is False and U.kak_nesz(None) is False, 'без настройки — прежняя упаковка'


def proverka_hesh_vhoda(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        t = _tovar(d, glb_cvet=b'c')
        bez = U.dop_vhod(t, K.Kontekst('x'))
        s = U.dop_vhod(t, K.Kontekst('x', dop={'upak_kak_nesz': True}))
        assert bez is None, ('без настройки хеш входа прежний (готовое не пересчитывается)', bez)
        assert s and s.get('upak_kak_nesz') == UN.VERSIYA, ('способ входит в хеш входа шага', s)


def proverka_run_novym_sposobom(U, UN):
    PR = importlib.import_module(PAKET + '.proishozhdenie')
    UNm = importlib.import_module(PAKET + '.upak_kak_nesz')
    zvali = []

    def novyj(src, dst, **kw):
        zvali.append(('novyj', kw))
        open(dst, 'wb').write(b'n' * 10)
        return {'status': 'proshla', 'prichina': '', 'chisla': {'bytes': 10}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [{'stupen': 1, 'storona': 4096, 'kachestvo': 95, 'dolya_granej': 0.25, 'ok': True}], 'detali': []}

    def staryj(src, dst, **kw):
        zvali.append(('staryj', kw))
        open(dst, 'wb').write(b's' * 10)
        return {'status': 'proshla', 'prichina': '', 'chisla': {'bytes': 10}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}
    old_n, old_s = UNm.upakovat, U.upakovat
    UNm.upakovat, U.upakovat = novyj, staryj
    try:
        with remlab_tmp.tmpdir('nesz-') as d, _Pod():
            U.run(_tovar(d, glb_cvet=b'c'), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            assert [z[0] for z in zvali] == ['novyj'], ('с настройкой — упаковка «как несжатый», не лестница', zvali)
            assert zvali[0][1]['limit'] == U.LIMIT_BYTES - PR.ZAPAS_METKI, 'вес с меткой не выйдет за предел'
            zvali.clear()
            U.run(_tovar(d, glb_cvet=b'c'), K.Kontekst(d))
            assert [z[0] for z in zvali] == ['staryj'], ('без настройки — прежняя лестница', zvali)
    finally:
        UNm.upakovat, U.upakovat = old_n, old_s


def proverka_vybor_legkogo(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        src = _glb(d, 'src.glb', 100)
        dst = os.path.join(d, 'glb.glb')
        sz = _szhat_podmena({200000: 3000, 150000: 2000, 100000: 1000})
        pr = _priemka_podmena({'200k': True, '150k': True, '100k': False}, '150k')
        r = UN.upakovat(src, dst, 5_000_000, phone=_bez_telefona, kadr=None, szhat_f=sz, priemka_f=pr)
        assert r['status'] == 'proshla' and r['vyhod']['glb'][0] == dst, r
        assert os.path.getsize(dst) == 2000, ('отдан файл ВЫБРАННОГО варианта (150k), не первый и не самый лёгкий непрошедший', os.path.getsize(dst))
        assert r['chisla']['vybran'] == '150k' and r['chisla']['cel_granej'] == 150000 and r['chisla']['bytes'] == 2000, r['chisla']
        assert r['chisla']['rezhim'] == 'kak_nesz' and r['chisla']['ssim_min'] == 0.99 and r['chisla']['kadrov'] == 1, r['chisla']
        assert [x['ok'] for x in r['popytki']] == [True, True, True] and r['popytki'][0]['cel_granej'] == 200000, r['popytki']
        assert r['vyhod']['glb'][1] == K.sha_fayla(dst), 'sha в паспорт — файла, который отдан'


def proverka_net_po_vesu(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        dst = os.path.join(d, 'glb.glb')
        r = UN.upakovat(_glb(d, 'src.glb', 10), dst, 5_000_000, phone=_bez_telefona, szhat_f=_szhat_podmena({200000: None, 150000: None, 100000: None}),
                        priemka_f=lambda *a, **k: (_ for _ in ()).throw(AssertionError('приёмку без единой копии не звать')))
        assert r['status'] == 'ne_proshla' and r['prichina'] == 'bolshe_predela' and r['vyhod'] == {} and not os.path.exists(dst), r


def proverka_priemka_ne_snyata(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        dst = os.path.join(d, 'glb.glb')

        def net_rendera(*a, **k):
            raise FileNotFoundError('node')
        r = UN.upakovat(_glb(d, 'src.glb', 10), dst, 5_000_000, phone=_bez_telefona, szhat_f=_szhat_podmena({200000: 3000}), priemka_f=net_rendera)
        assert r['status'] == 'ne_provereno' and 'приёмка кадров не снята' in r['prichina'], r
        assert r['vyhod'] == {} and not os.path.exists(dst), ('непроверенное не выглядит готовым: файлов нет', r)


def proverka_net_proshedshego(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        dst = os.path.join(d, 'glb.glb')
        r = UN.upakovat(_glb(d, 'src.glb', 10), dst, 5_000_000, phone=_bez_telefona, szhat_f=_szhat_podmena({200000: 3000, 150000: 2000}),
                        priemka_f=_priemka_podmena({'200k': False, '150k': False}, None))
        assert r['status'] == 'ne_proshla' and r['prichina'] == 'detal_poteryana_pri_szhatii' and 'a000:ssim' in r['detali'], r
        assert r['vyhod'] == {} and not os.path.exists(dst), r


def _mini_glb(d, imya, k=1.0, minmax=True):
    """Настоящий минимальный GLB: отрезок длиной 1 м (min/max позиций и настоящие вершины), на узле масштаб k; minmax=False — границ нет и вершины сжаты."""
    import struct
    acc = {'bufferView': 0, 'componentType': 5126, 'count': 2, 'type': 'VEC3'}
    if minmax:
        acc.update(min=[0.0, 0.0, 0.0], max=[1.0, 0.0, 0.0])
    js = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, 'scale': [k, k, k]}],
          'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}], 'accessors': [acc],
          'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 24}], 'buffers': [{'byteLength': 24}]}
    if not minmax:                                                               # вершины тоже не прочитать (сжатые): габарит не измерить совсем
        js['bufferViews'][0]['extensions'] = {'EXT_meshopt_compression': {}}
        js['extensionsUsed'] = ['EXT_meshopt_compression']
    j = json.dumps(js).encode()
    j += b' ' * (-len(j) % 4)
    b = struct.pack('<6f', 0, 0, 0, 1, 0, 0)
    p = os.path.join(d, imya)
    open(p, 'wb').write(struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(j) + 8 + len(b)) + struct.pack('<II', len(j), 0x4E4F534A) + j + struct.pack('<II', len(b), 0x004E4942) + b)
    return p


def _rez(put, **kw):
    return K.Rezultat(status='proshla', chisla={}, vyhod={'glb': put}, **kw)


def proverka_qa_obyazatelen_v_run(U, UN):
    """Обязательный QA (директор 28.12): шаг отдаёт файл только после materialy_modul.qa_glb; битый файл — ne_proshla без файлов, настоящий — proshla с sha256 в chisla."""
    UNm = importlib.import_module(PAKET + '.upak_kak_nesz')

    def pishet(chto):
        def f(src, dst, **kw):
            open(dst, 'wb').write(chto) if isinstance(chto, bytes) else open(dst, 'wb').write(open(chto, 'rb').read())
            return {'status': 'proshla', 'prichina': '', 'chisla': {'bytes': 10}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}
        return f
    old = UNm.upakovat
    try:
        with remlab_tmp.tmpdir('nesz-') as d, _Pod():
            UNm.upakovat = pishet(b'n' * 10)
            r = U.run(_tovar(d, glb_cvet=b'c'), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            assert r.status == 'ne_proshla' and r.prichina.startswith('qa_materialov') and r.vyhod == {}, ('битый файл не отдаётся', r)
            UNm.upakovat = pishet(_mini_glb(d, 'ok.glb'))
            r = U.run(_tovar(d, glb_cvet=b'c'), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            qa = r.chisla.get('qa_materialov') or {}
            assert r.status == 'proshla' and qa.get('status') == 'pass' and 'glb' in r.vyhod, r
            assert qa['fajly']['glb']['sha256'] == K.sha_fayla(r.vyhod['glb']), ('sha256 финального файла в chisla = sha файла на диске', qa)
            vhod_1m = open(_mini_glb(d, 'vhod.glb'), 'rb').read()                                           # вход упаковки — настоящий GLB 1 м: масштаб и sha входа есть с чем сверять
            UNm.upakovat = pishet(_mini_glb(d, 'x1000.glb', k=1000.0))
            r = U.run(_tovar(d, glb_cvet=vhod_1m), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            assert r.status == 'ne_proshla' and 'masshtab' in r.prichina and r.vyhod == {}, ('упаковка вернула модель в 1000 раз больше входа — отказ', r)
            gotov = open(_mini_glb(d, 'ok2.glb'), 'rb').read()

            def portit_vhod(src, dst, **kw):
                open(src, 'ab').write(b'xxxx')                                                           # упаковка тронула вход
                open(dst, 'wb').write(gotov)
                return {'status': 'proshla', 'prichina': '', 'chisla': {'bytes': 10}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}
            UNm.upakovat = portit_vhod
            r = U.run(_tovar(d, glb_cvet=vhod_1m), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            assert r.status == 'ne_proshla' and 'original_ne_izmenen' in r.prichina, ('вход изменён — отказ', r)
    finally:
        UNm.upakovat = old


def proverka_qa_masshtab_i_original(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        g = _mini_glb(d, 'a.glb')
        r = U._qa_materialov(_rez(g), {'sha_do': 'a' * 64, 'sha_posle': 'a' * 64, 'dlinnaya': 1.0})
        assert r.status == 'proshla' and r.chisla['qa_materialov']['status'] == 'pass' and r.chisla['qa_materialov']['masshtab_vhoda_m'] == 1.0, r
        r = U._qa_materialov(_rez(_mini_glb(d, 'b.glb', k=1000.0)), {'sha_do': 'a' * 64, 'sha_posle': 'a' * 64, 'dlinnaya': 1.0})
        assert r.status == 'ne_proshla' and r.vyhod == {} and 'masshtab' in r.prichina, ('масштаб ×1000 — отказ без файлов', r)
        r = U._qa_materialov(_rez(g), {'sha_do': 'a' * 64, 'sha_posle': 'b' * 64, 'dlinnaya': 1.0})
        assert r.status == 'ne_proshla' and r.vyhod == {} and 'original_ne_izmenen' in r.prichina, ('вход изменён упаковкой — отказ', r)
        n = K.Rezultat(status='ne_proshla', prichina='x')
        assert U._qa_materialov(n, {}) is n, 'нет файлов — QA нечего проверять'


def proverka_qa_review_ne_pass(U, UN):
    """Не измерено (нет min/max; sha входа после работы не посчитан) — файл остаётся, но это review в chisla и popytki, не молчаливое «прошёл» (урок 923)."""
    with remlab_tmp.tmpdir('nesz-') as d:
        r = U._qa_materialov(_rez(_mini_glb(d, 'c.glb', minmax=False)), {'sha_do': 'a' * 64, 'sha_posle': 'a' * 64, 'dlinnaya': 1.0})
        assert r.status == 'proshla' and 'glb' in r.vyhod and r.chisla['qa_materialov']['status'] == 'review', r
        assert any(p.startswith('qa_materialov review') and 'masshtab' in p for p in r.popytki), r.popytki
        r2 = U._qa_materialov(_rez(_mini_glb(d, 'd.glb')), {'sha_do': 'a' * 64, 'sha_posle': None, 'dlinnaya': 1.0})
        assert r2.chisla['qa_materialov']['status'] == 'review' and 'sha после работы не посчитан' in ' '.join(r2.popytki), r2.chisla


def proverka_qa_upal_ne_provereno(U, UN):
    old = U._materialy_modul
    def upal():
        raise RuntimeError('нет модуля')
    U._materialy_modul = upal
    try:
        with remlab_tmp.tmpdir('nesz-') as d:
            r = U._qa_materialov(_rez(_mini_glb(d, 'e.glb')), {})
            assert r.status == 'ne_provereno' and r.vyhod == {} and r.chisla['qa_materialov']['status'] == 'ne_provereno' and 'RuntimeError' in r.prichina, ('QA обязателен: упал — не «прошёл»', r)
    finally:
        U._materialy_modul = old


def proverka_net_vhoda(U, UN):
    r = UN.upakovat('/net/takogo.glb', '/net/dst.glb', 5_000_000, phone=_bez_telefona)
    assert r['status'] == 'ne_provereno' and r['prichina'] == 'net_vhoda' and r['vyhod'] == {}, r


def proverka_telefon_obshchij(U, UN):
    with remlab_tmp.tmpdir('nesz-') as d:
        tel = _glb(d, 'tel.glb', 500)
        dst = os.path.join(d, 'glb.glb')
        r = UN.upakovat(_glb(d, 'src.glb', 10), dst, 5_000_000, phone=lambda p: {'used': 'phone', 'path': tel, 'phone_tris': 20000},
                        kadr=lambda a, b: {'status': 'proshla', 'ssim': 0.99, 'prichina': ''}, szhat_f=_szhat_podmena({150000: 2000}),
                        priemka_f=_priemka_podmena({'150k': True}, '150k'))
        assert r['vyhod']['glb_tel'][0] == tel and r['chisla']['bytes_tel'] == 500 and r['chisla']['granej_tel'] == 20000 and r['chisla']['ssim_tel'] == 0.99, r


def proverka_grafy(U, UN):
    dop = json.load(open(os.path.join(KON, 'shagi-k6.json'), encoding='utf-8'))['dop']
    assert dop.get('upak_kak_nesz') is True, 'k6 (Pixal3D + Direct3D-V3): упаковка «как несжатый» — настройкой графа'
    assert dop.get('cvet_ne_menyat') is True, 'k6: цвет не меняется настройкой'


PROVERKI = [proverka_pereklyuchatel, proverka_hesh_vhoda, proverka_run_novym_sposobom, proverka_vybor_legkogo, proverka_net_po_vesu, proverka_priemka_ne_snyata,
            proverka_net_proshedshego, proverka_net_vhoda, proverka_qa_obyazatelen_v_run, proverka_qa_masshtab_i_original, proverka_qa_review_ne_pass, proverka_qa_upal_ne_provereno, proverka_telefon_obshchij, proverka_grafy]

# (файл, старое, новое): одно изменение исходника → хотя бы одна проверка красная
MUTANTY = [
    (PUT_U, "    return bool((getattr(kontekst, 'dop', None) or {}).get('upak_kak_nesz'))", "    return False"),
    (PUT_U, "        d = {**(d or {}), 'upak_kak_nesz': UN.VERSIYA}", "        pass"),
    (PUT_U, "        if kak_nesz(kontekst):\n            from . import upak_kak_nesz as UN  # noqa: PLC0415\n            r = UN.upakovat", "        if not kak_nesz(kontekst):\n            from . import upak_kak_nesz as UN  # noqa: PLC0415\n            r = UN.upakovat"),
    # телефонная копия прежнего пути (вынесенная _telefon) — мутант в test_shag_upak.py (его проверки phone/ssim_tel)
    (PUT_UN, "        shutil.copyfile(m['varianty'][vyb]['put'], dst)", "        shutil.copyfile(sorted(v['put'] for v in m['varianty'].values())[0], dst)"),
    (PUT_UN, "        if not vyb:\n            res['status'] = NE_PROSHLA", "        if False:\n            res['status'] = NE_PROSHLA"),
    (PUT_UN, "            res['prichina'] = f'приёмка кадров не снята: {type(e).__name__}: {str(e)[:160]}'\n", "            res['prichina'] = f'приёмка кадров не снята: {type(e).__name__}: {str(e)[:160]}'\n            res['status'] = PROSHLA\n"),
    (PUT_UN, "        if not any(x['ok'] for x in res['popytki']):", "        if False:"),
    (PUT_UN, "    if not os.path.exists(src):\n        res['prichina'] = P_VHOD\n        return res\n    szhat_f", "    szhat_f"),
    (PUT_UN, "    SU._telefon(res, dst, phone, kadr)", "    pass"),
    (PUT_U, "    return _qa_materialov(_s_metkoj(rez, tovar, kontekst), kontrol).proverit()", "    return _s_metkoj(rez, tovar, kontekst).proverit()"),
    (PUT_U, "        rez.status, rez.prichina, rez.vyhod = NE_PROSHLA, ('qa_materialov: '", "        rez.status, rez.prichina, rez.vyhod = PROSHLA, ('qa_materialov: '"),
    (PUT_U, "        rez.status, rez.prichina, rez.vyhod = NE_PROSHLA, ('qa_materialov: ' + '; '.join(tekst_fail))[:400], {}", "        rez.status, rez.prichina = NE_PROSHLA, ('qa_materialov: ' + '; '.join(tekst_fail))[:400]"),
    (PUT_U, "    status = 'fail' if tekst_fail else 'review' if tekst_review else 'pass'", "    status = 'fail' if tekst_fail else 'pass'"),
    (PUT_U, "        rez.status, rez.prichina, rez.vyhod = NE_PROVERENO, f'qa_materialov не отработал", "        rez.status, rez.prichina, rez.vyhod = PROSHLA, f'qa_materialov не отработал"),
    (PUT_U, "limit=LIMIT_BYTES, masshtab_ozhid=kontrol.get('dlinnaya'))", "limit=LIMIT_BYTES)"),
    (PUT_U, "        kontrol['sha_posle'] = _sha_ili_none(vhod)", "        kontrol['sha_posle'] = kontrol['sha_do']"),
    (PUT_U, "        kontrol = _kontrol_vhoda(vhod) ", "        kontrol = {} "),
    (PUT_U, "        rez.popytki = [*rez.popytki, 'qa_materialov review: ' + '; '.join(tekst_review)]", "        pass"),
    (PUT_U, "        if kontrol.get('sha_do') and not kontrol.get('sha_posle'):", "        if False:"),

    (PUT_UN, "    res['vyhod']['glb'] = [dst, SU.sha256_file(dst)]", "    res['vyhod']['glb'] = [dst, '']"),
]


def _mod(put, star, nov):
    src = open(put, encoding='utf-8').read()
    assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star[:60], src.count(star))
    imya = os.path.basename(put)[:-3]
    mod = types.ModuleType(f'{PAKET}.{imya}_mutant')
    mod.__package__, mod.__file__ = PAKET, put
    exec(compile(src.replace(star, nov), put, 'exec'), mod.__dict__)
    return mod


def prognat(U, UN):
    padeniya = []
    for ch in PROVERKI:
        try:
            ch(U, UN)
        except Exception as e:  # noqa: BLE001
            padeniya.append((ch.__name__, repr(e)[:200]))
    return padeniya


def test_proverki():
    p = prognat(U0, UN0)
    assert not p, p


def test_mutanty():
    zhivye = []
    for put, star, nov in MUTANTY:
        m = _mod(put, star, nov)
        U, UN = (m, UN0) if put == PUT_U else (U0, m)
        if not prognat(U, UN):
            zhivye.append(star[:70])
    assert not zhivye, ('мутанты остались зелёными', zhivye)


if __name__ == '__main__':
    padeniya = prognat(U0, UN0)
    for imya, e in padeniya:
        print('КРАСНЫЙ', imya, e)
    zeleno = []
    for put, star, nov in MUTANTY:
        m = _mod(put, star, nov)
        U, UN = (m, UN0) if put == PUT_U else (U0, m)
        if not prognat(U, UN):
            zeleno.append(star[:80])
            print('МУТАНТ ЗЕЛЁНЫЙ:', star[:80])
    print(f'проверок {len(PROVERKI)} · красных {len(padeniya)} · мутантов {len(MUTANTY)} · зелёных мутантов {len(zeleno)}')
    sys.exit(1 if padeniya or zeleno else 0)
