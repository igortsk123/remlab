#!/usr/bin/env python3
"""T-20261206-19 (уборка /try, Astra otvet-1 § 1 Г): паспорт задания — «на каком коде и на каких правилах прошло это задание».

`<opus>/pasport.json` кладётся в КОПИЮ итога ДО обмена папок (`try_polnyj.install(..., start=…)`): новый итог и его паспорт появляются на месте одним обменом, чужого (прежнего задания)
паспорта рядом с новым итогом не бывает ни в какой момент (T-20261206-19 ч.2, Б). ТОЛЬКО ЗАПИСЬ: ни один шаг по паспорту ничего не решает.
Что в нём:
  • `start`  — когда и где снят код/правила (`snyat_start`: хук в начале `try_etazhi.run_job` = старт процесса задания, `try_polnyj.start_zadaniya`; не при записи); `kod_pri_zapisi` и `sdvig` — сверка
               при записи: сдвинули ли рабочую копию за время задания (дерево `tools/floorplan` в HEAD, ХЕШ `git diff HEAD -- tools/floorplan` и неотслеживаемых там же — правка незакоммиченного
               видна, чужие правки вне кода /try нет; хеш правил); `start.sek` — сколько секунд занял снимок (>2 с — сужать пути);
  • `kod`    — (на старте) SHA HEAD рабочей копии, из которой запущен этот код (`git rev-parse HEAD` в корне репо файла), ветка, «грязная ли» (`git status --porcelain -- tools/`:
               есть незакоммиченные или новые файлы в `tools/`), первые имена таких файлов и `diff_hesh`; нет git/репо — поля `None` и причина в `oshibki`;
  • `prompt` — снимок чтения (ZHIVOY): папка, имя, `sums_sha` (хеш SHA256SUMS снимка) и sha256 самого текста промпта `docs/PROMPT.md` снимка (его нет — `None`);
  • `pravila` — (на старте) хеш эффективных правил — маски `PRAVILA_MASKI`, плюс файл из `SB_RULES` (если задан) и его значение; что не входит — `ISKLYUCHENIYA` с причиной у каждого;
               сторож `ne_pokryto` (тест) краснеет, если код /try открывает json, которого нет ни в масках, ни в исключениях;
  • `ustanovka_put` — `obmen` (атомарный обмен папок) или `zapasnoj` (две переименования, окно без комплекта; задание не в зачёт);
  • `ustanovki` — `[{kto, put, podtverzhdeno}]`: КАЖДАЯ запись в папку итога через общий установщик (install, замер, откат); `kto` — кто вызвал (`файл.функция`), `put` — `obmen`|`zapasnoj`
               (до обмена — проба, после — факт); `podtverzhdeno` False — факт после обмена ещё не записан (строка не в зачёте);
  • `zachet` — `{godno, prichiny}`, УСЛОВИЯ ЗАЧЁТА (`zachet()`): `start.gde` = `try_etazhi.run_job:all|komnaty` (снимок первой фазы, в т.ч. взятый из файла); `…:svoj`, `try_polnyj.step`, `pri-zapisi` —
               не в зачёт; `sdvig` = False; `ustanovka_put` и все `ustanovki` = `obmen`. Пересобирается при каждой записи в паспорт;
  • `vhod`   — sha256 и размер входной картинки (листа задания).
ИЗВЕСТНОЕ ОГРАНИЧЕНИЕ СНИМКА КОДА (`KOD_PUTI` = `tools/floorplan`; хеш правил — отдельно): `import pipeline` в `run_job` и воркере — это `tools/floorplan/pipeline.py` (покрыт), но модули, что /try подгружает
из `tools/scout` (`vlm`, `redraw`, `render_tour` и пр. — через `sys.path` внутри функций) и `tools/ops` (`heavy_slot`), в снимок НЕ входят: их правка во время задания `sdvig` не поднимет.
Сбор паспорта ничего не бросает: что не удалось прочитать — `None` + строка в `oshibki`; сама запись — временный файл рядом и один `os.replace`."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

PASPORT = 'pasport.json'
VERSIYA = 1
REPO = Path(__file__).resolve().parents[3]                      # <репо>/tools/floorplan/etazhi/<этот файл>
# Какие файлы настроек входят в хеш (Astra otvet-9: раньше не было etazhi/zamena.json и ещё десятка). Маски — от корня репо; файла нет — просто не входит (в `fajly` его не будет).
PRAVILA_MASKI = (
    'tools/floorplan/etazhi/rules/*.json',          # пороги и выключатели шагов (podtyazhka, steny, nomera, …)
    'tools/floorplan/etazhi/*.json',                # настройки модулей рядом с кодом: zamena.json (ворота замены), storozh_rules.json, proemy_lista.json, dveri_min.json, okna_balkona.json, …
    'tools/floorplan/*.json',                       # правила уровнем выше: try_scale_rules, try_sverka_rules, uvelich_rules, komnaty_rules, …
    'tools/scout/rules/try-*.json',                 # try-vtoroj-prohod, try-effort-…, try-pripiska, try-po-mestu
    'tools/scout/rules/okno-lodzhiya.json',
    'tools/scout/rules/rule-registry.json',
    'tools/scout/rules/ploshchadi-primernye.json',               # метка «~» примерных площадей в итоге /try (ploshchadi_primernye.pometit_v_result; и пересчёт на сайте — тот же json)
    'tools/scout/rules/try-korobki.json',                        # мебель из ответа коробками на плане (korobki.py)
    'tools/scout/rules/opus-mebel-tur.json',                     # `roli` — тип мебели → роли каталога, их читает korobki.py
    'tools/floorplan/etazhi/steny/steny_ten_config.json',        # меры теней стен (steny_core)
    'tools/floorplan/etazhi/steny/work/overlay_status_config.json',   # пороги статуса «легло/частично» — мера сайта
    'tools/floorplan/etazhi/steny/work/ink_kraj.json',           # край чернил — мера сайта
    'tools/floorplan/rules/opus_agent.json',                     # потолок выхода агента по усилию
    'tools/floorplan/rules/api-opus.json',                       # та же Opus по API (рубильник api_opus): модель, усилие, потолок выхода и срок
    'tools/floorplan/rules/tipy_pomeshchenij.json',             # 22 типа промптов v3: перевод типа Gemini в код читателя (T-20261207-32)
    'tools/floorplan/rules/dorabotka-sliyanie.json',             # «Поправить рамкой» (Z44): числа слияния — прижатие, связанные комнаты, допуски — меняют ответ правки
    'tools/floorplan/rules/dorabotka-try.json',                 # «Поправить рамкой» (Z44): воркер правки — отказ «вне рамки больше N», вход модели, усилие, сроки, число процессов
    'tools/floorplan/labels_try/kvartira-vybor.json',            # выбор квартиры листа для таблицы комнат
    'tools/floorplan/prompty/AKTIVNYE.json',                     # какой промпт активен и его sha256 (T-20261208-12): текст Gemini берётся из репо
    'tools/scout/salad/ocr/frozen/words_rules.json',             # правила слов OCR (ocr_stroki — читает try_etazhi)
)
# Файлы, которые код /try упоминает по имени, но в хеш правил НЕ входят — и почему (каждый — строка с причиной; сторож `ne_pokryto` берёт отсюда). Остальное — `PRAVILA_MASKI`.
ISKLYUCHENIYA = {
    'tools/floorplan/rules/read-errors.json': 'таблица ошибок чтения по виду ответа (HTTP-код, сбой): решает, ждать ли и менять ли учётку/путь, а не что прочитано; результат задания не определяет (Z195-Э2)',
    'tools/floorplan/rules/vyzyvalshchik.json': 'сроки вызывальщика чтения (online/queue, повторы): сколько ждать и когда идти в API, а не что ответит модель; результат задания не определяет (Z195-Э1)',
    'tools/floorplan/rules/uchetki.json': 'список учёток подписки Claude и порядок перебора — решает, КАКАЯ учётка зовёт модель, а не что она ответит; результат задания не определяет',
    'tools/scout/rules/plan-editor.json': 'правила редактора плана на сайте (room_edits, source_preview) — это правка плана человеком, не задание /try',
    'tools/scout/rules/salad-groups.json': 'группы нод Salad для воркера (worker.py) — где считать, а не что считать; /try считает на наших ядрах',
    'tools/scout/rules/trial-room.json': 'пороги проёмов/комнат бенча и редактора проёмов (bench, opening_edits упоминают в комментариях) — не читаются заданием /try',
}
# Что в хеш НЕ входит ВООБЩЕ (честно): остальные tools/scout/rules/*.json (их /try не читает), числа, зашитые в код (их держит SHA кода и `diff_hesh`), `ZHIVOY` и сам снимок чтения
# (они в `prompt`). Переменная `SB_RULES` (другой файл правил сторожа вместо storozh_rules.json) — В хеше: путь и sha256 файла (`pravila.okruzhenie`).
OKRUZHENIE = ('SB_RULES',)
# Что сторож `ne_pokryto` не смотрит: фикстуры, эталоны, стенд и тесты — их задание не открывает.
SKAN_ISKLYUCHAET = ('/fixtures/', '/gold/', '/tests/', 'stend_v2', 'test_plan_to_result', 'tools/design/')
PROMPT_V_SNIMKE = ('planwalk-src', 'repo', 'docs', 'PROMPT.md')
KOD_PUTI = ('tools/floorplan',)                                 # что исполняет /try: по нему — `derevo` и `diff_hesh` (правила вне него — `PRAVILA_MASKI`, в хеше правил)
GIT_TIMEOUT_S = 15
PRIVATE_ENV = 'REMLAB_PRIVATE_DIR'                              # Z118: закрытая папка с вынесенными файлами правил (те же пути, что в репо); нет её — всё из репо
PRIVATE_MARKER = 'tools/floorplan/private_dir.py'              # есть в репо, умеющем читать из закрытой папки; тогда файлы из PRIVATE_OBYAZATELNYE должны найтись где-то
PRIVATE_OBYAZATELNYE = ('tools/floorplan/prompty/AKTIVNYE.json',)   # какой промпт активен: без файла паспорт не заметит смену версии → хеша нет, а не «тихо без него»
IZMENENO_MAX = 20                                               # сколько имён изменённых файлов класть в паспорт


def sha_faila(p) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _korni(repo: Path, oshibki: list | None = None) -> list:
    """Где искать файлы правил: сперва закрытая папка (`REMLAB_PRIVATE_DIR`, иначе `<repo>/private/`, если она есть), потом сам репо. Переменная задана, а папки нет — ошибка (не молчать)."""
    korni = []
    e = os.environ.get(PRIVATE_ENV)
    if e:
        p = Path(e).expanduser()
        if p.is_dir():
            korni.append(p)
        elif oshibki is not None:
            oshibki.append(f'pravila.{PRIVATE_ENV}: {e} — такой папки нет')
    elif (Path(repo) / 'private').is_dir():
        korni.append(Path(repo) / 'private')
    korni.append(Path(repo))
    return korni


def _fajly_pravil(repo: Path, oshibki: list | None = None) -> dict:
    """{относительный путь: Path файла} по `PRAVILA_MASKI`: пути те же, что в репо; файл есть и в закрытой папке, и в репо — берётся закрытый (как у `private_dir.put`).
    Хеш правил считается от «путь + sha256 содержимого», поэтому вынос файла из репо в закрытую папку без правки содержимого хеш не меняет."""
    out: dict = {}
    for koren in reversed(_korni(repo, oshibki)):                # репо первым, закрытая папка поверх
        for maska in PRAVILA_MASKI:
            for p in koren.glob(maska):
                if p.is_file():
                    out[p.relative_to(koren).as_posix()] = p
    return out


def _git(repo: Path, *args: str) -> str:
    """Вывод git в `repo` (строка без хвостового перевода) или исключение — вызывающий превращает его в `oshibki`."""
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0', 'LC_ALL': 'C'}           # status не пишет index.lock (воркер читает рабочую копию, не чинит её)
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env)
    if r.returncode != 0:
        raise RuntimeError(f'git {args[0]}: rc={r.returncode} {r.stderr.strip()[:200]}')
    return r.stdout.rstrip('\n')


def kod(repo: Path, oshibki: list) -> dict:
    out = {'repo': str(repo), 'sha': None, 'vetka': None, 'gryaznaya': None, 'izmeneno_chislo': None, 'izmeneno': []}
    try:
        out['sha'] = _git(repo, 'rev-parse', 'HEAD')
    except Exception as e:  # noqa: BLE001 — паспорт ничего не ломает
        oshibki.append(f'kod.sha: {type(e).__name__}: {e}')
        return out
    try:
        out['vetka'] = _git(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
    except Exception as e:  # noqa: BLE001
        oshibki.append(f'kod.vetka: {type(e).__name__}: {e}')
    try:
        st = [ln for ln in _git(repo, 'status', '--porcelain', '--', 'tools/').split('\n') if ln.strip()]
        out['gryaznaya'] = bool(st)
        out['izmeneno_chislo'] = len(st)
        out['izmeneno'] = [ln[3:] for ln in st[:IZMENENO_MAX]]
    except Exception as e:  # noqa: BLE001
        oshibki.append(f'kod.gryaznaya: {type(e).__name__}: {e}')
    try:
        out['derevo'] = _git(repo, 'rev-parse', 'HEAD:' + KOD_PUTI[0])          # хеш дерева кода /try: сдвиг HEAD (ff-слияние чужого) без правок tools/floorplan его не меняет
    except Exception as e:  # noqa: BLE001
        out['derevo'] = None
        oshibki.append(f'kod.derevo: {type(e).__name__}: {e}')
    try:
        out['diff_hesh'] = diff_hesh(repo)
    except Exception as e:  # noqa: BLE001
        oshibki.append(f'kod.diff_hesh: {type(e).__name__}: {e}')
    return out


def diff_hesh(repo: Path) -> str:
    """Хеш НЕЗАКОММИЧЕННОГО в том, что ИСПОЛНЯЕТ /try — `KOD_PUTI` (`tools/floorplan`; правила вне него — в хеше правил, `SB_RULES` — там же): sha256 от вывода `git diff HEAD -- <путь>`
    (правка отслеживаемых файлов, в т.ч. поправленных ещё раз) и от неотслеживаемых файлов (имя, размер, время изменения в наносекундах): правку, внесённую во время задания, видно, даже если
    «грязная» была грязной и до того. Чужие правки в остальном `tools/` (службы, диск, дизайн) хеш НЕ трогают — иначе задание выпадало бы из зачёта ложно (советник 270 п.5). Чистая копия — хеш пустого."""
    h = hashlib.sha256()
    h.update(_git(repo, 'diff', 'HEAD', '--', *KOD_PUTI).encode('utf-8', 'surrogateescape'))
    h.update(b'\0untracked\0')
    for rel in sorted(x for x in _git(repo, 'ls-files', '--others', '--exclude-standard', '--', *KOD_PUTI).split('\n') if x):
        try:
            st = (Path(repo) / rel).stat()
            h.update(f'{rel}\t{st.st_size}\t{st.st_mtime_ns}\n'.encode('utf-8', 'surrogateescape'))
        except OSError:
            h.update(f'{rel}\t?\n'.encode('utf-8', 'surrogateescape'))
    return h.hexdigest()


def pravila(repo: Path, oshibki: list) -> dict:
    """Хеш правил: sha256 от строк «относительный путь + sha256 файла» в порядке путей; по файлам — словарь."""
    puti = _fajly_pravil(repo, oshibki)
    fajly, bad = {}, any(s.startswith(f'pravila.{PRIVATE_ENV}') for s in oshibki)       # закрытая папка названа, а её нет — хеша нет
    if (Path(repo) / PRIVATE_MARKER).is_file():
        for rel in PRIVATE_OBYAZATELNYE:
            if rel not in puti:
                bad = True
                oshibki.append(f'pravila.{rel}: нет ни в закрытой папке, ни в репо')
    for rel in sorted(puti):
        p = puti[rel]
        try:
            fajly[rel] = sha_faila(p)
        except OSError as e:
            fajly[rel] = None
            bad = True
            oshibki.append(f'pravila.{rel}: {type(e).__name__}: {e}')
    env = {}                                                    # переменные, подменяющие файл правил: значение и sha256 файла — в хеш (`SB_RULES` вместо storozh_rules.json)
    for nm in OKRUZHENIE:
        v = os.environ.get(nm)
        if not v:
            continue
        try:
            env[nm] = {'znachenie': v, 'sha256': sha_faila(v)}
        except OSError as e:
            env[nm] = {'znachenie': v, 'sha256': None}
            bad = True
            oshibki.append(f'pravila.{nm}: {type(e).__name__}: {e}')
    h = hashlib.sha256()
    for rel in sorted(fajly):
        h.update(f'{rel}\t{fajly[rel]}\n'.encode('utf-8'))
    for nm in sorted(env):
        h.update(f'env:{nm}\t{env[nm]["znachenie"]}\t{env[nm]["sha256"]}\n'.encode('utf-8'))
    return {'hesh': None if bad or not fajly else h.hexdigest(), 'chislo': len(fajly), 'fajly': fajly, 'okruzhenie': env}


def ne_pokryto(repo: Path | None = None) -> list:
    """СТОРОЖ хеша правил: json-файлы репо (`tools/`, кроме фикстур/эталонов/стенда/тестов), чьё имя упоминает код /try (`tools/floorplan/**/*.py`, кроме тестов), но которых нет ни в `PRAVILA_MASKI`
    (фактически вошли в хеш), ни в `ISKLYUCHENIYA` с причиной. → список относительных путей (пусто — всё учтено). Имя в комментарии тоже считается: лишнее лечится строкой в `ISKLYUCHENIYA` — молчаливо
    потерянный файл правил хуже лишней строки. Исключение без причины или с файлом, которого нет в репо, — тоже в списке (метка `исключение: …`).
    ОГРАНИЧЕНИЕ (советник 270 п.6): сканируется ТОЛЬКО код `tools/floorplan/**/*.py`. Код /try в `tools/scout` (раннер, воркер) и снимок planwalk сторож не смотрит — json, который читает
    ТОЛЬКО он, надо заносить в `PRAVILA_MASKI` вручную; сторож этого не поймает."""
    repo = Path(repo or REPO)
    ls = _git(repo, 'ls-files', '-z', '--', 'tools').split('\0')
    tracked = [t for t in ls if t]
    jsons = [t for t in tracked if t.endswith('.json') and not any(x in t for x in SKAN_ISKLYUCHAET)]
    kod = [c for c in tracked if c.startswith('tools/floorplan/') and c.endswith('.py') and not any(x in c for x in SKAN_ISKLYUCHAET) and not Path(c).name.startswith('test_')]
    tekst = {c: (repo / c).read_text(encoding='utf-8', errors='replace') for c in kod}
    v_hesh = set(_fajly_pravil(repo))
    out = []
    for rel in jsons:
        if rel in v_hesh:
            continue
        pat = re.compile(r'(?<![\w-])' + re.escape(Path(rel).name) + r'(?![\w])')
        if any(pat.search(t) for t in tekst.values()) and not ISKLYUCHENIYA.get(rel):
            out.append(rel)
    for rel, prichina in ISKLYUCHENIYA.items():
        if rel not in tracked or not str(prichina).strip():
            out.append(f'исключение: {rel}')
    return sorted(out)


def prompt(snap: dict | None, oshibki: list) -> dict:
    """Снимок чтения (то, что указывал ZHIVOY к началу задания): `snap` — словарь из `try_etazhi.Ctx.snap` (`dir`, `name`, `sums_sha`)."""
    snap = snap or {}
    out = {'snimok': snap.get('name'), 'papka': snap.get('dir'), 'sums_sha': snap.get('sums_sha'), 'prompt_sha': None}
    if not snap.get('dir'):
        oshibki.append('prompt: нет папки снимка')
        return out
    p = Path(snap['dir']).joinpath(*PROMPT_V_SNIMKE)
    try:
        out['prompt_sha'] = sha_faila(p)
    except OSError as e:
        oshibki.append(f'prompt.PROMPT.md: {type(e).__name__}: {e}')
    return out


def vhod(sheet, oshibki: list) -> dict:
    out = {'fajl': None, 'sha256': None, 'bajt': None}
    if not sheet:
        oshibki.append('vhod: нет пути картинки')
        return out
    p = Path(sheet)
    out['fajl'] = p.name
    try:
        out['sha256'] = sha_faila(p)
        out['bajt'] = p.stat().st_size
    except OSError as e:
        oshibki.append(f'vhod: {type(e).__name__}: {e}')
    return out


def snyat_start(repo: Path | None = None, gde: str = 'start') -> dict:
    """Снимок «на старте задания»: SHA HEAD, грязная ли, хеш правил и время — ДО долгой работы (агент и сторож идут десятки минут, за это время рабочую копию могут сдвинуть).
    Звать как можно раньше (`try_polnyj.step` — в самом начале; хук в начале процесса задания — дело try_etazhi, не этого модуля). Ничего не бросает. `gde` — где снято (в паспорт)."""
    repo = Path(repo or REPO)
    oshibki: list = []
    t0 = time.monotonic()
    out = {'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'gde': gde, 'kod': kod(repo, oshibki), 'pravila': pravila(repo, oshibki), 'oshibki': oshibki}
    out['sek'] = round(time.monotonic() - t0, 2)                # цена снимка (git status/diff/ls-files + хеши): больше 2 с — сужать пути (советник 270 п.7)
    return out


def perenesti(p: dict, prezhnij) -> None:
    """Astra 12: повторная установка (второй проход, подтяжка) собирает паспорт заново, но ТО ЖЕ задание не должно «очиститься» — в `p` переносится из прежнего паспорта `prezhnij` то, что портит зачёт:
    история `ustanovki` (строки идут в начало), `ustanovki_sboj` и `sdvig` (раз сдвинули — остаётся). Прежний паспорт ТОГО ЖЕ задания = тот же `start.kogda`; другое задание (другой старт) — паспорт новый, чистый.
    Прежний паспорт есть, но не читается (`{'nechitaem': причина}`) — чей он, неизвестно: `ustanovki_sboj` ставится всегда (не годно, а не «чисто»). Нет прежнего (None) — ничего.
    Сбой записи паспорта (`zapisat`) закрыт — на его месте сбойный паспорт (`zapisat_sboj`), история переходит дальше; не вышла и запись сбойного — установка прерывается до обмена, прежний итог и паспорт целы
    (Astra 14). Не записалась история (`dopisat_ustanovku`) — тоже прерывание до обмена (Astra 15). Паспорт нигде не удаляется, кроме установки без старта (там — пометка сбоя): единое правило «история не
    записалась → установка прервана ДО обмена»; после обмена — строка неподтверждена, пока не подтверждена фактом (`ispravit_ustanovku`)."""
    if not isinstance(prezhnij, dict):
        return
    if prezhnij.get('nechitaem'):
        p['ustanovki_sboj'] = f'прежний паспорт не прочитан: {prezhnij["nechitaem"]}'
        return
    if (prezhnij.get('start') or {}).get('kogda') != (p.get('start') or {}).get('kogda') or not (p.get('start') or {}).get('kogda'):
        return                                                  # другое задание (или старт без времени — не опознать): паспорт собирается с нуля
    ust = prezhnij.get('ustanovki')
    if isinstance(ust, list) and ust:
        p['ustanovki'] = list(ust) + list(p.get('ustanovki') or [])
    elif 'ustanovki' in prezhnij and not isinstance(ust, list):
        p['ustanovki_sboj'] = 'ustanovki прежнего паспорта не список'
    if prezhnij.get('ustanovki_sboj'):
        p['ustanovki_sboj'] = prezhnij['ustanovki_sboj']
    if prezhnij.get('sdvig') is not False:                      # True / None / нет ключа — сомнение остаётся сомнением
        p['sdvig'] = prezhnij.get('sdvig') if prezhnij.get('sdvig') is not None else True


def sobrat(snap: dict | None = None, sheet=None, repo: Path | None = None, start: dict | None = None, ustanovka_put: str | None = None, prezhnij=None) -> dict:
    """`start` — снимок со старта (`snyat_start`): код и правила берутся из него, а при записи только сверяются (`kod_pri_zapisi`, `sdvig`). Не передан — снимаем сейчас и пишем `start.gde='pri-zapisi'`.
    `ustanovka_put` — `obmen` | `zapasnoj` | None (установку не делали: паспорт записан отдельно). `prezhnij` — паспорт, что лежал в папке до этой установки (см. `perenesti`)."""
    repo = Path(repo or REPO)
    oshibki: list = []
    if start is None:
        start = snyat_start(repo, gde='pri-zapisi')
    oshibki += start.get('oshibki', [])
    sejchas = kod(repo, oshibki)
    pr_sejchas = pravila(repo, oshibki)
    p = {
        'versiya': VERSIYA,
        'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'start': {'kogda': start.get('kogda'), 'gde': start.get('gde'), 'sek': start.get('sek')},
        'kod': start['kod'],
        'prompt': prompt(snap, oshibki),
        'pravila': start['pravila'],
        'kod_pri_zapisi': {'sha': sejchas.get('sha'), 'gryaznaya': sejchas.get('gryaznaya'), 'derevo': sejchas.get('derevo'), 'diff_hesh': sejchas.get('diff_hesh')},
        'sdvig': sdvig(start, sejchas, pr_sejchas),
        'ustanovka_put': ustanovka_put,
        'vhod': vhod(sheet, oshibki),
        'oshibki': oshibki,
    }
    perenesti(p, prezhnij)
    p['zachet'] = zachet(p)
    return p


ZACHET_GDE = ('try_etazhi.run_job:all', 'try_etazhi.run_job:komnaty')   # старт снят хуком первой фазы задания (или взят из его файла: в нём прежнее `gde`)


def zachet(p: dict) -> dict:
    """УСЛОВИЯ ЗАЧЁТА задания (T-20261206-19 ч.4, советник 272 п.4, Astra 10): `{'godno': bool, 'prichiny': [...]}` — ТОЛЬКО запись, решает человек/зачётный счёт. Задание годно, если
    (1) `start.gde` ∈ `ZACHET_GDE` — снимок снят в начале первой фазы (`run_job:all|komnaty`), либо взят build-ом из файла своего задания (там прежнее `gde`); `…:svoj` (build снял сам — «нет снимка»
    первой фазы), `try_polnyj.step` (хук не отработал, снято поздно) и `pri-zapisi` — НЕ в зачёт; (2) `sdvig` = False; (3) `ustanovka_put` = `obmen`, история `ustanovki` ЕСТЬ (не пуста) и КАЖДАЯ её строка = `obmen`
    (запись итога без обмена — окно без комплекта); сбой записи строки (`ustanovki_sboj`) — не годно. Сразу после `sobrat` (до установщика) истории ещё нет — `godno` False; после установки — по истории. Пересобирается при каждой записи в паспорт (`ustanovki` дописывают замер и откат)."""
    prichiny = []
    gde = (p.get('start') or {}).get('gde')
    if gde not in ZACHET_GDE:
        prichiny.append(f'start.gde={gde}: не {"|".join(ZACHET_GDE)}')
    if p.get('sdvig') is not False:
        prichiny.append(f'sdvig={p.get("sdvig")}')
    if p.get('ustanovka_put') != 'obmen':
        prichiny.append(f'ustanovka_put={p.get("ustanovka_put")}')
    ust = p.get('ustanovki')
    if not isinstance(ust, list) or not ust:                    # истории нет (строку не дописали / паспорт ещё не прошёл установщик) — «везде обмен» доказать нечем: НЕ годно (Astra 11)
        prichiny.append('ustanovki: истории установок нет')
    for u in ust if isinstance(ust, list) else []:
        if not isinstance(u, dict) or u.get('put') != 'obmen' or u.get('podtverzhdeno') is False:   # False — строка не подтверждена фактом после обмена (нет ключа — строка без этого поля, считается по `put`)
            prichiny.append(f'ustanovki: {u}')
    if p.get('ustanovki_sboj'):
        prichiny.append(f'ustanovki_sboj: {p["ustanovki_sboj"]}')
    return {'godno': not prichiny, 'prichiny': prichiny}


def _prochitat(dst: Path):
    """Паспорт для правки: dict | None. Нет файла — None (паспорта нет, считать нечего). Файл есть, но это не JSON-словарь — тоже None: нечитаемый паспорт в зачёт не идёт, и правка поверх него не нужна
    (иначе замер/откат вставал бы из-за одного битого файла). Любой другой сбой чтения (`OSError`: диск, права) — НАРУЖУ: история не записана — зовущий прерывает установку до обмена (Astra 15)."""
    try:
        p = json.loads(dst.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except ValueError:                                          # UnicodeDecodeError и JSONDecodeError — подклассы
        return None
    return p if isinstance(p, dict) else None


def pometit_sboj(papka, prichina: str) -> None:
    """В паспорт `papka` — `ustanovki_sboj` (причина), `zachet` пересобран (не годно). Нет паспорта — ничего. Не вышла запись или чтение — исключение (до обмена — установку прерывают, после — пометка «по возможности»)."""
    dst = Path(papka) / PASPORT
    p = _prochitat(dst)
    if p is None:
        return
    p['ustanovki_sboj'] = prichina
    p['zachet'] = zachet(p)
    _zapisat_json(dst, p)


def sdvig(start: dict, sejchas: dict, pr_sejchas: dict) -> bool:
    """Рабочую копию сдвинули за время задания: другое дерево кода /try (`derevo` = tree `tools/floorplan` в HEAD; без него — SHA), ДРУГОЙ хеш незакоммиченного там же (`diff_hesh`: правка при
    уже грязной копии; «грязная» отдельно не сравнивается — её смена видна в нём) или другой хеш правил. Чужие правки вне `KOD_PUTI` и сдвиг HEAD без правок кода /try — не сдвиг.
    Не удалось снять (None) — сравнение «None ≠ значение» даёт True: сомнение — тоже сдвиг, а не «всё в порядке»."""
    k = start['kod']
    kod_inoj = (sejchas.get('derevo') != k.get('derevo')) if (k.get('derevo') and sejchas.get('derevo')) else (sejchas.get('sha') != k.get('sha'))   # дерево tools/floorplan; нет дерева — SHA
    return (kod_inoj or sejchas.get('diff_hesh') != k.get('diff_hesh') or pr_sejchas.get('hesh') != start['pravila'].get('hesh'))


def _zapisat_json(dst: Path, p: dict) -> None:
    tmp = dst.with_name(f'.{dst.name}.{os.getpid()}.tmp')
    try:
        tmp.write_text(json.dumps(p, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        os.replace(tmp, dst)
    except BaseException:
        with contextlib.suppress(OSError):                      # недописанный временный файл не оставляем (в итоге после обмена он лежал бы рядом с паспортом)
            tmp.unlink()
        raise


def prochitat_prezhnij(papka):
    """Паспорт, что лежит в `papka` до новой записи: dict | None (файла нет) | `{'nechitaem': причина}` (есть, но не читается или не словарь) — для `sobrat(prezhnij=…)`."""
    try:
        d = json.loads((Path(papka) / PASPORT).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        return {'nechitaem': f'{type(e).__name__}: {e}'}
    return d if isinstance(d, dict) else {'nechitaem': 'не словарь'}


def zapisat(opus, snap: dict | None = None, sheet=None, repo: Path | None = None, start: dict | None = None, ustanovka_put: str | None = None, prezhnij=None) -> dict:
    """Собрать паспорт и положить `<opus>/pasport.json` (временный файл рядом + `os.replace`). → паспорт. Ничего решать по нему нельзя. `prezhnij` — см. `perenesti`."""
    p = sobrat(snap, sheet, repo, start, ustanovka_put, prezhnij)
    _zapisat_json(Path(opus) / PASPORT, p)
    return p


def zapisat_sboj(opus, start: dict, ustanovka_put: str | None, prichina: str, prezhnij=None) -> dict:
    """Astra 13: паспорт собрать/записать не удалось — на его месте кладётся СБОЙНЫЙ (минимум, без git/снимков): `start` этого задания, `ustanovki_sboj`, `sdvig` = None, история и сбои прежнего паспорта
    того же задания (`perenesti`). `zachet` — не годно. Повторная установка того же задания видит его как прежний и не начинает с чистого. Не вышла и эта запись — исключение (зовущий уберёт прежний паспорт)."""
    p = {
        'versiya': VERSIYA,
        'kogda': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'start': {'kogda': start.get('kogda'), 'gde': start.get('gde'), 'sek': start.get('sek')},
        'sdvig': None,
        'ustanovka_put': ustanovka_put,
        'oshibki': [],
        'ustanovki_sboj': f'паспорт не записан: {prichina}',
    }
    perenesti(p, prezhnij)
    p['zachet'] = zachet(p)
    _zapisat_json(Path(opus) / PASPORT, p)
    return p


def ispravit_put(opus, ustanovka_put: str) -> None:
    """Паспорт в `opus` уже лежит; поправить в нём `ustanovka_put` (предсказанный путь не совпал с фактом). Нет паспорта — ничего."""
    dst = Path(opus) / PASPORT
    p = _prochitat(dst)
    if p is None:
        return
    p['ustanovka_put'] = ustanovka_put
    p['zachet'] = zachet(p)
    _zapisat_json(dst, p)


def dopisat_ustanovku(papka, kto: str, put: str) -> bool:
    """Каждая запись в папку итога через общий установщик (`try_polnyj.ustanovit_v_kopii`: install, замер, откат) — строка `ustanovki: [{kto, put}]` в паспорт, что лежит в `papka` (копия до обмена).
    Паспорта в `papka` нет (итог без паспорта) — ничего, False. Условия зачёта пересобираются. Строка пишется НЕПОДТВЕРЖДЁННОЙ (`podtverzhdeno` False): `put` — проба до обмена, факт известен только после него; пока
    `ispravit_ustanovku` не подтвердила, строка в зачёт не идёт. Не вышла запись/чтение — исключение: зовущий прерывает установку ДО обмена (Astra 15)."""
    dst = Path(papka) / PASPORT
    p = _prochitat(dst)
    if p is None:
        return False
    p.setdefault('ustanovki', []).append({'kto': kto, 'put': put, 'podtverzhdeno': False})
    p['zachet'] = zachet(p)
    _zapisat_json(dst, p)
    return True


def ispravit_ustanovku(opus, fakt: str) -> None:
    """ПОСЛЕ обмена, каждый раз: последняя строка `ustanovki` в паспорте `opus` — по факту (`put` = факт, проба могла не совпасть) и ПОДТВЕРЖДЕНА. Нет паспорта/строк — ничего. Не вышла — исключение, строка
    остаётся неподтверждённой, а значит НЕ в зачёте (безопасная сторона: после обмена прервать установку уже нельзя, поэтому «не записалось» должно означать «не годно» само по себе)."""
    dst = Path(opus) / PASPORT
    p = _prochitat(dst)
    if p is None or not isinstance(p.get('ustanovki'), list) or not p['ustanovki'] or not isinstance(p['ustanovki'][-1], dict):
        return
    p['ustanovki'][-1]['put'] = fakt
    p['ustanovki'][-1]['podtverzhdeno'] = True
    p['zachet'] = zachet(p)
    _zapisat_json(dst, p)
