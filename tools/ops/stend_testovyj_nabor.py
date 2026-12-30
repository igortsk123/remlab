#!/usr/bin/env python3
"""Z177-q31 · тестовый набор кабинета партнёра (/lk) и «Админ» на тест-стенде: 2 выдуманные компании, сотрудники, пакеты, счета, подписка, задания, визиты.

Зачем. У стенда своя пустая база: «Партнёры», «Счета», «Подписки», «Все загрузки», «Ссылки покупателей», /lk «Лимит/История/Задания/Отчёт»
показывают пустые списки (лист a14 `~/remlab-logs/T-20261230-z177/stend-dannye-po-ekranam.md`, части Б+В). Этот скрипт кладёт один набор — проверять экраны на данных.

  python3 stend_testovyj_nabor.py --proba      # ничего не пишет: что уже лежит у тест-компаний в базе стенда и что будет записано
  python3 stend_testovyj_nabor.py --vypolnit   # одна транзакция: снять прежний набор и положить заново (повтор даёт то же самое)
  python3 stend_testovyj_nabor.py --otkat      # снять набор: строки ТОЛЬКО двух тест-компаний и их заданий
  python3 stend_testovyj_nabor.py --selftest   # чистые правила

ПРАВИЛА.
  * Пишет ТОЛЬКО в базу стенда через `stend.sh psql` (у стенда своя база). Прод не трогает, секреты, ключи и `.env` не читает и не печатает.
  * Всё выдуманное: компании `test-nabor-1230` и `test-nabor-1230-b` (режим test), почты `@example.invalid`, телефоны сотрудников
    `+7 000 123-00-0N` (такого кода в РФ нет — ничей номер). Ключей API и кодов входа НЕТ: вход — постоянный код кнопкой «Админ», ключи — кнопкой кабинета. Данных /try (фото, планов, туров) нет: у заданий нет файлов.
  * Метка набора — `test-nabor-1230`: в id компаний, в начале id заданий (`tn1230…`), в `note` журнала пакетов. Откат удаляет только строки этих двух компаний
    (любая таблица с колонкой `partner_id`) и этих заданий (колонка `job_id` с началом `tn1230`), затем сотрудников и сами компании; чужое не трогает.
  * Отказ, если компания с таким id уже есть в режиме live (значит, это не наш набор).
  * От root (лист sudo): база — от `remlab-test`. Без root — от текущего пользователя (разработка и тесты).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys

METKA = "test-nabor-1230"
PA, PB = "test-nabor-1230", "test-nabor-1230-b"
JOB_PREFIX = "tn1230"
STEND_USER = "remlab-test"
STEND_DEFAULT = "/mnt/test-sreda/stend"
STEND_SH_DEFAULT = "/opt/remlab-test/infra/test-env/stend.sh"
B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
DNEJ_VIZITOV = 14
VIZITOV = 56

# сотрудники: (компания, ключ, роль, имя, может /try)
SOTRUDNIKI = [
    (PA, "a-admin", "admin", "Анна Тестова", True),
    (PA, "a-buh", "accountant", "Борис Бухгалтеров", False),
    (PA, "a-agent", "agent", "Вера Агентова", True),
    (PB, "b-admin", "admin", "Глеб Проверкин", True),
]
# задания: (компания, сотрудник, состояние, канал, дней назад)
#   gotovo — готово с мебелью (списано), snyato — готово и снято партнёром, oshibka — не получилось (возврат), v_rabote — идёт (резерв)
ZADANIYA = [
    (PA, "a-admin", "gotovo", "lk", 13), (PA, "a-agent", "gotovo", "lk", 11), (PA, "a-agent", "gotovo", "api", 9),
    (PA, "a-admin", "gotovo", "api", 7), (PA, "a-agent", "gotovo", "lk", 4), (PA, "a-agent", "gotovo", "lk", 2),
    (PA, "a-admin", "snyato", "lk", 10), (PA, "a-agent", "oshibka", "lk", 5), (PA, "a-admin", "v_rabote", "api", 0),
    (PB, "b-admin", "gotovo", "lk", 12), (PB, "b-admin", "gotovo", "lk", 6), (PB, "b-admin", "oshibka", "api", 3),
]
SOBYTIYA = ["buyer.open", "buyer.room_view", "buyer.view_3d", "buyer.photo_view", "product.open", "product.replace", "shop.click"]


class Otkaz(Exception):
    """Понятный отказ: ничего не записано."""


# ───────────────────────── чистые правила ─────────────────────────

def job_id(n: int) -> str:
    """id задания как у настоящих (22 знака [A-Za-z0-9_-]), начало `tn1230` — метка набора; одинаковый при каждом запуске."""
    h = hashlib.sha256(f"{METKA}:{n}".encode()).digest()
    return JOB_PREFIX + "".join(B64[b % 64] for b in h[:22 - len(JOB_PREFIX)])


def inn10(seed: str) -> str:
    """Выдуманный ИНН юрлица (10 цифр) с верной контрольной цифрой — чтобы формы и УПД его приняли."""
    h = hashlib.sha256(seed.encode()).digest()
    d = [9, 9] + [b % 10 for b in h[:7]]                    # начало 99 — несуществующий код региона
    w = [2, 4, 10, 3, 5, 9, 4, 6, 8]
    return "".join(map(str, d)) + str(sum(a * b for a, b in zip(d, w)) % 11 % 10)


def telefon(n: int) -> str:
    """Телефон для входа сотрудника набора: «+7 000 123-00-0n». Код после +7 начинается с 0 — таких номеров в РФ нет (ничей настоящий не занят),
    а проверка входа (`lib/lk/phone.ts normalizePhone`: 7 и 10 цифр) его принимает. Вход: «Админ» → карточка → «постоянный код» сотруднику → /lk/vhod."""
    if not 1 <= n <= 99:
        raise ValueError(n)
    return f"7000123{n:04d}"


def lit(v) -> str:
    """SQL-литерал: только для наших выдуманных значений (кавычки удваиваются)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def staff(key: str) -> str:
    """подзапрос id сотрудника набора по ключу (почта уникальна в наборе)"""
    return f"(select id from partner_staff where partner_id in ({lit(PA)}, {lit(PB)}) and email = {lit(key + '@test-nabor.example.invalid')})"


def vizity(seed: int = 1230) -> list[dict]:
    """визиты покупателей: VIZITOV событий по готовым заданиям за DNEJ_VIZITOV дней, 1–2 повторных визита; детерминированно"""
    rnd = random.Random(seed)
    gotovye = [(i, z) for i, z in enumerate(ZADANIYA) if z[2] == "gotovo"]
    out = []
    for k in range(VIZITOV):
        i, z = gotovye[k % len(gotovye)]
        ev = "buyer.open" if k % 3 == 0 else SOBYTIYA[1 + k % (len(SOBYTIYA) - 1)]
        sid = f"tnsid{(k // 3) % 17:03d}"                       # одна сессия — 3 события подряд; по кругу 17 → повторные визиты
        meta = {"lang": "ru"} if ev == "buyer.open" else ({"host": "shop.example.invalid"} if ev == "shop.click" else {})
        out.append({"event": ev, "partner": z[0], "job": job_id(i), "sid": sid, "days": rnd.randint(0, min(DNEJ_VIZITOV - 1, z[4])),
                    "minutes": rnd.randint(0, 1439), "room": f"room-{k % 4 + 1}" if ev == "buyer.room_view" else None,
                    "device": ["mobile", "desktop", "tablet"][k % 3], "meta": meta})
    return out


def sql_otkat() -> str:
    """Снять набор. Любая таблица public с partner_id ∈ {PA, PB} или job_id с началом tn1230; порядок — проходами, пока внешние ключи не дадут удалить всё."""
    return f"""do $nabor$
declare r record; ostalos int := 0; prohod int;
begin
  for prohod in 1..8 loop
    ostalos := 0;
    for r in select c.table_name, c.column_name from information_schema.columns c
               join information_schema.tables t on t.table_schema = c.table_schema and t.table_name = c.table_name
              where c.table_schema = 'public' and t.table_type = 'BASE TABLE' and c.column_name in ('partner_id', 'job_id')
                and c.table_name not in ('partners', 'partner_staff')
              order by c.table_name, c.column_name loop
      begin
        if r.column_name = 'partner_id' then
          execute format('delete from %I where partner_id::text in (%L, %L)', r.table_name, {lit(PA)}, {lit(PB)});
        else
          execute format('delete from %I where job_id::text like %L', r.table_name, {lit(JOB_PREFIX + '%')});
        end if;
      exception when foreign_key_violation then ostalos := ostalos + 1;
      end;
    end loop;
    begin delete from partner_staff where partner_id in ({lit(PA)}, {lit(PB)});
    exception when foreign_key_violation then ostalos := ostalos + 1; end;
    begin delete from partners where id in ({lit(PA)}, {lit(PB)});
    exception when foreign_key_violation then ostalos := ostalos + 1; end;
    exit when ostalos = 0;
  end loop;
  if ostalos > 0 then raise exception 'откат набора {METKA}: не снято таблиц — %', ostalos; end if;
end $nabor$;
"""


def sql_vstavit() -> str:
    """Вставка набора (после sql_otkat в той же транзакции)."""
    s = []
    for pid, name, legal, seed, dog in [(PA, "Тест-компания А (тест-набор)", "ООО «Тест-набор А»", "a", True),
                                        (PB, "Тест-компания Б (тест-набор)", "ООО «Тест-набор Б»", "b", False)]:
        s.append("insert into partners (id, name, mode, email, legal_name, inn, kpp, address, contract_no, contract_date) values "
                 f"({lit(pid)}, {lit(name)}, 'test', {lit('info-' + seed + '@test-nabor.example.invalid')}, {lit(legal)}, {lit(inn10(seed))}, '990001001', "
                 f"'г. Тестовск, ул. Примерная, д. 1', {lit('ТН-1230-' + seed.upper()) if dog else 'null'}, {lit('2026-12-01') if dog else 'null'});")
    for n, (pid, key, role, name, can_try) in enumerate(SOTRUDNIKI, 1):
        s.append("insert into partner_staff (partner_id, email, phone, role, name, active, can_try) values "
                 f"({lit(pid)}, {lit(key + '@test-nabor.example.invalid')}, {lit(telefon(n))}, {lit(role)}, {lit(name)}, true, {lit(can_try)});")
    # пакеты: пробные 10 у обеих, оплаченный 50 у А (по цене ступени — выдуманная круглая)
    for pid in (PA, PB):
        s.append(f"insert into partner_limit_ledger (partner_id, kind, qty, note, created_at) values ({lit(pid)}, 'test', 10, {lit(METKA + ' · пробные')}, now() - interval '20 days');")
    s.append(f"insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note, created_at) values ({lit(PA)}, 'paid', 50, 100.00, {lit(METKA + ' · пакет 50')}, now() - interval '15 days');")
    # задания и их строки журнала
    for i, (pid, kto, sost, kanal, dn) in enumerate(ZADANIYA):
        jid = job_id(i)
        status = {"gotovo": "done", "snyato": "done", "oshibka": "failed", "v_rabote": "running"}[sost]
        stage = "walls" if sost == "v_rabote" else "done"
        err = {"gotovo": "'furniture'", "snyato": "'furniture'", "oshibka": "'plan_unreadable'", "v_rabote": "null"}[sost]
        t0 = f"now() - interval '{dn} days' - interval '{(i * 37) % 600} minutes'"
        fin = "null" if sost == "v_rabote" else f"{t0} + interval '4 minutes'"
        s.append("insert into trial_jobs (id, kind, status, stage, input_mime, input_bytes, error_code, created_at, started_at, finished_at, result_expires_at, "
                 "partner_id, partner_ref, partner_speed, partner_revoked_at, is_test, created_by_staff_id, source_channel, spent_usd) values "
                 f"({lit(jid)}, 'floorplan', {lit(status)}, {lit(stage)}, 'image/jpeg', 245760, {err}, {t0}, {t0} + interval '10 seconds', {fin}, "
                 f"{'null' if status != 'done' else t0 + ' + interval ' + lit('365 days')}, {lit(pid)}, {lit(f'{METKA}-{i + 1:02d}')}, 'online', "
                 f"{t0 + ' + interval ' + lit('2 days') if sost == 'snyato' else 'null'}, true, {staff(kto)}, {lit(kanal)}, 0.0400);")
        s.append(f"insert into partner_limit_ledger (partner_id, kind, qty, job_id, note, created_at, staff_id) values ({lit(pid)}, 'reserve', -1, {lit(jid)}, {lit(METKA)}, {t0}, {staff(kto)});")
        if status == "done":
            s.append(f"insert into partner_limit_ledger (partner_id, kind, qty, job_id, note, created_at) values ({lit(pid)}, 'charge', 0, {lit(jid)}, {lit(METKA)}, {fin});")
        elif status == "failed":
            s.append(f"insert into partner_limit_ledger (partner_id, kind, qty, job_id, note, created_at) values ({lit(pid)}, 'refund', 1, {lit(jid)}, {lit(METKA)}, {fin});")
    # счета А: выставлен (ждёт оплаты), оплачен (зачислен пакет 50), отменён
    buyer = lit(json.dumps({"name": "ООО «Тест-набор А»", "inn": inn10("a"), "kpp": "990001001"}, ensure_ascii=False))
    for n, (st, dn) in enumerate([("open", 1), ("done", 16), ("cancelled", 8)], 1):
        paid = f", now() - interval '{dn - 1} days', 'ПП-{n}-1230'" if st == "done" else ", null, null"
        led = (f", (select id from partner_limit_ledger where partner_id = {lit(PA)} and kind = 'paid' and note = {lit(METKA + ' · пакет 50')})" if st == "done" else ", null")
        closed = "null" if st == "open" else f"now() - interval '{dn - 1} days'"
        s.append("insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub, status, created_at, closed_at, invoice_no, invoice_date, buyer, paid_on, pay_no, topup_ledger_id) values "
                 f"({lit(PA)}, {staff('a-buh')}, 50, 100, 5000, {lit(st)}, now() - interval '{dn} days', {closed}, "
                 f"{lit(f'ТН-1230-{n:02d}')}, (now() - interval '{dn} days')::date, {buyer}::jsonb{paid}{led});")
    # подписка А (оформлена админом, по договору)
    s.append("insert into partner_subscriptions (partner_id, qty, day, first_month, invoice_email, status, source, staff_id, confirmed_at) values "
             f"({lit(PA)}, 20, 5, date_trunc('month', now())::date, 'buh-a@test-nabor.example.invalid', 'active', 'admin', {staff('a-buh')}, now() - interval '3 days');")
    # визиты покупателей + дневные итоги (как пишет emit: день по USAGE_TZ, по умолчанию Europe/London; pulse в итоги не идёт)
    for v in vizity():
        s.append("insert into usage_events (at, event, partner_id, channel, job_id, sid, room_key, device, meta, is_test) values "
                 f"(now() - interval '{v['days']} days' - interval '{v['minutes']} minutes', {lit(v['event'])}, {lit(v['partner'])}, 'buyer', {lit(v['job'])}, "
                 f"{lit(v['sid'])}, {lit(v['room'])}, {lit(v['device'])}, {lit(json.dumps(v['meta']))}::jsonb, true);")
    s.append("insert into usage_daily (day, partner_id, staff_id, channel, event, is_test, n) "
             "select (at at time zone 'Europe/London')::date, partner_id, 0, 'buyer', event, true, count(*) from usage_events "
             f"where partner_id in ({lit(PA)}, {lit(PB)}) and job_id like {lit(JOB_PREFIX + '%')} group by 1, 2, 5;")
    return "\n".join(s) + "\n"


def sql_proverit_live() -> str:
    return f"select count(*) from partners where id in ({lit(PA)}, {lit(PB)}) and mode <> 'test';"


SCHET = [("partners", "id"), ("partner_staff", "partner_id"), ("partner_limit_ledger", "partner_id"), ("partner_topup_requests", "partner_id"),
         ("partner_subscriptions", "partner_id"), ("trial_jobs", "partner_id"), ("usage_events", "partner_id"), ("usage_daily", "partner_id")]


def sql_schet() -> str:
    return "select " + ", ".join(f"(select count(*) from {t} where {c} in ({lit(PA)}, {lit(PB)}))" for t, c in SCHET) + ";"


def ozhidaemo() -> dict:
    gotovo = sum(1 for z in ZADANIYA if z[2] in ("gotovo", "snyato"))
    oshibka = sum(1 for z in ZADANIYA if z[2] == "oshibka")
    dni = len({(v["partner"], v["event"], v["days"]) for v in vizity()})      # верхняя граница: день по Лондону может склеить/разделить
    return {"partners": 2, "partner_staff": len(SOTRUDNIKI), "partner_limit_ledger": 3 + len(ZADANIYA) + gotovo + oshibka,
            "partner_topup_requests": 3, "partner_subscriptions": 1, "trial_jobs": len(ZADANIYA), "usage_events": VIZITOV, "usage_daily": f"≈{dni}"}


def razobrat_schet(out: str) -> dict:
    parts = (out.strip().splitlines() or [""])[-1].split("|")
    if len(parts) != len(SCHET) or not all(p.strip().isdigit() for p in parts):
        raise Otkaz(f"не разобран ответ базы стенда: {out.strip()[:120]!r}")
    return {t: int(p) for (t, _), p in zip(SCHET, parts)}


# ───────────────────────── мир: база стенда ─────────────────────────

class Sreda:
    """Всё, что трогает внешний мир (только база стенда). В тестах подменяется."""

    def __init__(self):
        self.stend = os.environ.get("TEST_ENV_DIR") or STEND_DEFAULT
        self.stend_sh = os.environ.get("STEND_SH") or STEND_SH_DEFAULT
        self.root = os.geteuid() == 0

    def psql(self, sql: str) -> str:
        argv = [self.stend_sh, "psql", "-tA", "-v", "ON_ERROR_STOP=1"]
        if self.root:
            argv = ["sudo", "-n", "-u", STEND_USER, "env", "-i", "HOME=/mnt/test-sreda/home", "TMPDIR=/mnt/test-sreda/tmp", f"TEST_ENV_DIR={self.stend}",
                    "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"] + argv
        r = subprocess.run(argv, input=sql, capture_output=True, text=True, timeout=300, env={**os.environ, "TEST_ENV_DIR": self.stend})
        if r.returncode != 0:
            raise Otkaz(f"стенд: stend.sh psql → код {r.returncode}: {(r.stderr or r.stdout).strip()[:300]}")
        return r.stdout


def _schet_tekst(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items())


def proba(s, vyvod=print) -> int:
    live = int((s.psql(sql_proverit_live()).strip().splitlines() or ["0"])[-1])
    sejchas = razobrat_schet(s.psql(sql_schet()))
    vyvod(f"ПРОБА · набор {METKA} · база стенда, ничего не пишу")
    vyvod(f"  сейчас у тест-компаний: {_schet_tekst(sejchas)}")
    vyvod(f"  будет после --vypolnit: {_schet_tekst(ozhidaemo())}")
    if live:
        vyvod(f"  ОТКАЗ при записи: компания {PA}/{PB} уже есть в режиме live — это не наш набор")
        return 2
    vyvod("  компании: Тест-компания А (договор ТН-1230-А, пакет 50 + пробные 10, подписка 20/мес) и Б (без договора — «Пополнить» закрыто)")
    vyvod("  сотрудники: " + ", ".join(f"{name} +7 000 123-{telefon(n)[-4:-2]}-{telefon(n)[-2:]}" for n, (_, _, _, name, _) in enumerate(SOTRUDNIKI, 1)))
    vyvod("  ключей API и кодов входа нет: вход — «Админ» → компания → постоянный код сотруднику → /lk/vhod; файлов /try нет")
    return 0


def vypolnit(s, vyvod=print) -> int:
    if int((s.psql(sql_proverit_live()).strip().splitlines() or ["0"])[-1]):
        raise Otkaz(f"компания {PA}/{PB} уже есть в режиме live — не наш набор, ничего не пишу")
    s.psql("begin;\n" + sql_otkat() + sql_vstavit() + "commit;\n")
    stalo = razobrat_schet(s.psql(sql_schet()))
    vyvod(f"ГОТОВО · набор {METKA} записан одной транзакцией: {_schet_tekst(stalo)}")
    zhdu = ozhidaemo()
    raznica = [k for k, v in zhdu.items() if isinstance(v, int) and stalo.get(k) != v]
    if raznica:
        vyvod(f"  ❗ расходится с ожиданием: {', '.join(f'{k} {stalo.get(k)}≠{zhdu[k]}' for k in raznica)}")
        return 3
    vyvod("  откат: python3 stend_testovyj_nabor.py --otkat")
    return 0


def otkat(s, vyvod=print) -> int:
    s.psql("begin;\n" + sql_otkat() + "commit;\n")
    stalo = razobrat_schet(s.psql(sql_schet()))
    vyvod(f"ОТКАТ · набор {METKA} снят: {_schet_tekst(stalo)}")
    return 0 if not any(stalo.values()) else 3


def _selftest() -> int:
    bad = []

    def chk(cond, name):
        if not cond:
            bad.append(name)
    ids = [job_id(i) for i in range(len(ZADANIYA))]
    chk(all(len(x) == 22 and x.startswith(JOB_PREFIX) and all(c in B64 for c in x) for x in ids), "id заданий 22 знака с меткой")
    chk(len(set(ids)) == len(ids), "id заданий разные")
    chk(inn10("a") != inn10("b") and len(inn10("a")) == 10, "ИНН 10 цифр, разные")
    vs = sql_vstavit()
    chk("'live'" not in vs and "mode" in vs, "набор только в режиме test")
    chk("code_hash" not in vs and "partner_keys" not in vs, "без кодов входа и ключей")
    chk(all(telefon(n).startswith("7000") for n in range(1, len(SOTRUDNIKI) + 1)), "телефоны только +7 000 (несуществующий код)")
    chk("input_path" not in vs, "без файлов /try")
    ot = sql_otkat()
    chk(PA in ot and PB in ot and JOB_PREFIX in ot and "truncate" not in ot.lower(), "откат только набора")
    print("selftest:", "OK" if not bad else "ОШИБКИ: " + "; ".join(bad))
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--proba", action="store_true")
    g.add_argument("--vypolnit", action="store_true")
    g.add_argument("--otkat", action="store_true")
    g.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    try:
        s = Sreda()
        if a.proba:
            return proba(s)
        return vypolnit(s) if a.vypolnit else otkat(s)
    except Otkaz as e:
        print(f"ОТКАЗ: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
