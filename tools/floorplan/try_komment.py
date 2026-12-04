#!/usr/bin/env python3
"""Агент разбора комментариев владельца с /try (T-try-komment; план `try-skvoznoy-02` § «Комментарии владельца → разбор», TG 2007/2008).

Берёт необработанные строки журнала владельца с отметкой «комментарий для обучения» (`learn`, `owner_marks.py`) → на ПАЧКУ (≤ BATCH_MAX строк) ОДНА свежая
сессия `claude -p` по подписке (программа — `OPUS_AGENT_CLAUDE`, учётка той машины, где запущено; вызов — как у `opus_agent`: без инструментов, из пустой папки, без
наших настроек и памяти, из окружения убраны все ключи) → на каждую строку `<TRY_KOMMENT_OUT>/<номер>.md`:
  • класс косяка (закрытый список `KLASSY`);
  • шаг записи (`stepName` из `trace-try.jsonl` фактуры) + ДОСЛОВНАЯ цитата — код проверяет, что цитата есть в фактуре или в комментарии, нет — «⚠ не найдена»;
  • «общее правило?» — формулировка без привязки к листу/ID + «почему не подгонка», либо «нет/неясно» с причиной; что из этого уже известно (уроки, «чего не делать»);
  • чем проверить — набор (критерий отбора, НЕ листы владельца), мерка до счёта, автопроверка;
  • ❓ владельцу — с номерами и советом.
Фактура задания — `<TRY_KOMMENT_FAKTURA>/<id задания>/` (её пишет воркер /try, Э4; здесь только читается): лист `sheet.*`, ответы читателей (`labels5.json`,
`labels6-try.json`, `komnaty*.json`), `plan-clean.json`, `guard.json`, `answer.txt`, `result.json`, `trace-try.jsonl` (запись шагов, ADR-0013), `overlay*.png`.
Чего нет — отмечается в разборе, не выдумывается.

Агент НИЧЕГО не перезапускает и не правит: пишет только свои файлы в `<TRY_KOMMENT_OUT>` (разборы, `_vyzovy.jsonl`, `_raw/`, `viden.txt`); журнал владельца, фактура, репозиторий —
только чтение. Листы, на которых владелец оставил отметку (любую), — в `viden.txt` («видены»): для мерок больше не берутся.
«Модель поправит после проверки» (уроки 1033, 1052, 1084) агентом разбора не предлагается: диагноз и правило, не правка.

  python tools/floorplan/try_komment.py                  # необработанные строки журнала, пачками по BATCH_MAX
  python tools/floorplan/try_komment.py --obhod          # для обхода 30 мин: не больше OBHOD_BATCHES пачек, одна строка итога; крон/таймер здесь НЕ ставится
  python tools/floorplan/try_komment.py --nomer 9000007  # разобрать именно эту строку (повторно — с --снова)
  python tools/floorplan/try_komment.py --suho           # что ушло бы в агента (размеры), без вызова

Лимит: перед каждой пачкой — счётчик `limit-tekst --chisla`; неделя ≥ 60 % → стоп, 5 часов ≥ 70 % → пауза до следующего обхода (`--week-stop N` — осознанно выше).
Код возврата: 0 — всё разобрано/нечего; 1 — часть строк не разобрана (причины в `_vyzovy.jsonl`); 3 — пачку не начал/остановил лимит или вход не по подписке."""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import opus_agent as oa  # noqa: E402 — вызов claude -p, окружение без ключей, счётчик лимита
import owner_marks as om  # noqa: E402 — путь и формат журнала владельца

KNOPKA_LEARN = 'комментарий для обучения'                 # = owner_marks.KNOPKA['learn'] (ветка Э4)
TIP = 'otmetka-try'
BATCH_MAX = 5                                              # строк на одну сессию агента
OBHOD_BATCHES = 2                                          # пачек за один --obhod
MAX_FAILS = 2                                              # сколько раз строку не удалось разобрать — дальше только вручную (--snova)
TEXT_CAP = 5000                                            # символов одного файла фактуры в запросе
FAKTURA_CAP = 24000                                        # символов фактуры одного комментария в запросе
IMG_MAX = 3 * 1024 * 1024                                  # картинка крупнее — не прикладывается (скажем об этом в запросе)
TIMEOUT = 900
LESSON_CAP = 210                                           # символов урока в списке «известного»
JOB_RX = re.compile(r'^[A-Za-z0-9_-]{1,64}$')

KLASSY = {
    'стена_сдвинута': 'стена на плане не там, где на листе',
    'стена_выдумана': 'стены нет на листе, а у нас есть',
    'стена_пропущена': 'стена есть на листе, у нас нет',
    'дверь_пропущена': 'дверь/проход есть на листе, у нас нет',
    'дверь_лишняя_или_не_там': 'дверь поставлена не туда или которой нет',
    'окно_неверно': 'окно пропущено, лишнее или не там',
    'лоджия_неверно': 'лоджия/балкон: не взята, взята комнатой, неверная глубина',
    'комнаты_слиты': 'две комнаты стали одной (или комната потеряна)',
    'лишняя_комната': 'комната, которой на листе нет',
    'ниша_пропущена': 'ниша, шкаф, кладовая, шахта',
    'контур_косой_неточно': 'контур косой/неточный',
    'весь_план_мимо': 'план в целом не тот',
    'не_та_квартира': 'на листе несколько квартир/этажей — взята не та',
    'лист_фрагмент_или_обрезан': 'лист обрезан или фрагмент',
    'масштаб_размеры': 'масштаб, размеры, площадь не сходятся',
    'таблица_комнат': 'таблица Э2: названия, цифры, жёлтое, переспросы',
    'текст_человека': 'слова человека о размерах разобраны неверно или проигнорированы',
    'фото_качество': 'проверка/улучшение фото',
    'сторож_ошибся': 'сторож пропустил брак или забраковал годное',
    'страница_интерфейс': 'экран, кнопки, тексты, ход ожидания',
    'пожелание_не_косяк': 'не косяк: пожелание или вопрос',
    'иное': 'не подходит ни один — объяснить в «что не так»',
}
SHAGI_ZAPASNYE = ['labels5', 'labels6-try', 'ocr', 'razbor_teksta', 'proverka_foto', 'uluchshatel', 'agent_opus', 'storozh', 'masshtab', 'pravki_cheloveka', 'stranica', 'net_shaga']
TEXT_FILES = ['result.json', 'komnaty.json', 'komnaty-razbor.json', 'labels5.json', 'labels6-try.json', 'guard.json', 'plan-clean.json', 'answer.txt', 'breaks.json',
              'overlay.json', 'uluchsh/uluchsh.json', 'uluchsh/zadanie.txt']
SHEET_NAMES = ['sheet.jpg', 'sheet.jpeg', 'sheet.png', 'sheet.webp']
OVERLAY_NAMES = ['overlay.png', 'overlay/overlay.png', 'overlay.jpg']
ULUCHSH_NAMES = ['uluchsh/uluchsh.webp']                     # улучшенное фото улучшателя (T-try-S3 ч.2): `try_uluchshatel.v_fakturu` кладёт его в фактуру задания
TRACE_NAMES = ['trace-try.jsonl', 'run/trace-try.jsonl']
MEDIA = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}
SECRET_RX = re.compile(r'(sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._~+/=-]{8,}|(?i:(?:api[_-]?key|token|secret|authorization|password))["\']?\s*[:=]\s*["\']?(?:Bearer\s+|Basic\s+)?[^\s"\',}]{6,})')
MODEL_FIX_RX = re.compile(r'(модел\w*\s+(?:сама\s+)?(?:поправ|исправ|доработ)|перерисов\w+\s+(?:картинк|нейросет|моделью)|подогна\w+\s+под)', re.I)


class Stop(Exception):
    """Пачку нельзя начинать/продолжать (лимит, вход не по подписке, нет программы): причина — в тексте."""


# ───────────────────────── пути и журнал ─────────────────────────

def faktura_root(env=os.environ) -> Path:
    return Path(os.path.expanduser(env.get('TRY_KOMMENT_FAKTURA') or '~/remlab-logs/try-faktura'))


def out_root(env=os.environ) -> Path:
    return Path(os.path.expanduser(env.get('TRY_KOMMENT_OUT') or '~/remlab-logs/try-komment'))


def repo_root(env=os.environ) -> Path:
    return Path(os.path.expanduser(env.get('TRY_KOMMENT_REPO') or str(HERE.parents[1])))


def learn_rows(journal: Path) -> list[dict]:
    """Строки журнала владельца «комментарий для обучения» (по возрастанию номера; битые строки и чужие пропускаются)."""
    rows, seen = [], set()
    try:
        with open(journal, encoding='utf-8') as f:
            for ln in f:
                if TIP not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(r, dict) or r.get('t') != 'msg' or r.get('tip') != TIP or r.get('knopka') != KNOPKA_LEARN:
                    continue
                if not isinstance(r.get('id'), int) or r['id'] in seen:
                    continue
                seen.add(r['id'])
                rows.append(r)
    except OSError:
        return []
    return sorted(rows, key=lambda r: r['id'])


def all_mark_rows(journal: Path) -> list[dict]:
    """Все отметки владельца /try (любая кнопка) — для списка «видены»."""
    rows = []
    try:
        with open(journal, encoding='utf-8') as f:
            for ln in f:
                if TIP not in ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get('t') == 'msg' and r.get('tip') == TIP:
                    rows.append(r)
    except OSError:
        pass
    return rows


def viden_update(out: Path, rows: list[dict]) -> int:
    """Листы с отметками владельца → `<out>/viden.txt` («видены», для мерок не брать). Строка: ключ листа, задание, номер, время. Повтор дубль не пишет. → сколько добавлено."""
    p = out / 'viden.txt'
    have = set()
    try:
        for ln in open(p, encoding='utf-8'):
            if ln.strip() and not ln.startswith('#'):
                have.add(ln.split('\t')[0])
    except OSError:
        pass
    new = []
    for r in rows:
        key = str(r.get('list_sha') or r.get('zadanie') or '').strip()
        if key and key not in have:
            have.add(key)
            new.append('%s\t%s\t%s\t%s\n' % (key, r.get('zadanie') or '', r.get('id'), r.get('vremya') or ''))
    if new:
        out.mkdir(parents=True, exist_ok=True)
        head = '' if p.exists() else '# видены: листы, на которых владелец оставил отметку /try — для мерок больше не берутся (план try-skvoznoy-02)\n'
        with open(p, 'a', encoding='utf-8') as f:
            f.write(head + ''.join(new))
    return len(new)


def viden_count(out: Path) -> int:
    try:
        return sum(1 for ln in open(out / 'viden.txt', encoding='utf-8') if ln.strip() and not ln.startswith('#'))
    except OSError:
        return 0


def fails_of(out: Path) -> dict[int, int]:
    """Сколько раз строку не удалось разобрать (по `_vyzovy.jsonl`)."""
    n: dict[int, int] = {}
    try:
        for ln in open(out / '_vyzovy.jsonl', encoding='utf-8'):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            for k in (r.get('ne_razobrano') or {}):
                try:
                    n[int(k)] = n.get(int(k), 0) + 1
                except ValueError:
                    continue
    except OSError:
        pass
    return n


def todo_rows(rows: list[dict], out: Path, only=None, again=False) -> tuple[list[dict], list[int]]:
    """→ (что разбирать, номера, отложенные после MAX_FAILS неудач). Готово = есть `<номер>.md`."""
    fl = fails_of(out)
    todo, parked = [], []
    for r in rows:
        if only is not None and r['id'] not in only:
            continue
        if (out / f'{r["id"]}.md').exists() and not (again and only is not None):
            continue
        if only is None and fl.get(r['id'], 0) >= MAX_FAILS:
            parked.append(r['id'])
            continue
        todo.append(r)
    return todo, parked


# ───────────────────────── фактура ─────────────────────────

def scrub(s: str) -> str:
    """Ключи/токены/заголовки из текста фактуры — вон (запись шагов их не содержит, но фактура — чужие файлы)."""
    return SECRET_RX.sub('[убрано]', s)


def norm(s: str) -> str:
    return ' '.join(str(s).split())


def read_text(p: Path) -> str:
    try:
        return p.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


def faktura_dir(job, root: Path) -> Path | None:
    """Папка фактуры задания; id не по форме или путь вне корня — None (id приходит из журнала, ему не верим)."""
    if not isinstance(job, str) or not JOB_RX.match(job):
        return None
    d = (root / job)
    try:
        if root.resolve() not in d.resolve().parents:
            return None
    except OSError:
        return None
    return d if d.is_dir() else None


def trace_steps(d: Path) -> list[dict]:
    for nm in TRACE_NAMES:
        p = d / nm
        if p.is_file():
            steps = []
            for ln in read_text(p).splitlines():
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    steps.append(r)
            return steps
    return []


def step_digest(i: int, st: dict) -> dict:
    inp, outp = str(st.get('inputText') or ''), str(st.get('outputText') or '')
    return {'n': i, 'stepName': st.get('stepName'), 'kind': st.get('kind'), 'model': st.get('model'), 'promptId': st.get('promptId'),
            'promptVersion': st.get('promptVersion'), 'status': st.get('status'), 'latencyMs': st.get('latencyMs'), 'costUsd': st.get('costUsd'),
            'inputSha256': hashlib.sha256(inp.encode('utf-8')).hexdigest()[:12], 'inputText': scrub(inp)[:400], 'outputLen': len(outp), 'outputText': scrub(outp)[:900]}


def load_faktura(d: Path | None) -> dict:
    """Фактура задания: тексты (обрезанные для запроса и полные для проверки цитат), шаги записи, картинки. Папки нет — `missing`."""
    f = {'dir': str(d) if d else None, 'missing': d is None, 'files': [], 'texts': {}, 'full': {}, 'steps': [], 'images': [], 'step_names': []}
    if d is None:
        return f
    try:
        for p in sorted(d.rglob('*')):
            if p.is_file() and len(f['files']) < 60:
                f['files'].append((str(p.relative_to(d)), p.stat().st_size))
    except OSError:
        pass
    for nm in TEXT_FILES:
        p = d / nm
        if p.is_file():
            t = read_text(p)
            f['full'][nm] = t
            f['texts'][nm] = scrub(t)[:TEXT_CAP] + (' …[обрезано, всего %d симв.]' % len(t) if len(t) > TEXT_CAP else '')
    raw = trace_steps(d)
    f['steps'] = [step_digest(i, s) for i, s in enumerate(raw, 1)]
    f['step_names'] = [str(s.get('stepName')) for s in raw if s.get('stepName')]
    for s in raw:
        f['full']['trace:%s' % s.get('stepName')] = f['full'].get('trace:%s' % s.get('stepName'), '') + ' ' + str(s.get('inputText') or '') + ' ' + str(s.get('outputText') or '')
    for label, names in (('лист владельца', SHEET_NAMES), ('улучшенное фото (улучшатель)', ULUCHSH_NAMES), ('наш план поверх листа', OVERLAY_NAMES)):
        for nm in names:
            p = d / nm
            if p.is_file():
                f['images'].append((label, p))
                break
    return f


def image_block(p: Path):
    """→ (блок для запроса | None, примечание). Крупнее IMG_MAX или не тот тип — не прикладываем, говорим об этом."""
    ext = p.suffix.lower()
    if ext not in MEDIA:
        return None, 'формат %s не прикладывается' % ext
    try:
        b = p.read_bytes()
    except OSError as e:
        return None, 'не прочитана (%s)' % e
    if len(b) > IMG_MAX:
        return None, 'слишком большая (%d КБ)' % (len(b) // 1024)
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': MEDIA[ext], 'data': base64.b64encode(b).decode()}}, ''


# ───────────────────────── «известное» ─────────────────────────

def section(md: str, title: str) -> str:
    out, on = [], False
    for ln in md.splitlines():
        if ln.startswith('## '):
            if on:
                break
            on = ln[3:].strip().startswith(title)
            continue
        if on:
            out.append(ln)
    return '\n'.join(out).strip()


def known_text(repo: Path, extra: list[str] | None = None) -> str:
    """Что уже известно: уроки пробы (строка на урок), «чего не делать» плана, канон Этажей, плюс файлы `--izvestnoe`. Нет файла — пропуск, а не выдумка."""
    parts = []
    les = read_text(repo / '.memory_bank/lessons/floorplan-trial.md')
    lines = []
    for ln in les.splitlines():
        m = re.match(r'^- \*\*(\d+) \(([^)]*)\)\*\*\s*[—-]\s*(.*)$', ln)
        if m:
            lines.append('урок %s (%s): %s' % (m.group(1), m.group(2), norm(m.group(3))[:LESSON_CAP]))
    if lines:
        parts.append('## Уроки пробы агента (lessons/floorplan-trial.md; первые слова каждого)\n' + '\n'.join(lines))
    plan = read_text(repo / '.memory_bank/plans/try-skvoznoy-02.md')
    ne = section(plan, 'Чего не делать')
    if ne:
        parts.append('## Чего не делать (plans/try-skvoznoy-02.md)\n' + ne)
    canon = read_text(repo / '.memory_bank/core/etazhi-plans.md')
    if canon:
        parts.append('## Канон «Этажи» (core/etazhi-plans.md)\n' + canon[:4000])
    for e in extra or []:
        t = read_text(Path(os.path.expanduser(e)))
        if t:
            parts.append('## Дополнительно: %s\n%s' % (Path(e).name, t[:6000]))
    return '\n\n'.join(parts) or '(списка «известного» нет в репозитории — не утверждай, что что-то уже известно)'


# ───────────────────────── запрос ─────────────────────────

INSTR = '''Ты — агент разбора комментариев владельца с тестов страницы /try (план квартиры по листу → наш план). Владелец смотрит ГЛАЗАМИ и пишет «Комментарий для обучения».
Твоя работа — диагноз и общее правило, НЕ правка: ты ничего не перезапускаешь, не чинишь и не предлагаешь «пусть модель поправит после проверки» или «перерисуем картинкой».

Для КАЖДОГО комментария ниже ответь одним объектом. Порядок мысли:
1. Слова владельца — гипотеза. Сверь с фактурой (картинки: лист и наш план поверх листа; тексты: ответы читателей, план, сторож, запись шагов). Если фактура слов не подтверждает или фактуры нет — так и скажи (uverennost = nizkaya), класс предварительный.
   podtverzhdeno — подтверждает ли фактура то, что описал владелец: "da" | "net" | "ne_vidno" (словами в chto_ne_tak скажи, что именно видно на ЛИСТЕ и что на НАШЕМ ПЛАНЕ, по отдельности).
   Причину в нашем интерфейсе или в рисовании картинок называй, только если она видна в материалах; иначе — это вопрос, а не вывод.
   Картинка «наш план поверх листа» — наложение стен нашего плана на чернила листа: синяя линия — стена на линии листа, жёлтая — неполная, фиолетовая — сдвинута, КРАСНАЯ — выдуманная (у нас есть, на листе нет),
   ЗЕЛЁНОЕ — чернила листа, покрытые нашей стеной, ОРАНЖЕВОЕ — чернила листа, которых у нас нет (пропущено). На ней видны только стены; отсутствие значка двери на картинке — не доказательство, что двери нет в плане (смотри план-файлы).
   Сначала найди на картинке место, о котором говорит владелец, и посмотри, какого оно цвета: красный отрезок там — это класс «стена_выдумана», оранжевое — «пропущено».
2. klass — ОДИН основной из списка (ключ как есть), по СМЫСЛУ слов владельца: его глаз — главное свидетельство вида. Если фактура слов не подтвердила, класс всё равно по его словам,
   а сомнение — в podtverzhdeno, uverennost и ❓. «иное» — только если слова владельца ни в один класс не ложатся.
3. shag — какой шаг конвейера ПЕРВЫМ дал неверное: stepName из «записи шагов» комментария; записи нет — одно из запасного списка. tsitata — ДОСЛОВНАЯ строка (≥ 6 символов) из фактуры
   (ответ шага, файл) или из комментария, которая показывает косяк; tsitata_gde — откуда (имя файла или stepName или «комментарий»). Выдуманная цитата хуже пустой: код проверит дословно.
4. obshchee_pravilo.est = true, только если можно сформулировать условие БЕЗ листа, ID, города, номеров комнат — оно сработает на листах, которых мы не видели, и его можно проверить кодом.
   Это не подгонка, если ты можешь назвать, какие ЕЩЁ листы оно затронет, и что оно НЕ ломает. Иначе est = false (единичный лист, дефект данных/фото, нужны ещё примеры) или «neyasno».
   Правило не должно противоречить списку «Чего не делать» ниже. izvestnoe — номер урока или пункт «Чего не делать», если это уже известно; нет — пустая строка.
5. chem_proverit: nabor — КАК отбирать набор листов для мерки (критерий; не называй листы владельца и не бери листы из «видены»), mera — число/доля ДО счёта, avtoproverka — тест или проверка сторожа.
6. voprosy — только то, что решает человек (а не мелочи по задаче); у каждого «— советую …». Нет вопросов — пустой список.
Числа, комнаты и размеры бери ТОЛЬКО из материалов. Пиши по-русски, коротко, простыми словами.

Ответ — ОДИН JSON-объект и ничего вокруг (без пояснений и ```): {"razbory": [ {
 "id": <номер строки как есть, число>, "klass": "...", "klass_dop": ["..."], "podtverzhdeno": "da|net|ne_vidno", "chto_ne_tak": "1–3 фразы: что увидел владелец и что показывает фактура",
 "shag": "...", "tsitata": "...", "tsitata_gde": "...",
 "obshchee_pravilo": {"est": true|false|"neyasno", "formulirovka": "...", "na_kakie_listy": "...", "pochemu_ne_podgonka": "..."},
 "izvestnoe": "...", "chem_proverit": {"nabor": "...", "mera": "...", "avtoproverka": "..."}, "voprosy": ["..."], "uverennost": "vysokaya|srednyaya|nizkaya" } ] }'''


def comment_block(r: dict, f: dict) -> tuple[str, list[dict]]:
    """Текст и картинки одного комментария для запроса."""
    head = ['=== КОММЕНТАРИЙ id=%d ===' % r['id'], 'комментарий владельца: «%s»' % norm(r.get('kommentarij') or ''),
            'задание: %s · лист sha: %s · читатель: %s · снимок: %s · исход сторожа: %s · правила сторожа: %s · запись прогона: %s · время: %s' % (
                r.get('zadanie'), str(r.get('list_sha') or '')[:12], r.get('chitatel'), r.get('snimok'), r.get('ishod'), ', '.join(r.get('pravila') or []) or '—',
                r.get('zapis') or 'нет', r.get('vremya'))]
    blocks = []
    if 'uluchshatel' in ' '.join(r.get('pravila') or []):
        head.append('комментарий к УЛУЧШЕНИЮ плохого фото: шаг — `uluchshatel` (shag); улучшенное фото, задание улучшателю и его итог — в фактуре (uluchsh/uluchsh.webp, '
                    'uluchsh/zadanie.txt, uluchsh/uluchsh.json); версия задания — в записи шагов (promptVersion).')
    if f['missing']:
        head.append('ФАКТУРЫ НЕТ (папка не найдена: %s) — разбор только по тексту, класс предварительный.' % (r.get('faktura') or '—'))
    else:
        head.append('фактура — файлы: ' + ', '.join('%s (%d Б)' % x for x in f['files'][:40]))
        notes = []
        for label, p in f['images']:
            b, why = image_block(p)
            if b:
                blocks.append({'type': 'text', 'text': 'Картинка комментария %d — %s (%s):' % (r['id'], label, p.name)})
                blocks.append(b)
            else:
                notes.append('%s (%s): %s' % (label, p.name, why))
        if notes:
            head.append('картинки не приложены: ' + '; '.join(notes))
        if not f['images']:
            head.append('картинок листа и плана в фактуре нет')
        if f['steps']:
            head.append('запись шагов (trace-try.jsonl), по порядку:\n' + '\n'.join(json.dumps(s, ensure_ascii=False) for s in f['steps']))
        else:
            head.append('записи шагов нет — shag выбери из запасного списка: ' + ', '.join(SHAGI_ZAPASNYE))
        used = 0
        for nm, t in f['texts'].items():
            if used > FAKTURA_CAP:
                head.append('[%s и дальше — не вошли: предел %d симв.]' % (nm, FAKTURA_CAP))
                break
            used += len(t)
            head.append('--- %s ---\n%s' % (nm, t))
    return '\n'.join(head), blocks


def build_content(rows: list[dict], fakt: dict, known: str, nviden: int) -> list[dict]:
    """Блоки сообщения для claude -p: инструкция, список классов, известное, затем комментарии (текст + картинки)."""
    klasses = '\n'.join('- %s — %s' % (k, v) for k, v in KLASSY.items())
    intro = '%s\n\n## Классы косяка (ключ — смысл)\n%s\n\n## Что уже известно\n%s\n\nЛистов владельца в «видены»: %d (для мерок не брать).\n\nКомментариев в пачке: %d.' % (
        INSTR, klasses, known, nviden, len(rows))
    content = [{'type': 'text', 'text': intro}]
    for r in rows:
        txt, blocks = comment_block(r, fakt[r['id']])
        content.append({'type': 'text', 'text': txt})
        content.extend(blocks)
    return content


def size_of(content: list[dict]) -> dict:
    return {'text_chars': sum(len(b['text']) for b in content if b['type'] == 'text'), 'images': sum(1 for b in content if b['type'] == 'image'),
            'image_kb': sum(len(b['source']['data']) * 3 // 4 for b in content if b['type'] == 'image') // 1024}


# ───────────────────────── вызов агента ─────────────────────────

def call_claude(content: list[dict], effort: str) -> dict:
    """Одна свежая сессия `claude -p` (как opus_agent: без инструментов, пустая папка, без ключей). → {'text','usage','usd_list','api','sec','rate','limit','error'}."""
    claude = oa.find_claude()
    env, removed = oa.clean_env(effort=effort)
    cwd = os.path.expanduser(os.environ.get('TRY_KOMMENT_CWD') or str(out_root() / '_cwd-empty'))
    os.makedirs(cwd, exist_ok=True)
    msg = {'type': 'user', 'message': {'role': 'user', 'content': content}}
    t0 = time.time()
    try:
        p = subprocess.run(oa.build_cmd(claude, effort), input=json.dumps(msg, ensure_ascii=False) + '\n', capture_output=True, text=True, cwd=cwd, env=env, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {'text': '', 'error': 'таймаут %d с' % TIMEOUT, 'sec': round(time.time() - t0, 1)}
    parsed = oa.parse_stream(p.stdout)
    res, init = parsed['result'], parsed['init']
    out = {'sec': round(time.time() - t0, 1), 'api': (init or {}).get('apiKeySource'), 'rate': parsed.get('rate'), 'removed_env': removed,
           'limit': oa.limit_hit(parsed), 'usage': (res or {}).get('usage'), 'usd_list': (res or {}).get('total_cost_usd')}
    out.update(oa.uchetka_fields(parsed))                 # какая учётка взята и запасы всех (перебор учёток)
    if p.returncode != 0 or not res or res.get('is_error'):
        out['text'] = ''
        out['error'] = 'rc=%s %s %s' % (p.returncode, str((res or {}).get('result') or '')[:200], p.stderr[:200])
    else:
        out['text'] = str(res.get('result') or '')
    return out


def parse_json(text: str):
    """Ответ агента → объект с `razbory` (допускает ```json-обрамление и текст вокруг). Нет — None."""
    t = (text or '').strip()
    m = re.search(r'```(?:json)?\s*(\{.*\})\s*```', t, re.S)
    cand = [m.group(1)] if m else []
    i, j = t.find('{'), t.rfind('}')
    if i >= 0 and j > i:
        cand.append(t[i:j + 1])
    for c in cand:
        try:
            d = json.loads(c)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get('razbory'), list):
            return d
    return None


# ───────────────────────── проверка и разбор в файл ─────────────────────────

def check_item(it: dict, r: dict, f: dict) -> tuple[dict, list[str]]:
    """Проверка ответа агента по одной строке (код, не модель): класс из списка, шаг есть в записи, цитата дословно в фактуре/комментарии, правило не «модель поправит»."""
    warn = []
    it = dict(it)
    if it.get('klass') not in KLASSY:
        warn.append('класс «%s» вне списка — записан «иное»' % it.get('klass'))
        it['klass'] = 'иное'
    if it.get('podtverzhdeno') not in ('da', 'net', 'ne_vidno'):
        warn.append('«фактура подтверждает» не da/net/ne_vidno (%r) — записано «ne_vidno»' % it.get('podtverzhdeno'))
        it['podtverzhdeno'] = 'ne_vidno'
    dop = [k for k in (it.get('klass_dop') or []) if isinstance(k, str)]
    it['klass_dop'] = [k for k in dop if k in KLASSY and k != it['klass']]
    shag = str(it.get('shag') or '')
    if f['step_names']:
        if shag not in f['step_names']:
            warn.append('шаг «%s» не из записи шагов (в записи: %s)' % (shag, ', '.join(sorted(set(f['step_names'])))))
        it['shag_v_zapisi'] = shag in f['step_names']
    else:
        it['shag_v_zapisi'] = None
        if shag not in SHAGI_ZAPASNYE:
            warn.append('записи шагов нет, а шаг «%s» не из запасного списка' % shag)
    q = norm(it.get('tsitata') or '')
    corpus = norm(' '.join(list(f['full'].values()) + [str(r.get('kommentarij') or '')]))
    if len(q) < 6:
        it['tsitata_naydena'] = False
        warn.append('цитата пустая или короче 6 символов')
    else:
        it['tsitata_naydena'] = q in corpus
        if not it['tsitata_naydena']:
            warn.append('цитата не найдена дословно ни в фактуре, ни в комментарии — не опираться')
    pr = it.get('obshchee_pravilo') if isinstance(it.get('obshchee_pravilo'), dict) else {}
    it['obshchee_pravilo'] = pr
    if MODEL_FIX_RX.search(json.dumps(pr, ensure_ascii=False)):
        warn.append('правило похоже на «модель поправит / перерисуем / подгонка под лист» — запрещено планом (чего не делать)')
    if pr.get('est') is True and not (norm(pr.get('formulirovka') or '') and norm(pr.get('pochemu_ne_podgonka') or '')):
        warn.append('«общее правило: да» без формулировки или без «почему не подгонка» — считать «неясно»')
        pr['est'] = 'neyasno'
    if f['missing']:
        warn.append('фактуры нет — класс предварительный')
        it['uverennost'] = 'nizkaya'
    return it, warn


def render(it: dict, warn: list[str], r: dict, f: dict, meta: dict, nviden: int) -> str:
    est = {True: 'да', False: 'нет', 'neyasno': 'неясно'}.get((it.get('obshchee_pravilo') or {}).get('est'), 'неясно')
    pr = it['obshchee_pravilo']
    ct = it.get('chem_proverit') if isinstance(it.get('chem_proverit'), dict) else {}
    zv = [str(x) for x in (it.get('voprosy') or []) if str(x).strip()]
    L = ['# Разбор комментария %d' % r['id'], '',
         '- задание: `%s` · лист sha: `%s` · читатель: %s · снимок: %s · исход сторожа: %s' % (r.get('zadanie'), str(r.get('list_sha') or '')[:12], r.get('chitatel'), r.get('snimok'), r.get('ishod')),
         '- запись прогона: %s · фактура: `%s`%s · время комментария: %s' % (r.get('zapis') or '—', r.get('faktura') or f['dir'] or '—', ' (**папки нет**)' if f['missing'] else '', r.get('vremya')),
         '- разобрано: %s · агент: %s, усилие %s, пачка %s · уверенность агента: %s' % (meta['kogda'], meta['model'], meta['effort'], meta['partiya'], it.get('uverennost') or '—'),
         '- агент ничего не перезапускал и не правил; решение и правка — за директором', '',
         '## Комментарий владельца', '> ' + norm(r.get('kommentarij') or '') , '',
         '## Класс косяка', '`%s`%s — %s' % (it['klass'], ''.join(' · `%s`' % k for k in it['klass_dop']), KLASSY[it['klass']]),
         '- фактура подтверждает слова владельца: **%s**' % {'da': 'да', 'net': 'нет', 'ne_vidno': 'не видно'}[it['podtverzhdeno']], '', norm(it.get('chto_ne_tak') or '—'), '',
         '## Шаг записи и цитата',
         '- шаг: `%s`%s' % (it.get('shag') or '—', {True: ' (есть в записи шагов)', False: ' (**нет в записи шагов**)', None: ' (записи шагов в фактуре нет)'}[it.get('shag_v_zapisi')]),
         '- цитата (%s): «%s» — %s' % (it.get('tsitata_gde') or '—', norm(it.get('tsitata') or ''), '✅ найдена дословно' if it.get('tsitata_naydena') else '⚠ НЕ найдена'), '',
         '## Общее правило?', '- вывод: **%s**' % est,
         '- формулировка: %s' % (norm(pr.get('formulirovka') or '—')),
         '- на какие листы: %s' % (norm(pr.get('na_kakie_listy') or '—')),
         '- почему не подгонка: %s' % (norm(pr.get('pochemu_ne_podgonka') or '—')),
         '- уже известно: %s' % (norm(it.get('izvestnoe') or '—')), '',
         '## Чем проверить',
         '- набор: %s' % norm(ct.get('nabor') or '—'), '- мерка до счёта: %s' % norm(ct.get('mera') or '—'), '- автопроверка: %s' % norm(ct.get('avtoproverka') or '—'),
         '- листы владельца — в списке «видены» (%d), для мерок не берутся' % nviden, '', '## ❓']
    L += ['❓ %d. %s' % (i, norm(q)) for i, q in enumerate(zv, 1)] or ['— вопросов нет']
    if warn:
        L += ['', '## Предупреждения разбора (код)'] + ['- ⚠ ' + w for w in warn]
    return '\n'.join(L) + '\n'


def write_atomic(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name('.' + p.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, p)


def log_call(out: Path, rec: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with open(out / '_vyzovy.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


# ───────────────────────── пачка и запуск ─────────────────────────

def process_batch(batch: list[dict], out: Path, froot: Path, known: str, effort: str, agent, nums_fn, log) -> dict:
    """Одна пачка → {'ok': [номера], 'fail': {номер: причина}, 'stop': причина|None}. Запись в `_vyzovy.jsonl` — всегда."""
    nviden = viden_count(out)
    fakt = {r['id']: load_faktura(faktura_dir(r.get('zadanie'), froot)) for r in batch}
    content = build_content(batch, fakt, known, nviden)
    ids = [r['id'] for r in batch]
    pid = '%s-%d' % (time.strftime('%Y%m%d-%H%M%S', time.gmtime()), ids[0])
    rec = {'t': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'partiya': ids, 'pid': pid, 'model': oa.MODEL, 'effort': effort, 'razmer': size_of(content),
           'vhod_sha': hashlib.sha256(json.dumps([b.get('text') or b['source']['data'][:64] for b in content], ensure_ascii=False).encode()).hexdigest()[:16]}
    res = {'ok': [], 'fail': {}, 'stop': None}
    try:
        before = nums_fn()
        v, why, secs = oa.gate(before)
        rec['limit_do'] = list(before)
        if v != 'ok':
            raise Stop('%s: %s' % ('пауза' if v == 'pause' else 'стоп', why))
    except (oa.AgentStop, Stop) as e:
        res['stop'] = str(e)
        rec.update(ok=False, oshibka='не начато: %s' % e, ne_razobrano={})
        log_call(out, rec)
        return res
    log('пачка %s: строки %s, вход %s' % (pid, ids, rec['razmer']))
    try:
        ans = agent(content, effort)
    except oa.AgentStop as e:
        res['stop'] = str(e)
        rec.update(ok=False, oshibka='агент не запущен: %s' % e, ne_razobrano={})
        log_call(out, rec)
        return res
    try:
        after = nums_fn()
    except oa.AgentStop:
        after = None
    rec.update({k: ans.get(k) for k in ('sec', 'usage', 'usd_list', 'api')})
    rec['limit_posle'] = list(after) if after else None
    if ans.get('limit'):
        res['stop'] = 'лимит подписки: %s' % ans['limit']
    elif ans.get('api') != 'none':                    # вход только по подписке (apiKeySource «none»); нет сведений — тоже не принимаем
        res['stop'] = 'вход НЕ по подписке: apiKeySource=%r (ждали none)' % ans.get('api')
    if res['stop'] or ans.get('error') or not ans.get('text'):
        err = res['stop'] or ans.get('error') or 'пустой ответ'
        rec.update(ok=False, oshibka=err, ne_razobrano={str(i): err for i in ids})
        res['fail'] = {i: err for i in ids}
        log_call(out, rec)
        return res
    (out / '_raw').mkdir(parents=True, exist_ok=True)
    write_atomic(out / '_raw' / (pid + '.txt'), ans['text'])
    data = parse_json(ans['text'])
    if data is None:
        err = 'ответ агента не разобран как JSON (сырой — _raw/%s.txt)' % pid
        rec.update(ok=False, oshibka=err, ne_razobrano={str(i): err for i in ids})
        res['fail'] = {i: err for i in ids}
        log_call(out, rec)
        return res
    by_id = {}
    for it in data['razbory']:
        if isinstance(it, dict) and isinstance(it.get('id'), int) and it['id'] in ids:
            by_id.setdefault(it['id'], it)
    meta = {'kogda': time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime()), 'model': oa.MODEL, 'effort': effort, 'partiya': pid}
    for r in batch:
        it = by_id.get(r['id'])
        if it is None:
            res['fail'][r['id']] = 'агент не вернул разбор этой строки'
            continue
        it, warn = check_item(it, r, fakt[r['id']])
        write_atomic(out / ('%d.md' % r['id']), render(it, warn, r, fakt[r['id']], meta, nviden))
        res['ok'].append(r['id'])
    rec.update(ok=not res['fail'], razobrano=res['ok'], ne_razobrano={str(k): v for k, v in res['fail'].items()})
    log_call(out, rec)
    return res


def run(argv=None, agent=call_claude, nums_fn=None, env=os.environ, log=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--obhod', action='store_true', help='режим обхода: не больше %d пачек, одна строка итога' % OBHOD_BATCHES)
    ap.add_argument('--nomer', type=int, nargs='*', help='разобрать только эти номера строк журнала')
    ap.add_argument('--snova', action='store_true', help='с --nomer: разобрать заново, даже если разбор есть')
    ap.add_argument('--suho', action='store_true', help='собрать запрос и показать размеры, агента не звать')
    ap.add_argument('--batch', type=int, default=BATCH_MAX)
    ap.add_argument('--effort', default='medium', choices=oa.EFFORTS)
    ap.add_argument('--week-stop', type=int, default=None, help='неделя, процентов — с него стоп (по умолчанию %d, как у opus_agent)' % oa.WEEK_STOP)
    ap.add_argument('--izvestnoe', action='append', default=[], help='доп. файл «известного» (можно несколько)')
    for nm, hp in (('--journal', 'журнал владельца (по умолчанию owner_marks.journal_path)'), ('--faktura', 'корень фактуры (TRY_KOMMENT_FAKTURA)'),
                   ('--out', 'куда писать разборы (TRY_KOMMENT_OUT)'), ('--repo', 'корень репозитория для «известного» (TRY_KOMMENT_REPO)')):
        ap.add_argument(nm, help=hp)
    a = ap.parse_args(argv)
    if a.week_stop is not None:
        oa.WEEK_STOP = a.week_stop
    journal = Path(os.path.expanduser(a.journal)) if a.journal else om.journal_path(env)
    froot = Path(os.path.expanduser(a.faktura)) if a.faktura else faktura_root(env)
    out = Path(os.path.expanduser(a.out)) if a.out else out_root(env)
    repo = Path(os.path.expanduser(a.repo)) if a.repo else repo_root(env)
    nums_fn = nums_fn or oa.limit_numbers
    out.mkdir(parents=True, exist_ok=True)
    lock = open(out / '.lock', 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log('try-komment: уже идёт другой запуск (замок %s/.lock) — ничего не делаю' % out)
        return 0
    only = set(a.nomer) if a.nomer else None
    viden_update(out, all_mark_rows(journal))
    todo, parked = todo_rows(learn_rows(journal), out, only, a.snova)
    if not todo:
        log('try-komment: необработанных комментариев нет' + (' · отложены после %d неудач: %s' % (MAX_FAILS, parked) if parked else ''))
        return 0 if not parked else 1
    known = known_text(repo, a.izvestnoe)
    if a.suho:
        fakt = {r['id']: load_faktura(faktura_dir(r.get('zadanie'), froot)) for r in todo[:a.batch]}
        log('try-komment --suho: пачка %s, вход %s, «известное» %d симв.' % ([r['id'] for r in todo[:a.batch]], size_of(build_content(todo[:a.batch], fakt, known, viden_count(out))), len(known)))
        return 0
    batches = [todo[i:i + max(1, a.batch)] for i in range(0, len(todo), max(1, a.batch))]
    if a.obhod:
        batches = batches[:OBHOD_BATCHES]
    ok, fail, stop = [], {}, None
    for b in batches:
        r = process_batch(b, out, froot, known, a.effort, agent, nums_fn, log)
        ok += r['ok']
        fail.update(r['fail'])
        if r['stop']:
            stop = r['stop']
            break
    left = len(todo) - len(ok)
    log('try-komment: разобрано %d%s%s%s' % (len(ok), ' (%s)' % ', '.join(str(i) for i in ok) if ok else '', ' · не разобрано %d: %s' % (len(fail), '; '.join('%s — %s' % kv for kv in fail.items())) if fail else '',
                                             ' · СТОП: %s' % stop if stop else '') + (' · осталось в очереди %d' % left if left else ''))
    return 3 if stop else (1 if fail else 0)


if __name__ == '__main__':
    sys.exit(run())
