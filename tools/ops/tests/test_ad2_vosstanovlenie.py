"""AD2-5 · п. 4: восстановление после сбоев (tools/direktor/ad2/vosstanovlenie.py) и встройка пп. 1–5 в ad2-obhod.sh.
Сбой шага → ❗ в короткой сводке следующего выпуска, обход дошёл до выпуска; копия базы раз в час, хранится 6, восстанавливается
целой; порченая база — восстановление в отдельную папку и команда директору, сама не подменяется; память < 1 ГБ — шаги отложены;
счёт суток — раз в 4 ч по строке журнала; в тени ничего не делается, только журнал решений."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir as mir_svodki  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import vosstanovlenie as vs  # noqa: E402

AD2 = os.path.join(ROOT, 'tools', 'direktor', 'ad2')
NOW = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def okr(tmp_path, monkeypatch):
    for k, f in (('AD2_RESHENIYA', 'resheniya.jsonl'), ('AD2_REZHIMY', 'rezhimy.json'), ('AD2_SBOI', 'sboi.jsonl'),
                 ('AD2_REZERV', 'rezerv'), ('AD2_STROKI', 'stroki.jsonl'), ('AD2_SCHETCHIKI', 'schetchiki.jsonl')):
        monkeypatch.setenv(k, str(tmp_path / f))
    db, dom = mir_svodki(tmp_path)
    return db, tmp_path


def test_ten_nichego_ne_delaet(okr):
    db, tmp = okr
    it = vs.obhod(db, hod=None, now=NOW)
    assert it['celaya'] and it['kopiya'] is None and not (tmp / 'rezerv').exists()
    assert [z['chto'] for z in map(json.loads, open(tmp / 'resheniya.jsonl', encoding='utf-8'))] == ['копия базы']


def test_kopiya_raz_v_chas_hranit_6_i_celaya(okr):
    db, tmp = okr
    rs.vklyuchit(db, 'p4', 'vkl', 'проба', hod=None)
    for h in range(8):
        it = vs.obhod(db, hod=None, now=NOW + timedelta(hours=h), pamyat=lambda: 4 << 20)
        assert it['kopiya']
        os.utime(it['kopiya'], ((NOW + timedelta(hours=h)).timestamp(),) * 2)
        assert vs.obhod(db, hod=None, now=NOW + timedelta(hours=h, minutes=20), pamyat=lambda: 4 << 20)['kopiya'] is None
    k = vs.kopii(str(tmp / 'rezerv'))
    assert len(k) == 6 and k[0].endswith('ad2-20261219-1100.sqlite') and all(vs.celaya(x) for x in k)


def test_porchenaya_baza_ne_podmenyaetsya(okr):
    db, tmp = okr
    rs.vklyuchit(db, 'p4', 'vkl', 'проба', hod=None)
    vs.obhod(db, hod=None, now=NOW, pamyat=lambda: 4 << 20)
    os.utime(vs.kopii(str(tmp / 'rezerv'))[0], (NOW.timestamp(),) * 2)
    plohaya = tmp / 'plohaya.sqlite'
    plohaya.write_bytes(b'SQLite format 3\x00' + b'\x00' * 200)
    before = plohaya.read_bytes()
    it = vs.obhod(str(plohaya), hod=None, now=NOW + timedelta(hours=1))
    assert not it['celaya'] and 'восстановление готово' in it['direktoru'] and 'новым instance' in it['direktoru']
    assert plohaya.read_bytes() == before                          # сама база не тронута
    vosst = [p for p in os.listdir(tmp / 'rezerv') if p.startswith('vosst-')]
    assert vosst and vs.celaya(str(tmp / 'rezerv' / vosst[0] / 'ad2.sqlite'))
    assert vs.sboi_s('2000-01-01T00:00:00+00:00')[-1]['shag'] == 'integrity_check'


def test_malo_pamyati_otlozheno_i_schet_raz_v_4_chasa(okr):
    db, tmp = okr
    rs.vklyuchit(db, 'p4', 'vkl', 'проба', hod=None)
    hod = tmp / 'hod.txt'
    hod.write_text('Sat 19.12 06:47 рабочий: СЧЁТ СУТОК AD2 (с 14:47): выпуски 60\n', encoding='utf-8')
    it = vs.obhod(db, hod=str(hod), now=NOW, pamyat=lambda: 500_000, schet=lambda d, n: 'x')
    assert it['otlozheno'] == ['копия базы'] and it['kopiya'] is None   # 09:00 − 06:47 < 4 ч — счёта нет
    it = vs.obhod(db, hod=str(hod), now=NOW + timedelta(hours=2), pamyat=lambda: 4 << 20, schet=lambda d, n: 'выпуски 70')
    assert it['schet'] == 'выпуски 70' and it['kopiya']
    assert hod.read_text(encoding='utf-8').splitlines()[-1].endswith('AD2 (обход): СЧЁТ СУТОК AD2: выпуски 70')
    assert vs.obhod(db, hod=str(hod), now=NOW + timedelta(hours=3), pamyat=lambda: 4 << 20, schet=lambda d, n: 'y')['schet'] is None


def test_stroki_v_korotkoj_svodke_pered_voprosami():
    zz = [dict(id=f'Z{i}', razdel='x', sut=f'задача {i}', pr=50, kto='p1', gde='') for i in range(1, 9)]
    t = sv.kratkaya(zz, {z['id']: 40 for z in zz}, {}, NOW, voprosy=['❓ 1. вопрос'], dop=['❗ AD2: шаг «progress» упал (код 3)', '🤖 решений: 2'])
    assert len(t) <= sv.MAKS_STROK and t[-3:] == ['❗ AD2: шаг «progress» упал (код 3)', '🤖 решений: 2', '❓ 1. вопрос']


def test_obhod_sh_shag_upal_vypusk_vyshel(okr):
    """ad2-obhod.sh на копии папки AD2: srez — подставной (готовый срез), progress.py падает → выпуск есть; ❗ о шаге — директору (stderr, JSON, журнал), не владельцу."""
    db, tmp = okr
    with s.tx(db) as c:
        c.execute("UPDATE project SET mode='active',session='dir-A',epoch=epoch+1")
    kod = tmp / "direktor" / "ad2"                              # как в рабочей копии: kto.py рядом, на уровень выше (наблюдения берут из него машины)
    shutil.copytree(AD2, kod, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(os.path.join(AD2, "..", "kto.py"), tmp / "direktor" / "kto.py")
    papka = tmp / 'rabota'
    papka.mkdir()
    (kod / 'srez.sh').write_text(f'#!/bin/bash\necho {tmp / "vhod"}\n', encoding='utf-8')
    (kod / 'progress.py').write_text('import sys\nprint("сломан", file=sys.stderr)\nsys.exit(3)\n', encoding='utf-8')
    os.chmod(kod / 'srez.sh', 0o755)
    env = dict(os.environ, AD2_PY=sys.executable, AD2_BEZ_SETI='1', AD2_IMITATOR='1', PATH='/usr/bin:/bin')
    r = subprocess.run(['bash', str(kod / 'ad2-obhod.sh'), str(db), str(papka), 'dir-A', 'tg-test/1', '--seychas', '2026-12-18T12:01:00+00:00'],
                       capture_output=True, text=True, env=env, timeout=600)
    assert r.returncode == 0, r.stderr[-800:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    tekst = open(out['fayl'], encoding='utf-8').read()
    assert 'шаг «progress» упал' not in tekst.replace('\\', '') and 'AD2' not in tekst
    assert 'ДИРЕКТОРУ (AD2): ❗ AD2: шаг «progress» упал (код 3)' in r.stderr
    assert any('шаг «progress» упал (код 3)' in x for x in out['direktoru'])
    assert 'шаг «progress» упал (код 3)' in open(tmp / 'schetchiki.jsonl', encoding='utf-8').read()
    assert json.load(open(papka / 'ad2-5' / 'zavisshie.json', encoding='utf-8'))['rezhim'] == 'ten'
    assert json.load(open(papka / 'ad2-5' / 'vosstanovlenie.json', encoding='utf-8'))['celaya'] is True
