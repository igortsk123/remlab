#!/usr/bin/env python3
"""НЕЗАВИСИМЫЙ СЧЁТЧИК SALAD (Z163 С4, владелец TG 6608; разбор Astra 27.12 § 3 №4 и №6).

ЗАЧЕМ. Ночь 26→27.12: директор поднял 16 машин Salad при разрешённой одной, а деньги и машины видели только рабочие и сам директор.
Счётчик живёт ОТДЕЛЬНО от них (cron раз в 10 мин, без модели, только ЧТЕНИЕ API Salad) и каждый тик считает:
  • живые группы ВСЕХ имён проекта (не только «свои»): машин (выделяется + создаётся + работает) и сколько из них running;
  • сколько машин РАЗРЕШЕНО (файл разрешения владельца — модуль a4 С1, см. `razreshenie()`);
  • расход $/ч сейчас и $ за час / за сутки — только по running (закачка образа у Salad не тарифицируется), по журналу собственных тиков;
  • остаток счёта и «на сколько часов хватит при нынешнем темпе».
ОСТАТОК. API Salad баланс НЕ отдаёт (проверено 27.12: /billing, /credits, /balance, /usage, /invoices, /organization, /projects — 404; `wave_guard` отмечал то же).
Поэтому остаток — ОЦЕНКА: последнее подтверждённое значение (`--schet СУММА` после сверки с порталом или пополнения) минус расход счётчика с той минуты; помечается «оценка»,
с возрастом подтверждения. Подтверждения нет — «неизвестен», тревога по остатку молчит (но в строке это видно). Маркер `no_credits_available` (`mesh-no-credits.json`) новее
подтверждения — остаток 0.
❗ ВЛАДЕЛЬЦУ (ботом remlab, `alert.sh` через `sink_health.alert_detached`): (1) машин больше разрешённого (или живая группа не из разрешённых); (2) остаток < 6 ч;
(3) расход за час выше порога; (4) счётчик слеп (API не ответил 3 тика подряд). Один и тот же вид — не чаще раза в 2 ч; прошло в норму — сбрасывается.
СТРОКА В ОБХОД AD2 (С5): `stroka.txt` и `snimok.json` в каталоге счётчика (`~/scout-scenes/salad-schetchik/`); обход читает их, ничего не считает сам.
Счётчик НИЧЕГО не запускает, не гасит и не меняет на Salad. Ключ — из окружения `SALAD_API_KEY` (cron берёт его из salad.env), в вывод не попадает. Числа — `rules/salad-schetchik.json`.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
RULES = os.path.normpath(os.path.join(HERE, '..', 'rules', 'salad-schetchik.json'))
ORG = 'https://api.salad.com/api/public/organizations/prodstore'
DIR = os.path.expanduser(os.environ.get('SALAD_SCHETCHIK_DIR', '~/scout-scenes/salad-schetchik'))
RAZRESHENIE = os.path.expanduser(os.environ.get('SALAD_RAZRESHENIE', '~/remlab-logs/warm-nodes/salad-razreshenie.json'))
NO_CREDITS = os.path.expanduser(os.environ.get('SALAD_NO_CREDITS', '~/scout-scenes/mesh-no-credits.json'))
JOURNAL_MAX = 20000          # строк журнала, которые читаем (10 мин × 20000 ≈ 140 суток)


def load_rules(path: str | None = None) -> dict:
    with open(path or RULES, encoding='utf-8') as f:
        return json.load(f)


# ——— чтение Salad ———
def _get(path: str) -> dict:
    req = urllib.request.Request(ORG + path, headers={'Salad-Api-Key': os.environ['SALAD_API_KEY'], 'User-Agent': 'remlab-schetchik/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def fetch(rules: dict, get=_get) -> tuple[list[dict], dict]:
    """→ (группы всех проектов из rules, {id класса карты: {приоритет: цена}}). Любой сбой — исключение (тик станет «слепым»)."""
    items = []
    for p in rules.get('projekty') or ['dmodel']:
        items += [dict(x, _project=p) for x in (get(f'/projects/{p}/containers').get('items') or [])]
    try:
        classes = {c['id']: {str(q.get('priority')): float(q['price']) for q in c.get('prices') or []} for c in get('/gpu-classes').get('items') or []}
    except Exception:  # noqa: BLE001 — цены классов нужны только для групп вне rules/salad-groups.json; без них — запасная цена
        classes = {}
    return items, classes


def _price_rules(name: str) -> float | None:
    try:
        import salad_groups as SG
        return SG.price(name)
    except Exception:  # noqa: BLE001
        return None


def cena_mashiny(x: dict, classes: dict, rules: dict, price_rules=_price_rules) -> tuple[float, str]:
    """$/ч одной машины группы и откуда цена: правило группы (`salad-groups.json`) → верхняя из цен её классов карт по приоритету → запасная из rules (оценка сверху)."""
    p = price_rules(str(x.get('name')))
    if p:
        return float(p), 'правило группы'
    ids = ((x.get('container') or {}).get('resources') or {}).get('gpu_classes') or []
    prio = str(x.get('priority'))
    ps = [classes[i][prio] for i in ids if i in classes and prio in classes[i]]
    if ps:
        return max(ps), 'верхняя цена классов группы'
    return float(rules.get('cena_neizvestnoj_usd_h', 0.5)), 'запасная цена (оценка)'


def zhivye(items: list[dict], classes: dict, rules: dict, price_rules=_price_rules) -> list[dict]:
    """Группы, за которые платим или можем платить: машин = выделяется + создаётся + работает (как `salad_ceiling.machines_by_group`); группа в deploying/pending без машин считается 1."""
    out = []
    for x in items:
        cs = x.get('current_state') or {}
        c = cs.get('instance_status_counts') or {}
        run = int(c.get('running_count') or 0)
        mach = sum(int(c.get(k) or 0) for k in ('allocating_count', 'creating_count', 'running_count'))
        if cs.get('status') in ('running', 'deploying', 'pending'):
            mach = max(mach, 1)
        if not mach:
            continue
        cena, src = cena_mashiny(x, classes, rules, price_rules)
        out.append({'name': str(x.get('name')), 'project': x.get('_project'), 'status': cs.get('status'), 'machines': mach, 'running': run, 'cena_h': cena, 'cena_src': src})
    return out


# ——— разрешение владельца (интерфейс с модулем a4 С1) ———
def _razreshenie_ad2(vorota=None) -> dict | None:
    """Разрешение из ЕДИНОГО источника — AD2 (модуль a4 `salad_vorota.tekushchee_razreshenie()` → {machines, groups, lyubaya, ok}). Модуля нет (ветка a4 не в main) → None
    (берём заглушку-файл). Модуль есть, но связи/слов нет (ok=False) или он упал → запрет: 0 машин."""
    try:
        if vorota is None:
            import salad_vorota as V
            vorota = V.tekushchee_razreshenie
    except ImportError:
        return None
    try:
        d = vorota()
        if not d.get('ok'):
            return {'machines': 0, 'groups': None, 'istochnik': 'AD2 недоступен или слов владельца нет — запрет'}
        gr = d.get('groups')
        return {'machines': max(int(d.get('machines', 0)), 0), 'groups': None if d.get('lyubaya') or not isinstance(gr, list) else set(map(str, gr)), 'istochnik': 'AD2 (salad_vorota)'}
    except Exception:  # noqa: BLE001 — не смогли спросить AD2 = нет разрешения
        return {'machines': 0, 'groups': None, 'istochnik': 'AD2: ошибка чтения — запрет'}


def razreshenie(path: str | None = None, vorota=None) -> dict:
    """Сколько машин разрешено. Источник один — AD2 через модуль a4 `salad_vorota` (параллельного файла разрешения нет, решение директора Z163).
    ПОКА модуль не в main — ЗАГЛУШКА: файл `{"machines": N, "groups": [...]}` (SALAD_RAZRESHENIE); файла нет — разрешено 0 (запрет). Явный `path` — только файл (тесты)."""
    if path is None:
        r = _razreshenie_ad2(vorota)
        if r is not None:
            return r
    try:
        d = json.load(open(path or RAZRESHENIE, encoding='utf-8'))
        n = int(d.get('machines', 0))
        gr = d.get('groups')
        return {'machines': max(n, 0), 'groups': set(map(str, gr)) if isinstance(gr, list) else None, 'istochnik': 'заглушка-файл'}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'machines': 0, 'groups': None, 'istochnik': 'разрешения нет — запрет'}


# ——— журнал и расход ———
def read_journal(d: str = DIR) -> list[dict]:
    rows = []
    try:
        with open(os.path.join(d, 'zhurnal.jsonl'), encoding='utf-8') as f:
            lines = f.readlines()[-JOURNAL_MAX:]
    except OSError:
        return rows
    for ln in lines:
        try:
            r = json.loads(ln)
            rows.append({'at': float(r['at']), 'usd_h': float(r['usd_h']), 'ok': bool(r.get('ok', True))})
        except (ValueError, KeyError, TypeError):
            continue
    return rows


def add_row(row: dict, d: str = DIR) -> None:
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'zhurnal.jsonl'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


def spent(rows: list[dict], since: float, now: float, max_gap_s: float) -> float:
    """$ за [since, now]: ставка $/ч каждого тика держится до следующего тика, но не дольше max_gap_s (дыра в тиках — не накручиваем). Слепой тик (ok=False) расход не добавляет."""
    usd = 0.0
    rs = sorted(rows, key=lambda r: r['at'])
    for i, r in enumerate(rs):
        t0 = r['at']
        t1 = rs[i + 1]['at'] if i + 1 < len(rs) else now
        a, b = max(t0, since), min(t1, t0 + max_gap_s, now)
        if r['ok'] and b > a:
            usd += r['usd_h'] * (b - a) / 3600.0
    return usd


def schet_read(d: str = DIR) -> dict | None:
    try:
        s = json.load(open(os.path.join(d, 'schet.json'), encoding='utf-8'))
        return {'usd': float(s['usd']), 'at': float(s['at'])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def schet_write(usd: float, now: float, d: str = DIR) -> None:
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'schet.json'), 'w', encoding='utf-8') as f:
        json.dump({'usd': usd, 'at': now, 'kto': 'salad_schetchik --schet (сверка с порталом)'}, f)


def no_credits_at(path: str | None = None) -> float | None:
    try:
        return os.path.getmtime(path or NO_CREDITS)
    except OSError:
        return None


def ostatok(schet: dict | None, rows: list[dict], now: float, max_gap_s: float, nc_at: float | None = None) -> dict:
    """Остаток счёта, $: подтверждённое минус расход с той минуты. Всегда оценка. Маркер no_credits новее подтверждения → 0. Нет подтверждения → None."""
    if not schet:
        return {'usd': None, 'vozrast_h': None, 'polnyj': False}
    if nc_at and nc_at >= schet['at']:
        return {'usd': 0.0, 'vozrast_h': (now - schet['at']) / 3600.0, 'polnyj': True, 'no_credits': True}
    polnyj = bool(rows) and min(r['at'] for r in rows) <= schet['at'] + max_gap_s      # журнал покрывает всё время после подтверждения
    return {'usd': schet['usd'] - spent(rows, schet['at'], now, max_gap_s), 'vozrast_h': (now - schet['at']) / 3600.0, 'polnyj': polnyj}


# ——— снимок и решения ———
def snimok(groups: list[dict], raz: dict, rows: list[dict], schet: dict | None, now: float, rules: dict, ok: bool = True) -> dict:
    gap = float(rules.get('max_pauza_min', 30)) * 60.0
    usd_h = sum(g['running'] * g['cena_h'] for g in groups)
    machines = sum(g['machines'] for g in groups)
    ost = ostatok(schet, rows, now, gap, no_credits_at())
    chas = ost['usd'] / usd_h if ost['usd'] is not None and usd_h > 0 else None
    lishnie = []
    if raz['groups'] is not None:
        lishnie = sorted(g['name'] for g in groups if g['name'] not in raz['groups'])
    return {'at': now, 'ok': ok, 'groups': groups, 'machines': machines, 'running': sum(g['running'] for g in groups), 'razresheno': raz['machines'], 'razreshenie': raz['istochnik'],
            'lishnie_gruppy': lishnie, 'usd_h': usd_h, 'za_chas': spent(rows, now - 3600, now, gap), 'za_sutki': spent(rows, now - 86400, now, gap),
            'ostatok': ost, 'hvatit_h': chas}


def tekst(s: dict) -> str:
    def usd(v):
        return '—' if v is None else f'{v:.2f}'
    o = s['ostatok']
    if o['usd'] is None:
        ost = 'остаток неизвестен (нет подтверждения: salad_schetchik.py --schet СУММА)'
    else:
        ost = f'остаток ≈{o["usd"]:.2f} $ (оценка, подтверждено {o["vozrast_h"]:.0f} ч назад' + ('' if o['polnyj'] else ', журнал неполный') + ')'
        ost += f', хватит ≈{s["hvatit_h"]:.1f} ч' if s['hvatit_h'] is not None else ', не тратится'
    g = ', '.join(f'{x["name"]}:{x["running"]}/{x["machines"]}' for x in s['groups'][:6]) + (' …' if len(s['groups']) > 6 else '')
    return (f'Salad: разрешено машин {s["razresheno"]}, живых {s["machines"]} (running {s["running"]}) в группах {len(s["groups"])}{(" — " + g) if g else ""}; '
            f'расход сейчас {usd(s["usd_h"])} $/ч, за час {usd(s["za_chas"])}, за сутки {usd(s["za_sutki"])} $; {ost}' + ('' if s['ok'] else '; ❗ API Salad не прочитан — счёт слеп'))


def trevogi(s: dict, rules: dict, slepo_tikov: int = 0) -> dict[str, str]:
    """{вид: текст} тревог, которые сейчас в силе (до учёта «не чаще раза в 2 ч»)."""
    out: dict[str, str] = {}
    if s['machines'] > s['razresheno'] or s['lishnie_gruppy']:
        extra = f'; не из разрешённых групп: {", ".join(s["lishnie_gruppy"])}' if s['lishnie_gruppy'] else ''
        out['gruppy'] = (f'❗ Salad: машин {s["machines"]} при разрешённых {s["razresheno"]} (групп {len(s["groups"])}){extra}. Расход сейчас {s["usd_h"]:.2f} $/ч. '
                         f'Счётчик ничего не гасит — проверьте и остановите лишнее. {tekst(s)}')
    h = s['hvatit_h']
    if h is not None and h < float(rules.get('ostatok_min_h', 6)):
        out['ostatok'] = f'❗ Salad: денег хватит ≈{h:.1f} ч при расходе {s["usd_h"]:.2f} $/ч (остаток ≈{s["ostatok"]["usd"]:.2f} $, оценка). Порог {rules.get("ostatok_min_h", 6)} ч. Пополните счёт или остановите машины.'
    lim = float(rules.get('rashod_chas_max_usd', 1.5))
    if s['za_chas'] > lim:
        out['rashod'] = f'❗ Salad: за последний час потрачено {s["za_chas"]:.2f} $ при пороге {lim:.2f} $/ч. Сейчас {s["usd_h"]:.2f} $/ч, машин {s["machines"]}.'
    if slepo_tikov >= int(rules.get('slepoj_tikov', 3)):
        out['slepota'] = f'❗ Salad: счётчик не читает API {slepo_tikov} тика подряд — платим ли за машины, неизвестно. Проверьте ключ и сеть.'
    return out


def rassylka(now_tr: dict[str, str], state: dict, now: float, rules: dict, sbrasyvat: bool = True) -> list[tuple[str, str]]:
    """Что отправить сейчас: [(вид, текст)]; вид — не чаще раза в `povtor_h` часов; вид, которого в силе нет, сбрасывается (новая беда — сразу).
    Слепой тик (`sbrasyvat=False`) ничего не сбрасывает: не прочитали API — значит «в норму» не вернулось."""
    every = float(rules.get('povtor_h', 2)) * 3600.0
    sent = state.setdefault('otpravleno', {})
    if sbrasyvat:
        for k in list(sent):
            if k not in now_tr:
                del sent[k]
    out = []
    for k, t in now_tr.items():
        if now - float(sent.get(k, 0)) >= every:
            sent[k] = now
            out.append((k, t))
    return out


def state_read(d: str = DIR) -> dict:
    try:
        return json.load(open(os.path.join(d, 'sostoyanie.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def state_write(st: dict, d: str = DIR) -> None:
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, 'sostoyanie.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, 'sostoyanie.json'))


def otpravit_vladelcu(text: str) -> bool:
    import sink_health as SH
    return SH.alert_detached(text)


def tik(now: float | None = None, d: str = DIR, rules: dict | None = None, get=_get, otpravit=otpravit_vladelcu, price_rules=_price_rules, raz: dict | None = None, dry: bool = False) -> dict:
    """Один тик: прочитать Salad → строка журнала → снимок → строка для обхода → тревоги (не чаще раза в povtor_h)."""
    now = time.time() if now is None else now
    rules = rules or load_rules()
    st = state_read(d)
    raz = raz or razreshenie()
    try:
        items, classes = fetch(rules, get)
        groups, ok = zhivye(items, classes, rules, price_rules), True
        st['slepo_tikov'] = 0
    except Exception:  # noqa: BLE001 — сеть/ключ/формат: тик слепой, расход не добавляем
        groups, ok = [], False
        st['slepo_tikov'] = int(st.get('slepo_tikov', 0)) + 1
    usd_h = sum(g['running'] * g['cena_h'] for g in groups)
    if not dry:
        add_row({'at': now, 'usd_h': usd_h, 'ok': ok, 'machines': sum(g['machines'] for g in groups)}, d)
    rows = read_journal(d) if not dry else read_journal(d) + [{'at': now, 'usd_h': usd_h, 'ok': ok}]
    s = snimok(groups, raz, rows, schet_read(d), now, rules, ok)
    line = tekst(s)
    sent = []
    for kind, text in rassylka(trevogi(s, rules, st['slepo_tikov']), st, now, rules, sbrasyvat=ok):
        if dry or otpravit(text):
            sent.append(text)
        else:                                  # не ушло — повторим на следующем тике, а не молчим 2 часа
            st['otpravleno'].pop(kind, None)
    if not dry:
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, 'stroka.txt'), 'w', encoding='utf-8').write(line + '\n')
        json.dump({k: (sorted(v) if isinstance(v, set) else v) for k, v in s.items()}, open(os.path.join(d, 'snimok.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        state_write(st, d)
    return {'snimok': s, 'stroka': line, 'otpravleno': sent}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Независимый счётчик Salad (только чтение): один тик, строка для обхода, ❗ владельцу.')
    ap.add_argument('--dry', action='store_true', help='ничего не писать и не слать — только показать строку и что ушло бы')
    ap.add_argument('--schet', type=float, default=None, metavar='USD', help='записать подтверждённый остаток счёта Salad ($, по порталу/пополнению) на сейчас')
    a = ap.parse_args(argv)
    if a.schet is not None:
        schet_write(a.schet, time.time())
        print(f'остаток {a.schet:.2f} $ подтверждён на {time.strftime("%d.%m %H:%M")}')
        return 0
    r = tik(dry=a.dry)
    print(r['stroka'])
    for t in r['otpravleno']:
        print(('[dry] ' if a.dry else '') + t)
    return 0 if r['snimok']['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
