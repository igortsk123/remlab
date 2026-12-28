#!/usr/bin/env python3
"""СТОРОЖ ДОСТАВКИ: «готово» (READY) должно дойти до main и до стенда — иначе тревога (Z150-n5; повод: Z144 «Админ» — READY 26.12 19:09, в main не попало, потеряли при смене директора; план Astra разд. 3).

Что делает. Читает строки READY/ГОТОВО с SHA из `~/remlab-logs/T-*/hod*.txt` (то же, откуда мост most_hod.py берёт ХОД) и ведёт ПОСТОЯННУЮ запись на каждую сдачу
(`DOSTAVKA_ZHURNAL`, по умолчанию `~/.local/state/remlab/dostavka.json`; запись атомарная, под flock; переживает перезапуск и смену директора — файл один, не в памяти):

  Z → sha (сданный) → sha_posle (после rebase очереди) → в main? → ci → digest → стенд (SHA работающей версии) → одобрение владельца → прод

«Доставлено на тест» = SHA работающего стенда содержит сданный коммит (`stend_sha` ⊇ sha), а не push и не READY. Заголовок коммита доставкой не считается
(старый ochered-shablon.sh сверял заголовок: другой коммит с таким же заголовком давал «В MAIN» — ложь; теперь только `merge-base --is-ancestor` или равенство патча в `git cherry`).

Тревоги (пороги — константы ниже, Astra: 5 / 15 / сразу / 15):
  • READY без записи очереди пушей и без пометки дольше 5 мин            → «не поставлено в очередь»
  • сдача без решения (в очереди/не в main) дольше 15 мин                  → напоминание
  • очередь: konflikt / ne_chist / ne_proshel                              → сразу
  • в main, а на стенде нет дольше 15 мин (SHA стенда известен)           → тревога
  • READY старше 2 ч не в main без «заменён/отказ»                         → строка обхода «❗ готово, но не в main: N (SHA · Z · часов)»
Повторы одной и той же тревоги — не чаще раза в 3 ч (`soobshcheno`), смена состояния (новый SHA/статус) сообщается сразу.

Пометка «заменён/отказ» ставится рукой: `dostavka_storozh.py pomet SHA zamenen|otkaz [чем/почему]`, либо словом «заменён»/«отказ»/«ОТОЗВАН» в самой строке READY. Ничего не удаляет и не двигает.

  dostavka_storozh.py obnovit [--korni ПАПКА…]   пройти hod, обновить журнал, напечатать новые тревоги (для будильника)
  dostavka_storozh.py stroka                     одна строка для обхода директора («❗ готово, но не в main: …») или пусто
  dostavka_storozh.py status                     таблица журнала
  dostavka_storozh.py pomet SHA zamenen|otkaz [текст]

Тесты — tools/direktor/tests/test_dostavka_storozh.py (или tools/ops/tests). Это не деплой и не push: только чтение git/hod и запись своего журнала."""
import argparse
import fcntl
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vetka as _vetka  # noqa: E402  (Z172-n5: целевая ветка — REMLAB_VETKA, по умолчанию main)

PUT = '~/.local/state/remlab/dostavka.json'
REPO = '~/igor/remlab'
KORNI = ['~/remlab-logs']
OCHERED = '~/.local/state/remlab/push-ochered.json'
STEND_STATE = '/mnt/test-sreda/stend/state'                  # папка состояния стенда (applied.json, last_result.json, zelenyj/) — читается без docker
BEZ_OCHEREDI_MIN = 5
BEZ_RESHENIYA_MIN = 15
STEND_MIN = 15
POTERYANO_CH = 2
POVTOR_CH = 3
S_DATY = (12, 20)                                           # просматривать hod с 20.12

RX_DATA = re.compile(r'^\w{3} (\d\d)\.(\d\d) (\d\d:\d\d) ')
RX_SHA = re.compile(r'(?<![0-9A-Za-z_./-])([0-9a-f]{8,40})(?![0-9A-Za-z_-])')
RX_READY = re.compile(r'READY|ГОТОВО|ГОТОВ\b')
RX_Z = re.compile(r'\bZ\d+(?:-n\d+)?|\bT-2026\d{4}-[\w-]+')
RX40 = re.compile(r'[0-9a-f]{40}')
RX_NET = re.compile(r'заменён|заменен|отказ|ОТОЗВАН|отозван', re.I)


def seichas():
    return datetime.now(timezone.utc)


def _git(repo, *a, run=subprocess.run):
    return run(['git', '-C', os.path.expanduser(repo), *a], capture_output=True, text=True, timeout=120)


def v_main(repo, sha, run=subprocess.run):
    """True — сданный коммит достижим из целевой ветки (origin/main; REMLAB_VETKA — иная) ИЛИ каждый его патч в ней есть (git cherry: все строки «-»). Заголовок не смотрим."""
    if _git(repo, 'merge-base', '--is-ancestor', sha, _vetka.origin(), run=run).returncode == 0:
        return True
    ch = _git(repo, 'cherry', _vetka.origin(), sha, run=run)
    stroki = [x for x in (ch.stdout or '').splitlines() if x.strip()]
    return ch.returncode == 0 and bool(stroki) and all(x.startswith('-') for x in stroki)


def stend_soderzhit(repo, sha, stend, run=subprocess.run):
    """True/False — работающая версия стенда (SHA) содержит коммит; None — SHA стенда не известен (не тревога)."""
    if not stend:
        return None
    return _git(repo, 'merge-base', '--is-ancestor', sha, stend, run=run).returncode == 0


def chitat_hod(korni, dni_s=S_DATY, god=2026):
    """→ [(время строки UTC, файл, строка, [полные SHA], Z)] только строки READY/ГОТОВО с SHA-подобными словами."""
    out = []
    fs = []
    for k in korni:
        fs += glob.glob(os.path.join(os.path.expanduser(k), 'T-2026*', 'hod*.txt'))
    for f in sorted(set(os.path.realpath(x) for x in fs)):
        try:
            tekst = open(f, encoding='utf-8', errors='replace').read().splitlines()
        except OSError:
            continue
        for ln in tekst:
            m = RX_DATA.match(ln)
            if not m or (int(m[2]), int(m[1])) < dni_s or not RX_READY.search(ln):
                continue
            hh, mm = m[3].split(':')
            t = datetime(god, int(m[2]), int(m[1]), int(hh), int(mm), tzinfo=timezone.utc)
            z = RX_Z.search(ln)
            shas = [h for h in RX_SHA.findall(ln) if re.search(r'[a-f]', h) and re.search(r'\d', h)]
            if shas:
                out.append((t, f, ln.strip(), shas, z[0] if z else '?'))
    return out


class Zhurnal:
    def __init__(self, put=None):
        self.put = os.path.expanduser(put or os.environ.get('DOSTAVKA_ZHURNAL') or PUT)
        os.makedirs(os.path.dirname(self.put), exist_ok=True)

    def chitat(self):
        try:
            with open(self.put, encoding='utf-8') as f:
                d = json.load(f)
            return d['zapisi'] if isinstance(d, dict) and isinstance(d.get('zapisi'), dict) else {}
        except (OSError, ValueError, KeyError):
            return {}

    def pravit(self, f):
        with open(self.put + '.lock', 'a') as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            zz = self.chitat()
            r = f(zz)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.put), prefix='.dz-')
            with os.fdopen(fd, 'w', encoding='utf-8') as o:
                json.dump(dict(v=1, zapisi=zz), o, ensure_ascii=False, indent=1)
            os.replace(tmp, self.put)
            return r


def zapisi_ocheredi(put=None):
    """sha и sha_posle из очереди пушей (push_ochered.py) → {sha: (статус, причина)}; нет файла — пусто."""
    try:
        d = json.load(open(os.path.expanduser(put or os.environ.get('PUSH_OCHERED') or OCHERED), encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    r = {}
    for z in d.get('zapisi', []) if isinstance(d, dict) else []:
        for k in ('sha', 'sha_posle'):
            if z.get(k):
                r[z[k]] = (z.get('status', ''), z.get('prichina', ''))
    return r


def stend_iz_otveta(repo=REPO, run=subprocess.run):
    """Версия работающего стенда — из ЕГО ответа: infra/test-env/stend.sh zdorove → JSON /api/health → version (так узнаёт выпуск test_env_update.py). Нет ответа/не JSON/нет SHA → None (не «версия старая»)."""
    sh = os.path.join(os.path.expanduser(repo), 'infra/test-env/stend.sh')
    if not os.path.exists(sh):
        return None
    try:
        r = run(['bash', sh, 'zdorove'], capture_output=True, text=True, timeout=60)
        t = r.stdout or ''
        d = json.loads(t[t.index('{'):t.rindex('}') + 1])
        ver = str(d.get('version', '')).strip()
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None
    return ver if re.fullmatch(r'[0-9a-f]{8,40}', ver) else None


def papka_stenda(papka=None):
    return os.path.expanduser(papka or os.environ.get('DOSTAVKA_STEND_STATE') or STEND_STATE)


def sostoyanie_stenda(papka=None):
    """`state/applied.json` стенда (ставит test_env_update.py после выкладки версии) → {sha, at, image} | None. Читается без docker: когда стенд не отвечает (нет сокета), версия всё равно известна."""
    try:
        d = json.load(open(os.path.join(papka_stenda(papka), 'applied.json'), encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and re.fullmatch(r'[0-9a-f]{40}', str(d.get('sha', ''))) else None


def stend_tekushchij(repo=REPO, run=subprocess.run):
    """Версия стенда: ответ стенда → `applied.json` (что выложено на стенд) → файл `chitat_stend`; все молчат — None."""
    return stend_iz_otveta(repo, run) or (sostoyanie_stenda() or {}).get('sha') or chitat_stend()


def chitat_stend(put=None):
    """SHA работающей версии стенда — из файла, который пишет выкладка стенда (`DOSTAVKA_STEND`, по умолчанию ~/.local/state/remlab/stend-sha); нет файла — None (тревога «не на стенде» молчит, в журнале «не известно»)."""
    try:
        s = open(os.path.expanduser(put or os.environ.get('DOSTAVKA_STEND') or '~/.local/state/remlab/stend-sha'), encoding='utf-8').read().strip()
    except OSError:
        return None
    return s if re.fullmatch(r'[0-9a-f]{8,40}', s) else None


def nomera_ocheredi(put=None):
    """{sha и sha_posle: №} — место среди ждущих записей очереди пушей (1 — первая; в файле по порядку; ушедшие/остановленные номера не имеют)."""
    try:
        d = json.load(open(os.path.expanduser(put or os.environ.get('PUSH_OCHERED') or OCHERED), encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    r, n = {}, 0
    for z in d.get('zapisi', []) if isinstance(d, dict) else []:
        if z.get('status') in ('zhdet', 'v_rabote', 'zhdet_ci', 'nagruzka'):
            n += 1
            for k in ('sha', 'sha_posle'):
                if z.get(k):
                    r[z[k]] = n
    return r


def _otpr(otpr, msg):
    """True — НЕ доставлено (вернулась причина или исключение): запись тревоги не запоминаем."""
    try:
        return bool(otpr(msg))
    except Exception:  # noqa: BLE001
        return True


def stop(zh, sha, tekst, now=None):
    """Очередь остановилась (отказ API, конфликт, красный CI, не в main): строка в журнал — её увидит сторож и скажет директору, а не «очередь готова»."""
    now = now or seichas()

    def f(zz):
        k = sha if RX40.fullmatch(sha or '') else 'ochered'
        zp = zz.setdefault(k, dict(z='?', sha=k, ready=now.isoformat(), pometka='', ci='', digest='', stend='', odobrenie='', prod='', soobshcheno={}))
        zp['stop'], zp['stop_ts'] = tekst[:240], now.isoformat()
        zp['soobshcheno'].pop('stop', None)
        return k
    return zh.pravit(f)


def _prefiks(sha, slovar):
    return next((v for k, v in slovar.items() if k.startswith(sha) or sha.startswith(k)), None)


def nova_zapis(z, sha, ready, **extra):
    """Пустая запись журнала на одну сдачу (одно место: сторож и инвентаризация `sdachi.py` заводят записи одинаково)."""
    return {**dict(z=z, sha=sha, ready=ready, pometka='', ci='', digest='', stend='', odobrenie='', prod='', soobshcheno={}), **extra}


def _razreshit(repo, h, run):
    """Сданный SHA → (полный, ссылка-закрепление) | (None, ''). Сначала репо, потом отдельные копии ~/remlab-wt; найден — закрепляется ссылкой refs/remlab/sdacha/* (sdachi.py; сбой модуля — как «не нашёл»)."""
    try:
        from sdachi import Sdachi
        S = Sdachi(repo=repo, run=run)
        nashli = S.razreshit(h)
        return (nashli[0], nashli[1]) if nashli else (None, '')
    except Exception:  # noqa: BLE001
        return None, ''


def _zakrepit(repo, full, z, otkuda, run):
    try:
        from sdachi import Sdachi
        return Sdachi(repo=repo, run=run).zakrepit(full, z, otkuda)
    except Exception:  # noqa: BLE001
        return ''


def _soobshit(zp, kinds, now, otpr, novye):
    """Тревоги записи → директору: повтор той же — не чаще POVTOR_CH; не ушла (otpr вернул причину/упал) — не запоминается, пойдёт на следующем проходе."""
    for kod, msg in kinds:
        posl = zp['soobshcheno'].get(kod)
        if posl and now - datetime.fromisoformat(posl) < timedelta(hours=POVTOR_CH):
            continue
        if otpr is not None:
            try:
                if otpr(msg):
                    continue
            except Exception:  # noqa: BLE001
                continue
        zp['soobshcheno'][kod] = now.isoformat()
        novye.append(msg)


def obnovit(zh, korni=None, repo=REPO, now=None, run=subprocess.run, ochered=None, stend=None, hod=None, otpr=None, trevogi=True, nomera=None):
    """Один проход: hod → журнал; считает состояния. → список тревог, ДОСТАВЛЕННЫХ директору (без повторов раньше POVTOR_CH).
    otpr(msg) → '' — вставлено, иначе причина: тревога, которую не удалось отправить, НЕ запоминается и уйдёт на следующем проходе (отказ API/окна не теряет запись). Без otpr — только вернуть список."""
    now = now or seichas()
    och = ochered if ochered is not None else zapisi_ocheredi()
    nom = nomera if nomera is not None else (nomera_ocheredi() if ochered is None else {})
    sobytiya = hod if hod is not None else chitat_hod(korni or KORNI)
    stend = stend or stend_tekushchij(repo, run)
    novye = []

    def f(zz):
        for t, _f, ln, shas, z in sobytiya:
            for h in shas:
                r = _git(repo, 'rev-parse', '--verify', '-q', h + '^{commit}', run=run)
                otkuda = repo
                if r.returncode == 0:
                    sha = r.stdout.strip()
                else:                                                    # в основном репо нет: ищем в отдельных копиях; нет нигде — запись «не найден» и тревога (раньше строка молча терялась)
                    sha, otkuda = _razreshit(repo, h, run)
                    if not sha:
                        zz.setdefault('?' + h[:12], nova_zapis(z, h, t.isoformat(), ne_najden=True))
                        continue
                    zz.pop('?' + h[:12], None)
                zp = zz.setdefault(sha, nova_zapis(z, sha, t.isoformat()))
                if zp['pometka'] == 'inventar':                          # перечень «что лежит» стал настоящей сдачей: пометку снимаем, отсчёт — от строки READY
                    zp.update(pometka='', z=z, ready=t.isoformat(), soobshcheno={})
                if not zp.get('ref'):                                    # закрепление ссылкой: коммит не пропадёт вместе с рабочей копией и не съест gc (Z144 жила только в копии)
                    zp['ref'] = _zakrepit(repo, sha, z, otkuda, run)
                if RX_NET.search(ln) and not zp['pometka']:
                    zp['pometka'] = 'zamenen' if re.search(r'замен', ln, re.I) else 'otkaz'
        for sha, zp in zz.items():
            t = datetime.fromisoformat(zp['ready'])
            vozrast = now - t
            if zp.get('ne_najden'):                                       # SHA назван сдачей, а коммита нет ни в репо, ни в копиях: пропал или опечатка — сразу видно, не молчим
                kinds = []
                if not zp['pometka'] and vozrast > timedelta(minutes=BEZ_OCHEREDI_MIN):
                    kinds.append(('ne-najden', f"❗ сдача {zp['z']}: коммита {zp['sha'][:12]} нет ни в репо, ни в копиях remlab-wt — пропал или опечатка в SHA; {vozrast.total_seconds() / 3600:.1f} ч"))
                _soobshit(zp, kinds, now, otpr, novye)
                continue
            if not RX40.fullmatch(sha):                                   # запись «стоп очереди» без SHA
                if not trevogi:
                    continue
                if zp.get('stop') and now - datetime.fromisoformat(zp['stop_ts']) > timedelta(0):
                    posl = zp['soobshcheno'].get('stop')
                    if not posl or now - datetime.fromisoformat(posl) >= timedelta(hours=POVTOR_CH):
                        msg = f"❗ очередь пушей остановлена: {zp['stop']}"[:260]
                        if otpr is None or not _otpr(otpr, msg):
                            zp['soobshcheno']['stop'] = now.isoformat()
                            novye.append(msg)
                continue
            zp['v_main'] = v_main(repo, sha, run=run)
            if zp['v_main'] and not zp.get('main_ts'):
                zp['main_ts'] = now.isoformat()                            # когда сторож впервые увидел сдачу в main: от него считаются 15 мин «появился на стенде»
            oc = _prefiks(sha, och)
            zp['ochered'] = oc[0] if oc else ''
            zp['och_prichina'] = oc[1] if oc else ''
            zp['och_nomer'] = _prefiks(sha, nom) or 0
            sv = stend_soderzhit(repo, sha, stend, run=run) if zp['v_main'] else None
            zp['na_stende'] = sv
            if sv:
                zp['stend'], zp['stend_ts'] = stend, zp.get('stend_ts') or now.isoformat()
            if not trevogi or zp['pometka'] or (zp['v_main'] and sv):                # trevogi=False — только свежие факты в журнал (блок сводки), ничего не отправляем и «сообщено» не ставим
                continue
            kinds = []
            if zp.get('stop') and not zp['v_main']:
                kinds.append(('stop', f"❗ очередь остановлена на {sha[:9]} · {zp['z']}: {zp['stop']}"[:260]))
            if zp['v_main']:                                              # в main, а на работающем стенде за 15 мин правка не появилась
                vm = now - datetime.fromisoformat(zp['main_ts'])
                if vm > timedelta(minutes=STEND_MIN) and vozrast < timedelta(hours=24):
                    if sv is False:
                        kinds.append(('stend', f"❗ в main, но не на стенде: {sha[:9]} · {zp['z']} · {vm.total_seconds() / 60:.0f} мин — стенд показывает {stend[:9]}"))
                    elif sv is None:
                        kinds.append(('stend-net-otveta', f"❗ стенд не отвечает — версия не проверена: {sha[:9]} · {zp['z']} · в main {vm.total_seconds() / 60:.0f} мин"))
            elif oc and oc[0] in ('konflikt', 'ne_chist', 'ne_proshel'):
                kinds.append(('oc-' + oc[0], f"❗ сдача не вошла: {sha[:9]} · {zp['z']} · очередь: {oc[0]} — {oc[1]}"[:260]))
            elif not oc and vozrast > timedelta(minutes=BEZ_OCHEREDI_MIN):
                kinds.append(('net-ocheredi', f"❗ READY без очереди пушей: {sha[:9]} · {zp['z']} · {vozrast.total_seconds() / 3600:.1f} ч — не поставлено, не в main"))
            elif vozrast > timedelta(minutes=BEZ_RESHENIYA_MIN):
                kinds.append(('bez-resheniya', f"⏳ сдача без решения: {sha[:9]} · {zp['z']} · {vozrast.total_seconds() / 3600:.1f} ч, очередь: {oc[0] if oc else '—'}"))
            if vozrast > timedelta(hours=POTERYANO_CH) and not zp['v_main']:
                kinds.append(('poteryano', f"❗ готово, но не в main: {sha[:9]} · {zp['z']} · {vozrast.total_seconds() / 3600:.0f} ч"))
            _soobshit(zp, kinds, now, otpr, novye)
        return None
    zh.pravit(f)
    return novye


def stroka_obhoda(zh, now=None):
    """«❗ готово, но не в main: N (SHA · Z · часов; …)» — READY старше 2 ч, не в main, без пометки «заменён/отказ»; пусто, если таких нет."""
    now = now or seichas()
    plokho = []
    for sha, zp in zh.chitat().items():
        if zp.get('pometka') or zp.get('v_main', True):
            continue
        ch = (now - datetime.fromisoformat(zp['ready'])).total_seconds() / 3600
        if ch >= POTERYANO_CH:
            plokho.append((ch, sha, zp['z']))
    if not plokho:
        return ''
    plokho.sort(reverse=True)
    return f'❗ готово, но не в main: {len(plokho)} (' + '; '.join(f'{s[:9]} · {z} · {c:.0f} ч' for c, s, z in plokho[:8]) + (' …' if len(plokho) > 8 else '') + ')'


def pomet(zh, sha, chto, tekst=''):
    def f(zz):
        for k, zp in zz.items():
            if k.startswith(sha):
                zp['pometka'] = chto
                zp['pomet_tekst'] = tekst[:200]
                return k
        return None
    return zh.pravit(f)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = a.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obnovit'); o.add_argument('--korni', nargs='*', default=None)
    sub.add_parser('stroka')
    sub.add_parser('status')
    sub.add_parser('svodka')
    st = sub.add_parser('stop'); st.add_argument('sha'); st.add_argument('tekst')
    p = sub.add_parser('pomet'); p.add_argument('sha'); p.add_argument('chto', choices=['zamenen', 'otkaz']); p.add_argument('tekst', nargs='?', default='')
    argv = ['svodka' if t == '--svodka' else t for t in (sys.argv[1:] if argv is None else argv)]
    x = a.parse_args(argv)
    zh = Zhurnal()
    if x.cmd == 'obnovit':
        print('\n'.join(obnovit(zh, x.korni)))
    elif x.cmd == 'stroka':
        obnovit(zh)
        print(stroka_obhoda(zh))
    elif x.cmd == 'svodka':
        sys.path.append(os.path.dirname(os.path.abspath(__file__)))
        import dostavka_svodka as DSV
        return DSV.main(['pokazat'])
    elif x.cmd == 'stop':
        print(stop(zh, x.sha, x.tekst))
    elif x.cmd == 'pomet':
        print(pomet(zh, x.sha, x.chto, x.tekst) or 'SHA нет в журнале')
    else:
        for sha, zp in sorted(zh.chitat().items(), key=lambda kv: kv[1]['ready']):
            print(f"{sha[:9]} {zp['z']:<10} {zp['ready'][5:16]} main={zp.get('v_main')} очередь={zp.get('ochered') or '—'} стенд={zp.get('na_stende')} {zp.get('pometka', '')}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
