#!/usr/bin/env python3
"""ДОРОГА СДАЧ — этап каждой «готово» одной строкой для владельца (Z150-n7; повод: владелец TG 7549 «почему готово, но не попало на тест-сайт — почини, чтобы не повторилось»).

Путь сдачи (READY/ГОТОВО с SHA в hod.txt) — пять этапов:
  в очереди пуша №N  →  в main  →  на тест-сайте  →  «тест зелёный» (подпись Г1)  →  на основном
Откуда факт (читаем, не пишем ничего, кроме своих файлов):
  в очереди       push_ochered.py (`~/.local/state/remlab/push-ochered.json`): номер среди ждущих;
  в main          `git merge-base --is-ancestor <sha> origin/main` (dostavka_storozh.v_main — по SHA, не по заголовку);
  на тест-сайте   версия стенда = ответ стенда (`infra/test-env/stend.sh zdorove` → /api/health → version), иначе `state/applied.json` стенда: коммит — предок версии стенда;
  тест зелёный    запись `state/zelenyj/<digest>.json` + `.sig` (её ставит test_env_update.py после Г1) для версии стенда, в которую входит коммит; красный итог — `state/last_result.json`.
                  Подпись здесь НЕ проверяется криптографически (это делают ворота выкладки по allowed_signers) — мы видим, что запись и файл подписи есть;
  на основном     версия прода (/api/health сайта) содержит коммит, либо `tools/ops/deploy-need.sh --status` = 0 (прод не позади main: после коммита только документы/память).
Застряла — строка ❗ с причиной: в очереди > 2 ч (или очередь остановилась: конфликт/не чисто/push не прошёл/стоп); в main, а на тест-сайте нет > 30 мин; на тест-сайте, а отметки нет > 30 мин
(или тест красный — сразу, с причиной из итога Г1). Прод — только кнопкой владельца: «ждёт кнопки владельца» — не тревога.

  dostavka_storozh.py --svodka            напечатать блок (5–7 строк) по текущим фактам, тревог директору не шлёт, журнал не пугает
  dostavka_svodka.py zapisat               то же + записать файл блока для сводки AD2 (`~/.local/state/remlab/ad2/dostavka-svodka.json`, env AD2_DOSTAVKA_SVODKA) — его читает svodka_iz_bazy.stroki_dostavki;
                                           в бою зовёт будильник (budilnik.dostavka_shag, раз в 10 мин, сразу после обновления журнала).
Тесты — tools/ops/tests/test_dostavka_svodka.py (подставные данные)."""
import glob
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.append(HERE)
import dostavka_storozh as DS  # noqa: E402

LONDON = ZoneInfo('Europe/London')
OKNO_CH = 48                      # какие сдачи показывать
OCHERED_CH = 2                    # в очереди дольше — ❗
MAIN_TEST_MIN = 30                # в main, а на тест-сайте нет — ❗
BEZ_OTMETKI_MIN = 30              # на тест-сайте, а отметки «тест зелёный» нет — ❗
MAKS_STROK = 7                    # блок целиком — не длиннее
MAKS_V_PUTI = 4
STOP_CH = 6                       # «очередь остановлена» показываем, пока запись не старше
SVEZHO_CH = 1
PUT_BLOKA = '~/.local/state/remlab/ad2/dostavka-svodka.json'
PROD_URL = 'https://remont-lab.online/api/health'
RX_Z = re.compile(r'Z\d+')
PRICHINY_OCHEREDI = {'konflikt': 'конфликт с main', 'ne_chist': 'в копии лишнее, не чисто', 'ne_proshel': 'push не прошёл'}
ETAPY = ('ochered', 'main', 'stend', 'zelenyj', 'prod')


def _t(s):
    return datetime.fromisoformat(s)


def _dlit(minut):
    """Длительность простыми словами: «40 мин», «3 ч»."""
    minut = max(0, round(minut))
    return f'{minut} мин' if minut < 90 else f'{round(minut / 60)} ч'


def _chm(t):
    return t.astimezone(LONDON).strftime('%H:%M')


# ── названия задач ──

def imena_zadach(put=None):
    """{Z150: суть} из zadachi.tsv: свой путь → env DOSTAVKA_ZADACHI → `~/.local/share/remlab/zadachi.tsv` → самый свежий ~/remlab-logs/T-*/zadachi.tsv. Нет файла — пусто (в строке будет только номер)."""
    kand = [put, os.environ.get('DOSTAVKA_ZADACHI'), '~/.local/share/remlab/zadachi.tsv']
    kand += sorted(glob.glob(os.path.expanduser('~/remlab-logs/T-*/zadachi.tsv')), key=lambda p: os.path.getmtime(p), reverse=True)
    for p in kand:
        if not p or not os.path.exists(os.path.expanduser(p)):
            continue
        out = {}
        try:
            for ln in open(os.path.expanduser(p), encoding='utf-8', errors='replace'):
                f = ln.rstrip('\n').split('\t')
                if len(f) > 2 and RX_Z.fullmatch(f[0]):
                    out[f[0]] = f[2].strip()
        except OSError:
            continue
        if out:
            return out
    return {}


def kratko(sut, maks=42):
    """Суть до первой скобки/тире/точки, не длиннее maks по границе слова."""
    sut = re.split(r' \(| — |\. |: (?=[А-ЯA-Z])', (sut or '').replace('«', '').replace('»', ''), maxsplit=1)[0].strip()
    if len(sut) > maks:
        sut = sut[:maks].rsplit(' ', 1)[0].rstrip(',;:') + '…'
    return sut


def nazvanie(z, imena, maks=42):
    m = RX_Z.match(z or '')
    sut = imena.get(m[0]) if m else None
    return f'{z} «{kratko(sut, maks)}»' if sut else (z or '?')


# ── факты стенда и прода ──

def itog_stenda(papka=None):
    """state/last_result.json стенда (Г1): {zeleny, sha, line, at} | None."""
    try:
        d = json.load(open(os.path.join(DS.papka_stenda(papka), 'last_result.json'), encoding='utf-8'))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def zelenye_otmetki(papka=None):
    """[{sha, at, podpis}] по возрастанию времени: записи «тест зелёный» стенда (zelenyj/*.json, zelenyj: true). podpis — рядом есть .sig (криптографию проверяют ворота выкладки)."""
    out = []
    for f in glob.glob(os.path.join(DS.papka_stenda(papka), 'zelenyj', '*.json')):
        try:
            d = json.load(open(f, encoding='utf-8'))
            if d.get('zelenyj') is True and re.fullmatch(r'[0-9a-f]{40}', str(d.get('sha', ''))):
                out.append(dict(sha=d['sha'], at=_t(d['at']), podpis=os.path.exists(f + '.sig')))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda x: x['at'])


def sha_proda(url=None, otkryt=urllib.request.urlopen):
    """Версия прода из /api/health (так её читает deploy-need.sh); нет ответа — None."""
    try:
        with otkryt(url or os.environ.get('DOSTAVKA_PROD_URL') or PROD_URL, timeout=10) as r:
            ver = str(json.loads(r.read().decode('utf-8', 'replace')).get('version', '')).strip()
        return ver if re.fullmatch(r'[0-9a-f]{40}', ver) else None
    except Exception:  # noqa: BLE001 — сеть/не JSON: прод «не проверен», не «позади»
        return None


def prod_ne_pozadi(repo=DS.REPO, run=subprocess.run):
    """`deploy-need.sh --status`: True — прод не позади main (код 0), False — позади/впереди (1), None — не ответил."""
    try:
        r = run([os.path.join(os.path.expanduser(repo), 'tools/ops/deploy-need.sh'), '--status'], cwd=os.path.expanduser(repo), capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return None
    return {0: True, 1: False}.get(r.returncode)


def fakty(repo=DS.REPO, now=None, run=subprocess.run, stend=None, papka=None, prod=None, prod_sdelan=None):
    """Живые факты → словарь для etap_sdachi (всё, что трогает сеть/диск, — здесь; сам этап — чистая функция).
    stend — версия стенда, уже известная вызывающему (ответ стенда); иначе applied.json; prod / prod_sdelan — подмена для проб."""
    st = DS.sostoyanie_stenda(papka)
    stend = stend or (st or {}).get('sha')
    itog, zel = itog_stenda(papka), zelenye_otmetki(papka)
    kesh = {}

    def soderzhit(a, b):
        k = (a, b)
        if k not in kesh:
            kesh[k] = DS.stend_soderzhit(repo, a, b, run=run)
        return kesh[k]

    def otmetka(sha):
        for z in zel:                                                  # первая по времени зелёная запись версии, в которую входит коммит
            if soderzhit(sha, z['sha']):
                return z
        return None

    prod_sha = prod if prod is not None else sha_proda()
    pr = {}

    def na_prode(sha):
        if prod_sha and soderzhit(sha, prod_sha):
            return True
        if 'ne_pozadi' not in pr:                                      # дорогой вызов — один раз и только если нужен
            pr['ne_pozadi'] = prod_sdelan() if prod_sdelan else prod_ne_pozadi(repo, run)
        if pr['ne_pozadi']:
            return True                                                # прод не позади main: после сдачи в main только документы/память — выкладка не нужна
        return False if (prod_sha or pr['ne_pozadi'] is False) else None

    return dict(stend=stend, stend_at=_t(st['at']) if st and st.get('at') else None, itog=itog, otmetka=otmetka, na_prode=na_prode, soderzhit=soderzhit)


# ── этап одной сдачи ──

def prichina_krasnogo(itog):
    """Из строки итога Г1 «Тест красный (Г1): версия X, <причины>; стенд на этой версии…» — только причины, до 110 знаков."""
    t = (itog or {}).get('line') or ''
    t = re.sub(r'^Тест красный[^:]*:\s*версия \w+,\s*', '', t)
    t = re.split(r';\s*стенд на этой версии', t)[0].strip()
    return (t[:107].rstrip() + '…') if len(t) > 110 else (t or 'причина не записана')


def etap_sdachi(s, f, now):
    """Чистая функция. s — запись журнала доставки (sha, z, ready, v_main, main_ts, ochered, och_nomer, och_prichina, na_stende, stend_ts, stop);
    f — факты (fakty). → dict(etap ∈ ETAPY, tekst, zastryla: '' | причина, minut — возраст этапа для сортировки)."""
    vozrast = (now - _t(s['ready'])).total_seconds() / 60
    if not s.get('v_main'):
        oc, nomer, prich = s.get('ochered') or '', s.get('och_nomer'), (s.get('och_prichina') or '').strip()
        if oc in PRICHINY_OCHEREDI:
            return dict(etap='ochered', tekst='очередь остановилась', minut=vozrast,
                        zastryla=f'очередь остановилась: {PRICHINY_OCHEREDI[oc]}' + (f' — {prich}' if prich else '') + f' ({_dlit(vozrast)} с готовности)')
        if s.get('stop'):
            return dict(etap='ochered', tekst='очередь остановилась', minut=vozrast, zastryla=f"очередь остановилась: {s['stop']}")
        if nomer:
            return dict(etap='ochered', tekst=f'в очереди пуша №{nomer}', minut=vozrast,
                        zastryla=(f'в очереди №{nomer} уже {_dlit(vozrast)}' + (f' ({prich})' if prich else '')) if vozrast > OCHERED_CH * 60 else '')
        if oc:                                                         # запись есть, но не ждёт (ушла, не доехав до fetch, или иной статус)
            return dict(etap='ochered', tekst=f'очередь: {oc}', minut=vozrast,
                        zastryla=f'очередь: {oc}, а в main нет уже {_dlit(vozrast)}' if vozrast > OCHERED_CH * 60 else '')
        return dict(etap='ochered', tekst='не поставлена в очередь', minut=vozrast,
                    zastryla=f'готово {_dlit(vozrast)} назад, а в очередь пуша не поставлено — само в main не попадёт' if vozrast > DS.BEZ_OCHEREDI_MIN else '')
    main_min = (now - _t(s['main_ts'])).total_seconds() / 60 if s.get('main_ts') else 0.0
    if f['na_prode'](s['sha']) is True:
        return dict(etap='prod', tekst='на основном', minut=main_min, zastryla='')
    na = s.get('na_stende')
    stend, itog = f.get('stend'), f.get('itog')
    if na is None:
        return dict(etap='main', tekst='в main, стенд не отвечает', minut=main_min,
                    zastryla=f'стенд не отвечает — версия не проверена, в main уже {_dlit(main_min)}' if main_min > MAIN_TEST_MIN else '')
    if not na:
        prich = ''
        if main_min > MAIN_TEST_MIN:
            prich = f'в main уже {_dlit(main_min)}, на тест-сайте его нет'
            if stend:
                prich += ' (стенд стоит на более старой версии' + (f', обновлялся в {_chm(f["stend_at"])}' if f.get('stend_at') else '') + ')'
        return dict(etap='main', tekst='в main', minut=main_min, zastryla=prich)
    ts = _t(s['stend_ts']) if s.get('stend_ts') else (f.get('stend_at') or now)
    na_stende = (now - ts).total_seconds() / 60
    otm = f['otmetka'](s['sha'])
    if otm:
        return dict(etap='zelenyj', tekst='тест зелёный' + ('' if otm['podpis'] else ' (без файла подписи)'), minut=na_stende,
                    zastryla='' if otm['podpis'] else 'запись «тест зелёный» есть, а файла подписи нет — ворота её не примут')
    if itog and itog.get('zeleny') is False and stend and itog.get('sha') == stend:
        return dict(etap='stend', tekst='на тест-сайте, тест красный', minut=na_stende, zastryla=f'на тест-сайте, но тест красный: {prichina_krasnogo(itog)}')
    return dict(etap='stend', tekst='на тест-сайте', minut=na_stende,
                zastryla=f'на тест-сайте {_dlit(na_stende)}, а отметки «тест зелёный» нет — проверка Г1 не доложила' if na_stende > BEZ_OTMETKI_MIN else '')


# ── блок сводки ──

def edinicy(zh, now):
    """По одной (последней) сдаче на задачу за OKNO_CH ч; сдачи с пометкой «заменён/отказ» не считаются. → (свежие [(Z, запись)], старые [(Z, запись)] — не в main и старше окна)."""
    zz = zh.chitat()
    posl = {}
    for sha, zp in zz.items():
        if not DS.RX40.fullmatch(sha) or zp.get('pometka'):
            continue
        k = zp['z'] if zp.get('z') not in (None, '?') else f'сдача {sha[:9]}'
        if k not in posl or _t(zp['ready']) > _t(posl[k]['ready']):
            posl[k] = zp
    okno = now - timedelta(hours=OKNO_CH)
    sv = sorted(((k, zp) for k, zp in posl.items() if _t(zp['ready']) >= okno), key=lambda kv: kv[1]['ready'])
    st = sorted(((k, zp) for k, zp in posl.items() if _t(zp['ready']) < okno and zp.get('v_main') is False), key=lambda kv: kv[1]['ready'])
    return sv, st


def stroki(zh, now, f, imena=None):
    """Блок для сводки владельцу: 5–7 строк простым языком (названия задач, не SHA). Пусто — сдач за 48 ч не было и ничего не потеряно."""
    imena = imena if imena is not None else imena_zadach()
    sv, starye = edinicy(zh, now)
    zz = zh.chitat()
    stop = zz.get('ochered') or {}
    stop_stroka = ''
    if stop.get('stop') and stop.get('stop_ts') and now - _t(stop['stop_ts']) <= timedelta(hours=STOP_CH):
        stop_stroka = f"❗ очередь пушей остановлена: {stop['stop']}"[:200]
    itogi = []
    for k, zp in sv:
        e = etap_sdachi(zp, f, now)
        itogi.append((k, zp, e))
    schet = {x: sum(1 for _, _, e in itogi if e['etap'] == x) for x in ETAPY}
    zastr = sorted((x for x in itogi if x[2]['zastryla']), key=lambda x: -x[2]['minut'])
    kolzas = len(zastr) + (1 if stop_stroka else 0) + (1 if starye else 0)
    out = []
    if not itogi and not starye and not stop_stroka:
        return []
    if itogi:
        out.append(f"🚚 Дорога сдач за {OKNO_CH} ч: {len(itogi)} · ещё не в main {schet['ochered']} · в main {schet['main']} · на тест-сайте {schet['stend']} · тест зелёный {schet['zelenyj']} · на основном {schet['prod']}"
                   + (f' · ❗ застряло {kolzas}' if kolzas else ''))
    else:
        out.append(f'🚚 Дорога сдач: за {OKNO_CH} ч новых сдач нет' + (f' · ❗ застряло {kolzas}' if kolzas else ''))
    v_puti = [(k, e) for k, _, e in itogi if not e['zastryla'] and e['etap'] != 'prod']
    gotovo = [k for k, _, e in itogi if e['etap'] == 'prod']
    mesto = max(1, MAKS_STROK - 1 - sum(1 for x in (stop_stroka, starye, v_puti, gotovo) if x))      # сколько строк ❗ влезает в 7 с шапкой и остальным
    if stop_stroka:
        out.append(stop_stroka)
    pokaz = zastr if len(zastr) <= mesto else zastr[:mesto - 1] if mesto > 1 else []
    for k, zp, e in pokaz:
        out.append(f'❗ {nazvanie(k, imena)} — {e["zastryla"]}')
    if len(zastr) > len(pokaz):
        out.append(f'❗ … и ещё {len(zastr) - len(pokaz)} застряло — таблица всех сдач: dostavka_storozh.py status')
    if starye:
        names = ', '.join(k for k, _ in starye[:4]) + (f' и ещё {len(starye) - 4}' if len(starye) > 4 else '')
        out.append(f'❗ старше {OKNO_CH} ч и до сих пор не в main: {len(starye)} ({names})')
    if v_puti:
        v_puti.sort(key=lambda x: x[1]['minut'])
        out.append('⏳ В пути: ' + '; '.join(f'{k} — {e["tekst"]}' for k, e in v_puti[:MAKS_V_PUTI]) + (f'; ещё {len(v_puti) - MAKS_V_PUTI}' if len(v_puti) > MAKS_V_PUTI else ''))
    if gotovo:
        out.append(f"✅ На основном: {len(gotovo)} (" + ', '.join(gotovo[-3:]) + ')')
    return out


def zapisat(zh, now=None, f=None, put=None, **kw):
    """Блок → файл для сводки AD2 (атомарно). AD2_BEZ_SETI=1 — ничего не пишет (проверки). → список строк."""
    now = now or DS.seichas()
    out = stroki(zh, now, f or fakty(now=now, **kw))
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return out
    p = os.path.expanduser(put or os.environ.get('AD2_DOSTAVKA_SVODKA') or PUT_BLOKA)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.tmp', 'w', encoding='utf-8') as o:
        json.dump(dict(vremya=now.isoformat(timespec='seconds'), stroki=out), o, ensure_ascii=False)
    os.replace(p + '.tmp', p)
    return out


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ['pokazat'])[0]
    zh = DS.Zhurnal()
    now = DS.seichas()
    stend = DS.stend_tekushchij()
    DS.obnovit(zh, now=now, stend=stend, trevogi=False)               # свежие факты в журнал; тревоги директору — не наше дело и записью «сообщено» не гасятся
    out = (zapisat if cmd == 'zapisat' else lambda z, n, **kw: stroki(z, n, fakty(now=n, **kw)))(zh, now, stend=stend)
    print('\n'.join(out) or '(сдач за 48 ч нет)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
