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
    argv = ['hod', 'Z76', 'сделал «шаг» $(rm -rf x)', '--nz', 'abc', '--id', 'hod-1']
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
