"""Решение человека не теряется, когда та же модель пересобрана с другими метаданными (урок 1360 п. 6), и не переезжает на другую."""
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as PS  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

N = '112923:1111111111111111'


def glb(versiya='a', cvet=1.0, dannye=b'geom'):
    j = {'asset': {'version': '2.0', 'extras': {'remlab': {'versiya_koda': versiya}}}, 'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [cvet, 1, 1, 1]}}]}
    t = json.dumps(j).encode()
    t += b' ' * (-len(t) % 4)
    b = dannye + b'\0' * (-len(dannye) % 4)
    return struct.pack('<4sII', b'glTF', 2, 28 + len(t) + len(b)) + struct.pack('<I4s', len(t), b'JSON') + t + struct.pack('<I4s', len(b), b'BIN\0') + b


SLUCHAI = [({'versiya': 'новая версия кода'}, True),      # + только метаданные
           ({'dannye': b'drug'}, False),                  # − другая геометрия или текстура
           ({'cvet': 0.5}, False)]                        # − другой материал


@pytest.mark.parametrize('izmenenie, ta_zhe', SLUCHAI)
def test_sha_soderzhimogo(tmp_path, izmenenie, ta_zhe):
    a, b = tmp_path / 'a.glb', tmp_path / 'b.glb'
    a.write_bytes(glb())
    b.write_bytes(glb(**izmenenie))
    assert K.sha_fayla(str(a)) != K.sha_fayla(str(b))
    assert (K.sha_soderzhimogo(str(a)) == K.sha_soderzhimogo(str(b))) is ta_zhe


@pytest.mark.parametrize('syraya', [True, False])                              # у модели кодом сырой копии нет
@pytest.mark.parametrize('izmenenie, ta_zhe', SLUCHAI)
def test_reshenie_nahoditsya_posle_perezapisi_toj_zhe_modeli(tmp_path, izmenenie, ta_zhe, syraya):
    papka = tmp_path / 'progon' / N.replace(':', '_')
    papka.mkdir(parents=True)
    model = papka / 'glb.glb'
    model.write_bytes(glb())
    if syraya:
        (papka / 'glb_syroy.glb').write_bytes(glb(dannye=b'syraya'))
    staryj = K.sha_fayla(str(model))

    def zapis(sha):
        return {'imya': 'forma', 'status': 'proshla', 'vhod_sha': 'v', 'vyhod': {'glb': ['glb.glb', sha]}}

    d = PS.novyj(N)                                                          # паспорт прежнего кода: карты содержимого в нём нет
    d['shagi'] = [zapis(staryj)]
    (papka / 'pasport.json').write_text(json.dumps(d), encoding='utf-8')
    (tmp_path / 'itogi.jsonl').write_text(json.dumps({'nomer': N, 'itog': 'годен', 'kto': 'директор', 'sha_glb': staryj[:12]}, ensure_ascii=False) + '\n', encoding='utf-8')
    n = {'shtatnaya': str(tmp_path / 'pamyat'), 'konvejery': [{'klyuch': 'k1', 'nazvanie': 'проба', 'progony': [str(tmp_path / 'progon')], 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}
    nastrojka = tmp_path / 'konvejery.json'
    nastrojka.write_text(json.dumps(n), encoding='utf-8')

    pas = PS.Pasport.otkryt(str(papka), N)
    model.write_bytes(glb(**izmenenie))                                      # пересчёт перезаписал файл
    pas.d['shagi'] = [zapis(K.sha_fayla(str(model)))]
    pas.zapisat()
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))

    assert RC.o_forme(n, 'k1', d) == ('ok' if ta_zhe else None)
    r = RC.naiti('k1', N, [str(model)], str(nastrojka))
    assert (r and r['vid']) == ('ok' if ta_zhe else None)
    t = SK.tovary_konvejera(n['konvejery'][0], {}, SK.Otpechatki({}), {}, {}, str(tmp_path / 'out'))
    (v,) = t[N]['versii'].values()
    assert bool(v.get('odobrena')) is ta_zhe, v
