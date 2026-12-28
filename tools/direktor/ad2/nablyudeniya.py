#!/usr/bin/env python3
"""AD2 · D: НАБЛЮДЕНИЯ ОБХОДА В ТЕНЕВУЮ БАЗУ (T-20261217-ai-director-2 D; директор 17.12 22:35: «шапку к5/рабочих и «стоит N ч» —
дать источник в базе»).

Собирает то же, что `svodka-zadachi` берёт мимо реестра, и пишет фактами в базу одной транзакцией:
  • ход задачи — последняя строка и время `hod.txt` папки из столбца «где» (как `papka()` сводки) → observations `hod_last`;
  • к5 — `status.txt` (или последняя строка `hod.txt`) папки к5 → observations `k5_status` у задачи этой папки;
  • рабочие — окна «рабочий …» tmux-сессии «рабочие» на каждой машине kto.MASHINY (pakardev, common, algor, router; 20.12)
    → таблица `workers` (пропавшее окно — offline);
  • цикл — строка `cycles` профиля этапа 10 с четырьмя источниками (inbox, plan, workers, operations); источник, который не прочитан,
    пишется «missing: причина», цикл тогда degraded (как `dispatcher.observe`).
В тени `dispatcher.observe` не годится: он требует полномочий активного режима (`store.auth`). Здесь та же запись, но только при
mode=shadow. Сеть: `ssh <машина> tmux list-windows`, GET my_orders Clore и (с 22.12, слово директора) ОДИН GET списка групп Salad — всё чтение.
Salad не прочитался (нет ключа, нет сети, не тот ответ) → «missing: Salad не прочитался: причина», цикл degraded; прочитался → «Salad машин N в группах G [имена]».

    python nablyudeniya.py БАЗА [--seychas 2026-12-17T21:44:00+00:00]
"""
import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE, os.path.dirname(HERE)]
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
import kto  # noqa: E402  — список машин (tools/direktor/kto.py)
import okna_imena  # noqa: E402  — правило окна рабочего (Z166 п. 1)
import sqlite_vybor  # noqa: E402,F401  — до store
import dispatcher as d  # noqa: E402
import store as s  # noqa: E402

K5_PAPKA = '~/remlab-logs/T-20261216-k5-100'          # запасной (как K5_STATUS в svodka-zadachi); основной — k5_papka() по реестру


def k5_papka(rows):
    """Папка к5 — из реестра: первая открытая задача со словом «к5» в сути и папкой в «где» (18.12: зашитая папка дала вчерашний
    статус в /plan, директор 13:38 «поправь источник»). Нет такой — запасная K5_PAPKA. rows — [(Z, поля реестра, rev)]."""
    for z, f, _ in rows:
        if int(f[3]) < 100 and re.search(r'(?<![\w])к5(?![\w])', f[2], re.I) and papka(f[6]):
            return papka(f[6])
    return K5_PAPKA
# Машины рабочих — все машины kto.MASHINY (те же, что limity-mashin: pakardev, common, algor, router), не свой список (20.12: сводка
# писала «👷 Рабочих 1: algor 1», а рабочие были и на router, и на common). ssh нет — машина своя (pakardev), окна читаются на месте.
MASHINY = tuple((imya, ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', m.ssh] if m.ssh else [])
                for imya, m in sorted(kto.MASHINY.items()))           # по имени: строка сводки «algor · common · pakardev · router»
# Z110 д1 (22.12: «Работников: 5 · common 4 · router 1» при фактических common 2 и router 3): считались окна, чьё ИМЯ начинается с «рабочий», — окна r3/r4 на router не видны,
# а на common считались окна давно очищенных сессий. Теперь — по факту окон сессии «рабочие»: любое окно, кроме советника (sovetnik/совет), и не «пустое» (внизу окна Claude Code
# «контекст 0%» без «esc to interrupt» = сессия очищена, задачи нет). Нет строки «контекст» (другой статусбар) — окно считается. Имя не «рабочий …» → «рабочий <имя>» (ключ в таблице workers).
# Z127 (25.12, ошибка в сводке «Работников: 8 · router — 8», а рабочие все на pakardev): смотрим ОБЕ сессии — «рабочие» (кириллица, common/router) и «rabochie» (pakardev с 25.12) —
# и считаем только окна с ЖИВЫМ claude (сам процесс окна или его дочерний — «claude» по имени процесса): на router осталась старая сессия «рабочие» с 8 окнами без claude.
# Z166 п. 1 (Astra 27.12, ошибка №1): рабочие algor — окна remlab-a1…a4/remlab-d1 общей сессии «work», common — remlab-cN: сессия «work» в список не входила,
# сводка 09:09 писала «pakardev — 13» без algor. Теперь — все окна всех сессий (`list-windows -a`) по правилу okna_imena.okno_rabochego: сессия рабочих — любое окно,
# кроме советника; другая сессия — только окно remlab-<буква><номер>. Сессии и шаблон берутся из okna_imena (один источник), не пишутся здесь заново.
# Z165-n2: пятое поле — папка панели; окно с папкой НЕ remlab (чужой проект: «engine рабочий» common) — мимо; папки нет (пусто) — как раньше. Правило — okna_imena.KORNI_REMLAB.
_PAPKI_SH = '|'.join([f'{k}|{k}/*' for k in okna_imena.KORNI_REMLAB] + [okna_imena.PREFIKS_KOPIJ + '*'])
OKNA = ("tmux list-windows -a -F '#{session_name}|#{window_index}|#{window_name}|#{pane_pid}|#{pane_current_path}' 2>/dev/null | while IFS='|' read -r S i n pp pc; do "
        "case \"$pc\" in '') ;; " + _PAPKI_SH + ") ;; *) continue;; esac; "
        "case \"$n\" in " + '|'.join(f'*{x}*' for x in okna_imena.SOVETNIK) + ") continue;; esac; "
        "case \"$S\" in " + '|'.join(okna_imena.SESSII) + ") ;; *) printf '%s\\n' \"$n\" | grep -qxE '" + okna_imena.REMLAB.replace('\\d', '[0-9]') + "' || continue;; esac; "
        "{ ps -o comm= -p \"$pp\"; ps -o comm= --ppid \"$pp\"; } 2>/dev/null | grep -qx claude || continue; "      # claude — сам процесс окна (exec: common, algor) или дочерний shell-у (pakardev)
        "p=$(tmux capture-pane -p -t \"$S:$i\" 2>/dev/null | tail -12); "
        "if printf '%s\\n' \"$p\" | grep -q 'esc to interrupt'; then :; "
        "elif printf '%s\\n' \"$p\" | grep -q 'контекст 0%'; then continue; fi; "
        "case \"$n\" in рабочий*) echo \"$n\";; *) echo \"рабочий $n\";; esac; done | awk '!s[$0]++'")


def papka(gde):
    """Как в svodka-zadachi: ~/remlab-logs/<T-ID>/brif.md → ~/remlab-logs/<T-ID>; иначе ''."""
    g = gde.strip().split()[0] if gde.strip() else ''
    if not g.startswith('~/remlab-logs/'):
        return ''
    return os.path.dirname(g) if g.endswith(('.md', '.txt')) else g.rstrip('/')


def hod_istochnik(gde, *, koren=None, host=None, run=subprocess.run):
    """Источник хода задачи (E06): «где» → папка (~/remlab-logs/<T-ID>/… или относительный T-ID → ~/remlab-logs/<T-ID>).
    → {status: najden | net_fayla | uzel_nedostupen | net_puti, put, mtime, stroka}: файл пропал и узел недоступен — раздельно."""
    p = papka(gde)
    if not p:
        m = re.match(r'^\s*(T-\d{8}-[\w.-]+)', gde)
        if not m:
            return dict(status='net_puti', put=None)
        p = '~/remlab-logs/' + m[1].split('/')[0]
    rel = p + '/hod.txt'
    if host:
        try:
            r = run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', host, f'f={rel}; [ -f $f ] && stat -c %Y $f && tail -1 $f || echo NETFAYLA'],
                    capture_output=True, text=True, timeout=30)
        except Exception:  # noqa: BLE001
            return dict(status='uzel_nedostupen', put=rel)
        if r.returncode == 255:
            return dict(status='uzel_nedostupen', put=rel)
        out = r.stdout.splitlines()
        if not out or out[0] == 'NETFAYLA':
            return dict(status='net_fayla', put=rel)
        return dict(status='najden', put=rel, mtime=int(out[0]), stroka=(out[1] if len(out) > 1 else ''))
    f = os.path.join(koren or os.path.expanduser('~'), rel[2:])
    if not os.path.isfile(f):
        return dict(status='net_fayla', put=rel)
    return dict(status='najden', put=rel, mtime=int(os.stat(f).st_mtime), stroka=posl_stroka(f))


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec='seconds')


def posl_stroka(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        lines = [x.rstrip('\n') for x in f if x.strip()]
    return lines[-1] if lines else ''


def okna_rabochih(run=subprocess.run):
    """{машина: [окна «рабочий …»] или None — машина не ответила}. Все машины kto.MASHINY, опрос параллельно (4 × ssh ≤ 40 с — не подряд)."""
    if os.environ.get('AD2_BEZ_SETI') == '1':                       # тесты и CI: без ssh
        return {imya: None for imya, _ in MASHINY}

    def odna(pre):
        argv = pre + [OKNA] if pre else ['sh', '-c', OKNA]
        try:
            r = run(argv, capture_output=True, text=True, timeout=40)
            if r.returncode not in (0, 1):
                raise RuntimeError(r.stderr)
            return [w for w in r.stdout.split('\n') if w.startswith('рабочий')]
        except Exception:  # noqa: BLE001 — недоступная машина = «?», как в сводке
            return None
    with ThreadPoolExecutor(len(MASHINY)) as ex:
        return dict(zip([imya for imya, _ in MASHINY], ex.map(odna, [pre for _, pre in MASHINY])))


def posl_batch(c, source):
    """Последний срез (импорт или дозапись), в котором есть строки этого файла (D03, D04, D04p…); нет — None."""
    r = c.execute("""SELECT i.digest FROM imports i WHERE EXISTS(SELECT 1 FROM legacy l WHERE l.batch=i.digest AND l.source=?)
                     ORDER BY i.rowid DESC LIMIT 1""", (source,)).fetchone()
    return r[0] if r else None


def svoj(obs_id, batch, pervyj):
    """Наблюдение из этого среза: у импорта id «D03/12», у дозаписи «D03/12@<batch[:12]>»."""
    return obs_id.endswith('@' + batch[:12]) if batch != pervyj else '@' not in obs_id


def pervyj_batch(c):
    return c.execute('SELECT digest FROM imports ORDER BY rowid LIMIT 1').fetchone()[0]


def zadachi(c):
    batch = posl_batch(c, 'D03')
    rows = c.execute("SELECT l.ref,l.raw,t.rev FROM legacy l JOIN tasks t ON t.id=l.ref WHERE l.batch=? AND l.source='D03' ORDER BY l.line",
                     (batch,)).fetchall()
    return batch, [(ref, raw.split('\t'), rev) for ref, raw, rev in rows]


def oshibki_reestra(c):
    """Ошибочные строки реестра в последней принятой версии (Z110 п. 3): [dict(i, z, prichina, perenos)] — пока строку не исправят, висит у директора каждый обход.
    perenos — у задачи осталась прежняя исправная версия (она в базе и в сводке с прежними данными)."""
    import reestr as rst
    batch = posl_batch(c, 'D03')
    if not batch:
        return []
    stroki = {i: line for i, line in c.execute("SELECT line,raw FROM legacy WHERE batch=? AND source='D03' AND ref=? ORDER BY line", (batch, rst.OSHIBKA))}
    est = {r for (r,) in c.execute("SELECT ref FROM legacy WHERE batch=? AND source='D03' AND ref GLOB 'Z[0-9]*'", (batch,))}
    out = []
    for i, line in stroki.items():
        x = rst.razobrat(line)[0]
        out.append(dict(i=i, z=x.get('z'), prichina=x.get('prichina', 'задача уже есть выше в реестре'), perenos=bool(x.get('z') and x['z'] in est)))
    return out


def clore_zakazy():
    """Заказы Clore — только чтение (GET my_orders, tools/scout/clore/clore_api; ключ читает сам clore_api, не печатается;
    директор 17.12 23:06). → (число, [id]) или None — не прочитано."""
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return None
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'scout', 'clore'))
        import clore_api
        z = clore_api.Clore(clore_api.chitat_klyuch()).my_orders()
        return len(z), sorted(str(o.get('id')) for o in z)
    except Exception:  # noqa: BLE001 — сеть/ключ: факт «не прочитано», а не ноль
        return None


SALAD_ENV = '~/scout-scenes/salad.env'                # откуда брать ключ, если его нет в окружении (как clore_api.chitat_klyuch)
SALAD_SROK_ENV = 'AD2_SALAD_TIMEOUT_S'               # настройка срока ответа Salad, с; нет — срок самого salad_live (FETCH_TIMEOUT_S, 30 с). Z76 этап 0, 22.12: было зашитое 20 с


def salad_srok(salad_live, env=None) -> int:
    """Срок ответа Salad, с: целое > 0 из AD2_SALAD_TIMEOUT_S, иначе salad_live.FETCH_TIMEOUT_S (один источник с драйверами)."""
    v = ((os.environ if env is None else env).get(SALAD_SROK_ENV) or '').strip()
    return int(v) if v.isdigit() and int(v) > 0 else int(salad_live.FETCH_TIMEOUT_S)


def salad_klyuch(env=None, path=SALAD_ENV):
    """Ключ Salad: `SALAD_API_KEY` из окружения, иначе строка `SALAD_API_KEY=…` файла. Никуда не печатается и в базу не пишется. Нет — ''."""
    env = os.environ if env is None else env
    k = (env.get('SALAD_API_KEY') or '').strip()
    if k:
        return k
    p = os.path.expanduser(path)
    if os.path.exists(p):
        for line in open(p, encoding='utf-8'):
            line = line.strip()
            if line.startswith('export '):
                line = line[7:].strip()
            if line.startswith('SALAD_API_KEY='):
                return line.split('=', 1)[1].strip().strip('"\'')
    return ''


def salad_gruppy(fetch=None, klyuch=None):
    """Живые машины и группы Salad — ОДИН GET списка (tools/ops/salad_live.fetch_groups, тот же счёт `live_groups`, что у ворот предела), только чтение, $0.
    Директор 22.12: «один GET salad_live за обход, ключ не печатать, при ошибке — честная строка».
    → dict(mashin, grupp, gruppy=[имена]) либо dict(prichina='…') — причина КОРОТКОЙ фразой: текст исключения не берём (в запросе ключ).
    None — не читать (AD2_BEZ_SETI=1: тесты и CI). fetch/klyuch — подмена (проверки)."""
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return None
    key = klyuch if klyuch is not None else salad_klyuch()
    if not key:
        return dict(prichina='нет ключа SALAD_API_KEY')
    import time
    import urllib.error
    srok, t0 = None, time.monotonic()
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'ops'))
        import salad_live
        srok = salad_srok(salad_live)
        listing = (fetch or (lambda k: salad_live.fetch_groups(k, srok)))(key)
        rows = salad_live.live_groups(listing)
    except Exception as e:  # noqa: BLE001 — только вид ошибки; сам текст может нести адрес запроса
        sek = round(time.monotonic() - t0, 1)                       # сколько ждали — по нему подбирать срок (Astra, круг 1 Z76)
        if isinstance(e, urllib.error.HTTPError):
            return dict(prichina=f'Salad ответил кодом {e.code}', sek=sek)
        if isinstance(e, TimeoutError) or (isinstance(e, urllib.error.URLError) and isinstance(e.reason, TimeoutError)):
            return dict(prichina=f'нет ответа за {srok} с', sek=sek)
        if isinstance(e, urllib.error.URLError):
            return dict(prichina='нет связи с Salad', sek=sek)
        if isinstance(e, (ValueError, TypeError, AttributeError, KeyError)):
            return dict(prichina='ответ Salad не разобран', sek=sek)
        if isinstance(e, ImportError):
            return dict(prichina='код чтения Salad не загрузился', sek=sek)
        return dict(prichina=f'сбой чтения ({type(e).__name__})', sek=sek)
    return dict(mashin=sum(int(r.get('live') or 0) for r in rows), grupp=len(rows), gruppy=sorted(str(r.get('name')) for r in rows),
                sek=round(time.monotonic() - t0, 1))


def salad_tekst(salad):
    """Фраза источника `operations` про Salad. False/None — не читали (тесты, без сети) → прежний текст; dict — ответ salad_gruppy().
    Форматы разбирает сводка (svodka_iz_bazy.salad_iz_istochnika): «Salad машин N в группах G [имена]» · «Salad не прочитался: причина»."""
    if not salad:
        return 'Salad не прочитан (по слову директора)'
    sek = f' (ответ {salad["sek"]} с)' if salad.get('sek') is not None else ''      # длительность GET — в источнике цикла (подбирать срок по замерам); владельцу не идёт
    if 'prichina' in salad:
        return f'Salad не прочитался: {salad["prichina"]}' + (f'; Salad ждали {salad["sek"]} с' if salad.get('sek') is not None else '')   # после «;» — владельцу не идёт
    return f'Salad машин {salad["mashin"]} в группах {salad["grupp"]} [{",".join(salad["gruppy"])}]' + sek


def sobrat(db, now, *, koren=None, okna=None, token=None, clore=None, salad=None):
    """Одна транзакция наблюдений. koren — подмена ~ (проверки); okna — готовый ответ okna_rabochih().
    В тени (shadow) — без полномочий; в active — только с действующим token (store.auth), как dispatcher.observe."""
    koren = koren or os.path.expanduser('~')
    put = lambda p: os.path.join(koren, p[2:]) if p.startswith('~/') else p   # noqa: E731
    okna = okna_rabochih() if okna is None else (okna() if callable(okna) else okna)   # до транзакции: медленный узел не держит запись (E12)
    clore = clore_zakazy() if clore is None else clore             # clore=False — не читать (тесты); кортеж — готовый ответ
    salad = salad_gruppy() if salad is None else salad             # salad=False — не читать (тесты); dict — готовый ответ salad_gruppy()
    t_now = now.isoformat(timespec='seconds')
    with s.tx(db) as c:
        mode = c.execute('SELECT mode FROM project').fetchone()[0]
        if mode == 'active':
            s.check(token is not None, 'active: нужен token сессии')
            s.auth(c, token)
        else:
            s.check(mode == 'shadow', f'наблюдения в режиме {mode} не пишутся')
        slot = d.stamp(d.latest(now))
        key = d.PROFILE + '/' + slot
        if c.execute('SELECT 1 FROM cycles WHERE profile=? AND slot_utc=?', (d.PROFILE, slot)).fetchone():
            s.audit(c, 'cycle.duplicate', key, trigger='shadow')      # факты слота уже зафиксированы — ничего не перезаписываем
            return dict(cycle=key, state=None, novyj=False, facts={})
        batch, rows = zadachi(c)
        nashel = net = 0
        k5p = k5_papka(rows)
        for z, f, rev in rows:
            p = papka(f[6])
            if not p:
                continue
            hod = os.path.join(put(p), 'hod.txt')
            if os.path.isfile(hod):
                c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'hod_last',?,'measured',?,?)",
                          (f'hod/{z}/{t_now}', z, rev, posl_stroka(hod)[:200], p + '/hod.txt', iso(os.stat(hod).st_mtime)))
                nashel += 1
            else:
                c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'hod_last',NULL,'unknown',?,?)",
                          (f'hod/{z}/{t_now}', z, rev, p + '/hod.txt', t_now))
                net += 1
            if p == k5p:
                kand = [x for x in (os.path.join(put(p), 'status.txt'), hod) if os.path.isfile(x)]
                src = max(kand, key=lambda x: os.stat(x).st_mtime) if kand else None   # свежий из status.txt и hod.txt
                if src:
                    c.execute("INSERT INTO observations VALUES(?,?,?,NULL,'k5_status',?,'measured',?,?)",
                              (f'k5/{z}/{t_now}', z, rev, posl_stroka(src), p + '/' + os.path.basename(src), iso(os.stat(src).st_mtime)))
        for imya, spisok in okna.items():
            if spisok is None:
                continue
            for w in spisok:
                c.execute("""INSERT INTO workers VALUES(?,?,?,?,'unknown') ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,
                             status='unknown'""", (f'{imya}/{w}', imya, w, t_now))
            c.execute("UPDATE workers SET status='offline' WHERE node=? AND last_seen<>?", (imya, t_now))
        from import_tekushchee import zakryt_sql                 # закрытие — того же журнала (D05 algor / D05p pakardev, 20.12)
        msg, otkr = c.execute(f"""SELECT count(*), sum(NOT EXISTS(SELECT 1 FROM legacy l WHERE {zakryt_sql()}))
                                 FROM inbox i""").fetchone()           # закрытия — по ВСЕЙ истории, а не по партии последнего изменения реестра (Astra В14)
        facts = dict(
            inbox=f'журнал: сообщений {msg}, без закрытия {otkr}',
            plan=f'реестр: задач {len(rows)}, ход найден {nashel}, нет hod.txt {net}',
            workers=' · '.join(f'{k} ' + (str(len(v)) if v is not None else '?') for k, v in okna.items()) +
                    ('' if all(v is not None for v in okna.values()) else ' — missing: машина не ответила'),
            operations=('' if (isinstance(salad, dict) and 'mashin' in salad and clore) else 'missing: ') + salad_tekst(salad) + '; ' + (
                f'Clore заказов {clore[0]} [{",".join(clore[1])}]' if clore else 'Clore не прочитан'))
        if any(v is None for v in okna.values()):
            facts['workers'] = 'missing: ' + facts['workers']
        state = 'degraded' if any(v.startswith('missing:') for v in facts.values()) else 'done'
        reestr = {z: int(f[3]) for z, f, _ in rows}                 # % реестра на этот обход — база «изменилось за обход» короткой сводки
        payload = s.encode(dict(observed=d.stamp(now), authority=s.token(c), sources=facts, mode=mode, reestr=reestr))
        n = c.execute('INSERT INTO cycles VALUES(?,?,?,?,?) ON CONFLICT(profile,slot_utc) DO NOTHING',
                      (key, d.PROFILE, slot, state, payload)).rowcount
        s.audit(c, 'cycle.result' if n else 'cycle.duplicate', key, trigger='shadow')
        return dict(cycle=key, state=state, novyj=bool(n), facts=facts)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('--seychas')
    x = a.parse_args()
    now = datetime.fromisoformat(x.seychas) if x.seychas else datetime.now(timezone.utc)
    print(sobrat(x.db, now))
