"""Страница трёх конвейеров (владелец TG 5250, 5266/5268): все модели и брак; причина простыми словами; брак не убирается, пока новую модель не одобрит человек.
Без сети; настоящих моделей не нужно."""
import json
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

BRAK, GOD, BEZ, PROBA = '112923:1111111111111111', '112923:2222222222222222', '112923:3333333333333333', '112923:4444444444444444'
CVET = '112923:5555555555555555'


def model(put, chto, t):
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_bytes(chto.encode() * 3000)
    os.utime(put, (t, t))
    return put


def pasport(progon, nomer, shagi, itog, glb=True, popytki=(), t=1_700_000_000):
    papka = progon / nomer.replace(':', '_')
    papka.mkdir(parents=True, exist_ok=True)
    d = {'nomer': nomer, 'gen': {}, 'popytki': list(popytki), 'dollary_vsego': 0, 'itog': {'status': itog, 'prichina': ''},
         'shagi': [{'imya': i, 'status': s, 'prichina': p, 'chisla': {}} for i, s, p in shagi]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.utime(papka / 'pasport.json', (t, t))
    Image.new('RGBA', (60, 40), (200, 10, 10, 255)).save(papka / 'rgba.png')
    if glb:
        model(papka / 'glb_syroy.glb', f'syraya {nomer}', t)
    return papka


FORMA_BRAK = [('gen', 'proshla', ''), ('forma', 'ne_proshla', 'dyra: в модели провал')]
GOTOVO = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'proshla', '')]


def nastrojka(tmp_path):
    k1 = tmp_path / 'progon-1'
    pasport(k1, BRAK, FORMA_BRAK, 'ne_gotovo')
    pasport(k1, GOD, GOTOVO, 'gotovo')
    pasport(k1, BEZ, [('put', 'ne_proshla', 'нет размеров в MCP')], 'ne_gotovo', glb=False)
    model(tmp_path / 'proby' / (PROBA.replace(':', '_') + '-1024-tex') / 'm.glb', 'proba', 1_700_000_000)
    return {'sayt': {'host': 'h', 'papka': '/p', 'url': 'u'}, 'konvejery': [
        {'klyuch': 'k1', 'nazvanie': 'Конвейер 1', 'progony': [str(tmp_path / 'progon-*')], 'itogi': [str(tmp_path / 'itogi.jsonl')]},
        {'klyuch': 'k2', 'nazvanie': 'Конвейер 2', 'modeli': [str(tmp_path / 'proby' / '**' / '*.glb')]},
        {'klyuch': 'k3', 'nazvanie': 'Конвейер 3', 'progony': [str(tmp_path / 'net-takoj*')]}]}


def ryad(html, nomer):
    return html.split(f'data-n="{nomer}"')[1].split('<div class=row')[0].split('</section>')[0]


def sobrat(n, tmp_path, **kw):
    itog = SK.sobrat(n, str(tmp_path / 'out'), **kw)
    return itog, (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')


def stroki(put, *z):
    put.write_text(''.join(json.dumps(s, ensure_ascii=False) + '\n' for s in z) + 'мусор\n', encoding='utf-8')


def modeli_ryada(r):
    return [p.split('"')[0] for p in r.split('data-src="')[1:]]


def test_vse_modeli_i_brak_s_prichinoj(tmp_path):
    itog, html = sobrat(nastrojka(tmp_path), tmp_path)
    assert itog['k1'] == {'ok': 1, 'proverka': 0, 'brak': 1, '?': 0, 'net': 1, 'всего': 3, 'моделей': 2, 'версий': 2, 'не_сжато': 0}, itog
    assert itog['k2']['моделей'] == 1 and itog['k2']['?'] == 1 and itog['k3']['всего'] == 0
    assert all(f'Конвейер {i}' in html for i in (1, 2, 3)) and 'auto-rotate' in html
    b = ryad(html, BRAK)
    assert 'БРАК' in b and 'В модели дыра' in b and modeli_ryada(b) and 'foto/112923_1111111111111111.jpg' in b, b
    assert 'ГОДЕН' in ryad(html, GOD)
    assert 'Без модели — 1' in html and 'НЕТ МОДЕЛИ' in ryad(html, BEZ) and not modeli_ryada(ryad(html, BEZ))
    assert 'НЕ ПРОВЕРЕН' in ryad(html, PROBA) and modeli_ryada(ryad(html, PROBA))              # модель из папки проб, паспорта нет
    for rel in modeli_ryada(b) + modeli_ryada(ryad(html, PROBA)):
        assert (tmp_path / 'out' / rel).is_file(), rel


def test_brak_viden_poka_novuyu_ne_odobril_chelovek(tmp_path):
    n = nastrojka(tmp_path)
    _, html = sobrat(n, tmp_path)
    staraya = modeli_ryada(ryad(html, BRAK))
    model(tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'peredelka', 1_700_001_000)   # переделка затёрла файл прежней
    pasport(tmp_path / 'progon-1', BRAK, GOTOVO, 'gotovo', glb=False, popytki=[{'otkaz': {'shag': 'forma', 'kod': 'dyra'}}], t=1_700_001_000)
    itog, html = sobrat(n, tmp_path)
    r = ryad(html, BRAK)
    assert len(modeli_ryada(r)) == 2 and modeli_ryada(r)[0] == staraya[0], r                   # обе: прежний брак и новая
    assert 'Прежняя модель:' in r and 'В модели дыра' in r and 'Новая модель:' in r and 'НА ПРОВЕРКЕ' in r and itog['k1']['proverka'] == 1
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'хорошо'})     # без «кто» — не одобрение, прежняя остаётся
    assert len(modeli_ryada(ryad(sobrat(n, tmp_path)[1], BRAK))) == 2
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'принял', 'kto': 'директор'})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert len(modeli_ryada(r)) == 1 and modeli_ryada(r) != staraya and 'ГОДЕН' in r and 'принял' in r, r
    model(tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'eshche odna', 1_700_002_000)  # после одобрения пришла ещё одна
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert len(modeli_ryada(r)) == 2 and 'Принятая модель:' in r, r


def test_modeli_proby_brak_po_otkazam_i_otvety_nejroseti(tmp_path):
    n = nastrojka(tmp_path)
    paket = tmp_path / 'progon-1' / 'gen-paket' / 'out-a'
    model(paket / f'{BRAK.replace(":", "_")}-tex.glb', 'pervaya popytka', 1_699_999_000)
    pasport(tmp_path / 'progon-1', BRAK, FORMA_BRAK, 'ne_gotovo', popytki=[{'nomer': 1, 'otkaz': {'shag': 'forma', 'kod': 'perekos'}}])
    n['konvejery'][0]['modeli'] = [str(paket / '*.glb')]
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert len(modeli_ryada(r)) == 2 and 'Углы кривые.' in r and r.index('Углы кривые') < r.index('В модели дыра'), r
    stroki(tmp_path / 'pereschet.jsonl', {'nomer': BRAK, 'itog': 'годен', 'glb': str(paket / f'{BRAK.replace(":", "_")}-tex.glb')})
    n['konvejery'][0]['pereschet'] = [str(tmp_path / 'pereschet.jsonl')]                       # новая проверка сняла брак формы с прежней попытки
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert 'Углы кривые' not in r and 'Форма годна' in r and len(modeli_ryada(r)) == 2, r
    model(tmp_path / 'proby' / 'x' / f'{PROBA.replace(":", "_")}-seed2.glb', 'vtoroj variant', 1_700_000_500)  # два варианта пробы — не брак
    r = ryad(sobrat(n, tmp_path)[1].split('<section data-k=k2>')[1], PROBA)
    assert len(modeli_ryada(r)) == 2 and 'БРАК' not in r


def test_novaya_proverka_glavnee_staroj_no_ne_cheloveka(tmp_path):
    n = nastrojka(tmp_path)
    pasport(tmp_path / 'progon-1', CVET, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'не тот цвет')], 'ne_gotovo')
    n['konvejery'][0]['pereschet'] = [str(tmp_path / 'pereschet.jsonl')]

    def ryady(*z):
        stroki(tmp_path / 'pereschet.jsonl', *z)
        html = sobrat(n, tmp_path)[1]
        return {x: ryad(html, x) for x in (BRAK, GOD, CVET)}

    assert all('проверка: старая' in r for r in ryady().values())
    godna = ryady({'nomer': BRAK, 'itog': 'годна'}, {'nomer': CVET, 'itog': 'годна'})
    assert 'НЕ ПРОВЕРЕН' in godna[BRAK] and 'цвет ещё не проверялся' in godna[BRAK] and 'проверка: новая' in godna[BRAK]
    assert 'БРАК' in godna[CVET] and 'проверка: старая' in godna[GOD]                           # брак по цвету пересчёт формы не снимает
    brak = ryady({'nomer': GOD, 'itog': 'брак', 'kod': 'net_polki'}, {'nomer': BRAK, 'itog': 'на глаз'})
    assert 'БРАК' in brak[GOD] and 'Пропали полки' in brak[GOD] and 'посмотреть глазами' in brak[BRAK]
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'pochemu': 'смотрели'})
    chelovek = ryady({'nomer': GOD, 'itog': 'брак'})
    assert 'ГОДЕН' in chelovek[GOD] and 'проверка: глазами' in chelovek[GOD]


def test_tyazhyolaya_model_bez_szhatiya_i_iz_zapasa(tmp_path, monkeypatch):
    n = nastrojka(tmp_path)
    monkeypatch.setattr(SK.S, 'LIM', 100)
    monkeypatch.setattr(SK.S, 'legkaya_kopiya', lambda *a: (_ for _ in ()).throw(AssertionError('без сжатия — не сжимать')))
    assert sobrat(n, tmp_path, szhimat=False)[0]['k1']['не_сжато'] == 2
    zapas = tmp_path / 'zapas'
    zapas.mkdir()
    src = tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb'
    (zapas / f'{BRAK.replace(":", "_")}-{SK.K.sha_fayla(str(src))[:12]}.glb').write_bytes(b'lyogkaya')
    n['kesh'] = [str(zapas)]
    assert sobrat(n, tmp_path, szhimat=False)[0]['k1']['не_сжато'] == 1                         # готовая копия взята из запаса


def test_publikaciya_nichego_ne_udalyaet(tmp_path):
    sobrat(nastrojka(tmp_path), tmp_path)
    vyzovy = []
    SK.publikovat(str(tmp_path / 'out'), {'host': 'h', 'papka': '/p'}, run=lambda a, **k: vyzovy.append(a))
    pervaya, vtoraya = [a for a in vyzovy if a[0] == 'rsync']                                       # страница уходит отдельно и последней
    assert pervaya[-1] == vtoraya[-1] == 'h:/p/' and vtoraya[-2].endswith('index.html') and not any(x.endswith('index.html') for x in pervaya)
    assert not any('delete' in x for a in vyzovy for x in a) and not any(x.endswith('versii.json') for x in pervaya + vtoraya)


def test_nastrojka_v_repozitorii_chitaetsya():
    with open(SK.NASTROJKA, encoding='utf-8') as f:
        n = json.load(f)
    assert [k['klyuch'] for k in n['konvejery']] == ['k1', 'k2', 'k3'] and n['sayt']['papka'].startswith('/opt/remlab/test/')
