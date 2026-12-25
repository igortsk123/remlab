#!/usr/bin/env python3
"""АВТОПРОВЕРКА «КАЖДЫЙ ДРАЙВЕР, СОЗДАЮЩИЙ ГРУППУ SALAD, ПОДКЛЮЧАЕТ ПОЛНЫЙ НАБОР СТОРОЖЕЙ» (T-20261212-17, владелец TG 5195/5220, совет 301, правило P-072).

Зачем. 12.12 драйвер проб `trellis_trial.py` подключал 4 из 8 сторожей общего набора `kit_driver` (докачка образа, лестница, повтор create, OOM): сбой DNS уронил опрос, группа жила без хозяина
(≈ 2 долл.), а `trial-pixal3d-*` не гасил никто. Общее правило (одно, без имён товаров): файл, который создаёт группу (`create_and_start(` или `api_retry(` — POST create/start), содержит вызовы
ВСЕГО набора: PullGuard · TierLadder|DeployGuard · JobStall · post_job · node_lost_step · NetSafeBR|net_retry · holder_do (держатель группы в реестре для сторожа сирот).
Файл без набора — красный CI; исключение — только строка в `EXEMPT` с причиной (и датой), без причины — тоже красный. Исключение, у которого набор уже полный или файл исчез, — красный (убрать строку).

ОБРАЗ (Z103, владелец TG 3914 «сделай чтоб больше никогда не нарушал»): тот же файл обязан звать `check_image` / `image_check` (digest, размер, метка рецепта — ДО группы). `EXEMPT` от этого
НЕ освобождает (рендер-машина и замер карт были в нём и создавали группы без проверки образа): исключение — только строка в `EXEMPT_IMAGE` с причиной, цель — пустой словарь.

    python3 tools/ops/salad_guards_check.py             # проверить дерево; находка → код 1 с файлом и списком недостающего
    python3 tools/ops/salad_guards_check.py --selftest  # на поддельных файлах во временной папке
Код: 0 — всё на месте; 1 — есть находки."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))

# имя набора → регулярка вызова/использования (любая из альтернатив)
SET = {
    'PullGuard': r'\bPullGuard\b',
    'TierLadder|DeployGuard': r'\b(?:TierLadder|DeployGuard)\b',
    'JobStall': r'\bJobStall\b',
    'post_job': r'\bpost_job\b',
    'node_lost_step': r'\bnode_lost_step\b',
    'NetSafeBR|net_retry': r'\b(?:NetSafeBR|net_retry)\b',
    'holder_do': r'\bholder_do\b',
}
CREATES = re.compile(r'\b(?:create_and_start|api_retry)\s*\(')
IMAGE_CHECK = re.compile(r'\b(?:check_image|image_check)\b')   # проверка образа драйвера: вызов `KD.check_image(` или передача `image_check=`
SKIP_PARTS = ('/tests/', '/tests_', '/test_', '__pycache__', '/node_modules/')

# файл (от корня репо) → причина исключения. Новая строка — только со словом директора; цель — пустой список.
EXEMPT = {
    'tools/scout/render_gpu/bench_run.py': 'общий вход render_gpu: тонкая обёртка над kit_driver.api_retry (create/start), цикла ожидания нет; сторож — render-guard.py на сервере (12.12)',
    'tools/scout/render_gpu/render_machine.py': 'контроллер рендер-машины: свои правила и отметка на приёмнике, сирот гасит infra/server/render-guard.py (12.12)',
    'tools/ops/salad_recount.py': 'пересчёты /try: держатель + лестница есть, сирот `trial-recount-*` гасит tools/ops/salad_live.py --stop-orphans; остальной набор — долг T-17 (12.12)',
    'tools/scout/stablegen/sg_salad.py': 'драйвер StableGen: лестница есть, набор не подключён — долг T-17 (12.12), подключить при следующей правке драйвера',
}


# файл → причина, почему ему можно создавать группу без проверки образа. Новая строка — только со словом директора; цель — пустой список.
EXEMPT_IMAGE: dict = {}


def tracked_py(root: str) -> list[str]:
    try:
        out = subprocess.run(['git', 'ls-files', '*.py'], cwd=root, capture_output=True, text=True, timeout=60, check=True).stdout.split()
        return out
    except (subprocess.SubprocessError, OSError):
        res = []
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in ('.git', 'node_modules', '__pycache__')]
            res += [os.path.relpath(os.path.join(d, f), root) for f in fs if f.endswith('.py')]
        return res


def bez_kommentariev(text: str) -> str:
    """Текст Python без комментариев (`#…` по токенам, строки не трогаем); не разбирается — как есть (сторож строже, не мягче)."""
    import io
    import tokenize
    try:
        toks = [t for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type != tokenize.COMMENT]
        return tokenize.untokenize(toks)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return text


def check_text(text: str) -> tuple[bool, list[str]]:
    """→ (создаёт ли группу, чего из набора нет)."""
    if not CREATES.search(bez_kommentariev(text)):        # «api_retry (…)» в комментарии — не создание группы (к6 21.12: ложная находка на migrate_groups.py)
        return False, []
    return True, [k for k, rx in SET.items() if not re.search(rx, text)]


def image_checked(text: str) -> bool:
    """Файл зовёт проверку образа в коде (слово в комментарии не считается)."""
    return bool(IMAGE_CHECK.search(bez_kommentariev(text)))


def scan(root: str, exempt: dict | None = None, exempt_image: dict | None = None) -> list[str]:
    exempt = EXEMPT if exempt is None else exempt
    exempt_image = EXEMPT_IMAGE if exempt_image is None else exempt_image
    bad, seen_exempt, seen_image = [], set(), set()
    me = os.path.relpath(os.path.abspath(__file__), root)
    for rel in sorted(tracked_py(root)):
        if rel == me or any(p in '/' + rel for p in SKIP_PARTS):
            continue
        try:
            text = open(os.path.join(root, rel), encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        creates, missing = check_text(text)
        if not creates:
            continue
        if rel in exempt_image:
            seen_image.add(rel)
            if not str(exempt_image[rel]).strip():
                bad.append(f'{rel}: исключение по образу без причины')
            elif image_checked(text):
                bad.append(f'{rel}: проверка образа уже есть — исключение не нужно: удалить ключ этого файла из словаря EXEMPT_IMAGE в tools/ops/salad_guards_check.py')
        elif not image_checked(text):
            bad.append(f'{rel}: создаёт группу Salad без проверки образа (kit_driver.check_image: digest, размер, метка рецепта) — вызвать её ДО создания группы (Z103); исключение — только строка в EXEMPT_IMAGE с причиной')
        if rel in exempt:
            seen_exempt.add(rel)
            if not str(exempt[rel]).strip():
                bad.append(f'{rel}: исключение без причины')
            elif not missing:
                bad.append(f'{rel}: набор уже полный — исключение не нужно: удалить ключ этого файла из словаря EXEMPT в tools/ops/salad_guards_check.py (сам драйвер не менять)')
            continue
        if missing:
            bad.append(f'{rel}: создаёт группу Salad, а из набора сторожей нет: {", ".join(missing)} — подключить недостающее из kit_driver.py (правило P-072); исключение в EXEMPT — только с причиной и датой и только если у драйвера есть иной сторож (например серверный)')
    for rel in sorted(set(exempt_image) - seen_image):
        bad.append(f'{rel}: в EXEMPT_IMAGE, но файл не создаёт группу Salad или исчез — удалить его ключ из словаря EXEMPT_IMAGE в tools/ops/salad_guards_check.py')
    for rel in sorted(set(exempt) - seen_exempt):
        bad.append(f'{rel}: в EXEMPT, но файл не создаёт группу Salad или исчез — удалить его ключ из словаря EXEMPT в tools/ops/salad_guards_check.py')
    return bad


def selftest() -> int:
    bad = []

    def ok(name, cond):
        print(('OK   ' if cond else 'FAIL ') + name)
        if not cond:
            bad.append(name)
    full = '\n'.join(['KD.create_and_start(x)', 'KD.check_image(i)', 'PullGuard()', 'TierLadder()', 'JobStall()', 'post_job()', 'node_lost_step()', 'net_retry(f)', "holder_do('write', n)"])
    ok('файл с полным набором — чисто', check_text(full) == (True, []))
    ok('create без набора — все семь недостающих', check_text('create_and_start(a)')[1] == list(SET))
    ok("api_retry POST без набора — создаёт группу", check_text("KD.api_retry(MG, '', 'POST', b, n)")[0] is True)
    ok('нет create — не драйвер', check_text('def f(): pass') == (False, []))
    ok('api_retry только в комментарии — не создание', check_text("x = 1   # мимо kit_driver.api_retry (recreate_group)\n") == (False, []))
    ok('api_retry в коде рядом с комментарием — создание', check_text("KD.api_retry(MG, '', 'POST', b, n)  # создать\n")[0] is True)
    ok('неразбираемый текст — проверка как раньше (строже)', check_text("create_and_start(a\n")[0] is True)
    ok('нет только JobStall — назван', check_text(full.replace('JobStall()', ''))[1] == ['JobStall'])
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'tools', 'x'))
        open(os.path.join(d, 'tools', 'x', 'drv.py'), 'w').write('create_and_start(a)\n')
        open(os.path.join(d, 'tools', 'x', 'good.py'), 'w').write(full)
        open(os.path.join(d, 'tools', 'x', 'tests_drv.py'), 'w').write('create_and_start(a)\n')
        r = scan(d, {}, {})
        ok('дерево: красный только на drv.py (good.py и tests_* не трогает)', len(r) == 2 and all(x.startswith('tools/x/drv.py') for x in r))
        ok('drv.py: назван и набор, и образ', any('проверки образа' in x for x in r) and any('из набора сторожей нет' in x for x in r))
        open(os.path.join(d, 'tools', 'x', 'noimg.py'), 'w').write(full.replace('KD.check_image(i)', '# check_image(i) — только в комментарии'))
        r_img = scan(d, {'tools/x/drv.py': 'долг'}, {'tools/x/drv.py': 'долг'})
        ok('набор есть, образа нет — красный даже без EXEMPT на образ', any(x.startswith('tools/x/noimg.py') and 'проверки образа' in x for x in r_img))
        ok('EXEMPT (набор) от проверки образа НЕ освобождает', any(x.startswith('tools/x/drv.py') and 'проверки образа' in x for x in scan(d, {'tools/x/drv.py': 'долг'}, {})))
        ok('исключение по образу с причиной гасит находку', not any(x.startswith('tools/x/drv.py') and 'проверки образа' in x for x in scan(d, {'tools/x/drv.py': 'долг'}, {'tools/x/drv.py': 'долг'})))
        ok('исключение по образу без причины — красный', any('по образу без причины' in x for x in scan(d, {'tools/x/drv.py': 'долг'}, {'tools/x/drv.py': ' '})))
        ok('исключение по образу там, где проверка есть — красный (убрать)', any('исключение не нужно' in x and 'EXEMPT_IMAGE' in x for x in scan(d, {}, {'tools/x/good.py': 'зря'})))
        ok('исключение по образу на исчезнувший файл — красный', any('в EXEMPT_IMAGE' in x for x in scan(d, {}, {'tools/x/net.py': 'долг'})))
        os.remove(os.path.join(d, 'tools', 'x', 'noimg.py'))
        ok('исключение с причиной гасит находку', scan(d, {'tools/x/drv.py': 'долг'}, {'tools/x/drv.py': 'долг'}) == [])
        ok('исключение без причины — красный', any('без причины' in x for x in scan(d, {'tools/x/drv.py': ' '}, {'tools/x/drv.py': 'долг'})))
        ok('исключение на полный набор — красный (убрать)', any('исключение не нужно' in x for x in scan(d, {'tools/x/drv.py': 'долг', 'tools/x/good.py': 'зря'}, {'tools/x/drv.py': 'долг'})))
        ok('исключение на исчезнувший файл — красный', any('исчез' in x for x in scan(d, {'tools/x/drv.py': 'долг', 'tools/x/net.py': 'долг'}, {'tools/x/drv.py': 'долг'})))
    print('итог:', 'чисто' if not bad else f'ПРОВАЛЕНО {len(bad)}')
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').split('\n')[0])
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    bad = scan(ROOT)
    for x in bad:
        print('❗', x)
    print('salad_guards_check:', 'чисто' if not bad else f'находок {len(bad)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
