#!/usr/bin/env python3
"""Z163-n1 · ночная защита денег Salad: счётчик (a7, `salad_schetchik.py`) + ворота + Clore, один файл для бота расходов.

ЗАЧЕМ. Ночью 3D гоняет ОДНУ Salad-машину, владелец спит, главная ночью — Astra (директор, Z163-n1 28.12). Ночь 26→27.12: 16 машин вместо одной — деньги видели
только рабочие. Теперь раз в 10 минут (таймер, без модели, только ЧТЕНИЕ API Salad и Clore):
  1. тик счётчика `salad_schetchik.tik` (живые группы, $/ч, за час, за сутки, остаток-оценка; его строка для обхода и снимок — как у a7);
  2. ВОРОТА (числа — `rules/salad-nochnoj.json`): вторая живая машина (allocating + creating + running ≥ 2) ИЛИ расход за сутки > порога
     ИЛИ ТЕМП (`usd_h` × 24) > порога — тревога сразу, не дожидаясь, пока «за сутки» наберётся (если за сутки уже сработало — темп отдельно не шлём) → ❗;
     плюс «остаток < N ч» и «счётчик слеп» из счётчика a7. «Машин больше разрешённого» из счётчика НЕ шлём: разрешение здесь — одна машина по заданию директора;
  3. Clore — число заказов и баланс USD (чтение `my_orders` / `wallets`); цену заказа API не всегда отдаёт — тогда «цена не читается», не ноль;
  4. итог — `salad-clore.json` (рядом со снимком счётчика): его копирует `remlab-dannye-bota` в /var/lib/remlab-dannye, бот расходов показывает Salad/Clore в «📊 Статистике»
     и сам шлёт ❗ владельцу; строка ❗ дописывается в ХОД директору (не чаще раза в `povtor_h` часов на вид; прошло в норму — сбрасывается).
НИЧЕГО НЕ ГАСИТ, не запускает и не меняет (закреплённую машину не трогаем — только сообщаем). Ключи — из окружения (`SALAD_API_KEY`, `CLORE_API_KEY`), в вывод и файл не попадают.

  python3 salad_nochnoj.py            # один тик (таймер раз в 10 мин)
  python3 salad_nochnoj.py --dry      # ничего не писать, ничего не слать — показать, что было бы
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, '..', 'clore'))
import salad_schetchik as S  # noqa: E402 — счётчик a7 (Z163 С4): один на проект, второго не пишем

RULES = os.path.normpath(os.path.join(HERE, '..', 'rules', 'salad-nochnoj.json'))
DIR = S.DIR
FAJL = os.path.join(DIR, 'salad-clore.json')
HOD = os.path.expanduser(os.environ.get('SALAD_VOROTA_HOD', '~/remlab-logs/T-20261225-proverka/hod.txt'))
VERSIYA = 1


def load_rules(path: str | None = None) -> dict:
    with open(path or RULES, encoding='utf-8') as f:
        return json.load(f)


def vorota(s: dict, rules: dict, trev_schetchika: dict[str, str]) -> dict[str, str]:
    """{вид: текст} ворот, которые в силе СЕЙЧАС. Только решения по снимку счётчика; ничего не меняет."""
    out: dict[str, str] = {}
    mash, lim_m = int(s.get('machines') or 0), int(rules.get('max_mashin_zhivyh', 1))
    if s.get('ok') and mash > lim_m:
        nazv = ', '.join(f'{g["name"]}: {g["running"]}/{g["machines"]}' for g in (s.get('groups') or [])[:6])
        out['mashin'] = (f'❗ Salad: живых машин {mash} при допустимых {lim_m} (вторая живая машина) — {nazv}. Расход сейчас {float(s.get("usd_h") or 0):.2f} $/ч. '
                         'Закреплённую не трогаю и ничего не гашу — проверьте и остановите лишнее.')
    lim_d = float(rules.get('max_usd_sutki', 5))
    if s.get('ok') and float(s.get('za_sutki') or 0) > lim_d:
        out['sutki'] = (f'❗ Salad: за последние сутки потрачено ≈{float(s["za_sutki"]):.2f} $ при пороге {lim_d:.0f} $/сутки. '
                        f'Сейчас {float(s.get("usd_h") or 0):.2f} $/ч, машин {mash}. Ничего не гашу.')
    if 'sutki' not in out and s.get('ok') and float(s.get('usd_h') or 0) * 24 > lim_d:
        # ТЕМП (celi-napr6 п.2 «больше 5 долл. в сутки — тревога сразу»): «за последние сутки» наберёт порог лишь через часы (6 $/сутки — через ~20 ч), а деньги идут уже сейчас
        out['tempo'] = (f'❗ Salad: текущий темп {float(s.get("usd_h") or 0):.2f} $/ч = ≈{float(s.get("usd_h") or 0) * 24:.2f} $/сутки при пороге {lim_d:.0f} $/сутки '
                        f'(за последние сутки пока {float(s.get("za_sutki") or 0):.2f} $), машин {mash}. Ничего не гашу — проверьте, что так и задумано.')
    for k in ('ostatok', 'rashod', 'slepota'):         # из счётчика a7; «gruppy» (больше разрешённого) — нет: разрешение здесь = ворота выше
        if k in trev_schetchika:
            out[k] = trev_schetchika[k]
    return out


def clore_chitat(env: dict | None = None, klass=None) -> dict:
    """Clore, только чтение: {ok, zakazov, balans_usd, usd_sutki или None}. Любой сбой — ok=False (экран напишет «нет данных»), исключение наружу не идёт."""
    env = os.environ if env is None else env
    try:
        if klass is None:
            import clore_api as C
            klass = C.Clore
        key = env.get('CLORE_API_KEY')
        if not key:
            return {'ok': False, 'prichina': 'ключа Clore нет в окружении'}
        c = klass(key)
        zakazy = c.my_orders()
        usd = None
        for z in zakazy:                                       # цена заказа — поле `price` или `pr` в USD за сутки (если Clore его отдаёт числом)
            p = z.get('price', z.get('pr')) if isinstance(z, dict) else None
            if isinstance(p, (int, float)) and not isinstance(p, bool):
                usd = (usd or 0.0) + float(p)
        bal = None
        with _tihij():
            bal = c.wallets().get('USD-Blockchain')
        return {'ok': True, 'zakazov': len(zakazy), 'balans_usd': bal if isinstance(bal, (int, float)) else None,
                'usd_sutki': usd, 'cena_chitaetsya': usd is not None or not zakazy}
    except Exception as e:  # noqa: BLE001 — Clore не ответил: не роняем тик Salad
        return {'ok': False, 'prichina': 'Clore не прочитан: ' + type(e).__name__}


class _tihij:
    """Баланс — необязательная часть: его сбой не портит число заказов."""
    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        return et is not None and issubclass(et, Exception)


def itog(s: dict, clore: dict, aktivnye: dict[str, str], now: float) -> dict:
    return {'v': VERSIYA, 'at': now,
            'salad': {'ok': bool(s.get('ok')), 'machines': s.get('machines'), 'running': s.get('running'), 'usd_h': s.get('usd_h'), 'za_chas': s.get('za_chas'),
                      'za_sutki': s.get('za_sutki'), 'hvatit_h': s.get('hvatit_h'), 'ostatok': (s.get('ostatok') or {}).get('usd'),
                      'groups': [{'name': g['name'], 'machines': g['machines'], 'running': g['running'], 'cena_h': g['cena_h']} for g in (s.get('groups') or [])]},
            'clore': clore, 'vorota': aktivnye}


def zapisat(path: str, d: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def v_hod(tekst: str, now: float, path: str | None = None) -> bool:
    """Строка ❗ директору в ХОД: «[ЧЧ:ММ] c3 …» (Лондон). Не записалось — False (тогда вид повторится на следующем тике)."""
    try:
        from zoneinfo import ZoneInfo
        hhmm = datetime.fromtimestamp(now, ZoneInfo('Europe/London')).strftime('%H:%M')
    except Exception:  # noqa: BLE001
        hhmm = datetime.fromtimestamp(now, timezone.utc).strftime('%H:%M')
    try:
        with open(path or HOD, 'a', encoding='utf-8') as f:
            f.write(f'[{hhmm}] c3 {" ".join(tekst.split())}\n')
        return True
    except OSError:
        return False


def tik(now: float | None = None, d: str = DIR, rules: dict | None = None, get=S._get, clore=None, hod=v_hod, dry: bool = False, price_rules=S._price_rules) -> dict:
    now = time.time() if now is None else now
    rules = rules or load_rules()
    schet_rules = S.load_rules()
    raz = {'machines': int(rules.get('max_mashin_zhivyh', 1)), 'groups': None, 'istochnik': 'ворота c3: одна машина'}
    r = S.tik(now=now, d=d, rules=schet_rules, get=get, otpravit=lambda text: True, price_rules=price_rules, raz=raz, dry=dry)   # письма a7 владельцу гасим: ночью ❗ идут директору и в бот
    s = r['snimok']
    st_a7 = S.state_read(d)
    trev = S.trevogi(s, schet_rules, int(st_a7.get('slepo_tikov', 0)))
    aktivnye = vorota(s, rules, trev)
    clore_d = (clore or clore_chitat)()
    mojo = _state_read(d)
    novye = S.rassylka(aktivnye, mojo, now, rules, sbrasyvat=bool(s.get('ok')))
    poslano = []
    for kind, text in novye:
        if dry or hod(text, now):
            poslano.append(text)
        else:
            mojo['otpravleno'].pop(kind, None)
    res = itog(s, clore_d, aktivnye, now)
    if not dry:
        zapisat(os.path.join(d, 'salad-clore.json'), res)
        _state_write(mojo, d)
    return {'itog': res, 'stroka': r['stroka'], 'v_hod': poslano}


def _state_read(d: str) -> dict:
    try:
        return json.load(open(os.path.join(d, 'vorota-sostoyanie.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _state_write(st: dict, d: str) -> None:
    zapisat(os.path.join(d, 'vorota-sostoyanie.json'), st)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    r = tik(dry='--dry' in argv)
    print(r['stroka'])
    c = r['itog']['clore']
    print('Clore: ' + (f'заказов {c["zakazov"]}, баланс USD {c["balans_usd"]}' if c.get('ok') else c.get('prichina', 'нет данных')))
    for k, t in r['itog']['vorota'].items():
        print(('[dry] ' if '--dry' in argv else '') + t)
    return 0 if r['itog']['salad']['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
