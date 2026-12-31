"""Z2026 (a1): лимит памяти НОВЫХ стендов баз — одна константа stend_pg.PAMYAT_MB = пик × 1,3 вверх до 64 МиБ; команда запуска и e2e-база prepush её несут."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepush_check as pc  # noqa: E402
import stend_pg as S  # noqa: E402


def test_konstanta_ravna_raschetu_ot_pika():
    assert S.PAMYAT_MB == S.raschet_mb() == 576
    assert S.PAMYAT_MB >= S.PIK_ZAMER_MB * S.ZAPAS and S.PAMYAT_MB % S.SHAG_MB == 0


def test_raschet_okruglyaet_vverh_do_64():
    assert S.raschet_mb(400) == 576 and S.raschet_mb(49.2) == 64 and S.raschet_mb(49.3) == 128


def test_limit_args_pamyat_i_svop_ravny():
    a = S.limit_args()
    assert a == ['--memory', '576m', '--memory-swap', '576m']


def test_komanda_zapuska_neset_limit_i_port_tolko_lokalno():
    cmd = S.docker_run('a1-z2026-pg', 55900, tmpfs=True)
    i = cmd.index('--memory')
    assert int(cmd[i + 1].rstrip('m')) >= S.PIK_ZAMER_MB and cmd[cmd.index('--memory-swap') + 1] == cmd[i + 1]
    assert '127.0.0.1:55900:5432' in cmd and cmd[-1] == S.OBRAZ and cmd[:3] == ['docker', 'run', '-d']
    assert '--tmpfs' in cmd and '--rm' in cmd


def test_cli_komanda_nichego_ne_zapuskaet(capsys, monkeypatch):
    monkeypatch.setattr(S.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(AssertionError('запуск при komanda')))
    assert S.main(['komanda', '--imya', 'a1-z2026-pg', '--port', '55900']) == 0
    out = capsys.readouterr().out
    assert '--memory 576m --memory-swap 576m' in out and '--name a1-z2026-pg' in out


def test_obraz_tot_zhe_chto_e2e_prepush():
    assert S.OBRAZ == pc.E2E_PG


def test_e2e_baza_prepush_zapuskaetsya_s_limitom(tmp_path, monkeypatch):
    (tmp_path / 'node_modules').mkdir()
    monkeypatch.setattr(pc.shutil, 'which', lambda x: '/usr/bin/' + x)
    vyzovy = []

    class R:
        returncode = 1
        stderr = 'подмена'
        stdout = ''

    monkeypatch.setattr(pc.subprocess, 'run', lambda cmd, **k: vyzovy.append(cmd) or R())
    out = open(os.devnull, 'w')
    assert pc.e2e_run(str(tmp_path), ['e2e/x.spec.ts'], out) == 1
    run = [c for c in vyzovy if c[:2] == ['docker', 'run']]
    assert len(run) == 1 and S.limit_args() == run[0][run[0].index('--memory'):run[0].index('--memory') + 4], run


def test_v_prepush_net_docker_run_bez_limita():
    """Каждый `'docker', 'run'` в prepush_check несёт limit_args (один источник), чтобы новый запуск базы не появился без потолка."""
    src = Path(pc.__file__).read_text(encoding='utf-8')
    zapuski = [m.start() for m in re.finditer(r"\['docker', 'run'", src)]
    assert zapuski and all('limit_args()' in src[p:src.index('\n', src.index(']', p))] for p in zapuski)
