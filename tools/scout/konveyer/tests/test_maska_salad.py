"""Z497: режим «фото → маска» на Salad (`maska_salad` + `cutout_sync.mask_salad`). Без сети, без Salad, без видеокарты: запуск, контроль и сеть — подмены, фото — крошечные."""
import hashlib
import io
import json
import os
import sys

import pytest
from PIL import Image

from tools.scout.konveyer import maska_salad as MS

OTP = 'f' * 64


def _foto(n=0, size=(8, 6)):
    b = io.BytesIO()
    Image.new('RGB', size, (10 + n, 20, 30)).save(b, 'PNG')
    return b.getvalue()


def _pr(tmp_path, **kw):
    p = dict(MS.UMOLCHANIYA, vklyucheno=True, foto_v_zadanii=2, stop_file=str(tmp_path / 'stop'), schetchik_file=str(tmp_path / 'sch.json'), **kw)
    return p


@pytest.fixture(autouse=True)
def _chisto(monkeypatch):
    MS.MASKI.clear()
    monkeypatch.delenv('MASKA_SALAD', raising=False)
    monkeypatch.delenv('MASKA_SALAD_APPLY', raising=False)


def _uzel_otvet(out, fotki, otpechatok=OTP, itog='ok'):
    """Что положил бы узел: `<хеш>.png` (L) + `<хеш>.json`."""
    os.makedirs(out, exist_ok=True)
    for s, raw in fotki.items():
        w, h = Image.open(io.BytesIO(raw)).size
        if itog == 'ok':
            Image.new('L', (w, h), 255).save(os.path.join(out, s + '.png'))
        json.dump({'sha256': s, 'itog': itog, 'otpechatok': otpechatok}, open(os.path.join(out, s + '.json'), 'w'))


def _zadachi(n=3):
    raws = [_foto(i) for i in range(n)]
    shas = [hashlib.sha256(r).hexdigest() for r in raws]
    jobs = [(f'1:{i}', 'диван', f'http://x/{i}.png', shas[i]) for i in range(n)] + [('1:dup', 'диван', 'http://x/0.png', shas[0])]   # два товара — одно фото
    return dict(zip(shas, raws)), jobs


def _zapusk(fotki, calls, **kw):
    def z(spec_put, out, p, cap):
        calls.append((spec_put, cap))
        _uzel_otvet(os.path.join(out, 'maski', 'm0000'), fotki, **kw)
        return 0
    return z


def test_pravila_vykl_po_umolchaniyu_i_ne_myagche_granic(tmp_path):
    assert MS.pravila(str(tmp_path / 'net.json'))['vklyucheno'] is False
    (tmp_path / 'bit.json').write_text('{', encoding='utf-8')
    assert MS.pravila(str(tmp_path / 'bit.json'))['vklyucheno'] is False
    for plokho in ({'potolok_shag_usd': 0.6}, {'potolok_slot_usd': 1.5}, {'net_mashiny_min': 31}, {'mashin': 2}, {'tarif': 'high'}, {'foto_v_zadanii': 'много'}):
        (tmp_path / 'r.json').write_text(json.dumps({'vklyucheno': True, **plokho}), encoding='utf-8')
        assert MS.pravila(str(tmp_path / 'r.json'))['vklyucheno'] is False, plokho          # мягче границы кода → всё по умолчанию, то есть выключено
    (tmp_path / 'r.json').write_text(json.dumps({'vklyucheno': True, 'potolok_shag_usd': 0.3}), encoding='utf-8')
    p = MS.pravila(str(tmp_path / 'r.json'))
    assert MS.vklyucheno(p) and p['potolok_shag_usd'] == 0.3


def test_rubilnik_v_repo_vykl_i_env_gasit():
    assert MS.pravila()['vklyucheno'] is False and not MS.vklyucheno(MS.pravila())          # файл правил репозитория: выключено
    assert MS.vklyucheno(dict(MS.UMOLCHANIYA, vklyucheno=True)) is True
    os.environ['MASKA_SALAD'] = '0'
    try:
        assert not MS.vklyucheno(dict(MS.UMOLCHANIYA, vklyucheno=True))
    finally:
        del os.environ['MASKA_SALAD']


def test_vykl_ili_stop_fajl_nichego_ne_zapuskaet(tmp_path):
    fotki, jobs = _zadachi()
    calls = []
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, calls), dict(_pr(tmp_path), vklyucheno=False))
    assert gotovo == [] and 'выключен' in why and not calls
    p = _pr(tmp_path)
    MS.stop_postavit(p, 'тест')
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, calls), p)
    assert gotovo == [] and 'stop-файл' in why and not calls and not os.path.exists(tmp_path / 'w')


def test_paket_odna_mashina_zadanie_i_maski(tmp_path):
    fotki, jobs = _zadachi()
    calls = []
    p = _pr(tmp_path)
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc123', OTP, _zapusk(fotki, calls), p, kontrol=lambda d: os.makedirs(d, exist_ok=True))
    assert why is None and len(gotovo) == 4 and len(calls) == 1 and calls[0][1] == 0.5          # один запуск, потолок шага 0,5
    spec = json.load(open(tmp_path / 'w' / 'spec.json'))
    assert spec['procs'] == 1 and spec['sha'] == 'abc123' and spec['control'] == 'kontrol'
    zad = [j for j in spec['jobs'] if j['id'] != 'kontrol']
    assert [len(j['data']['fotki']) for j in zad] == [2, 1]                                     # 3 разных фото (дубль не считается), по 2 в задании
    assert all(j['data']['gpu'] for j in zad) and spec['cmd'][-3:] == ['{chto}', '{data}', '{kuda}']
    assert set(MS.MASKI) == set(fotki)


def test_chuzhoj_otpechatok_i_otkaz_uzla_maski_ne_dayut(tmp_path):
    fotki, jobs = _zadachi()
    for kw in ({'otpechatok': 'a' * 64}, {'itog': 'sboj'}, {'itog': 'moved'}):
        MS.MASKI.clear()
        gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, [], **kw), _pr(tmp_path, otkazov_podryad_max=99), slot=str(kw))
        assert gotovo == [] and 'масок Salad нет' in why and not MS.MASKI, kw


def test_schetchik_otkazov_podryad_stavit_stop(tmp_path):
    fotki, jobs = _zadachi()
    p = _pr(tmp_path, otkazov_podryad_max=3)
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, [], itog='sboj'), p)
    assert gotovo == [] and MS.schetchik(p)['podryad'] == 3 and MS.stop_est(p)                  # 3 разных фото без маски подряд = порог
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w2'), 'abc', OTP, _zapusk(fotki, [], itog='ok'), p)
    assert gotovo == [] and 'stop-файл' in why                                                  # дальше — только человек снимает stop-файл
    MS.MASKI.clear()
    os.remove(tmp_path / 'stop')
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w3'), 'abc', OTP, _zapusk(fotki, [], itog='ok'), p)
    assert why is None and MS.schetchik(p)['podryad'] == 0                                      # удачные фото счётчик обнуляют


def _zapusk_ne_zapustilsya(calls, kod=3):
    """Сторож отказал ДО запуска узла (случай Z1637): код ≠ 0, ответов узла нет вовсе."""
    def z(spec_put, out, p, cap):
        calls.append(kod)
        return kod
    return z


def _zapusk_chast(fotki, otvechennye, calls, itog='sboj'):
    """Узел запущен, ответил по части фото (`otvechennye` — сколько первых), по остальным ответа нет."""
    def z(spec_put, out, p, cap):
        calls.append(0)
        _uzel_otvet(os.path.join(out, 'maski', 'm0000'), dict(list(fotki.items())[:otvechennye]), itog=itog)
        return 0
    return z


def test_z1648_uzel_ne_zapuskalsya_ne_otkaz_foto_stop_ne_stavitsya(tmp_path):
    fotki, jobs = _zadachi(10)
    p = _pr(tmp_path, otkazov_podryad_max=10, potolok_slot_usd=5.0)       # потолок слота тут не предмет (не запущенный шаг тоже учитывается как трата — консервативно)
    calls = []
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk_ne_zapustilsya(calls), p)
    s = MS.schetchik(p)
    assert gotovo == [] and calls == [3]
    assert not MS.stop_est(p) and s['podryad'] == 0 and s['vsego_otkazov'] == 0                 # 10 «узел не запускался» → stop-файла нет
    assert s['ne_zapuskalsya'] == 10 and 'не запускался' in s['prichina_ne_zapuska'] and 'код 3' in s['prichina_ne_zapuska']
    assert 'не запускался' in why and 'stop-файл не ставлю' in why                              # причина — строкой, не «10 отказов фото»
    for _ in range(3):                                                                          # и дальше: сколько ни отклоняй запуск — отказами фото это не становится
        MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk_ne_zapustilsya(calls), p, slot='s')
    assert not MS.stop_est(p) and MS.schetchik(p)['podryad'] == 0


def test_z1648_nastoyashchie_otkazy_foto_ot_zapushchennogo_uzla_stavyat_stop(tmp_path):
    fotki, jobs = _zadachi(10)
    p = _pr(tmp_path, otkazov_podryad_max=10, potolok_slot_usd=5.0)       # потолок слота тут не предмет (не запущенный шаг тоже учитывается как трата — консервативно)
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk_chast(fotki, 10, []), p)
    assert gotovo == [] and MS.schetchik(p)['podryad'] == 10 and MS.stop_est(p)                 # 10 настоящих отказов фото → stop-файл, как было
    assert 'отказов подряд 10' in why and 'ne_zapuskalsya' not in MS.schetchik(p)


def test_z1648_smes_5_otkazov_i_5_ne_zapusk_stop_ne_stavitsya(tmp_path):
    fotki, jobs = _zadachi(10)
    p = _pr(tmp_path, otkazov_podryad_max=10, potolok_slot_usd=5.0)       # потолок слота тут не предмет (не запущенный шаг тоже учитывается как трата — консервативно)
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk_chast(fotki, 5, []), p)        # по 5 узел ответил отказом, по 5 — молчание
    s = MS.schetchik(p)
    assert gotovo == [] and not MS.stop_est(p) and s['podryad'] == 5 and s['ne_zapuskalsya'] == 5 and s['vsego_otkazov'] == 5
    assert 'отказов подряд 5' in why and 'не запускался' in why


def test_z1648_ne_zapusk_seriyu_ne_obryvaet_i_ne_prodlevaet(tmp_path):
    fotki, jobs = _zadachi(10)
    p = _pr(tmp_path, otkazov_podryad_max=10, potolok_slot_usd=5.0)       # потолок слота тут не предмет (не запущенный шаг тоже учитывается как трата — консервативно)
    MS.podgotovit(jobs, str(tmp_path / 'w1'), 'abc', OTP, _zapusk_chast(fotki, 5, []), p, slot='s')      # 5 настоящих отказов
    MS.podgotovit(jobs, str(tmp_path / 'w2'), 'abc', OTP, _zapusk_ne_zapustilsya([]), p, slot='s')       # запуск отклонён: серия 5 как была
    assert MS.schetchik(p)['podryad'] == 5 and not MS.stop_est(p)
    MS.podgotovit(jobs, str(tmp_path / 'w3'), 'abc', OTP, _zapusk_chast(fotki, 5, []), p, slot='s')      # ещё 5 настоящих → 10 подряд
    assert MS.schetchik(p)['podryad'] == 10 and MS.stop_est(p)


def test_z1648_otvety_uzla_tolko_json_s_hashem(tmp_path):
    out = tmp_path / 'o' / 'm'
    os.makedirs(out)
    (out / ('a' * 64 + '.json')).write_text(json.dumps({'sha256': 'a' * 64, 'itog': 'sboj'}), encoding='utf-8')
    (out / 'spec.json').write_text(json.dumps({'sha256': 'b' * 64}), encoding='utf-8')
    (out / 'kontrol.json').write_text(json.dumps({'sha256': 'c' * 64}), encoding='utf-8')
    (out / 'bit.json').write_text('{', encoding='utf-8')
    (out / 'bez.json').write_text(json.dumps({'itog': 'ok'}), encoding='utf-8')
    assert MS.otvety_uzla(str(tmp_path / 'o')) == {'a' * 64} and MS.otvety_uzla(str(tmp_path / 'net')) == set()


def test_potolok_slota(tmp_path):
    fotki, jobs = _zadachi()
    p = _pr(tmp_path, otkazov_podryad_max=99)
    calls = []
    for _ in range(2):                                                                          # 2 × 0,5 = 1,0 долл. — потолок слота
        MS.MASKI.clear()
        assert MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, calls), p, slot='s1')[1] is None
    MS.MASKI.clear()
    gotovo, why = MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, calls), p, slot='s1')
    assert gotovo == [] and 'потолок слота' in why and len(calls) == 2
    assert MS.podgotovit(jobs, str(tmp_path / 'w'), 'abc', OTP, _zapusk(fotki, calls), p, slot='s2')[1] is None      # новый слот — счёт заново


def _svoi_pravila(monkeypatch, tmp_path):
    """Правила и stop-файл — во временной папке: настоящий stop-файл машины тесту не помеха."""
    json.dump({'vklyucheno': True, 'stop_file': str(tmp_path / 'stop'), 'schetchik_file': str(tmp_path / 'sch.json')}, open(tmp_path / 'r.json', 'w'))
    monkeypatch.setenv('MASKA_SALAD_RULES', str(tmp_path / 'r.json'))


def test_maska_rgba_kak_u_fal_i_otkazy(monkeypatch, tmp_path):
    _svoi_pravila(monkeypatch, tmp_path)
    raw = _foto(5)
    sha = hashlib.sha256(raw).hexdigest()
    _uzel_otvet(str(tmp_path / 'o'), {sha: raw})
    Image.new('L', (4, 3), 128).save(tmp_path / 'o' / (sha + '.png'))                            # маска другого размера → подгоняется к фото, как net.resize в cutout_sync.one
    MS.MASKI[sha] = str(tmp_path / 'o' / (sha + '.png'))
    out = MS.maska(raw)
    assert out.mode == 'RGBA' and out.size == (8, 6) and out.getpixel((0, 0)) == (15, 20, 30, 128)
    with pytest.raises(MS.MaskaNeDoshla):
        MS.maska(_foto(9))
    MS.stop_postavit(MS.pravila(), 'тест')
    with pytest.raises(MS.Stop):
        MS.maska(raw)


def test_zapusk_recount_suho_bez_apply_i_s_apply(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(MS.subprocess, 'run', lambda argv, check: seen.append(argv) or type('R', (), {'returncode': 0})())
    p = dict(MS.UMOLCHANIYA, obraz='ghcr.io/x@sha256:' + 'a' * 64)
    MS.zapusk_recount('s.json', 'out', p, 0.5)
    assert '--apply' not in seen[0] and seen[0][seen[0].index('--groups') + 1] == '1' and seen[0][seen[0].index('--cap') + 1] == '0.5' and 'vyrezka_gpu' in seen[0]
    monkeypatch.setenv('MASKA_SALAD_APPLY', '1')
    MS.zapusk_recount('s.json', 'out', dict(p, obraz=''), 0.5)
    assert '--apply' not in seen[1]                                                              # без образа по digest платного нет
    MS.zapusk_recount('s.json', 'out', p, 0.5)
    assert '--apply' in seen[2] and '--image' in seen[2]


def test_uzel_kachaet_sveryaet_sha_i_pishet_maski(monkeypatch, tmp_path):
    import cutout_one as CO1
    import vyrezka_salad as VS
    raw = _foto(1)
    sha = hashlib.sha256(raw).hexdigest()
    bad = hashlib.sha256(b'x').hexdigest()
    kuda = str(tmp_path / 'k')
    (tmp_path / 'd.json').write_text(json.dumps({'kuda': kuda, 'fotki': [{'sha256': sha, 'url': 'http://a/1'}, {'sha256': bad, 'url': 'http://a/1'}, {'sha256': 'e' * 64, 'url': 'http://a/err'}]}))
    monkeypatch.setattr(VS, 'postavit', lambda gpu: 1.5)
    monkeypatch.setattr(VS, 'na_karte', lambda: None)

    def mask_net(img):
        out = img.convert('RGBA')
        out.putalpha(Image.new('L', img.size, 200))
        return out, 'birefnet-full-gpu-fp32', OTP
    monkeypatch.setattr(CO1, 'mask_net', mask_net)

    class Otvet:
        def __init__(self, b):
            self.b = b

        def read(self):
            return self.b

    def urlopen(req, timeout):
        if req.full_url.endswith('err'):
            raise OSError('нет сети')
        return Otvet(raw)
    monkeypatch.setattr(MS.urllib.request, 'urlopen', urlopen)
    assert MS.uzel(str(tmp_path / 'd.json')) == 0
    r = {s: json.load(open(os.path.join(kuda, s + '.json'))) for s in (sha, bad, 'e' * 64)}
    assert r[sha]['itog'] == 'ok' and r[sha]['otpechatok'] == OTP and Image.open(os.path.join(kuda, sha + '.png')).mode == 'L'
    assert r[bad]['itog'] == 'moved' and not os.path.exists(os.path.join(kuda, bad + '.png'))
    assert r['e' * 64]['itog'] == 'sboj' and 'OSError' in r['e' * 64]['pochemu']
    assert MS.svesti(kuda, OTP) == 1 and set(MS.MASKI) == {sha}                                  # дальше принимает только годное
    MS.MASKI.clear()
    assert MS.svesti(kuda, 'a' * 64) == 0


def test_cutout_sync_mask_salad_podklyuchen(monkeypatch, tmp_path):
    _svoi_pravila(monkeypatch, tmp_path)
    sys.path.insert(0, MS.SCOUT)
    import cutout_sync as CS
    assert CS.BACKENDS['salad'] is CS.mask_salad and CS.BACKEND == 'fal'                       # по умолчанию остаётся fal
    ms = CS._ms()                                                                               # cutout_sync грузит модуль по короткому имени — тот же объект берём у него
    ms.MASKI.clear()
    raw = _foto(2)
    with pytest.raises(ms.MaskaNeDoshla):
        CS.mask_salad(raw)
    sha = hashlib.sha256(raw).hexdigest()
    _uzel_otvet(str(tmp_path), {sha: raw})
    ms.MASKI[sha] = str(tmp_path / (sha + '.png'))
    assert CS.mask_salad(raw).mode == 'RGBA'
    ms.stop_postavit(ms.pravila(), 'тест')
    with pytest.raises(CS.FatalBackend):                                                         # stop-файл останавливает весь прогон, а не считается отказом одного фото
        CS.mask_salad(raw)
