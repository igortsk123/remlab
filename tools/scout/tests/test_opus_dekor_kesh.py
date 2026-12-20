"""Проверка плиток тура: пул и файловый кэш (T-20261219-tur-za-11-min, замер 20.12: 181 HEAD подряд = 45 с из 100 с сборки мебели). Без сети.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_dekor_kesh.py -q"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_dekor as ODK  # noqa: E402
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_opus_mebel_tur import CFG  # noqa: E402

H1, H2, H3 = 'img/' + '0' * 15 + '1.jpg', 'img/' + '0' * 15 + '2.jpg', 'img/' + '0' * 15 + '3.jpg'


class Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def seti(monkeypatch, tmp_path):
    """Чистая память и файл кэша во временной папке; `urlopen` подменён: ответ по таблице `otvet` (имя → True/404/500/'oserror'), вызовы — в `calls`."""
    monkeypatch.delenv('OPUS_DEKOR_IMG_CHECK', raising=False)
    monkeypatch.setenv('OPUS_DEKOR_PROD_CACHE', str(tmp_path / 'na-prode.json'))
    monkeypatch.setenv('OPUS_DEKOR_ART_CACHE', str(tmp_path / 'art.json'))
    monkeypatch.setattr(ODK, '_PUBLISHED', {})
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})
    monkeypatch.setattr(ODK, '_PROD_DISK', ODK._DiskCache(ODK._prod_cache_path))
    monkeypatch.setattr(ODK, '_ART_DISK', ODK._DiskCache(ODK._art_cache_path))
    st = type('S', (), {'calls': [], 'otvet': {}, 'lock': threading.Lock(), 'live': 0, 'peak': 0, 'sleep': 0.0})()

    def fake(req, timeout=0):
        with st.lock:
            st.calls.append(req.full_url)
            st.live += 1
            st.peak = max(st.peak, st.live)
        try:
            if st.sleep:
                time.sleep(st.sleep)
            o = st.otvet.get(req.full_url.split('/demo/')[-1], True)
            if o is True:
                return Resp()
            if o == 'oserror':
                raise urllib.error.URLError('нет сети')
            raise urllib.error.HTTPError(req.full_url, o, 'x', None, None)
        finally:
            with st.lock:
                st.live -= 1
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    st.path = tmp_path / 'na-prode.json'

    def novyj_process():
        monkeypatch.setattr(ODK, '_PUBLISHED', {})
        monkeypatch.setattr(ODK, '_PROD_DISK', ODK._DiskCache(ODK._prod_cache_path))
    st.novyj_process = novyj_process
    return st


def test_lezhit_pomnitsya_v_faile_navsegda_dlya_imyon_heshej(seti, monkeypatch):
    assert ODK.na_prode(H1) is True and len(seti.calls) == 1
    seti.novyj_process()                                                         # следующее задание: память пуста, файл есть
    assert ODK.na_prode(H1) is True and len(seti.calls) == 1                     # без сети
    monkeypatch.setattr(ODK.time, 'time', lambda: time.time() + 10 * 24 * 3600)  # через 10 суток — всё равно «лежит»
    seti.novyj_process()
    assert ODK.na_prode(H1) is True and len(seti.calls) == 1


def test_net_pomnitsya_10_minut_potom_sprashivaem_snova(seti, monkeypatch):
    seti.otvet[H2] = 404
    assert ODK.na_prode(H2) is False and len(seti.calls) == 1
    seti.novyj_process()
    assert ODK.na_prode(H2) is False and len(seti.calls) == 1                    # в пределах 10 минут — из файла
    seti.otvet[H2] = True                                                         # ночная выкладка донесла плитку
    real = time.time
    monkeypatch.setattr(ODK.time, 'time', lambda: real() + ODK.PROD_NO_TTL_S + 5)
    seti.novyj_process()
    assert ODK.na_prode(H2) is True and len(seti.calls) == 2                      # срок вышел — спросили заново


def test_ne_hesh_v_fail_ne_pishem(seti):
    assert ODK.na_prode('img/ok.jpg') is True and ODK.na_prode('img/' + '0' * 16 + '-v2.jpg') is True
    assert not seti.path.exists()                                                # имена не-хеши — только память процесса
    seti.novyj_process()
    assert ODK.na_prode('img/ok.jpg') is True and len(seti.calls) == 3


@pytest.mark.parametrize('otvet', ['oserror', 500, 502])
def test_set_upala_ne_lezhit_i_ne_pishetsya(seti, otvet):
    seti.otvet[H3] = otvet
    assert ODK.na_prode(H3) is False                                             # как раньше: чёрной картины лучше не ставить
    assert not seti.path.exists() or H3 not in json.loads(seti.path.read_text())['v1']
    seti.novyj_process()
    seti.otvet[H3] = True
    assert ODK.na_prode(H3) is True                                              # сбой не запомнился — спросили заново


def test_prefetch_pul_ne_bolshe_16_i_dalshe_iz_pamyati(seti):
    imgs = [f'img/{i:016x}.jpg' for i in range(60)]
    seti.sleep = 0.02
    seti.otvet[imgs[5]] = 404
    ODK.prefetch(imgs)
    assert len(seti.calls) == 60 and 2 <= seti.peak <= ODK.POOL_MAX == 16, (len(seti.calls), seti.peak)
    n = len(seti.calls)
    assert [ODK.na_prode(i) for i in imgs] == [i != imgs[5] for i in imgs] and len(seti.calls) == n
    seti.novyj_process()                                                         # и из файла — без сети
    ODK.prefetch(imgs)
    assert [ODK.na_prode(i) for i in imgs] == [i != imgs[5] for i in imgs] and len(seti.calls) == n


def test_prefetch_sboj_seti_ne_lezhit(seti):
    imgs = [f'img/{i:016x}.jpg' for i in range(6)]
    for i in imgs[:3]:
        seti.otvet[i] = 'oserror'
    ODK.prefetch(imgs)
    assert [ODK.na_prode(i) for i in imgs] == [False] * 3 + [True] * 3
    disk = json.loads(seti.path.read_text())['v1']
    assert set(disk) == set(imgs[3:])                                            # сбои в файл не попали


def test_prefetch_pri_proverke_vyklyuchen(seti, monkeypatch):
    monkeypatch.setenv('OPUS_DEKOR_IMG_CHECK', '0')
    ODK.prefetch([f'img/{i:016x}.jpg' for i in range(5)])
    assert seti.calls == [] and ODK.na_prode(H1) is True


def test_dva_zadaniya_ne_teryayut_zapisi_drug_druga(seti):
    a, b = ODK._DiskCache(ODK._prod_cache_path), ODK._DiskCache(ODK._prod_cache_path)
    a.get('x'), b.get('x')                                                       # оба прочитали пустой файл
    a.put(H1, True)
    b.put(H2, False)
    ths = [threading.Thread(target=c.flush, args=(ODK._prod_keep,)) for c in (a, b)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert set(json.loads(seti.path.read_text())['v1']) == {H1, H2}
    assert not [p for p in os.listdir(seti.path.parent) if p.endswith('.tmp')]


def test_bityj_fail_kesha_ne_lomaet(seti):
    seti.path.write_text('{"v1": [1, 2', encoding='utf-8')
    assert ODK.na_prode(H1) is True                                              # как будто кэша нет
    assert json.loads(seti.path.read_text())['v1'][H1][0] is True                # и починился при записи


def test_bez_fajla_kesha_rabotaet_kak_ranshe(seti, monkeypatch):
    monkeypatch.setenv('OPUS_DEKOR_PROD_CACHE', '')
    monkeypatch.setattr(ODK, '_PROD_DISK', ODK._DiskCache(ODK._prod_cache_path))
    assert ODK.na_prode(H1) is True and ODK.na_prode(H1) is True and len(seti.calls) == 1


# ——— вердикт «на полотне есть рисунок»

def _kartiny(monkeypatch, tmp_path, rows, calls):
    import flat215_demo as FD
    import wall_art as WA
    for _, _, _, _, _, ph in rows:
        (tmp_path / 'img').mkdir(exist_ok=True)
        if not (tmp_path / 'img' / (ph + '.jpg')).exists():
            (tmp_path / 'img' / (ph + '.jpg')).write_bytes(b'x')
    monkeypatch.setattr(FD, 'OUT', str(tmp_path))
    monkeypatch.setattr(TB, 'demo_img', lambda url: f'img/{url}.jpg')
    monkeypatch.setattr(WA, 'art_stats', lambda path, p, r: calls.append(path) or {'p': os.path.basename(path), 'w': p['w']})
    monkeypatch.setattr(WA, 'has_content', lambda m, r=None: m['p'] != 'e.jpg' and m['w'] >= 30)      # узкая картина (< 30 см) — рисунка на полотне нет
    return ODK._kartiny(lambda sql: rows)


def test_odna_plitka_raznye_proporcii_raznye_verdikty(seti, monkeypatch, tmp_path):
    uzkaya_potom_shirokaya = [['9', 'a', 'А', '10', '80', 'a'], ['9', 'b', 'Б', '60', '80', 'a']]
    calls = []
    assert [k['eid'] for k in _kartiny(monkeypatch, tmp_path, uzkaya_potom_shirokaya, calls)] == ['b'] and len(calls) == 2
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})                                 # и в другом порядке — вердикт первого товара не достаётся второму
    assert [k['eid'] for k in _kartiny(monkeypatch, tmp_path, uzkaya_potom_shirokaya[::-1], calls)] == ['b']


def test_klyuch_verdikta_ot_togo_fajla_chto_razbiraet_art_stats(seti, monkeypatch, tmp_path):
    import wall_art as WA
    (tmp_path / 'img').mkdir(exist_ok=True)
    tile, big = tmp_path / 'img' / 'p.jpg', tmp_path / 'img' / 'p-l.jpg'
    tile.write_bytes(b'x')
    k0 = ODK._art_key('img/p.jpg', 60, 80, {'a': 1}, str(tile))
    assert k0 and WA.art_source(str(tile)) == str(tile)
    big.write_bytes(b'big')                                                  # появилась крупная копия — art_stats берёт её, ключ другой
    k1 = ODK._art_key('img/p.jpg', 60, 80, {'a': 1}, str(tile))
    assert WA.art_source(str(tile)) == str(big) and k1 != k0 and 'p-l.jpg' in k1
    big.write_bytes(b'big2')                                          # крупную подменили (плитка та же) — ключ меняется
    assert ODK._art_key('img/p.jpg', 60, 80, {'a': 1}, str(tile)) != k1
    k2 = ODK._art_key('img/p.jpg', 60, 80, {'a': 1}, str(tile))
    tile.write_bytes(b'xx')                                                      # плитка — запасной разбор, тоже в ключе
    assert ODK._art_key('img/p.jpg', 60, 80, {'a': 1}, str(tile)) != k2


def test_slijanie_est_silnee_net(seti, tmp_path):
    p = tmp_path / 'sl.json'

    def mk():
        return ODK._DiskCache(lambda: str(p))
    a, b = mk(), mk()
    a.put('k', True), a.put('z', False), b.put('k', False), b.put('z', False)       # два задания, один ключ: «есть» → потом «нет»
    a.flush()
    t_z = json.loads(p.read_text())['v1']['z'][1]
    b.flush()
    got = json.loads(p.read_text())['v1']
    assert got['k'][0] is True and got['z'][0] is False                         # «нет» не затёрло «есть»; «нет» по «нет» — обновилось
    assert b.get('k')[0] is True                                                # и сам процесс видит итог, не свой «нет»
    c, d = mk(), mk()
    c.put('n', False), d.put('n', True)                                         # «нет» → потом «есть»: «есть» побеждает
    c.flush(), d.flush()
    assert json.loads(p.read_text())['v1']['n'][0] is True
    e = mk()
    e.put('n', False)
    e.flush()
    assert json.loads(p.read_text())['v1']['n'][0] is True and t_z


def test_verdikt_risunka_pomnitsya_v_faile_i_menyaetsya_s_razmerom(seti, monkeypatch, tmp_path):
    rows = [['9', 'a', 'А', '60', '80', 'a'], ['9', 'b', 'Б', '60', '80', 'e']]
    calls = []
    got1 = _kartiny(monkeypatch, tmp_path, rows, calls)
    assert [k['eid'] for k in got1] == ['a'] and len(calls) == 2
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})
    monkeypatch.setattr(ODK, '_ART_DISK', ODK._DiskCache(ODK._art_cache_path))
    got2 = _kartiny(monkeypatch, tmp_path, rows, calls)
    assert got2 == got1 and len(calls) == 2                                      # те же плитки — разбор картинок не повторился
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})
    monkeypatch.setattr(ODK, '_ART_DISK', ODK._DiskCache(ODK._art_cache_path))
    _kartiny(monkeypatch, tmp_path, [['9', 'a', 'А', '61', '80', 'a']], calls)
    assert len(calls) == 3                                                       # размер товара другой — ключ другой, считаем заново
    monkeypatch.setattr(ODK, '_ART_VERDICT', {})
    monkeypatch.setattr(ODK, '_ART_DISK', ODK._DiskCache(ODK._art_cache_path))
    (tmp_path / 'img' / 'a.jpg').write_bytes(b'xx')                              # файл плитки подменили — тоже заново
    _kartiny(monkeypatch, tmp_path, rows[:1], calls)
    assert len(calls) == 4


def test_ploskie_sbornik_toj_zhe_vyhod_holodnyj_i_tyoplyj_kesh(seti, monkeypatch):
    import rug_kids
    monkeypatch.setattr(rug_kids, 'is_kids_rug', lambda img: False)
    monkeypatch.setattr(TB, 'demo_img', lambda url: f'img/{int(url):016x}.jpg')
    rows = [((('1', str(n), 'Ковёр ' + str(n), '200', '140', None, str(n), None, None)), 'products') for n in range(1, 31)]
    seti.otvet[f'img/{7:016x}.jpg'] = 404
    seti.sleep = 0.01
    холодный = O._ploskie('ковёр', rows, CFG)
    assert len(seti.calls) == 30 and seti.peak > 1 and len(холодный) == 29
    seti.novyj_process()
    n = len(seti.calls)
    тёплый = O._ploskie('ковёр', rows, CFG)
    assert json.dumps(тёплый, sort_keys=True) == json.dumps(холодный, sort_keys=True) and len(seti.calls) == n   # без сети, тот же выход


# ——— оборванная строка ответа каталога (20.12, тур eULbx: «expected 7, got 3» — декор не загрузился совсем)

def test_rows_oborvannaya_stroka_povtor_odin_raz():
    otvety = [[['1', 'a', 'Люстра'], ['1', 'b', 'Х', '1', '2', '3', None]], [['1', 'a', 'Люстра', '1', '2', '3', None], ['1', 'b', 'Х', '1', '2', '3', None]]]
    calls = []

    def fetch(sql):
        calls.append(sql)
        return otvety[len(calls) - 1]
    got = ODK._rows(fetch, 'select 1', 7)
    assert len(calls) == 2 and [r[1] for r in got] == ['a', 'b'] and all(len(r) == 7 for r in got)


def test_rows_stabilno_oborvannaya_otkaz_s_primerom_a_ne_bezymyannyj_valueerror():
    def fetch(sql):
        return [['1', 'a', 'Люстра'], ['1', 'b', 'Х', '1', '2', '3', None]]
    with pytest.raises(RuntimeError, match=r'не из 7 полей \(1 из 2\).*Люстра'):
        ODK._rows(fetch, 'select 1', 7)


def test_rows_celye_stroki_odin_zapros():
    calls = []
    rows = [['1', 'a', 'Х', '1', '2']]
    assert ODK._rows(lambda sql: calls.append(sql) or rows, 'q', 5) == rows and len(calls) == 1
    assert ODK._rows(lambda sql: [], 'q', 5) == []


def test_load_kandidaty_perezaprashivaet_oborvannuyu_stroku(monkeypatch):
    shirina = {'люстра': 7, 'лампа': 7, 'ваза': 7}
    seen = {}

    def fetch(sql):
        for role, n in shirina.items():
            if f"cat_role = '{role}'" in sql:
                seen[role] = seen.get(role, 0) + 1
                return [['1', 'a', 'Х']] if seen[role] == 1 else []
        return []
    monkeypatch.setattr(ODK, '_kartiny', lambda f: [])
    got = ODK.load_kandidaty(fetch=fetch, model=lambda it: (None, 'нет'))
    assert seen == {'люстра': 2, 'лампа': 2, 'ваза': 2} and got['люстра'] == []


def test_ploskie_s_chuzhim_foto_ne_trogaet_set(seti, monkeypatch):
    import rug_kids
    monkeypatch.setattr(rug_kids, 'is_kids_rug', lambda img: False)
    rows = [((('1', 'a', 'Ковёр', '200', '140', None, 'u', None, None)), 'products')]
    got = O._ploskie('ковёр', rows, CFG, foto=lambda sid, url: 'img/свой.jpg')
    assert got and got[0]['foto'] == 'img/свой.jpg' and seti.calls == []
