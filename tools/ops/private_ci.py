#!/usr/bin/env python3
"""Z118 Э2 · подготовка закрытой папки для CI (заготовка; в `.github/workflows/ci.yml` НЕ подключена — по слову владельца, после создания секрета).

  python3 tools/ops/private_ci.py klon       [--dest DIR] [--url URL] [--ref REF]   # клон закрытого репо по секрету REMLAB_PRIVATE_TOKEN; для тестов, проверяющих сами файлы
  python3 tools/ops/private_ci.py zaglushki  [--dest DIR]                          # копия tests/fixtures/private-stub/ ; для тестов, проверяющих код (без настоящих текстов)

Оба режима печатают `REMLAB_PRIVATE_DIR=<папка>` и, если задан GITHUB_ENV, дописывают эту строку туда — следующие шаги job читают файлы через `private_dir.put` из неё.
`klon` без токена НЕ пропускается тихо: код 1 и строка «ТОКЕНА НЕТ» — job красный (п. 8 приёмки: пропущенное не равно зелёному). Токен в командной строке, адресе и выводе не появляется:
уходит заголовком `http.extraheader` через окружение git, в сообщениях об ошибках заменён на «***».
Коды: 0 готово · 1 нет токена/клон не удался/в клоне нет каталога промптов · 2 ошибка запуска."""
import argparse
import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
URL = 'https://github.com/igortsk123/remlab-private.git'
TOKEN_ENV = 'REMLAB_PRIVATE_TOKEN'
STUB = REPO / 'tests' / 'fixtures' / 'private-stub'
PROBA = 'tools/floorplan/prompty/AKTIVNYE.json'      # без него закрытая папка бесполезна: читатели промптов упадут


def maskirovat(text, token):
    return text.replace(token, '***') if token else text


def komanda_klona(url, dest, token, ref=None):
    """(argv, env): токен — заголовком через переменные окружения git (GIT_CONFIG_COUNT), не в argv и не в адресе."""
    basic = base64.b64encode(('x-access-token:%s' % token).encode('utf-8')).decode('ascii')
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'http.extraheader',
           'GIT_CONFIG_VALUE_0': 'AUTHORIZATION: basic %s' % basic}
    argv = ['git', 'clone', '-q', '--depth', '1'] + (['--branch', ref] if ref else []) + [url, str(dest)]
    return argv, env


def klon(url, dest, ref=None):
    token = os.environ.get(TOKEN_ENV, '')
    if not token:
        print('ТОКЕНА НЕТ: секрет %s не передан в job — закрытые файлы не получены; это красный, а не пропуск' % TOKEN_ENV)
        return 1
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        print('ОШИБКА: %s уже не пуста — клонировать некуда' % dest)
        return 2
    argv, env = komanda_klona(url, dest, token, ref)
    p = subprocess.run(argv, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        print('КЛОН НЕ УДАЛСЯ (код %d): %s' % (p.returncode, maskirovat((p.stderr or p.stdout).strip(), token)[-400:]))
        return 1
    if not (dest / PROBA).is_file():
        print('В КЛОНЕ НЕТ %s — не тот репо или пустой' % PROBA)
        return 1
    sha = subprocess.run(['git', '-C', str(dest), 'rev-parse', 'HEAD'], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
    n = sum(1 for x in dest.rglob('*') if x.is_file() and '.git' not in x.relative_to(dest).parts)
    print('клон закрытого репо: файлов %d, коммит %s' % (n, sha[:9]))
    return 0


def zaglushki(dest):
    dest = Path(dest)
    if not (STUB / PROBA).is_file():
        print('ОШИБКА: нет заглушек %s' % STUB)
        return 2
    shutil.copytree(STUB, dest, dirs_exist_ok=True)
    print('заглушки: %s → %s' % (STUB, dest))
    return 0


def zapisat_okruzhenie(dest):
    line = 'REMLAB_PRIVATE_DIR=%s' % Path(dest).resolve()
    print(line)
    gh = os.environ.get('GITHUB_ENV')
    if gh:
        with open(gh, 'a', encoding='utf-8') as f:
            f.write(line + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sp = ap.add_subparsers(dest='cmd', required=True)
    for nm in ('klon', 'zaglushki'):
        p = sp.add_parser(nm)
        p.add_argument('--dest', help='куда положить (по умолчанию — новая папка во временной)')
        if nm == 'klon':
            p.add_argument('--url', default=os.environ.get('REMLAB_PRIVATE_URL', URL))
            p.add_argument('--ref')
    a = ap.parse_args(argv)
    dest = a.dest or tempfile.mkdtemp(prefix='remlab-private-')
    rc = klon(a.url, dest, a.ref) if a.cmd == 'klon' else zaglushki(dest)
    if rc == 0:
        zapisat_okruzhenie(dest)
    return rc


if __name__ == '__main__':
    sys.exit(main())
