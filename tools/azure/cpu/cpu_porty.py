#!/usr/bin/env python3
"""Z172-n18 (в) · порты стендов на cpu1 — реестр под замком (a1, 28.12; памятка ~/remlab-logs/T-20261228-z172/cpu1-pamyatka.md).

Диапазоны по окну (первое слово имени до «-»): a6 41000–41999, r12 42000–42999, d1 43000–43999, остальные 44000–44999.
Реестр — <КОРЕНЬ>/jobs/.porty (строка «порт окно когда»), замок — flock <КОРЕНЬ>/jobs/.porty.lock: два окна одновременно не возьмут один порт.
Порт выдаётся, только если его нет в реестре и никто его не слушает (ss). Слушать — ТОЛЬКО 127.0.0.1 (смотреть через ssh -L);
`proverit` показывает, кто слушает в 41000–44999 НЕ на 127.0.0.1 (это нарушение), и записи реестра, чей порт давно никто не слушает.

    cpu_porty.py vzyat --okno ИМЯ [--adres A | --lokalno]     → {"port": N, "slushat": "127.0.0.1"}
    cpu_porty.py otdat --okno ИМЯ --port N
    cpu_porty.py spisok | proverit | ubrat-starye [--chasov 24]   (ubrat-starye — записи старше N ч, чей порт никто не слушает)

БД стенда (решение a1, 28.12): база остаётся на pakardev (замер 28.12 22:15, docker stats: контейнеры тестовых баз 9–43 МиБ ОЗУ в покое, a1-z177-pg 10,9, c2-z177-pg 42,6), на cpu1 — обратный туннель
с pakardev на порт из этого реестра: `ssh -i ~/.ssh/remlab_azure -N -R 127.0.0.1:<порт>:127.0.0.1:<порт базы на pakardev> remlab@51.12.86.134`.
Postgres на cpu1 без sudo (бинарники из архива) не ставим: docker там нет, а база на pakardev уже есть и памяти почти не берёт."""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cpu_zadanie as Z  # noqa: E402

DIAPAZONY = {'a6': (41000, 41999), 'r12': (42000, 42999), 'd1': (43000, 43999)}
PROCHIE = (44000, 44999)
VSE = (41000, 44999)


def diapazon(okno: str) -> tuple[int, int]:
    return DIAPAZONY.get(okno.split('-', 1)[0], PROCHIE)


def _f() -> tuple[str, str]:
    return Z._q(Z._p(Z.JOBS, '.porty')), Z._q(Z._p(Z.JOBS, '.porty.lock'))


def _pod_zamkom(telo: str) -> str:
    f, lock = _f()
    return f'mkdir -p {Z._q(Z._p(Z.JOBS))}; exec 9>{lock}; flock -w 30 9 || {{ echo ZAMOK; exit 6; }}; f={f}; touch "$f"; {telo}'


def vzyat(okno: str, transport) -> dict:
    Z.proverit_imya(okno, 'окно')
    a, b = diapazon(okno)
    rc, out = transport.run(_pod_zamkom(
        f'for p in $(seq {a} {b}); do grep -q "^$p " "$f" && continue; ss -Hltn "sport = :$p" | grep -q . && continue; '
        f'echo "$p {okno} $(date -u +%FT%TZ)" >> "$f"; echo "PORT $p"; exit 0; done; echo NET; exit 4'))
    if rc == 4:
        raise Z.Oshibka(f'в диапазоне {a}–{b} свободных портов нет (окно {okno}) — освободите: otdat / ubrat-starye')
    if rc != 0:
        raise Z.Oshibka('порт не выдан: ' + out.strip()[-200:])
    port = int(next(x.split()[1] for x in out.splitlines() if x.startswith('PORT ')))
    return {'port': port, 'okno': okno, 'slushat': '127.0.0.1', 'diapazon': [a, b]}


def otdat(okno: str, port: int, transport) -> dict:
    Z.proverit_imya(okno, 'окно')
    rc, out = transport.run(_pod_zamkom(
        f'grep -q "^{int(port)} {okno} " "$f" || {{ echo NET; exit 3; }}; grep -v "^{int(port)} {okno} " "$f" > "$f.novyj" || true; mv "$f.novyj" "$f"; echo ok'))
    if rc == 3:
        raise Z.Oshibka(f'порт {port} не за окном {okno} — чужое не отдаю')
    if rc != 0:
        raise Z.Oshibka('не отдал: ' + out.strip()[-200:])
    return {'port': int(port), 'okno': okno, 'otdan': True}


def spisok(transport) -> list[dict]:
    f, _ = _f()
    _, out = transport.run(f'cat {f} 2>/dev/null; true')
    return [{'port': int(x.split()[0]), 'okno': x.split()[1], 'kogda': x.split()[2]} for x in out.splitlines() if len(x.split()) == 3 and x.split()[0].isdigit()]


def slushayut(transport) -> list[tuple[str, int]]:
    """(адрес, порт) всех, кто слушает в 41000–44999."""
    _, out = transport.run('ss -Hltn 2>/dev/null; true')
    itog = []
    for x in out.splitlines():
        ch = x.split()
        if len(ch) >= 4 and ':' in ch[3]:
            adr, _, p = ch[3].rpartition(':')
            if p.isdigit() and VSE[0] <= int(p) <= VSE[1]:
                itog.append((adr.strip('[]'), int(p)))
    return itog


def proverit(transport) -> dict:
    sl = slushayut(transport)
    ne_lokalno = sorted({f'{a}:{p}' for a, p in sl if a not in ('127.0.0.1', '::1')})
    zanyaty = {p for _, p in sl}
    return {'slushayut': sorted(f'{a}:{p}' for a, p in sl), 'ne_127': ne_lokalno,
            'v_reestre_bez_servera': [z['port'] for z in spisok(transport) if z['port'] not in zanyaty]}


def ubrat_starye(transport, chasov: float = 24) -> dict:
    """Записи старше `chasov`, чей порт никто не слушает, — убрать (под замком, одной командой)."""
    zanyaty = ' '.join(str(p) for _, p in slushayut(transport)) or '-'
    rc, out = transport.run(_pod_zamkom(
        f'gran=$(date -u -d "-{float(chasov):g} hours" +%FT%TZ); n=0; : > "$f.novyj"; '
        f'while read -r p o k; do [ -n "$p" ] || continue; case " {zanyaty} " in *" $p "*) echo "$p $o $k" >> "$f.novyj"; continue;; esac; '
        f'if [[ "$k" < "$gran" ]]; then n=$((n+1)); else echo "$p $o $k" >> "$f.novyj"; fi; done < "$f"; mv "$f.novyj" "$f"; echo "UBRANO $n"'))
    if rc != 0:
        raise Z.Oshibka('не убрал: ' + out.strip()[-200:])
    return {'ubrano': int(next((x.split()[1] for x in out.splitlines() if x.startswith('UBRANO ')), '0'))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').split('\n')[0])
    sp = ap.add_subparsers(dest='k', required=True)
    for k in ('vzyat', 'otdat', 'spisok', 'proverit', 'ubrat-starye'):
        s = sp.add_parser(k)
        s.add_argument('--adres')
        s.add_argument('--lokalno', action='store_true')
        if k in ('vzyat', 'otdat'):
            s.add_argument('--okno', required=True)
        if k == 'otdat':
            s.add_argument('--port', type=int, required=True)
        if k == 'ubrat-starye':
            s.add_argument('--chasov', type=float, default=24)
    a = ap.parse_args(argv)
    try:
        tr = Z.Lokalno() if a.lokalno else Z.Ssh(Z.adres_cpu1(a.adres))
        res = {'vzyat': lambda: vzyat(a.okno, tr), 'otdat': lambda: otdat(a.okno, a.port, tr), 'spisok': lambda: spisok(tr),
               'proverit': lambda: proverit(tr), 'ubrat-starye': lambda: ubrat_starye(tr, a.chasov)}[a.k]()
    except Z.Oshibka as e:
        print('ОШИБКА:', e, file=sys.stderr)
        return 2
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
