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
import logs_archive as la  # noqa: E402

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
    monkeypatch.setattr(B, 'VLADELEC_RE', BezPrefiksa(B.VLADELEC_RE, str(root)))    # имя теста со словом «vladel» попадает в путь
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


def test_perenos_logov_ne_udaljaet_fajly_vladelca_so_vtorogo_diska(disk):
    fajl(disk, 'hdd/vladelec-65/01.png')
    iz_reestra = fajl(disk, 'hdd/T-old/tg9-1-AQAD.jpg')
    fajl(disk, 'hdd/T-chuzhoe/render.png')
    reestr(disk, iz_reestra)
    assert la.keep_in(str(disk / 'hdd' / 'vladelec-65'))
    assert la.keep_in(str(disk / 'hdd' / 'T-old'))
    assert la.keep_in(str(disk / 'hdd' / 'T-chuzhoe')) == ''             # контроль: обычная папка удаляется по сроку


def test_bekapy_pri_chasovom_zapuske_est_nedelnyj(disk, monkeypatch):
    est, t0 = [], 1_700_000_000.0
    for den in range(30):
        for chas in range(24):
            seichas = t0 + den * 86400 + chas * 3600
            monkeypatch.setattr(B, 'NOW', seichas)
            if chas == 0:
                p = disk / f'db-{den:02d}.sql.gz'
                p.write_bytes(b'x')
                os.utime(p, (seichas, seichas))
                est.append(str(p))
            est, lishnie = B.two_keep(est)
            for f in lishnie:
                os.unlink(f)
        if den >= 13:
            vozrasty = sorted((seichas - os.path.getmtime(f)) / 86400 for f in est)
            assert vozrasty[0] < 1 and 6 < vozrasty[-1] < 14 and len(est) <= 3, (den, vozrasty)


def test_kazhdyj_vid_bekapa_schitaetsja_otdelno(disk, monkeypatch):
    monkeypatch.setattr(B, 'HOME', str(disk))
    vidy = [fajl(disk, 'backups/remlab-membank-1.tgz'), fajl(disk, 'backups/remlab-memory-1.tar.gz'),
            fajl(disk, 'backups/remlab-prev13-1.tgz'), fajl(disk, 'backups/remlab-devdb-1.sql.gz'), fajl(disk, 'remlab-backups/db-1.sql.gz')]
    B.step_a8(B.Live(), set())
    assert [p for p in vidy if not p.exists()] == []


def test_bekapy_ne_udaljajutsja_dazhe_s_apply_tolko_otchet(disk, monkeypatch, capsys):
    monkeypatch.setattr(B, 'HOME', str(disk))
    bekapy = [fajl(disk, f'remlab-backups/db-{i:02d}.sql.gz') for i in range(10)]
    for i, p in enumerate(bekapy):
        os.utime(p, (time.time() - i * 86400,) * 2)
    B.step_a8(B.Live(), set())
    assert [p for p in bekapy if not p.exists()] == []
    out = capsys.readouterr().out
    assert 'можно освободить' in out and '7 файлов' in out and 'НЕ удаляю' in out
    assert B.TOTAL.get('A8', 0) == 0                                        # в «убрано» отчёт не входит


def test_kopii_koda_ubiraet_tolko_worktree_prune(monkeypatch):
    zvali = []
    monkeypatch.setattr(B.subprocess, 'run', lambda cmd, **kw: zvali.append(cmd) or B.subprocess.CompletedProcess(cmd, 0, '', ''))
    for apply_ in (False, True):
        monkeypatch.setattr(B, 'APPLY', apply_)
        monkeypatch.setattr(B, 'LOG', os.devnull)
        B.step_a2(None, set())
    assert [Path(c[1]).name for c in zvali] == ['worktree_prune.py'] * 2
    assert [c[2:] for c in zvali] == [[], ['--apply']]
    assert (OPS / 'worktree_prune.py').is_file()


def test_junit_zovet_skript_iz_tools_ops():
    units = OPS.parents[1] / 'infra' / 'server' / 'dev-disk'
    service = (units / 'chistka-pakardev.service').read_text(encoding='utf-8')
    start = [ln for ln in service.splitlines() if ln.startswith('ExecStart=')]
    assert start == ['ExecStart=/usr/bin/python3 %h/igor/remlab/tools/ops/chistka_pakardev.py --apply']
    assert 'OnCalendar=*-*-* *:40:00' in (units / 'chistka-pakardev.timer').read_text(encoding='utf-8')


def test_rm_path_ne_udaljaet_katalog_s_fajlom_vladelca(disk):
    svoj = fajl(disk, 'tmp/rabota/iz-reestra.jpg')
    reestr(disk, svoj)
    with pytest.raises(RuntimeError):
        B.rm_path(str(disk / 'tmp' / 'rabota'))
    assert svoj.exists()
    lishnij = fajl(disk, 'tmp/pusto/a.txt')
    B.rm_path(str(lishnij.parent))
    assert not lishnij.parent.exists()


def test_verhnjaja_papka_kopija_git_ne_trogaetsja(disk):
    fajl(disk, 'logs/balkon-wt/.git')
    novyj = fajl(disk, 'logs/balkon-wt/kadry/ne-zakommichen.png')          # незакоммиченная картинка рабочего
    lishnee = fajl(disk, 'logs/balkon-bez-git/kadry/render.png')
    prognat(disk)
    assert novyj.exists() and not lishnee.exists()


@pytest.mark.parametrize('papka', ['sovet-vladelca', 'ot-vladeltsa', 'Фото-ВЛАДЕЛЬЦА'])
def test_ljuboe_imja_so_slovom_vladelec_hranitsja(disk, papka):
    kadry = fajl(disk, f'logs/{papka}/kadry.zip')
    prognat(disk)
    assert kadry.exists()
    assert la.keep_in(str(kadry.parent))


def test_zadacha_iz_plan_zadach_i_svezhih_brifov_v_rabote(disk, monkeypatch):
    monkeypatch.setattr(B, 'HOME', str(disk))
    monkeypatch.setattr(B, 'REPO', str(disk / 'repo'))
    def tekst(rel, s, staryj=False):
        p = fajl(disk, rel, staryj)
        p.write_text(s, encoding='utf-8')
        if staryj:
            os.utime(p, (STARO, STARO))
    tekst('repo/.memory_bank/plan-zadach.md', 'сейчас: T-20261212-18-konvejery', staryj=True)   # план задач берётся любой давности
    tekst('repo/.memory_bank/_intake/brief-T-20261212-21.md', 'без номера внутри')
    tekst('remlab-logs/sovet-common/brief-c3.md', 'задача T-20261212-22')
    tekst('remlab-logs/T-20261212-23/brief-r7.md', 'делай')
    tekst('repo/.memory_bank/_intake/brief-T-20261101-07.md', 'T-20261101-07', staryj=True)
    nuzhnye = [fajl(disk, f'logs/{n}/list.jpg') for n in ('T-20261212-18', 'T-20261212-21', 'T-20261212-22-clore', 'T-20261212-23')]
    davnjaja = fajl(disk, 'logs/T-20261101-07/list.jpg')
    sostarit(disk / 'logs')
    C.old_runs('A1', [str(disk / 'logs')], B.Live(), B.active_plan_names(), True, 2, time.time() + 60)
    assert [p for p in nuzhnye if not p.exists()] == []
    assert not davnjaja.exists()                                              # контроль: бриф старше 7 суток не держит


def test_arhiv_chistitsja_po_svobodnomu_na_vtorom_diske(disk):
    imena = lambda *a, **kw: [s for _, ss in C.shagi(*a, **kw) for s in ss]
    assert 'HDD' in imena(1, 3.4) and 'A6' not in imena(1, 3.4)                # на / просторно, а архив полон
    assert 'HDD' not in imena(3, 120.0) and 'A6' in imena(3, 120.0)
    assert 'HDD' not in imena(4, None)                                             # диск не смонтирован
    assert 'HDD' in imena(1, 120.0, vse=True) and 'HDD' in imena(1, 120.0, only=['HDD'])


def test_otchet_udaleno_iz_arhiva_s_papkami(disk):
    fajl(disk, 'remlab-logs-arhiv/T-old/render.png').write_bytes(b'x' * (3 * 1048576))
    os.utime(disk / 'remlab-logs-arhiv/T-old/render.png', (STARO, STARO))
    sostarit(disk / 'remlab-logs-arhiv')
    vzjato = C.old_runs('HDD', [str(disk / 'remlab-logs-arhiv')], B.Live(), set(), True, 2, time.time() + 60)
    assert C.arhiv_itog(vzjato, True) == 'удалено из архива 0.0 ГБ, папки (1): remlab-logs-arhiv/T-old 0.00'
    assert C.arhiv_itog([], False) == 'удалил бы из архива 0.0 ГБ, папки (0): нет'
