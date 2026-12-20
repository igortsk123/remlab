"""AD2 · один исполнитель перед обходом (pereklyuchenie.sverka, аудит 16 п. 1).
Повод — 20.12: машина, журнал и сессия директора сменились в разное время. Сошлось — препятствий нет и база не изменилась; чужая сессия,
машина не по плану, не active, мало места, база занята — препятствие; роли лимитов и другой получатель — предупреждение.
ad2-obhod.sh: старая сессия получает отказ ДО среза и дозаписи."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
AD2 = os.path.join(ROOT, 'tools', 'direktor', 'ad2')
sys.path.insert(0, AD2)
import d_repeticiya as rep  # noqa: E402
import pereklyuchenie as pk  # noqa: E402
import store as s  # noqa: E402


def baza(tmp_path, sessiya='pakardev-dir'):
    db, _ = mir(tmp_path)
    akt = tmp_path / 'akt.sqlite'
    rep.bekap(db, akt)
    with s.tx(akt) as c:
        c.execute("UPDATE project SET mode='active',session=?,epoch=epoch+1", (sessiya,))
    plan = tmp_path / 'plan.md'
    plan.write_text('# План\nДиректор: pakardev с 20.12\n', encoding='utf-8')
    roli = tmp_path / 'roli.tsv'
    roli.write_text('# роли\npakardev\tбот,директор\ncommon\tрабочие\n', encoding='utf-8')
    return akt, dict(plan=str(plan), roli=str(roli))


def test_soshlos_baza_ne_tronuta(tmp_path):
    akt, kw = baza(tmp_path)
    do = rep.dump(akt)
    bad, pred, sost = pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)
    assert (bad, pred) == ([], []) and sost['sessiya'] == 'pakardev-dir' and sost['vypuskov_v_puti'] == 0 and rep.dump(akt) == do


def test_prepyatstviya(tmp_path, monkeypatch):
    akt, kw = baza(tmp_path)
    assert any('действующая сессия' in x for x in pk.sverka(akt, 'pakardev-staraya', 'tg-test/1', tmp_path, **kw)[0])
    (tmp_path / 'plan.md').write_text('Директор: algor с 21.12\n', encoding='utf-8')                # план уже сменили, сессию базы — нет
    assert any('передача не закончена' in x for x in pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)[0])
    (tmp_path / 'plan.md').write_text('без строки\n', encoding='utf-8')
    assert any('не определён' in x for x in pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)[0])
    monkeypatch.setenv('AD2_MESTO_MB', str(1 << 40))
    assert any('мало места' in x for x in pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)[0])


def test_baza_zanyata_i_ne_active(tmp_path):
    akt, kw = baza(tmp_path)
    (tmp_path / 'plan.md').write_text('Директор: pakardev\n', encoding='utf-8')
    c = sqlite3.connect(akt, isolation_level=None)
    c.execute('BEGIN IMMEDIATE')                                     # другой пишет и не отпускает
    try:
        assert any('не пишется' in x for x in pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)[0])
    finally:
        c.execute('ROLLBACK')
        c.close()
    pk.zamorozit(akt, 'pakardev-dir')
    assert any('не active' in x for x in pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)[0])


def test_roli_i_imya_bez_mashiny_preduprezhdenie(tmp_path):
    akt, kw = baza(tmp_path)
    (tmp_path / 'roli.tsv').write_text('common\tдиректор,советник\npakardev\tбот\n', encoding='utf-8')
    bad, pred, _ = pk.sverka(akt, 'pakardev-dir', 'tg-test/1', tmp_path, **kw)
    assert bad == [] and 'common' in pred[0] and 'pakardev' in pred[0]
    akt2 = tmp_path / 'akt2.sqlite'
    rep.bekap(akt, akt2)
    with s.tx(akt2) as c:
        s.drain(c, s.token(c))
        s.handover(c, s.token(c), 'dir-B')
    bad, pred, _ = pk.sverka(akt2, 'dir-B', 'tg-test/1', tmp_path, **kw)
    assert bad == [] and 'нет машины' in pred[0]


def test_obhod_sh_staraya_sessiya_do_sreza(tmp_path):
    akt, _ = baza(tmp_path, 'dir-A')
    kod = tmp_path / 'direktor' / 'ad2'
    shutil.copytree(AD2, kod, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(os.path.join(AD2, '..', 'kto.py'), tmp_path / 'direktor' / 'kto.py')
    (kod / 'srez.sh').write_text(f'#!/bin/bash\ntouch {tmp_path}/srez-byl\necho {tmp_path / "vhod"}\n', encoding='utf-8')
    os.chmod(kod / 'srez.sh', 0o755)
    (tmp_path / 'rabota').mkdir()
    do = rep.dump(akt)
    env = dict(os.environ, AD2_PY=sys.executable, AD2_BEZ_SETI='1', AD2_IMITATOR='1', PATH='/usr/bin:/bin', AD2_SBOI=str(tmp_path / 'sboi.jsonl'))
    r = subprocess.run(['bash', str(kod / 'ad2-obhod.sh'), str(akt), str(tmp_path / 'rabota'), 'dir-STARAYA', 'tg-test/1'],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode != 0 and 'ОБХОД НЕ НАЧАТ' in r.stderr and 'dir-A' in r.stderr
    assert not (tmp_path / 'srez-byl').exists() and rep.dump(akt) == do
    assert json.loads((tmp_path / 'sboi.jsonl').read_text(encoding='utf-8').splitlines()[-1])['shag'] == 'sverka'
