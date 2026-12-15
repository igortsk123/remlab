"""Шаг «лист» (P0-7): вид «перед» строго спереди, два ряда (без света и свет сайта), three.js 0.186.1, «не нарисовано» ≠ «прошла». Chromium не нужен: `sides_sheet.batch` подменяется."""
import importlib.util
import json
import os
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
KONV = os.path.abspath(os.path.join(HERE, '..'))
ASSETS = os.path.abspath(os.path.join(KONV, '..', '..', 'assets'))
sys.path.insert(0, ASSETS)
import sides_sheet as SS  # noqa: E402

_spec = importlib.util.spec_from_file_location('konveyer_list', os.path.join(KONV, 'list.py'))
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


class FakeBatch:
    """Вместо Chromium: пишет <out>/m.png нужного размера и отвечает как sides_sheet.batch; помнит, с каким светом и правилами его звали."""

    def __init__(self, fail_light=None, gabarit=(2.0, 0.75, 0.9)):
        self.calls, self.fail_light, self.gabarit = [], fail_light, gabarit

    def __call__(self, items, out, node='node', rules=None, light=None, **kw):
        self.calls.append({'light': light, 'rules': rules, 'items': items, 'out': out})
        os.makedirs(out, exist_ok=True)
        if light == self.fail_light:
            return {'m': {'ok': False, 'seconds': 1, 'notes': ['нет playwright']}}
        razmer = (rules['size'] * (len(rules['views']) + 1), rules['size'] + rules['header_px'])
        Image.new('RGB', razmer, (200, 100 if light == 'fit' else 50, 0)).save(os.path.join(out, 'm.png'))
        return {'m': {'ok': True, 'seconds': 1, 'notes': [], 'gabarit': list(self.gabarit)}}


def _glb(tmp_path):
    p = tmp_path / 'm.glb'
    p.write_bytes(b'glTF')
    return str(p)


def test_pravila_perednyaya_storona_strogo_spereda_ostalnye_ne_tronuty():
    sh = SS.load_rules()
    r = L.rules_for_list(sh)
    by = {v['name']: v for v in r['views']}
    assert by['перед']['elev'] == 0
    assert [v['elev'] for v in r['views'] if v['name'] != 'перед'] == [v['elev'] for v in sh['views'] if v['name'] != 'перед']
    assert [v for v in sh['views'] if v['name'] == 'перед'][0]['elev'] != 0, 'исходные правила листа менять нельзя'
    assert len(r['views']) == 6                                  # 6 сторон


def test_versiya_three_v_pravilah_0_186_1():
    assert L.three_ok(SS.load_rules()) and L.THREE_VERSION == '0.186.1'
    assert json.load(open(os.path.join(KONV, '..', '..', '..', 'package.json'), encoding='utf-8'))['dependencies']['three'] == L.THREE_VERSION   # та же версия, что у тура


def test_svet_sayta_tur_09_v_pravilah():
    site = SS.load_rules()['site']
    assert site['light']['exposure'] == 0.9                      # свет тура (владелец TG 5433): экспозиция 0,9


def test_list_komnata_dva_ryada_storon_i_styki(tmp_path):
    fb = FakeBatch()
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), az=15.0, batch=fb)
    komnata, bez, svet, styki = fb.calls
    assert r['status'] == L.PROSHLA and [c['light'] for c in fb.calls] == ['site', 'fit', 'site', 'site']
    assert all(c['items'][0]['az'] == 15.0 for c in fb.calls)
    assert all(next(v for v in c['rules']['views'] if v['name'] == 'перед')['elev'] == 0 for c in (bez, svet))    # оба ряда: перед строго спереди
    assert komnata['rules']['room']['door_m'] == [0.9, 2.0] and [v['name'] for v in komnata['rules']['views']] == ['в комнате']
    assert len(styki['rules']['views']) == 6 and all(len(v['target']) == 3 and max(map(abs, v['target'])) <= 0.5 for v in styki['rules']['views'])
    assert all('room' not in c['rules'] for c in (bez, svet, styki))
    png = r['vyhod']['list'][0]
    im = Image.open(png)
    assert im.size == (2940, 864 + 3 * 444) and os.path.basename(png) == 'list.png' and len(r['vyhod']['list'][1]) == 64
    assert r['chisla']['stykov'] == 6 and r['chisla']['gabarit_m'] == [2.0, 0.75, 0.9]
    assert r['chisla']['vidov_v_ryadu'] == 6 and r['chisla']['three'] == '0.186.1' and r['chisla']['svet_sayta']['exposure'] == 0.9
    top, bottom = im.getpixel((10, 864 + 10)), im.getpixel((10, 864 + 444 + 10))
    assert top != bottom                                         # верхний ряд — свет подгонки, нижний — свет сайта


def test_list_ne_narisovan_ryad_ne_proshla(tmp_path):
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=FakeBatch(fail_light='site'))
    assert r['status'] == L.NE_PROVERENO and r['status'] != L.PROSHLA and r['prichina'] == L.P_VID
    assert 'list' not in r['vyhod'] and r['chisla']['zametki']['svet_sayta'] == ['нет playwright']


def test_list_net_glb(tmp_path):
    r = L.sdelat_list(str(tmp_path / 'net.glb'), None, str(tmp_path / 'o'), batch=FakeBatch())
    assert r['status'] == L.NE_PROVERENO and r['prichina'] == L.P_VHOD


def test_list_ne_ta_versiya_three(tmp_path):
    sh = SS.load_rules()
    sh = json.loads(json.dumps(sh).replace('three@0.186.1/', 'three@0.150.0/'))
    fb = FakeBatch()
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=fb, rules=sh)
    assert r['status'] == L.NE_PROVERENO and r['prichina'] == L.P_THREE and fb.calls == []


def test_list_foto_peredaetsya_v_batch(tmp_path):
    fb = FakeBatch()
    foto = tmp_path / 'f.png'
    Image.new('RGBA', (10, 10)).save(foto)
    L.sdelat_list(_glb(tmp_path), str(foto), str(tmp_path / 'o'), batch=fb)
    assert fb.calls[0]['items'][0]['photo'] == str(foto)


# ---------- З9: числа цвета на листе, стыки и комната в спецификации съёмки ----------

CVET = {'status': 'ne_proshla', 'prichina': 'брак: цвет — часть вне мерки: ножки', 'chisla': {'svet_tura': 'izmereno', 'части': [
    {'имя': 'обивка', 'статус': 'ok', 'ΔL': -1.2, 'ΔE': 3.4, 'доля': 0.8}, {'имя': 'ножки', 'статус': 'ne_ok', 'ΔL': -9.0, 'ΔE': 11.0, 'доля': 0.15},
    {'имя': 'дно', 'статус': 'ne_provereno', 'доля': 0.05}]}}


def test_stroki_cveta_chisla_porogi_i_svet():
    t = L.stroki_cveta(CVET, [2.0, 0.75, 0.9])
    s = '\n'.join(x for x, _ in t)
    assert '2,00 × 0,75 × 0,90 м' in s and '≥ -5' in s and '≤ 5' in s and 'свет тура 0,9' in s
    assert '✓ обивка: ΔL -1,2   ΔE 3,4, 80 % площади' in s and '✗ ножки: ΔL -9,0   ΔE 11,0' in s and '? дно: не измерено' in s
    assert 'НЕ прошёл — брак: цвет' in s and next(c for x, c in t if x.startswith('✗')) == L.KRASNYJ
    bez = '\n'.join(x for x, _ in L.stroki_cveta({**CVET, 'chisla': {**CVET['chisla'], 'svet_tura': 'ne_provereno'}}))
    assert 'БЕЗ света' in bez


def test_stroki_cveta_net_zapisi_i_ne_otnositsya():
    assert 'не измерен' in L.stroki_cveta(None)[-1][0]
    assert 'не меряется: модель кодом' in L.stroki_cveta({'status': 'ne_primenyaetsya', 'prichina': 'модель кодом'})[-1][0]


def test_cvet_viden_na_liste(tmp_path):
    bez = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'a'), batch=FakeBatch())
    s = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'b'), batch=FakeBatch(), cvet=CVET)
    a, b = (Image.open(x['vyhod']['list'][0]).crop((1680, 0, 2940, 864)).tobytes() for x in (bez, s))
    assert a != b


def test_zapis_cveta_iz_pasporta_menyaet_vhod_lista(tmp_path):
    from tools.scout.konveyer import kontrakt as K  # noqa: PLC0415
    from tools.scout.konveyer import list as LP  # noqa: PLC0415
    from tools.scout.konveyer import pasport as P  # noqa: PLC0415
    nomer = '112923:10588882839817258221'
    t = K.Tovar(nomer, str(tmp_path), {})
    assert LP.zapis_cveta(t) is None
    pas = P.Pasport.otkryt(str(tmp_path), nomer, 't')
    pas.zapisat_shag('cvet', K.ne_provereno('кадра тура нет', chisla={'svet_tura': 'ne_provereno'}), 'x', ['cvet', 'list'])
    z = LP.zapis_cveta(t)
    assert z['status'] == 'ne_provereno' and z['chisla']['svet_tura'] == 'ne_provereno'
    v1 = LP.vneshnij_vhod(t)
    pas.zapisat_shag('cvet', K.Rezultat('proshla', chisla={'svet_tura': 'izmereno'}), 'y', ['cvet', 'list'])
    assert v1 != LP.vneshnij_vhod(t)


def test_spec_syomki_nesyot_komnatu_i_tochki_stykov():
    sh = SS.load_rules()
    it = [{'id': 'm', 'glb': 'm.glb', '_az': 90.0}]
    sp = SS.build_spec(L.rules_for_styki(sh), '/x', it)
    assert sp['room'] is None and sp['items'][0]['az'] == 90.0 and sp['items'][0]['orbits'][0]['target'] == sh['list_styki']['views'][0]['target']
    assert SS.build_spec(L.rules_for_komnata(sh), '/x', it)['room'] == sh['list_komnata']
    assert SS.build_spec(sh, '/x', it)['room'] is None and all('target' not in o for o in SS.build_spec(sh, '/x', it)['items'][0]['orbits'])


def test_stranica_berot_ryad_sveta_tura_iz_novogo_i_starogo_lista(tmp_path):
    from tools.scout.konveyer import stranica as ST  # noqa: PLC0415
    novyj = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=FakeBatch())['vyhod']['list'][0]
    staryj = tmp_path / 'staryj.png'
    im = Image.new('RGB', (2940, 888), (200, 100, 0))
    im.paste((200, 50, 0), (0, 444, 2940, 888))
    im.save(staryj)
    for put, polosa in ((novyj, 0), (str(staryj), 0), (novyj, 80)):
        if polosa:                                                                  # полоса со словом владельца сверху
            i = Image.open(put)
            v = Image.new('RGB', (i.width, i.height + polosa), 'white')
            v.paste(i, (0, polosa))
            put = str(tmp_path / 'polosa.png')
            v.save(put)
        dst = str(tmp_path / 'kadry.jpg')
        ST.vyrezat_kadry(put, dst)
        k = Image.open(dst).convert('RGB')
        for y in (40, k.height - 3):
            r, g, _b = k.getpixel((k.width // 2, y))
            assert abs(g - 50) < 12 and r > 180, (put, y, r, g)                     # ряд света сайта, а не «без света» и не стыки


def test_imya_celogo_tovara_po_russki_i_celi_stykov_na_poverhnosti():
    cvet = {'status': L.PROSHLA, 'chisla': {'части': [{'имя': 'cel', 'статус': 'ok', 'ΔL': 0.4, 'ΔE': 0.4, 'доля': 1.0}]}}
    tekst = ' '.join(t for t, _cv in L.stroki_cveta(cvet))
    assert 'весь товар: ΔL' in tekst and 'cel' not in tekst
    s = L.rules_for_styki(SS.load_rules())
    assert float(s['radius'].rstrip('%')) <= 35
    assert all(max(map(abs, v['target'])) == 0.5 or v['name'] == 'верх, угол' for v in s['views'])      # не центр модели: крупным планом камера ушла бы внутрь


def test_styki_v_svete_sajta_inache_tochki_vzglyada_propadayut(tmp_path):
    fb = FakeBatch()
    L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=fb)
    assert all(c['light'] == 'site' for c in fb.calls if c['rules'].get('room') or any(v.get('target') for v in c['rules']['views']))


def test_styki_yarche_tura_tolko_temnomu_tovaru(tmp_path):
    sh = SS.load_rules()
    for imya, rgb in (('temnyj', (40, 40, 44)), ('svetlyj', (200, 205, 205))):
        im = Image.new('RGBA', (64, 64), (0, 0, 0, 0))                              # прозрачный фон в яркость товара не входит
        im.paste(rgb + (255,), (16, 16, 48, 48))
        im.save(tmp_path / f'{imya}.png')
    ekspo = {k: L.rules_for_styki(sh, str(tmp_path / f'{k}.png'))['site']['light']['exposure'] for k in ('temnyj', 'svetlyj', 'net_fajla')}
    assert ekspo == {'temnyj': sh['list_styki']['temnym']['light']['exposure'], 'svetlyj': 0.9, 'net_fajla': 0.9}
    assert ekspo['temnyj'] > 0.9 and sh['site']['light']['exposure'] == 0.9         # общие правила листа не меняются


def _vhod_mv(tmp_path, cveta):
    """Вырезка с приклеенным zip видов — как вход mv: первый вид — сам PNG."""
    import io
    import zipfile
    kadry = []
    for c in cveta:
        b = io.BytesIO()
        Image.new('RGBA', (40, 30), c).save(b, 'PNG')
        kadry.append(b.getvalue())
    z = io.BytesIO()
    with zipfile.ZipFile(z, 'w') as f:
        for i, k in enumerate(kadry):
            f.writestr(f'{i}.png', k)
        f.writestr('transforms.json', json.dumps({'frames': [{'file_path': f'{i}.png'} for i in range(len(kadry))]}))
    p = tmp_path / 'vhod.rgba.png'
    p.write_bytes(kadry[0] + z.getvalue())
    return str(p)


def test_foto_vseh_rakursov_vidy_vhoda_i_drugie_foto_bez_povtorov(tmp_path):
    vhod = _vhod_mv(tmp_path, [(255, 0, 0, 255), (0, 255, 0, 255), (255, 0, 0, 255)])          # третий вид — копия первого
    drugoe = tmp_path / 'x.f1.rgba.png'
    Image.new('RGBA', (40, 30), (0, 0, 255, 255)).save(drugoe)
    assert [v for _, v in L.foto_rakursov(vhod, [str(drugoe)])] == [True, True, False]
    r = L.sdelat_list(_glb(tmp_path), vhod, str(tmp_path / 'o'), batch=FakeBatch(), drugie=[str(drugoe)])
    im = Image.open(r['vyhod']['list'][0])
    assert r['chisla']['rakursov'] == 3 and r['chisla']['rakursov_v_modeli'] == 2 and r['chisla']['bylo_stalo'] is False
    assert im.width == 2940 and im.height > 864 + 3 * 444


def test_list_na_glaz_tolko_s_toj_zhe_modeli(tmp_path, monkeypatch):
    """15.12: цепочка не дошла до листа — в папке остался белый лист первой попытки, по нему одиннадцати товарам поставили «брак»."""
    from tools.scout.konveyer import list as LP  # noqa: PLC0415
    monkeypatch.setattr(SS, 'batch', FakeBatch())
    papka = tmp_path / 't'
    papka.mkdir()
    glb, rgba = papka / 'glb.glb', papka / 'rgba.png'
    Image.new('RGBA', (40, 30), (1, 2, 3, 255)).save(rgba)
    glb.write_bytes(b'glTF-bez-kraski')
    from tools.scout.konveyer import kontrakt as K  # noqa: PLC0415
    t = K.Tovar('1:2', str(papka), {'glb': str(glb), 'rgba': str(rgba)})
    assert LP.list_modeli(str(papka), LP.sha256_file(str(glb))[:12]) == ''        # листа ещё нет
    r = LP.run(t)
    assert r.status == LP.PROSHLA, r.prichina
    byla = LP.sha256_file(str(glb))
    assert LP.list_modeli(str(papka), byla[:12]) == str(papka / 'list.jpg')
    glb.write_bytes(b'glTF-krashenaya')                                           # модель сменилась, лист не перерисован
    assert LP.list_modeli(str(papka), LP.sha256_file(str(glb))[:12]) == ''
    assert LP.list_modeli(str(papka), '') == '' and LP.list_modeli(str(papka), byla[:4]) == ''


def test_list_jpg_v_dvizhke_chitaetsya_tolko_cherez_list_modeli():
    """otvet-69/70: имя list.jpg и обходы через словарь файлов (`['list']`, `.get('list')`) не встречаются в коде движка (всё дерево konveyer/, кроме тестов), кроме list.py
    (рисует) и kontrakt.py (имя в договоре) — все прочие берут лист через `list_modeli`. Вне движка (tools/**) файл, читающий папки товаров (`konveyer`, `pasport.json`,
    `papka_tovara`) и называющий list.jpg, — тоже красный. Разрешённые места — списком ниже, с причиной."""
    import re
    shablon = re.compile(r"list\.jpg|fayl\(['\"]list['\"]\)|novyj_put\(['\"]list['\"]\)|\[['\"]list['\"]\]|get\(['\"]list['\"]")
    razresheno = {
        ('run.py', "fayly.get('list')"): 'лист из паспорта товара, только что прогнанного в воротах (запись паспорта привязана к входу шага)',
        ('stranica.py', "['vyhod']['list']"): 'лист, нарисованный сейчас во временной папке из этой же glb (`risovat_kadry`)',
    }
    korni = os.path.abspath(os.path.join(HERE, '..'))
    chuzhie = []
    for papka, podpapki, fajly in os.walk(korni):
        podpapki[:] = sorted(d for d in podpapki if d not in ('tests', '__pycache__'))
        for imya in sorted(fajly):
            otn = os.path.relpath(os.path.join(papka, imya), korni)
            if not imya.endswith('.py') or otn in ('list.py', 'kontrakt.py'):
                continue
            with open(os.path.join(papka, imya), encoding='utf-8') as f:
                for n, s in enumerate(f, 1):
                    if shablon.search(s) and not any(imya == i and chast in s for (i, chast) in razresheno):
                        chuzhie.append(f'{otn}:{n}: {s.strip()[:100]}')
    assert not chuzhie, chuzhie
    # вне движка: читатель папок товаров, называющий лист
    repo = os.path.abspath(os.path.join(korni, '..', '..', '..'))
    vne = []
    for papka, podpapki, fajly in os.walk(os.path.join(repo, 'tools')):
        podpapki[:] = sorted(d for d in podpapki if d not in ('tests', '__pycache__', 'node_modules', '.git') and os.path.join(papka, d) != korni)
        for imya in sorted(fajly):
            if not imya.endswith(('.py', '.mjs', '.js', '.ts', '.sh')):
                continue
            put = os.path.join(papka, imya)
            try:
                with open(put, encoding='utf-8') as f:
                    tekst = f.read()
            except (OSError, UnicodeDecodeError):
                continue
            if 'list.jpg' in tekst and re.search(r"konveyer|pasport\.json|papka_tovara", tekst):
                vne.append(os.path.relpath(put, repo))
    assert not vne, vne


def test_blok_modeli_ne_beryot_kadry_iz_lista_drugoj_modeli(tmp_path, monkeypatch):
    """15.12: на карточке стояли кадры из старого белого листа — страница режет кадры только из листа этой же модели."""
    from tools.scout.konveyer import kontrakt as K  # noqa: PLC0415
    from tools.scout.konveyer import stranica as S
    papka = tmp_path / 'p'
    papka.mkdir()
    glb = papka / 'glb.glb'
    glb.write_bytes(b'g' * 6000)
    Image.new('RGB', (70, 10), 'white').save(papka / 'list.jpg')
    (papka / 'list-byl').mkdir()
    (papka / 'list-byl' / 'seychas.json').write_text('{"glb": "' + 'a' * 64 + '"}', encoding='utf-8')
    vyrezano = []
    monkeypatch.setattr(S, 'vyrezat_kadry', lambda lj, dst: vyrezano.append(lj))
    monkeypatch.setattr(S, 'legkaya_kopiya', lambda src, dst: (True, ''))
    monkeypatch.setattr(S, 'model_tovara', lambda spisok: ('glb', str(glb), str(papka)))
    monkeypatch.setattr(S, 'nado_peresobrat', lambda spisok: False)
    S.blok_modeli('1:2', [], str(tmp_path / 'out'), None, False)
    assert vyrezano == []                                                          # лист нарисован с другой модели — кадры из него не берём
    (papka / 'list-byl' / 'seychas.json').write_text('{"glb": "' + K.sha_fayla(str(glb)) + '"}', encoding='utf-8')
    S.blok_modeli('1:2', [], str(tmp_path / 'out'), None, False)
    assert vyrezano == [str(papka / 'list.jpg')]


def test_bylo_stalo_posle_peredelki_modeli(tmp_path, monkeypatch):
    from tools.scout.konveyer import kontrakt as K  # noqa: PLC0415
    from tools.scout.konveyer import list as LP  # noqa: PLC0415

    class Batch(FakeBatch):
        ton = 10

        def __call__(self, items, out, **kw):                                       # у каждой модели свой цвет кадра
            otvet = super().__call__(items, out, **kw)
            png = os.path.join(out, 'm.png')
            Image.new('RGB', Image.open(png).size, (self.ton, 90, 90)).save(png)
            return otvet

    fb = Batch()
    monkeypatch.setattr(SS, 'batch', fb)
    papka = tmp_path / 't'
    papka.mkdir()
    glb, rgba = papka / 'glb.glb', papka / 'rgba.png'
    Image.new('RGBA', (40, 30), (1, 2, 3, 255)).save(rgba)
    t = K.Tovar('1:2', str(papka), {'glb': str(glb), 'rgba': str(rgba)})
    kadry = []
    for ton, soderzhimoe in ((10, b'glTF-1'), (200, b'glTF-2'), (200, b'glTF-2')):
        fb.ton = ton
        glb.write_bytes(soderzhimoe)
        r = LP.run(t)
        assert r.status == LP.PROSHLA, r.prichina
        kadry.append((r.chisla['bylo_stalo'], Image.open(r.vyhod['list']).convert('RGB')))
    assert [b for b, _ in kadry] == [False, True, True]                               # перерисовали ту же модель — «было» не пропадает
    for _, im in kadry[1:]:
        vysota_ryada = 444
        bylo = im.getpixel((2000, im.height - 3 * vysota_ryada + 100))              # снизу: стыки, стало, было
        stalo = im.getpixel((2000, im.height - 2 * vysota_ryada + 100))
        assert abs(bylo[0] - 10) < 12 and abs(stalo[0] - 200) < 12, (bylo, stalo)
