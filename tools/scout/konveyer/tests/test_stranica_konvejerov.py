"""Страница трёх конвейеров (владелец TG 5250): все модели, и брак; причина простыми словами; решение человека главнее паспорта. Без сети, моделей настоящих не нужно."""
import json
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

BRAK, GOD, BEZ, PROBA = '112923:1111111111111111', '112923:2222222222222222', '112923:3333333333333333', '112923:4444444444444444'


def pasport(progon, nomer, shagi, itog, glb=True):
    papka = progon / nomer.replace(':', '_')
    papka.mkdir(parents=True)
    d = {'nomer': nomer, 'gen': {}, 'popytki': [], 'dollary_vsego': 0, 'itog': {'status': itog, 'prichina': ''},
         'shagi': [{'imya': i, 'status': s, 'prichina': p, 'chisla': {}} for i, s, p in shagi]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    Image.new('RGBA', (60, 40), (200, 10, 10, 255)).save(papka / 'rgba.png')
    if glb:
        (papka / 'glb_syroy.glb').write_bytes(b'g' * 6000 + nomer.encode())
    return papka


def nastrojka(tmp_path):
    k1 = tmp_path / 'progon-1'
    pasport(k1, BRAK, [('gen', 'proshla', ''), ('forma', 'ne_proshla', 'dyra: в модели провал')], 'ne_gotovo')
    pasport(k1, GOD, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'proshla', '')], 'gotovo')
    pasport(k1, BEZ, [('put', 'ne_proshla', 'нет размеров в MCP')], 'ne_gotovo', glb=False)
    proby = tmp_path / 'proby' / (PROBA.replace(':', '_') + '-1024-tex')
    proby.mkdir(parents=True)
    (proby / 'm.glb').write_bytes(b'p' * 6000)
    return {'sayt': {'host': 'h', 'papka': '/p', 'url': 'u'}, 'konvejery': [
        {'klyuch': 'k1', 'nazvanie': 'Конвейер 1', 'progony': [str(tmp_path / 'progon-*')], 'itogi': [str(tmp_path / 'itogi.jsonl')]},
        {'klyuch': 'k2', 'nazvanie': 'Конвейер 2', 'modeli': [str(tmp_path / 'proby' / '**' / '*.glb')]},
        {'klyuch': 'k3', 'nazvanie': 'Конвейер 3', 'progony': [str(tmp_path / 'net-takoj*')]}]}


def ryad(html, nomer):
    return html.split(f'data-n="{nomer}"')[1].split('<div class=row')[0]


def test_vse_modeli_i_brak_s_prichinoj(tmp_path):
    n = nastrojka(tmp_path)
    out = tmp_path / 'out'
    itog = SK.sobrat(n, str(out))
    html = (out / 'index.html').read_text(encoding='utf-8')
    assert itog['k1'] == {'ok': 1, 'brak': 1, '?': 0, 'net': 1, 'всего': 3, 'моделей': 2, 'не_сжато': 0}, itog
    assert itog['k2']['моделей'] == 1 and itog['k2']['?'] == 1 and itog['k3']['всего'] == 0
    assert all(f'Конвейер {i}' in html for i in (1, 2, 3)) and 'auto-rotate' in html
    b = ryad(html, BRAK)
    assert 'БРАК' in b and 'В модели дыра' in b and 'data-src="modeli/112923_1111111111111111-' in b and 'foto/112923_1111111111111111.jpg' in b, b
    assert 'ГОДЕН' in ryad(html, GOD)
    assert 'Без модели — 1' in html and 'НЕТ МОДЕЛИ' in ryad(html, BEZ) and 'data-src' not in ryad(html, BEZ)
    assert 'НЕ ПРОВЕРЕН' in ryad(html, PROBA) and 'data-src=' in ryad(html, PROBA)            # модель из папки проб, паспорта нет
    for rel in {p.split('"')[0] for p in html.split('data-src="')[1:] if p.startswith('modeli/')}:
        assert (out / rel).is_file(), rel


def test_reshenie_cheloveka_glavnee_pasporta(tmp_path):
    n = nastrojka(tmp_path)
    before = SK.otpechatok(n)
    (tmp_path / 'itogi.jsonl').write_text(json.dumps({'nomer': BRAK, 'itog': 'брак', 'pochemu': 'старое'}, ensure_ascii=False) + '\nмусор\n'
                                          + json.dumps({'nomer': BRAK, 'itog': 'годен', 'pochemu': 'смотрели глазами'}, ensure_ascii=False) + '\n', encoding='utf-8')
    assert SK.otpechatok(n) != before                                                          # слежение увидит новое решение
    SK.sobrat(n, str(tmp_path / 'out'))
    b = ryad((tmp_path / 'out' / 'index.html').read_text(encoding='utf-8'), BRAK)
    assert 'ГОДЕН' in b and 'смотрели глазами' in b and 'старое' not in b


def test_novaya_proverka_glavnee_staroj_no_ne_cheloveka(tmp_path):
    n = nastrojka(tmp_path)
    cv = '112923:5555555555555555'
    pasport(tmp_path / 'progon-1', cv, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'не тот цвет')], 'ne_gotovo')
    n['konvejery'][0]['pereschet'] = [str(tmp_path / 'pereschet.jsonl')]

    def ryady(*stroki):
        (tmp_path / 'pereschet.jsonl').write_text(''.join(json.dumps(s, ensure_ascii=False) + '\n' for s in stroki), encoding='utf-8')
        SK.sobrat(n, str(tmp_path / 'out'))
        html = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
        return {x: ryad(html, x) for x in (BRAK, GOD, cv)}

    do = ryady()
    assert all('проверка: старая' in r for r in do.values()) and 'БРАК' in do[BRAK]
    godna = ryady({'nomer': BRAK, 'itog': 'годна'}, {'nomer': cv, 'itog': 'годна'})
    assert 'НЕ ПРОВЕРЕН' in godna[BRAK] and 'цвет ещё не проверялся' in godna[BRAK] and 'проверка: новая' in godna[BRAK]
    assert 'БРАК' in godna[cv] and 'проверка: старая' in godna[GOD]                             # брак по цвету пересчёт формы не снимает
    brak = ryady({'nomer': GOD, 'itog': 'брак', 'kod': 'net_polki'}, {'nomer': BRAK, 'itog': 'на глаз'})
    assert 'БРАК' in brak[GOD] and 'Пропали полки' in brak[GOD] and 'посмотреть глазами' in brak[BRAK]
    (tmp_path / 'itogi.jsonl').write_text(json.dumps({'nomer': GOD, 'itog': 'годен', 'pochemu': 'смотрели'}, ensure_ascii=False) + '\n', encoding='utf-8')
    chelovek = ryady({'nomer': GOD, 'itog': 'брак'})
    assert 'ГОДЕН' in chelovek[GOD] and 'проверка: глазами' in chelovek[GOD]


def test_tyazhyolaya_model_bez_szhatiya_i_iz_zapasa(tmp_path, monkeypatch):
    n = nastrojka(tmp_path)
    monkeypatch.setattr(SK.S, 'LIM', 100)
    monkeypatch.setattr(SK.S, 'legkaya_kopiya', lambda *a: (_ for _ in ()).throw(AssertionError('без сжатия — не сжимать')))
    itog = SK.sobrat(n, str(tmp_path / 'out'), szhimat=False)
    assert itog['k1']['не_сжато'] == 2
    zapas = tmp_path / 'zapas'
    zapas.mkdir()
    src = tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb'
    (zapas / f'{BRAK.replace(":", "_")}-{SK.K.sha_fayla(str(src))[:12]}.glb').write_bytes(b'lyogkaya')
    n['kesh'] = [str(zapas)]
    assert SK.sobrat(n, str(tmp_path / 'out'), szhimat=False)['k1']['не_сжато'] == 1          # готовая копия взята из запаса


def test_publikaciya_nichego_ne_udalyaet(tmp_path):
    SK.sobrat(nastrojka(tmp_path), str(tmp_path / 'out'))
    vyzovy = []
    SK.publikovat(str(tmp_path / 'out'), {'host': 'h', 'papka': '/p'}, run=lambda a, **k: vyzovy.append(a))
    rs = next(a for a in vyzovy if a[0] == 'rsync')
    assert rs[-1] == 'h:/p/' and not any('delete' in x for a in vyzovy for x in a) and rs[-2].endswith('index.html')   # страница уходит последней


def test_nastrojka_v_repozitorii_chitaetsya():
    with open(SK.NASTROJKA, encoding='utf-8') as f:
        n = json.load(f)
    assert [k['klyuch'] for k in n['konvejery']] == ['k1', 'k2', 'k3'] and n['sayt']['papka'].startswith('/opt/remlab/test/')
