#!/usr/bin/env python3
"""Z118 · вход в ghcr для Salad/Clore — `migrate_groups.ghcr_auth()`: сначала файл ключа ЧТЕНИЯ, потом прежний вход docker. БЕЗ сети, ключи подставные.

Проверяет:
  1) файл ключа чтения есть (права 600) — берётся логин владельца и токен из файла, вход docker не читается;
  2) файл с правами шире 600 — отказ (ключ не должен быть виден другим);
  3) пустой файл — отказ, а не тихий откат на вход с записью;
  4) файла нет — прежнее поведение: вход из ~/.docker/config.json;
  5) нет ни файла, ни входа docker — та же ошибка, что была (не молчим);
  6) путь к файлу меняется только переменной REMLAB_GHCR_READ_FILE (проверка не залезает в реальный домашний каталог);
  7) значение токена не попадает в текст ошибок.
Запуск: ~/venvs/scout/bin/python tests_ghcr_auth.py
"""
import base64
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.path.dirname(SCOUT))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_ghcr_auth')
import migrate_groups as MG  # noqa: E402

FAILS: list[str] = []
TOKEN = 'ghp_PODSTAVNOJ_KLYUCH_CHTENIYA_0123456789'
OLD = 'ghp_PODSTAVNOJ_STARYJ_KLYUCH_ZAPISI_9876543210'


def check(cond: bool, what: str) -> None:
    print(('  ✓ ' if cond else '  ✗ ') + what)
    if not cond:
        FAILS.append(what)


def refuses(fn) -> str:
    try:
        fn()
    except Exception as e:  # noqa: BLE001 — нужен текст любой ошибки
        return '%s: %s' % (type(e).__name__, e)
    return ''


def main() -> None:
    d = tempfile.mkdtemp(prefix='rt-ghcr-')
    home = os.path.join(d, 'home')
    os.makedirs(os.path.join(home, '.docker'))
    old_home, old_env = os.environ.get('HOME'), os.environ.get('REMLAB_GHCR_READ_FILE')
    os.environ['HOME'] = home                                    # ~ внутри проверки — подставной каталог
    f = os.path.join(d, 'ghcr-read-token')
    os.environ['REMLAB_GHCR_READ_FILE'] = f
    try:
        cfg = os.path.join(home, '.docker', 'config.json')
        json.dump({'auths': {'ghcr.io': {'auth': base64.b64encode(('olduser:' + OLD).encode()).decode()}}}, open(cfg, 'w'))

        open(f, 'w').write(TOKEN + '\n')
        os.chmod(f, 0o600)
        a = MG.ghcr_auth()
        check(a == {'basic': {'username': MG.GHCR_READ_USER, 'password': TOKEN}}, 'файл 600: логин владельца и токен из файла')
        check(a['basic']['password'] != OLD, 'вход docker с записью при этом не берётся')

        os.chmod(f, 0o644)
        err = refuses(MG.ghcr_auth)
        check('chmod 600' in err, 'файл 644 — отказ с подсказкой chmod 600')
        check(TOKEN not in err, 'токен не попал в текст ошибки (права)')

        os.chmod(f, 0o600)
        open(f, 'w').write('\n  \n')
        err = refuses(MG.ghcr_auth)
        check('пуст' in err, 'пустой файл — отказ, не тихий откат на вход с записью')

        os.remove(f)
        a = MG.ghcr_auth()
        check(a == {'basic': {'username': 'olduser', 'password': OLD}}, 'файла нет — прежнее поведение: вход из ~/.docker/config.json')

        os.remove(cfg)
        err = refuses(MG.ghcr_auth)
        check(err != '' and OLD not in err, 'нет ни файла, ни входа docker — ошибка, как раньше (не молчим), без значений')

        del os.environ['REMLAB_GHCR_READ_FILE']
        check(MG.ghcr_read_file() == os.path.join(home, '.config', 'remlab', 'ghcr-read-token'), 'без переменной путь — ~/.config/remlab/ghcr-read-token')
    finally:
        for k, v in (('HOME', old_home), ('REMLAB_GHCR_READ_FILE', old_env)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    if FAILS:
        print(f'\nПРОВАЛ: {len(FAILS)}')
        sys.exit(1)
    print('\nвсе проверки прошли')


if __name__ == '__main__':
    main()
