#!/usr/bin/env python3
"""T-98/16 · прогонщик субботних 100 свежих листов (владелец TG 3379): лист → Opus 5.5 (вход b, как П1.167) и GPT-6.2-sol (вход d = b + подсказка, как T-98/10)
→ чистка (выключатели chistka_otveta.json, с 08.12 ВЫКЛ; автоправка ВЫКЛ) → статус наложения (р.5 overlay_status; П1–П3 — звонок только с «легло») → сторож П1–П8 + П7 по геометрии, П7с, П10 (T-98/19; жёстко/справка по модели — storozh_rules.json) → таблица «лист · Opus · GPT+сторож · наложение · время · $».

  bash run_sb100.sh --sheets-dir <папка с <id>/plan.* и listing.json> --snap ~/remlab-logs/etazhi-walls/voronka/versii/<время> [--cap 32] [--par 4]
  bash run_sb100.sh --dry --sheets-dir ~/remlab-logs/etazhi-walls/ru-plans --sheets a,b,c   # сухой прогон: моделей НЕ зовёт, берёт сохранённые ответы прошлых прогонов

Правила скрипта (код — только из снимка; деньги — потолок; сбои — стоп):
 • код чистки/р.5/OCR берётся ТОЛЬКО из снимка (--snap): сверяется SHA256SUMS снимка; без снимка боевой запуск отказывает (сухой — на живом коде, с пометкой в шапке);
 • потолок денег --cap: перед КАЖДЫМ вызовом «потрачено + уже в работе (по худшему) + худший следующий ≤ потолка», иначе стоп без вызова (Opus 0,30 / GPT 0,15; фактически дороже — резерв растёт); параллельно ≤ --par;
 • стоп при > 3 отказов подряд (сбой вызова, пустой ответ, обрыв по длине), файл <out>/STOP — ручной стоп; молчаливых except нет: каждый сбой в журнале и в таблице;
 • T-98/17: `--labels5` — перед сторожем подписи листа читает reader_v2 (labels5, Gemini 3.8 flash ≈ $0,0046/лист; код — из снимка) в <out>/vlm2; `--labels5-cap` — потолок шага (часть общего --cap);
   без флага у свежих листов П1/П2/П7 «проверить нечем» (класс Д). Источник подписей для сторожа: LABELS_SRC (ru_eval.parse_labels: labels4 по умолчанию / labels5 / auto).
 • папка листов — только параметр (скрипт её не обходит и не угадывает); ключ шлюза читает llm_gateway сам;
 • 10 листов для глаза — случайно, seed записан (random.Random(seed).sample(отсортированные id)).
Выход: <out>/table.tsv, table.md (шапка: имя снимка, режим, потолок, SHA скриптов), <out>/<лист>/<opus|gpt>/{answer.txt,plan.json,plan-clean.json,guard.json}, glaz10.txt, calls.jsonl."""
import argparse
import datetime
import hashlib
import json
import os
import random
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

W = os.path.expanduser('~/remlab-logs/etazhi-walls')
NC = '/home/pakar/remlab-logs/etazhi-walls/voronka/versii-kandidat/20261204-0544-t04/nc-models'
UST = '/home/pakar/remlab-logs/etazhi-walls/voronka/versii-kandidat/20261204-0544-t04'    # снимок v2: сторож/правила/run_sb100 — из снимка, не из ustroystvo
LIVE_V = W + '/voronka'
PW = '/home/pakar/remlab-logs/etazhi-walls/voronka/versii-kandidat/20261204-0544-t04/planwalk-src/repo'
JOBS = (('opus', 'b'), ('gpt', 'd'))                       # (модель, вход): Opus — как П1.167 (исходник + dlya_llm), GPT — как T-98/10 (то же + подсказка)
WORST = {'opus': 0.30, 'gpt': 0.15}                        # худший замеренный вызов (Opus max 0,279; GPT max 0,074) — резерв под потолок
EST = {'opus': 0.168, 'gpt': 0.076, 'labels5': 0.0046}     # цена листа по прошлым замерам (директор 26.11; labels5 — vlm2/*/calls.jsonl, 88 листов)
HINT = None                                                # подставляется из nc-models/vetka_a_12d.HINT (тот же текст, что в T-98/10) — см. main()


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def verify_snapshot(d):
    """SHA256SUMS снимка = его копии; расхождение → список. Нет файла сумм → ошибка."""
    p = d + '/SHA256SUMS'
    if not os.path.exists(p):
        return None, ['нет SHA256SUMS']
    bad, n = [], 0
    for ln in open(p, encoding='utf-8'):
        if not ln.strip():
            continue
        h, f = ln.split(None, 1)
        f = f.strip().lstrip('*')
        n += 1
        if not os.path.exists(d + '/' + f) or sha(d + '/' + f) != h:
            bad.append(f)
    return n, bad


def chistka_env(papka):
    """Выключатели чистки ответа (`chistka_otveta.json` в папке снимка) → окружение для clean_all. Нет файла, ключа или он кривой — ВЫКЛ (TG 4562)."""
    try:
        with open(papka + '/chistka_otveta.json', encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    vkl = lambda k: isinstance(d, dict) and isinstance(d.get(k), dict) and d[k].get('enabled') is True   # noqa: E731
    return {'CLEAN_E004': '1' if vkl('clean_e004') else '0', 'CLEAN_NAMES': '1' if vkl('clean_names') else '0'}


def sheet_file(plans, sid):
    d = '%s/%s' % (plans, sid)
    return '%s/%s' % (d, next(n for n in sorted(os.listdir(d)) if n.startswith('plan.')))


def s_razmerom(prompt, img):
    """T-20261207-16: {W} x {H} задания = размер картинки, КОТОРАЯ уходит модели (байты img): точки стен px_from/px_to — в пикселях этой картинки."""
    import io
    from PIL import Image
    w, h = Image.open(io.BytesIO(img)).size
    return prompt.replace('{W}', str(w)).replace('{H}', str(h))


def addendum(plans, sid):
    d = json.load(open('%s/%s/listing.json' % (plans, sid), encoding='utf-8'))
    ob = d.get('obyavlenie') or {}
    if 'dlya_llm' not in ob:                       # ключ — условие вызова (`opus_agent.has_addendum`: без него лист уходит в «отказ без вызова»); ТЕКСТ объявления и его площадь агенту не отдаём (урок 1103)
        return ''
    kn = ob.get('kvartira_kn')
    k = kn.get('K') if isinstance(kn, dict) else None
    n = kn.get('N') if isinstance(kn, dict) else None
    if isinstance(k, int) and isinstance(n, int) and not isinstance(k, bool) and not isinstance(n, bool) and n >= 2 and 1 <= k <= n:
        return ('\n\nВеди квартиру %d из %d целых квартир на этом листе (считай слева направо, затем сверху вниз); '
                'остальные не включай.' % (k, n))
    return ''


def pripiska_gemini(plans, sid):
    """T-20261207-32 (владелец TG 4440): Opus получает изображение И ответ Gemini как ориентиры. Готовый текст приписки кладёт try_etazhi в папку листа
    (`gemini-pripiska.txt`: etazhi/PRIPISKA-gemini.md + JSON ответа); нет файла — пусто, задание как без приписки."""
    try:
        with open('%s/%s/gemini-pripiska.txt' % (plans, sid), encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


def verdict(g):
    """T-171/nalozhenie: ярлык исхода — в стороже (storozh.verdict), прогонщик только печатает; сторож берётся из снимка (vdir в sys.path[0], как в main)"""
    import storozh as S  # noqa: E402
    if hasattr(S, 'verdict'):
        return S.verdict(g)
    ish = g.get('исход') or ''                      # СТАРЫЙ снимок (до 27.11: в его стороже нет verdict) — прежний ярлык, его результаты не меняются
    sp = (' (справка: %s)' % ','.join(g['справка'])) if g.get('справка') else ''
    if ish.startswith('готово'):
        return 'проверено' + sp
    if ish.startswith('сверено только'):
        return 'проверено частично (только с объявлением)' + sp
    if ish.startswith('на правку'):
        return 'звонок ' + ','.join(g.get('звонки') or []) + sp
    return 'отказ' if ish.startswith('отказ') else '?'


# T-98/19 (Fable 16 §6): пороги мерки «проверка работает» — записываются в шапку ДО счёта и не меняются после
THR = {'по_делу': 0.70, 'ложных_на_100': 10, 'случайных': 20, 'пропущено_неверно': 0, 'пропущено_правка': 2, 'испортила': 0, 'сломать': 0.90}
THR_LINES = [
    'МЕРКА «проверка работает» (Fable 16 §6; основа — ответы Opus; пороги записаны ДО счёта):',
    '  1) звонки по делу — из листов с жёстким звонком глаз подтвердил дефект: ≥ %d %% по КАЖДОМУ признаку (признак ниже — в справку);' % round(THR['по_делу'] * 100),
    '  2) ложные звонки — листов с жёстким звонком при глазе «верно»: ≤ %d из 100;' % THR['ложных_на_100'],
    '  3) молча пропущено — из %d случайных листов БЕЗ жёсткого звонка: «неверно» %d, «правка» (кроме обломков) ≤ %d;' % (THR['случайных'], THR['пропущено_неверно'], THR['пропущено_правка']),
    '  4) чистка испортила верных (стало хуже): %d (иначе эта чистка выключается);' % THR['испортила'],
    '  5) «сломать руками» на всех листах (удалить комнату / слить две / убрать дверь / раздуть комнату ×1,25 по площади): сторож видит ≥ %d %% по каждому виду.' % round(THR['сломать'] * 100),
    '     + справочно (в порог не входит): «раздуть ×1,25 со стенами» — честный потолок, ловит только П7г по цифрам листа и соседи;',
    '  6) П7с «контур комнаты на стенах» (порог 0,70 подобран по кривой на 77 ответах, не по правилу): отдельной строкой «по делу / зря» по глазу; порог пересматриваем по этой строке.',
]


def meter(rows, out, a, S, glaz_path, seed):
    """T-98/19: итоговая мерка субботы. Пишет glaz-zvonki.txt (листы с жёстким звонком Opus), glaz20.txt (случайные без звонка, seed), glaz-chistka.txt (листы, где чистка изменила стены),
    glaz-shablon.tsv (что заполнить глазом), meter.md (поломки руками + четыре числа, если дан --glaz). → строки для table.md"""
    L = []
    op = [r for r in rows if r.get('g_opus')]
    called = [r for r in op if r['g_opus'].get('звонки')]
    quiet = sorted(r['лист'] for r in op if not r['g_opus'].get('звонки'))
    rnd = random.Random(seed).sample(quiet, min(THR['случайных'], len(quiet)))
    chg = []
    for r in op:
        p0, p1 = r.get('opus_plan'), r.get('opus_plan2')
        w = lambda p: json.dumps(((p or {}).get('levels') or [{}])[0].get('walls'), sort_keys=True)
        if p0 is not None and p1 is not None and w(p0) != w(p1):
            chg.append(r['лист'])
    open(out + '/glaz-zvonki.txt', 'w', encoding='utf-8').write('\n'.join('%s\t%s' % (r['лист'], ','.join(r['g_opus']['звонки'])) for r in called) + '\n')
    open(out + '/glaz20.txt', 'w', encoding='utf-8').write('seed=%d (random.Random(seed).sample(отсортированные листы без жёсткого звонка Opus, %d))\n' % (seed, THR['случайных']) + '\n'.join(rnd) + '\n')
    open(out + '/glaz-chistka.txt', 'w', encoding='utf-8').write('\n'.join(chg) + '\n')
    with open(out + '/glaz-shablon.tsv', 'w', encoding='utf-8') as f:
        f.write('лист\tгруппа\tпризнак\tитог (звонок: по делу|зря · случайный: верно|правка|неверно|обломки · чистка: лучше|так же|хуже)\n')
        for r in called:
            for ft in r['g_opus']['звонки']:
                f.write('%s\tзвонок\t%s\t\n' % (r['лист'], ft))
        for s in rnd:
            f.write('%s\tслучайный\t—\t\n' % s)
        for s in chg:
            f.write('%s\tчистка\t—\t\n' % s)
    L.append('**Жёсткие звонки (Opus):** %d листов из %d; справка без звонка: %d листов; глазу: %d с жёстким звонком + %d случайных без звонка (seed %d) + %d с изменённой чисткой стеной — `glaz-shablon.tsv`.' % (
        len(called), len(op), sum(1 for r in op if r['g_opus'].get('справка')), len(called), len(rnd), seed, len(chg)))
    # --- поломки руками на всех ---
    kinds = S.BREAKS
    cnt = {k: {'n': 0, 'any': 0, 'hard': 0, 'na': 0} for k in kinds}
    miss = {k: [] for k in kinds}
    for r in op:
        bc = r.get('breaks') or {}
        for k in kinds:
            b = bc.get(k)
            if not b or not b['применимо']:
                cnt[k]['na'] += 1
                continue
            cnt[k]['n'] += 1
            cnt[k]['any'] += b['видит_любой']
            cnt[k]['hard'] += b['видит_жёстко']
            if not b['видит_любой']:
                miss[k].append(r['лист'])
    L.append('')
    L.append('**«Сломать руками» на %d листах (Opus, ответ после чистки; порог ≥ %d %% по КАЖДОМУ виду; «видит» = новое «нет» по П1–П4/П7 — звонок или справка; «жёстко» — только жёсткие признаки Opus):**' % (len(op), round(THR['сломать'] * 100)))
    L.append('| поломка | применимо | видит (звонок или справка) | видит жёстким звонком | порог |\n|---|---|---|---|---|')
    allok = True
    for k in kinds:
        c = cnt[k]
        pa = c['any'] / c['n'] if c['n'] else 0.0
        ok = pa >= THR['сломать']
        if k not in S.BREAKS_INFO:
            allok &= ok
        L.append('| %s | %d (н.п. %d) | %d = %.0f %% | %d = %.0f %% | %s |' % (k, c['n'], c['na'], c['any'], 100 * pa, c['hard'], 100 * (c['hard'] / c['n'] if c['n'] else 0.0), ('справочно (потолок)' if k in S.BREAKS_INFO else ('ДА' if ok else 'НЕТ'))))
    # T-98/19 (директор 26.11): те же виды отдельно по листам «с подписями» и «без подписей (класс Д)» — без подписей удаление/слияние ловить нечем (П1/П2 считать не из чего), это честно отдельной строкой
    grp = {'с подписями': [r for r in op if (r['g_opus'].get('класс') or '') != 'Д'], 'без подписей (класс Д)': [r for r in op if (r['g_opus'].get('класс') or '') == 'Д']}
    L.append('')
    L.append('**То же по листам с подписями и без (порог 90 % — как есть; «видит» = звонок или справка; в скобках — жёстким звонком):**')
    L.append('| поломка | с подписями: применимо / видит | без подписей (Д): применимо / видит |\n|---|---|---|')
    for k in kinds:
        cells = []
        for gname in ('с подписями', 'без подписей (класс Д)'):
            n = a_ = h_ = 0
            for r in grp[gname]:
                b = (r.get('breaks') or {}).get(k)
                if b and b['применимо']:
                    n += 1
                    a_ += b['видит_любой']
                    h_ += b['видит_жёстко']
            cells.append('%d из %d листов: %s (жёстко %s)' % (n, len(grp[gname]), '%d = %.0f %%' % (a_, 100.0 * a_ / n) if n else 'н.п.', '%d' % h_ if n else '—'))
        L.append('| %s%s | %s | %s |' % (k, ' (справочно)' if k in S.BREAKS_INFO else '', cells[0], cells[1]))
    L.append('Итог поломок: %s. Не увидено: %s' % ('все виды ≥ порога' if allok else 'есть виды ниже порога', '; '.join('%s — %s' % (k, ', '.join(miss[k][:12]) + ('…' if len(miss[k]) > 12 else '')) for k in kinds if miss[k]) or 'нет'))
    # --- четыре числа по глазу ---
    L.append('')
    if not glaz_path:
        L.append('**Четыре числа по глазу:** глаз ещё не проставлен (заполнить glaz-shablon.tsv и пересчитать — по файлу: bash run_sb100.sh --meter-only <папка> --glaz <файл>).')
        return L
    v = {}
    for ln in open(glaz_path, encoding='utf-8').read().splitlines()[1:]:
        c = ln.split('\t')
        if len(c) >= 4 and c[3].strip():
            v[(c[0], c[1], c[2])] = c[3].strip()
    L.append('**Четыре числа по глазу (файл %s):**' % os.path.basename(glaz_path))
    feats = sorted({ft for r in called for ft in r['g_opus']['звонки']})
    bad_feat = []
    for ft in feats:
        sh = [r['лист'] for r in called if ft in r['g_opus']['звонки']]
        got = [v.get((s, 'звонок', ft)) for s in sh]
        n_ok, n_bad, n_open = got.count('по делу'), got.count('зря'), got.count(None)
        pr = n_ok / (n_ok + n_bad) if (n_ok + n_bad) else None
        low = pr is not None and pr < THR['по_делу']
        if low:
            bad_feat.append(ft)
        L.append('• звонки %s: листов %d, по делу %d, зря %d, глаз не проставлен %d → %s' % (ft, len(sh), n_ok, n_bad, n_open, 'нет данных' if pr is None else '%.0f %% (порог %d %%) %s' % (100 * pr, round(THR['по_делу'] * 100), 'НИЖЕ — признак в справку' if low else 'ок')))
    false_sheets = [r['лист'] for r in called if all(v.get((r['лист'], 'звонок', ft)) == 'зря' for ft in r['g_opus']['звонки'])]
    L.append('• ложных листов (жёсткий звонок при глазе «верно»): %d из %d (порог ≤ %d из 100)%s' % (len(false_sheets), len(op), THR['ложных_на_100'], ': ' + ', '.join(false_sheets[:15]) if false_sheets else ''))
    rv = [v.get((s, 'случайный', '—')) for s in rnd]
    L.append('• молча пропущено из %d случайных без звонка: неверно %d (порог %d), правка %d (порог ≤ %d), обломки %d, верно %d, глаз не проставлен %d' % (
        len(rnd), rv.count('неверно'), THR['пропущено_неверно'], rv.count('правка'), THR['пропущено_правка'], rv.count('обломки'), rv.count('верно'), rv.count(None)))
    cv = [v.get((s, 'чистка', '—')) for s in chg]
    L.append('• чистка изменила стены на %d листах: лучше %d, так же %d, хуже %d (порог хуже ≤ %d), глаз не проставлен %d' % (len(chg), cv.count('лучше'), cv.count('так же'), cv.count('хуже'), THR['испортила'], cv.count(None)))
    return L


def prochitat_prompt(put, runner_file):
    """Задание чтения: файл `--prompt`, без него — PROMPT.md снимка рядом с раннером. → (текст, {imya, put, sha256}) — имя и sha256 того файла,
    из байт которого взят текст для модели, а не настройки (T-20261213-etazhi-12: зашитый путь на чужой снимок молча читал v10 вместо v12)."""
    put = os.path.abspath(put or os.path.join(os.path.dirname(os.path.abspath(runner_file)), 'planwalk-src', 'repo', 'docs', 'PROMPT.md'))
    try:
        with open(put, 'rb') as f:
            raw = f.read()
    except FileNotFoundError:                                # Z118: промпты живут в закрытой папке; снимок собран без неё — понятная остановка, не голый traceback
        raise FileNotFoundError('нет промпта чтения Opus (%s): снимок собран без закрытой папки промптов — пересоберите его с --private-repo и --private-sha '
                                '(описание — tools/floorplan/PRIVATE-PROMPTY.md); пустой промпт не подставляем' % put)
    if not raw.strip():
        raise ValueError('промпт чтения Opus пуст (%s): снимок собран без закрытой папки промптов или файл испорчен — пустой промпт не подставляем' % put)
    return raw.decode('utf-8').replace('\r\n', '\n'), {'imya': os.path.basename(put), 'put': put, 'sha256': hashlib.sha256(raw).hexdigest()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sheets-dir', required=True, help='папка листов: <id>/plan.* и <id>/listing.json')
    ap.add_argument('--sheets', help='id через запятую (по умолчанию — все папки в --sheets-dir)')
    ap.add_argument('--reader', choices=['paid', 'agent'], default='paid', help='T-176: кто читает лист Opus — платный вызов через шлюз (по умолчанию, поведение прежнее побайтно) или агент по подписке (claude -p, $0, без GPT)')
    ap.add_argument('--agent-dir', help='T-176: папка с opus_agent.py (tools/floorplan ветки feat/t176-opus-agent); обязательна при --reader agent')
    ap.add_argument('--sheets-file', help='T-176: список листов файлом (id по строке или SPISOK-PLOHIE: город<TAB>id); копия + хеш → <out>/sheets-snapshot.txt, в шапку')
    ap.add_argument('--skip-done', action='append', default=[], help='T-176: прежняя папка выхода: листы, чей ответ там уже есть (vetka-a/raw/opus/<лист>__b.txt), повторно не читаем')
    ap.add_argument('--cap-sheets', type=int, help='T-176: потолок числа листов на запуск (10 → 88 → плохие); больше — отказ до начала')
    ap.add_argument('--snap', help='снимок кода voronka/versii/<время> (обязателен для боевого запуска)')
    ap.add_argument('--out', help='папка выхода (по умолчанию sb100/<время по Лондону>)')
    ap.add_argument('--cap', type=float, default=None, help='потолок денег на ЭТОТ прогон, $ — ВСЕ платные шаги вместе (по умолчанию 32: 100 листов × 0,244 + запас 30 %%; с --labels5 — 33)')
    ap.add_argument('--labels5', action='store_true', help='T-98/17: перед сторожем прочитать подписи листа читателем reader_v2 (labels5, Gemini 3.8 flash ≈ $0,0046/лист); без флага П1/П2/П7 «проверить нечем»')
    ap.add_argument('--labels5-cap', type=float, default=None, help='потолок шага labels5, $ (часть общего --cap; ≈ 100 × $0,0046 = $0,46, p90 $0,82); по умолчанию 1.2, при --reader agent — 3 (больше 3 при агенте — отказ)')
    ap.add_argument('--agent-effort', default='medium', help='T-176: усилие рассуждения агента (claude --effort: low|medium|high|xhigh|max), одно на всю пачку; по умолчанию medium; в шапку таблицы и calls.jsonl')
    ap.add_argument('--labels5-from', help='T-176: для --dry — взять готовые labels5 из <папка прогона>/vlm2/<лист>/labels5.json (подписи агентной стороны) вместо живой voronka/vlm2: у обеих сторон шага Б одни и те же подписи')
    ap.add_argument('--outcomes', action='store_true', help='T-176: добавить в table.md строку исходов «проверено И легло» / «проверено, но не легло» / звонок / отказ (у агента — всегда); без флага платный вывод прежний побайтно')
    ap.add_argument('--par', type=int, default=4)
    ap.add_argument('--max-fails', type=int, default=3, help='стоп при БОЛЬШЕ стольких отказов подряд')
    ap.add_argument('--seed', type=int, default=20261128)
    ap.add_argument('--n-eye', type=int, default=10)
    ap.add_argument('--labels-dir', help='папка с vlm/<id>/labels4 (подписи листа для П1/П2/П7); по умолчанию живая voronka — для свежих листов подписей там нет → класс Д')
    ap.add_argument('--dry', action='store_true', help='моделей не зовём: берём сохранённые ответы из --dry-from (Opus b, GPT d)')
    ap.add_argument('--dry-from', default=W + '/nc-models/vetka-a')
    ap.add_argument('--fake', choices=['fail', 'pay'], help='ТОЛЬКО ПРОВЕРКА СТОПОВ: вместо вызова модели заглушка (fail — всегда отказ; pay — «успех» ценой $0,6 с сохранённым ответом); денег и сети нет')
    ap.add_argument('--no-overlay', action='store_true', help='T-98/19: не считать наложение ответа на лист (по умолчанию считается для Opus: ≈ минуты на лист, наши ядра)')
    ap.add_argument('--glaz', help='T-98/19: заполненный глазом glaz-shablon.tsv — по нему считаются четыре числа мерки')
    ap.add_argument('--meter-only', help='T-98/19: пересчитать только мерку по готовой папке прогона (guard.json/breaks.json на диске) и --glaz; моделей и сторожа не гоняет → <папка>/meter.md')
    ap.add_argument('--prompt', help='файл задания чтения Opus; по умолчанию — planwalk-src/repo/docs/PROMPT.md рядом с раннером (снимок); имя и sha256 → <out>/prompt.json')
    a = ap.parse_args()

    if a.meter_only:
        od = os.path.abspath(os.path.expanduser(a.meter_only))
        os.environ.setdefault('VORONKA_DIR', LIVE_V)
        sys.path[:0] = [LIVE_V, NC, UST]
        import storozh as S  # noqa: E402
        rows = []
        for sid in sorted(n for n in os.listdir(od) if os.path.isdir('%s/%s/opus' % (od, n))):
            d = '%s/%s/opus' % (od, sid)
            ld = lambda f: json.load(open('%s/%s' % (d, f), encoding='utf-8')) if os.path.exists('%s/%s' % (d, f)) else None
            rows.append({'лист': sid, 'g_opus': ld('guard.json'), 'opus_plan': ld('plan.json'), 'opus_plan2': ld('plan-clean.json'), 'breaks': ld('breaks.json')})
        L = meter(rows, od, a, S, os.path.abspath(a.glaz) if a.glaz else None, a.seed)
        open(od + '/meter.md', 'w', encoding='utf-8').write('# Мерка (пересчёт)\n\n' + '\n'.join(THR_LINES) + '\n\n' + '\n'.join(L) + '\n')
        print('\n'.join(L))
        return 0

    if a.cap is None:
        a.cap = 32.0 + (1.0 if a.labels5 else 0.0)            # 100 × (0,244 + 0,0046) × ~1,3 запас ≈ 33 с подписями, 32 без
    if a.labels5_cap is None:                                  # T-176: платный — прежние 1.2; агент — 3 (потолок проверяется в opus_agent.labels5_budget)
        a.labels5_cap = 3.0 if a.reader == 'agent' else 1.2
    if a.outcomes and not a.agent_dir:
        print('отказ: --outcomes берёт счёт из opus_agent.py — укажите --agent-dir')
        return 2
    if a.labels5_from and not (a.dry and a.labels5):
        print('отказ: --labels5-from только вместе с --dry --labels5 (платная сторона шага Б берёт подписи агентной)')
        return 2
    if a.labels5 and a.labels_dir:
        print('отказ: --labels5 и --labels-dir — два источника подписей сразу; укажите один')
        return 2
    model_cap = a.cap - (a.labels5_cap if a.labels5 else 0.0)  # доля потолка на Opus+GPT; остальное — на подписи
    plans = os.path.abspath(os.path.expanduser(a.sheets_dir))
    sids = a.sheets.split(',') if a.sheets else sorted(n for n in os.listdir(plans) if os.path.isdir(plans + '/' + n))
    snap_list = None
    if a.sheets_file:                                           # T-176: список файлом; снимок на запуск (копия у выхода, хеш в шапку)
        raw_list = open(os.path.expanduser(a.sheets_file), 'rb').read()
        sids = []
        for ln in raw_list.decode('utf-8').splitlines():
            ln = ln.strip()
            if not ln or ln.startswith('#'):
                continue
            c = ln.split('\t')
            sids.append('%s-%s' % (c[0], c[1]) if len(c) > 1 and c[1].isdigit() else c[0])
        snap_list = hashlib.sha256(raw_list).hexdigest()
    if a.skip_done:                                             # T-176: готовые листы прежних запусков повторно не читаем
        done_ids = {sid for d in a.skip_done for sid in sids if os.path.exists('%s/vetka-a/raw/opus/%s__b.txt' % (os.path.expanduser(d), sid))}
        sids = [s for s in sids if s not in done_ids]
    if a.cap_sheets is not None and len(sids) > a.cap_sheets:
        print('отказ: листов %d > потолка --cap-sheets %d' % (len(sids), a.cap_sheets))
        return 2
    if a.reader == 'agent' and a.fake:
        print('отказ: --reader agent несовместим с --fake')
        return 2
    tag = datetime.datetime.now(datetime.timezone(datetime.timedelta(0))).strftime('%Y%m%d-%H%M')
    try:
        from zoneinfo import ZoneInfo
        tag = datetime.datetime.now(ZoneInfo('Europe/London')).strftime('%Y%m%d-%H%M')
    except Exception:  # noqa: BLE001 — нет tzdata: время UTC, это та же Лондон зимой; в шапке не скрываем
        pass
    out = os.path.abspath(os.path.expanduser(a.out)) if a.out else W + '/sb100/' + tag + ('-dry' if a.dry else '')
    if os.path.exists(out + '/table.tsv'):
        print('отказ: в %s уже есть table.tsv — укажите другую --out (старое не перезаписываю)' % out)
        return 2

    # ---- код: только из снимка ----
    if a.snap:
        vdir = os.path.abspath(os.path.expanduser(a.snap))
        n, bad = verify_snapshot(vdir)
        if n is None or bad:
            print('отказ: снимок %s не сошёлся с SHA256SUMS: %s' % (vdir, bad))
            return 2
        snap_line = 'СНИМОК КОДА: %s (%d файлов, SHA256SUMS сошлись)' % (os.path.relpath(vdir, W), n)
    elif a.dry:
        vdir = LIVE_V
        snap_line = 'СНИМКА НЕТ — СУХОЙ ПРОГОН НА ЖИВОМ КОДЕ voronka (боевой запуск без --snap отказывает)'
    else:
        print('отказ: боевой запуск только с --snap voronka/versii/<время> (код — из снимка)')
        return 2
    os.environ['VORONKA_DIR'] = vdir
    os.environ['SB_PLANS_DIR'] = plans
    os.environ.update(chistka_env(vdir))                        # выключатели chistka_otveta.json снимка
    os.environ['VETKA_MAX_TOK'] = '32000'
    os.makedirs(out + '/vetka-a/input', exist_ok=True)
    cache = out + '/words_flags.json'                         # кэш флага «слова на листе»: стартовая копия из снимка, промахи — сюда
    if os.path.exists(vdir + '/words_flags.json') and not os.path.exists(cache):
        shutil.copy(vdir + '/words_flags.json', cache)
    os.environ['WORDS_FLAGS_CACHE'] = cache
    sys.path.insert(0, vdir)
    sys.path.insert(1, NC)
    sys.path.insert(2, UST)
    import cv2  # noqa: E402,F401
    from PIL import Image  # noqa: E402
    import clean_all as CA  # noqa: E402  (из снимка)
    import vetka_a_12d as V12D  # noqa: E402  (HINT — текст подсказки GPT из T-98/10)
    hint = V12D.HINT
    import ru_eval as RE  # noqa: E402
    import vetka_a_eval as E  # noqa: E402
    import storozh as S  # noqa: E402
    ZP = None                                                  # висячая запятая в ответе читалки — не отказ чтения (zapyataya.py из --agent-dir)
    try:
        sys.path.append(os.path.abspath(os.path.expanduser(a.agent_dir or os.path.join(os.path.dirname(__file__), '..'))))
        import zapyataya as ZP
        ZP.vstroit(E)
    except Exception as e:  # noqa: BLE001
        print('защита от висячей запятой не встала: %s: %s' % (type(e).__name__, str(e)[:120]), flush=True)
    if os.path.dirname(os.path.abspath(CA.__file__)) != vdir:
        print('отказ: clean_all взят не из снимка:', CA.__file__)
        return 2
    A = out + '/vetka-a'
    E.A = A
    if a.labels_dir:
        RE.VK = os.path.abspath(os.path.expanduser(a.labels_dir))
    if a.labels5:                                              # подписи листа — labels5 из папки прогона: <out>/vlm2/<id>/labels5.json
        RE.VK = out
        os.environ['LABELS_SRC'] = 'labels5'
    prompt0, zadanie = prochitat_prompt(a.prompt, __file__)
    with open(out + '/prompt.json', 'w', encoding='utf-8') as f:
        json.dump(zadanie, f, ensure_ascii=False)
    print('задание чтения: %s · sha256 %s · %s' % (zadanie['imya'], zadanie['sha256'], zadanie['put']), flush=True)

    est_total = (sum(EST.values()) + (EST['labels5'] if a.labels5 else 0.0)) * len(sids)
    head = ['T-98/16 · прогон субботних листов · %s (Лондон) · режим: %s' % (tag, 'СУХОЙ (моделей не зовём)' if a.dry else 'БОЕВОЙ'),
            snap_line,
            'листов: %d · папка листов: %s · выход: %s' % (len(sids), plans, out),
            'потолок денег (все платные шаги): $%.2f · оценка по прошлым замерам: %d × (Opus $%.3f + GPT $%.3f%s) = $%.1f · стоп при > %d отказов подряд · параллельно %d' % (
                a.cap, len(sids), EST['opus'], EST['gpt'], (' + подписи labels5 $%.4f' % EST['labels5']) if a.labels5 else '', est_total, a.max_fails, a.par),
            ('подписи листа: ВЗЯТЫ ГОТОВЫЕ labels5 из %s/vlm2, заново НЕ читались (сухой прогон, сети нет; цена — из журнала их чтения) — П1/П2/П7 работают' % (
                os.path.abspath(os.path.expanduser(a.labels5_from)) if a.labels5_from else W + '/voronka')) if (a.labels5 and a.dry) else   # T-176: в сухом прогоне шапка не должна говорить «читаем»
            ('подписи листа: ШАГ labels5 (reader_v2 из снимка, потолок шага $%.2f) — П1/П2/П7 работают' % a.labels5_cap) if a.labels5 else
            'подписи листа: ШАГА НЕТ (флаг --labels5 не задан) — у листов без готовых подписей П1/П2/П7 «проверить нечем» (класс Д)',
            'чистка: CLEAN_E004=%s CLEAN_NAMES=%s, автоправка ВЫКЛ · ' % (os.environ['CLEAN_E004'], os.environ['CLEAN_NAMES']) +
            'флаг «слова на листе»: OCR (words_on_sheet, кэш sha256 файла листа)',
            'вне снимка (их SHA256): ' + ' · '.join('%s %s' % (os.path.basename(p), sha(p)[:12]) for p in (
                UST + '/run_sb100.py', UST + '/storozh.py', UST + '/storozh_rules.json', UST + '/vetka_a_eval.py', UST + '/vetka_a_run.py', UST + '/ru_eval.py')),
            'правила сторожа (storozh_rules.json): жёсткие звонки Opus — %s; GPT — %s; остальное — справка; П4 — %s по геометрии (внутр. грани, без балконов; полоса %.2f…%.2f)' % (
                ','.join(S.RULES['hard_by_model']['opus']), ','.join(S.RULES['hard_by_model']['gpt']), S.RULES['p4']['mode'], S.RULES['p4']['band']['lo'], S.RULES['p4']['band']['hi'])] + THR_LINES
    AG = None
    UV = None
    if a.reader == 'agent':                                     # T-176: читатель Opus — агент по подписке; GPT и подписи не зовём; деньги 0
        if not a.agent_dir:
            print('отказ: --reader agent требует --agent-dir (папка с opus_agent.py)')
            return 2
        sys.path.insert(3, os.path.abspath(os.path.expanduser(a.agent_dir)))
        import opus_agent as AG  # noqa: E402
        import uvelich as UV  # noqa: E402  (v5: лист ДЛЯ МОДЕЛИ — увеличение/контраст; пороги и выключатели — tools/floorplan/uvelich_rules.json)
        global JOBS
        try:
            AG.set_effort(a.agent_effort)                       # усилие — параметром, одно на пачку
            if a.labels5:
                AG.labels5_budget(a.labels5_cap, a.cap)         # > $3 при агенте — отказ с причиной (до первого вызова)
        except AG.AgentStop as e:
            print('отказ: %s' % e)
            return 2
        inp_vars = [v for _k, v in JOBS]                        # входные картинки обеих версий (b и d): замороженный сторож читает __d.jpg, хотя GPT не зовём
        JOBS = AG.jobs_for('agent', JOBS)
        n_add = sum(1 for s in sids if AG.has_addendum(plans, s))
        head.append('ЧИТАТЕЛЬ OPUS: АГЕНТ ПО ПОДПИСКЕ (claude -p, %s, усилие %s, без инструментов; деньги: %s; GPT не вызывается) · opus_agent.py %s' % (
            AG.MODEL, AG.EFFORT, ('0 на чтение листа; платны только подписи labels5, потолок $%.2f' % a.labels5_cap) if a.labels5 else '0', sha(AG.__file__)[:12]))
        head.append('добавка из объявления (dlya_llm): есть у %d из %d листов, НЕТ у %d — те отказ БЕЗ вызова «%s»' % (n_add, len(sids), len(sids) - n_add, AG.NO_ADDENDUM))
    if snap_list:
        shutil.copy(os.path.expanduser(a.sheets_file), out + '/sheets-snapshot.txt')
        head.append('СНИМОК СПИСКА ЛИСТОВ: %s · sha256 %s · листов к чтению %d%s' % (os.path.basename(a.sheets_file), snap_list[:16], len(sids), (' (готовые из %s пропущены)' % ', '.join(os.path.basename(d.rstrip('/')) for d in a.skip_done)) if a.skip_done else ''))
    eye = random.Random(a.seed).sample(sorted(sids), min(a.n_eye, len(sids)))
    head.append('глаз на %d случайных (seed=%d): %s' % (len(eye), a.seed, ', '.join(eye)))
    open(out + '/glaz10.txt', 'w', encoding='utf-8').write('seed=%d\n' % a.seed + '\n'.join(eye) + '\n')
    print('\n'.join(head), flush=True)

    # ---- вход: картинки листов (прозрачный → белый, JPEG q92, как у воронки) ----
    imgs, texts, pasporta = {}, {}, {}
    for sid in sids:
        im = Image.open(sheet_file(plans, sid))
        if im.mode in ('RGBA', 'LA', 'P'):
            im = im.convert('RGBA')
            im = Image.alpha_composite(Image.new('RGBA', im.size, (255, 255, 255, 255)), im)
        if AG is not None:                                   # агент: оба имени (b и d) — тот же файл; GPT не зовём, сторож __d.jpg читает
            AG.save_input_jpegs(im, A, sid, inp_vars)
        else:
            for _k, var in JOBS:
                im.convert('RGB').save('%s/input/%s__%s.jpg' % (A, sid, var), 'JPEG', quality=92)
        imgs[sid] = open('%s/input/%s__b.jpg' % (A, sid), 'rb').read()
        if UV is not None:                           # v5: байты, уходящие МОДЕЛИ; __b/__d.jpg (сторож, наложение, привязка) НЕ трогаем
            imgs[sid], _m = UV.for_model(im)
            pasporta[sid] = {'razmer_do': _m['razmer_do'], 'razmer_posle': _m['razmer_posle']}
            _ps = _m.get('plosk_svet') or {}                 # шаг «свет + штрихи» ДО увеличения (TG 6958): ostavit есть — сторож оставил исходный
            if _m['razmer_posle'] != _m['razmer_do'] or _m['kontrast'] or 'ostavit' not in _ps:
                open('%s/input/%s__m.jpg' % (A, sid), 'wb').write(imgs[sid])
            AG.IMG_META[_m['sha256']] = {'k': _m['k'], 'razmer_do': _m['razmer_do'], 'razmer_posle': _m['razmer_posle'], 'kontrast': 'да' if _m['kontrast'] else 'нет',
                                         'kontrast_clip': _m['clip'], 'kontrast_myagko': _m['myagko'], 'razmah': _m['razmah'], 'rms': _m['rms'],
                                         'uvelich_on': _m['uvelich_on'], 'kontrast_on': _m['kontrast_on'], 'prokhody_on': _m['prokhody_on'],
                                         'p10_do': _m['p10_do'], 'p10_posle': _m['p10_posle'], 'k_pochemu': _m['k_pochemu'], 'prokhody_n': _m.get('prokhody_n'), 'shtrikh_sten': _m.get('shtrikh_sten'),
                                         'plosk_svet': 'нет' if 'ostavit' in _ps else 'да', 'plosk_prichina': _ps.get('ostavit'), 'plosk_kuski': _ps.get('kuski'),
                                         'plosk_dark_do': _ps.get('dark_do'), 'plosk_dark_posle': _ps.get('dark_posle'),
                                         'plosk_skelet': _ps.get('skelet_dolya'), 'plosk_nepreryvnost': _ps.get('nepreryvnost')}
            try:                                             # нет модуля, старый kuski.py в снимке, любой сбой — лист читается без кусков (ответ 16 § 3)
                import kuski as KU                           # § 13: лист + до 4 увеличенных кусков в одном вызове; выключено (kuski_rules.json#on) — сообщение прежнее байт в байт
                _km = KU.polozhit(AG, im.convert('RGB'), _m)
            except Exception as e:  # noqa: BLE001
                _km = {'kuski_on': False, 'kuski_n': 0, 'kuski_pochemu': 'сбой кусков: %s: %s' % (type(e).__name__, str(e)[:120])}
                getattr(AG, 'KUSKI', {}).pop(_m['sha256'], None)
                AG.IMG_META.setdefault(_m['sha256'], {}).update(_km)
            if _km.get('kuski_on') or 'сбой' in str(_km.get('kuski_pochemu')):
                print(sid, 'куски:', _km.get('kuski_n'), _km.get('kuski_pochemu'), flush=True)
        texts[sid] = s_razmerom(prompt0, imgs[sid]) + addendum(plans, sid) + pripiska_gemini(plans, sid)

    # ---- шаг 1: чтение двумя моделями (или подстановка сохранённых ответов) ----
    lk = threading.Lock()
    state = {'fails': 0, 'stop': None, 'reserved': 0.0, 'worst': dict(WORST)}      # worst — цена худшего вызова по модели; растёт, если фактический вызов дороже (T-98/19: потрачено не должно быть > потолка)
    calls = {}                                             # (sid, key) → запись о вызове
    if a.dry:
        old = {}
        for ln in open(a.dry_from + '/calls.jsonl', encoding='utf-8'):
            r = json.loads(ln)
            if r.get('ok'):
                old[(r['id'], {'anthropic/claude-opus-5.5': 'opus', 'openai/gpt-6.2-sol': 'gpt'}.get(r['model']))] = r
        for sid in sids:
            for key, var in JOBS:
                cid = '%s__%s' % (sid, var)
                src = '%s/raw/%s/%s.txt' % (a.dry_from, key, cid)
                if not os.path.exists(src):
                    calls[(sid, key)] = {'ok': False, 'error': 'нет сохранённого ответа %s' % src, 'usd': 0.0, 'sec': None}
                    continue
                os.makedirs('%s/raw/%s' % (A, key), exist_ok=True)
                shutil.copy(src, '%s/raw/%s/%s.txt' % (A, key, cid))
                r = old.get((cid, key), {})
                calls[(sid, key)] = {'ok': True, 'usd': r.get('usd') or 0.0, 'sec': r.get('sec'), 'dry': True}
    else:
        import vetka_a_run as R
        R.A = A
        R.MAX_TOK = 32000
        if AG is not None:                                 # T-176: подмена платного R.one агентом; до первого листа — контроль среды (программа, подписка, накладные токены, счётчик лимита)
            try:
                pf = AG.preflight(out, a.agent_effort)
            except AG.AgentStop as e:
                print('отказ: агент не готов — %s' % e)
                return 2
            AG.attach(R, out)
            head.append('агент: вход %s · программа %s · накладные входные токены контроля %s · убрано из окружения: %s' % (
                pf['вход'], pf['версия'], pf['накладные входные токены'], ', '.join(pf['убраны из окружения']) or 'ничего (ключей в окружении не было)'))
            print(head[-1], flush=True)
        if a.fake:                                        # проверка стопов БЕЗ сети и без денег: R.one заменён заглушкой (ключ шлюза не используется)
            def fake_one(cid, key, prompt, img):
                ok = a.fake == 'pay'
                usd = WORST[key] if ok else 0.0                        # заглушка платит РОВНО худший вызов модели: проверяем логику потолка, а не недооценку цены
                if ok:                                     # ответ берём из сохранённых, чтобы шаг 2 прошёл
                    src = '%s/raw/%s/%s.txt' % (a.dry_from, key, cid)
                    if os.path.exists(src):
                        os.makedirs('%s/raw/%s' % (A, key), exist_ok=True)
                        shutil.copy(src, '%s/raw/%s/%s.txt' % (A, key, cid))
                    else:
                        ok = False
                rec = {'id': cid, 'model': R.MODELS[key], 'ok': ok, 'usd': usd if ok else 0.0, 'sec': 0.1, 'error': None if ok else 'заглушка --fake'}
                with R.lock:
                    R.spent[0] += rec['usd']
                    with open(A + '/calls.jsonl', 'a') as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
                print(cid, key, 'ok(заглушка)' if ok else 'СБОЙ(заглушка)', flush=True)
                return ok
            R.one = fake_one
        tasks = [(sid, key, var) for sid in sids for key, var in JOBS]

        def go(t):
            sid, key, var = t
            cid = '%s__%s' % (sid, var)
            if os.path.exists('%s/raw/%s/%s.txt' % (A, key, cid)):
                calls[(sid, key)] = {'ok': True, 'usd': 0.0, 'sec': None, 'note': 'ответ уже был (повтора нет)'}
                return
            if AG is not None and not AG.has_addendum(plans, sid):     # T-176: нет добавки из объявления — отказ БЕЗ вызова; в счёт «отказов подряд» не идёт (вызова не было)
                AG.refuse_no_addendum(cid, key)
                calls[(sid, key)] = {'ok': False, 'usd': 0.0, 'sec': 0.0, 'error': AG.NO_ADDENDUM}
                return
            with lk:
                if state['stop'] or os.path.exists(out + '/STOP'):
                    state['stop'] = state['stop'] or 'файл STOP'
                    return
                if state['fails'] > a.max_fails:
                    state['stop'] = '%d отказов подряд' % state['fails']
                    return
                if R.spent_total() + state["reserved"] + state['worst'][key] > model_cap:        # потрачено + уже в работе (по худшему) + худший следующий ≤ потолка, иначе стоп
                    state['stop'] = 'потолок $%.2f (потрачено $%.3f + в работе/резерв $%.2f)' % (model_cap, R.spent_total(), state["reserved"] + state['worst'][key])
                    return
                state['reserved'] += state['worst'][key]
                held = state['worst'][key]
            before = time.time()
            ok = False
            try:
                ok = R.one(cid, key, texts[sid] + (hint if var == 'd' else ''), imgs[sid])
            finally:
                with lk:
                    state['reserved'] -= held
                    state['fails'] = 0 if ok else state['fails'] + 1
            rec = {}
            for ln in open(A + '/calls.jsonl', encoding='utf-8'):
                r = json.loads(ln)
                if r['id'] == cid:
                    rec = r
            calls[(sid, key)] = {'ok': ok, 'usd': rec.get('usd') or 0.0, 'sec': rec.get('sec') or round(time.time() - before, 1), 'error': rec.get('error'), 'finish': rec.get('finish'),
                           'tin': rec.get('tokens_in'), 'tout': rec.get('tokens_out'), 'usd_list': rec.get('usd_list')}
            with lk:
                if (rec.get('usd') or 0.0) > state['worst'][key]:          # вызов дороже, чем считали: резерв для следующих растёт, факт — в журнал
                    print('ВНИМАНИЕ: вызов %s %s стоил $%.3f > худшего $%.3f — резерв поднят' % (cid, key, rec['usd'], state['worst'][key]), flush=True)
                    state['worst'][key] = rec['usd']
                if R.spent_total() > model_cap and not state['stop']:
                    state['stop'] = 'потолок $%.2f ПРЕВЫШЕН (потрачено $%.3f)' % (model_cap, R.spent_total())
        with ThreadPoolExecutor(a.par) as ex:
            list(ex.map(go, tasks))
        print('шаг 1 готов: потрачено $%.3f · стоп: %s' % (R.spent_total(), state['stop'] or 'нет'), flush=True)
        if a.fake and R.spent_total() > model_cap + 1e-9:                      # самопроверка потолка (--fake): итог ≤ потолка, иначе ошибка
            print('ОШИБКА самопроверки: потрачено $%.3f > потолка $%.2f' % (R.spent_total(), model_cap), flush=True)
            return 3

    # ---- шаг 1б (T-98/17, за флагом --labels5): подписи листа читателем reader_v2 из снимка → <out>/vlm2/<id>/labels5.json ----
    lab = {}                                               # sid → {'ok', 'usd', 'sec'}
    lab_stop = None
    if a.labels5:
        l5dir = out + '/vlm2'
        os.makedirs(l5dir, exist_ok=True)
        spent_models = 0.0
        if not a.dry:
            spent_models = R.spent_total()
        l5_budget = AG.labels5_budget(a.labels5_cap, a.cap, spent_models) if AG is not None else min(a.labels5_cap, a.cap - spent_models)
        if a.dry or a.fake:                                 # сухой/заглушка: готовые labels5 прошлых прогонов (живая vlm2), цена — из их журнала, сети нет
            for sid in sids:
                src = ('%s/vlm2/%s' % (os.path.abspath(os.path.expanduser(a.labels5_from)), sid)) if a.labels5_from else '%s/voronka/vlm2/%s' % (W, sid)   # T-176: подписи агентной стороны — и у платной
                if os.path.exists(src + '/labels5.json'):
                    os.makedirs('%s/%s' % (l5dir, sid), exist_ok=True)
                    shutil.copy(src + '/labels5.json', '%s/%s/labels5.json' % (l5dir, sid))
                    rr = [json.loads(x) for x in open(src + '/calls.jsonl', encoding='utf-8') if x.strip()] if os.path.exists(src + '/calls.jsonl') else []
                    lab[sid] = {'ok': True, 'usd': (rr[-1].get('usd') or 0.0) if rr else 0.0, 'sec': (rr[-1].get('sec') if rr else None), 'dry': True}
                else:
                    lab[sid] = {'ok': False, 'usd': 0.0, 'sec': None, 'error': 'нет готового labels5 у этого листа'}
        else:
            if 'READER2_OUT' not in open(vdir + '/reader_v2.py', encoding='utf-8').read():
                print('отказ: reader_v2.py в снимке без READER2_OUT/READER2_PLANS (снимок старше правки T-98/17) — нужен новый снимок')
                return 2
            import subprocess
            lk2 = threading.Lock()
            st2 = {'fails': 0, 'stop': None}
            env2 = dict(os.environ, READER2_OUT=l5dir, READER2_PLANS=plans)

            def ledger():
                p = l5dir + '/ledger.jsonl'
                return sum(json.loads(x).get('usd') or 0.0 for x in open(p, encoding='utf-8') if x.strip()) if os.path.exists(p) else 0.0

            def read5(sid):
                with lk2:
                    if st2['stop'] or os.path.exists(out + '/STOP'):
                        st2['stop'] = st2['stop'] or 'файл STOP'
                        return
                    if st2['fails'] > a.max_fails:
                        st2['stop'] = 'подписи: %d отказов подряд' % st2['fails']
                        return
                    if (AG.labels5_may_call(ledger(), l5_budget) if AG is not None else ledger() + 0.07 > l5_budget):         # худший замеренный вызов $0,054 → резерв $0,07
                        st2['stop'] = 'подписи: потолок шага $%.2f (потрачено $%.3f)' % (l5_budget, ledger())
                        return
                have = os.path.exists('%s/%s/labels5.json' % (l5dir, sid))
                if not have:
                    r2 = subprocess.run([sys.executable, '-I', vdir + '/reader_v2.py', '--cap', '%.3f' % l5_budget, '--total-cap', '%.3f' % l5_budget, sid],
                                        env=env2, capture_output=True, text=True, timeout=400)
                    have = os.path.exists('%s/%s/labels5.json' % (l5dir, sid))
                    if not have:
                        print(sid, 'подписи: СБОЙ', (r2.stdout + r2.stderr)[-160:].replace('\n', ' '), flush=True)
                with lk2:
                    st2['fails'] = 0 if have else st2['fails'] + 1
                rr = []
                cp = '%s/%s/calls.jsonl' % (l5dir, sid)
                if os.path.exists(cp):
                    rr = [json.loads(x) for x in open(cp, encoding='utf-8') if x.strip()]
                lab[sid] = {'ok': have, 'usd': (rr[-1].get('usd') or 0.0) if rr else 0.0, 'sec': (rr[-1].get('sec') if rr else None), 'error': None if have else 'labels5 не получен'}
            with ThreadPoolExecutor(a.par) as ex:
                list(ex.map(read5, sids))
            lab_stop = st2['stop']
        print('шаг 1б (подписи labels5): листов с подписями %d из %d · $%.4f · стоп: %s' % (sum(1 for v in lab.values() if v['ok']), len(sids), sum(v['usd'] for v in lab.values()), lab_stop or 'нет'), flush=True)

    # ---- шаг 2: разбор → чистка → сторож (по одному листу, наши ядра) ----
    rows = []
    for sid in sids:
        row = {'лист': sid, 'глаз': 'да' if sid in eye else '', 'lab_usd': (lab.get(sid) or {}).get('usd') or 0.0}
        for key, var in JOBS:
            cid = '%s__%s' % (sid, var)
            c = calls.get((sid, key)) or {'ok': False, 'error': 'не вызывался (стоп: %s)' % state['stop'], 'usd': 0.0, 'sec': None} if not a.dry else calls[(sid, key)]
            row[key + '_usd'], row[key + '_sec'] = c.get('usd') or 0.0, c.get('sec')
            if key == 'opus':
                row['tin'], row['tout'], row['usd_list'] = c.get('tin'), c.get('tout'), c.get('usd_list')
            if not c.get('ok'):
                row[key] = 'отказ: ' + str(c.get('error') or c.get('finish') or '?')[:80]
                continue
            d = '%s/%s/%s' % (out, sid, key)
            os.makedirs(d, exist_ok=True)
            try:
                r = E.evaluate(cid, key)
                shutil.copy('%s/raw/%s/%s.txt' % (A, key, cid), d + '/answer.txt')
                pj = '%s/plan/%s/%s.json' % (A, key, cid)
                plan = json.load(open(pj, encoding='utf-8')) if os.path.exists(pj) else None
                if plan is None:
                    row[key] = 'отказ: ответ не разобрался (нет plan.json)'
                    continue
                shutil.copy(pj, d + '/plan.json')
                zp = ZP.skolko(E, open(d + '/answer.txt', encoding='utf-8').read()) if ZP else 0
                if zp:
                    print('%s %s: исправлена запятая (висячих: %d)' % (cid, key, zp), flush=True)
                if key == 'opus':                                   # точки читателя (T-20261207-17): tochki.json рядом с планом ДО замера; в ответе их нет — ничего не пишется
                    try:
                        import tochki as TCH
                        TCH.zapisat(d, plan, pasporta.get(sid), sheet_file(plans, sid))
                    except Exception as e:  # noqa: BLE001 — старый снимок без модуля или сбой: замер как раньше
                        print('точки %s: %s: %s' % (sid, type(e).__name__, str(e)[:100]))
                words = CA.words_from_sheet(sheet_file(plans, sid))
                plan2, rep = CA.clean_all(plan, words)              # e004/names — из окружения (оба =1)
                json.dump(plan2, open(d + '/plan-clean.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                ov = None
                if key == 'opus' and not a.no_overlay:               # T-98/19 (Fable 17 §7): статус наложения ответа на лист; звонки по устройству — только с «легло»; столбцы лишнее/пропущено — в тени
                    try:
                        import overlay_status as OV                  # из снимка (vdir в sys.path[0])
                        ov = OV.column(OV.measure(d + '/plan-clean.json', sheet_file(plans, sid), d + '/overlay'))
                    except Exception as e:  # noqa: BLE001 — сбой наложения: «не проверено» с причиной (не брак), строка идёт дальше
                        ov = {'overlay_status': 'не проверено', 'причина': 'сбой: %s: %s' % (type(e).__name__, str(e)[:100])}
                    row['overlay'] = ov
                    json.dump(ov, open(d + '/overlay.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
                g = S.guard(sid, var, key, plan2, '%s/%s/%s' % (sid, var, key), overlay=(ov or {}).get('overlay_status'), **({'ov': ov} if 'ov' in S.guard.__code__.co_varnames[:S.guard.__code__.co_argcount] else {}))      # ov (числа наложения) — только если сторож снимка его принимает (старые снимки — без)
                g['чистка'] = {'слова_на_листе': words, 'отчёт': {k: v for k, v in rep.items() if k in ('CLEAN_E004', 'CLEAN_NAMES')}}
                g['validate'] = (r or {}).get('validate')
                json.dump(g, open(d + '/guard.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
                row['g_' + key] = g
                if key == 'opus':                                   # T-98/19: основа мерки — Opus; поломки руками на ответе после чистки
                    row['opus_plan'], row['opus_plan2'] = plan, plan2
                    row['breaks'] = S.break_control(sid, var, key, plan2, '%s/%s/%s' % (sid, var, key), base=g)
                    json.dump(row['breaks'], open(d + '/breaks.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                row[key] = verdict(g)
                row[key + '_why'] = g.get('исход', '')
                row[key + '_cls'] = g.get('класс', '')
            except Exception as e:  # noqa: BLE001 — сбой разбора/сторожа: в таблицу строкой, прогон идёт дальше
                row[key] = 'сбой разбора: %s: %s' % (type(e).__name__, str(e)[:100])
        rows.append(row)
        print(sid, '| Opus:', row.get('opus'), '| GPT+сторож:', row.get('gpt'), flush=True)

    # ---- таблица ----
    if a.labels5_from:
        head.append('подписи листа у этой стороны — ТЕ ЖЕ, что у агентной: labels5 из %s/vlm2 (сравнение шага Б честное)' % os.path.abspath(os.path.expanduser(a.labels5_from)))
    if AG is not None:                                           # T-176: усилие и расхождение числом (рассуждений на лист: агент / платный — из журнала платной стороны по тем же листам) — в шапку таблицы
        cl = [json.loads(x) for x in open(A + '/calls.jsonl', encoding='utf-8') if x.strip()] if os.path.exists(A + '/calls.jsonl') else []
        head.append(AG.effort_line(cl, AG.paid_think(a.dry_from + '/calls.jsonl', sids)))      # платное — из журнала платной стороны по тем же листам, не константа
    tot = sum((r.get('opus_usd') or 0) + (r.get('gpt_usd') or 0) + r['lab_usd'] for r in rows)
    cols = ['лист', 'Opus проверено/звонок', 'GPT+сторож', 'наложение (Opus)', 'лишнее, м (тень)', 'стена без комнаты (тень, справка)', 'время Opus, с', 'время GPT, с', '$ Opus', '$ GPT', '$ подписи', '$ лист', 'класс', 'глаз(10)']
    if AG is not None:                                       # T-176: столбцы агента (токены, цена по прейскуранту — для сравнения; деньги не тратились)
        cols = cols + ['добавка есть/нет', 'токены вх', 'токены вых', '$ по прейскуранту (не списано)']
    lines = []
    for r in rows:
        ov = r.get('overlay') or {}
        lines.append([r['лист'], r.get('opus', '—'), r.get('gpt', '—'), ov.get('overlay_status', '—' if a.no_overlay else ''), ov.get('лишнее_м'), ('; '.join(str(x) for x in (ov.get('стена_без_комнаты') or [])) or None),
                      r.get('opus_sec'), r.get('gpt_sec'), '%.4f' % r['opus_usd'], '%.4f' % r.get('gpt_usd', 0.0), '%.4f' % r['lab_usd'],
                      '%.4f' % (r['opus_usd'] + r.get('gpt_usd', 0.0) + r['lab_usd']), r.get('gpt_cls') or r.get('opus_cls') or '', r['глаз']]
                     + ([('есть' if AG.has_addendum(plans, r['лист']) else 'НЕТ'), r.get('tin'), r.get('tout'), r.get('usd_list')] if AG is not None else []))
    st_n = {s: sum(1 for r in rows if (r.get('overlay') or {}).get('overlay_status') == s) for s in ('легло', 'частично', 'не легло', 'не проверено')}
    n_ov = sum(st_n.values())
    ov_line = ('наложение Opus на лист: легло %d · частично %d · не легло %d · НЕ ПРОВЕРЕНО %d из %d (%.0f %%; браком не считается; > %d %% — проверка покрывает слишком мало; звонки по устройству %s — только с «легло», с остальных идут в справку)' % (
        st_n['легло'], st_n['частично'], st_n['не легло'], st_n['не проверено'], n_ov, 100.0 * st_n['не проверено'] / n_ov if n_ov else 0.0, round(100 * S.RULES['overlay_gate']['warn_unverified_share']),
        ','.join(S.RULES['overlay_gate']['features']))) if n_ov else 'наложение: не считалось (--no-overlay)'
    with open(out + '/table.tsv', 'w', encoding='utf-8') as f:
        f.write('# ' + '\n# '.join(head) + '\n')
        f.write('\t'.join(cols) + '\n')
        for ln in lines:
            f.write('\t'.join('' if x is None else str(x) for x in ln) + '\n')
    n_ok = {k: sum(1 for r in rows if (r.get(k) or '').startswith('проверено')) for k in ('opus', 'gpt')}
    n_bell = {k: sum(1 for r in rows if (r.get(k) or '').startswith('звонок')) for k in ('opus', 'gpt')}
    n_ref = {k: sum(1 for r in rows if not (r.get(k) or 'отказ').startswith(('проверено', 'звонок'))) for k in ('opus', 'gpt')}
    with open(out + '/table.md', 'w', encoding='utf-8') as f:
        f.write('# ' + head[0] + '\n\n' + '\n'.join('- ' + h for h in head[1:]) + '\n\n')
        f.write('| ' + ' | '.join(cols) + ' |\n|' + '---|' * len(cols) + '\n')
        for ln in lines:
            f.write('| ' + ' | '.join('' if x is None else str(x) for x in ln) + ' |\n')
        f.write('\n**Итого:** листов %d · Opus: проверено %d, звонок %d, прочее/отказ %d · GPT+сторож: проверено %d, звонок %d, прочее/отказ %d · $%.3f%s\n' % (
            len(rows), n_ok['opus'], n_bell['opus'], n_ref['opus'], n_ok['gpt'], n_bell['gpt'], n_ref['gpt'], tot, ' (сухой прогон: $ — из прошлых вызовов, новых трат нет)' if a.dry else ''))
        if AG is not None:                                   # T-176: счёт агента в шапку итога — есть/нет добавки, отказы по видам (ни один не молчит)
            ref = {}
            for r in rows:
                if (r.get('opus') or '').startswith('отказ'):
                    ref[r['opus'][:60]] = ref.get(r['opus'][:60], 0) + 1
            n_add = sum(1 for r in rows if AG.has_addendum(plans, r['лист']))
            f.write('\n**АГЕНТ ПО ПОДПИСКЕ (деньги 0, GPT не вызывался):** листов %d · добавка из объявления есть %d / НЕТ %d · отказы по видам: %s · токены вх %s / вых %s\n' % (
                len(rows), n_add, len(rows) - n_add, '; '.join('%s — %d' % kv for kv in sorted(ref.items())) or 'нет',
                sum(r.get('tin') or 0 for r in rows), sum(r.get('tout') or 0 for r in rows)))
        if AG is not None or a.outcomes:                         # T-176: «без правки и верно» = проверено И легло (проверено при «не легло» — отдельной строкой, в верные не идёт)
            sys.path.insert(3, os.path.abspath(os.path.expanduser(a.agent_dir)))
            import opus_agent as _OA                              # noqa: E402 (при --outcomes без агента: --agent-dir обязателен)
            f.write('\n**' + _OA.outcomes_line(rows) + '**\n')
        f.write('\n**' + ov_line + '**\n')
        if state['stop']:
            f.write('\n**СТОП: %s.** Остальные листы не читались.\n' % state['stop'])
        if lab_stop:
            f.write('\n**СТОП шага подписей: %s.** У остальных листов подписей нет — П1/П2/П7 «проверить нечем».\n' % lab_stop)
        mt = meter(rows, out, a, S, os.path.abspath(a.glaz) if a.glaz else None, a.seed)
        f.write('\n## Мерка «проверка работает» (T-98/19; пороги — в шапке выше, записаны до счёта)\n\n' + '\n'.join(mt) + '\n')
        f.write('\n«Проверено» = сторож не звонит; «звонок» = звонок, не приговор (глаз решает). Класс Д = у листа нет подписей-площадей, сверка только с объявлением.\n')
    print('таблица:', out + '/table.md', '· итого $%.3f' % tot, '· стоп:', state['stop'] or 'нет')
    return 0


if __name__ == '__main__':
    sys.exit(main())
