"""Тесты автоочистки `tools/ops/chistka_pakardev.py` + `blok1.py` (T-20261213-disk): файлы владельца не удаляются.

13.12 05:22 шаг A1 стёр 8 картинок владельца из vladelec-fajly: защиты этой папки не было. Всё — во временной папке, настоящий диск не трогаем.
Запуск: `python -m pytest tools/ops/tests/test_chistka_pakardev.py -q -p no:cacheprovider`."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import blok1 as B  # noqa: E402
import chistka_pakardev as C  # noqa: E402

STARO = time.time() - 30 * 86400


class BezPrefiksa:
    """PROTECT_RE («75», к1–к4) — только по пути внутри временной папки: её номер (pytest-75) не должен решать исход."""

    def __init__(self, re_, prefix):
        self.re_, self.prefix = re_, prefix

    def search(self, s):
        return self.re_.search(s.replace(self.prefix, ''))


@pytest.fixture
def disk(tmp_path, monkeypatch):
    root = Path(os.path.realpath(tmp_path))
    monkeypatch.setattr(B, 'PROTECT_RE', BezPrefiksa(B.PROTECT_RE, str(root)))
    monkeypatch.setattr(B, 'LOG', str(root / 'zhurnal.log'))
    monkeypatch.setattr(B, '_REESTR', {})
    monkeypatch.setattr(B, 'APPLY', True)
    monkeypatch.setattr(B, 'TOTAL', {})
    monkeypatch.setattr(B, 'SKIPS', {})
    monkeypatch.setenv('REMLAB_VLADELEC', str(root / 'reestr.json'))
    return root


def fajl(root, rel, staryj=True):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'x' * 100)
    if staryj:
        os.utime(p, (STARO, STARO))
    return p


def sostarit(root):
    for r, dirs, _ in os.walk(root, topdown=False):
        for d in dirs:
            os.utime(os.path.join(r, d), (STARO, STARO))


def reestr(root, *puti):
    (root / 'reestr.json').write_text(json.dumps([{'tg': str(i), 'fajl': str(p)} for i, p in enumerate(puti)]), encoding='utf-8')


def prognat(root):
    sostarit(root / 'logs')
    C.old_runs('A1', [str(root / 'logs')], B.Live(), set(), True, 2, time.time() + 60)


def test_fajly_vladelca_ostajutsja_prochee_ubiraetsja(disk):
    svoi = [fajl(disk, 'logs/vladelec-fajly/tg1.jpg'),                 # папка реестра
            fajl(disk, 'logs/vladelec-65/01.png'),                     # vladelec-*
            fajl(disk, 'logs/T-x/vladelec-foto.jpg'),                  # по имени файла
            fajl(disk, 'logs/T-x/iz-reestra.jpg'),                     # в реестре, лежит в обычной папке
            fajl(disk, 'logs/T-x/site/pkg/po-reestru.png'),            # в реестре внутри тяжёлого каталога
            fajl(disk, 'logs/T-x/mesh_hunyuan.glb')]
    reestr(disk, svoi[0], svoi[3], svoi[4])
    lishnee = [fajl(disk, 'logs/T-x/render.png'), fajl(disk, 'logs/T-x/model.glb'), fajl(disk, 'logs/T-x/node_modules/a/b.js')]
    tekst = fajl(disk, 'logs/T-x/otchet.md')
    prognat(disk)
    assert [p for p in svoi if not p.exists()] == []
    assert [p for p in lishnee if p.exists()] == []                    # контроль: чистка действительно работала
    assert tekst.exists()


def test_fajl_iz_reestra_perenesennyj_v_druguju_papku(disk):
    reestr(disk, disk / 'logs/vladelec-fajly/tg7-123-AQAD.jpg')
    kopija = fajl(disk, 'logs/T-y/tg7-123-AQAD.jpg')
    drugoe = fajl(disk, 'logs/T-y/drugoe.jpg')
    prognat(disk)
    assert kopija.exists() and not drugoe.exists()


def test_reestr_bityj_nichego_ne_udaljaem(disk):
    (disk / 'reestr.json').write_text('{не json', encoding='utf-8')
    p = fajl(disk, 'logs/T-z/render.png')
    prognat(disk)
    assert p.exists()


def test_bez_reestra_rabotaet_po_imeni(disk):
    svoj = fajl(disk, 'logs/vladelec-fajly/tg1.jpg')
    lishnee = fajl(disk, 'logs/T-z/render.png')
    prognat(disk)
    assert svoj.exists() and not lishnee.exists()


def test_rm_path_ne_udaljaet_katalog_s_fajlom_vladelca(disk):
    svoj = fajl(disk, 'tmp/rabota/iz-reestra.jpg')
    reestr(disk, svoj)
    with pytest.raises(RuntimeError):
        B.rm_path(str(disk / 'tmp' / 'rabota'))
    assert svoj.exists()
    lishnij = fajl(disk, 'tmp/pusto/a.txt')
    B.rm_path(str(lishnij.parent))
    assert not lishnij.parent.exists()
