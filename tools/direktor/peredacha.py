#!/usr/bin/env python3
"""ПЕРЕДАЧА ДИРЕКТОРСТВА remlab одной командой (T-20261213-pravila/1; совет 13.12 § 4). Запускать на pakardev (с другой машины — `r …`).

    python3 tools/direktor/peredacha.py <машина> --tg 6130     передать
    python3 tools/direktor/peredacha.py <машина> --proba       ничего не менять: кого называет каждый читатель сейчас и после

Что делает: правит строку «Директор:» шапки `.memory_bank/plan-zadach.md` (прежний — в скобках той же строки) → переносит роль
«директор» в `~/.local/state/limity/roli.tsv` (копия `.bak-…`; прочие роли не трогает) → строка `obhod · ДИРЕКТОР → <машина>` в журнал
обходов → печатает команды, где поставить и снять `REMLAB_ROLE=директор` (по ssh сам ничего НЕ правит, только читает start-tg).
Повторный запуск на действующего директора чинит расхождение roli.tsv с шапкой. Коммит плана — за тем, кто запускал.
Коды: 0 — читатели согласны; 1 — расходятся; 2 — передавать нельзя (две строки «Директор:», нет roli.tsv, незнакомая машина).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', 'ops')]
import ci_watch  # noqa: E402
import kto as KTO  # noqa: E402
import rol_start_tg as ROL  # noqa: E402

ROLI = '~/.local/state/limity/roli.tsv'
ZHURNAL = '~/.local/state/remlab/obhod-direktora.log'
ROL_D = 'директор'
LONDON = ZoneInfo('Europe/London')
STROKA = re.compile(r'^Директор:\s*(?P<kto>\S+)(?:\s*\([^()]*\))?\s+с\s+(?P<s>\d\d\.\d\d \d\d:\d\d)'
                    r'(?:\s*—\s*(?P<tg>[^()]*?))?(?:\s*\((?P<ist>.*)\))?\s*$')


def novaya_stroka(staraya: str, mashina: str, kogda: str, tg: str = '') -> str:
    m = KTO.MASHINY[mashina]
    head = f'{KTO.METKA} {mashina} (tmux {m.okno} на {m.ip}) с {kogda}' + (f' — TG {tg}' if tg else '')
    p = STROKA.match(staraya)
    if not p:                                                   # строку писали не по образцу — не теряем ни слова
        return f'{head} (до {kogda}: {staraya[len(KTO.METKA):].strip()})'
    prezh = f'{p["kto"]} {p["s"]}–{kogda}' + (f', {p["tg"]}' if p['tg'] else '')
    return f'{head} ({prezh}' + (f'; {p["ist"]}' if p['ist'] else '') + ')'


def novyy_plan(text: str, mashina: str, kogda: str, tg: str = '') -> str:
    """Текст плана с новым директором; тот же — он уже директор."""
    if KTO.kto(text) == mashina:
        return text
    staraya = KTO.stroki(text)[0]
    rows = text.split('\n')
    rows[rows.index(staraya)] = novaya_stroka(staraya, mashina, kogda, tg)
    return '\n'.join(rows)


def _roli(text: str):
    """(номер строки, машина, роли) — разбор как у `limity_plan.chitat_roli`."""
    for i, s in enumerate(text.split('\n')):
        if s.strip() and not s.lstrip().startswith('#'):
            a = s.split('\t')
            yield i, a[0].strip(), [x.strip() for x in (a[1] if len(a) > 1 else '').split(',') if x.strip()]


def direktory_roli(text: str) -> list[str]:
    return [m for _, m, r in _roli(text) if ROL_D in r]


def novye_roli(text: str, mashina: str, kogda: str) -> str:
    """roli.tsv, где «директор» ровно у `mashina`; тот же текст — менять нечего."""
    if direktory_roli(text) == [mashina]:
        return text
    bylo = ', '.join(direktory_roli(text)) or 'никто'
    rows = text.rstrip('\n').split('\n') if text.strip() else []
    est = False
    for i, m, r in list(_roli('\n'.join(rows))):
        novye = [x for x in r if x != ROL_D]
        if m == mashina:
            novye, est = [ROL_D] + novye, True
        if novye != r:
            rows[i] = f'{m}\t{",".join(novye or ["рабочие"])}'
    if not est:
        rows.append(f'{mashina}\t{ROL_D}')
    pervaya = next((i for i, s in enumerate(rows) if s.strip() and not s.startswith('#')), len(rows))
    rows.insert(pervaya, f'# {kogda} — директор: {bylo} → {mashina} (peredacha.py, из строки «Директор:» плана).')
    return '\n'.join(rows) + '\n'


def _rules_lint(plan_text: str) -> str:
    """Кого называет проверка правил (`tools/rules-lint.mjs` planDirector) — на копии плана во временной папке."""
    js = os.path.join(KTO.KOREN, 'tools', 'rules-lint.mjs')
    with tempfile.TemporaryDirectory(prefix='peredacha-') as d:
        os.mkdir(os.path.join(d, '.memory_bank'))
        with open(os.path.join(d, '.memory_bank', 'plan-zadach.md'), 'w', encoding='utf-8') as f:
            f.write(plan_text)
        # пути — через окружение: с путём в argv[1] rules-lint.mjs счёл бы, что его запустили, и пошёл бы линтовать
        prog = 'import(process.env.PEREDACHA_JS).then(m => console.log(m.planDirector(process.env.PEREDACHA_KOREN) || ""))'
        try:
            r = subprocess.run(['node', '-e', prog], capture_output=True, text=True, timeout=60, env=dict(os.environ, PEREDACHA_JS=js, PEREDACHA_KOREN=d))
        except (OSError, subprocess.SubprocessError):
            return 'не проверено (нет node)'
    return r.stdout.strip() if r.returncode == 0 else 'не проверено (node упал)'


def chitateli(plan_text: str, roli_text: str) -> list[tuple[str, str]]:
    """[(читатель, кого называет)] — настоящими функциями читателей на этих текстах."""
    try:
        po_planu = KTO.kto(plan_text)
    except KTO.NeOpredelen as e:
        po_planu = f'❗ {e}'
    with contextlib.redirect_stdout(io.StringIO()):
        ci = ci_watch.director(plan_text)
    ok = po_planu in KTO.MASHINY
    return [('kto.py (строка «Директор:» плана)', po_planu),
            ('пульс обхода (kto.py)', po_planu),
            ('тревоги CI (ci_watch.py)', ci or '❗ не определён'),
            ('счёт лимитов (roli.tsv, limity_plan.py)', ', '.join(direktory_roli(roli_text)) or '❗ никто'),
            ('проверка правил (rules-lint.mjs)', _rules_lint(plan_text) if ok else '❗ не определён')]


def _imena(otvety: list) -> set:
    return {s for _, s in otvety if not s.startswith('не проверено')}


def chitat_start_tg(mashina: str) -> bool | None:
    """Стоит ли роль в start-tg машины (только чтение); None — не прочитали."""
    host = KTO.MASHINY[mashina].ssh
    cmd = ['cat', os.path.expanduser(ROL.FAIL)]
    if host and mashina != os.uname().nodename:
        cmd = ['ssh', '-n', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host, f'cat {ROL.FAIL}']
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return ROL.stoit(r.stdout, mashina) if r.returncode == 0 else None


def komanda(mashina: str, deystvie: str) -> str:
    host = KTO.MASHINY[mashina].ssh
    if not host:
        return f'python3 tools/direktor/rol_start_tg.py {deystvie}'
    return f"ssh {host} 'python3 - {deystvie}' < tools/direktor/rol_start_tg.py"


def rol_otchet(mashina: str, byl: str, roli_na: dict) -> list[str]:
    """Строки про REMLAB_ROLE: где стоит и какие команды выполнить на pakardev."""
    vid = {True: 'стоит', False: 'нет', None: 'не прочитано'}
    out = ['REMLAB_ROLE=директор в start-tg сейчас: ' + ' · '.join(f'{m} — {vid[v]}' for m, v in roli_na.items())]
    kom = []
    if roli_na.get(mashina) is not True:
        kom.append(f'  поставить на {mashina}:  {komanda(mashina, "postavit")}')
    for m, v in roli_na.items():
        if m != mashina and (v is True or (v is None and m == byl)):
            kom.append(f'  снять на {m}:  {komanda(m, "snyat")}')
    if kom:
        out += ['Выполнить на pakardev (сам не правлю), потом перезапустить вкладки tg-remlab этих машин:'] + kom
    return out


def _pisat(path: str, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix='.peredacha-', dir=os.path.dirname(path) or '.')
    with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)


def _chitat(path: str) -> str:
    with open(path, encoding='utf-8', newline='') as f:
        return f.read()


def main(argv=None, now: datetime | None = None, start_tg=chitat_start_tg, out=print) -> int:
    ap = argparse.ArgumentParser(description='передача директорства remlab')
    ap.add_argument('mashina', choices=tuple(KTO.MASHINY))
    ap.add_argument('--proba', action='store_true', help='ничего не менять')
    ap.add_argument('--tg', default='', help='номер сообщения владельца — в строку плана')
    ap.add_argument('--plan', default=KTO.PLAN)
    ap.add_argument('--roli', default=ROLI)
    ap.add_argument('--zhurnal', default=ZHURNAL)
    ap.add_argument('--bez-ssh', action='store_true', help='не читать start-tg машин')
    a = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    kogda = now.astimezone(LONDON).strftime('%d.%m %H:%M')
    roli_path, zh_path = os.path.expanduser(a.roli), os.path.expanduser(a.zhurnal)
    try:
        plan, roli = _chitat(a.plan), _chitat(roli_path)
        byl = KTO.kto(plan)
    except (OSError, KTO.NeOpredelen) as e:
        out(f'❗ передавать нельзя: {e}' + (' — roli.tsv лежит на pakardev, запускай там (r …)' if isinstance(e, OSError) else ''))
        return 2
    plan2, roli2 = novyy_plan(plan, a.mashina, kogda, a.tg), novye_roli(roli, a.mashina, kogda)
    seychas, posle = chitateli(plan, roli), chitateli(plan2, roli2)

    if a.proba:
        out(f'ПРОБА — ничего не меняю. Кого называет каждый читатель (сейчас → после передачи на {a.mashina}):')
        for (kt, s), (_, p) in zip(seychas, posle):
            out(f'  {kt}: {s} → {p}')
        okno = KTO.MASHINY[byl]
        out(f'  окно директора сейчас: {okno.okno} ({okno.ssh or "сама pakardev"})')
    else:
        if roli2 != roli:
            shutil.copy2(roli_path, f'{roli_path}.bak-{now.astimezone(LONDON):%m%d-%H%M%S}')
        if plan2 != plan:
            _pisat(a.plan, plan2)
        if roli2 != roli:
            _pisat(roli_path, roli2)
        if (plan2, roli2) != (plan, roli):
            os.makedirs(os.path.dirname(zh_path) or '.', exist_ok=True)
            with open(zh_path, 'a', encoding='utf-8') as f:
                f.write(f'{now.astimezone(timezone.utc):%Y-%m-%dT%H:%MZ} obhod · ДИРЕКТОР → {a.mashina}\n')
            out(f'Директор: {byl} → {a.mashina}.' if plan2 != plan else f'{a.mashina} уже директор по плану — выровнял roli.tsv.')
        else:
            out(f'{a.mashina} уже директор, менять нечего.')
        seychas = chitateli(_chitat(a.plan), _chitat(roli_path))
        for kt, s in seychas:
            out(f'  {kt}: {s}')

    imena = _imena(seychas)
    soglasny = len(imena) == 1 and (a.proba or imena == {a.mashina})
    out(f'✅ сейчас все читатели называют {next(iter(imena))}' if soglasny else '❗ читатели расходятся — смотри строки выше')
    if a.proba:
        budet = _imena(posle) == {a.mashina}
        out(f'✅ после передачи все назовут {a.mashina}' if budet else f'❗ после передачи НЕ все назовут {a.mashina} — смотри строки выше')
        soglasny = soglasny and budet
    if not a.bez_ssh:
        for s in rol_otchet(a.mashina, byl, {m: start_tg(m) for m in KTO.MASHINY}):
            out(s)
    if not a.proba and plan2 != plan:
        out(f'Дальше: закоммитить {os.path.relpath(a.plan, KTO.KOREN)}; советник и прочие роли в roli.tsv не менялись; '
            f'владелец пишет боту Telegram машины {a.mashina}.')
    return 0 if soglasny else 1


if __name__ == '__main__':
    sys.exit(main())
