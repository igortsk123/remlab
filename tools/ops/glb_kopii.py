"""Можно ли терять модель/кадр прогона (T-20261213-disk, условие приёмки директора к TG 2658).

.glb и .png в папках прогонов могут быть ЕДИНСТВЕННОЙ копией оплаченных моделей. Удалять можно, только если побайтно та же копия
останется в другом месте И путь не назван в konvejery.json (и файлах страницы из него), runtime-meshes.json, rules/*.json, plan-zadach.md.
Не прочитали источники названных путей — не удаляем ничего из этого."""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import stat
import time

HOME = os.path.expanduser('~')
REPO = os.path.join(HOME, 'igor', 'remlab')
LOGS = os.path.join(HOME, 'remlab-logs')
HDD = ('/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv')
SHA_FAJL = os.path.join(HOME, '.local', 'state', 'blok1-sha.json')     # посчитанные sha — чтобы следующий прогон не читал файлы заново
EXT = ('.glb', '.png')
POTOLOK_S = 240      # на поиск копий за весь прогон; не уложились — «слепо»: ничего из .glb/.png не удаляем и папок целиком не сносим


class _NeUspel(Exception):
    pass
_OBSHCHIE = None


def chitat(f: str) -> str:
    with open(f, encoding='utf-8', errors='ignore') as h:
        return h.read()


def konvejery_json() -> str:
    return os.path.join(REPO, 'tools', 'scout', 'konveyer', 'konvejery.json')


def korni() -> list:
    """Места-хранители — только там ищем вторую копию: конвейер 75, public и data репозитория, папки страницы конвейеров из konvejery.json
    (страницы, кэш моделей, их модели). Весь второй диск не обходим: такой обход занимал дольше всего прогона."""
    out = [os.path.join(k, 'konveyer-75') for k in (LOGS, *HDD)] + [os.path.join(REPO, 'public'), os.path.join(REPO, 'data')]
    try:
        k = json.loads(chitat(konvejery_json()))
        puti = [k.get('shtatnaya'), k.get('foto_mcp'), *k.get('kesh', []), *(m for kv in k.get('konvejery', []) for m in kv.get('modeli', []))]
    except (OSError, ValueError, TypeError, AttributeError):
        puti = []
    for p in puti:
        if not isinstance(p, str):
            continue
        p = HOME + p[1:] if p.startswith('~') else p
        if '*' in p:
            p = os.path.dirname(p.split('*')[0])
        if p not in ('', '/', '/mnt', '/mnt/hdd', HOME, LOGS, *HDD):
            out.append(p)
    return list(dict.fromkeys(out))


def puti_iz(text: str) -> list:
    """Пути (возможно с `*`) из текста: ~/…, $HOME/…, /home/pakar/…, /mnt/hdd/…"""
    out = []
    for m in re.finditer(r'(?:~|\$HOME|/home/pakar|/mnt/hdd)(?:/[^\s"\'`<>,;()|\\\[\]{}]+)+', text):
        p = m.group(0).rstrip('.:…/')
        for pref in ('~', '$HOME'):
            if p.startswith(pref):
                p = HOME + p[len(pref):]
        out.append(p)
    return out


def godnyj(p: str) -> bool:
    """Путь называет что-то конкретное: ниже общего корня, и первая папка не сплошная звёздочка (`T-*`)."""
    if p in (HOME, LOGS, '/mnt/hdd', *HDD):
        return False
    for k in (*HDD, LOGS):
        if p.startswith(k + '/'):
            pervaja = p[len(k) + 1:].split('/')[0]
            return '*' not in pervaja or len(pervaja.split('*')[0]) >= 8
    return p.startswith(('/mnt/hdd/remlab', REPO + '/', HOME + '/'))


def shablon(p: str) -> re.Pattern:
    r = re.escape(p).replace(r'\*\*/', '(?:.*/)?').replace(r'\*\*', '.*').replace(r'\*', '[^/]*').replace(r'\?', '[^/]')
    return re.compile(r + r'(?:/|$)')


def napisaniya(p: str) -> list:
    """Одна и та же папка пишется и через ~/remlab-logs, и через второй диск."""
    out = [p]
    for k in (LOGS, *HDD):
        if p.startswith(k + '/'):
            out += [d + p[len(k):] for d in (LOGS, *HDD) if d != k]
    return out


class Kopii:
    def __init__(self):
        self._razmery = None
        self._ssylki = None          # ({точный путь: источник}, [(шаблон со звёздочкой, источник)])
        self._hesh = None
        self._novye = 0
        self.ushlo = set()           # настоящие пути уже намеченных к удалению: копией не считаются
        self.slepoj = ''
        self.potolok = POTOLOK_S
        self.potracheno = 0.0
        self._start = None

    def _vremja(self) -> None:
        if self._start is not None and self.potracheno + time.monotonic() - self._start > self.potolok:
            raise _NeUspel

    def _s_potolkom(self, fn):
        """Выполнить кусок поиска в счёт общего потолка; не уложились — дальше «слепо» до конца прогона."""
        self._start = time.monotonic()
        try:
            self._vremja()
            return fn()
        except _NeUspel:
            self.slepoj = f'поиск копий не уложился в {self.potolok} с'
            return None
        finally:
            self.potracheno += time.monotonic() - self._start
            self._start = None

    def _istochniki(self) -> list:
        konv = konvejery_json()
        fs = [konv, os.path.join(REPO, '.memory_bank', 'plan-zadach.md')]            # без них не судим
        try:
            for p in puti_iz(chitat(konv)):
                if p.endswith(('.json', '.jsonl')):
                    fs += [f for f in glob.glob(p, recursive=True) if os.path.isfile(f)]   # файлы страницы: кадры, карточки, решения
        except OSError:
            pass
        rm = os.path.join(REPO, 'data', 'flat3d', 'runtime-meshes.json')
        return fs + ([rm] if os.path.exists(rm) else []) + sorted(glob.glob(REPO + '/tools/*/rules/*.json'))

    def ssylki(self) -> tuple:
        if self._ssylki is None:
            tochnye, maski, vidno = {}, [], set()
            for f in self._istochniki():
                self._vremja()
                try:
                    text = chitat(f)
                except OSError as e:
                    self.slepoj = f'не прочитан {f}: {e.strerror}'
                    continue
                for p in puti_iz(text):
                    if p not in vidno and godnyj(p):
                        vidno.add(p)
                        if '*' in p or '?' in p:
                            maski.append((shablon(p), os.path.basename(f)))
                        else:
                            tochnye[p] = os.path.basename(f)
            self._ssylki = (tochnye, maski)
        return self._ssylki

    def nazvan(self, p: str) -> str:
        tochnye, maski = self.ssylki()
        for s in napisaniya(p):
            d = s
            while len(d) > 1:                      # сам файл или любая папка над ним названы точно
                if d in tochnye:
                    return tochnye[d]
                d = os.path.dirname(d)
            for r, gde in maski:
                if r.match(s):
                    return gde
        return ''

    def _po_razmeru(self) -> dict:
        if self._razmery is None:
            razmery = {}                       # оборванный обход не запоминаем: по половине индекса не судят
            for k in korni():
                for r, dirs, files in os.walk(k):
                    self._vremja()
                    dirs[:] = [d for d in dirs if d not in ('node_modules', '.next') and not d.startswith(('venv', '.venv'))   # сами удаляются — не опора
                               and not os.path.exists(os.path.join(r, d, '.git'))]                                           # копии кода тоже
                    for n in files:
                        if n.lower().endswith(EXT):
                            p = os.path.join(r, n)
                            try:
                                st = os.lstat(p)
                            except OSError:
                                continue
                            if stat.S_ISREG(st.st_mode):
                                razmery.setdefault(st.st_size, []).append(p)
            self._razmery = razmery
        return self._razmery

    def _sha(self, p: str, st) -> str:
        if self._hesh is None:
            try:
                self._hesh = dict(json.loads(chitat(SHA_FAJL)))
            except (OSError, ValueError, TypeError):
                self._hesh = {}
        key = f'{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}'
        if key not in self._hesh:
            h = hashlib.sha256()
            with open(p, 'rb') as f:
                for b in iter(lambda: f.read(1 << 20), b''):
                    self._vremja()
                    h.update(b)
            self._hesh[key] = h.hexdigest()
            self._novye += 1
            if self._novye >= 100:                 # оборванный прогон не теряет посчитанное
                self.sohranit()
        return self._hesh[key]

    def sohranit(self) -> None:
        if not self._novye:
            return
        try:
            os.makedirs(os.path.dirname(SHA_FAJL), exist_ok=True)
            tmp = f'{SHA_FAJL}.{os.getpid()}'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self._hesh, f)
            os.replace(tmp, SHA_FAJL)
            self._novye = 0
        except OSError:
            pass                                   # нет места под кэш — просто посчитаем в следующий раз

    def kopija(self, p: str, ushlo: set) -> str:
        """Другой файл с теми же байтами, которого нет среди удаляемых (`ushlo` — настоящие пути); '' — нет."""
        try:
            st = os.lstat(p)
            for q in self._po_razmeru().get(st.st_size, []):
                if os.path.realpath(q) in ushlo:
                    continue
                try:
                    s = os.lstat(q)
                    if (s.st_dev, s.st_ino) != (st.st_dev, st.st_ino) and s.st_size == st.st_size and self._sha(q, s) == self._sha(p, st):
                        return q
                except OSError:
                    continue
        except OSError:
            pass
        return ''

    def reshenie(self, p: str, ushlo: set) -> tuple:
        """(удалять?, 'копия'|'названа'|'нет копии'|'слепо', где копия / кто называет)."""
        def sudim():
            ssylka = self.nazvan(p)
            if self.slepoj:
                return False, 'слепо', self.slepoj
            if ssylka:
                return False, 'названа', ssylka
            k = self.kopija(p, ushlo | {os.path.realpath(p)})
            return (True, 'копия', k) if k else (False, 'нет копии', '')
        r = None if self.slepoj else self._s_potolkom(sudim)
        return r or (False, 'слепо', self.slepoj)

    def poterya(self, folder: str) -> str:
        """Что пропадёт, если снести папку целиком: первый .glb/.png без копии снаружи или названный; '' — ничего."""
        def spisok():
            vse = set()
            for r, _, files in os.walk(folder):
                self._vremja()
                vse |= {os.path.realpath(os.path.join(r, n)) for n in files if n.lower().endswith(EXT)}
            return vse
        vse = None if self.slepoj else self._s_potolkom(spisok)
        if vse is None:
            return f'слепо: {self.slepoj}'
        for p in sorted(vse):
            if os.path.isfile(p):
                da, vid, gde = self.reshenie(p, vse)
                if not da:
                    return f'{vid} {gde}: {os.path.relpath(p, os.path.realpath(folder))}'
        return ''


def obshchie() -> Kopii:
    global _OBSHCHIE
    if _OBSHCHIE is None:
        _OBSHCHIE = Kopii()
    return _OBSHCHIE
