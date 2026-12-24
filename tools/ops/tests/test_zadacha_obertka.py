"""`zadacha` на четырёх машинах (очередь 2, шаг 2 Astra-2): не на pakardev команда уходит туда по ssh с теми же аргументами; на pakardev — работает сама.
Запуск: `python -m pytest tools/ops/tests/test_zadacha_obertka.py -q -p no:cacheprovider`."""
import importlib.machinery
import importlib.util
import os
import shlex
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, '..', '..', 'direktor', 'bin')


def zagruzit():
    loader = importlib.machinery.SourceFileLoader('zadacha_bin', os.path.join(BIN, 'zadacha'))
    spec = importlib.util.spec_from_loader('zadacha_bin', loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


Z = zagruzit()


def test_не_на_pakardev_команда_уходит_по_ssh_с_теми_же_аргументами():
    argv = ['hod', 'Z76', 'сделал «шаг» $(rm -rf x)', '--nz', '@~/k/nz', '--id', 'hod-1']
    s = Z.perenapravit(argv, uzel='common', env={})
    assert s[0] == 'ssh' and 'BatchMode=yes' in s and 'pakar@192.168.0.44' in s
    udal = s[-1]
    assert udal.startswith('cd ~/igor/remlab && ZADACHA_ZDES=1 python3 tools/direktor/bin/zadacha ')
    assert shlex.split(udal.split('zadacha ', 1)[1]) == argv                             # на той стороне аргументы разберутся в тот же список, подстановки не раскрываются


def test_на_pakardev_и_при_ZADACHA_ZDES_и_своём_каталоге_журнала_не_уходит():
    assert Z.perenapravit(['spisok'], uzel='pakardev', env={}) is None
    assert Z.perenapravit(['spisok'], uzel='common', env={'ZADACHA_ZDES': '1'}) is None             # на pakardev после перенаправления — выполнять, не гонять по кругу
    assert Z.perenapravit(['spisok'], uzel='common', env={'ZHURNAL_ZADACH_DIR': '/tmp/x'}) is None   # тесты и ручной каталог


def test_ключ_из_файла_не_раскрывается_здесь_а_только_на_pakardev():
    s = Z.perenapravit(['kvit', 'E1', 'zakryt', '--dt', '@~/.local/state/remlab/direktor.klyuch'], uzel='algor', env={})
    assert "'@~/.local/state/remlab/direktor.klyuch'" in s[-1]                           # кавычки: тильду раскроет сама команда на pakardev, ключ не читается с этой машины


def test_установщик_разбирается_и_без_аргумента_только_проба():
    p = os.path.join(BIN, 'zadacha-ustanovka')
    assert subprocess.run(['bash', '-n', p]).returncode == 0
    t = open(p, encoding='utf-8').read()
    assert 'DA=0' in t and '[ "$1" = "--da" ] && DA=1' in t and 'if [ "$DA" = 1 ]' in t    # без --da в ~/.local/bin ничего не пишется


def test_явный_ключ_не_попадает_в_аргументы_ssh_а_идёт_по_stdin():
    """Astra, п.5: `--nz abc` / `--dt=abc` были видны в `ps` здесь и на pakardev."""
    sek = []
    s = Z.perenapravit(['hod', 'Z76', 'шаг', '--nz', 'СЕКРЕТ-1', '--dt=СЕКРЕТ-2', '--id', 'h1'], uzel='common', env={}, sekrety=sek)
    assert sek == ['СЕКРЕТ-1', 'СЕКРЕТ-2']
    assert not any('СЕКРЕТ' in x for x in s)                                                   # ни в одном аргументе ssh
    udal = s[-1]
    assert udal.startswith('IFS= read -r ZADACHA_S0 && export ZADACHA_S0 && IFS= read -r ZADACHA_S1 && export ZADACHA_S1 && cd ~/igor/remlab')
    assert shlex.split(udal.split('zadacha ', 1)[1]) == ['hod', 'Z76', 'шаг', '--nz', '@env:ZADACHA_S0', '--dt', '@env:ZADACHA_S1', '--id', 'h1']
    r = subprocess.run(['bash', '-c', udal.split('cd ~/igor/remlab')[0] + 'printf "%s|%s" "$ZADACHA_S0" "$ZADACHA_S1"'], input='СЕКРЕТ-1\nСЕКРЕТ-2\n', capture_output=True, text=True)
    assert r.stdout == 'СЕКРЕТ-1|СЕКРЕТ-2'                                                       # на той стороне значения приходят в переменные окружения
    sek = []
    s = Z.perenapravit(['kvit', 'E1', 'zakryt', '--dt', '@~/.local/state/remlab/direktor.klyuch'], uzel='common', env={}, sekrety=sek)
    assert sek == [] and s[-1].startswith('cd ~/igor/remlab')                                  # ключ из файла — как раньше, ничего по stdin
    try:
        Z.perenapravit(['hod', '--nz', 'а\nб'], uzel='common', env={}, sekrety=[])
        assert False, 'ключ с переводом строки должен отклоняться'
    except SystemExit as e:
        assert 'перевод' in str(e.code)


def _main(argv, d, env=None):
    import io
    import sys
    sys.path.insert(0, os.path.join(BIN, '..'))
    import zhurnal_zadach as ZZ
    err = io.StringIO()
    old = sys.stderr
    sys.stderr = err
    try:
        rc = ZZ.main(argv, d=d, out=io.StringIO())
    finally:
        sys.stderr = old
    return rc, err.getvalue()


def test_ключ_директора_из_файла_с_правами_шире_0600_отклоняется(tmp_path, monkeypatch):
    d = str(tmp_path / 'zh')
    os.makedirs(d)
    k = tmp_path / 'dt.key'
    k.write_text('ключ\n', encoding='utf-8')
    os.chmod(k, 0o644)
    rc, err = _main(['spisok', '--dt', '@' + str(k)], d)
    assert rc == 2 and 'доступен другим' in err and '644' in err
    os.chmod(k, 0o600)
    assert _main(['spisok', '--dt', '@' + str(k)], d)[0] == 0                                  # 0600 — читается
    n = tmp_path / 'nz.key'
    n.write_text('ключ\n', encoding='utf-8')
    os.chmod(n, 0o644)
    rc, err = _main(['spisok', '--nz', '@' + str(n)], d)
    assert rc == 0 and 'права 644' in err                                                      # ключ работника — предупреждение, не отказ


def test_ключ_из_окружения_и_отказ_без_переменной(tmp_path, monkeypatch):
    d = str(tmp_path / 'zh')
    os.makedirs(d)
    monkeypatch.setenv('ZADACHA_S0', 'знач')
    assert _main(['spisok', '--nz', '@env:ZADACHA_S0'], d)[0] == 0
    monkeypatch.delenv('ZADACHA_S0')
    rc, err = _main(['spisok', '--nz', '@env:ZADACHA_S0'], d)
    assert rc == 2 and 'переменной ZADACHA_S0 нет' in err


# ── установщик: отказ ssh / резервной копии / пробы не прячется (Astra, п.5) ──

FAKE_SSH = '''#!/bin/sh
echo "ssh $*" >> "$FAKE_LOG"
if [ "$1" = "-n" ]; then                      # внешний вызов установщика на машину: команду выполняем здесь же, в подставном HOME
  for last; do :; done
  [ "$FAKE_MODE" = refuse ] && { echo "Connection refused"; exit 255; }
  exec sh -c "$last"
fi
[ "$FAKE_MODE" = pd ] && { echo "нет пути до pakardev"; exit 255; }      # внутренний `ssh pakar@… true` (проба доступа машины до pakardev)
exit 0
'''
FAKE_SCP = '''#!/bin/sh
echo "scp $*" >> "$FAKE_LOG"
[ "$FAKE_MODE" = scp ] && exit 1
for a; do dst="$src"; src="$a"; done
mkdir -p "$HOME/.local/bin" && cp "$dst" "$HOME/.local/bin/zadacha.new"
'''
FAKE_CP = '''#!/bin/sh
[ "$FAKE_MODE" = bak ] && { echo "cp: нет места" >&2; exit 1; }
exec /bin/cp "$@"
'''
FAKE_PY = '''#!/bin/sh
[ "$FAKE_MODE" = prov ] && [ "$1" != "-c" ] && { echo "zadacha proverit: ❗ журнал"; exit 3; }
exec "$REAL_PY" "$@"
'''


def _ustanovka(tmp_path, mode, *args):
    bin_ = tmp_path / 'bin'
    bin_.mkdir(exist_ok=True)
    for n, t in (('ssh', FAKE_SSH), ('scp', FAKE_SCP), ('cp', FAKE_CP), ('python3', FAKE_PY)):
        (bin_ / n).write_text(t, encoding='utf-8')
        (bin_ / n).chmod(0o755)
    home = tmp_path / ('home-' + str(len(list(tmp_path.glob('home-*')))))                     # у каждого вызова свой HOME: ссылка прошлого прогона не должна вести в настоящий файл
    (home / '.local' / 'bin').mkdir(parents=True)
    (home / '.local' / 'bin' / 'zadacha').write_text('старый\n', encoding='utf-8')                  # уже стоит старая — её нужно сохранить
    log = tmp_path / 'log'
    log.write_text('', encoding='utf-8')
    import sys
    env = dict(os.environ, PATH=f'{bin_}{os.pathsep}{os.environ["PATH"]}', HOME=str(home), FAKE_LOG=str(log), FAKE_MODE=mode, ZADACHA_MASHINY='m1@x m2@y',
               ZHURNAL_ZADACH_DIR=str(tmp_path / 'zh'), REAL_PY=sys.executable, REMLAB_REPO=os.path.join(BIN, '..', '..', '..'))
    r = subprocess.run(['bash', os.path.join(BIN, 'zadacha-ustanovka'), *args], capture_output=True, text=True, env=env)
    return r, log.read_text(encoding='utf-8'), home


def test_установщик_всё_хорошо_код_0_и_ИТОГ(tmp_path):
    r, log, home = _ustanovka(tmp_path, 'ok', '--da')
    assert r.returncode == 0 and 'ИТОГ: всё прошло' in r.stdout and '❗' not in r.stdout, r.stdout
    assert log.count('scp ') == 2 and os.path.islink(home / '.local' / 'bin' / 'zadacha')
    assert len(list((home / '.local' / 'bin').glob('zadacha.bak-*'))) >= 1                      # старая сохранена (на подставной «машине» — тот же HOME)


def test_установщик_отказ_ssh_и_недоступность_pakardev_видны_и_ничего_не_копируется(tmp_path):
    for mode in ('refuse', 'pd'):
        for args in ((), ('--da',)):
            r, log, home = _ustanovka(tmp_path, mode, *args)
            assert r.returncode == 1 and '❗ m1@x: проба не прошла' in r.stdout and 'ИТОГ: ❗' in r.stdout, (mode, args, r.stdout)
            assert 'scp ' not in log                                                              # до отказа ничего не копируем


def test_установщик_не_ставит_без_резервной_копии_и_видит_сбой_копирования_и_пробы(tmp_path):
    r, log, home = _ustanovka(tmp_path, 'bak', '--da')
    assert r.returncode == 1 and 'нет резервной копии' in r.stdout and 'scp ' not in log, r.stdout
    r, log, home = _ustanovka(tmp_path, 'scp', '--da')
    assert r.returncode == 1 and 'копирование не удалось' in r.stdout
    r, log, home = _ustanovka(tmp_path, 'prov', '--da')
    assert r.returncode == 1 and 'после установки zadacha proverit не прошла' in r.stdout, r.stdout
