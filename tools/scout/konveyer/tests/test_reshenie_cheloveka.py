"""Решение человека о модели для шагов конвейера: только его строка, только о той модели, последняя главнее. Без сети и настоящих моделей."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402

N = '112923:1111111111111111'


def fajl(tmp_path, imya, chto):
    p = tmp_path / imya
    p.write_bytes(chto)
    return str(p)


def nastrojka(tmp_path, *stroki):
    (tmp_path / 'itogi.jsonl').write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in stroki), encoding='utf-8')
    n = {'shtatnaya': str(tmp_path / 'stranica'), 'konvejery': [{'klyuch': 'k3', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}
    return fajl(tmp_path, 'konvejery.json', json.dumps(n).encode())


def test_po_sha_i_po_failu_poslednee_glavnee(tmp_path):
    a, b = fajl(tmp_path, 'a.glb', b'a' * 100), fajl(tmp_path, 'b.glb', b'b' * 100)
    n = nastrojka(tmp_path, {'nomer': N, 'itog': 'брак', 'kto': 'директор', 'glb': a},
                  {'nomer': N, 'itog': 'годен', 'kto': 'Владелец', 'sha_glb': RC._sha(a), 'pochemu': 'как на фото'})
    r = RC.naiti('k3', N, [a], n)
    assert (r['vid'], r['kto']) == ('ok', 'владелец') and RC.pometka(r) == 'принят глазом (владелец): как на фото'
    assert RC.naiti('k3', N, [b], n) is None            # о другой модели решение не переносится
    assert RC.naiti('k1', N, [a], n) is None            # чужой конвейер
    assert RC.naiti('k3', '1:2', [a], n) is None


def test_zapis_programmy_i_stroka_bez_itoga_ne_reshenie(tmp_path):
    a = fajl(tmp_path, 'a.glb', b'a' * 100)
    n = nastrojka(tmp_path, {'nomer': N, 'itog': 'годен', 'glb': a}, {'nomer': N, 'kto': 'директор', 'glb': a, 'pochemu': 'уточнение'})
    assert RC.naiti('k3', N, [a], n) is None


def test_stroka_bez_ssylki_po_pamyati_stranicy(tmp_path):
    a = fajl(tmp_path, 'a.glb', b'a' * 100)
    z = {'nomer': N, 'itog': 'годен', 'kto': 'директор'}
    n = nastrojka(tmp_path, z)
    assert RC.naiti('k3', N, [a], n) is None            # привязки нет — ни к какой модели
    (tmp_path / 'stranica').mkdir()
    (tmp_path / 'stranica' / 'versii.json').write_text(json.dumps({'privyazki': {'k3': {json.dumps(z, ensure_ascii=False, sort_keys=True): RC._sha(a)}}}), encoding='utf-8')
    assert RC.naiti('k3', N, [a], n)['vid'] == 'ok'


def test_klyuch_po_faylu_shagov():
    assert (RC.klyuch_po_shagam('/x/shagi.json'), RC.klyuch_po_shagam('/x/shagi-k4.json')) == ('k1', 'k4')
