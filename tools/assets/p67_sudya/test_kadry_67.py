"""Тесты kadry_67.py (Z4438, кадры для зрячего судьи): разбор входа и индекса, условия камеры, склейка, статусы. Без рендера и без node — съёмка подменена.
Номера товаров — только здесь (в коде скрипта их нет)."""
import hashlib
import json
import os
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kadry_67 as K  # noqa: E402

SHA = 'a' * 64


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def zapisat(put, b: bytes):
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_bytes(b)
    return str(put)


def tabl(tmp_path, stroki):
    """manifest-67-baza.tsv: шапка + строки (n, колонка 14)."""
    t = ['n\t' + '\t'.join(f'к{i}' for i in range(2, 17))]
    for n, kol in stroki:
        t.append(str(n) + '\t' + '\t'.join(['x'] * 12) + '\t' + kol + '\tx\tx')
    p = tmp_path / 'baza.tsv'
    p.write_text('\n'.join(t) + '\n', encoding='utf-8')
    return str(p)


def manif(tmp_path, zapisi):
    """manifest-67.json: [(n, название, путь фото, sha256 фото)]."""
    m = [{'n': n, 'nazvanie': nz, 'versii': [{'stage': 'foto_magazina', 'path': p, 'sha256': s}]} for n, nz, p, s in zapisi]
    p = tmp_path / 'man.json'
    p.write_text(json.dumps(m), encoding='utf-8')
    return str(p)


def mir(tmp_path, n=5, glb=b'GLB-DATA', foto=b'PNG-DATA'):
    g = zapisat(tmp_path / f'in/g{n}.glb', glb)
    f = zapisat(tmp_path / f'in/f{n}.png', foto)
    return g, f, f'istochnik:{len(glb)}:{sha(glb)[:16]}:{g}', sha(foto)


# ── колонка входа и таблица ──────────────────────────────────────────────────────────────────────────────────────────
def test_kolonka_imya_istochnika_s_dvoetochiem():
    r = K.razobrat_kolonku('podmena:podmena.tsv.pered-otkatom-1430:866972:9414fcc34ae58a3c:/x/y/n01.glb')
    assert r == {'istochnik': 'podmena:podmena.tsv.pered-otkatom-1430', 'bajt': 866972, 'sha16': '9414fcc34ae58a3c', 'put': '/x/y/n01.glb'}


@pytest.mark.parametrize('kol', ['', 'a:1:abc:/p', 'a:x:9414fcc34ae58a3c:/p', 'a:1:9414fcc34ae58a3c:rel/p', ':1:9414fcc34ae58a3c:/p', 'a:1:9414FCC34AE58A3C:/p'])
def test_kolonka_plohaya(kol):
    with pytest.raises(K.KadryError):
        K.razobrat_kolonku(kol)


def test_tablica_shapka_propushchena_dubl_i_korotkaya_stroka(tmp_path):
    kol = 'i:1:' + '0' * 16 + ':/p'
    assert list(K.chitat_tablicu(tabl(tmp_path, [(3, kol), (1, kol)]))) == [3, 1]
    with pytest.raises(K.KadryError, match='дважды'):
        K.chitat_tablicu(tabl(tmp_path, [(3, kol), (3, kol)]))
    korotkaya = tmp_path / 'k.tsv'
    korotkaya.write_text('1\ta\tb\n', encoding='utf-8')
    with pytest.raises(K.KadryError, match='колонок'):
        K.chitat_tablicu(str(korotkaya))
    pustaya = tmp_path / 'p.tsv'
    pustaya.write_text('n\tx\n', encoding='utf-8')
    with pytest.raises(K.KadryError, match='ни одной'):
        K.chitat_tablicu(str(pustaya))


# ── сборка входа ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_sobrat_vhod_ok_i_kazhdaya_prichina_otkaza(tmp_path):
    g5, f5, kol5, sf5 = mir(tmp_path, 5)
    g6, f6, kol6, sf6 = mir(tmp_path, 6)
    g7, f7, kol7, sf7 = mir(tmp_path, 7)
    g8, f8, kol8, sf8 = mir(tmp_path, 8)
    g9, f9, kol9, sf9 = mir(tmp_path, 9)
    kol6 = kol6.replace(sha(b'GLB-DATA')[:16], '0' * 16)                 # sha16 не тот
    kol7 = f'i:1:{sha(b"GLB-DATA")[:16]}:{tmp_path}/net-takogo.glb'        # файла нет
    t = tabl(tmp_path, [(5, kol5), (6, kol6), (7, kol7), (8, kol8), (9, kol9), (10, kol5)])
    m = manif(tmp_path, [(5, 'Стул', f5, sf5), (6, 'Б', f6, sf6), (7, 'В', f7, sf7), (8, 'Г', str(tmp_path / 'net.png'), sf8), (9, 'Д', f9, 'f' * 64)])
    tov, zam = K.sobrat_vhod(t, m)
    assert [x['n'] for x in tov] == [5]
    assert tov[0]['nazvanie'] == 'Стул' and tov[0]['glb_sha256'] == sha(b'GLB-DATA') and tov[0]['foto_sha256'] == sf5
    tekst = '\n'.join(zam)
    assert '6: sha16 таблицы' in tekst and '7: нет файла Было' in tekst and '8: нет фото' in tekst and '9: sha256 фото не совпал' in tekst
    assert '10: нет фото' in tekst                                           # в манифесте нет строки


def test_vhod_krug_zapis_razbor(tmp_path):
    g, f, kol, sf = mir(tmp_path, 5)
    tov, zam = K.sobrat_vhod(tabl(tmp_path, [(5, kol)]), manif(tmp_path, [(5, 'Стул', f, sf)]))
    assert not zam
    put = K.polozhit_vhod(tov, str(tmp_path / 'vh'))
    r = K.razobrat_vhod(open(put, encoding='utf-8').read())
    assert r[0]['glb'] == 'glb/n05.glb' and r[0]['foto'] == 'foto/n05.png'
    assert sha((tmp_path / 'vh' / r[0]['glb']).read_bytes()) == r[0]['glb_sha256']


def vhod_zapis(**kw):
    z = {'n': 1, 'nazvanie': 'x', 'glb': 'glb/n01.glb', 'glb_sha256': SHA, 'foto': 'foto/n01.png', 'foto_sha256': SHA, 'istochnik': 'i'}
    z.update(kw)
    return z


def vhod_tekst(*zapisi, **kw):
    d = {'versiya': 1, 'tovary': list(zapisi)}
    d.update(kw)
    return json.dumps(d)


def test_razobrat_vhod_prinimaet_pravilnoe():
    assert K.razobrat_vhod(vhod_tekst(vhod_zapis(), vhod_zapis(n=2)))[1]['n'] == 2


@pytest.mark.parametrize('tekst', [
    'не json',
    vhod_tekst(vhod_zapis(), versiya=2),
    json.dumps({'versiya': 1, 'tovary': []}),
    vhod_tekst(vhod_zapis(), vhod_zapis()),                                  # повтор номера
    vhod_tekst(vhod_zapis(n='1')),
    vhod_tekst(vhod_zapis(n=True)),
    vhod_tekst(vhod_zapis(glb_sha256='abc')),
    vhod_tekst(vhod_zapis(foto_sha256='A' * 64)),
    vhod_tekst(vhod_zapis(glb='/etc/passwd')),
    vhod_tekst(vhod_zapis(foto='../x.png')),
    vhod_tekst({**vhod_zapis(), 'lishnee': 1}),
    vhod_tekst({k: v for k, v in vhod_zapis().items() if k != 'istochnik'}),
])
def test_razobrat_vhod_otkazy(tekst):
    with pytest.raises(K.KadryError):
        K.razobrat_vhod(tekst)


# ── условия камеры и spec ────────────────────────────────────────────────────────────────────────────────────────────
def test_shest_vidov_obyazatelnye_sredi_nih_i_raznye():
    ids = [v['id'] for v in K.VIDY]
    assert ids == ['front', 'right', 'back', 'left', 'top', 'bottom'] and set(K.VIDY_OBYAZATELNYE) == {'back', 'bottom'} <= set(ids)
    assert len({(v['theta'], v['polar']) for v in K.VIDY}) == 6
    assert all(0 < v['polar'] < 180 for v in K.VIDY)


def test_usloviya_iz_receptov_razmer_768_bez_sluzhebnyh_klyuchej():
    u = K.usloviya()
    assert (u['viewer']['width'], u['viewer']['height']) == (768, 768) and K.KADR_PX == 768
    assert u['radius'].endswith('%') and not any(k.startswith('_') for k in u['libs']) and u['libs']
    assert u['light']['environment_image'] and u['chromium_args']
    with open(K.RECEPTY, encoding='utf-8') as f:
        fr = json.load(f)['frame_render']
    assert u['light'] == fr['light'] and u['radius'] == fr['camera']['radius']     # свет и радиус — те же, что у кадров этапа 08


def test_spec_odna_kamera_na_vid_ostalnoe_odinakovo():
    u = K.usloviya()
    sp = [K.build_spec(u, '/o', [('a', '/a.glb'), ('b', '/b.glb')], v) for v in K.VIDY]
    assert [s['orbit'].split()[2] for s in sp] == [u['radius']] * 6
    assert sp[2]['orbit'] == f'180deg 75deg {u["radius"]}' and sp[5]['orbit'] == f'0deg 165deg {u["radius"]}'
    assert all(s['light'] == sp[0]['light'] and s['viewer'] == sp[0]['viewer'] and s['libs'] == sp[0]['libs'] for s in sp)
    assert [v['tag'] for v in sp[0]['views']] == ['a', 'b'] and not any(v['transparent'] for v in sp[0]['views'])


# ── склейка ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_panel_prozrachnoe_foto_ne_chernoe():
    im = Image.new('RGBA', (100, 60), (0, 0, 0, 0))
    im.paste(Image.new('RGBA', (20, 20), (200, 0, 0, 255)), (40, 20))
    p = K.panel(im, 64)
    assert p.size == (64, 64) and p.getpixel((1, 1)) == (255, 255, 255) and p.getpixel((32, 32))[0] > 150 and p.getpixel((32, 32))[1] < 50
    assert p.getpixel((5, 32)) == (255, 255, 255)                              # прозрачный фон ВНУТРИ картинки (не поле панели) — белый, не чёрный


def test_polosa_i_list_razmery_i_pustaya_yachejka():
    foto, kadr = Image.new('RGB', (50, 80), 'red'), Image.new('RGB', (K.KADR_PX, K.KADR_PX), 'blue')
    assert K.polosa(foto, kadr).size == (2 * K.KADR_PX, K.KADR_PX)
    lst = K.list_tovara(foto, {'front': kadr, 'bottom': kadr})
    assert lst.size == (4 * K.KADR_PX, 2 * K.KADR_PX)
    assert lst.getpixel((K.KADR_PX + 384, 384)) == (0, 0, 255)                # front — вторая ячейка
    assert lst.getpixel((2 * K.KADR_PX + 384, 384)) == (255, 255, 255)        # right не передан — пусто


# ── съёмка с подменённым рендером и индекс ───────────────────────────────────────────────────────────────────────────
@pytest.fixture
def vhod_na_diske(tmp_path):
    pap = tmp_path / 'vh'
    tov = []
    for n in (4, 9, 11):
        g = zapisat(pap / f'glb/n{n:02d}.glb', f'glb{n}'.encode())
        f = pap / f'foto/n{n:02d}.png'
        f.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (40, 40), 'green').save(f)
        tov.append(vhod_zapis(n=n, glb=f'glb/n{n:02d}.glb', glb_sha256=sha(f'glb{n}'.encode()), foto=f'foto/n{n:02d}.png', foto_sha256=sha(f.read_bytes())))
    (pap / 'vhod.json').write_text(vhod_tekst(*tov), encoding='utf-8')
    return pap


def podmena(monkeypatch, net, kriv=frozenset()):
    """Вместо render_frames.js — квадратные png; `net` {(товар-метка, вид)} — кадра нет; ('*', вид) — весь вид упал; `kriv` — кадр не того размера."""
    def fake(u, vid, porciya, rabota, node='node', tajm=900):
        res, zam = {}, {}
        for tag, _ in porciya:
            if (tag, vid['id']) in net or ('*', vid['id']) in net:
                zam[tag] = [f'{vid["id"]}: кадра нет (подмена)']
                continue
            p = os.path.join(rabota, f'{vid["id"]}-{tag}.png')
            Image.new('RGB', (100, 100) if (tag, vid['id']) in kriv else (K.KADR_PX, K.KADR_PX), 'white').save(p)
            res[tag] = p
        return res, zam
    monkeypatch.setattr(K, 'snyat_porciyu', fake)


def test_snyat_vse_ok_indeks_razbiraetsya_s_faylami(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, set())
    out = tmp_path / 'out'
    idx = K.snyat(str(vhod_na_diske), str(out), porciya=2)
    assert [t['n'] for t in idx['tovary']] == [4, 9, 11] and all(t['status'] == 'ok' and not t['prichiny'] for t in idx['tovary'])
    tov = K.razobrat_indeks((out / 'index.json').read_text(encoding='utf-8'), str(out))
    assert tov[1]['vidy']['back']['png'] == 'n09/back.png' and tov[1]['polosy']['bottom'] == 'n09/polosa-bottom.png' and tov[1]['list'] == 'n09/list.png'
    assert tov[0]['glb_sha256'] == sha(b'glb4')


def test_snyat_chast_i_net_s_prichinoj(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, {('n09', 'back'), ('n11', 'front'), ('n11', 'right'), ('n11', 'back'), ('n11', 'left'), ('n11', 'top'), ('n11', 'bottom')})
    out = tmp_path / 'out'
    idx = K.snyat(str(vhod_na_diske), str(out), porciya=3)
    st = {t['n']: t for t in idx['tovary']}
    assert st[4]['status'] == 'ok' and st[9]['status'] == 'chast' and st[11]['status'] == 'net'
    assert 'back' not in st[9]['vidy'] and 'подмена' in st[9]['prichiny'][0] and 'подмена' in st[11]['prichiny'][0]
    K.razobrat_indeks((out / 'index.json').read_text(encoding='utf-8'), str(out))      # честный индекс разбирается


def test_snyat_kadr_ne_togo_razmera_ne_beretsya(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, set(), kriv={('n04', 'top')})
    out = tmp_path / 'out'
    st = {t['n']: t for t in K.snyat(str(vhod_na_diske), str(out))['tovary']}
    assert st[4]['status'] == 'chast' and 'top' not in st[4]['vidy'] and 'размер' in st[4]['prichiny'][0] and st[9]['status'] == 'ok'
    assert not (out / 'n04' / 'top.png').exists()


def test_snyat_plohoj_sha_vhoda_ne_risuetsya(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, set())
    (vhod_na_diske / 'glb/n09.glb').write_bytes(b'drugoe')
    idx = K.snyat(str(vhod_na_diske), str(tmp_path / 'out'))
    st = {t['n']: t for t in idx['tovary']}
    assert st[9]['status'] == 'net' and 'sha256 Было' in st[9]['prichiny'][0] and st[4]['status'] == 'ok'


def test_snyat_tolko_vybiraet_i_pustoj_vybor_otkaz(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, set())
    assert [t['n'] for t in K.snyat(str(vhod_na_diske), str(tmp_path / 'o1'), tolko=[11])['tovary']] == [11]
    with pytest.raises(K.KadryError):
        K.snyat(str(vhod_na_diske), str(tmp_path / 'o2'), tolko=[99])


def tovar_indeksa(**kw):
    ids = [v['id'] for v in K.VIDY]
    t = {'n': 1, 'nazvanie': 'x', 'glb_sha256': SHA, 'foto': 'foto/n01.png', 'foto_sha256': SHA, 'vidy': {i: {'png': f'n01/{i}.png', 'sha256': SHA} for i in ids},
         'polosy': {i: f'n01/polosa-{i}.png' for i in ids}, 'list': 'n01/list.png', 'status': 'ok', 'prichiny': []}
    t.update(kw)
    return t


def indeks_tekst(*tovary, **kw):
    d = {'versiya': 1, 'kadr_px': 768, 'vidy': [v['id'] for v in K.VIDY], 'vidy_obyazatelnye': ['back', 'bottom'], 'usloviya': {}, 'tovary': list(tovary)}
    d.update(kw)
    return json.dumps(d)


def test_indeks_pravilnyj_prinyat():
    assert K.razobrat_indeks(indeks_tekst(tovar_indeksa(), tovar_indeksa(n=2)))[1]['n'] == 2


def test_indeks_chast_s_prichinoj_prinyat():
    t = tovar_indeksa(status='chast', prichiny=['нет back'], polosy={}, list='')
    del t['vidy']['back']
    assert K.razobrat_indeks(indeks_tekst(t))[0]['status'] == 'chast'


def bez_vida(t, vid):
    del t['vidy'][vid]
    return t


@pytest.mark.parametrize('tekst', [
    'не json',
    indeks_tekst(tovar_indeksa(), versiya=2),
    indeks_tekst(tovar_indeksa(), kadr_px=512),
    indeks_tekst(tovar_indeksa(), vidy=['front']),
    indeks_tekst(tovar_indeksa(), vidy_obyazatelnye=['back']),
    indeks_tekst(),                                                           # нет товаров
    indeks_tekst(tovar_indeksa(), tovar_indeksa()),                           # повтор номера
    indeks_tekst(tovar_indeksa(n='1')),
    indeks_tekst(tovar_indeksa(glb_sha256='zz')),
    indeks_tekst(tovar_indeksa(foto_sha256=SHA[:-1])),
    indeks_tekst(tovar_indeksa(status='готово')),
    indeks_tekst(tovar_indeksa(prichiny='нет')),
    indeks_tekst(bez_vida(tovar_indeksa(), 'back')),                          # «ok», а кадров пять
    indeks_tekst({**bez_vida(tovar_indeksa(status='chast'), 'back')}),        # «chast» без причины
    indeks_tekst(tovar_indeksa(status='ok', vidy={})),                        # «ok» без кадров
    indeks_tekst(tovar_indeksa(vidy={**tovar_indeksa()['vidy'], 'diagonal': {'png': 'p', 'sha256': SHA}})),
    indeks_tekst(tovar_indeksa(list='')),
    indeks_tekst(tovar_indeksa(polosy={})),
    indeks_tekst({**tovar_indeksa(), 'lishnee': 1}),
])
def test_indeks_otkazy(tekst):
    with pytest.raises(K.KadryError):
        K.razobrat_indeks(tekst)


def test_indeks_sverka_faylov_i_sha(vhod_na_diske, tmp_path, monkeypatch):
    podmena(monkeypatch, set())
    out = tmp_path / 'out'
    K.snyat(str(vhod_na_diske), str(out))
    tekst = (out / 'index.json').read_text(encoding='utf-8')
    (out / 'n04' / 'front.png').write_bytes(b'podmena')
    with pytest.raises(K.KadryError, match='sha256 файла'):
        K.razobrat_indeks(tekst, str(out))
    (out / 'n04' / 'front.png').unlink()
    with pytest.raises(K.KadryError, match='нет файла'):
        K.razobrat_indeks(tekst, str(out))
    K.razobrat_indeks(tekst)                                                  # без сверки файлов разбор проходит — сверка только по просьбе
