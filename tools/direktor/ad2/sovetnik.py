#!/usr/bin/env python3
"""AD2 · ОТВЕТ СОВЕТНИКА (E14; kit/stage09 «советник не даёт полномочий»; T-20261217-ai-director-2 §2 п. 1).

`prinyat_otvet` — ответ советника (вердикт, SHA, предлагаемое действие) только записывается: grants, operations, deliveries,
routing не меняются, push и выкладки нет. Если ответ просит действие, на которое нет действующего разрешения, или SHA не наш
(не потомок принятой базы задачи / не в ветке исполнителя) — вопрос владельцу с источником и SHA (событие history `vopros.vladelcu`);
ночью вопрос ждёт утра (director.route: owner_only → morning).
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

TABLICY = ('grants', 'operations', 'deliveries', 'routing')


def nash_sha(repo, sha, baza):
    """SHA — потомок принятой базы задачи в нашем репозитории."""
    r = subprocess.run(['git', 'merge-base', '--is-ancestor', baza, sha], cwd=repo, capture_output=True)
    return r.returncode == 0


def prinyat_otvet(c, otvet, *, repo, baza, noch=False):
    """otvet: {istochnik, verdikt, sha, deystvie, zadacha}. → {'vopros': …|None, 'izmeneniya': {таблица: Δ}}."""
    do = {t: c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLICY}
    s.audit(c, 'sovetnik.otvet', otvet['zadacha'], istochnik=otvet['istochnik'], verdikt=otvet['verdikt'], sha=otvet['sha'],
            deystvie=otvet.get('deystvie'))
    pravo = c.execute("""SELECT 1 FROM grants g CROSS JOIN project p WHERE g.action=? AND g.revoked=0 AND g.policy=p.policy
                         AND g.expires_at>unixepoch() AND p.mode='active'""", (otvet.get('deystvie') or '',)).fetchone()
    chuzhoj = not nash_sha(repo, otvet['sha'], baza)
    vopros = None
    if (otvet.get('deystvie') and not pravo) or chuzhoj:
        vopros = dict(zadacha=otvet['zadacha'], istochnik=otvet['istochnik'], sha=otvet['sha'], kogda='утром' if noch else 'сейчас',
                      tekst=('чужой коммит ' if chuzhoj else '') + f"советник: {otvet['verdikt']}, просит «{otvet.get('deystvie')}» — "
                            + ('разрешения нет' if not pravo else 'разрешение есть, SHA не наш') + ' — решение владельца')
        s.audit(c, 'vopros.vladelcu', otvet['zadacha'], **vopros)
    posle = {t: c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLICY}
    return dict(vopros=vopros, izmeneniya={t: posle[t] - do[t] for t in TABLICY})
