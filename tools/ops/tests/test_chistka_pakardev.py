"""Тесты автоочистки `tools/ops/chistka_pakardev.py` + `blok1.py` (T-20261213-disk): файлы владельца не удаляются.

13.12 05:22 шаг A1 стёр 8 картинок владельца из vladelec-fajly: защиты этой папки не было. Всё — во временной папке, настоящий диск не трогаем.
Запуск: `python -m pytest tools/ops/tests/test_chistka_pakardev.py -q -p no:cacheprovider`."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import blok1 as B  # noqa: E402
import chistka_pakardev as C  # noqa: E402
import logs_archive as la  # noqa: E402
import glb_kopii as GK  # noqa: E402

RESHENIE = GK.Kopii.reshenie        # настоящее: в общих тестах копии не проверяются (файлы там одинаковые по байтам)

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
    monkeypatch.setattr(B, '_METKI', {})
    monkeypatch.setattr(B, 'APPLY', True)
    monkeypatch.setattr(GK, '_OBSHCHIE', None)
    monkeypatch.setattr(GK, 'HOME', str(root))
    monkeypatch.setattr(GK, 'LOGS', str(root / 'logs'))
    monkeypatch.setattr(GK, 'HDD', (str(root / 'hdd'),))
    monkeypatch.setattr(GK, 'SHA_FAJL', str(root / 'sha.json'))
    monkeypatch.setattr(GK, 'REPO', str(root / 'repo'))
    monkeypatch.setattr(GK.Kopii, 'reshenie', lambda self, p, ushlo: (True, 'копия', p))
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
    svoi = [fajl(disk, 'logs/vladelec-fajly/tg1.png'),                 # папка реестра
            fajl(disk, 'logs/vladelec-65/01.png'),                     # vladelec-*
            fajl(disk, 'logs/T-20260101-x/vladelec-foto.png'),                  # по имени файла
            fajl(disk, 'logs/T-20260101-x/iz-reestra.png'),                     # в реестре, лежит в обычной папке
            fajl(disk, 'logs/T-20260101-x/site/pkg/po-reestru.png'),            # в реестре внутри тяжёлого каталога
            fajl(disk, 'logs/T-20260101-x/mesh_hunyuan.glb')]
    reestr(disk, svoi[0], svoi[3], svoi[4])
    lishnee = [fajl(disk, 'logs/T-20260101-x/render.png'), fajl(disk, 'logs/T-20260101-x/model.glb'), fajl(disk, 'logs/T-20260101-x/node_modules/a/b.js')]
    tekst = fajl(disk, 'logs/T-20260101-x/otchet.md')
    prognat(disk)
    assert [p for p in svoi if not p.exists()] == []
    assert [p for p in lishnee if p.exists()] == []                    # контроль: чистка действительно работала
    assert tekst.exists()


def test_fajl_iz_reestra_perenesennyj_v_druguju_papku(disk):
    reestr(disk, disk / 'logs/vladelec-fajly/tg7-123-AQAD.png')
    kopija = fajl(disk, 'logs/T-20260101-y/tg7-123-AQAD.png')
    drugoe = fajl(disk, 'logs/T-20260101-y/drugoe.png')
    prognat(disk)
    assert kopija.exists() and not drugoe.exists()


def test_reestr_bityj_nichego_ne_udaljaem(disk):
    (disk / 'reestr.json').write_text('{не json', encoding='utf-8')
    p = fajl(disk, 'logs/T-20260101-z/render.png')
    prognat(disk)
    assert p.exists()


def test_bez_reestra_rabotaet_po_imeni(disk):
    svoj = fajl(disk, 'logs/vladelec-fajly/tg1.png')
    lishnee = fajl(disk, 'logs/T-20260101-z/render.png')
    prognat(disk)
    assert svoj.exists() and not lishnee.exists()


def test_perenos_logov_ne_udaljaet_fajly_vladelca_so_vtorogo_diska(disk):
    fajl(disk, 'hdd/vladelec-65/01.png')
    iz_reestra = fajl(disk, 'hdd/T-20260101-old/tg9-1-AQAD.jpg')
    fajl(disk, 'hdd/T-20260101-chuzhoe/render.png')
    reestr(disk, iz_reestra)
    assert la.keep_in(str(disk / 'hdd' / 'vladelec-65'))
    assert la.keep_in(str(disk / 'hdd' / 'T-20260101-old'))
    assert la.keep_in(str(disk / 'hdd' / 'T-20260101-chuzhoe')) == ''             # контроль: обычная папка удаляется по сроку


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
    fajl(disk, 'logs/T-20260101-wt/.git')
    novyj = fajl(disk, 'logs/T-20260101-wt/kadry/ne-zakommichen.png')          # незакоммиченная картинка рабочего
    lishnee = fajl(disk, 'logs/T-20260101-bez-git/kadry/render.png')
    prognat(disk)
    assert novyj.exists() and not lishnee.exists()


@pytest.mark.parametrize('papka', ['sovet-vladelca', 'ot-vladeltsa', 'Фото-ВЛАДЕЛЬЦА'])
def test_ljuboe_imja_so_slovom_vladelec_hranitsja(disk, papka):
    kadry = fajl(disk, f'logs/T-20260101-a/{papka}/kadry.png')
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
    nuzhnye = [fajl(disk, f'logs/{n}/kadr.png') for n in ('T-20261212-18', 'T-20261212-21', 'T-20261212-22-clore', 'T-20261212-23')]
    davnjaja = fajl(disk, 'logs/T-20261101-07/kadr.png')
    sostarit(disk / 'logs')
    C.old_runs('A1', [str(disk / 'logs')], B.Live(), B.active_plan_names(), True, 2, time.time() + 60)
    assert [p for p in nuzhnye if not p.exists()] == []
    assert not davnjaja.exists()                                              # контроль: бриф старше 7 суток не держит


def test_arhiv_chistitsja_po_svobodnomu_na_vtorom_diske(disk):
    imena = lambda *a, **kw: [s for _, ss in C.shagi(*a, **kw) for s in ss]
    assert 'HDD' in imena(1, 3.4) and 'A8' not in imena(1, 3.4)                # на / просторно, а архив полон
    assert 'HDD' not in imena(3, 120.0) and 'A8' in imena(3, 120.0)
    assert 'A6' not in imena(4, 3.4, vse=True)                                     # docker — не промежуточные файлы прогонов
    assert 'HDD' not in imena(4, None)                                             # диск не смонтирован
    assert 'HDD' in imena(1, 120.0, vse=True) and 'HDD' in imena(1, 120.0, only=['HDD'])


def test_otchet_udaleno_iz_arhiva_s_papkami(disk):
    fajl(disk, 'remlab-logs-arhiv/T-20260101-old/render.png').write_bytes(b'x' * (3 * 1048576))
    os.utime(disk / 'remlab-logs-arhiv/T-20260101-old/render.png', (STARO, STARO))
    sostarit(disk / 'remlab-logs-arhiv')
    vzjato = C.old_runs('HDD', [str(disk / 'remlab-logs-arhiv')], B.Live(), set(), True, 2, time.time() + 60)
    assert C.arhiv_itog(vzjato, True) == 'удалено из архива 0.0 ГБ, папки (1): remlab-logs-arhiv/T-20260101-old 0.00'
    assert C.arhiv_itog([], False) == 'удалил бы из архива 0.0 ГБ, папки (0): нет'


def test_listy_vladelca_iz_samples_ostajutsja(disk):
    """13.12 05:56: шаг HDD стёр etazhi-100 (Samples.zip + 100 листов) при README «ХРАНИТЬ ВСЕГДА»."""
    celye = []
    for papka in ('etazhi-100', 'T-20260101-listy'):                      # не из белого списка и папка прогона
        readme = fajl(disk, f'logs/{papka}/README.txt')
        readme.write_text('Подборка от владельца. ХРАНИТЬ ВСЕГДА', encoding='utf-8')
        os.utime(readme, (STARO, STARO))
        celye += [fajl(disk, f'logs/{papka}/Samples.zip'), fajl(disk, f'logs/{papka}/raw/Samples/01.jpeg'),
                  fajl(disk, f'logs/{papka}/raw/Samples/02.png'), fajl(disk, f'logs/{papka}/kadr.png')]
    celye += [fajl(disk, 'logs/etazhi-200/raw/Samples/01.png'),                 # без README: не в белом списке
              fajl(disk, 'logs/T-20260101-bez/raw/Samples/01.png'),             # в прогоне, но это вход
              fajl(disk, 'logs/T-20260101-bez/Samples.zip')]
    lishnee = fajl(disk, 'logs/T-20260101-bez/stadiya/01.png')
    prognat(disk)
    assert [p for p in celye if not p.exists()] == []
    assert not lishnee.exists()
    assert la.keep_in(str(disk / 'logs' / 'etazhi-100')) and la.keep_in(str(disk / 'logs' / 'T-20260101-listy'))


def test_tolko_promezhutochnye_fajly_prognov(disk):
    celye = [fajl(disk, f'logs/{rel}') for rel in (
        'algor-manager/stadiya.pt', 'prosto-papka/model.glb',                  # не папки прогонов
        'T-20260101-r/kadr.jpg', 'T-20260101-r/arhiv.zip', 'T-20260101-r/veса.safetensors', 'T-20260101-r/video.mp4',
        'T-20260101-r/vhod/foto.png', 'T-20260101-r/listy/01.png', 'T-20260101-r/a/sheet.png', 'T-20260101-r/obzor-1.png',
        'T-20260101-r/1796645500739-AgADYa0AAlM0uUg.png',                        # файл из Telegram
        'konveyer-x/99_1/pasport.json', 'konveyer-x/99_1/model.glb', 'konveyer-x/99_1/shagi/maska.png')]
    lishnee = [fajl(disk, f'logs/{rel}') for rel in ('T-20260101-r/a/latent.pt', 'T-20260101-r/a/b.npz', 'T-20260101-r/a/c.npy',
                                                       'T-20260101-r/a/render.png', 'konveyer-x/tmp/stage.glb', 'T-20260101-r/venv-ci/lib/x.py')]
    prognat(disk)
    assert [p for p in celye if not p.exists()] == []
    assert [p for p in lishnee if p.exists()] == []


def test_readme_hranit_derzhit_vsjo_nizhe(disk):
    readme = fajl(disk, 'logs/T-20260101-m/dannye/README.md')
    readme.write_text('эти кадры не удалять', encoding='utf-8')
    os.utime(readme, (STARO, STARO))
    nizhe = fajl(disk, 'logs/T-20260101-m/dannye/gluboko/x.png')
    ryadom = fajl(disk, 'logs/T-20260101-m/drugoe/y.png')
    prognat(disk)
    assert nizhe.exists() and not ryadom.exists()
    with pytest.raises(RuntimeError):
        B.rm_path(str(nizhe.parent))


def test_prune_hdd_tolko_papki_progonov(disk):
    for n in ('T-20260101-a', 'konveyer-75', 'etazhi-100', 'algor-manager'):
        fajl(disk, f'hdd/{n}/x.png')
    sostarit(disk / 'hdd')
    pravila = json.loads((OPS.parents[1] / 'tools' / 'scout' / 'rules' / 'dev-disk.json').read_text(encoding='utf-8'))['archive']
    r = dict(la.DEFAULTS, **pravila)
    assert [n for n in sorted(os.listdir(disk / 'hdd')) if la.v_belom_spiske(n, r)] == ['T-20260101-a', 'konveyer-75']
    r['dst'], r['src'] = str(disk / 'hdd'), str(disk / 'logs')
    pusto = lambda *a: {}
    todo, skipped = la.hdd_candidates(r, str(disk), now=time.time() + 30 * 86400, refs=lambda *a: set(), live=pusto, plans=pusto, busy=lambda q: '', services=lambda d: set())
    assert [c['name'] for c in todo] == ['T-20260101-a', 'konveyer-75']
    otkaz = {'name': 'etazhi-100', 'path': str(disk / 'hdd' / 'etazhi-100')}
    ok, pochemu = la.prune_one(otkaz, r, now=time.time() + 30 * 86400)
    assert not ok and 'белый список' in pochemu and (disk / 'hdd' / 'etazhi-100').exists()


def test_readme_hranit_na_oboih_diskah(disk):
    """Условие приёмки (советник, ответ 11): папка с README «хранить всегда» не трогается целиком ни на основном, ни на втором диске."""
    korni = [disk / 'logs', disk / 'hdd' / 'remlab-logs-arhiv', disk / 'hdd' / 'remlab-logs']     # как LOGS и два HDD_DIRS
    celye, lishnee = [], []
    for k in korni:
        readme = fajl(disk, f'{k.relative_to(disk)}/T-20260101-listy/README.txt')
        readme.write_text('Подборка от владельца. ХРАНИТЬ ВСЕГДА', encoding='utf-8')
        os.utime(readme, (STARO, STARO))
        celye += [fajl(disk, f'{k.relative_to(disk)}/T-20260101-listy/{n}') for n in ('kadr.png', 'model.glb', 'a/b/latent.pt')]
        lishnee.append(fajl(disk, f'{k.relative_to(disk)}/T-20260101-bez/model.glb'))
    for k in korni:
        sostarit(k)
    C.old_runs('A1', [str(korni[0])], B.Live(), set(), True, 2, time.time() + 60)
    C.old_runs('HDD', [str(k) for k in korni[1:]], B.Live(), set(), True, 2, time.time() + 60)
    assert [p for p in celye if not p.exists()] == []
    assert [p for p in lishnee if p.exists()] == []                        # контроль: шаг дошёл до обоих дисков
    for k in korni[1:]:                                                    # и ночное удаление со второго диска целыми папками
        r = dict(la.DEFAULTS, dst=str(k), src=str(disk / 'logs'), hdd_prune={'days': 14, 'only': ['T-2*']})
        ok, pochemu = la.prune_one({'name': 'T-20260101-listy', 'path': str(k / 'T-20260101-listy')}, r, now=time.time() + 30 * 86400)
        assert not ok and (k / 'T-20260101-listy' / 'kadr.png').exists(), pochemu


def nastojashchie_kopii(disk, monkeypatch, konvejery='{}'):
    monkeypatch.setattr(GK.Kopii, 'reshenie', RESHENIE)
    for rel, text in (('repo/tools/scout/konveyer/konvejery.json', konvejery), ('repo/.memory_bank/plan-zadach.md', 'план')):
        fajl(disk, rel).write_text(text, encoding='utf-8')


def model(disk, rel, soderzhimoe):
    p = fajl(disk, rel)
    p.write_bytes(soderzhimoe.encode())
    os.utime(p, (STARO, STARO))
    return p


def test_edinstvennuju_glb_ne_trogaem(disk, monkeypatch):
    """Условие директора: модель прогона может быть единственной копией оплаченного результата."""
    nastojashchie_kopii(disk, monkeypatch, json.dumps({'modeli': ['~/logs/T-20260101-a/stranica/*.glb'], 'pered': ['~/logs/T-20260101-a/res/*.json']}))
    edinstv = model(disk, 'logs/T-20260101-a/out/odna.glb', 'модель-1')
    kadr = model(disk, 'logs/T-20260101-a/out/odin.png', 'кадр-1')
    kopija = model(disk, 'logs/konveyer-75/m.glb', 'модель-2')                  # вторая копия у хранителя (конвейер 75)
    s_kopiej = model(disk, 'logs/T-20260101-a/out/m.glb', 'модель-2')
    nazvana = [model(disk, 'logs/T-20260101-a/stranica/s.glb', 'модель-3'), model(disk, 'logs/T-20260101-a/iz-stranicy/p.glb', 'модель-4')]
    model(disk, 'logs/konveyer-75/s.glb', 'модель-3'), model(disk, 'logs/konveyer-75/p.glb', 'модель-4')
    model(disk, 'logs/T-20260101-a/res/1.json', json.dumps({'glb': '~/logs/T-20260101-a/iz-stranicy/p.glb'}))
    dvojniki = [model(disk, 'logs/konveyer-75/d/x1.glb', 'модель-5'), model(disk, 'logs/konveyer-75/d/x2.glb', 'модель-5')]
    latent = model(disk, 'logs/T-20260101-a/out/latent.pt', 'латент')
    v_venv = model(disk, 'logs/T-20260101-a/venv/lib/primer.glb', 'пример из пакета')
    prognat(disk)
    assert edinstv.exists() and kadr.exists() and kopija.exists()
    assert not s_kopiej.exists()                                               # копия есть и путь не назван
    assert [p for p in nazvana if not p.exists()] == []                        # копия есть, но путь назван страницей
    x1, x2 = dvojniki                                                          # из двух одинаковых одна остаётся всегда:
    kk = GK.Kopii()                                                            # намеченная к удалению копией для второй не считается
    assert kk.reshenie(str(x1), set())[0] and not kk.reshenie(str(x2), {os.path.realpath(x1)})[0]
    assert x1.exists() and x2.exists()                                         # сама папка конвейера 75 не чистится
    assert not latent.exists() and not v_venv.exists()                         # pt и venv — как были
    tablica = (disk / 'blok1-glb.tsv').read_text(encoding='utf-8')
    assert 'оставить: нет копии' in tablica and 'удалить: копия' in tablica and 'оставить: названа' in tablica


def test_bez_spiska_nazvannyh_modeli_ne_udaljajutsja(disk, monkeypatch):
    monkeypatch.setattr(GK.Kopii, 'reshenie', RESHENIE)                          # konvejery.json и плана нет — судить не по чему
    a, b = model(disk, 'logs/T-20260101-a/x.glb', 'одна'), model(disk, 'logs/kopii/x.glb', 'одна')
    prognat(disk)
    assert a.exists() and b.exists()


def test_prune_hdd_ne_snosit_edinstvennuju_model(disk, monkeypatch):
    nastojashchie_kopii(disk, monkeypatch)
    model(disk, 'hdd/T-20260101-a/m.glb', 'единственная')
    model(disk, 'hdd/T-20260101-b/m.glb', 'есть копия'), model(disk, 'logs/konveyer-75/m.glb', 'есть копия')
    sostarit(disk / 'hdd')
    r = dict(la.DEFAULTS, dst=str(disk / 'hdd'), src=str(disk / 'logs'), hdd_prune={'days': 14, 'only': ['T-2*']})
    pusto, pozzhe = (lambda *a: {}), time.time() + 30 * 86400
    todo, skipped = la.hdd_candidates(r, str(disk), now=pozzhe, refs=lambda *a: set(), live=pusto, plans=pusto, busy=lambda q: '', services=lambda d: set())
    assert [c['name'] for c in todo] == ['T-20260101-b']
    assert any(n == 'T-20260101-a' and 'не терять' in why for n, why in skipped)
    ok, pochemu = la.prune_one({'name': 'T-20260101-a', 'path': str(disk / 'hdd' / 'T-20260101-a')}, r, now=pozzhe)
    assert not ok and 'не терять' in pochemu and (disk / 'hdd' / 'T-20260101-a' / 'm.glb').exists()


def test_kopiju_ishchem_tolko_u_hranitelej_i_sha_pomnim(disk, monkeypatch):
    nastojashchie_kopii(disk, monkeypatch, json.dumps({'shtatnaya': '~/logs/T-20260101-str/stranica', 'konvejery': [{'modeli': ['~/proby-T-1/*.glb']}]}))
    assert {str(disk / 'logs/konveyer-75'), str(disk / 'repo/public'), str(disk / 'logs/T-20260101-str/stranica'), str(disk / 'proby-T-1')} <= set(GK.korni())
    assert str(disk / 'logs') not in GK.korni() and str(disk / 'hdd') not in GK.korni()
    u_hranitelja = model(disk, 'logs/T-20260101-a/a.glb', 'модель-А')
    model(disk, 'proby-T-1/a.glb', 'модель-А')
    v_storone = model(disk, 'logs/T-20260101-a/b.glb', 'модель-Б')
    model(disk, 'logs/prochee/b.glb', 'модель-Б')                       # копия есть, но не у хранителя — не считаем
    prognat(disk)
    assert not u_hranitelja.exists() and v_storone.exists()
    assert len(json.loads((disk / 'sha.json').read_text())) == 3             # прочитаны и запомнены: a, b и хранимая того же размера
    k = GK.Kopii()
    monkeypatch.setattr(GK.hashlib, 'sha256', lambda *a: pytest.fail('sha уже посчитан — файл не читаем заново'))
    hranimaja = disk / 'proby-T-1/a.glb'
    model(disk, 'logs/T-20260101-a/a.glb', 'модель-А')
    (disk / 'sha.json').write_text(json.dumps({f'{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}': 'h' for s in (os.lstat(u_hranitelja), os.lstat(hranimaja))}))
    assert k.kopija(str(u_hranitelja), set()) == str(hranimaja)


def test_ischeznuvshaja_papka_ne_ronjaet_progon(disk, monkeypatch):
    """13.12: шаг A3 упал, когда прогон тестов убрал свою scratch-папку посреди списка."""
    monkeypatch.setattr(B, 'HOME', str(disk))
    monkeypatch.setattr(B, 'mb', lambda p: 1)
    propadet = fajl(disk, 'remlab-scratch/tmp/a-propadet/x.txt').parent
    ostanetsja = fajl(disk, 'remlab-scratch/tmp/b-staraja/x.txt').parent
    sostarit(disk / 'remlab-scratch')
    nastoyashchaja = B.protected

    def protected(e, plan):
        if e == str(propadet) and propadet.exists():
            shutil.rmtree(propadet)
        return nastoyashchaja(e, plan)
    monkeypatch.setattr(B, 'protected', protected)
    B.step_a3(B.Live(), set())
    assert not ostanetsja.exists()                                           # дошли до следующей и убрали
    a = fajl(disk, 'logs/T-20260101-propala/x.pt').parent
    sostarit(disk / 'logs')
    monkeypatch.setattr(C, 'scan_folder', lambda *args: os.lstat(str(a) + '-net'))
    assert C.old_runs('A1', [str(disk / 'logs')], B.Live(), set(), True, 2, time.time() + 60) == []


def test_poisk_kopij_ne_uspel_znachit_slepo(disk, monkeypatch):
    """Условие приёмки: ночное удаление не держит замок долгим обходом; не уложились — ничего не теряем."""
    nastojashchie_kopii(disk, monkeypatch)
    m = model(disk, 'logs/T-20260101-a/m.glb', 'модель'), model(disk, 'logs/konveyer-75/m.glb', 'модель')   # копия есть
    pt = model(disk, 'logs/T-20260101-a/l.pt', 'латент')
    model(disk, 'hdd/T-20260101-b/otchet.txt', 'без моделей')
    monkeypatch.setattr(GK, 'POTOLOK_S', -1)
    prognat(disk)
    assert m[0].exists() and m[1].exists() and not pt.exists()                 # pt от поиска копий не зависит
    sostarit(disk / 'hdd')
    r = dict(la.DEFAULTS, dst=str(disk / 'hdd'), src=str(disk / 'logs'), hdd_prune={'days': 14, 'only': ['T-2*']})
    pusto, pozzhe = (lambda *a: {}), time.time() + 30 * 86400
    todo, skipped = la.hdd_candidates(r, str(disk), now=pozzhe, refs=lambda *a: set(), live=pusto, plans=pusto, busy=lambda q: '', services=lambda d: set())
    assert todo == [] and any('слепо' in why for _, why in skipped)
    ok, why = la.prune_one({'name': 'T-20260101-b', 'path': str(disk / 'hdd' / 'T-20260101-b')}, r, now=pozzhe)
    assert not ok and 'слепо' in why and (disk / 'hdd' / 'T-20260101-b').exists()


def test_svezhuju_papku_ne_obhodim_do_konca(disk, monkeypatch):
    """Папка в работе пропускается целиком — значит после первого свежего файла обход не нужен (пробный прогон шёл 29 мин)."""
    d = disk / 'logs' / 'T-20260101-a'
    (d / 'gluboko').mkdir(parents=True)
    (d / 'gluboko' / 'l.pt').write_bytes(b'x' * 100)
    sostarit(d)
    (d / 'log.txt').write_text('идёт')
    os.utime(d, (1, 1))                                                        # дата самой папки старая: свежесть видна только по файлу
    proshli, walk = [], os.walk
    monkeypatch.setattr(C.os, 'walk', lambda *a, **k: (proshli.append(t[0]) or t for t in walk(*a, **k)))
    newest, heavy, _ = C.scan_folder(str(d), set(), None, time.time() - 3600)
    assert heavy == [] and newest > time.time() - 3600 and proshli == [str(d)]
    assert [os.path.basename(p) for p, _, _ in C.scan_folder(str(d), set(), None)[1]] == ['l.pt']
