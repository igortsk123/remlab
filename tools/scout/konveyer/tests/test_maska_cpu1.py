"""Z2807: поставщик вырезки cpu1 (`maska_cpu1` + `cutout_sync.mask_cpu1/_cpu1_paket`). Без сети, без cpu1, без базы и без модели: запуск на cpu1 и скачивание — подмены, кадры крошечные."""
import base64
import hashlib
import io
import json
import os
import sys
import tarfile

import pytest
from PIL import Image

from tools.scout.konveyer import maska_cpu1 as MC

OTP = 'a' * 64


def _foto(n=0, size=(8, 6)):
    b = io.BytesIO()
    Image.new('RGB', size, (10 + n, 20, 30)).save(b, 'PNG')
    return b.getvalue()


def _pr(tmp_path, **kw):
    return dict(MC.UMOLCHANIYA, provider='cpu1', otpechatok=OTP, foto_v_pachke=2, stop_file=str(tmp_path / 'stop'), **kw)


@pytest.fixture(autouse=True)
def _chisto(monkeypatch):
    MC.MASKI.clear()
    MC.GLAZ_FLAG.clear()
    monkeypatch.delenv('CUTOUT_CPU1', raising=False)


def _zadachi(n=5, role='диван'):
    raws = [_foto(i) for i in range(n)]
    shas = [hashlib.sha256(r).hexdigest() for r in raws]
    return dict(zip(shas, raws)), [(f'1:{i}', role, f'http://x/{i}.png', shas[i]) for i in range(n)]


def _fetch(fotki, by_url=None):
    by_url = by_url or {f'http://x/{i}.png': r for i, r in enumerate(fotki.values())}
    return lambda url: by_url[url]


def _otvet_na(tar, otp=OTP, itog='ok', razmer=None, tolko=None, rc=0, png_razmer=None):
    """Что напечатал бы узел по пачке: строки `CPU1 {json}`."""
    strok = [MC.PREFIKS + json.dumps({'tip': 'otpechatok', 'otpechatok': otp})]
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t.getmembers():
            s, raw = m.name[:-4], t.extractfile(m).read()
            if tolko is not None and s not in tolko:
                continue
            w, h = Image.open(io.BytesIO(raw)).size
            d = {'tip': 'maska', 'sha256': s, 'itog': itog, 'otpechatok': otp}
            if itog == 'ok':
                w, h = razmer or (w, h)
                b = io.BytesIO()
                Image.new('L', png_razmer or (w, h), 255).save(b, 'PNG')
                d.update(w=w, h=h, png=base64.b64encode(b.getvalue()).decode())
            strok.append(MC.PREFIKS + json.dumps(d))
    return rc, 'шум ssh\n' + '\n'.join(strok) + '\n'


def _zapusk(calls, **kw):
    def z(tar, p):
        calls.append(tar)
        return _otvet_na(tar, **kw)
    return z


def test_pravila_vykl_po_umolchaniyu_i_ne_myagche_granic(tmp_path):
    assert MC.pravila(str(tmp_path / 'net.json'))['provider'] == 'fal'
    r = MC.pravila()
    assert r['provider'] == 'fal' and r['zapas_fal'] is False and not MC.vklyucheno(r)       # рубильник в репозитории ВЫКЛЮЧЕН
    for plox in ({'foto_v_pachke': 500}, {'protsessov': 9}, {'zapas_fal': True}, {'provider': 'salad'}, {'glass_like': 'всё'}, {'potoki': '8'}, {'timeout_shaga_min': 0}):
        f = tmp_path / 'p.json'
        f.write_text(json.dumps({**MC.UMOLCHANIYA, 'provider': 'cpu1', **plox}))
        assert MC.pravila(str(f)) == dict(MC.UMOLCHANIYA), plox                             # мягче границ / чужое значение → всё по умолчанию, то есть выключено
    f = tmp_path / 'ok.json'
    f.write_text(json.dumps({'provider': 'cpu1', 'foto_v_pachke': 10}))
    assert MC.pravila(str(f))['provider'] == 'cpu1' and MC.pravila(str(f))['foto_v_pachke'] == 10
    f.write_text('{битый')
    assert MC.pravila(str(f))['provider'] == 'fal'


def test_vykl_i_env_gasit(tmp_path, monkeypatch):
    assert MC.vklyucheno(_pr(tmp_path))
    monkeypatch.setenv('CUTOUT_CPU1', '0')
    assert not MC.vklyucheno(_pr(tmp_path))


def test_rubilnik_vykl_cpu1_ne_zovetsya(tmp_path):
    fotki, jobs = _zadachi(3)
    calls, skach = [], []
    p = dict(_pr(tmp_path), provider='fal')
    gotovye, why = MC.podgotovit(jobs, lambda u: skach.append(u), p, zapusk=_zapusk(calls))
    assert gotovye == [] and calls == [] and skach == [] and 'выключен' in why[0]


def test_stop_fajl_i_bez_otpechatka_nichego_ne_zapuskayut(tmp_path):
    fotki, jobs = _zadachi(3)
    calls = []
    p = _pr(tmp_path)
    MC.stop_postavit(p, 'тест')
    assert MC.podgotovit(jobs, _fetch(fotki), p, zapusk=_zapusk(calls))[0] == [] and calls == []
    os.remove(p['stop_file'])
    p2 = dict(p, otpechatok='')
    g, why = MC.podgotovit(jobs, _fetch(fotki), p2, zapusk=_zapusk(calls))
    assert g == [] and calls == [] and 'отпечаток' in why[0]


def test_paket_po_foto_v_pachke_i_maski_prinyaty(tmp_path):
    fotki, jobs = _zadachi(5)
    calls = []
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=_zapusk(calls))
    assert len(calls) == 3 and [len(tarfile.open(fileobj=io.BytesIO(c)).getnames()) for c in calls] == [2, 2, 1]
    assert gotovye == jobs and set(MC.MASKI) == set(fotki) and why == []
    assert not os.path.exists(str(tmp_path / 'stop'))


def test_dubl_foto_idet_odin_raz(tmp_path):
    fotki, jobs = _zadachi(2)
    jobs = jobs + [('1:dup', 'диван', jobs[0][2], jobs[0][3])]
    calls = []
    gotovye, _ = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=_zapusk(calls))
    assert len(calls) == 1 and len(tarfile.open(fileobj=io.BytesIO(calls[0])).getnames()) == 2 and len(gotovye) == 3


@pytest.mark.parametrize('rc', [125, 126])
def test_cpu1_nedostupna_ne_otkaz_fal_ne_zovetsya_stop_ne_stavitsya(tmp_path, rc):
    fotki, jobs = _zadachi(6)
    calls = []

    def z(tar, p):
        calls.append(tar)
        return rc, ''
    import cutout_sync as CS
    zvan_fal = []
    saved = CS.BACKENDS['fal']
    CS.BACKENDS['fal'] = lambda raw: zvan_fal.append(1)
    try:
        gotovye, why = MC.podgotovit(jobs, _fetch(fotki), dict(_pr(tmp_path), otkazov_podryad_max=1), zapusk=z)
    finally:
        CS.BACKENDS['fal'] = saved
    assert gotovye == [] and len(calls) == 1 and zvan_fal == []          # не запускалось: одна попытка, не по пачке; fal не зовётся
    assert not os.path.exists(str(tmp_path / 'stop')) and 'масок нет' in why[0] and 'не считаю' in why[0]


def test_chuzhoj_otpechatok_otvergaet_vsyu_pachku_i_stavit_stop(tmp_path):
    fotki, jobs = _zadachi(4)
    calls = []
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=_zapusk(calls, otp='b' * 64))
    assert gotovye == [] and MC.MASKI == {} and len(calls) == 1               # дальше пачки не шлём
    assert os.path.exists(str(tmp_path / 'stop')) and 'отпечаток' in why[-1]


def test_chuzhoj_razmer_i_chuzhoj_sha_maska_ne_prinimaetsya(tmp_path):
    fotki, jobs = _zadachi(2)
    sha0, sha1 = list(fotki)
    calls = []
    z = _zapusk(calls, razmer=(5, 5))                                          # узел вернул маску 5×5 вместо 8×6
    gotovye, _ = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=z)
    assert gotovye == [] and MC.MASKI == {}
    gotovye, _ = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=_zapusk([], png_razmer=(5, 5)))     # заявлено 8×6, а сам PNG 5×5 — тоже отказ кадра
    assert gotovye == [] and MC.MASKI == {}
    vyvod =_otvet_na(MC.paket_tar(fotki))[1] + MC.PREFIKS + json.dumps({'tip': 'maska', 'sha256': 'f' * 64, 'itog': 'ok', 'otpechatok': OTP, 'w': 8, 'h': 6, 'png': ''}) + '\n'
    gotovo, otkazy, vsya = MC.prinyat(MC.razobrat(vyvod), {sha0: (8, 6), sha1: (8, 6)}, _pr(tmp_path))
    assert set(gotovo) == {sha0, sha1} and vsya == '' and 'f' * 64 not in gotovo   # маска под хешем, которого не слали, не принята


def test_chast_ansvera_ostalnye_zhdut(tmp_path):
    fotki, jobs = _zadachi(3)
    sha0 = jobs[0][3]
    gotovye, _ = MC.podgotovit(jobs, _fetch(fotki), dict(_pr(tmp_path), foto_v_pachke=3), zapusk=_zapusk([], tolko={sha0}))
    assert gotovye == [jobs[0]] and set(MC.MASKI) == {sha0}                    # без ответа — не отказ и не маска: ждёт следующего дня
    assert not os.path.exists(str(tmp_path / 'stop'))


def test_otkazy_tolko_po_kadram_na_kotorye_cpu1_otvetila(tmp_path):
    fotki, jobs = _zadachi(4)
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki), dict(_pr(tmp_path), otkazov_podryad_max=3), zapusk=_zapusk([], itog='sboj'))
    assert gotovye == [] and os.path.exists(str(tmp_path / 'stop')) and 'отказов кадров подряд' in why[-1]


def test_foto_ne_toj_sha_na_cpu1_ne_uhodit(tmp_path):
    fotki, jobs = _zadachi(2)
    calls = []
    by_url = {jobs[0][2]: _foto(99), jobs[1][2]: fotki[jobs[1][3]]}            # первое фото подменили: байты другие
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki, by_url), _pr(tmp_path), zapusk=_zapusk(calls))
    assert [j[0] for j in gotovye] == ['1:1'] and any('sha не тот' in w for w in why)
    assert len(tarfile.open(fileobj=io.BytesIO(calls[0])).getnames()) == 1


def test_steklo_ne_uhodit_a_kadr_s_flagom_rezhetsya(tmp_path):
    fotki, jobs = _zadachi(3)
    jobs = [(jobs[0][0], 'ваза', *jobs[0][2:]), (jobs[1][0], 'люстра', *jobs[1][2:]), (jobs[2][0], 'диван', *jobs[2][2:])]
    kart = lambda skus: {'1:1': {'name': 'Люстра с опаловым плафоном', 'material': ''}}   # noqa: E731
    calls = []
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki), dict(_pr(tmp_path), foto_v_pachke=9), kartochki=kart, zapusk=_zapusk(calls))
    assert [j[0] for j in gotovye] == ['1:1', '1:2']                          # ваза — не режем, опал — режем, диван — обычный
    assert len(tarfile.open(fileobj=io.BytesIO(calls[0])).getnames()) == 2    # на cpu1 ваза не уходила
    assert any(w.startswith('glass_like 1:0') for w in why) and MC.GLAZ_FLAG == {jobs[1][3]: 'glaz'}


def test_steklo_na_poluchenii_maski_snova_proveryaetsya(tmp_path):
    fotki, jobs = _zadachi(1, role='люстра')
    otvety = iter([{}, {'1:0': {'name': 'Люстра хрустальная', 'material': ''}}])      # при отправке карточки нет, к получению маски — «хрусталь»
    gotovye, why = MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), kartochki=lambda s: next(otvety), zapusk=_zapusk([]))
    assert gotovye == [] and MC.MASKI == {} and any('при получении маски' in w for w in why)


def test_zapusk_cpu1_kody_i_uborka_kopii(tmp_path, monkeypatch):
    import types
    snyato, vyzovy = [], []

    class Otkaz(RuntimeError):
        pass
    sostoyanie = {'dostavit': None}

    def dostavit(okno, koren):
        if sostoyanie['dostavit']:
            raise sostoyanie['dostavit']
        return '/kopiya/na/cpu1'
    AR = types.SimpleNamespace(Otkaz=Otkaz, CPU1=['ssh', 'cpu1'], dostavit=dostavit, komanda_cpu1=lambda cmd, kor: f'{kor}::{cmd}',
                               snyat_kopiyu=lambda okno, kor: snyato.append(kor))
    monkeypatch.setitem(sys.modules, 'azure_run', AR)

    def run(argv, **kw):
        vyzovy.append((argv, kw))
        return types.SimpleNamespace(returncode=0, stdout='CPU1 {"tip": "x"}\n'.encode())
    monkeypatch.setattr(MC.subprocess, 'run', run)
    p = _pr(tmp_path)
    sostoyanie['dostavit'] = Otkaz('окно не то')
    assert MC.zapusk_cpu1(b'tar', p) == (126, '') and vyzovy == [] and snyato == []                 # отказ окна — 126, на cpu1 ничего не шлём
    sostoyanie['dostavit'] = RuntimeError('cpu1 молчит')
    assert MC.zapusk_cpu1(b'tar', p) == (125, '') and vyzovy == []                                    # cpu1 недоступна — 125
    sostoyanie['dostavit'] = None
    assert MC.zapusk_cpu1(b'tar', p) == (0, 'CPU1 {"tip": "x"}\n')
    argv, kw = vyzovy[0]
    assert argv[:2] == ['ssh', 'cpu1'] and kw['input'] == b'tar' and 'maska_cpu1.py uzel --protsessov 2 --potoki 8' in argv[2] and 'timeout -k 10s 5400s' in argv[2]
    assert snyato == ['/kopiya/na/cpu1']                                                              # копия на cpu1 снята
    monkeypatch.setattr(MC.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(OSError('обрыв')))
    assert MC.zapusk_cpu1(b'tar', p) == (125, '') and snyato == ['/kopiya/na/cpu1'] * 2               # обрыв связи — 125, копию всё равно снимаем


def test_maska_rgba_kak_u_fal_i_otkazy(tmp_path, monkeypatch):
    monkeypatch.setattr(MC, 'pravila', lambda put=None: _pr(tmp_path))                                 # stop-файл — свой, не из домашней папки
    fotki, jobs = _zadachi(1)
    raw = _foto(0)
    with pytest.raises(MC.MaskaNeDoshla):
        MC.maska(raw)
    MC.podgotovit(jobs, _fetch(fotki), _pr(tmp_path), zapusk=_zapusk([]))
    assert MC.maska(raw).mode == 'RGBA' and MC.maska(raw).size == (8, 6)
    import cutout_sync as CS
    assert CS.BACKENDS['cpu1'] is CS.mask_cpu1 and CS.BACKEND == 'fal'                 # по умолчанию остаётся fal


def test_cutout_sync_mask_cpu1_podklyuchen_stop_fajl_fatalen(tmp_path, monkeypatch):
    import cutout_sync as CS
    m = CS._mc1()
    m.MASKI.clear()
    p = _pr(tmp_path)
    monkeypatch.setattr(m, 'pravila', lambda put=None: p)
    raw = _foto(2)
    with pytest.raises(m.MaskaNeDoshla):
        CS.mask_cpu1(raw)
    sha = hashlib.sha256(raw).hexdigest()
    b = io.BytesIO()
    Image.new('L', (8, 6), 200).save(b, 'PNG')
    m.MASKI[sha] = b.getvalue()
    assert CS.mask_cpu1(raw).mode == 'RGBA'
    m.stop_postavit(p, 'тест')
    with pytest.raises(CS.FatalBackend):                                                 # stop-файл — стоп всего прогона, не отказ одного фото
        CS.mask_cpu1(raw)


def test_vybor_postavshchika_po_pravilam_i_metka_backend_cpu1(tmp_path, monkeypatch):
    import cutout_sync as CS
    m = CS._mc1()
    monkeypatch.delenv('CUTOUT_BACKEND', raising=False)
    monkeypatch.setattr(CS, 'BACKEND', 'fal')
    monkeypatch.setattr(m, 'pravila', lambda put=None: dict(MC.UMOLCHANIYA))
    CS._vybrat_postavshchika()
    assert CS.BACKEND == 'fal'                                                          # провайдер fal — как было
    monkeypatch.setattr(m, 'pravila', lambda put=None: _pr(tmp_path))
    CS._vybrat_postavshchika()
    assert CS.BACKEND == 'cpu1'
    # метка backend=cpu1 и glaz_flag в записи оценки
    raw = _foto(3)
    sha = hashlib.sha256(raw).hexdigest()
    m.MASKI[sha] = _foto(3)
    b = io.BytesIO()
    Image.new('L', (8, 6), 255).save(b, 'PNG')
    m.MASKI[sha] = b.getvalue()
    m.GLAZ_FLAG[sha] = 'glaz'
    sqls = []
    good = {'photo': {'object_wh': [120, 120], 'object_share': 0.6, 'object_rel_side': 0.9, 'object_xy': [8, 8]}}
    monkeypatch.setattr(CS, 'CACHE', str(tmp_path / 'c'))
    monkeypatch.setattr(CS, 'fetch', lambda url, timeout=40: raw)
    monkeypatch.setattr(CS, 'chain', lambda src, net, role=None: (Image.new('RGBA', (136, 136), (160, 60, 70, 255)), dict(good)))
    monkeypatch.setattr(CS, 'db', lambda sql, *a, **k: sqls.append(sql) or [])
    monkeypatch.setattr(CS.PS, 'after_assessment', lambda *a, **k: None)
    monkeypatch.setattr(CS, 'DA_CFG', {'enabled': False})
    assert CS.one(('1:3', 'подушка', 'http://x/3.png', sha)) == ('ok', None)
    ins = [s for s in sqls if 'insert into photo_assessment' in s]
    assert ins and '"backend": "cpu1"' in ins[0] and '"glaz_flag": "glaz"' in ins[0]


def test_cpu1_paket_ne_fal_ne_zovet_cpu1_pri_provider_fal(tmp_path, monkeypatch):
    import cutout_sync as CS
    jobs = [('1:0', 'диван', 'http://x', 'a' * 64)]
    monkeypatch.setattr(CS, 'BACKEND', 'fal')
    assert CS._cpu1_paket(jobs) is jobs                                                  # не cpu1 — список как был
    monkeypatch.setattr(CS, 'BACKEND', 'cpu1')
    m = CS._mc1()
    monkeypatch.setattr(m, 'pravila', lambda put=None: dict(MC.UMOLCHANIYA))
    assert CS._cpu1_paket(jobs) == []                                                    # cpu1 выбран, а рубильник выключен → ничего, и в fal не уходит


def test_uzel_chitaet_tar_sveryaet_sha_pechataet_maski(monkeypatch):
    fotki, _ = _zadachi(2)
    tar = MC.paket_tar(fotki)
    sha0 = list(fotki)[0]
    chuzhoj = io.BytesIO()
    with tarfile.open(fileobj=chuzhoj, mode='w') as t:                                    # имя члена не равно хешу байтов
        ti = tarfile.TarInfo('0' * 64 + '.img')
        ti.size = 3
        t.addfile(ti, io.BytesIO(b'abc'))
    monkeypatch.setattr(MC, 'otpechatok_vesov', lambda: OTP)

    def posch(raw):
        return {'tip': 'maska', 'sha256': hashlib.sha256(raw).hexdigest(), 'itog': 'ok', 'w': 8, 'h': 6, 'png': ''}
    monkeypatch.setattr(MC, '_posch', posch)
    import contextlib
    for potok, ozhid in ((tar, 2), (io.BytesIO(chuzhoj.getvalue()), 0)):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert MC.uzel(io.BytesIO(potok) if isinstance(potok, bytes) else potok) == 0
        otv = MC.razobrat(buf.getvalue())
        assert otv[0] == {'tip': 'otpechatok', 'otpechatok': OTP}
        assert sum(d.get('itog') == 'ok' and d['otpechatok'] == OTP for d in otv) == ozhid
        if not ozhid:
            assert otv[1]['itog'] == 'moved'
    monkeypatch.setattr(MC, 'otpechatok_vesov', lambda: None)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert MC.uzel(io.BytesIO(tar)) == 3                                              # нет снимка весов — узел не считает ничего
    assert sha0 not in buf.getvalue()


def test_razobrat_tolko_stroki_cpu1():
    assert MC.razobrat('мусор\nCPU1 {битый\nCPU1 [1]\nCPU1 {"a": 1}\n') == [{'a': 1}]
