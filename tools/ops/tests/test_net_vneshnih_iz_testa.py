"""Z76 п. 11 (Astra, 23.12): «из тестовой копии — никаких внешних действий» — общая проверка ДО расширения prepush (план «простой и проблемы суток»).

Защита двух слоёв:
  1. `conftest.py` рядом: у каждого теста в PATH первыми стоят заглушки ssh/scp/systemd-run/setsid с кодом 97 — настоящая команда не уйдёт, даже если
     скрипт-защита (блок «ТОЛЬКО ОСНОВНАЯ КОПИЯ») обойдена или забыта в новом скрипте;
  2. здесь — список всех скриптов, которые зовут эти команды: новый без записи в `OPISANY` — красный тест (запись = осознанное решение, кто и как его запускает).
Мутация: тот же тест без `conftest.py` проходит к настоящей команде (код не 97) — значит, останавливает именно заглушка.
Запуск: python3 -m pytest tools/ops/tests/test_net_vneshnih_iz_testa.py -q -p no:cacheprovider"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
KONFTEST = Path(__file__).with_name('conftest.py')
ZAPRESHCHENNYE = ('ssh', 'scp', 'systemd-run', 'setsid')
KOMANDA = re.compile(r'(^|[ \t;|&(`"=])(ssh|scp|rsync|systemd-run|setsid)[ \t"]', re.M)

BLOK, RUCHNOJ, SLUZHBA, ARENDA = 'блок защиты в скрипте', 'ручной запуск человеком/директором', 'крон/служба/ночной проход', 'арендная машина (Clore/Salad), платное'
OPISANY = {
    'tools/scout/publish_demo.sh': BLOK, 'tools/ops/tour-reissue.sh': BLOK,
    'deploy.sh': RUCHNOJ, 'infra/ci-runner/ustanovka.sh': RUCHNOJ, 'infra/server/ads-watchdog/deploy-watchdog.sh': RUCHNOJ,
    'tools/publish-test.sh': RUCHNOJ, 'tools/publish-test-dir.sh': RUCHNOJ, 'tools/direktor/bin/push-direktora.sh': RUCHNOJ,
    'tools/scout/render_gpu/build_render.sh': RUCHNOJ,
    # стенд Z101: sudo директора на pakardev; меняет только стенд (/mnt/test-sreda/stend, служба remlab-stend-worker), прод не трогает; без root и в тесте — «ОТКАЗ: через sudo» в первой строке
    'infra/test-env/stend-snimok.sh': RUCHNOJ,
    # сторож стенда Z177-r19: ставит директор вручную (proba/vypolnit/otkat) с pakardev на router или common; прод не трогает, только таймер стенда
    'infra/test-env/storozh-stenda/ustanovit.sh': RUCHNOJ,
    # лист бота входа на ПРОД Z177-q69: запускает ДИРЕКТОР вручную с pakardev (proba по умолчанию ничего не меняет; vypolnit/otkat правят .env прода и вебхук бота)
    'tools/ops/bot-vhoda-na-prod.sh': RUCHNOJ,
    'infra/server/scripts/catalog-watchdog.sh': SLUZHBA, 'tools/direktor/ad2/ad2-obhod.sh': SLUZHBA, 'tools/direktor/ad2/srez.sh': SLUZHBA,
    'tools/ops/backup-pull.sh': SLUZHBA, 'tools/ops/dev-checks.sh': SLUZHBA, 'tools/assets/demo_rt.sh': SLUZHBA, 'tools/assets/publish_rt.sh': SLUZHBA,
    'tools/scout/refresh_daily.sh': SLUZHBA, 'tools/scout/nightly_exam.sh': SLUZHBA, 'tools/scout/tunnel_watch.sh': SLUZHBA,
    'tools/scout/dev_render_backend.sh': SLUZHBA,
    'tools/scout/clore/k6_clore_start.sh': ARENDA, 'tools/scout/render_gpu/clore_boot.sh': ARENDA, 'tools/scout/salad/drain.sh': ARENDA,
    'tools/scout/salad/exposure_run.sh': ARENDA, 'tools/scout/salad/exposure_run2.sh': ARENDA, 'tools/scout/salad/heartbeat.sh': ARENDA,
    'tools/scout/salad/recolor_rollback.sh': ARENDA, 'tools/scout/salad/trellis/clore_entrypoint.sh': ARENDA,
}


def skripty_s_vneshnimi():
    out = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z', '*.sh'], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        pytest.skip('нет git-списка файлов')
    return sorted(f for f in out.stdout.split('\0') if f and (ROOT / f).is_file()
                  and KOMANDA.search((ROOT / f).read_text(encoding='utf-8', errors='replace')))


def chistyj_put(put):
    """PATH без папки заглушек: так видно, что было бы без conftest (внутри вложенного pytest, где свой conftest ставит свою)."""
    return os.pathsep.join(p for p in put.split(os.pathsep) if 'net-vneshnego' not in p)


# ── слой 1: заглушки ──

@pytest.mark.parametrize('imya', ZAPRESHCHENNYE)
def test_vyzov_vneshnej_komandy_iz_testa_padaet(imya):
    r = subprocess.run([imya, 'root@89.167.127.0', 'id'], capture_output=True, text=True, timeout=30)
    assert r.returncode == 97 and f'ЗАПРЕЩЕНО: тест вызвал внешнее действие «{imya} root@89.167.127.0 id»' in r.stderr, r.stdout + r.stderr


def test_vyzov_cherez_shell_i_skript_tozhe_padaet(tmp_path):
    """Скрипт, запущенный тестом без подмены, до сервера не доходит: ssh внутри него — заглушка."""
    s = tmp_path / 'vykladka.sh'
    s.write_text('#!/usr/bin/env bash\nssh -p 22222 root@89.167.127.0 "rm -rf /opt/remlab/x"\necho DOSHLO\n', encoding='utf-8')
    r = subprocess.run(['bash', str(s)], capture_output=True, text=True, timeout=30)
    assert 'ЗАПРЕЩЕНО' in r.stderr and r.stdout.strip() == 'DOSHLO'            # скрипт без set -e идёт дальше, но команда на сервер не ушла
    s.write_text('#!/usr/bin/env bash\nset -e\nssh root@89.167.127.0 id\necho DOSHLO\n', encoding='utf-8')
    r = subprocess.run(['bash', str(s)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 97 and 'DOSHLO' not in r.stdout


def test_svoya_zaglushka_ostayotsya_pervoj(tmp_path):
    """Прежние тесты (publish_demo, ssh_keys…) ставят свою папку с заглушками в начало PATH — она выигрывает, они не задеты."""
    (tmp_path / 'ssh').write_text('#!/bin/sh\necho svoj-ssh\n', encoding='utf-8')
    (tmp_path / 'ssh').chmod(0o755)
    r = subprocess.run(['ssh', 'x'], capture_output=True, text=True, timeout=30, env={**os.environ, 'PATH': f'{tmp_path}{os.pathsep}{os.environ["PATH"]}'})
    assert r.returncode == 0 and r.stdout.strip() == 'svoj-ssh'


@pytest.mark.vneshnee_nastoyashchee
def test_metka_snimaet_zaglushki():
    assert 'net-vneshnego' not in os.environ['PATH']


def test_zaglushki_ne_trogayut_obychnye_komandy():
    assert subprocess.run(['git', '--version'], capture_output=True, timeout=30).returncode == 0
    assert subprocess.run(['rsync', '--version'], capture_output=True, timeout=30).returncode == 0            # rsync закрыт только через ssh, локально работает


def _poezd(tmp_path, s_konftestom):
    d = tmp_path / ('s' if s_konftestom else 'bez')
    d.mkdir()
    if s_konftestom:
        shutil.copy(KONFTEST, d / 'conftest.py')
    (d / 'test_vyzov.py').write_text(
        'import subprocess\n\n\ndef test_ssh():\n    r = subprocess.run(["ssh", "-V"], capture_output=True, text=True)\n    assert r.returncode == 97, (r.returncode, r.stdout, r.stderr)\n', encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTEST_')}
    env['PATH'] = chistyj_put(env['PATH'])
    return subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '--rootdir', str(d), str(d)], capture_output=True, text=True, env=env, cwd=d, timeout=120)


def test_mutaciya_bez_conftest_vyzov_dohodit_do_nastoyashchej_komandy(tmp_path):
    """Мутация (по плану): с conftest вызов получает 97 (тест-проба зелёный); без него — настоящий `ssh -V` отвечает сам, код не 97: тест-проба красный."""
    s = _poezd(tmp_path, True)
    assert s.returncode == 0 and '1 passed' in s.stdout, s.stdout + s.stderr
    bez = _poezd(tmp_path, False)
    assert bez.returncode != 0 and '1 failed' in bez.stdout, 'мутация не поймана: без conftest заглушки не нужны?\n' + bez.stdout + bez.stderr


def test_skript_zashchity_obojdyon_zaglushka_ostanavlivaet_sama(tmp_path):
    """Самое опасное из 22.12: блок «ТОЛЬКО ОСНОВНАЯ КОПИЯ» не сработал (копия выглядит основной, PYTEST-метки в окружении нет) — настоящий откат идёт к ssh.
    Здесь он упирается в заглушку conftest и в systemd-run не доходит."""
    kopiya = tmp_path / 'home' / 'igor' / 'remlab'
    for f in ('tools/scout/publish_demo.sh', 'tools/ops/tour-reissue.sh', 'infra/server/hardening/ssh-keys/known_hosts'):
        (kopiya / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, kopiya / f)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PUB_', 'TOUR_REISSUE_', 'PYTEST_')) and k not in ('GITHUB_ACTIONS', 'REMLAB_KNOWN_HOSTS')}
    env.update(HOME=str(tmp_path / 'home'), XDG_RUNTIME_DIR=str(tmp_path))
    r = subprocess.run(['bash', str(kopiya / 'tools/scout/publish_demo.sh'), '--rollback'], env=env, capture_output=True, text=True, timeout=120, cwd=kopiya / 'tools/scout')
    tekst = r.stdout + r.stderr
    assert 'ЗАПРЕЩЕНО' in tekst or r.returncode != 0, tekst
    assert 'проход запущен в фоне' not in tekst and 'systemd-run --user' not in tekst, 'настоящий перевыпуск туров мог уйти:\n' + tekst


# ── слой 2: список скриптов ──

def test_kazhdyj_skript_s_vneshnimi_komandami_opisan():
    nashli = skripty_s_vneshnimi()
    assert nashli, 'ни одного скрипта не нашлось — регулярка сломана?'
    novye = [f for f in nashli if f not in OPISANY]
    assert not novye, ('новый скрипт зовёт ssh/scp/rsync/systemd-run/setsid: впишите в OPISANY, кто и как его запускает, и если он меняет прод — поставьте блок '
                       '«ТОЛЬКО ОСНОВНАЯ КОПИЯ» как в tour-reissue.sh (22.12): ' + ', '.join(novye))


def test_opisanye_skripty_sushchestvuyut_i_bloki_na_meste():
    for f, kat in OPISANY.items():
        assert (ROOT / f).is_file(), f'{f}: описан, но файла нет — уберите запись'
        if kat == BLOK:
            t = (ROOT / f).read_text(encoding='utf-8')
            assert '# >>> ТОЛЬКО ОСНОВНАЯ КОПИЯ' in t and 'PYTEST_CURRENT_TEST' in t, f'{f}: блок защиты пропал'


def test_konftest_i_spisok_zaglushek_soglasovany():
    t = KONFTEST.read_text(encoding='utf-8')
    assert "ZAPRESHCHENNYE = ('ssh', 'scp', 'systemd-run', 'setsid')" in t and 'autouse=True' in t
