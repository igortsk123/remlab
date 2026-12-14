"""Перенос решения на пересчитанную модель: только когда меш тот же и ни один пиксель не сдвинулся больше чем на 2/255."""
import io
import json
import os
import struct
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import perenos_reshenij as P  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402

N = '112923:1111111111111111'


def tekstura(format='PNG', razmer=8, pyatno=(0, 0), quality=80, fon=100):
    """Серая картинка; `pyatno` = (канал, сдвиг) одного пикселя, `fon` — яркость всей картинки."""
    im = Image.new('RGBA' if format == 'PNG' else 'RGB', (razmer, razmer), (fon, fon, fon, 200) if format == 'PNG' else (fon, fon, fon))
    p = list(im.getpixel((3, 3)))
    p[pyatno[0]] += pyatno[1]
    im.putpixel((3, 3), tuple(p))
    b = io.BytesIO()
    im.save(b, format, **({'quality': quality} if format == 'JPEG' else {}))
    return b.getvalue()


def glb(kartinka, geom=b'geom', cvet=1.0, versiya='a'):
    dop = lambda b: b + b'\0' * (-len(b) % 4)
    j = {'asset': {'version': '2.0', 'extras': {'v': versiya}}, 'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [cvet, 1, 1, 1]}}],
         'buffers': [{'byteLength': len(dop(geom)) + len(dop(kartinka))}], 'images': [{'bufferView': 1, 'mimeType': 'image/png'}],
         'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(geom)}, {'buffer': 0, 'byteOffset': len(dop(geom)), 'byteLength': len(kartinka)}]}
    t = json.dumps(j).encode()
    t += b' ' * (-len(t) % 4)
    b = dop(geom) + dop(kartinka)
    return struct.pack('<4sII', b'glTF', 2, 28 + len(t) + len(b)) + struct.pack('<I4s', len(t), b'JSON') + t + struct.pack('<I4s', len(b), b'BIN\0') + b


def para(tmp_path, cvet_kw=None, glb_kw=None, stroka=None, **obshchee):
    """Архив «до» и папка товара «после»; `cvet_kw` / `glb_kw` — что изменил пересчёт в glb_cvet и glb.glb."""
    arhiv, papka = tmp_path / 'arhiv', tmp_path / 'progon' / N.replace(':', '_')
    do = arhiv / 'k1' / N.replace(':', '_')
    do.mkdir(parents=True)
    papka.mkdir(parents=True)
    (do / 'glb_cvet.glb').write_bytes(glb(tekstura()))
    (do / 'glb.glb').write_bytes(glb(tekstura('JPEG')))
    ck, gk = dict(cvet_kw or {}), dict(glb_kw or {})
    (papka / 'glb_cvet.glb').write_bytes(glb(ck.pop('kartinka', tekstura()), **ck, **obshchee))
    (papka / 'glb.glb').write_bytes(glb(gk.pop('kartinka', tekstura('JPEG')), **{'versiya': 'b', **gk, **obshchee}))
    staryj = K.sha_fayla(str(do / 'glb.glb'))[:12]
    (arhiv / 'opis.jsonl').write_text(json.dumps({'k': 'k1', 'nomer': N, 'itog': 'годен', 'sha_glb': staryj, 'papka': str(papka)}) + '\n', encoding='utf-8')
    z = {'nomer': N, 'itog': 'годен', 'kto': 'директор', 'pochemu': 'хорош', 'sha_glb': staryj, **(stroka or {})}
    (tmp_path / 'itogi.jsonl').write_text(json.dumps(z, ensure_ascii=False), encoding='utf-8')          # без перевода строки в конце
    n = {'shtatnaya': str(tmp_path / 'pamyat'), 'konvejery': [{'klyuch': 'k1', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}
    (tmp_path / 'konvejery.json').write_text(json.dumps(n), encoding='utf-8')
    return str(arhiv), str(tmp_path / 'konvejery.json'), n, papka, staryj


def test_perenos_pri_sdvige_na_dva_urovnya(tmp_path):
    arhiv, nastr, n, papka, staryj = para(tmp_path, cvet_kw={'kartinka': tekstura(pyatno=(0, 2))}, glb_kw={'kartinka': tekstura('JPEG', pyatno=(0, 9))})
    itogi = tmp_path / 'itogi.jsonl'
    bylo = itogi.read_bytes()
    assert [z['pochemu'] for z in P.vypolnit(arhiv, nastr)['perenos']] == ['±2/255']
    assert itogi.read_bytes() == bylo                                                   # без --pisat только отчёт
    P.vypolnit(arhiv, nastr, pisat=True)
    stroki = [json.loads(s) for s in itogi.read_text(encoding='utf-8').splitlines()]
    novyj = K.sha_fayla(str(papka / 'glb.glb'))[:12]
    assert len(stroki) == 2 and stroki[1] == {'nomer': N, 'itog': 'годен', 'kto': 'директор', 'sha_glb': novyj, 'perenos_ot': staryj,
                                              'pochemu': 'перенос: тот же меш, текстура ±2/255. Было: хорош'}
    assert [z['itog'] for z in RC._stroki(n, 'k1', N, {novyj})] == ['годен']
    assert list(P.vypolnit(arhiv, nastr, pisat=True)) == ['derzhitsya']                 # повторный запуск строк не плодит
    assert len(itogi.read_text(encoding='utf-8').splitlines()) == 2


@pytest.mark.parametrize('izmenenie, pochemu', [
    ({'cvet_kw': {'kartinka': tekstura(pyatno=(0, 3))}}, 'отличается на 3/255'),                  # один пиксель одного канала
    ({'cvet_kw': {'kartinka': tekstura(pyatno=(3, -3))}}, 'отличается на 3/255'),                 # прозрачность — тоже канал
    ({'cvet_kw': {'kartinka': tekstura(razmer=16)}}, 'размер текстуры'),
    ({'cvet_kw': {'geom': b'drug'}}, 'геометрия'),
    ({'glb_kw': {'cvet': 0.5}}, 'геометрия, UV, материалы'),
    ({'cvet_kw': {'kartinka': tekstura(pyatno=(0, 1))}, 'glb_kw': {'kartinka': tekstura('JPEG', quality=60)}}, 'упаковка текстуры другая'),
    ({'glb_kw': {'kartinka': tekstura('JPEG', fon=104)}}, 'в среднем отличается на 4.0/255'),     # та же glb_cvet, а на странице светлее
])
def test_na_glaz_i_strok_ne_pishet(tmp_path, izmenenie, pochemu):
    arhiv, nastr, _, _, _ = para(tmp_path, **izmenenie)
    bylo = (tmp_path / 'itogi.jsonl').read_bytes()
    itog = P.vypolnit(arhiv, nastr, pisat=True)
    assert list(itog) == ['glaz'] and pochemu in itog['glaz'][0]['pochemu'], itog
    assert (tmp_path / 'itogi.jsonl').read_bytes() == bylo


def test_poslednyaya_stroka_ne_reshenie(tmp_path):
    arhiv, nastr, _, _, _ = para(tmp_path, cvet_kw={'kartinka': tekstura(pyatno=(0, 1))}, stroka={'itog': 'на проверке'})
    assert 'переносить нечего' in P.vypolnit(arhiv, nastr)['glaz'][0]['pochemu']


def test_bekap_i_otmena(tmp_path, capsys):
    arhiv, nastr, n, papka, staryj = para(tmp_path, cvet_kw={'kartinka': tekstura(pyatno=(0, 1))})
    itogi = tmp_path / 'itogi.jsonl'
    bylo = itogi.read_bytes()
    kopii = lambda: sorted(tmp_path.glob('itogi.jsonl.bak-*'))
    P.vypolnit(arhiv, nastr)
    assert not kopii()                                                                   # отчёт ничего не пишет
    P.vypolnit(arhiv, nastr, pisat=True)
    assert [p.read_bytes() for p in kopii()] == [bylo]                                   # копия — до первой строки
    P.main(['--otmenit', '--nastrojka', nastr])
    assert 'убрано строк переноса: 1' in capsys.readouterr().out
    assert itogi.read_bytes() == bylo + b'\n'                                            # строка человека на месте
    assert len(kopii()) == 2 and b'perenos_ot' in kopii()[-1].read_bytes()
    assert list(RC._stroki(n, 'k1', N, {K.sha_fayla(str(papka / 'glb.glb'))[:12]})) == []
    assert P.otmenit(nastr) == {} and len(kopii()) == 2                                  # убирать нечего — файл не трогаем


def test_otmena_ne_stiraet_reshenie_dopisannoe_tem_vremenem(tmp_path, monkeypatch):
    itogi = tmp_path / 'itogi.jsonl'
    itogi.write_bytes(b'{"nomer": "1:1", "itog": "ok"}\n{"nomer": "1:2", "itog": "ok", "perenos_ot": "a"}\n')
    nastr = tmp_path / 'konvejery.json'
    nastr.write_text(json.dumps({'konvejery': [{'klyuch': 'k1', 'itogi': [str(itogi)]}]}), encoding='utf-8')
    bekap = P.bekap

    def s_dopiskoj(put):                                               # решение пришло между чтением и заменой файла, мимо замка
        monkeypatch.setattr(P, 'bekap', bekap)
        with open(put, 'ab') as f:
            f.write(b'{"nomer": "1:3", "itog": "brak"}\n')
        return bekap(put)

    monkeypatch.setattr(P, 'bekap', s_dopiskoj)
    assert P.otmenit(str(nastr)) == {str(itogi): 1}
    assert [json.loads(s)['nomer'] for s in itogi.read_text(encoding='utf-8').splitlines()] == ['1:1', '1:3']
