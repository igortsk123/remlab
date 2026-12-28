"""derzhat_kodom: путь ~/remlab-logs, который читает код, чистка и удаление по списку не трогают (Z167-n45, 28.12).

ЗАЧЕМ. 27.12 уборка перенесла на cpu1 и убрала с pakardev папки ~/remlab-logs, часть которых читает код: пустая папка списков заморозки красила prepush
(test_no_frozen_sheets_in_repo), пропали входы страницы конвейеров и AD2. Скрипты той уборки лежали вне репо и защиты blok1 не знали.
Теперь: список путей — tools/ops/derzhat_kodom.txt; blok1.protected (а с ним udalit_spisok.py) отказывает в любом пути из него.
Тест 1: каждая запись списка защищена (папка и файл внутри), чужие пути — нет, нечитаемый список → отказ всему под remlab-logs.
Тест 2 (нужен диск с ~/remlab-logs): каждый путь ~/remlab-logs/X из кода tools/ и .github, который есть на диске, — в списке (или «-путь» с причиной «не вход»).
  Появился новый путь в коде → тест красный, пока строка не добавлена. Нет диска (CI GitHub) — пропуск с явной строкой «проверено 0 — НЕ зелёный»."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
REPO = OPS.parents[1]
sys.path.insert(0, str(OPS))
import blok1 as B  # noqa: E402

LOGS = os.path.expanduser('~/remlab-logs')
KONT = {'etazhi-walls', 'konveyer-75', 'trial', 'floorplan-bench', 'mesh-models-1118', 'planwalk-src'}   # контейнеры: защищаем вторым уровнем
RX = re.compile(r'(?:/home/pakar|~|%h|\$HOME)/remlab-logs/([A-Za-z0-9_.@-]+(?:/[A-Za-z0-9_.@-]+)?)')
KOD = ('.py', '.sh', '.json', '.js', '.mjs', '.ts', '.tsx', '.tsv', '.yml', '.yaml', '.service', '.timer', '.md')


def zapisi():
    ud, ne = [], {}
    for ln in open(B.DERZHAT_KODOM, encoding='utf-8'):
        if not ln.strip() or ln.startswith('#'):
            continue
        a = ln.rstrip('\n').split('\t')
        if a[0].startswith('-'):
            ne[a[0][1:]] = a[1] if len(a) > 1 else ''
        else:
            ud.append(a[0])
    return ud, ne


@pytest.fixture(autouse=True)
def chisto(monkeypatch, tmp_path):
    monkeypatch.setenv('REMLAB_VLADELEC', str(tmp_path / 'reestr.json'))
    monkeypatch.setattr(B, '_REESTR', {})
    monkeypatch.setattr(B, '_METKI', {})
    monkeypatch.setattr(B, '_DK', {})


def test_zapisi_est_i_zashishcheny():
    ud, ne = zapisi()
    assert len(ud) >= 100, 'в списке подозрительно мало путей: %d' % len(ud)
    for x in ud:
        assert not x.startswith('/') and '..' not in x.split('/'), x
        for tail in ('', '/vnutri/fajl.json'):
            why = B.derzhat_kodom(os.path.join(LOGS, x) + tail)
            assert why and 'читает код' in why, (x + tail, why)
            assert B.protected(os.path.join(LOGS, x) + tail, set()), x
    for x in ne:
        assert x not in ud, 'путь и в защите, и в «не вход»: ' + x


def test_chuzhoe_ne_zashishcheno():
    assert B.derzhat_kodom(os.path.join(LOGS, 'novaya-papka-bez-koda', 'a.json')) is None
    assert B.derzhat_kodom('/tmp/etazhi-walls/nc-models/a.py') is None            # вне remlab-logs
    assert B.derzhat_kodom(os.path.join(LOGS, 'etazhi-walls', 'sb100x', 'a')) is None   # префикс по частям пути, не по буквам
    assert B.derzhat_kodom(os.path.join(LOGS, 'etazhi-walls', 'otladka', 'a')) is None  # осознанно «не вход»


def test_korni_na_hdd(monkeypatch):
    for kor in ('/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv'):
        assert B.derzhat_kodom(kor + '/etazhi-walls/zamorozheno-spiski/ekzamen-99.txt'), kor


def test_spisok_ne_chitaetsya_otkaz_vsemu(monkeypatch, tmp_path):
    monkeypatch.setattr(B, 'DERZHAT_KODOM', str(tmp_path / 'net-takogo.txt'))
    why = B.derzhat_kodom(os.path.join(LOGS, 'lyuboj', 'put'))
    assert why and 'не читается' in why
    assert B.derzhat_kodom('/tmp/lyuboj/put') is None


def test_udalit_spisok_otkazyvaet():
    import udalit_spisok as U

    class Zhivye:
        def holds(self, p):
            return False
    why = U.prichina(os.path.join(LOGS, 'etazhi-walls', 'zamorozheno-spiski', 'ekzamen-99.txt'), set(), Zhivye())
    assert why and ('читает код' in why or 'замороз' in why or 'zamoroz' in why), why


def test_kazhdyj_put_iz_koda_v_spiske():
    if not os.path.isdir(LOGS):
        pytest.skip('ДЕРЖАТ-КОДОМ ПРОПУЩЕНО: нет %s, проверено 0 — это НЕ зелёный; настоящая проверка — prepush на рабочей машине' % LOGS)
    ud, ne = zapisi()
    fs = subprocess.run(['git', 'ls-files', '-z', '--', 'tools', '.github'], cwd=REPO, capture_output=True, check=True).stdout.split(b'\0')
    net, proveno = {}, 0
    for f in fs:
        f = f.decode()
        if not f or not f.endswith(KOD) or 'disk-clean' in f or f in ('tools/ops/tests/test_derzhat_kodom.py',):
            continue
        p = REPO / f
        try:
            if p.stat().st_size > 3_000_000:
                continue
            txt = p.read_text(errors='replace')
        except OSError:
            continue
        for m in RX.finditer(txt):
            parts = m.group(1).rstrip('.').split('/')
            top = parts[0]
            if top in KONT:
                if len(parts) < 2:
                    continue
                key = '/'.join(parts[:2])
            else:
                key = top
            if not key or key.endswith(("-", "_")) or not os.path.lexists(os.path.join(LOGS, key)):
                continue
            proveno += 1
            if any(key == x or key.startswith(x + '/') for x in ud) or any(key == x or key.startswith(x + '/') for x in ne):
                continue
            net.setdefault(key, f)
    assert proveno > 100, 'ДЕРЖАТ-КОДОМ: проверено ссылок %d — подозрительно мало, страж ничего не проверил' % proveno
    assert not net, 'путь из кода есть на диске, но нет в tools/ops/derzhat_kodom.txt (добавь строку «путь<TAB>кто читает» или «-путь<TAB>почему не вход»):\n' + \
        '\n'.join('  %s ← %s' % (k, v) for k, v in sorted(net.items()))
    print('ДЕРЖАТ-КОДОМ ПРОШЛИ: ссылок %d, путей в списке %d, не входов %d' % (proveno, len(ud), len(ne)))
