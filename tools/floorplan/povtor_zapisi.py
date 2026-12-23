#!/usr/bin/env python3
"""Повтор записи на СТЕНДЕ (Z101, директор 22.12, ❓11 (А)): /try читает лист записанными ответами сотни v17 — денег 0, нейросеть не зовётся.

Включается ТОЛЬКО переменной стенда `TRIAL_POVTOR_ZAPISI=<папка записей>` (на проде её нет — код идёт как раньше; тест `test_povtor_zapisi`).
Ключ записи — sha256 байтов листа задания (`input.<jpg|png|…>` воркера = файл из Samples байт в байт). Папка записи `<папка>/<sha256>/`:
  labels5.json, raw-T-labels5.txt               → <run>/vlm2/<id>/            (читатель подписей: лежащий ответ не перезапрашивается)
  labels6-try.json, raw-T-labels6-try.txt, trace-try.jsonl → <run>/vlm6/<id>/ (таблица комнат)
  opus__b.txt                                    → <run>/vetka-a/raw/opus/<id>__b.txt (агент: раннер снимка видит «ответ уже был (повтора нет)»)
  komnaty-razbor.json (если был)                 → <задание>/komnaty-razbor.json
  ISTOCHNIK.json — откуда (задание v17, лист) и sha256 каждого файла; `sha256_sheet` — sha256 `sheet.png` той попытки (второй ключ).
Второй ключ (директор 23.12): «Поправить рамкой» собирает версию из `sheet.png` задания (`dorabotka_worker.sborka_v_processe`), не из загрузки —
запись ищется сперва по sha загрузки, потом по `sha256_sheet` (ровно одна запись; ни одной или несколько — тот же честный отказ).
Ответ кладётся байт в байт (copyfile + сверка sha256 с ISTOCHNIK.json), код его не правит (правило /try). Нет записи для листа — честный отказ
«нет записанного ответа», вызова нейросети нет. Снимок кода не меняется: агенту подставляется эта же программа как `claude` и счётчик лимита
(`OPUS_AGENT_CLAUDE`, `OPUS_AGENT_LIMIT_CMD`): отвечает только на проверку перед запуском, сети нет; спросят лист — отказ.

Запуск:
  povtor_zapisi.py sobrat --itog ~/remlab-logs/T-20261217-z47-sotnya-v17/run/itog.jsonl --trial ~/remlab-logs/trial --out <папка записей>
Только стандартная библиотека: файл исполняется и как заглушка `claude` в чистом окружении агента.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

PEREM = 'TRIAL_POVTOR_ZAPISI'
ZAGLUSHKA = str(Path(__file__).resolve())
NET_ZAPISI = 'нет записанного ответа'
VERSIYA = 'povtor-zapisi stend (записанные ответы v17, без сети)'
KONTROL = 'Reply with the single word: OK'                        # контрольный вызов `opus_agent.preflight` снимка

# файл записи → (папка в задании, имя там); {sid} — номер листа задания
RASKLADKA = {
    'labels5.json': ('run/vlm2/{sid}', 'labels5.json'),
    'raw-T-labels5.txt': ('run/vlm2/{sid}', 'raw-T-labels5.txt'),
    'labels6-try.json': ('run/vlm6/{sid}', 'labels6-try.json'),
    'raw-T-labels6-try.txt': ('run/vlm6/{sid}', 'raw-T-labels6-try.txt'),
    'trace-try.jsonl': ('run/vlm6/{sid}', 'trace-try.jsonl'),
    'opus__b.txt': ('run/vetka-a/raw/opus', '{sid}__b.txt'),
}
DOPISYVAEMYE = ('trace-try.jsonl',)                              # журнал: задание дописывает свои строки (решение усилия) после записанных
NUZHNY = ('labels5.json', 'labels6-try.json', 'opus__b.txt')     # без любого из них лист читался бы платно — отказ до первого шага
RAZBOR = 'komnaty-razbor.json'
VHOD = ('input.jpg', 'input.png', 'input.webp', 'input.avif', 'input.pdf')   # = worker.EXT: лист задания как его положил воркер
LIST = 'sheet.png'                                               # лист попытки после `pipeline.prepare` — вход сборки «рамкой»


class NetZapisi(Exception):
    """Для листа нет записанного ответа (или запись не сошлась) — честный отказ, нейросеть не зовём."""


def vkl(env=None) -> bool:
    return bool(((os.environ if env is None else env).get(PEREM) or '').strip())


def papka(env=None) -> Path:
    return Path(os.path.expanduser(((os.environ if env is None else env).get(PEREM) or '').strip()))


def sha_file(p) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _po_listu(kor: Path, kl: str) -> Path | None:
    """Запись, у которой `sha256_sheet` = kl (вход сборки «рамкой» — `sheet.png` задания). Несколько — отказ: какая «та», не угадываем."""
    naideno = []
    for p in sorted(kor.glob('*/ISTOCHNIK.json')):
        try:
            ist = json.loads(p.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(ist, dict) and ist.get('sha256_sheet') == kl:
            naideno.append(p.parent)
    if len(naideno) > 1:
        raise NetZapisi(f'{NET_ZAPISI} для этого листа: записей с этим листом {len(naideno)} (sha256 {kl[:12]}…) — не угадываю, нейросеть не зову')
    return naideno[0] if naideno else None


def zapis(list_path, env=None) -> Path:
    """Папка записи листа: по sha256 его байтов (загрузка), иначе по `sha256_sheet` (лист сборки «рамкой»); нет или неполная — NetZapisi."""
    kl = sha_file(list_path)
    d = papka(env) / kl
    if not (d / 'ISTOCHNIK.json').is_file():
        d = _po_listu(papka(env), kl) or d
    if not (d / 'ISTOCHNIK.json').is_file():
        raise NetZapisi(f'{NET_ZAPISI} для этого листа (повтор записи стенда, sha256 {kl[:12]}…) — нейросеть не зову')
    net = [f for f in NUZHNY if not (d / f).is_file()]
    if net:
        raise NetZapisi(f'{NET_ZAPISI} для этого листа: в записи нет {", ".join(net)} — нейросеть не зову')
    return d


def _sverit(src: Path, nado: str) -> None:
    if sha_file(src) != nado:
        raise NetZapisi(f'запись {src.name} не сошлась с ISTOCHNIK.json — не беру (ответ берётся только байт в байт)')


def _nachalo_sovpadaet(cel: Path, src: Path) -> bool:
    """Файл задания начинается байт в байт с файла записи (и не короче его). Пустая запись началом не служит (иначе подходит любой журнал; приёмка r4 З1) —
    пустой файл задания при пустой записи проходит раньше, по равному sha."""
    n = src.stat().st_size
    with open(cel, 'rb') as a, open(src, 'rb') as b:
        return n > 0 and cel.stat().st_size >= n and a.read(n) == b.read()


def polozhit(list_path, wd, sid: str, env=None) -> dict:
    """Разложить запись листа в папку задания байт в байт (до первого шага чтения). Равный файл не переписывается; чужой — отказ.
    → {'istochnik': ISTOCHNIK.json, 'polozheno': [имена]}."""
    d = zapis(list_path, env)
    ist = json.loads((d / 'ISTOCHNIK.json').read_text(encoding='utf-8'))
    sha = ist.get('sha256') or {}
    plan = [(f, *RASKLADKA[f]) for f in RASKLADKA if (d / f).is_file()]
    if (d / RAZBOR).is_file():
        plan.append((RAZBOR, '.', RAZBOR))
    for f, _p, _i in plan:
        if f not in sha:
            raise NetZapisi(f'в ISTOCHNIK.json нет sha256 файла {f} — запись не беру')
        _sverit(d / f, sha[f])
    root = Path(wd)
    polozheno = []
    for f, pod, imya in plan:
        cel = (root / ('' if pod == '.' else 'etazhi') / pod.format(sid=sid) / imya.format(sid=sid)).resolve()
        if cel.exists():
            if sha_file(cel) == sha[f]:
                continue                                       # фаза «строим» в папке фазы «таблица» — уже лежит то же
            if f in DOPISYVAEMYE and _nachalo_sovpadaet(cel, d / f):
                continue                                       # журнал задания: запись лежит в начале, дальше — строки самого задания (сборка «рамкой»)
            raise NetZapisi(f'в задании уже лежит другой {imya.format(sid=sid)} — запись не кладу поверх')
        cel.parent.mkdir(parents=True, exist_ok=True)
        tmp = cel.with_name(cel.name + '.povtor-tmp')
        shutil.copyfile(d / f, tmp)
        _sverit(tmp, sha[f])
        os.replace(tmp, cel)
        polozheno.append(f)
    return {'istochnik': ist, 'polozheno': polozheno}


def env_agenta(env=None) -> dict:
    """Окружение раннера снимка в режиме повтора: эта программа вместо `claude` и счётчика лимита. Режим выкл — пусто (ничего не меняется)."""
    if not vkl(env):
        return {}
    return {'OPUS_AGENT_CLAUDE': ZAGLUSHKA, 'OPUS_AGENT_LIMIT_CMD': ZAGLUSHKA}


# ── сборка записей из сотни v17 ────────────────────────────────────────────────────────────────────────────────
def _sid(job: str) -> str:
    return 'try-' + re.sub(r'[^A-Za-z0-9_-]', '', job)[:16]       # как `try_etazhi.Ctx.sid`


def _popytki(trial: Path, job: str) -> list[tuple[Path, Path, dict]]:
    """Попытки задания с полной записью: (лист input.*, папка run, {файл записи: путь})."""
    sid = _sid(job)
    out = []
    for a1 in sorted((trial / job).glob('a1-*')):
        run = a1 / 'etazhi' / 'run'
        src = {'labels5.json': run / 'vlm2' / sid / 'labels5.json', 'raw-T-labels5.txt': run / 'vlm2' / sid / 'raw-T-labels5.txt',
               'labels6-try.json': run / 'vlm6' / sid / 'labels6-try.json', 'raw-T-labels6-try.txt': run / 'vlm6' / sid / 'raw-T-labels6-try.txt',
               'trace-try.jsonl': run / 'vlm6' / sid / 'trace-try.jsonl', 'opus__b.txt': run / 'vetka-a' / 'raw' / 'opus' / f'{sid}__b.txt',
               RAZBOR: a1 / RAZBOR}
        src = {k: v for k, v in src.items() if v.is_file()}
        vhod = [a1 / v for v in VHOD if (a1 / v).is_file()]
        if len(vhod) == 1 and all(k in src for k in NUZHNY):
            out.append((vhod[0], run, src))
    return out


def sobrat(itog: Path, trial: Path, out: Path) -> dict:
    """Записи по сотне v17: строка itog.jsonl → задание → попытка с полной записью → `<out>/<sha256 листа>/`. Ничего не правит и не вызывает.
    Две попытки с разными ответами — лист пропускается (какой ответ «тот», не угадываем). → счёт и причины пропусков."""
    out.mkdir(parents=True, exist_ok=True)
    sch = {'vsego': 0, 'zapisano': 0, 'uzhe': 0, 'dopolneno': 0, 'propusk': []}
    for line in itog.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        sch['vsego'] += 1
        job = r.get('job') or ''
        pp = _popytki(trial, job) if job else []
        if not pp:
            sch['propusk'].append(f'{r.get("id")}: нет попытки с полной записью ({"/".join(NUZHNY)})')
            continue
        otpech = {(sha_file(i), tuple(sorted((k, sha_file(v)) for k, v in s.items()))) for i, _r, s in pp}
        if len(otpech) > 1:
            sch['propusk'].append(f'{r.get("id")}: попыток {len(pp)} с разными ответами — не угадываю')
            continue
        inp, _run, src = pp[-1]
        kl = sha_file(inp)
        d = out / kl
        sha = {k: sha_file(v) for k, v in src.items()}
        ist = {'list': r.get('file'), 'id': r.get('id'), 'job': job, 'sid_v17': _sid(job), 'outcome': r.get('outcome'), 'sha256_lista': kl,
               'iz': str(_run.parent.parent), 'sha256': sha,
               'sha256_sheet': sha_file(inp.parent / LIST) if (inp.parent / LIST).is_file() else None}
        if (d / 'ISTOCHNIK.json').is_file():
            was = json.loads((d / 'ISTOCHNIK.json').read_text(encoding='utf-8'))
            if was.get('sha256') == sha:
                if ist['sha256_sheet'] and was.get('sha256_sheet') not in (None, ist['sha256_sheet']):   # ключ уже есть и другой — не переписываю (приёмка r4 З2)
                    sch['propusk'].append(f'{r.get("id")}: запись {kl[:12]}… — ключ листа расходится (в записи {str(was["sha256_sheet"])[:12]}…, '
                                          f'у задания {ist["sha256_sheet"][:12]}…) — оставляю как есть')
                    continue
                if ist['sha256_sheet'] and was.get('sha256_sheet') is None:   # запись до второго ключа: дописать только его
                    was['sha256_sheet'] = ist['sha256_sheet']
                    tmp_i = d / 'ISTOCHNIK.json.tmp'
                    tmp_i.write_text(json.dumps(was, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
                    os.replace(tmp_i, d / 'ISTOCHNIK.json')
                    sch['dopolneno'] += 1
                    continue
                sch['uzhe'] += 1
                continue
            sch['propusk'].append(f'{r.get("id")}: запись {kl[:12]}… уже есть с другими ответами — не переписываю')
            continue
        tmp = out / (kl + '.tmp')
        if tmp.exists():                                        # недописанный остаток прошлой сборки — не удаляю сам, говорю
            sch['propusk'].append(f'{r.get("id")}: лежит недописанный {tmp.name} — уберите его и соберите ещё раз')
            continue
        tmp.mkdir()
        for k, v in src.items():
            shutil.copyfile(v, tmp / k)
            if sha_file(tmp / k) != sha[k]:
                raise OSError(f'копия {k} не сошлась')
        (tmp / 'ISTOCHNIK.json').write_text(json.dumps(ist, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        os.replace(tmp, d)
        sch['zapisano'] += 1
    return sch


# ── заглушка `claude` и счётчика лимита для снимка (режим повтора) ─────────────────────────────────────────────
def zaglushka(argv: list[str], stdin) -> int:
    if argv[:1] == ['--version']:
        print(VERSIYA)
        return 0
    if argv[:1] == ['--chisla']:
        print('0 0 0 0')                                        # п5 сброс5 п7 сброс7: лимит подписки не тратится — ворота открыты
        return 0
    if '-p' in argv:
        tekst = ''
        for ln in stdin.read().splitlines():
            try:
                m = json.loads(ln)
                tekst += ''.join(c.get('text', '') for c in m['message']['content'] if isinstance(c, dict))
            except (ValueError, KeyError, TypeError):
                continue
        print(json.dumps({'type': 'system', 'subtype': 'init', 'apiKeySource': 'none', 'model': 'povtor-zapisi'}))
        if tekst.strip() == KONTROL:
            print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'OK',
                              'usage': {'input_tokens': 1, 'cache_creation_input_tokens': 0, 'cache_read_input_tokens': 0, 'output_tokens': 1},
                              'total_cost_usd': 0.0}))
            return 0
        print(json.dumps({'type': 'result', 'subtype': 'error', 'is_error': True, 'usage': {},
                          'result': f'{NET_ZAPISI} для этого листа (повтор записи стенда) — нейросеть не зову'}))
        return 1
    print(f'povtor_zapisi: не знаю {argv[:3]!r}', file=sys.stderr)
    return 2


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] != ['sobrat']:
        return zaglushka(argv, sys.stdin)
    ap = argparse.ArgumentParser(prog='povtor_zapisi.py sobrat')
    ap.add_argument('--itog', required=True)
    ap.add_argument('--trial', default='~/remlab-logs/trial')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv[1:])
    sch = sobrat(Path(os.path.expanduser(a.itog)), Path(os.path.expanduser(a.trial)), Path(os.path.expanduser(a.out)))
    print(f'записей: новых {sch["zapisano"]}, уже были {sch["uzhe"]}, дописан ключ листа {sch["dopolneno"]}, строк {sch["vsego"]}, пропущено {len(sch["propusk"])}')
    for p in sch['propusk']:
        print('  пропуск', p)
    return 0


if __name__ == '__main__':
    sys.exit(main())
