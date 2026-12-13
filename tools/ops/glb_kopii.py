"""Можно ли терять модель/кадр прогона (T-20261213-disk, условие приёмки директора к TG 2658).

.glb и .png в папках прогонов могут быть ЕДИНСТВЕННОЙ копией оплаченных моделей. Удалять можно, только если побайтно та же копия
останется в другом месте И путь не назван в konvejery.json (и файлах страницы из него), runtime-meshes.json, rules/*.json, plan-zadach.md.
Не прочитали источники названных путей — не удаляем ничего из этого."""
from __future__ import annotations

import glob
import hashlib
import os
import re
import stat

HOME = os.path.expanduser('~')
REPO = os.path.join(HOME, 'igor', 'remlab')
LOGS = os.path.join(HOME, 'remlab-logs')
HDD = ('/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv')
PROBY = '/mnt/hdd/remlab-proby-*'
EXT = ('.glb', '.png')
_OBSHCHIE = None


def korni() -> list:
    """Где ищем вторую копию."""
    return [LOGS, *HDD, *sorted(glob.glob(PROBY)), os.path.join(REPO, 'public'), os.path.join(REPO, 'data')]


def chitat(f: str) -> str:
    with open(f, encoding='utf-8', errors='ignore') as h:
        return h.read()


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
        self._ssylki = None
        self._hesh = {}
        self.slepoj = ''

    def _istochniki(self) -> list:
        konv = os.path.join(REPO, 'tools', 'scout', 'konveyer', 'konvejery.json')
        fs = [konv, os.path.join(REPO, '.memory_bank', 'plan-zadach.md')]            # без них не судим
        try:
            for p in puti_iz(chitat(konv)):
                if p.endswith(('.json', '.jsonl')):
                    fs += [f for f in glob.glob(p, recursive=True) if os.path.isfile(f)]   # файлы страницы: кадры, карточки, решения
        except OSError:
            pass
        rm = os.path.join(REPO, 'data', 'flat3d', 'runtime-meshes.json')
        return fs + ([rm] if os.path.exists(rm) else []) + sorted(glob.glob(REPO + '/tools/*/rules/*.json'))

    def ssylki(self) -> list:
        if self._ssylki is None:
            self._ssylki, vidno = [], set()
            for f in self._istochniki():
                try:
                    text = chitat(f)
                except OSError as e:
                    self.slepoj = f'не прочитан {f}: {e.strerror}'
                    continue
                for p in puti_iz(text):
                    if p not in vidno and godnyj(p):
                        vidno.add(p)
                        self._ssylki.append((shablon(p), os.path.basename(f)))
        return self._ssylki

    def nazvan(self, p: str) -> str:
        vse = self.ssylki()
        for s in napisaniya(p):
            for r, gde in vse:
                if r.match(s):
                    return gde
        return ''

    def _po_razmeru(self) -> dict:
        if self._razmery is None:
            self._razmery = {}
            for k in korni():
                for r, dirs, files in os.walk(k):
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
                                self._razmery.setdefault(st.st_size, []).append(p)
        return self._razmery

    def _sha(self, p: str, st) -> str:
        key = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        if key not in self._hesh:
            h = hashlib.sha256()
            with open(p, 'rb') as f:
                for b in iter(lambda: f.read(1 << 20), b''):
                    h.update(b)
            self._hesh[key] = h.hexdigest()
        return self._hesh[key]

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
        ssylka = self.nazvan(p)
        if self.slepoj:
            return False, 'слепо', self.slepoj
        if ssylka:
            return False, 'названа', ssylka
        k = self.kopija(p, ushlo | {os.path.realpath(p)})
        return (True, 'копия', k) if k else (False, 'нет копии', '')

    def poterya(self, folder: str) -> str:
        """Что пропадёт, если снести папку целиком: первый .glb/.png без копии снаружи или названный; '' — ничего."""
        vse = {os.path.realpath(os.path.join(r, n)) for r, _, files in os.walk(folder) for n in files if n.lower().endswith(EXT)}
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
