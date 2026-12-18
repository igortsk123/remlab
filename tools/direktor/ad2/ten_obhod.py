#!/usr/bin/env python3
"""AD2 · ОДИН ТЕНЕВОЙ ОБХОД (kit/MIGRATION.md п. 5 «Тень»; T-20261217-ai-director-2; директор 18.12 06:12).

Старый путь — единственный исполнитель: здесь ничего не отправляется (ни Telegram, ни tmux), второго приёмника нет.
Шаги: срез живых файлов (srez.sh) → дозапись по смещению в теневую базу + сверка без потерь → наблюдения (ход, к5, окна, Clore)
→ предложения AD2: сводка из базы (формат svodka-zadachi), сводка комплекта (bulletin), director.plan → сверка с ТОЙ ЖЕ сводкой
директора (svodka-obhoda.md = /plan): построчно и по задачам (номер и % из сводки директора против реестра в базе). Итог — строкой
в тестовый журнал (JSONL) и файлами предложений рядом. Каждое расхождение — с причиной, если она известна коду.

    python ten_obhod.py ТЕНЕВАЯ_БАЗА ПАПКА_ТЕНИ
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import bulletin  # noqa: E402
import c_obhod  # noqa: E402
import director as D  # noqa: E402
import dozapis as dz  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

ZADACHA = re.compile(r'^\S+ (\d+)\. (.*?) — (\d{1,3}) %')                       # svodka-zadachi: «⏳ 32. суть — 5 %»
RUCHNAYA = re.compile(r'(✅|⏳|❗|🕓)\s+(\d+(?:/\d+)*)(?![\d.])([^✅⏳❗🕓]*)')  # ручная, любое место строки: «⏳ 76 суть, 85 %», «✅ 52/55/56 …»


def razobrat_svodku(svodka):
    """→ {Z: (знак, % или None)} по строкам задач в обоих форматах директора."""
    out = {}
    for line in svodka.splitlines():
        t = line.replace('\\', '').strip()
        m = ZADACHA.match(t)
        if m:
            out['Z' + m[1]] = (t.split()[0], int(m[3]))
            continue
        for m in RUCHNAYA.finditer(t):
            nomera = m[2].split('/')
            p = re.search(r'(\d{1,3}) %', m[3])
            for n in nomera:
                out['Z' + n] = (m[1], 100 if m[1] == '✅' else (int(p[1]) if p and len(nomera) == 1 else None))
    return out


def po_zadacham(svodka, reestr):
    """Задачи сводки директора (номер, знак, %) против реестра в базе → расхождения %; номера без задачи; упомянутые."""
    out, net = {}, []
    zad = razobrat_svodku(svodka)
    for z, (znak, pct) in zad.items():
        if z not in reestr:
            net.append(z)
        elif pct is not None and reestr[z] != pct:
            out[z] = [reestr[z], pct]
    return out, net, set(zad)


def obhod(db, papka):
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    sha = subprocess.run(['git', '-C', HERE, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
    r = subprocess.run([os.path.join(HERE, 'srez.sh'), str(papka)], capture_output=True, text=True)
    s.check(r.returncode == 0, 'срез не снят: ' + r.stderr[-200:])
    vhod = Path(r.stdout.strip().splitlines()[-1])
    st, res = dz.dozapis(db, vhod)
    poteri = dz.proverit(db, vhod)
    nab_res = nab.sobrat(db, datetime.now(timezone.utc))
    svodka = (vhod / 'svodka-obhoda.md').read_text(encoding='utf-8')
    m = re.search(r'Обход (\d\d):(\d\d)', svodka)
    now = datetime.now(timezone.utc)
    with s.tx(db, True) as c:
        nashe = sv.sobrat(c, now, md=True)
        zad, snap, seq = c_obhod.snimok(c, now)
        _, rows = nab.zadachi(c)
    reestr = {z: int(f[3]) for z, f, _ in rows}
    plan = D.plan(snap)
    shagi = {}
    for task, step, _ in plan:
        shagi.setdefault(step, []).append(task)
    x = c_obhod.vypusk(zad, snap, seq, now.isoformat())
    komplekt = bulletin.render(x, now)
    ego = svodka.rstrip('\n').split('\n')
    postrochno = sv.sravnit(nashe, ego)
    pct, net, v_svodke = po_zadacham(svodka, reestr)
    otkr = [z for z, p in reestr.items() if p < 100]
    tag = vhod.name
    (papka / f'svodka-teni-{tag}.md').write_text('\n'.join(nashe) + '\n', encoding='utf-8')
    (papka / f'svodka-komplekta-{tag}.md').write_text(komplekt + '\n', encoding='utf-8')
    zapis = dict(
        vremya=now.isoformat(timespec='seconds'), sha=sha, srez=tag, obhod_direktora=(m[0] if m else ego[0][:40]),
        dozapis=dict(rezultat=res, novyh_soobshchenij=st.get('events_msg', 0) if isinstance(st, dict) else None,
                     reestr_izmenen=st.get('reestr_izmenen', 0) if isinstance(st, dict) else None, poteri=poteri),
        cikl=dict(state=nab_res.get('state'), novyj=nab_res.get('novyj')),
        predlozheniya=dict(plan={k: len(v) for k, v in shagi.items()}, signaly=dict(__import__('collections').Counter(i.signal for i in snap.items)),
                           svodka_teni_strok=len(nashe), svodka_komplekta_strok=len(komplekt.splitlines())),
        sverka=dict(strok_direktora=len(ego), strok_teni=len(nashe), postrochno_rashozhdenij=len(postrochno),
                    format=('svodka-zadachi' if ego and 'открыто задач' in ego[0] else 'ручная (не svodka-zadachi)'),
                    pct_rashozhdeniya=pct, nomera_bez_zadachi=net, otkrytyh=len(otkr), otkrytyh_v_svodke=len(set(otkr) & v_svodke),
                    otkrytyh_net_v_svodke=sorted(set(otkr) - v_svodke, key=lambda z: int(z[1:]))),
        otpravleno=0,
    )
    with open(papka / 'zhurnal-teni.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(zapis, ensure_ascii=False) + '\n')
    return zapis


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('papka')
    x = a.parse_args()
    print(json.dumps(obhod(x.db, x.papka), ensure_ascii=False, indent=1))
