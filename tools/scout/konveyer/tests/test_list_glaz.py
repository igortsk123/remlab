"""Листы и обзоры для глаза (`list_glaz.py`): какой файл модели показан, номер по месту в списке, пропуски названы, обзор по 7. Chromium не нужен: `sides_sheet.batch` подменяется."""
import os
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..', '..')))
from tools.scout.konveyer import list_glaz as G  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402


class FakeBatch:
    def __init__(self, ne_risuet=()):
        self.calls, self.ne_risuet = [], ne_risuet

    def __call__(self, items, out, rules=None, light=None, **kw):
        self.calls.append((items, light))
        os.makedirs(out, exist_ok=True)
        rep = {}
        for it in items:
            if it['id'] in self.ne_risuet:
                rep[it['id']] = {'ok': False, 'notes': ['пусто']}
                continue
            Image.new('RGB', (rules['size'] * (len(rules['views']) + 1), rules['size'] + rules['header_px']), 'gray').save(os.path.join(out, it['id'] + '.png'))
            rep[it['id']] = {'ok': True, 'notes': [], 'gabarit': [1.63, 0.81, 0.4]}
        return rep


def tovar(koren, nomer, fayly=()):
    """Паспорт с пустым списком шагов и файлами модели в папке; `fayly` — ключи, записанные шагом forma."""
    papka = koren / nomer.replace(':', '_', 1)
    papka.mkdir(parents=True)
    d = P.novyj(nomer, 't')
    (papka / 'glb_syroy.glb').write_bytes(b'glTF')
    if fayly:
        for f in fayly:
            (papka / f'{f}.glb').write_bytes(b'glTF')
        d['shagi'].append({'imya': 'forma', 'status': 'ne_proshla', 'prichina': 'на глаз', 'vyhod': {f: [f'{f}.glb', 'a' * 64] for f in fayly}})
    p = P.Pasport(str(papka), d)
    with open(p.put, 'w', encoding='utf-8') as h:
        import json
        json.dump(d, h)
    return str(papka)


def test_kakoj_fajl_modeli_na_liste(tmp_path):
    syr = P.Pasport.otkryt(tovar(tmp_path, '1:11'), '1:11')
    post = P.Pasport.otkryt(tovar(tmp_path, '1:22', ['glb_postavlen']), '1:22')
    assert G.model(syr)[1] == 'glb_syroy'
    assert G.model(post)[1] == 'glb_postavlen'
    assert G.model(post, beret=False)[1] == 'glb_syroy', 'конвейер, не берущий поставленный при браке, показывает сырую'


def test_razmer_modeli_i_karty_v_podpisi(tmp_path):
    t = {'pasport': P.Pasport.otkryt(tovar(tmp_path, '1:11'), '1:11'), 'nomer': '1:11', 'nazvanie': 'Комод', 'slovo': 'с', 'klyuch': 'glb', 'kakoe_foto': 'нет'}
    t['pasport'].d['vhod']['razmery'] = {'sh': 163.0, 'v': 81.0}
    assert G.podpisi(1, t, [1.63, 0.81, 0.4])[1] == 'Размер, см — модель: Ш 163 × В 81 × Г 40 · карточка: Ш 163 × В 81 × Г —'
    assert 'модель: не измерено' in G.podpisi(1, t, G.izmerit(str(tmp_path / 'net.glb')))[1]


def test_listy_po_mestu_v_spiske_propuski_i_obzory(tmp_path):
    koren = tmp_path / 'progon'
    for i in range(1, 10):
        tovar(koren, f'1:{i}')
    spisok = tmp_path / 'spisok.txt'
    spisok.write_text('# шапка\n' + ''.join(f'1:{i}\tВещь {i}\n' for i in range(1, 10)) + '1:404\n', encoding='utf-8')
    tovary = G.tovary_iz_spiska(str(spisok), [str(tmp_path / 'net'), str(koren)])
    batch = FakeBatch(ne_risuet=('03',))
    res = G.sdelat(tovary, str(tmp_path / 'listy'), batch=batch)
    assert [(n, k) for n, k, _ in res['propushcheny']] == [(3, '1:3'), (10, '1:404')]
    assert [os.path.basename(p) for p in res['listy']][:3] == ['01-1_1.jpg', '02-1_2.jpg', '04-1_4.jpg']
    assert len(res['listy']) == 8 and len(res['obzory']) == 2                 # 8 нарисованных: 7 + 1
    assert [len(c[0]) for c in batch.calls] == [7, 2] and batch.calls[0][1] == 'fit'
    assert Image.open(res['obzory'][0]).width == G.SHIRINA_OBZORA
    assert Image.open(res['listy'][0]).height > Image.open(res['obzory'][0]).height / 7   # над рядом есть подписи


def test_papki_argumentami_i_kod_vyhoda(tmp_path, monkeypatch, capsys):
    papka = tovar(tmp_path, '1:11')
    monkeypatch.setattr(G, 'sdelat', lambda tovary, *a, **kw: {'listy': ['x'] * len([t for t in tovary if t[2]]), 'obzory': [],
                                                               'propushcheny': [(2, t[0], 'нет паспорта') for t in tovary if not t[2]]})
    assert G.main([papka, '--vyhod', str(tmp_path / 'o')]) == 0
    assert G.main([papka, str(tmp_path / '1_99'), '--vyhod', str(tmp_path / 'o')]) == 1
    assert 'ПРОПУЩЕН 2. 1_99' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        G.main(['--vyhod', str(tmp_path / 'o')])
