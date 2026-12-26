#!/usr/bin/env python3
"""Контроллер Azure, шаг 0 — ПРОБНЫЙ режим (план azure-01 §3, §5, §6 шаг 0; Z113).

Без Azure, без трат, без ключей: модуль не ходит в API управления Azure и не читает файл доступа контроллера (структурный тест).
Что делает: цены из открытого прайса → своя база; заявка «можно ли» (вид, размер, часы, задача) → решение и все причины отказа
в журнал «разрешил бы / отказал бы»; расход «на сейчас» по заявкам; status.json для бота. Ресурсы не создаёт.

Учёт заявок — своя пробная база (`~/.local/state/remlab/azure/kontroller-proba.sqlite`): второй «замок денег» в бою не ставим,
переходник к AD2 — после решения ❓243. `--imitaciya` держит разрешённую заявку открытой (место, резерв) — для проверки
параллельности и остатка без машин.

Закрыто по умолчанию: нет пульса сторожа (или он не в боевом режиме), баланса, сроков кредита, свежей цены или ответа счёта — отказ с причиной.
"""
import argparse
import json
import math
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ceny as C  # noqa: E402
import porogi as P  # noqa: E402

BAZA = os.path.expanduser('~/.local/state/remlab/azure/kontroller-proba.sqlite')
PULS = '/run/remlab-guard/heartbeat'
GPT_REZERVY = '/home/pakar/remlab-logs/T-20261222-azure/gpt-rezervy.json'   # резервы ворот GPT (пишет gpt_vorota.py); режим — рядом, файл `.rezhim`
REZHIM = 'proba'

SHEMA = '''
CREATE TABLE IF NOT EXISTS zayavki(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, vid TEXT NOT NULL, sku TEXT, spot INTEGER,
  chasy REAL, zadacha TEXT, servis TEXT, klass TEXT, vcpu INTEGER, rezerv REAL, razreshil_by INTEGER NOT NULL, prichiny TEXT NOT NULL,
  imitaciya INTEGER NOT NULL, zakryta_ts TEXT, fakt REAL);
CREATE TABLE IF NOT EXISTS vvod(ts TEXT NOT NULL, vid TEXT NOT NULL, znachenie TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS schet(ts TEXT NOT NULL, summa REAL NOT NULL, rashozhdenie INTEGER NOT NULL DEFAULT 0);
''' + C.SHEMA + ';'


def gpt_rezervy(put=None):
    """Открытые резервы ворот GPT: dict(otkryto=число, summa=долл., rezhim='schitaet'|'proverka'|'otkazy', oshibka=текст|None). Файла нет — резервов нет; испорченный — ошибка (в режиме «otkazy» это отказ).
    Режим читается тем же правилом, что в воротах: нет файла или мусор — «schitaet» (только считает)."""
    put = put or GPT_REZERVY
    try:
        rz = open(put + '.rezhim', encoding='utf-8').read().strip()
    except OSError:
        rz = 'schitaet'
    if rz not in ('schitaet', 'proverka', 'otkazy'):
        rz = 'schitaet'
    try:
        d = json.load(open(put, encoding='utf-8'))
        if not isinstance(d, dict) or any(not isinstance(v, dict) for v in d.values()):
            raise ValueError
        otk = [v for v in d.values() if v.get('status') == 'otkryt']
        return dict(otkryto=len(otk), summa=round(sum(float(v.get('summa', 0)) for v in otk), 4), rezhim=rz, oshibka=None)
    except FileNotFoundError:
        return dict(otkryto=0, summa=0.0, rezhim=rz, oshibka=None)
    except (OSError, ValueError, TypeError):
        return dict(otkryto=0, summa=0.0, rezhim=rz, oshibka='файл резервов GPT не читается')


def utc(s):
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def otkryt(put=BAZA):
    os.makedirs(os.path.dirname(os.path.abspath(put)), exist_ok=True)
    c = sqlite3.connect(put, timeout=30, isolation_level=None)
    c.executescript(SHEMA)
    return c


def posledniy_vvod(c, vid):
    r = c.execute('SELECT ts, znachenie FROM vvod WHERE vid=? ORDER BY ts DESC, rowid DESC LIMIT 1', (vid,)).fetchone()
    return (r[0], json.loads(r[1])) if r else None


def puls_storozha(put, now, porogi):
    """Пульс сторожа: файл JSON {ts, rezhim, azure_ok, porogi_sha}. Причина отказа или None.
    Живым считается только БОЕВОЙ сторож: в `proba` и `chitat` он ничего не гасит и не снимает роль, значит страховки нет (Z113, k6)."""
    try:
        with open(put, encoding='utf-8') as f:
            p = json.load(f)
        ts = utc(p['ts'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 'сторож молчит: пульса нет или он испорчен'
    if (now - ts).total_seconds() > porogi['storozh_puls_s']:
        return f'сторож молчит: пульс {int((now - ts).total_seconds())} с назад'
    if not p.get('azure_ok'):
        return 'сторож не читает Azure'
    if p.get('rezhim') != 'boevoj':                       # нет поля, мусор, proba, chitat — одинаково: гасить некому
        r = p.get('rezhim')
        return f'сторож не в боевом режиме ({r if r in ("proba", "chitat") else "режим не известен"}) — ничего не гасит'
    if p.get('porogi_sha') != P.otpechatok(porogi):
        return 'пороги сторожа и контроллера разные'
    return None


def ogranichen_storozha(put):
    """«Ограниченный контроль» из пульса сторожа (Z113 2.3, P0-2): {группа заказов → почему}. Группа, чей счёт сторож не читает ≥ 30 мин, новых дорогих операций не получает.
    Поля нет — {} (всё читается). Поле есть, но негодное (не словарь, не строки) — ограничено всё: что именно не читается, неизвестно, значит и контролировать нечем."""
    try:
        with open(put, encoding='utf-8') as f:
            p = json.load(f)
        o = p['ogranichen']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    if not isinstance(o, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in o.items()):
        return {g: 'ограничение контроля в пульсе сторожа не читается' for g in sorted({v['servis'] for v in P.VIDY.values()})}
    return o


def nachalo_mesyaca(start, now):
    k = max(0, math.floor((now - start).total_seconds() / (30 * 86400)))
    return start + timedelta(days=30 * k)


def potracheno(c, s_ts, servis=None, klass=None):
    """Расчётно с момента s_ts: закрытые — факт, открытые — весь резерв (с запасом). Только заявки-имитации (их место держится)."""
    q = 'SELECT coalesce(sum(CASE WHEN zakryta_ts IS NULL THEN rezerv ELSE fakt END), 0) FROM zayavki WHERE imitaciya=1 AND razreshil_by=1 AND ts >= ?'
    a = [s_ts.isoformat()]
    if servis:
        q += ' AND servis=?'
        a.append(servis)
    if klass:
        q += ' AND klass=?'
        a.append(klass)
    return c.execute(q, a).fetchone()[0]


def sostoyanie(c, now, porogi, puls_put):
    """Всё, что нужно решению, одним снимком (читать внутри той же транзакции, что и запись заявки)."""
    s = dict(now=now, prichiny_obshchie=[], preduprezhdeniya=[])
    pr = s['prichiny_obshchie']
    x = puls_storozha(puls_put, now, porogi)
    if x:
        pr.append(x)
    s['ogranichen'] = ogranichen_storozha(puls_put)
    sroki = posledniy_vvod(c, 'sroki')
    if not sroki:
        pr.append('нет дат кредита (старт и конец, ❓248)')
        s['mesyac_s'] = None
    else:
        start, konec = utc(sroki[1]['start']), utc(sroki[1]['konec'])
        s['mesyac_s'] = nachalo_mesyaca(start, now)
        dni = (konec - now).total_seconds() / 86400
        s['dnej_do_konca'] = round(dni, 1)
        if dni < porogi['srok_stop_dnej']:
            pr.append(f'до конца кредита {dni:.1f} дн. — новые заявки стоп')
        for d in (1, 3, 7, 14):                                   # самое близкое из «за 14/7/3/1 день»
            if dni <= d:
                s['preduprezhdeniya'].append(f'до конца кредита ≤ {d} дн.')
                break
    bal = posledniy_vvod(c, 'balans')
    if not bal:
        pr.append('нет баланса кредита (вводит владелец, /balance)')
    else:
        b_ts = utc(bal[1]['data'])
        star = (now - b_ts).total_seconds() / 86400
        s['balans'] = dict(summa=bal[1]['summa'], data=bal[1]['data'], ostatok=bal[1]['summa'] - potracheno(c, b_ts))
        if star > porogi['balans_blok_dnej']:
            pr.append(f'баланс не обновлялся {star:.1f} дн.')
    sch = c.execute('SELECT ts, rashozhdenie FROM schet ORDER BY ts DESC LIMIT 1').fetchone()
    if not sch or (now - utc(sch[0])).total_seconds() > porogi['schet_molchit_min'] * 60:
        pr.append('счёт Azure (Cost Management) молчит')
    elif sch[1]:
        pr.append('расчёт и счёт не сходятся')
    pz = posledniy_vvod(c, 'pauza')
    if pz and pz[1].get('vkl'):
        pr.append('пауза владельца')
    s['sutki'] = potracheno(c, now - timedelta(days=1))
    s['chas'] = potracheno(c, now - timedelta(hours=1))
    s['gpt_sutki'] = potracheno(c, now - timedelta(days=1), servis='gpt')
    s['gpt_rezerv'] = gpt_rezervy()
    if s['mesyac_s']:
        s['mesyac'] = potracheno(c, s['mesyac_s'])
        s['servisy'] = {k: potracheno(c, s['mesyac_s'], servis=k) for k in ('gpu', 'cpu', 'gpt', 'ci')}
        s['servisy']['gpu_a100'] = potracheno(c, s['mesyac_s'], servis='gpu', klass='a100')
        s['servisy']['gpu_a10'] = potracheno(c, s['mesyac_s'], servis='gpu', klass='a10')
        for p_ in porogi['preduprezhdeniya']:
            if s['mesyac'] >= p_:
                s['preduprezhdeniya'].append(f'месяц ≥ {p_}')
    akt = c.execute("SELECT vid, klass, vcpu FROM zayavki WHERE imitaciya=1 AND razreshil_by=1 AND zakryta_ts IS NULL").fetchall()
    s['aktivnye'] = dict(gpu=sum(1 for v, k, _ in akt if v == 'gpu_vm'), a100=sum(1 for v, k, _ in akt if k == 'a100'),
                         a10=sum(1 for v, k, _ in akt if k == 'a10'), vm=sum(1 for v, _, _ in akt if v.endswith('_vm')),
                         vcpu=sum(n or 0 for v, _, n in akt if v.endswith('_vm')), ci_ca=sum(1 for v, _, _ in akt if v == 'ci_ca'),
                         ci_vm=sum(1 for v, _, _ in akt if v == 'ci_vm'))
    return s


def reshit(z, s, porogi, c):
    """Заявка → (резерв, причины отказа, сведения). Причины копятся все, а не первая: журнал «отказал бы» показывает полную картину."""
    pr = list(s['prichiny_obshchie'])
    vid = z.get('vid')
    sv = dict(vid=vid, servis=None, klass=None, vcpu=None)
    if vid not in P.VIDY:
        return 0, pr + [f'неизвестный вид {vid!r}'], sv
    sv['servis'] = P.VIDY[vid]['servis']
    if not P.servis_vklyuchen(porogi, sv['servis']):
        pr.append(f"сервис «{sv['servis']}» выключен владельцем")
    if sv['servis'] in s.get('ogranichen', {}):
        pr.append(f"ограниченный контроль: {s['ogranichen'][sv['servis']]} — новые дорогие операции группы «{sv['servis']}» не разрешаю")
    chasy = z.get('chasy')
    if not isinstance(chasy, (int, float)) or isinstance(chasy, bool) or chasy <= 0:
        return 0, pr + ['часы не заданы'], sv
    if not z.get('zadacha'):
        pr.append('нет задачи (Z…)')
    now_iso = s['now'].isoformat()
    rezerv = 0.0
    a = s['aktivnye']
    lim = porogi['parallel']
    if vid.endswith('_vm'):
        sku = z.get('sku')
        if sku not in P.VIDY[vid]['sku']:
            return 0, pr + [f'размер {sku!r} не из списка для {vid}'], sv
        sv.update(klass=P.SKU[sku]['klass'], vcpu=P.SKU[sku]['vcpu'])
        zhizn = porogi['zhizn_ch']['ci_vm' if vid == 'ci_vm' else 'vm']
        if chasy > zhizn:
            pr.append(f'{chasy} ч больше предела {zhizn} ч')
        spot = bool(z.get('spot', True))
        cena = C.svezhaya(c, sku, spot, now_iso, porogi['ceny_maks_ch'])
        if not cena:
            return 0, pr + [f'нет свежей цены {sku}{" Spot" if spot else ""}'], sv
        if spot and sku in porogi['spot_maks'] and cena[0] > porogi['spot_maks'][sku]:
            pr.append(f'Spot {cena[0]} дороже предела {porogi["spot_maks"][sku]}')
        rezerv = cena[0] * chasy
        if a['vm'] + 1 > lim['vm']:
            pr.append(f'машин уже {a["vm"]} (предел {lim["vm"]})')
        if a['vcpu'] + sv['vcpu'] > lim['vcpu']:
            pr.append(f'ядер станет {a["vcpu"] + sv["vcpu"]} (предел {lim["vcpu"]})')
        if vid == 'gpu_vm':
            if a['gpu'] + 1 > lim['gpu']:
                pr.append(f'видеокарт уже {a["gpu"]} (предел {lim["gpu"]})')
            if sv['klass'] in ('a100', 'a10') and a[sv['klass']] + 1 > lim[sv['klass']]:
                pr.append(f'{sv["klass"].upper()} уже {a[sv["klass"]]} (предел {lim[sv["klass"]]})')
        if vid == 'ci_vm' and a['ci_vm'] + 1 > lim['ci_vm']:
            pr.append(f'машин сборки уже {a["ci_vm"]} (предел {lim["ci_vm"]})')
    elif vid == 'ci_ca':
        vcpu, gib = z.get('vcpu', 2), z.get('gib', 4)
        m = porogi['ci_ca_maks']
        if not (0 < vcpu <= m['vcpu'] and 0 < gib <= m['gib']):
            pr.append(f'контейнер {vcpu} ядер / {gib} ГиБ больше {m["vcpu"]}/{m["gib"]}')
        if chasy > porogi['zhizn_ch']['ci_ca']:
            pr.append(f'{chasy} ч больше предела {porogi["zhizn_ch"]["ci_ca"]} ч')
        pv = C.svezhaya(c, 'ca_vcpu_s', False, now_iso, porogi['ceny_maks_ch'])
        pg = C.svezhaya(c, 'ca_gib_s', False, now_iso, porogi['ceny_maks_ch'])
        if not (pv and pg):
            return 0, pr + ['нет свежей цены Container Apps'], sv
        rezerv = (vcpu * pv[0] + gib * pg[0]) * chasy * 3600
        if a['ci_ca'] + 1 > lim['ci_ca']:
            pr.append(f'контейнеров-раннеров уже {a["ci_ca"]} (предел {lim["ci_ca"]})')
    elif vid == 'gpt':
        rezerv = z.get('maks_doll')
        if not isinstance(rezerv, (int, float)) or isinstance(rezerv, bool) or rezerv <= 0:
            return 0, pr + ['для GPT нужна максимальная цена пачки (maks_doll)'], sv
        if s['gpt_sutki'] + rezerv > porogi['gpt_sutki']:
            pr.append(f'GPT за сутки станет {s["gpt_sutki"] + rezerv:.2f} (предел {porogi["gpt_sutki"]})')
        gr = s['gpt_rezerv']
        if gr['rezhim'] == 'otkazy':          # открытые резервы ворот держат деньги; пока режим «только считает» — они лишь на экране (владелец 403)
            if gr['oshibka']:
                pr.append(gr['oshibka'] + ' — закрыто по умолчанию')
            elif s['gpt_sutki'] + gr['summa'] + rezerv > porogi['gpt_sutki']:
                pr.append(f'GPT за сутки с открытыми запросами ({gr["otkryto"]} на {gr["summa"]:.2f}) станет {s["gpt_sutki"] + gr["summa"] + rezerv:.2f} (предел {porogi["gpt_sutki"]})')
    rezerv = round(rezerv, 4)
    if 'mesyac' in s:
        s_mes = (s['mesyac'] + rezerv) * (1 + porogi['zapazdyvanie_dolya'])
        if s['mesyac'] >= porogi['avariya']:
            pr.append(f'аварийный порог: месяц {s["mesyac"]:.2f} ≥ {porogi["avariya"]}')
        if s_mes > porogi['blok_novyh']:
            pr.append(f'месяц с запасом станет {s_mes:.2f} (блок {porogi["blok_novyh"]})')
        sv_k = sv['servis'] + ('_' + sv['klass'] if sv['klass'] in ('a100', 'a10') else '')
        for k in {sv['servis'], sv_k}:
            if k in s['servisy'] and s['servisy'][k] + rezerv > porogi['potolki'][k]:
                pr.append(f'потолок «{k}»: станет {s["servisy"][k] + rezerv:.2f} из {porogi["potolki"][k]}')
    if s['sutki'] + rezerv > porogi['sutki_myagko']:
        pr.append(f'за сутки станет {s["sutki"] + rezerv:.2f} (предел {porogi["sutki_myagko"]})')
    if s['chas'] + rezerv > porogi['chas']:
        pr.append(f'за час станет {s["chas"] + rezerv:.2f} (предел {porogi["chas"]})')
    if 'balans' in s and s['balans']['ostatok'] - rezerv < porogi['rezerv']:
        pr.append(f'остаток кредита станет {s["balans"]["ostatok"] - rezerv:.2f} (запас {porogi["rezerv"]})')
    return rezerv, pr, sv


def zayavka(c, z, now, porogi, puls_put=PULS, imitaciya=False):
    """Решение и запись — одной транзакцией BEGIN IMMEDIATE: две заявки на последний доллар не пройдут обе."""
    c.execute('BEGIN IMMEDIATE')
    try:
        s = sostoyanie(c, now, porogi, puls_put)
        rezerv, pr, sv = reshit(z, s, porogi, c)
        ok = not pr
        cur = c.execute('INSERT INTO zayavki(ts, vid, sku, spot, chasy, zadacha, servis, klass, vcpu, rezerv, razreshil_by, prichiny, imitaciya)'
                        ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (now.isoformat(), str(z.get('vid')), z.get('sku'), int(bool(z.get('spot', True))), z.get('chasy'), z.get('zadacha'),
                         sv['servis'], sv['klass'], sv['vcpu'], rezerv, int(ok), json.dumps(pr, ensure_ascii=False), int(bool(imitaciya))))
        c.execute('COMMIT')
    except BaseException:
        c.execute('ROLLBACK')
        raise
    return dict(id=cur.lastrowid, rezhim=REZHIM, reshenie='разрешил бы' if ok else 'отказал бы', rezerv=rezerv, prichiny=pr)


def zakryt(c, zid, fakt, now):
    n = c.execute('UPDATE zayavki SET zakryta_ts=?, fakt=? WHERE id=? AND zakryta_ts IS NULL AND imitaciya=1 AND razreshil_by=1',
                  (now.isoformat(), float(fakt), zid)).rowcount
    if not n:
        raise ValueError(f'заявка {zid}: нет открытой имитации')


def vvesti(c, vid, znachenie, now):
    """Ввод владельца (баланс, сроки, пауза). В бою пишет бот сторожа; здесь — только пробная база."""
    if vid == 'balans':
        assert isinstance(znachenie.get('summa'), (int, float)) and znachenie['summa'] >= 0
        utc(znachenie['data'])
    elif vid == 'sroki':
        assert utc(znachenie['start']) < utc(znachenie['konec'])
    elif vid == 'pauza':
        assert isinstance(znachenie.get('vkl'), bool)
    else:
        raise ValueError(vid)
    c.execute('INSERT INTO vvod VALUES (?,?,?)', (now.isoformat(), vid, json.dumps(znachenie, ensure_ascii=False)))


def status(c, now, porogi, puls_put=PULS):
    s = sostoyanie(c, now, porogi, puls_put)
    posl = c.execute('SELECT id, ts, vid, sku, razreshil_by, prichiny FROM zayavki ORDER BY id DESC LIMIT 10').fetchall()
    return dict(rezhim=REZHIM, ts=now.isoformat(), porogi_sha=P.otpechatok(porogi), novye_zayavki='стоп' if s['prichiny_obshchie'] else 'можно',
                prichiny=s['prichiny_obshchie'], preduprezhdeniya=s['preduprezhdeniya'], ogranichen=s['ogranichen'],
                potracheno=dict(mesyac=s.get('mesyac'), sutki=s['sutki'], chas=s['chas'], servisy=s.get('servisy')), gpt_rezerv=s['gpt_rezerv'],
                balans=s.get('balans'), dnej_do_konca=s.get('dnej_do_konca'), aktivnye=s['aktivnye'],
                poslednie=[dict(id=i, ts=t, vid=v, sku=k, reshenie='разрешил бы' if ok else 'отказал бы', prichiny=json.loads(p))
                           for i, t, v, k, ok, p in posl])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--baza', default=BAZA)
    ap.add_argument('--porogi')
    ap.add_argument('--puls', default=PULS)
    ap.add_argument('--sejchas', help='время (ISO) — для проб')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('ceny', help='цены из открытого прайса (или из файла --iz-fajla)')
    a.add_argument('--iz-fajla')
    a = sub.add_parser('vvod', help='проба: баланс / сроки / пауза')
    a.add_argument('vid', choices=['balans', 'sroki', 'pauza'])
    a.add_argument('json')
    a = sub.add_parser('zayavka')
    a.add_argument('--vid', required=True)
    a.add_argument('--sku')
    a.add_argument('--obychnaya', action='store_true', help='не Spot')
    a.add_argument('--chasy', type=float, required=True)
    a.add_argument('--zadacha')
    a.add_argument('--vcpu', type=float, default=2)
    a.add_argument('--gib', type=float, default=4)
    a.add_argument('--maks-doll', type=float)
    a.add_argument('--imitaciya', action='store_true')
    a = sub.add_parser('zakryt')
    a.add_argument('id', type=int)
    a.add_argument('fakt', type=float)
    sub.add_parser('status')
    x = ap.parse_args(argv)
    now = utc(x.sejchas) if x.sejchas else datetime.now(timezone.utc).replace(microsecond=0)
    try:
        porogi = P.zagruzit(x.porogi or os.environ.get('GUARD_POROGI'))
    except (OSError, ValueError, KeyError, TypeError) as e:           # нет файла порогов — заказов нет (Z113 2.1): зашитых чисел у контроллера нет
        print(json.dumps(dict(oshibka='пороги не прочитаны: ' + str(e)[:200], reshenie='отказ'), ensure_ascii=False), file=sys.stderr)
        return 2
    with closing(otkryt(x.baza)) as c:
        if x.cmd == 'ceny':
            if x.iz_fajla:
                with open(x.iz_fajla, encoding='utf-8') as f:
                    items = json.load(f)
            else:
                items = C.skachat(C.filtr(P.SKU))
            stroki = C.razobrat(items)
            C.zapisat(c, now.isoformat(), stroki)
            print(json.dumps(dict(ceny=len(stroki), ts=now.isoformat()), ensure_ascii=False))
            return 0 if stroki else 1
        if x.cmd == 'vvod':
            vvesti(c, x.vid, json.loads(x.json), now)
            return 0
        if x.cmd == 'zayavka':
            z = dict(vid=x.vid, sku=x.sku, spot=not x.obychnaya, chasy=x.chasy, zadacha=x.zadacha, vcpu=x.vcpu, gib=x.gib, maks_doll=x.maks_doll)
            r = zayavka(c, z, now, porogi, x.puls, x.imitaciya)
            print(json.dumps(r, ensure_ascii=False))
            return 0 if r['reshenie'] == 'разрешил бы' else 2
        if x.cmd == 'zakryt':
            zakryt(c, x.id, x.fakt, now)
            return 0
        st = status(c, now, porogi, x.puls)
        put = os.path.join(os.path.dirname(os.path.abspath(x.baza)), 'status.json')
        with open(put + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(put + '.tmp', put)
        print(json.dumps(st, ensure_ascii=False))
        return 0


if __name__ == '__main__':
    sys.exit(main())
