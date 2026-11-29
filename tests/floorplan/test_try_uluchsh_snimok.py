"""Сборщик снимка читателя П (`tools/floorplan/try_uluchsh_snimok.py`): база побайтно, правка build_message ровно одна, строка Б в снимке, ZHIVOY не тронут."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))

import try_uluchsh_snimok as S  # noqa: E402

OA_BASE = '''import base64
import os

HOME = "%s"


''' + S.OLD_BM + '''

def one(cid, key, prompt, img):
    if True:
''' + S.OLD_CALL + '''        return msg
'''


def sums_text(d: Path) -> str:
    rows = []
    for p in sorted(d.rglob('*')):
        rel = str(p.relative_to(d))
        if p.is_file() and rel not in ('SHA256SUMS', 'SNIMOK.md'):
            rows.append('%s  %s\n' % (hashlib.sha256(p.read_bytes()).hexdigest(), rel))
    return ''.join(rows)


@pytest.fixture
def base(tmp_path):
    b = tmp_path / 'voronka' / 'versii-kandidat' / '20261129-0953-baza'
    (b / 'tools' / 'floorplan').mkdir(parents=True)
    (b / 'tools' / 'floorplan' / 'opus_agent.py').write_text(OA_BASE % b, encoding='utf-8')
    (b / 'run_sb100.agent.py').write_text('P = "%s/tools"\n' % b, encoding='utf-8')
    (b / 'reader_v2.py').write_text('x = 1\n', encoding='utf-8')
    (b / 'KAK-ZAPUSKAT.md').write_text('cd %s\n' % b, encoding='utf-8')
    (b / 'MANIFEST.md').write_text('# база\n', encoding='utf-8')
    (b / 'SHA256SUMS').write_text(sums_text(b), encoding='utf-8')
    zh = tmp_path / 'voronka' / 'ZHIVOY'
    zh.write_text('versii-kandidat/%s\n%s\n' % (b.name, hashlib.sha256((b / 'SHA256SUMS').read_bytes()).hexdigest()), encoding='utf-8')
    return b, zh


def test_sobrat(base, tmp_path, monkeypatch):
    b, zh = base
    zh0 = zh.read_bytes()
    dest = tmp_path / 'voronka' / 'versii' / '20261129-1500-uluchsh-P'
    r = S.sobrat(zh, dest, zhivoy=zh)
    assert zh.read_bytes() == zh0
    assert r['files'] == 6
    sums = S.read_sums(dest)
    assert set(sums) == {'tools/floorplan/opus_agent.py', 'tools/floorplan/STROKA-B3.txt', 'run_sb100.agent.py', 'reader_v2.py', 'KAK-ZAPUSKAT.md', 'MANIFEST.md'}
    for rel, h in sums.items():
        assert hashlib.sha256((dest / rel).read_bytes()).hexdigest() == h, rel
    assert str(b) not in (dest / 'run_sb100.agent.py').read_text(encoding='utf-8') and str(dest) in (dest / 'run_sb100.agent.py').read_text(encoding='utf-8')
    assert (dest / 'reader_v2.py').read_bytes() == (b / 'reader_v2.py').read_bytes()
    assert hashlib.md5((dest / 'tools/floorplan/STROKA-B3.txt').read_bytes()).hexdigest() == S.STROKA_MD5
    oa = (dest / 'tools/floorplan/opus_agent.py').read_text(encoding='utf-8')
    assert oa.count('def build_message(prompt, img, cid=None):') == 1 and oa.count(S.NEW_CALL) == 1 and S.OLD_BM not in oa

    # сообщение читателя П: задание → строка Б → PNG схемы → JPEG листа
    spec = importlib.util.spec_from_file_location('oa_p', dest / 'tools/floorplan/opus_agent.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    png = tmp_path / 'shema.png'
    png.write_bytes(b'\x89PNG fake')
    monkeypatch.setenv('TRY_ULUCHSH_SHEMA', str(png))
    c = m.build_message('ZADANIE', b'\xff\xd8jpeg', 'try-x__b')['message']['content']
    assert [x['type'] for x in c] == ['text', 'text', 'image', 'image']
    assert c[0]['text'] == 'ZADANIE' and c[1]['text'].startswith('Первая картинка — чистая перерисовка')
    assert c[2]['source']['media_type'] == 'image/png' and base64.b64decode(c[2]['source']['data']) == b'\x89PNG fake'
    assert c[3]['source']['media_type'] == 'image/jpeg' and base64.b64decode(c[3]['source']['data']) == b'\xff\xd8jpeg'
    monkeypatch.delenv('TRY_ULUCHSH_SHEMA')
    with pytest.raises(KeyError):
        m.build_message('ZADANIE', b'x', 'try-x__b')          # без схемы — отказ, не тихое чтение без неё


def test_otkaz_baza_ne_sverena(base, tmp_path):
    b, zh = base
    (b / 'reader_v2.py').write_text('x = 2\n', encoding='utf-8')
    with pytest.raises(S.Otkaz, match='SHA256SUMS|sha256'):
        S.sobrat(zh, tmp_path / 'out', zhivoy=zh)
    assert not (tmp_path / 'out').exists()


def test_otkaz_ukazatel_ne_tot(base, tmp_path):
    b, zh = base
    zh.write_text('versii-kandidat/%s\n%s\n' % (b.name, '0' * 64), encoding='utf-8')
    with pytest.raises(S.Otkaz, match='указател'):
        S.sobrat(zh, tmp_path / 'out', zhivoy=zh)


def test_otkaz_pravka_ne_odna(base, tmp_path):
    b, zh = base
    oa = b / 'tools' / 'floorplan' / 'opus_agent.py'
    oa.write_text(oa.read_text(encoding='utf-8') + '\n' + S.OLD_CALL, encoding='utf-8')
    (b / 'SHA256SUMS').write_text(sums_text(b), encoding='utf-8')
    with pytest.raises(S.Otkaz, match='ровно 1'):
        S.sobrat(b, tmp_path / 'out', zhivoy=zh)


def test_otkaz_dest_ne_pust(base, tmp_path):
    b, zh = base
    d = tmp_path / 'out'
    d.mkdir()
    (d / 'x').write_text('1')
    with pytest.raises(S.Otkaz, match='не пуста'):
        S.sobrat(b, d, zhivoy=zh)
