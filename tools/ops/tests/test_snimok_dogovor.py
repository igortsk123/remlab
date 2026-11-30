"""Договор «репо ↔ снимок» `tools/ops/snimok_dogovor.py` (T-20261130-r2-uchet-pravil-try; совет 122 § 4.1) — на подставном снимке во временной папке.
Сторона репо: договор = код try_etazhi (новый ключ в коде без строки в договоре — красный). Сторона снимка: сходится — rc 0; снимок не знает ключ — rc 1;
K of N (обобщение kn_flag_check): флаг вкл и раннер не читает kvartira_kn — rc 1, флаг выкл — тихо, строка "true" — не включение; указатель не прочитан — rc 2.
$0, без сети. Запуск: `python -m pytest tools/ops/tests/test_snimok_dogovor.py -q -p no:cacheprovider`."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import snimok_dogovor as SD  # noqa: E402

ROOT = Path(SD.ROOT)
DOG = json.loads(Path(SD.DOGOVOR).read_text(encoding='utf-8'))
FLAG = 'tools/scout/rules/try-pripiska.json'


def _skript(keys, env, choices=None, extra=''):
    lines = ['import argparse, os', 'ap = argparse.ArgumentParser()']
    for k in keys:
        ch = (choices or {}).get(k)
        lines.append('ap.add_argument(%r%s)' % (k, (', choices=%r' % (ch,)) if ch else ''))
    lines += ['E_%d = os.environ.get(%r)' % (i, e) for i, e in enumerate(env)]
    return '\n'.join(lines) + '\n' + extra + '\n'


def snimok(tmp: Path, *, bez_klyucha: str | None = None, kn: bool = True, efforts=('low', 'medium', 'high', 'xhigh', 'max'), bez_fajla: str | None = None) -> Path:
    """Подставной снимок по договору; параметры портят одну сторону."""
    sd = tmp / 'snap'
    writers = {}
    for x in DOG['otvet']:
        if x['imya'] != bez_fajla:
            writers.setdefault(x['pishet'][0], []).append(x['imya'])
    for skr, d in DOG['skripty'].items():
        keys = [k for k in d['klyuchi'] if k != bez_klyucha]
        extra = ''
        if skr == 'run_sb100.agent.py':
            extra = 'def addendum(listing):\n    return [listing.get("dlya_llm")%s]\n' % (', listing.get("kvartira_kn")' if kn else '')
        extra += '\n'.join('OUT_%d = %r' % (i, n) for i, n in enumerate(writers.get(skr, [])))
        p = sd / skr
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_skript(keys, d['env'], {'--reader': ['paid', 'agent']}, extra), encoding='utf-8')
    for rel, names in writers.items():
        if rel in DOG['skripty']:
            continue
        p = sd / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        old = p.read_text(encoding='utf-8') if p.exists() else ''
        p.write_text(old + '\n'.join('OUT_%s = %r' % (abs(hash(n)), n) for n in names) + '\n', encoding='utf-8')
    oa = sd / 'tools' / 'floorplan' / 'opus_agent.py'
    oa.parent.mkdir(parents=True, exist_ok=True)
    oa.write_text((oa.read_text(encoding='utf-8') if oa.exists() else '') + 'EFFORTS = %r\n' % (tuple(efforts),), encoding='utf-8')
    return sd


def koren(tmp: Path, enabled) -> Path:
    """Корень репо с одним файлом флага K of N (для стороны снимка нужен только он)."""
    r = tmp / 'repo'
    (r / FLAG).parent.mkdir(parents=True, exist_ok=True)
    (r / FLAG).write_text(json.dumps({'enabled': enabled}), encoding='utf-8')
    return r


def proverka(tmp, sd, enabled=False):
    return SD.proverka_snimka(DOG, str(sd), str(koren(tmp, enabled)), SD.SR.load())


# ── сторона репо ──

def test_repo_dogovor_sovpadaet_s_kodom():
    assert SD.proverka_repo(DOG, str(ROOT)) == []


def test_repo_novyj_klyuch_v_kode_bez_dogovora_krasnyj(tmp_path):
    for rel in ('tools/floorplan/try_etazhi.py', 'tools/floorplan/try_pripiska.py'):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    p = tmp_path / 'tools/floorplan/try_etazhi.py'
    src = p.read_text(encoding='utf-8')
    assert "'--par'" in src
    p.write_text(src.replace("'--par'", "'--par', '--novyj-klyuch'", 1), encoding='utf-8')
    errs = SD.proverka_repo(DOG, str(tmp_path))
    assert any('--novyj-klyuch' in e for e in errs), errs


def test_repo_klyuch_ubran_iz_koda_krasnyj():
    dog = json.loads(json.dumps(DOG))
    dog['skripty']['plan_to_result.py']['klyuchi'].append('--lishnij')
    assert any('--lishnij' in e for e in SD.proverka_repo(dog, str(ROOT)))


# ── сторона снимка ──

def test_snimok_po_dogovoru_shoditsya(tmp_path):
    assert proverka(tmp_path, snimok(tmp_path)) == ([], [])


def test_snimok_ne_znaet_klyuch_krasnyj(tmp_path):
    errs, _ = proverka(tmp_path, snimok(tmp_path, bez_klyucha='--agent-effort'))
    assert any('--agent-effort' in e for e in errs), errs


def test_snimok_ne_pishet_fajl_otveta_krasnyj(tmp_path):
    errs, _ = proverka(tmp_path, snimok(tmp_path, bez_fajla='answer.txt'))
    assert any('answer.txt' in e for e in errs), errs


def test_snimok_ne_prinimaet_effort_krasnyj(tmp_path):
    errs, _ = proverka(tmp_path, snimok(tmp_path, efforts=('low', 'medium', 'high')))
    assert any('TRIAL_AGENT_EFFORT' in e for e in errs), errs


# ── K of N (обобщение kn_flag_check) ──

def test_kn_flag_vkl_runner_ne_chitaet_trevoga(tmp_path):
    errs, _ = proverka(tmp_path, snimok(tmp_path, kn=False), enabled=True)
    assert any('kvartira_kn' in e for e in errs), errs


def test_kn_flag_vkl_runner_chitaet_ok(tmp_path):
    assert proverka(tmp_path, snimok(tmp_path, kn=True), enabled=True) == ([], [])


def test_kn_flag_vykl_runner_ne_chitaet_tiho(tmp_path):
    assert proverka(tmp_path, snimok(tmp_path, kn=False), enabled=False) == ([], [])


def test_kn_stroka_true_ne_vklyuchenie(tmp_path):
    assert proverka(tmp_path, snimok(tmp_path, kn=False), enabled='true') == ([], [])


def test_kn_flag_ne_prochitan_ne_provereno(tmp_path):
    sd = snimok(tmp_path, kn=False)
    errs, unread = SD.proverka_snimka(DOG, str(sd), str(tmp_path / 'net-repo'), SD.SR.load())
    assert errs == [] and any('не прочитан' in u for u in unread)


# ── целиком: коды выхода, указатель ──

def test_rc_0_1_2_po_ukazatelyu_i_snap(tmp_path, capsys):
    sd = snimok(tmp_path)
    zp = tmp_path / 'ZHIVOY'
    zp.write_text(os.path.relpath(sd, tmp_path) + '\nsha\n', encoding='utf-8')
    assert SD.main(['--zhivoy', str(zp)]) == 0
    assert SD.main(['--snap', str(sd)]) == 0
    assert SD.main(['--zhivoy', str(tmp_path / 'net')]) == 2
    bad = snimok(tmp_path / 'b', bez_klyucha='--out')
    assert SD.main(['--snap', str(bad)]) == 1
    assert 'ИТОГ: rc=1' in capsys.readouterr().out


def test_env_plohoe_znachenie_rc1_sekret_ne_pechataetsya(tmp_path, capsys, monkeypatch):
    for k in list(os.environ):
        if k.startswith('TRIAL_'):
            monkeypatch.delenv(k)
    monkeypatch.setenv('TRIAL_AGENT_EFFORT', 'maks')
    monkeypatch.setenv('TRIAL_WORKER_TOKEN', 'sekretnoe-znachenie')
    sd = snimok(tmp_path)
    assert SD.main(['--snap', str(sd), '--env']) == 1
    out = capsys.readouterr().out
    assert 'TRIAL_AGENT_EFFORT' in out and 'sekretnoe-znachenie' not in out
    monkeypatch.setenv('TRIAL_AGENT_EFFORT', 'xhigh')
    assert SD.main(['--snap', str(sd), '--env']) == 0
