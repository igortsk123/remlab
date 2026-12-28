#!/usr/bin/env python3
"""ЗАЩИТА СДАННЫХ КОММИТОВ: закрепление ссылкой, поиск SHA в копиях, инвентаризация недоставленного (Z172-n4, план Astra по CI/CD 28.12, критические пункты 1–2; пример — 8 коммитов Z144 потеряны).

ЗАЧЕМ. Журнал сдач и сторож (`dostavka_storozh.py`, Z150-n5) отвечают на вопрос «дошло ли»; а Z144 пропала иначе: коммиты жили ТОЛЬКО в рабочей копии (detached HEAD), копию убрали — коммитов нет.
Здесь то, чего у сторожа нет и без чего он слеп:
  • закрепление  `refs/remlab/sdacha/<Z>-<sha12>` в основном репо (общий для всех git worktree): коммит не съест gc и он не пропадёт вместе с копией; ставится при регистрации сдачи;
  • поиск SHA   сначала основной репо, потом отдельные клоны из `~/remlab-wt`; короткий SHA → полный; не нашёлся нигде — запись «SHA не найден» и тревога (раньше такая строка молча пропадала);
  • инвентаризация  все копии и ветки, чьи коммиты не в origin/main и не имеют эквивалента по patch-id (`git cherry`); с `--zakrepit` — закрепить и завести в журнал сторожа с пометкой `inventar`
    (пометка гасит тревоги: это перечень «что лежит», а не сдачи; настоящая строка READY с тем же SHA снимает пометку).
Копии не меняются (git status только читает), удаления нет: пишется лишь `git update-ref` и запись в журнал сторожа. Журнал один — `dostavka_storozh.Zhurnal` (второго нет).

  sdachi.py inventar [--zakrepit] [--dni N]   что не доставлено; N — только коммиты не старше N суток (старые пробы и слияния без этого заливают список: 718 хвостов)
  sdachi.py zakrepit Z SHA                     закрепить один коммит вручную
Тесты — tools/ops/tests/test_sdachi.py."""
import argparse
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vetka as _vetka  # noqa: E402  (Z172-n5: целевая ветка — REMLAB_VETKA, по умолчанию main)
from datetime import datetime, timezone

REPO = '~/igor/remlab'
WT_KORNI = '~/remlab-wt'
REF = 'refs/remlab/sdacha/'

RX_SDACHA = re.compile(r'\b(?:ГОТОВО|READY)\b', re.I)
RX_SHA = re.compile(r'\bSHA\b[\s:=`\'"(]*([0-9a-f]{7,40})(?![0-9a-zA-Z])', re.I)
RX_SHA_PROSTO = re.compile(r'(?<![0-9A-Za-z_./-])([0-9a-f]{8,40})(?![0-9A-Za-z_-])')
RX_Z = re.compile(r'(?<![A-Za-zА-Яа-я0-9])Z(\d+[а-я]?)(?![A-Za-z0-9])')
RX_KTO = re.compile(r'^\s*\[[^\]]*\]\s*([A-Za-zА-Яа-я][\w.-]{0,15})')


def sha_iz_stroki(s):
    """Строка сдачи: слово ГОТОВО/READY и «SHA <hex 7–40>» → список SHA (нижний регистр, без повторов); иначе []. Именно такой SHA названо сдачей: не найден — тревога."""
    if not RX_SDACHA.search(s or ''):
        return []
    out = []
    for m in RX_SHA.finditer(s):
        v = m.group(1).lower()
        if v not in out:
            out.append(v)
    return out


def sha_pohozhie(s):
    """Строка сдачи без слова SHA: «READY 5c14f1b3e5d0» — hex 8–40 знаков с цифрой и буквой (как читает сторож). Не найден — молча (мало ли что похоже на SHA)."""
    if not RX_SDACHA.search(s or ''):
        return []
    return [h for h in RX_SHA_PROSTO.findall(s) if re.search(r'[a-f]', h) and re.search(r'\d', h)]


def z_iz_stroki(s):
    m = RX_Z.search(s or '')
    return 'Z' + m.group(1) if m else None


def kto_iz_stroki(s):
    m = RX_KTO.match(s or '')
    return m.group(1) if m else ''


def imya_ssylki(z, full):
    """Часть имени ссылки: Z без пробелов и символов, запрещённых в именах ссылок git."""
    z = re.sub(r'[^A-Za-z0-9._-]+', '_', z or '').strip('._-') or 'bezZ'
    return f'{REF}{z}-{full[:12]}'


class Sdachi:
    """repo — основной репозиторий (общий для всех git worktree); wt_korni — где искать отдельные клоны; run — подмена subprocess.run для тестов."""

    def __init__(self, repo=None, wt_korni=None, run=subprocess.run):
        self.repo = os.path.expanduser(repo or REPO)
        self.wt_korni = os.path.expanduser(wt_korni or os.environ.get('SDACHI_WT') or WT_KORNI)       # SDACHI_WT — подмена для тестов (иначе обходили бы живые копии)
        self.run = run

    def git(self, args, cwd=None, timeout=120):
        r = self.run(['git', '-C', cwd or self.repo, *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or '').strip()

    def razreshit(self, sha):
        """Короткий/полный SHA → (полный, откуда) | None. Сначала основной репо (в нём лежат и коммиты всех git worktree), потом отдельные клоны из `wt_korni`; неоднозначный — как не найденный."""
        sha = (sha or '').strip().lower()
        if not re.fullmatch(r'[0-9a-f]{7,40}', sha):
            return None
        rc, out = self.git(['rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}'])
        if rc == 0 and re.fullmatch(r'[0-9a-f]{40}', out):
            return out, self.repo
        try:
            imena = sorted(os.listdir(self.wt_korni))
        except OSError:
            imena = []
        for n in imena:
            p = os.path.join(self.wt_korni, n)
            if not os.path.isdir(p):
                continue
            rc, out = self.git(['rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}'], cwd=p)
            if rc == 0 and re.fullmatch(r'[0-9a-f]{40}', out):
                return out, p
        return None

    def kopii(self):
        """git worktree list → [{path, head, branch}]."""
        rc, out = self.git(['worktree', 'list', '--porcelain'])
        res, cur = [], {}
        for ln in (out.splitlines() + ['']) if rc == 0 else []:
            if not ln.strip():
                if cur.get('path'):
                    res.append(cur)
                cur = {}
            elif ln.startswith('worktree '):
                cur['path'] = ln[9:]
            elif ln.startswith('HEAD '):
                cur['head'] = ln[5:]
            elif ln.startswith('branch '):
                cur['branch'] = ln[7:].replace('refs/heads/', '')
        return res

    def kopiya_dlya(self, full):
        for k in self.kopii():
            if k.get('head') == full:
                return k['path']
        return ''

    def zakrepit(self, full, z, otkuda=None):
        """Ссылка refs/remlab/sdacha/<Z>-<sha12> → полный SHA. → имя ссылки | '' (не вышло: коммит только в отдельной копии и дотянуться нельзя). Повтор безвреден."""
        ref = imya_ssylki(z, full)
        if self.git(['cat-file', '-e', f'{full}^{{commit}}'])[0] != 0 and otkuda and otkuda != self.repo:
            self.git(['fetch', '-q', otkuda, full], timeout=300)
        if self.git(['update-ref', ref, full])[0] != 0:
            return ''
        return ref

    def ne_v_main(self, full, osnova=None):
        """Сколько коммитов от `full` ещё не в основе (git cherry: «+» — нет ни коммита, ни эквивалента по patch-id). None — git не ответил."""
        rc, out = self.git(['cherry', osnova or _vetka.origin(), full])
        if rc != 0:
            return None
        return sum(1 for ln in out.splitlines() if ln.startswith('+'))

    # ── инвентаризация ──
    def vershiny(self):
        """Концы всех копий и веток: {sha: {'imena': [...], 'wt': [...]}}; origin/main, origin/HEAD и refs/remlab/* не берём."""
        res = {}
        for k in self.kopii():
            h = k.get('head')
            if h:
                d = res.setdefault(h, dict(imena=[], wt=[]))
                d['wt'].append(k['path'])
                if k.get('branch'):
                    d['imena'].append(k['branch'])
        rc, out = self.git(['for-each-ref', '--format=%(objectname) %(refname:short)', 'refs/heads', 'refs/remotes'])
        for ln in out.splitlines() if rc == 0 else []:
            h, _, n = ln.partition(' ')
            if n in (_vetka.origin(), 'origin/main', 'origin/HEAD', 'origin'):
                continue
            d = res.setdefault(h, dict(imena=[], wt=[]))
            if n not in d['imena']:
                d['imena'].append(n)
        return res

    def inventar(self, zakrepit=False, dni=None, zh=None, nova=None):
        """Концы, которых нет в origin/main (и нет эквивалента по patch-id): [{tip, imena, wt, novyh, z, tema, ct, zakrepleno, v_zhurnale, gryazno}], новые сверху.
        С `zakrepit` — ссылка и (если дан журнал сторожа `zh` и построитель записи `nova(z, sha, ready_iso, **поля)`) запись с пометкой `inventar`. `dni` — только коммиты не старше N суток."""
        otsech = int(datetime.now(timezone.utc).timestamp()) - dni * 86400 if dni else 0
        v_zhurnale = set(zh.chitat()) if zh else set()
        itog = []
        for tip, d in sorted(self.vershiny().items(), key=lambda kv: kv[1]['imena']):
            rc, n = self.git(['rev-list', '--count', f'{_vetka.origin()}..{tip}'])
            if rc != 0 or n == '0':
                continue
            rc, ct = self.git(['log', '-1', '--format=%ct', tip])
            ct = int(ct) if rc == 0 and ct.isdigit() else 0
            if ct < otsech:
                continue
            novyh = self.ne_v_main(tip)
            if novyh == 0:
                continue
            rc, tema = self.git(['log', '-1', '--format=%s', tip])
            gr = []
            for p in d['wt']:
                rc, st = self.git(['status', '--porcelain'], cwd=p)
                if rc == 0 and st:
                    gr.append(p)
            rc, pin = self.git(['for-each-ref', '--contains', tip, '--format=%(refname)', REF.rstrip('/')])
            z = z_iz_stroki(tema) or next((z_iz_stroki(i) for i in d['imena'] if z_iz_stroki(i)), None) or ''
            if not z:
                m = re.search(r'(?:^|[-_/])z(\d+)', ' '.join(d['imena']), re.I)
                z = f'Z{m.group(1)}' if m else ''
            e = dict(tip=tip, imena=d['imena'], wt=d['wt'], novyh=novyh, z=z, tema=tema[:120], ct=ct, zakrepleno=bool(pin.strip()) if rc == 0 else False,
                     v_zhurnale=tip in v_zhurnale, gryazno=gr)
            if zakrepit:
                if not e['zakrepleno']:
                    e['ref'] = self.zakrepit(tip, z or 'bezZ')
                    e['zakrepleno'] = bool(e['ref'])
                if zh is not None and nova is not None and not e['v_zhurnale']:
                    zapis = nova(z or '?', tip, datetime.fromtimestamp(ct or 0, timezone.utc).isoformat(), pometka='inventar', ref=e.get('ref', ''), wt=d['wt'][0] if d['wt'] else '',
                                 tema=tema[:120])
                    zh.pravit(lambda zz, k=tip, v=zapis: zz.setdefault(k, v))
                    e['v_zhurnale'] = True
            itog.append(e)
        itog.sort(key=lambda e: -e['ct'])
        return itog


def main(argv=None, out=None):
    out = out or sys.stdout
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = a.add_subparsers(dest='cmd', required=True)
    i = sub.add_parser('inventar'); i.add_argument('--zakrepit', action='store_true'); i.add_argument('--dni', type=int, default=0, help='только коммиты не старше N суток (0 — все)')
    z = sub.add_parser('zakrepit'); z.add_argument('z'); z.add_argument('sha')
    x = a.parse_args(argv)
    S = Sdachi()
    if x.cmd == 'inventar':
        import dostavka_storozh as DZ
        res = S.inventar(x.zakrepit, x.dni or None, DZ.Zhurnal() if x.zakrepit else None, DZ.nova_zapis)
        for e in res:
            print(f"{datetime.fromtimestamp(e['ct'], timezone.utc):%m-%d %H:%M} {e['z'] or '—':<7} {e['tip'][:12]} +{e['novyh']:<3} {'закреплён' if e['zakrepleno'] else 'НЕ ЗАКРЕПЛЁН':<13} "
                  f"{','.join(e['imena'])[:40]} {('грязно: ' + ' '.join(os.path.basename(p) for p in e['gryazno'])) if e['gryazno'] else ''} {e['tema'][:60]}", file=out)
        print(f'не доставлено в {_vetka.origin()}: {len(res)}', file=out)
        return 0
    if x.cmd == 'zakrepit':
        nashli = S.razreshit(x.sha)
        if not nashli:
            print('SHA не найден ни в репо, ни в копиях', file=out)
            return 3
        ref = S.zakrepit(nashli[0], x.z, nashli[1])
        print(ref or 'не закреплён', file=out)
        return 0 if ref else 3
    return 2


if __name__ == '__main__':
    sys.exit(main())
