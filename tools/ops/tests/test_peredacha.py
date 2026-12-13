"""Одна истина «кто директор» (`tools/direktor/kto.py`) и передача директорства (`peredacha.py`, `rol_start_tg.py`), T-20261213-pravila/1.
Запуск: `python -m pytest tools/ops/tests/test_peredacha.py -q -p no:cacheprovider` (job ops берёт папку целиком)."""
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'tools' / 'direktor'), str(ROOT / 'tools' / 'ops')]
import ci_watch  # noqa: E402
import kto  # noqa: E402
import obhod_puls  # noqa: E402
import peredacha  # noqa: E402
import plan_lint  # noqa: E402
import rol_start_tg  # noqa: E402

NOW = datetime(2026, 12, 13, 14, 5, tzinfo=timezone.utc)
STROKA = ('Директор: common (tmux common:tg-remlab на 192.168.0.45) с 13.12 11:45 — TG 6130 '
          '(router 12.12 07:50–13.12 11:45, TG 5549; router 30.11–02.12)')
SHAPKA = f'<!--\nКАК ВЕСТИ\n{STROKA}\n-->\n# План задач remlab\n'
ROLI = '# машина<TAB>роли\npakardev\tбот\nalgor\tбот,рабочие\ncommon\tдиректор,советник,рабочие\nrouter\tбот,рабочие\n'


def stend(tmp_path, plan=SHAPKA, roli=ROLI):
    p, r, z = tmp_path / 'plan-zadach.md', tmp_path / 'roli.tsv', tmp_path / 'obhod.log'
    p.write_text(plan, encoding='utf-8')
    r.write_text(roli, encoding='utf-8')
    return p, r, z


def zapusk(mashina, p, r, z, *extra):
    out = []
    rc = peredacha.main([mashina, '--plan', str(p), '--roli', str(r), '--zhurnal', str(z), '--bez-ssh', *extra], now=NOW, out=out.append)
    return rc, '\n'.join(out)


def test_nastoyashchaya_shapka_nazyvaet_odnu_mashinu():
    assert kto.iz_plana() in kto.MASHINY            # две строки «Директор:» в настоящем плане → этот тест красный


def test_dve_stroki_krasnyy(tmp_path):
    dve = SHAPKA + 'Директор: router с 13.12 14:00\n'
    with pytest.raises(kto.NeOpredelen, match='2, нужна ровно одна'):
        kto.kto(dve)
    assert ci_watch.director(dve) == ''
    assert 'PLAN-DIRECTOR' in [f.cat for f in plan_lint.lint_plan(dve)]
    p, r, z = stend(tmp_path, plan=dve)
    for extra in ((), ('--proba',)):
        rc, out = zapusk('algor', p, r, z, *extra)
        assert rc == 2 and 'передавать нельзя' in out
    assert p.read_text(encoding='utf-8') == dve and r.read_text(encoding='utf-8') == ROLI and not z.exists()


@pytest.mark.parametrize('text', ['нет строки', 'Директор: mars с 13.12 11:45\n', 'Директор:\n'])
def test_net_stroki_ili_chuzhaya_mashina(text):
    with pytest.raises(kto.NeOpredelen):
        kto.kto(text)


def test_storozh_ci_znaet_vse_mashiny():
    assert set(ci_watch.HOSTS) == set(ci_watch.TMUX_WINDOW) == {'pakardev', 'common', 'algor', 'router'}
    assert ci_watch.director('Директор: router с 13.12') == 'router'


def test_proba_na_kopii_shapki_nichego_ne_menyaet(tmp_path):
    p = tmp_path / 'plan-zadach.md'
    shutil.copy(ROOT / '.memory_bank' / 'plan-zadach.md', p)
    cur = kto.iz_plana(str(p))
    r, z = tmp_path / 'roli.tsv', tmp_path / 'obhod.log'
    r.write_text(f'{cur}\tдиректор\n', encoding='utf-8')
    before = (p.read_bytes(), r.read_bytes(), sorted(x.name for x in tmp_path.iterdir()))
    rc, out = zapusk(cur, p, r, z, '--proba')
    assert rc == 0, out
    assert f'сейчас все читатели называют {cur}' in out and f'после передачи все назовут {cur}' in out
    for chitatel in ('kto.py', 'ci_watch.py', 'roli.tsv', 'пульс обхода'):
        assert any(chitatel in s and s.endswith(f'{cur} → {cur}') for s in out.split('\n')), (chitatel, out)
    drugaya = next(m for m in kto.MASHINY if m != cur)
    rc, out = zapusk(drugaya, p, r, z, '--proba')
    assert rc == 0 and f'{cur} → {drugaya}' in out and f'после передачи все назовут {drugaya}' in out
    assert before == (p.read_bytes(), r.read_bytes(), sorted(x.name for x in tmp_path.iterdir()))


def test_peredacha_menyaet_shapku_roli_i_zhurnal(tmp_path):
    p, r, z = stend(tmp_path)
    rc, out = zapusk('algor', p, r, z, '--tg', '7000')
    assert rc == 0, out
    plan = p.read_text(encoding='utf-8')
    assert kto.stroki(plan) == [
        'Директор: algor (tmux tg-remlab:claude на 192.168.0.33) с 13.12 14:05 — TG 7000 '
        '(common 13.12 11:45–13.12 14:05, TG 6130; router 12.12 07:50–13.12 11:45, TG 5549; router 30.11–02.12)']
    assert plan.startswith('<!--\nКАК ВЕСТИ\n') and plan.endswith('-->\n# План задач remlab\n')
    roli = r.read_text(encoding='utf-8')
    assert 'algor\tдиректор,бот,рабочие\n' in roli and 'common\tсоветник,рабочие\n' in roli and 'pakardev\tбот\n' in roli
    assert 'директор: common → algor' in roli and peredacha.direktory_roli(roli) == ['algor']
    bak = list(tmp_path.glob('roli.tsv.bak-*'))
    assert len(bak) == 1 and bak[0].read_text(encoding='utf-8') == ROLI
    log = z.read_text(encoding='utf-8')
    assert log == '2026-12-13T14:05Z obhod · ДИРЕКТОР → algor\n' and obhod_puls.read_log(log)
    rc, out = zapusk('algor', p, r, z)              # повтор — ничего не меняется и в журнал не пишется
    assert rc == 0 and 'менять нечего' in out and z.read_text(encoding='utf-8') == log and p.read_text(encoding='utf-8') == plan


def test_vtoraya_peredacha_chitaet_svoyu_zhe_stroku():
    odin = peredacha.novyy_plan(SHAPKA, 'algor', '13.12 14:05')
    dva = kto.stroki(peredacha.novyy_plan(odin, 'common', '14.12 09:00', '7001'))[0]
    assert '(algor 13.12 14:05–14.12 09:00; common 13.12 11:45–13.12 14:05, TG 6130; router 12.12' in dva


def test_stroka_ne_po_obraztsu_ne_teryaetsya():
    s = peredacha.novaya_stroka('Директор: pakardev с 12.11', 'common', '13.12 14:05')
    assert s.startswith('Директор: common (') and s.endswith('(до 13.12 14:05: pakardev с 12.11)')


def test_rassinkhron_roli_viden_i_chinitsya(tmp_path):
    ustarelo = ROLI.replace('common\tдиректор,советник', 'common\tсоветник').replace('router\tбот', 'router\tдиректор,бот')
    p, r, z = stend(tmp_path, roli=ustarelo)
    rc, out = zapusk('common', p, r, z, '--proba')
    assert rc == 1 and 'расходятся' in out and 'router → common' in out
    rc, out = zapusk('common', p, r, z)
    assert rc == 0, out
    assert p.read_text(encoding='utf-8') == SHAPKA and peredacha.direktory_roli(r.read_text(encoding='utf-8')) == ['common']


def test_roli_mashina_bez_stroki_i_bez_roley():
    new = peredacha.novye_roli('router\tдиректор\n', 'common', '13.12 14:05')
    assert 'router\tрабочие\n' in new and 'common\tдиректор\n' in new


START_TG = '#!/bin/bash\np="$1"\ncd "$papka" || exit 1\n# [ "$p" = remlab ] && export REMLAB_ROLE=директор  # старое\nexec claude "$@"\n'


def test_rol_v_start_tg(tmp_path):
    f = tmp_path / 'start-tg'
    f.write_text(START_TG, encoding='utf-8')
    f.chmod(0o755)
    arg = ['--fail', str(f)]
    assert not rol_start_tg.stoit(START_TG, 'common')
    assert rol_start_tg.main(['postavit', *arg], host='common') == 0
    t = f.read_text(encoding='utf-8')
    assert t.split('\n')[3] == '[ "$p" = remlab ] && export REMLAB_ROLE=директор' and rol_start_tg.stoit(t, 'common')
    assert stat.S_IMODE(f.stat().st_mode) == 0o755 and len(list(tmp_path.glob('start-tg.bak-peredacha-*'))) == 1
    assert rol_start_tg.main(['postavit', *arg], host='common') == 0 and f.read_text(encoding='utf-8') == t
    assert rol_start_tg.main(['snyat', *arg], host='common') == 0
    t2 = f.read_text(encoding='utf-8')
    assert not rol_start_tg.stoit(t2, 'common') and rol_start_tg.SNYATO in t2 and stat.S_IMODE(f.stat().st_mode) == 0o755
    subprocess.run(['bash', '-n', str(f)], check=True)


def test_rol_s_usloviem_na_imya_mashiny():
    s = '[ "$p" = remlab ] && [ "$(hostname)" = pakardev ] && export REMLAB_ROLE=директор\n'
    assert rol_start_tg.stoit(s, 'pakardev') and not rol_start_tg.stoit(s, 'algor')


def test_rol_start_tg_rabotaet_cherez_stdin(tmp_path):
    f = tmp_path / 'start-tg'
    f.write_text(START_TG, encoding='utf-8')
    with open(ROOT / 'tools' / 'direktor' / 'rol_start_tg.py', 'rb') as src:        # так же, как `ssh машина 'python3 - …' < файл`
        r = subprocess.run([sys.executable, '-', 'status', '--fail', str(f)], stdin=src, capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0 and r.stdout.strip().endswith('нет'), r.stdout + r.stderr


def test_komandy_roli_gde_stavit_i_snimat(tmp_path):
    p, r, z = stend(tmp_path)
    roli_na = {'pakardev': True, 'common': True, 'algor': None, 'router': False}
    out = []
    peredacha.main(['router', '--proba', '--plan', str(p), '--roli', str(r), '--zhurnal', str(z)], now=NOW, out=out.append, start_tg=roli_na.get)
    text = '\n'.join(out)
    assert "поставить на router:  ssh common@192.168.0.195 'python3 - postavit' < tools/direktor/rol_start_tg.py" in text
    assert "снять на common:  ssh common@192.168.0.45 'python3 - snyat'" in text
    assert 'снять на pakardev:  python3 tools/direktor/rol_start_tg.py snyat' in text
    assert 'снять на algor' not in text and 'algor — не прочитано' in text
