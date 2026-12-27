"""Z167-n21: КОДЕК КАРТИНКИ упаковки «как несжатый» (`upak_kak_nesz`, флаг `kodek`; по умолчанию JPEG, как раньше) и настройка конвейера `upak_kodek` (`shag_upak`).
Проверки: JPEG-путь не изменился (ни ключа `kodek` в результате, ни параметра в вызове, ни в хеше входа); AVIF/WebP — картинка кодируется из исходного PNG один раз, gltfpack получает исходный GLB
с PNG, потом картинка меняется на месте (расширение в extensionsUsed+Required, запасного source нет), та же картинка в результате (`jpeg_bez_perekodirovki`); лестница своя у кодека;
неизвестный кодек — ошибка; настройка доходит от шага до упаковки и входит в хеш входа только когда не JPEG. Мутанты (правка исходника → проверка краснеет).
  python3 -m pytest tools/scout/konveyer/tests/test_upak_kodek.py     (numpy, PIL с AVIF/WebP, scipy)"""
from __future__ import annotations

import importlib
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(KON, '..', '..', '..'))
for _p in (HERE, os.path.join(REPO, 'tools', 'scout', 'tests'), os.path.join(REPO, 'tools', 'scout'), os.path.join(REPO, 'tools', 'assets'), REPO, KON):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_upak_kodek')
import test_upak_nesz as TN  # noqa: E402  — готовый вход (маленький GLB с PNG) и подмена gltfpack

PAKET = 'tools.scout.konveyer'
K = importlib.import_module(PAKET + '.kontrakt')
SU0 = importlib.import_module(PAKET + '.shag_upak')
UN0 = importlib.import_module(PAKET + '.upak_kak_nesz')
PUT_UN, PUT_SU = os.path.join(KON, 'upak_kak_nesz.py'), os.path.join(KON, 'shag_upak.py')
GT = importlib.import_module('glb_teksturi')


def _mod(put, imya, star=None, nov=None, paket=None):
    src = open(put, encoding='utf-8').read()
    if star is not None:
        assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star[:80], src.count(star))
        src = src.replace(star, nov)
    mod = types.ModuleType(f'{paket}.{imya}' if paket else imya)
    mod.__file__, mod.__package__ = put, paket or ''
    sys.modules[mod.__name__] = mod
    exec(compile(src, put, 'exec'), mod.__dict__)
    return mod


def _podmena_s_vhodom():
    """Подмена gltfpack: копия входа; запоминает формат картинки во ВХОДЕ gltfpack."""
    vyz = []

    def zapusk(cmd):
        js, b = GT.razobrat(open(cmd[2], 'rb').read())
        vyz.append(GT.format_po_bajtam(GT.bajty_kartinki(js['images'][0], js, b)))
        with open(cmd[2], 'rb') as f, open(cmd[4], 'wb') as g:
            g.write(f.read())
        return 0, ' 100 triangles'
    return zapusk, vyz


# ── упаковка: кодеки ───────────────────────────────────────────────────────────────────────────────────
def proverka_kartinka(U, tmp):
    import numpy as np
    from PIL import Image, JpegImagePlugin
    png = TN._png()
    assert U.kartinka_iz_png(png, 'jpeg', 95) == U.jpeg_iz_png(png, 95), 'JPEG — прежний кодировщик'
    a, w = U.kartinka_iz_png(png, 'avif', 85), U.kartinka_iz_png(png, 'webp', 95)
    assert GT.format_po_bajtam(a) == 'avif' and GT.format_po_bajtam(w) == 'webp', (GT.format_po_bajtam(a), GT.format_po_bajtam(w))
    assert Image.open(io.BytesIO(U.kartinka_iz_png(png, 'jpeg', 95))).format == 'JPEG' and JpegImagePlugin
    import numpy as np
    for b in (a, w):
        x = np.asarray(Image.open(io.BytesIO(png)).convert('RGB')).astype(int)
        y = np.asarray(Image.open(io.BytesIO(b)).convert('RGB')).astype(int)
        assert np.abs(x - y).mean() < 4.5, 'цвет атласа почти не меняется'
    assert len(U.kartinka_iz_png(png, 'avif', 85)) > len(U.kartinka_iz_png(png, 'avif', 30)), 'качество применяется'
    # 4:4:4: тонкие красно-синие полосы в 1 пиксель не должны слипаться (при 4:2:0 цвет усредняется, ошибка ≈ 89 из 255)
    pol = np.zeros((128, 128, 3), np.uint8)
    pol[:, ::2], pol[:, 1::2] = (255, 0, 0), (0, 0, 255)
    b = io.BytesIO()
    Image.fromarray(pol).save(b, 'PNG')
    y = np.asarray(Image.open(io.BytesIO(U.kartinka_iz_png(b.getvalue(), 'avif', 85))).convert('RGB')).astype(int)
    assert np.abs(pol.astype(int) - y).mean() < 5, ('AVIF: цвет не прореживается (4:4:4)', float(np.abs(pol.astype(int) - y).mean()))
    # WebP с потерями ВСЕГДА 4:2:0 (формат); «smartSubsample» из рецепта в Pillow нет — на таких полосах цвет слипается, это предел кодека, а не ошибка
    try:
        U.kartinka_iz_png(png, 'gif', 85)
    except ValueError:
        pass
    else:
        raise AssertionError('неизвестный кодек — ошибка')


def proverka_szhat_kodek(U, tmp):
    vh = os.path.join(tmp, 'syroj.glb')
    n, _ = TN._glb(vh)
    for kodek, q, ext, fmt in (('avif', 85, 'EXT_texture_avif', 'avif'), ('webp', 95, 'EXT_texture_webp', 'webp')):
        zap, vyz = _podmena_s_vhodom()
        r = U.szhat(vh, os.path.join(tmp, 'o-' + kodek), celi=(n // 2,), predel=10 ** 9, zapusk=zap, kodek=kodek)
        v = r['varianty'][str(n // 2)]
        assert v['status'] == 'proshla' and v['q'] == q and r['lestnica_q'] == [q], ('лестница кодека своя', r['lestnica_q'], v)
        assert r['kodek'] == kodek and v['kodek'] == kodek
        assert vyz == ['png'], ('gltfpack получает исходный GLB с PNG, не картинку нового кодека', vyz)
        assert v['jpeg_bez_perekodirovki'] is True, 'в результате та же картинка, что закодирована один раз'
        js, b = GT.razobrat(open(v['put'], 'rb').read())
        assert ext in js['extensionsUsed'] and ext in js['extensionsRequired'], (ext, js.get('extensionsUsed'), js.get('extensionsRequired'))
        tex = js['textures'][0]
        assert 'source' not in tex and tex['extensions'][ext]['source'] == 0, ('запасной картинки нет', tex)
        assert GT.format_po_bajtam(GT.bajty_kartinki(js['images'][0], js, b)) == fmt
        assert len(js['images']) == 1, 'старая картинка не остаётся'
    # «та же картинка» — сверка настоящая: если замена картинки подведёт, признак ложный, а не всегда истина
    stara = GT.s_kartinkoj
    GT.s_kartinkoj = lambda data, raw, rasshirenie=None, tekstura=None: data
    try:
        r = U.szhat(vh, os.path.join(tmp, 'o-bez'), celi=(n // 2,), predel=10 ** 9, zapusk=_podmena_s_vhodom()[0], kodek='avif')
    finally:
        GT.s_kartinkoj = stara
    assert r['varianty'][str(n // 2)]['jpeg_bez_perekodirovki'] is False, 'в результате не та картинка — это видно'


def proverka_szhat_jpeg_kak_bylo(U, tmp):
    vh = os.path.join(tmp, 'syroj.glb')
    n, _ = TN._glb(vh)
    zap, vyz = _podmena_s_vhodom()
    r = U.szhat(vh, os.path.join(tmp, 'oj'), celi=(n // 2,), predel=10 ** 9, zapusk=zap)
    v = r['varianty'][str(n // 2)]
    assert 'kodek' not in r and 'kodek' not in v, 'по умолчанию — вывод как раньше'
    assert r['lestnica_q'] == [95, 94, 92] and v['q'] == 95 and v['jpeg_bez_perekodirovki'] is True
    assert vyz == ['jpeg'], ('по умолчанию gltfpack получает JPEG, как раньше', vyz)


def proverka_neizvestnyj(U, tmp):
    vh = os.path.join(tmp, 'syroj.glb')
    TN._glb(vh)
    for celi in ((10,), ()):                                    # и без целей: ошибка сразу, а не когда дойдёт до картинки
        try:
            U.szhat(vh, os.path.join(tmp, 'ox'), celi=celi, predel=10 ** 9, zapusk=TN._podmena()[0], kodek='gif')
        except ValueError:
            continue
        raise AssertionError('неизвестный кодек — ValueError, а не молчаливый JPEG')


def proverka_upakovat_peredaet(U, tmp):
    zvali = []

    def szhat_f(src, papka, predel=None, **kw):
        zvali.append(kw)
        return {'granej_vhod': 100, 'varianty': {}}
    vh = os.path.join(tmp, 'syroj-p.glb')
    TN._glb(vh)
    for kodek, ozhid in (('jpeg', {}), ('avif', {'kodek': 'avif'})):
        zvali.clear()
        r = U.upakovat(vh, os.path.join(tmp, 'dst.glb'), szhat_f=szhat_f, **({} if kodek == 'jpeg' else {'kodek': kodek}))
        assert zvali == [ozhid], ('JPEG — вызов как раньше (подмены без параметра кодека живы); не-JPEG — кодек передан', kodek, zvali)
        assert r['chisla'].get('kodek') == (None if kodek == 'jpeg' else kodek), r['chisla']


PROVERKI_U = [proverka_kartinka, proverka_szhat_kodek, proverka_szhat_jpeg_kak_bylo, proverka_neizvestnyj, proverka_upakovat_peredaet]


# ── шаг: настройка upak_kodek ──────────────────────────────────────────────────────────────────────────
def _tovar(d):
    papka = os.path.join(d, '112923_736557')
    os.makedirs(papka, exist_ok=True)
    f = os.path.join(papka, K.IMYA_FAYLA['glb_cvet'])
    open(f, 'wb').write(b'c')
    return K.Tovar('112923:736557', papka, {'glb_cvet': f}, razresheno=None)


def proverka_shag(SU, UN):
    assert SU.kodek_nesz(K.Kontekst('x')) == 'jpeg' and SU.kodek_nesz(None) == 'jpeg', 'без настройки — JPEG'
    assert SU.kodek_nesz(K.Kontekst('x', dop={'upak_kodek': 'AVIF'})) == 'avif'
    with remlab_tmp.tmpdir('kodek-') as d:
        t = _tovar(d)
        j = SU.dop_vhod(t, K.Kontekst('x', dop={'upak_kak_nesz': True}))
        a = SU.dop_vhod(t, K.Kontekst('x', dop={'upak_kak_nesz': True, 'upak_kodek': 'avif'}))
        w = SU.dop_vhod(t, K.Kontekst('x', dop={'upak_kak_nesz': True, 'upak_kodek': 'webp'}))
        assert 'upak_kodek' not in j, ('у JPEG хеш входа прежний — готовое не пересчитывается', j)
        assert a['upak_kodek'] == 'avif' and w['upak_kodek'] == 'webp' and a != w and a != j, 'другой кодек — другой хеш входа'
        assert SU.dop_vhod(t, K.Kontekst('x', dop={'upak_kodek': 'avif'})) is None, 'без «как несжатый» кодек ни на что не влияет'


def proverka_shag_run(SU, UN):
    zvali = []
    UNm = importlib.import_module(PAKET + '.upak_kak_nesz')

    def novyj(src, dst, **kw):
        zvali.append(kw)
        open(dst, 'wb').write(b'n' * 10)
        return {'status': 'proshla', 'prichina': '', 'chisla': {'bytes': 10}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}
    old = UNm.upakovat
    UNm.upakovat = novyj
    try:
        with remlab_tmp.tmpdir('kodek-') as d, _Pod():
            SU.run(_tovar(d), K.Kontekst(d, dop={'upak_kak_nesz': True}))
            assert 'kodek' not in zvali[-1], ('JPEG — вызов упаковки как раньше', zvali)
            SU.run(_tovar(d), K.Kontekst(d, dop={'upak_kak_nesz': True, 'upak_kodek': 'avif'}))
            assert zvali[-1].get('kodek') == 'avif', ('настройка дошла до упаковки', zvali)
    finally:
        UNm.upakovat = old


class _Pod:
    def __init__(self):
        from tools.scout.konveyer import krivo as KR
        self.KR, self.old = KR, (KR.dovorot_fajla, KR.izmerit)

    def __enter__(self):
        self.KR.dovorot_fajla, self.KR.izmerit = (lambda *a, **k: (None, '')), (lambda *a, **k: {})

    def __exit__(self, *a):
        self.KR.dovorot_fajla, self.KR.izmerit = self.old


PROVERKI_S = [proverka_shag, proverka_shag_run]

MUTANTY = [  # (файл, старое, новое)
    (PUT_UN, "def szhat(syroj: str, papka: str, celi=CELI, lestnica=None, predel: int = PREDEL, gltfpack: str = GLTFPACK, zapusk=None, kodek: str = 'jpeg')", "def szhat(syroj: str, papka: str, celi=CELI, lestnica=None, predel: int = PREDEL, gltfpack: str = GLTFPACK, zapusk=None, kodek: str = 'avif')"),
    (PUT_UN, "    if kodek == 'jpeg':\n        return jpeg_iz_png(png, q)\n", "    if kodek == 'jpeg':\n        return png\n"),
    (PUT_UN, "subsampling='4:4:4', speed=5", "subsampling='4:2:0', speed=5"),
    (PUT_UN, "else KODEKI[kodek]", "else LESTNICA"),
    (PUT_UN, "f.write(GT.s_kartinkoj(upak, jpgs[q], RASSHIRENIE[kodek]))", "f.write(upak)"),
    (PUT_UN, "RASSHIRENIE = {'avif': 'EXT_texture_avif', 'webp': 'EXT_texture_webp'}", "RASSHIRENIE = {'avif': 'EXT_texture_webp', 'webp': 'EXT_texture_avif'}"),
    (PUT_UN, "jpeg_bajt=len(jpgs[q]), **({'kodek': kodek} if kodek != 'jpeg' else {}))", "jpeg_bajt=len(jpgs[q]))"),
    (PUT_UN, "z = szhat_f(src, papka, predel=limit, **({'kodek': kodek} if kodek != 'jpeg' else {}))", "z = szhat_f(src, papka, predel=limit)"),
    (PUT_UN, "z = szhat_f(src, papka, predel=limit, **({'kodek': kodek} if kodek != 'jpeg' else {}))", "z = szhat_f(src, papka, predel=limit, kodek=kodek)"),
    (PUT_UN, "    if kodek not in KODEKI:\n        raise ValueError(f'кодек {kodek!r}: ждали один из {sorted(KODEKI)}')\n    lestnica", "    lestnica = lestnica if lestnica is not None else KODEKI.get(kodek, LESTNICA)\n    lestnica"),
    (PUT_UN, "same = (jpeg_v_vyhode(imya) if kodek == 'jpeg' else kartinka_v_vyhode_obshchaya(imya)) == jpgs[q]", "same = (jpeg_v_vyhode(imya) if kodek == 'jpeg' else jpgs[q]) == jpgs[q]"),
    (PUT_UN, "if kodek == 'jpeg' else (j, binc)", "if kodek != 'xx' else (j, binc)"),
    (PUT_SU, "or 'jpeg').lower()", "or 'avif').lower()"),
    (PUT_SU, "            d['upak_kodek'] = kodek_nesz(kontekst)\n", "            pass\n"),
    (PUT_SU, "if kodek_nesz(kontekst) != 'jpeg':                  # другой кодек", "if True:                  # другой кодек"),
    (PUT_SU, "limit=LIMIT_BYTES - PR.ZAPAS_METKI, **({'kodek': kodek_nesz(kontekst)} if kodek_nesz(kontekst) != 'jpeg' else {}))", "limit=LIMIT_BYTES - PR.ZAPAS_METKI)"),
    (PUT_SU, "limit=LIMIT_BYTES - PR.ZAPAS_METKI, **({'kodek': kodek_nesz(kontekst)} if kodek_nesz(kontekst) != 'jpeg' else {}))", "limit=LIMIT_BYTES - PR.ZAPAS_METKI, kodek=kodek_nesz(kontekst))"),
]


def _prognat(proverki, arg, tmp=None):
    pad = []
    for p in proverki:
        try:
            p(arg, tmp) if tmp is not None else p(arg, None)
        except Exception as e:  # noqa: BLE001
            pad.append((p.__name__, repr(e)[:200]))
    return pad


def test_proverki(tmp_path):
    p = _prognat(PROVERKI_U, UN0, str(tmp_path))
    assert not p, p
    p = _prognat(PROVERKI_S, SU0)
    assert not p, p


def test_mutanty(tmp_path):
    zhivye = []
    for i, (put, star, nov) in enumerate(MUTANTY):
        d = tmp_path / f'm{i}'
        d.mkdir()
        if put == PUT_UN:
            m = _mod(put, 'upak_mut', star, nov)
            pad = _prognat(PROVERKI_U, m, str(d))
        else:
            m = _mod(put, 'shag_upak', star, nov, paket=PAKET)
            try:
                pad = _prognat(PROVERKI_S, m)
            finally:
                sys.modules[PAKET + '.shag_upak'] = SU0
        if not pad:
            zhivye.append(star[:70])
    assert not zhivye, ('мутанты остались зелёными', zhivye)
