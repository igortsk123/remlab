#!/usr/bin/env python3
"""Z150-n1 · автоочистка диска pakardev по порогу (директор 28.12 22:3x; цель направления №4: «машины не тонут»).

Что уже было и остаётся: ночной и почасовой перенос логов на HDD (`logs_archive.py`, `remlab-logs-archive*.timer`), чистые копии git (`worktree_prune.py`, `uborka_kopij.py`),
отказ тяжёлого прогона при < 15 ГБ (`disk_guard.py`). Чего не хватало: HDD (492 ГБ) почти полон (92 %) — перенос с `/` туда перестаёт помещаться, а удаление с HDD
(`logs_archive.py --prune-hdd`) само не включено и не требует архива. Здесь — «сперва архив, потом удаление»:

  1. раз в 10 мин замер `/` и HDD; всё в порядке (на `/` ≥ 15 ГБ и на HDD ≥ 15 ГБ — порог владельца 29.12, TG 287) — молчит;
  2. `/` мало → почасовой перенос на HDD прямо сейчас (`logs_archive.py --apply --if-low`), если на HDD есть место;
  3. HDD мало (или после переноса `/` всё ещё мало) → кандидаты `logs_archive.hdd_candidates` (на HDD ≥ N сут, нет ссылок из кода, не живой прогон, не план, не Hunyuan/«хранить всегда»)
     по одной, от старых: архив в Azure (`dev-arhiv`, Cool, размер + md5 + sha256 обратно) → ТОЛЬКО при статусе ok — `logs_archive.prune_one` (все его проверки перед rmtree);
     за запуск ≤ 5 папок и ≤ 20 ГБ; стоп, когда на `/` ≥ 25 ГБ и на HDD ≥ 40 ГБ;
  4. после всего на `/` < 15 ГБ (порог отказа тяжёлого) → тревога директору с главными потребителями (`logs_archive.alert`).
Без `--apply` — только решение и список (проба). Вернуть из Azure: `azure_arhiv_dev.py vernut <имя> --kuda local:<папка> --koren /mnt/hdd/remlab-logs-arhiv`.
Никогда автоматом: всё, что отсеивает prune_one (Hunyuan, never/keep, живые, названные в плане/коде/службе, tamara, .claude, venvs — вне dst вовсе)."""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_LOW_GB, ROOT_TARGET_GB, ROOT_ALERT_GB = 15.0, 25.0, 15.0
HDD_LOW_GB, HDD_TARGET_GB = 15.0, 40.0
MAKS_PAPOK, MAKS_GB = 5, 20.0
MIN_PAPKA_GB = 0.2
GB = 1 << 30
STATE = os.path.expanduser('~/.local/state/dev-avto')
ARHIV_TOOL = os.environ.get('DEV_AVTO_ARHIV') or os.path.expanduser('~/remlab-logs/T-20261228-z172/azure_arhiv_dev.py')
ARHIV_ENV = os.path.expanduser('~/.config/remlab-azure/azure.env')


def free_gb(path: str) -> float:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / GB


def nuzhno(root_free: float, hdd_free: float) -> list[str]:
    """Причины действовать (пусто — молчим)."""
    out = []
    if root_free < ROOT_LOW_GB:
        out.append(f'на / свободно {root_free:.1f} ГБ < {ROOT_LOW_GB:g}')
    if hdd_free < HDD_LOW_GB:
        out.append(f'на HDD свободно {hdd_free:.1f} ГБ < {HDD_LOW_GB:g}')
    return out


def dostatochno(root_free: float, hdd_free: float) -> bool:
    return root_free >= ROOT_TARGET_GB and hdd_free >= HDD_TARGET_GB


def arhiv_v_azure(name: str, koren: str) -> bool:
    """Архив одной папки HDD в Azure (внешний инструмент с ключами из ~/.config/remlab-azure). True — статус ok (размер, md5 и sha256 обратно сошлись)."""
    cmd = f'set -a; . {ARHIV_ENV}; set +a; exec python3 {ARHIV_TOOL} arhiv {name} --koren {koren}'
    r = subprocess.run(['bash', '-c', cmd], capture_output=True, text=True, timeout=6 * 3600)
    return r.returncode == 0      # azure_arhiv_dev завершается 0 только когда по КАЖДОЙ папке статус ok


def perenos_na_hdd() -> int:
    r = subprocess.run([sys.executable, os.path.join(HERE, 'logs_archive.py'), '--apply', '--if-low'], capture_output=True, text=True, timeout=3 * 3600)
    return r.returncode


def prohod(L, apply: bool, log, root='/', arhiv=arhiv_v_azure, perenos=perenos_na_hdd, free=free_gb, repo: str | None = None,
           maks_papok: int = MAKS_PAPOK, maks_gb: float = MAKS_GB) -> dict:
    """Один проход. L — модуль logs_archive (или подставной в тесте). Возвращает итог для журнала и тестов."""
    r = L.rules()
    dst = os.path.expanduser(r['dst'])
    res = {'deistvie': False, 'arhiv': [], 'udaleno': [], 'otkaz': [], 'trevoga': False}
    f_root, f_hdd = free(root), free(dst)
    why = nuzhno(f_root, f_hdd)
    if why or not apply:                                   # раз в 10 мин «места хватает» в журнал не пишем; проба говорит всегда
        log(f'замер: / {f_root:.1f} ГБ, HDD {f_hdd:.1f} ГБ' + (' — ' + '; '.join(why) if why else ' — места хватает'))
    if not why:
        return res
    res['deistvie'] = True
    repo = repo or os.environ.get('LOGS_ARCHIVE_REPO') or os.path.dirname(os.path.dirname(HERE))
    if f_root < ROOT_LOW_GB and f_hdd >= HDD_LOW_GB:
        log('шаг 2: перенос логов на HDD сейчас' + ('' if apply else ' (проба — не запускаю)'))
        if apply:
            log(f'  logs_archive --apply --if-low: rc={perenos()}')
            f_root, f_hdd = free(root), free(dst)
            log(f'  после: / {f_root:.1f} ГБ, HDD {f_hdd:.1f} ГБ')
    if nuzhno(f_root, f_hdd):
        todo, skipped = L.hdd_candidates(r, repo)
        malo = [c for c in todo if c['total'] < MIN_PAPKA_GB * GB]      # крошки (< 0,2 ГБ) место не освободят — в Azure не гоним
        todo = sorted((c for c in todo if c['total'] >= MIN_PAPKA_GB * GB), key=lambda c: (-c['total'], -c.get('age_d', 0)))   # сперва самые большие
        log(f'шаг 3: кандидатов на архив+удаление с HDD {len(todo)} на {sum(c["total"] for c in todo) / GB:.1f} ГБ (мелочь < {MIN_PAPKA_GB:g} ГБ: {len(malo)}), оставляю {len(skipped)}'
            + ''.join(f'\n    {c["name"]} {c["total"] / GB:.1f} ГБ, на HDD {c.get("age_d", "?")} сут' for c in todo[:12]))
        if not todo:
            log('  освобождать нечего: на HDD нет папок, которые можно снять по защитам — нужна помощь владельца/директора (список «оставляю» — logs_archive --hdd-prune проба)')
        vzyato, gb = 0, 0.0
        for c in todo:
            if vzyato >= maks_papok or gb + c['total'] / GB > maks_gb:
                continue
            vzyato += 1
            gb += c['total'] / GB
            if not apply:
                log(f'  (проба) архивировал бы и удалил {c["name"]} ({c["total"] / GB:.1f} ГБ)')
                continue
            log(f'  архив {c["name"]} ({c["total"] / GB:.1f} ГБ) в Azure…')
            if not arhiv(c['name'], dst):
                res['otkaz'].append(c['name'])
                log(f'  ❗ {c["name"]}: архив не ok — НЕ УДАЛЯЮ')
                continue
            res['arhiv'].append(c['name'])
            ok, msg = L.prune_one(c, r, repo=repo)
            log('  ' + msg)
            if ok:
                res['udaleno'].append(c['name'])
            else:
                res['otkaz'].append(c['name'])
            f_root, f_hdd = free(root), free(dst)
            if dostatochno(f_root, f_hdd):
                log(f'  цель достигнута: / {f_root:.1f} ГБ, HDD {f_hdd:.1f} ГБ — стоп')
                break
        if apply and res['udaleno'] and f_root < ROOT_LOW_GB and f_hdd >= HDD_LOW_GB:
            log(f'  HDD освободился ({f_hdd:.1f} ГБ) — ещё раз перенос на HDD: rc={perenos()}')
            f_root, f_hdd = free(root), free(dst)
    if apply and f_root < ROOT_ALERT_GB:
        res['trevoga'] = True
        text = (f'❗ диск pakardev: на / свободно {f_root:.1f} ГБ < {ROOT_ALERT_GB:g} (порог отказа тяжёлого), на HDD {f_hdd:.1f} ГБ; автоочистка отработала: '
                f'в архив {len(res["arhiv"])}, удалено {len(res["udaleno"])}, отказов {len(res["otkaz"])}. Главные потребители — ~/remlab-logs, ~/remlab-wt, ~/scout-scenes (см. disk_tempo / du).')
        log(text)
        try:
            L.alert(text)
        except Exception as e:  # тревога не должна ронять проход
            log(f'  тревога не ушла: {type(e).__name__}: {e}')
    log(f'итог: / {f_root:.1f} ГБ, HDD {f_hdd:.1f} ГБ; в архив {len(res["arhiv"])}, удалено {len(res["udaleno"])}, отказов {len(res["otkaz"])}')
    return res


def main(argv: list) -> int:
    apply = '--apply' in argv
    os.makedirs(STATE, exist_ok=True)
    lock = open(os.path.join(STATE, 'lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('автоочистка уже идёт (замок занят) — пропуск')
        return 0
    zh = open(os.path.join(STATE, 'zhurnal.log'), 'a', encoding='utf-8')

    def log(s: str) -> None:
        line = f'{time.strftime("%F %T")} {s}'
        zh.write(line + '\n')
        zh.flush()
        print(line, flush=True)

    sys.path.insert(0, HERE)
    import logs_archive as L
    res = prohod(L, apply, log)
    return 3 if res.get('trevoga') else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
