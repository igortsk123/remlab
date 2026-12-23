#!/usr/bin/env python3
"""Z101 Г5/Г2: служба-приёмщик /try на pakardev (`remlab-zhivoy-prinyat`, пользователь `remlab-zhivoy` — владелец папки указателя ZHIVOY).
Единственный, кто пишет указатель живого снимка /try. Раз в минуту (таймер), один проход под замком:

  0. забрать входящее с ворот — команда `zabrat` из конфига (rsync ограниченным ключом «только читать», как backup-pull.sh; входящего доступа на pakardev нет);
  1. восстановление: осталось намерение прошлого прохода (`<история>.nachato`, сбой между заменой указателя и записью итога) —
     указатель уже на цели → в историю «gotovo (восстановлено)» и строка в журнал ZHIVOY; нет → «sorvano» (nonce потрачен, нужна новая кнопка);
  2. откат без кнопки (❓ 40): файл-просьба в `zapros_otkat/` (директор пишет причину; снимок назвать нельзя) → цель — только
     непосредственный предшественник текущего выпуска из истории (`zhivoy_set.predshestvennik`: по цепочке нельзя, указатель должен стоять на последнем выпуске);
  3. включение по кнопке: решение ворот `vhod/zhivoy/*.json` (+ .sig) → подпись, срок, чат, nonce (`zhivoy_set.proverit_podpis`) →
     запись «тест /try зелёный» `vhod/try/<sha снимка>.json` (+ .sig) ключом стенда на тот же снимок и воркер (`zelenyj.proverit_try`) →
     `zhivoy_set vkl --zapis --podpis …` из неизменяемой копии (путь в конфиге) с путём снимка, --menyayu и --prompt-sha из записи теста.
Итог каждого действия — строка в защищённой истории (JSON-строки, читает `zhivoy_set.predshestvennik`) и уведомление владельцу
(`uvedomleniya/*.json` — уходит на ворота, бот выкладки шлёт владельцу).

  zhivoy_prinyat.py            # один проход (для таймера)
  zhivoy_prinyat.py --proba    # что бы сделал, ничего не пишет и не зовёт zhivoy_set с --zapis

Конфиг — один закреплённый файл KONFIG (root, на запись только владельцу; путей из аргументов и окружения не берёт):
  {"pointer", "journal", "voronka", "istoriya", "zamok", "vhod", "zapros_otkat", "uvedomleniya", "stend_allowed_signers",
   "zhivoy_set", "python", "zabrat": [argv] | null}
Коды: 0 проход прошёл (отказы по решениям — в истории и уведомлениях, не код) · 1 конфиг/замок/сбой."""
import argparse
import fcntl
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'infra', 'test-env'))
import zelenyj as ZL  # noqa: E402
import zhivoy as Z  # noqa: E402
import zhivoy_set as ZS  # noqa: E402

KONFIG = '/etc/remlab-zhivoy/prinyat.json'
KLYUCHI = ('pointer', 'journal', 'voronka', 'istoriya', 'zamok', 'vhod', 'zapros_otkat', 'uvedomleniya', 'stend_allowed_signers', 'zhivoy_set', 'python')


class Sboj(Exception):
    pass


def utc():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def konfig_chitat(put):
    try:
        k = json.loads(ZS._fajl_zamka(put, 'конфиг приёмщика').decode('utf-8'))
    except ZS.Zamok as e:
        raise Sboj(str(e)) from None
    except ValueError:
        raise Sboj('конфиг приёмщика — не JSON') from None
    net = [x for x in KLYUCHI if not isinstance(k.get(x), str) or not os.path.isabs(k[x])]
    if net:
        raise Sboj('в конфиге нет абсолютных путей: %s' % ', '.join(net))
    if k.get('zabrat') is not None and not (isinstance(k['zabrat'], list) and all(isinstance(x, str) for x in k['zabrat'])):
        raise Sboj('zabrat — список строк или null')
    return k


class Priyomshchik:
    def __init__(self, k, proba=False, run=subprocess.run):
        self.k, self.proba, self.run = k, proba, run
        self.namerenie = k['istoriya'] + '.nachato'
        self.skazano = []

    # --- история, уведомления ---
    def istoriya(self):
        try:
            return ZS.istoriya_chitat(self.k['istoriya']) if os.path.exists(self.k['istoriya']) else []
        except ZS.Zamok as e:
            raise Sboj(str(e)) from None

    def zapisat_itog(self, z, faza, **dop):
        z = dict(z, faza=faza, at=utc(), **dop)
        z['n'] = len(self.istoriya()) + 1
        self.skazat(z)
        if self.proba:
            return z
        with open(self.k['istoriya'], 'a', encoding='utf-8') as f:
            f.write(json.dumps(z, ensure_ascii=False, sort_keys=True) + '\n')
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(self.namerenie):
            os.unlink(self.namerenie)
        return z

    def skazat(self, z):
        dej = {'vkl': 'Включение /try по кнопке', 'otkat': 'Откат /try без кнопки'}[z['deystvie']]
        faza = {'gotovo': '✅ сделано', 'otkaz': '❗ отказ', 'sorvano': '❗ сорвано (сбой), указатель прежний', 'nachato': '⏳ начато'}[z['faza']]
        tekst = '%s — %s: снимок %s (sha256 %s…)%s%s' % (
            dej, faza, os.path.basename(str(z.get('snap'))), str(z.get('sha'))[:12],
            '; было %s' % os.path.basename(str(z.get('prev_snap'))) if z.get('prev_snap') else '',
            '; причина: %s' % z['prichina'] if z.get('prichina') else '')
        self.skazano.append(tekst)
        print(tekst)
        if self.proba:
            return
        os.makedirs(self.k['uvedomleniya'], exist_ok=True)
        p = os.path.join(self.k['uvedomleniya'], '%s-%s.json' % (time.strftime('%Y%m%d%H%M%S', time.gmtime()), z.get('nonce', 'x')))
        with open(p + '.tmp', 'w', encoding='utf-8') as f:
            json.dump({'ot': 'remlab-zhivoy-prinyat', 'tekst': tekst, 'at': utc()}, f, ensure_ascii=False)
        os.replace(p + '.tmp', p)

    def namerenie_zapisat(self, z):
        if self.proba:
            return
        with open(self.namerenie + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(z, f, ensure_ascii=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(self.namerenie + '.tmp', self.namerenie)

    def ukazatel(self):
        try:
            return Z.read_pointer(self.k['pointer'])
        except Z.ZhivoyError as e:
            raise Sboj('указатель не читается: %s' % e) from None

    def zhivoy_set(self, args):
        cmd = [self.k['python'], '-I', self.k['zhivoy_set']] + args + ['--pointer', self.k['pointer'], '--journal', self.k['journal'],
                                                                       '--voronka', self.k['voronka'], '--istoriya', self.k['istoriya']]
        if not self.proba:
            cmd.append('--zapis')
        r = self.run(cmd, capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL,
                     env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'})
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip().splitlines()

    # --- шаги ---
    def vosstanovit(self):
        if not os.path.exists(self.namerenie):
            return
        try:
            z = json.loads(Path(self.namerenie).read_text(encoding='utf-8'))
        except ValueError:
            raise Sboj('намерение %s не читается — разбор вручную' % self.namerenie) from None
        cur, sha = self.ukazatel()
        if (cur, sha) == (os.path.realpath(z['snap']), z['sha']):
            self.vosstanovleno(z, 'сбой прошлого прохода после замены указателя')
        else:
            self.zapisat_itog(z, 'sorvano', prichina='сбой прошлого прохода до замены указателя')

    def vosstanovleno(self, z, prichina):
        """указатель уже на цели, а zhivoy_set не дошёл до конца (журнал, вывод): итог «сделано» — иначе история разойдётся с указателем (С6)"""
        if not self.proba:
            try:
                with open(self.k['journal'], 'a', encoding='utf-8') as j:
                    j.write('- %s · ВОССТАНОВЛЕНО приёмщиком · %s · снимок %s · sha256(SHA256SUMS) %s · nonce %s (%s)\n'
                            % (utc(), {'vkl': 'ВКЛЮЧЕНИЕ', 'otkat': 'ОТКАТ'}[z['deystvie']], z['snap'], z['sha'], z.get('nonce'), prichina))
            except OSError as e:
                prichina += '; журнал не дописан: %s' % type(e).__name__
        self.zapisat_itog(z, 'gotovo', vosstanovleno=True, prichina=prichina)

    def otkaty(self):
        papka = self.k['zapros_otkat']
        if not os.path.isdir(papka):
            return
        byli = {z.get('zapros') for z in self.istoriya()}
        for imya in sorted(os.listdir(papka)):
            p = os.path.join(papka, imya)
            if imya in byli or imya.endswith('.tmp') or os.path.islink(p) or not os.path.isfile(p):
                continue
            prichina = ZS.odna_stroka(Path(p).read_text(encoding='utf-8', errors='replace'))[:300] or 'без причины'   # С7: не вписать строки в журнал
            cur, cur_sha = self.ukazatel()
            z = {'deystvie': 'otkat', 'nonce': secrets.token_hex(16), 'zapros': imya, 'prev_snap': cur, 'prev_sha': cur_sha, 'osnovanie': prichina}
            try:
                snap, sha = ZS.predshestvennik(self.k['istoriya'], self.k['pointer'])
            except ZS.Zamok as e:
                self.zapisat_itog(dict(z, snap=cur, sha=cur_sha), 'otkaz', prichina=str(e))
                continue
            z.update(snap=snap, sha=sha)
            self.namerenie_zapisat(z)
            rc, out = self.zhivoy_set(['otkat', '--snap', snap, '--sha', sha, '--osnovanie', 'откат без кнопки (❓ 40): %s' % prichina])
            self.itog(z, rc, out)

    def itog(self, z, rc, out):
        if rc == 0:
            if self.proba:
                print('ПРОБА · zhivoy_set (без --zapis) прошёл: %s' % (out[-1] if out else ''))
                return
            cur, sha = self.ukazatel()
            if (cur, sha) != (os.path.realpath(z['snap']), z['sha']):
                self.zapisat_itog(z, 'otkaz', prichina='zhivoy_set ответил 0, а указатель не на цели', rc=rc)
                return
            self.zapisat_itog(z, 'gotovo')
        else:
            if not self.proba:
                try:
                    cur, sha = self.ukazatel()
                except Sboj:
                    cur, sha = None, None
                if (cur, sha) == (os.path.realpath(z['snap']), z['sha']):
                    self.vosstanovleno(z, 'zhivoy_set код %d после замены указателя' % rc)
                    return
            self.zapisat_itog(z, 'otkaz', rc=rc, prichina=' / '.join(x for x in out if 'ОТКАЗ' in x or 'СТОП' in x)[-400:] or 'zhivoy_set код %d' % rc)

    def vklyucheniya(self):
        papka = os.path.join(self.k['vhod'], 'zhivoy')
        if not os.path.isdir(papka):
            return
        byli = {z.get('nonce') for z in self.istoriya()}
        for imya in sorted(os.listdir(papka)):
            if not imya.endswith('.json'):
                continue
            p = os.path.join(papka, imya)
            try:
                d = json.loads(Path(p).read_bytes())
                nonce = str(d.get('nonce'))
            except (ValueError, OSError, AttributeError):
                continue
            if nonce in byli:
                continue
            cur, cur_sha = self.ukazatel()
            z = {'deystvie': 'vkl', 'nonce': nonce, 'snap': None, 'sha': d.get('sha_snimka'), 'sha_vorkera': d.get('sha_vorkera'),
                 'prev_snap': cur, 'prev_sha': cur_sha, 'reshenie': imya}
            try:
                r = ZS.proverit_podpis(p, self.k['zamok'], self.k['pointer'], str(d.get('sha_snimka')), str(d.get('sha_vorkera')))
                t = os.path.join(self.k['vhod'], 'try', r['sha_snimka'] + '.json')
                try:
                    zap = ZL.proverit_try(Path(t).read_bytes(), Path(t + '.sig').read_bytes(), Path(self.k['stend_allowed_signers']),
                                          r['sha_snimka'], r['sha_vorkera'])
                except OSError:
                    raise ZL.Otkaz('нет записи «тест /try зелёный» на этот снимок') from None
            except (ZS.Zamok, ZL.Otkaz) as e:
                self.zapisat_itog(z, 'otkaz', prichina=str(e))
                byli.add(nonce)
                continue
            z['snap'] = zap['snap']
            if (cur, cur_sha) == (os.path.realpath(zap['snap']), r['sha_snimka']):
                self.zapisat_itog(z, 'otkaz', prichina='этот снимок уже живой')
                byli.add(nonce)
                continue
            args = ['vkl', '--snap', zap['snap'], '--sha', r['sha_snimka'], '--otkat-snap', cur, '--otkat-sha', cur_sha,
                    '--repo', r['sha_vorkera'], '--osnovanie', 'кнопка владельца, nonce %s' % nonce, '--podpis', p, '--zamok', self.k['zamok']]
            if zap['menyayu']:
                args += ['--menyayu', ','.join(zap['menyayu'])]
            if zap.get('prompt_sha'):
                args += ['--prompt-sha', zap['prompt_sha']]
            self.namerenie_zapisat(z)
            rc, out = self.zhivoy_set(args)
            self.itog(z, rc, out)
            byli.add(nonce)

    def projti(self):
        if self.k.get('zabrat') and not self.proba:
            try:                           # С5: ворота молчат/rsync завис — восстановление и откат без кнопки работают всё равно
                r = self.run(self.k['zabrat'], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
                if r.returncode:
                    print('ВНИМАНИЕ · забрать с ворот не вышло (код %d) — работаю с тем, что уже есть' % r.returncode)
            except (subprocess.SubprocessError, OSError) as e:
                print('ВНИМАНИЕ · забрать с ворот не вышло (%s) — работаю с тем, что уже есть' % type(e).__name__)
        umask = os.umask(0o022)            # история, намерение, уведомления — не на запись группе (иначе zhivoy_set историю не примет)
        try:
            lock = open(self.k['istoriya'] + '.lock', 'a')
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print('уже идёт другой проход — выхожу')
                return 0
            try:
                self.vosstanovit()
                self.otkaty()
                self.vklyucheniya()
            finally:
                lock.close()
        finally:
            os.umask(umask)
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--konfig', default=KONFIG, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        return Priyomshchik(konfig_chitat(a.konfig), proba=a.proba).projti()
    except (Sboj, OSError) as e:
        print('СБОЙ · %s' % e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
