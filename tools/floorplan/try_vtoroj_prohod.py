#!/usr/bin/env python3
"""T-20261205-27 (владелец TG 5491/5492/5495, совет 256 § 3): ВТОРОЙ ПРОХОД на /try — Claude рисует план заново для нехороших, автоматом, без кнопки. Код ВЫКЛЮЧЕН.

Место в цепочке (`try_etazhi.run_job`): агент → полный путь сторожа → … → collect → build_result (проверка места и стен уже сделана) → ЭТОТ ШАГ → результат.
Что делает `step(ctx, col, res, peresobrat, …)`:
  1. Выключатель `tools/scout/rules/try-vtoroj-prohod.json#vtoroj_prohod.enabled` (по умолчанию false). Выкл — шаг ничего не открывает на запись, модель не зовёт: задание побайтно как было.
  2. «Хороший» — ОДНА мерка В3 на старый и новый план (совет 260 § 1): `zamena.ocenit` (r4, T-28) — статус места из `overlay.json`, классы стен из `overlay/walls.csv`, сверху мерка сечений.
     Своего порога «на линии ≥ 0,8» больше нет: он называл «нехорошим» лист 035-kazan, хороший по В3. Нет модуля / мерка упала — план не трогаем (причина в проверках и счётчике), Claude не зовём.
     Хороший план и лист-3D не трогаем.
  3. Нехороший: стадия `redraw` («Не получилось. Рисую 3D повторно»), вход Claude — лист + увеличенная квартира (статус «не легло» — ВЕСЬ лист, иначе рамка нынешнего плана + `pole_dolya`),
     старый план модель НЕ видит; строка объявления (комнатность + общая площадь, шаблон `obyavlenie`) — в конце приписок, только если известны ОБА числа (нет — строки нет, причина в результате). Задание — боевой PROMPT.md + приписки-файлы из правил (`zadanie`), модель и усилие — из правил (`model`, `effort`):
     тот же механизм годится для первого прохода. Ответ — пиксели картинки 2 → метры и привязка из преобразования вырезки (`perevesti`), место не ищем.
  4. Новый план проходит ту же цепочку, что и первый (чистка → наложение по данной привязке → сторож → `collect` + `build_result`), мерится В3 (`zamena.ocenit`), потом `pravilo_zameny` (`zamena.reshit`):
     заменяет ТОЛЬКО если нынешний нехороший И новый хороший по В3 И проверки без чернил прошли (комнаты, площади, масштаб, контур, вход, окна, комнатность объявления). В `reshit` идут `plan`, `ocenka`, `celostnost`,
     `fit` (оба), `klassy` (классы стен нынешнего и нового из их walls.csv), `kind` (вид листа). Иначе всё возвращается как было.
  4б. ТОЧКА для подтяжки НОВОГО плана ДО мерки и решения (решение директора 06.12 по находке p3: «место» сайт считает по плану ДО подтяжки, сравнивать надо одинаковое с одинаковым — нынешний ГОТОВЫЙ против нового ПОСЛЕ подтяжки):
     новый план → `podtyazhka_fn(ctx, col2, res2, itog) -> (col2, res2)` (T-30: подтяжка с защитой «хуже не станет», свой выключатель `podtyazhka_novogo`, умолчание false; шага пока нет) → мерка В3 → `reshit`.
     Подтяжки нет (выкл / нет функции) — пометка «нет подтяжки» в проверках результата и `itog.podtyazhka`; подтяжка упала — не заменять, откат.
  4в. СТРАХОВКА ПОДТЯЖКИ (T-20261206-22 Б, совет 267 § 3; ключ `podtyazhka_strahovka`, умолчание ВЫКЛ — тогда 4б как было): весь сырой комплект нового (`<opus>`, `out/`, ярлык листа, `ruki.json`) снимается до подтяжки,
     `reshit` считается по сырому и по подтянутому; прошёл подтянутый — показан он; сырой прошёл, подтянутый нет (или подтяжка упала) — комплект ВОССТАНОВЛЕН из снимка и показан сырой (`itog.podtyazhka` «сорвала замену — откат»),
     печать комплекта и sha плана после восстановления сверяются со снимком (решение = показанное); не прошёл ни тот ни тот — первый план. Журнал — `itog['strahovka']`.
  4г. ПОТОЛКА вызовов в сутки НЕТ (решение владельца TG 3713, 06.12): ключ `max_v_sutki` снят (старый файл с ним — ошибка настроек с причиной); счёт вызовов (`sutki`, `zapisat_vyzov`: источник pokupatel/zachet/proba, progon_id)
     и остановки воротами лимита ПОДПИСКИ (`opus_agent.gate`, защита учётки) — только статистика: `python3 tools/floorplan/try_vtoroj_prohod.py statistika [--sutki 1]`.
  5. Результат: `res['etazhi']['vtorojProhod']` {byl, itog: zamenen|ostavlen|ne_nuzhen, pochemu, sec, oblast, proverki[]} и `<opus>/vtoroj-prohod/itog.json`; первый вариант — `<opus>.pervyj`.
Любой сбой = остаётся первый план, задание не падает. Ничего не удаляет (откат — копированием поверх)."""
from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RULES_PATH = HERE.parent / 'scout' / 'rules' / 'try-vtoroj-prohod.json'
KEY = 'vtoroj_prohod'
DIR = 'vtoroj-prohod'
ITOG = 'itog.json'
RUNS_FILE = 'vtoroj-prohod-runs.jsonl'
VOROTA_FILE = 'vtoroj-prohod-vorota.jsonl'     # ворота лимита подписки остановили вызов (отдельно от счёта вызовов)
ISTOCHNIKI = ('pokupatel', 'zachet', 'proba')
NEIZVESTNO, BEZ_METKI = 'neizvestno', 'bez_metki'
ITOGI_FILE = 'vtoroj-prohod-itogi.jsonl'       # счётчик результатов: строка на каждый запуск шага (итог, сбой правила замены) — чтобы «правило упало» было видно, а не тонуло в «не заменён»
SBOJ_UPALO, SBOJ_NET_MODULYA = 'pravilo_upalo', 'net_modulya'
RES_KEY = 'vtorojProhod'
MAX_SIDE, MAX_PIX = 1568, 1_150_000        # больше картинку сервис ужмёт сам, и координаты уедут (как в пилоте)
DEFAULTS = {
    'enabled': False, 'osnova': 'tools/floorplan/etazhi/PROMPT-do-v3.md',
    'zadanie': ['tools/floorplan/etazhi/vtoroj/dopiska.md', 'tools/floorplan/etazhi/vtoroj/dopiska-okna.md'],
    'obyavlenie': 'tools/floorplan/etazhi/vtoroj/dopiska-obyavlenie.md',
    'model': 'claude-opus-5-5', 'effort': 'high', 'timeout_s': 1200, 'ves_list_statusy': ['не легло'], 'pole_dolya': 0.4,
    'podtyazhka_novogo': False,
    'podtyazhka_strahovka': False,                              # T-20261206-22 Б (совет 267 § 3): сырой новый прошёл `reshit`, а подтянутый нет (или подтяжка упала) — вернуть и показать СЫРОЙ комплект целиком; выкл — как было
}
SNYATYE_KLYUCHI = {                                             # ключи, которых больше нет: старый файл настроек с ними — ошибка с причиной, не тихое умолчание (T-18 r3)
    'max_v_sutki': 'ключ снят решением владельца TG 3713 (06.12 12:44): потолка второго прохода в сутки нет, счёт — только статистика (команда `try_vtoroj_prohod.py statistika`); удалите ключ из файла',
}


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _write(p, text: str) -> None:
    p = Path(p)
    tmp = p.with_name('.' + p.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, p)


CHUZHIE_KLYUCHI = {'komnat_obyavl': int}                       # единственное, что из блока читает правило замены r4 (`etazhi/zamena.py`, `komnatnost_obyavleniya`); прочих «чужих порогов» нет (T-20261206-18)
OSHIBKI = '_oshibki'                                            # ключ ответа `rules()`: список строк «ключ «имя»: причина»; пусто/нет ключа — настройки в порядке


class NastroikiError(ValueError):
    """Ошибка настроек второго прохода: в тексте имя ключа и причина (T-20261206-18; раньше неверный тип молча заменялся умолчанием, неизвестный ключ — пропускался)."""


def _tip_ok(e, v) -> bool:
    if isinstance(e, bool):
        return isinstance(v, bool)
    if isinstance(e, (int, float)):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if isinstance(e, list):
        return isinstance(v, list) and all(isinstance(x, str) and x for x in v)
    return isinstance(v, str) and v != ''


def _tip_imya(e) -> str:
    return 'true/false' if isinstance(e, bool) else 'число' if isinstance(e, (int, float)) else 'список непустых строк' if isinstance(e, list) else 'непустая строка'


def rules(path=None, strogo: bool = False) -> dict:
    """Настройки `try-vtoroj-prohod.json` → блок `vtoroj_prohod` с умолчаниями. НЕ молчит об ошибках (T-20261206-18): неверный тип значения, неизвестный ключ (кроме `_…` — пояснений и `komnat_obyavl`),
    нет файла / файл не читается / нет блока — каждая ошибка строкой «ключ «имя»: причина» в `r['_oshibki']`; значение при ошибке — умолчание, но `vklyucheno` тогда ЛОЖЬ, а `step` пишет явную строку
    «второй проход не применён». `strogo=True` — вместо списка NastroikiError со всеми ошибками (для тестов и проверок). Без ошибок `_oshibki` в ответе нет."""
    p = path or RULES_PATH
    d = _load(p)
    oshibki: list[str] = []
    r = dict(DEFAULTS)
    if not isinstance(d, dict):
        oshibki.append(f'ключ «(файл)»: {Path(p).name} не читается или не словарь')
    elif not isinstance(d.get(KEY), dict):
        oshibki.append(f'ключ «{KEY}»: блока нет или он не словарь')
    else:
        for k, v in d[KEY].items():
            if k in SNYATYE_KLYUCHI:
                oshibki.append(f'ключ «{k}»: {SNYATYE_KLYUCHI[k]}')
            elif k in DEFAULTS:
                if _tip_ok(DEFAULTS[k], v):
                    r[k] = v
                else:
                    oshibki.append(f'ключ «{k}»: ждём {_tip_imya(DEFAULTS[k])}, а там {type(v).__name__} {json.dumps(v, ensure_ascii=False)[:40]}')
            elif k in CHUZHIE_KLYUCHI:
                if isinstance(v, CHUZHIE_KLYUCHI[k]) and not isinstance(v, bool):
                    r[k] = v
                else:
                    oshibki.append(f'ключ «{k}»: ждём {CHUZHIE_KLYUCHI[k].__name__}, а там {type(v).__name__}')
            elif not str(k).startswith('_'):
                oshibki.append(f'ключ «{k}»: неизвестный ключ (опечатка? его никто не читает)')
    if oshibki:
        if strogo:
            raise NastroikiError('; '.join(oshibki))
        r[OSHIBKI] = oshibki
    return r


def vklyucheno(r: dict | None = None) -> bool:
    r = r or rules()
    return r.get('enabled') is True and not r.get(OSHIBKI)


# ── мерка «хороший» (одна на старый и новый план) ────────────────────────────────────────────────────────────

def _chislo(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def mera_po_granyam_vkl() -> bool:
    """Ключ `mera_po_granyam` (`etazhi/rules/podtyazhka_posle.json`, T-20261206-14, совет 266): ВЫКЛ (умолчание) — `mesto()` отдаёт сырое число сайта, как до T-14."""
    try:
        import importlib
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        return importlib.import_module('podtyazhka_posle').load_rules().get('mera_po_granyam') is True
    except Exception:  # noqa: BLE001 — нет файла правил: считаем ВЫКЛ, как до T-14
        return False


def mesto(ov, walls_csv=None, strogo: bool = False, po_granyam=None) -> dict:
    """Наложение (`overlay.json`) → {'status', 'na_linii'}: для записи и области (не мерка: «хороший» решает В3 — `mera_v3`).
    «ТЕНЬ» (директор 06.12 по Astra uborka-astra/otvet-1 § 3: «по граням» засчитывает и стену между своей и ЧУЖОЙ линией): по умолчанию (ключ `mera_po_granyam` ВЫКЛ; `po_granyam=None` читает его
    из правил) решает по-прежнему сырое число — `na_linii` = `на_линии` (чернила ПОД осью); по граням — только СВИДЕТЕЛЕМ рядом: `na_linii_po_granyam` (`на_линии_по_граням` из `overlay.json`; нет поля —
    счёт `mesto_plana.dolya_po_granyam(walls_csv)` ТОГО ЖЕ замера, округление до 3 знаков, как у сайта), `na_linii_syroe`, `pokryto`, `na_linii_istochnik`. Нечего посчитать — полей-свидетелей нет (ответ как до T-14).
    ВКЛ (T-20261206-14, совет 266: ось в середине двойной/толстой линии сырое число штрафует до 0) — `na_linii` = по граням; нет ни поля, ни `walls_csv`: `strogo` — ValueError (защита: отказ при сомнении),
    иначе число сырое с пометкой источника."""
    ov = ov if isinstance(ov, dict) else {}
    if ov.get('ne_izmereno'):                           # привязка вырождена (T-20261207-02): числа по walls.csv того же замера не воскрешаем
        if strogo:
            raise ValueError('замер не измерен: %s' % ov['ne_izmereno'])
        return {'status': ov.get('overlay_status'), 'na_linii': None, 'ne_izmereno': ov['ne_izmereno']}
    syroe = _chislo(ov.get('на_линии'))
    m = {'status': ov.get('overlay_status'), 'na_linii': syroe}
    vkl = mera_po_granyam_vkl() if po_granyam is None else po_granyam
    pg, ist = _chislo(ov.get('на_линии_по_граням')), 'overlay.json'
    if pg is None and walls_csv is not None:
        try:
            import importlib
            if str(HERE / 'etazhi') not in sys.path:
                sys.path.append(str(HERE / 'etazhi'))
            d = importlib.import_module('mesto_plana').dolya_po_granyam(Path(walls_csv))
        except Exception:  # noqa: BLE001 — свидетель не должен ронять мерку
            d = None
        pg, ist = (round(d, 3) if d is not None else None), 'walls.csv'
    if pg is None:
        if vkl and strogo:
            raise ValueError('мера по граням: в overlay.json нет на_линии_по_граням и по walls.csv посчитать нельзя — отказ при сомнении')
        if vkl:
            m.update({'na_linii_syroe': syroe, 'na_linii_po_granyam': None, 'pokryto': _chislo(ov.get('покрыто')), 'na_linii_istochnik': 'сырое (по граням нет)'})
        return m
    m.update({'na_linii_syroe': syroe, 'na_linii_po_granyam': pg, 'pokryto': _chislo(ov.get('покрыто')), 'na_linii_istochnik': ist})
    if vkl:
        m['na_linii'] = pg
    return m


def _zamena():
    """Модуль правила замены и мерки В3 (r4, T-28): `etazhi/zamena.py`; нет — ModuleNotFoundError(name='zamena')."""
    import importlib
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    return importlib.import_module('zamena')


def sboj(e: BaseException) -> tuple[str, str]:
    """Сбой чужого модуля → (код счётчика, текст): нет самого модуля — `net_modulya`, прочее (в т.ч. нет функции) — `pravilo_upalo`."""
    if isinstance(e, ModuleNotFoundError) and getattr(e, 'name', None) == 'zamena':
        return SBOJ_NET_MODULYA, 'модуля zamena (etazhi/zamena.py, T-28) нет'
    return SBOJ_UPALO, f'{type(e).__name__}: {str(e)[:120]}'


def mera_v3(plan_path, sheet_path, fit_path, ov, walls_csv, kind: str = 'floor_plan') -> dict:
    """ОДНА мерка «хороший» (В3) для плана на листе: статус места — из `ov` (`overlay.json`), классы стен — из `walls_csv` (замер наложения), сверху — сечения (`zamena.ocenit`, r4).
    → {'ocenka': {…ответ `zamena.ocenit` + 'status', 'na_linii'}, 'klassy': {id стены: класс}}. Нет модуля / нет привязки / лист не открылся / нет булева `horoshij` — исключение (вызывающий: «не трогаем»)."""
    import cv2
    Z = _zamena()
    plan, fit = _load(plan_path), (fit_path if isinstance(fit_path, dict) else _load(fit_path) if fit_path else None)       # привязка — путь или уже прочитанный словарь (`Sostoyanie.fit_lista`)
    if not isinstance(plan, dict) or not isinstance(fit, dict):
        raise ValueError('нет плана или привязки для мерки В3')
    g = cv2.imread(str(sheet_path), cv2.IMREAD_GRAYSCALE)
    if g is None:
        raise ValueError(f'лист не открылся: {sheet_path}')
    if isinstance(ov, dict) and ov.get('ustarel'):                      # T-16: замер не обновился после подтяжки/поиска — это «не измерено», не «плохо» (отчёт r4 T-16): мерку не считаем, вызывающий не трогает
        raise ValueError('замер устарел: %s' % (ov.get('ustarel_prichina') or 'не обновился после подтяжки'))
    if isinstance(ov, dict) and ov.get('ne_izmereno'):                  # то же для вырожденной / заменённой без замера привязки (T-20261207-02): ни места, ни стен — оценки нет
        raise ValueError('замер не измерен: %s' % ov['ne_izmereno'])
    m = mesto(ov, walls_csv)
    klassy = Z.steny_csv(Path(walls_csv))
    oc = dict(Z.ocenit(plan, g, fit, m['status'], klassy, kind))
    if not isinstance(oc.get('horoshij'), bool):
        raise ValueError('мерка В3: нет булева horoshij в ответе')
    return {'ocenka': {**m, **oc}, 'klassy': klassy}                    # ответ `zamena.ocenit` главнее: свои status/na_linii он уже посчитал (m — запасные, для записи)



# ── правило замены — ЧУЖОЙ модуль (r4, T-20261205-28): здесь только вызов через интерфейс ───────────────────────

def _sostoyanie():
    """Единый загрузчик состояния задания (r1, T-20261206-15): `etazhi/sostoyanie.py`."""
    import importlib
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    return importlib.import_module('sostoyanie')


def vhod_pervogo(ctx, col: dict, opus) -> tuple:
    """Входы мерки В3 ПЕРВОГО плана → (plan_path, sheet, fit, overlay, walls_csv) — все из одного состояния итога (`sostoyanie.zagruzit`, T-20261206-18, Д2).
    Раньше: привязка — `col['fit']` (только `overlay/fit.json`), лист — исходный, замер — `col['overlay']` и `walls.csv` «какие есть»: после правок человека и принятого поиска формы это чужие входы
    (kazan-14137580: мера по `fit.json` и исходному листу, а план стоит по `fit-ruki.json`/выправленному листу). Теперь: привязка — `fit_lista` (`poisk-formy/fit-g2.json` при принятом поиске, иначе `fit-ruki`/`fit`),
    лист — выправленный `list-poisk.png` при принятом поиске, иначе исходный; замер — только если он посчитан для ЭТОГО плана, листа и привязки (хеш печати, иначе время).
    Замера нет или он чужой — ValueError с причиной (вызывающий: «не трогаем», причина в проверках; это не ноль и не «плохо»)."""
    wd = Path(getattr(ctx, 'wd', '') or '.')
    zh = wd / 'ruki.json'
    S = _sostoyanie().zagruzit(opus, list_ishodnyj=_list_pokupatelya(ctx), zhurnal=zh if zh.is_file() else None)
    if S.plan_put is None:
        raise ValueError('нет плана итога')
    fit = S.fit_lista if S.fit_lista is not None else S.fit
    if fit is None:
        raise ValueError('нет привязки итога')
    if not S.zamer.izmereno:
        raise ValueError(f'замер не посчитан для этого состояния: {S.zamer.prichina}')
    ov_col = col.get('overlay') if isinstance(col, dict) else None
    if isinstance(ov_col, dict) and ov_col.get('ustarel'):              # T-16: сборка пометила замер устаревшим (перемер после поиска формы не вышел) — «не измерено», не «плохо»
        raise ValueError('замер устарел: %s' % (ov_col.get('ustarel_prichina') or 'не обновился после подтяжки'))
    return S.plan_put, S.list_put or _list_pokupatelya(ctx), fit, S.zamer.overlay, S.zamer.put_walls


def _levels(plan) -> list:
    return [lv for lv in (plan or {}).get('levels') or [] if isinstance(lv, dict)]


def pravilo_zameny(old: dict, new: dict, r: dict, listing_text: str = '') -> tuple[bool, str, list]:
    """Заменять ли старый (нехороший) план новым. Правило и мерка В3 для нового плана — `tools/floorplan/etazhi/zamena.py` (r4, T-20261205-28, ветка trial/v3-dlya-vtorogo); тут не дублируются.
    Интерфейс модуля: `zamena.reshit(old, new, pravila, listing_text) -> (ok: bool, pochemu: str, proverki: [{'kod', 'ok', 'tekst'}])`, где
      old/new = {'plan': dict (метры), 'ocenka': ответ мерки В3 (`mera_v3`: 'horoshij' (bool), 'mera', 'status', 'na_linii', …), 'celostnost': [{'kod', …}],
                 'fit': dict (привязка плана на листе), 'klassy': {id стены: класс} (его walls.csv), 'kind': вид листа ('floor_plan')}; `pravila` — блок `vtoroj_prohod` из try-vtoroj-prohod.json
      (пороги правила замены — НЕ тут, а в `etazhi/zamena.json`); `listing_text` — текст объявления ('' если нет).
    Нет модуля / нет функции / сбой в нём — ЗАГЛУШКА: не заменять, причина строкой (остаётся первый план)."""
    try:
        Z = _zamena()
        ok, pochemu, pr = Z.reshit(old, new, r, listing_text)
        pochemu = str(pochemu)
        if not ok and not pochemu.startswith('не заменён'):
            pochemu = 'не заменён: ' + pochemu                  # единый вид строки «почему» для отказа, чьё бы правило ни ответило
        return bool(ok), pochemu[:300], [{'kod': str(p.get('kod')), 'ok': bool(p.get('ok')), 'tekst': str(p.get('tekst'))[:160]} for p in pr or [] if isinstance(p, dict)]
    except Exception as e:  # noqa: BLE001 — сбой чужого модуля (в т.ч. нет самого модуля и нет функции reshit: AttributeError) = остаётся первый план, но виден в счётчике и в проверках результата
        kod, tekst = sboj(e)
        if kod == SBOJ_NET_MODULYA:
            return False, 'не заменён: модуля правила замены (etazhi/zamena.py, T-28) пока нет', [{'kod': kod, 'ok': False, 'tekst': tekst}]
        return False, f'не заменён: правило замены упало: {tekst}', [{'kod': kod, 'ok': False, 'tekst': tekst}]

# ── область, картинки, сообщение ─────────────────────────────────────────────────────────────────────────────

def ramka(plan, fit, sheet_wh, r: dict) -> tuple[tuple | None, str]:
    """Рамка нынешнего плана на листе + поле `pole_dolya` от большей стороны с каждой стороны → ((x0,y0,x1,y1), '') или (None, причина: берём весь лист)."""
    try:
        s, (sx, sy) = float(fit['scale_px_per_unit_cm']), fit['shift_px']
        if fit.get('flipy') or abs(float(fit.get('rot_deg') or 0.0)) > 1e-6:
            return None, 'привязка с поворотом/отражением'
        pts = [(q[0] * 100 * s + sx, q[1] * 100 * s + sy) for lv in _levels(plan) for w in lv.get('walls') or [] for q in (w['from'], w['to'])]
    except (TypeError, KeyError, ValueError, IndexError):
        return None, 'нет привязки нынешнего плана'
    if not pts:
        return None, 'у нынешнего плана нет стен'
    W, H = sheet_wh
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    m = float(r['pole_dolya']) * max(max(xs) - min(xs), max(ys) - min(ys))
    box = (max(0, int(min(xs) - m)), max(0, int(min(ys) - m)), min(W, int(max(xs) + m + 1)), min(H, int(max(ys) + m + 1)))
    return (box, '') if box[2] - box[0] > 10 and box[3] - box[1] > 10 else (None, 'рамка вырождена')


def oblast(plan, fit, sheet_wh, status, r: dict) -> tuple[tuple, str, str]:
    """→ (рамка px, вид 'ves_list'|'ramka', причина). Статус места из `ves_list_statusy` или рамки нет — весь лист."""
    W, H = sheet_wh
    if status in r['ves_list_statusy']:
        return (0, 0, W, H), 'ves_list', f'статус места {status!r} — весь лист'
    box, why = ramka(plan, fit, sheet_wh, r)
    if box is None:
        return (0, 0, W, H), 'ves_list', why + ' — весь лист'
    return box, 'ramka', 'рамка нынешнего плана + %g %%' % (100 * float(r['pole_dolya']))


METKI_TOCHEK = ('"px_from"', '"image_px"', 'and the pixels from the lines you see', '"sheet_view"', 'On any sheet that is not "flat"')


# совет 276: слова только для первого прохода (П1 3D-вид против фото под углом, П2 размер между гранями, П4 повёрнутый лист) — второму проходу прежние
SLOVA_PERVOGO = (
    ('- Treat a staircase as communal unless the apartment is duplex. In a 3D view where walls are drawn with height, trace walls (and their pixel points) where they meet the floor; this is not the same as a photo taken at an angle ("sheet_view").',
     '- Treat a staircase as communal unless the apartment is duplex. In perspective views, trace walls at their contact with the floor.'),
    ('- Apply a dimension alongside a wall to that wall; stop at the bend when the dimension covers only the segment before it. A printed room dimension is usually the clear length between wall faces (on construction drawings with grid axes it may run between axes): your centreline coordinates are longer than a clear dimension by half a wall thickness at each end.',
     '- Apply a dimension alongside a wall to that wall; stop at the bend when the dimension covers only the segment before it.'),
    ('to distinguish camera distortion from actual diagonals. Preserve the orientation of the drawing (no mirroring, no quarter turns) and its evidenced angles; on a sheet turned by a few degrees, run the main walls along x and y in metres.',
     'to distinguish camera distortion from actual diagonals. Preserve the orientation of the drawing and its evidenced angles.'),
)


def bez_tochek(tekst: str) -> str:
    """Задание чтения без строк «точек стен» и «вид листа» (T-20261207-16, советы 274/275b): второй проход и так весь в пикселях СВОЕЙ картинки (`dopiska.md`), а {W} x {H} первого прохода —
    про другую картинку.
    Основа второго прохода — прежнее английское задание `PROMPT-do-v3.md` (T-20261207-32): метки ниже английские, на русском v3 они ничего не вырежут."""
    for novoe, prezhnee in SLOVA_PERVOGO:
        tekst = tekst.replace(novoe, prezhnee)
    tekst = re.sub(r', "px_from": \[[^\]]*\], "px_to": \[[^\]]*\]', '', tekst)
    tekst = tekst.replace(' "sheet_view": "flat",', '')
    return ''.join(s for s in tekst.splitlines(keepends=True) if not any(m in s for m in METKI_TOCHEK))


def _mashtab(w, h):
    return min(MAX_SIDE / max(w, h), (MAX_PIX / (w * h)) ** 0.5)


def _jpg(img) -> bytes:
    import cv2
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError('jpg не закодировался')
    return buf.tobytes()


def _blok(data: bytes) -> dict:
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(data).decode()}}


_RE_KOMN = re.compile(r'комнат\w*\s*[:=\-—]?\s*(\d{1,2})(?!\d)|(?<![\d,.])(\d{1,2})\s*[-‑–]?\s*(?:комн\b|комнатн|к\.?\s*кв|к\b)', re.I)
_RE_PLOSH = re.compile(r'(?:общ\w*(?:\s+площад\w*)?|площад\w*\s+общ\w*|total\s+area)\s*[:=\-—]?\s*(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:м|m|кв)', re.I)


def dannye_obyavleniya(*texts) -> dict:
    """Комнатность и общая площадь из текстов объявления (строка `dlya_llm` «комнат 2; общая 54,3 м²…», текст с сайта, слова человека; по порядку — первый, где нашлось).
    → {'komnat': int|None, 'ploshchad': float|None, 'pochemu': str}. Студия, «две площади» или не нашли — этого поля нет (строку тогда не добавляем)."""
    komnat = plosh = None
    for t in texts:
        t = t or ''
        if komnat is None and not re.search(r'студи', t, re.I):
            m = _RE_KOMN.search(t)
            if m:
                komnat = int(m.group(1) or m.group(2))
                komnat = komnat if 1 <= komnat <= 12 else None
        if plosh is None:
            vals = sorted({round(float(m.group(1).replace(',', '.')), 1) for m in _RE_PLOSH.finditer(t)})
            if len(vals) == 1 and 8 <= vals[0] <= 1000:
                plosh = vals[0]
            elif not vals:
                with contextlib.suppress(Exception):
                    import listing as LS
                    ta = LS.total_area(t)
                    plosh = float(ta['m2']) if ta else None
    miss = [n for n, v in (('комнатность', komnat), ('общая площадь', plosh)) if v is None]
    return {'komnat': komnat, 'ploshchad': plosh, 'pochemu': ('в объявлении нет: ' + ', '.join(miss)) if miss else ''}


def stroka_obyavleniya(dan: dict | None, r: dict, repo: Path = REPO) -> tuple[str, str]:
    """→ (строка для задания или '', почему нет). Нужны ОБА числа; шаблон — файл `obyavlenie` из правил."""
    dan = dan or {}
    if dan.get('komnat') is None or dan.get('ploshchad') is None:
        return '', dan.get('pochemu') or 'в объявлении нет комнатности и общей площади'
    f = r.get('obyavlenie')
    if not f:
        return '', 'строка объявления выключена правилом'
    try:
        t = (Path(repo) / f).read_text(encoding='utf-8')
    except OSError:
        return '', 'файл строки объявления не читается'
    s = ('%g' % dan['ploshchad'])
    return t.replace('{N}', str(int(dan['komnat']))).replace('{S}', s), ''


def sobrat(papka, sheet, box, r: dict, repo: Path = REPO, obyav: dict | None = None) -> dict:
    """Входы Claude: 1.jpg (лист целиком), 2.jpg (увеличенная область), msg.json (сообщение `claude -p --input-format stream-json`), perehod.json (преобразование вырезки).
    Старого плана здесь нет; строка объявления (`obyav` = `dannye_obyavleniya`) — после приписок, только если известны комнатность И общая площадь. → perehod (dict)."""
    import cv2
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    im = cv2.imread(str(sheet), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError(f'лист не открылся: {sheet}')
    H, W = im.shape[:2]
    x0, y0, x1, y1 = box
    k1 = min(1.0, _mashtab(W, H))
    im1 = cv2.resize(im, (round(W * k1), round(H * k1)), interpolation=cv2.INTER_AREA) if k1 < 1 else im
    cw, ch = x1 - x0, y1 - y0
    k = _mashtab(cw, ch)
    w2, h2 = max(1, int(cw * k)), max(1, int(ch * k))
    kx, ky = w2 / cw, h2 / ch
    im2 = cv2.resize(im[y0:y1, x0:x1], (w2, h2), interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
    data = [_jpg(im1), _jpg(im2)]
    for i, d in enumerate(data, 1):
        (papka / f'{i}.jpg').write_bytes(d)
    tekst = bez_tochek((Path(repo) / r['osnova']).read_text(encoding='utf-8'))
    for f in r['zadanie']:
        tekst += (Path(repo) / f).read_text(encoding='utf-8').replace('{W}', str(w2)).replace('{H}', str(h2))
    stroka, net = stroka_obyavleniya(obyav, r, Path(repo))
    if stroka:
        tekst += ('' if tekst.endswith('\n') else '\n') + stroka.lstrip('\n')
    content = [{'type': 'text', 'text': tekst}]
    for i, d in enumerate(data, 1):
        content += [{'type': 'text', 'text': f'Picture {i}'}, _blok(d)]
    msg = {'type': 'user', 'message': {'role': 'user', 'content': content}}
    _write(papka / 'msg.json', json.dumps(msg, ensure_ascii=False) + '\n')
    per = {'sheet_px': [W, H], 'oblast': [x0, y0, x1, y1], 'k': [kx, ky], 'kartinka2_px': [w2, h2],
           'formula': 'лист_x = x0 + u / kx; лист_y = y0 + v / ky (u, v — пиксели картинки 2)', 'model': r['model'], 'effort': r['effort'], 'zadanie': [r['osnova']] + list(r['zadanie']),
           'obyavlenie': {'stroka': bool(stroka), 'pochemu': net, 'komnat': (obyav or {}).get('komnat'), 'ploshchad': (obyav or {}).get('ploshchad')}}
    _write(papka / 'perehod.json', json.dumps(per, ensure_ascii=False, indent=1))
    return per


# ── ответ Claude → план в метрах + привязка ──────────────────────────────────────────────────────────────────

def json_iz(text: str) -> dict:
    m = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text or '', re.S)
    s = m.group(1) if m else (text or '')[(text or '').index('{'):(text or '').rindex('}') + 1]
    d = json.loads(s)
    if not isinstance(d, dict):
        raise ValueError('ответ не объект')
    return d


def perevesti(raw: dict, per: dict) -> tuple[dict, dict, float]:
    """Ответ (пиксели картинки 2, `units: px`) → (план в метрах, привязка на лист БЕЗ поиска места, расхождение масштаба осей). Как `perevod.py` пилота."""
    if raw.get('units') != 'px':
        raise ValueError(f'единицы не px: {raw.get("units")!r}')
    ppm = float(raw['px_per_m'])
    if not ppm > 1:
        raise ValueError(f'px_per_m {ppm!r}')
    (kx, ky), (x0, y0) = per['k'], per['oblast'][:2]
    pts = [w[e] for lv in raw['levels'] for w in lv['walls'] for e in ('from', 'to')]
    if not pts:
        raise ValueError('нет стен')
    u0, v0 = min(p[0] for p in pts), min(p[1] for p in pts)
    kk = (kx + ky) / 2

    def P(q):
        return [round((q[0] - u0) / ppm, 4), round((q[1] - v0) / ppm, 4)]

    def L(a):
        return round(a / ppm, 4)
    plan = copy.deepcopy(raw)
    plan['units'] = 'm'
    plan.pop('px_per_m')
    for lv in plan['levels']:
        for w in lv['walls']:
            w['from'], w['to'] = P(w['from']), P(w['to'])
            if 'thickness' in w:
                w['thickness'] = L(w['thickness'])
        for o in lv.get('openings') or []:
            o['offset'], o['width'] = L(o['offset']), L(o['width'])
        for rm in lv.get('rooms') or []:
            rm['polygon'] = [P(q) for q in rm['polygon']]
        for f in lv.get('furniture') or []:
            if 'center' in f:
                f['center'] = P(f['center'])
            if 'size' in f:
                f['size'] = [L(a) for a in f['size']]
        for s in lv.get('stairs') or []:
            s['from'], s['to'], s['width'] = P(s['from']), P(s['to']), L(s['width'])
    fit = dict(found='fit', scale_px_per_unit_cm=ppm / (100 * kk), shift_px=[x0 + u0 / kx, y0 + v0 / ky], flipy=False, rot_deg=0.0, rot_center_cm=None,
               sheet_px=per['sheet_px'], istochnik='преобразование вырезки, место не искали')
    return plan, fit, abs(kx - ky) / kk


def proverki_grafa(plan: dict) -> dict:
    """Числа графа стен (справка в itog): висячие узлы, вершины комнат вне узлов, вход."""
    lv = plan['levels'][0]
    uzly: dict = {}
    for w in lv['walls']:
        for e in ('from', 'to'):
            uzly[tuple(w[e])] = uzly.get(tuple(w[e]), 0) + 1
    return {'sten': len(lv['walls']), 'komnat': len(lv.get('rooms') or []), 'proemov': len(lv.get('openings') or []), 'visyachih': sum(1 for n in uzly.values() if n == 1),
            'vershin_vne_uzlov': sum(1 for rm in lv.get('rooms') or [] for q in rm['polygon'] if tuple(q) not in uzly)}


SKHEMA_OPENING_TYPES = ('door', 'window', 'passage')
SKHEMA_COORD_MAX = 10000.0        # метры; всё, что дальше, — мусор (защита от неконечных и взорванных чисел, не правило формы)


def _skhema_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) <= SKHEMA_COORD_MAX


def _skhema_pt(v) -> bool:
    return isinstance(v, (list, tuple)) and len(v) >= 2 and _skhema_num(v[0]) and _skhema_num(v[1])


def proverit_skhemu(plan, ishod: dict) -> list:
    """Схема plan.v1 в объёме, нужном дальше (стены, проёмы на существующих стенах, комнаты); те же уровни и единицы, что у входного плана. → список ошибок (пусто — годен)."""
    err = []
    if not isinstance(plan, dict):
        return ['план не словарь']
    if plan.get('units') != ishod.get('units'):
        err.append(f'единицы {plan.get("units")!r} вместо {ishod.get("units")!r}')
    lv_in = [lv.get('id') for lv in ishod.get('levels') or []]
    lv = plan.get('levels')
    if not isinstance(lv, list) or [x.get('id') if isinstance(x, dict) else None for x in lv] != lv_in:
        return err + [f'уровни не те же: {lv_in}']
    for L in lv:
        ws, ops, rms = L.get('walls'), L.get('openings') or [], L.get('rooms') or []
        if not isinstance(ws, list) or not ws:
            err.append(f'{L.get("id")}: нет стен')
            continue
        ids = set()
        for w in ws:
            if not isinstance(w, dict) or not isinstance(w.get('id'), str) or w['id'] in ids:
                err.append(f'{L.get("id")}: стена без id или id повторён ({w.get("id") if isinstance(w, dict) else w})')
                continue
            ids.add(w['id'])
            if not (_skhema_pt(w.get('from')) and _skhema_pt(w.get('to'))):
                err.append(f'стена {w["id"]}: from/to не пары чисел')
            if 'thickness' in w and not (_skhema_num(w['thickness']) and w['thickness'] > 0):
                err.append(f'стена {w["id"]}: толщина не число > 0')
        if not isinstance(ops, list) or not isinstance(rms, list):
            err.append(f'{L.get("id")}: openings/rooms не списки')
            continue
        oids = set()
        for o in ops:
            if not isinstance(o, dict) or not isinstance(o.get('id'), str) or o['id'] in oids:
                err.append(f'{L.get("id")}: проём без id или id повторён')
                continue
            oids.add(o['id'])
            if o.get('wall') not in ids:
                err.append(f'проём {o["id"]}: стены {o.get("wall")!r} нет')
            if o.get('type') not in SKHEMA_OPENING_TYPES:
                err.append(f'проём {o["id"]}: тип {o.get("type")!r}')
            if not (_skhema_num(o.get('offset')) and _skhema_num(o.get('width')) and o['width'] > 0):
                err.append(f'проём {o["id"]}: offset/width')
        rids = set()
        for r in rms:
            if not isinstance(r, dict) or not isinstance(r.get('id'), str) or r['id'] in rids:
                err.append(f'{L.get("id")}: комната без id или id повторён')
                continue
            rids.add(r['id'])
            pg = r.get('polygon')
            if not (isinstance(pg, list) and len(pg) >= 3 and all(_skhema_pt(p) for p in pg)):
                err.append(f'комната {r["id"]}: polygon < 3 точек или не числа')
        if not rms:
            err.append(f'{L.get("id")}: нет комнат')
    return err


def skhema(plan: dict) -> list:
    """Схема в объёме, нужном дальше (стены, проёмы на существующих стенах, комнаты ≥ 3 точек) — на самом плане. (Проверка вынесена из удалённого проверяльщика GPT, Z26 п.6.)"""
    return proverit_skhemu(plan, {'units': plan.get('units'), 'levels': [{'id': lv.get('id')} for lv in _levels(plan)]})


# ── вызов Claude ─────────────────────────────────────────────────────────────────────────────────────────────

def zapusk(msg: dict, r: dict, run=subprocess.run) -> dict:
    """Один вызов `claude -p` по подписке (учётка службы /try, перебор — `opus_agent.CLAUDE`; ворота лимита — `opus_agent.gate`). Ничего не бросает.
    → {'rc', 'sec', 'tekst', 'oshibka', 'tokeny'}: пустой tekst + oshibka — не вызывали / не ответил."""
    out = {'rc': None, 'sec': 0.0, 'tekst': '', 'oshibka': '', 'tokeny': None}
    t0 = time.time()
    try:
        import opus_agent as OA
        st, why, _sec = OA.gate(OA.limit_numbers())
        if st != 'ok':
            out['oshibka'] = f'ворота лимита: {st} — {why}'[:200]
            return out
        claude = OA.find_claude()
        cmd = OA.build_cmd(claude, r['effort'])
        cmd[cmd.index('--model') + 1] = r['model']
        env, _removed = OA.clean_env(effort=r['effort'])
        os.makedirs(OA.CWD, exist_ok=True)
        p = run(cmd, input=json.dumps(msg, ensure_ascii=False) + '\n', capture_output=True, text=True, cwd=OA.CWD, env=env, timeout=float(r['timeout_s']))
        out['rc'] = p.returncode
        parsed = OA.parse_stream(p.stdout)
        res = parsed.get('result') or {}
        out['tekst'] = str(res.get('result') or '')
        u = res.get('usage') or {}
        out['tokeny'] = u.get('output_tokens')
        hit = OA.limit_hit(parsed)
        if hit:
            out['oshibka'] = hit[:200]
            out['tekst'] = ''
        elif p.returncode != 0 or not res or res.get('is_error'):
            out['oshibka'] = f'вызов не удался rc={p.returncode}: {str(res.get("result") or p.stderr or "")[:150]}'
            out['tekst'] = ''
    except subprocess.TimeoutExpired:
        out['oshibka'] = f'не ответил за {int(r["timeout_s"])} с'
    except Exception as e:  # noqa: BLE001 — любой сбой вызова = остаётся первый план
        out['oshibka'] = f'{type(e).__name__}: {str(e)[:150]}'
    out['sec'] = round(time.time() - t0, 1)
    return out


def _stroki(base, imya: str, now: float, dney: float):
    """Строки журнала `base/imya` (jsonl) за последние `dney` суток → словари. Нет файла / битая строка — пропуск."""
    try:
        with open(Path(base) / imya, encoding='utf-8') as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                    if isinstance(d, dict) and now - float(d.get('t', 0)) < 86400 * dney:
                        yield d
                except (ValueError, TypeError, AttributeError):
                    continue
    except OSError:
        return


def sutki(base, now: float | None = None, dney: float = 1) -> int:
    """Сколько раз за последние `dney` суток шаг дошёл до вызова модели (запись — перед вызовом, в том числе остановленным воротами лимита подписки). ТОЛЬКО статистика: потолка в сутки нет (владелец TG 3713, 06.12)."""
    return sum(1 for _ in _stroki(base, RUNS_FILE, time.time() if now is None else now, dney))


def istochnik(ctx=None) -> str:
    """Откуда запуск /try: `pokupatel` (по умолчанию — боевой путь), `zachet` (зачётный прогон по листам), `proba` (проба/отладка). Источник — `ctx.istochnik`, иначе переменная окружения `TRY_ISTOCHNIK`
    (её ставит запускающий зачёт/пробу: наследуется процессом задания). Чужое значение — `neizvestno` (в статистике отдельной строкой, не «покупатель»)."""
    v = str(getattr(ctx, 'istochnik', None) or os.environ.get('TRY_ISTOCHNIK') or 'pokupatel').strip()
    return v if v in ISTOCHNIKI else NEIZVESTNO


def progon_id(ctx=None) -> str | None:
    """Номер зачётного прогона (чтобы считать вызовы по прогону): `ctx.progon_id`, иначе `TRY_PROGON_ID`; нет — None."""
    v = str(getattr(ctx, 'progon_id', None) or os.environ.get('TRY_PROGON_ID') or '').strip()
    return v or None


def zapisat_vyzov(base, job_id: str, istochnik: str | None = None, progon_id: str | None = None) -> None:
    """Строка в счёт вызовов: время, задание, источник, номер прогона. Без `istochnik` (старый вызов / старые записи) — метки нет, статистика считает такие отдельно (`bez_metki`)."""
    zap = {'t': time.time(), 'job': job_id}
    if istochnik:
        zap['istochnik'] = istochnik
    if progon_id:
        zap['progon_id'] = progon_id
    try:
        Path(base).mkdir(parents=True, exist_ok=True)
        with open(Path(base) / RUNS_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(zap, ensure_ascii=False) + '\n')
    except OSError:
        pass


def zapisat_vorota(base, job_id: str, prichina: str, istochnik: str | None = None, progon_id: str | None = None) -> None:
    """Ворота лимита ПОДПИСКИ (`opus_agent.gate`, защита учётки от выхода за недельный лимит — не наш потолок) остановили вызов: отдельная строка, в статистике — отдельной строкой."""
    zap = {'t': time.time(), 'job': job_id, 'prichina': str(prichina)[:200]}
    if istochnik:
        zap['istochnik'] = istochnik
    if progon_id:
        zap['progon_id'] = progon_id
    try:
        Path(base).mkdir(parents=True, exist_ok=True)
        with open(Path(base) / VOROTA_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(zap, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _po_istochniku(zapisi) -> dict:
    c = {k: 0 for k in ISTOCHNIKI}
    c.update({NEIZVESTNO: 0, BEZ_METKI: 0})
    for d in zapisi:
        i = d.get('istochnik')
        c[i if i in ISTOCHNIKI else BEZ_METKI if i is None else NEIZVESTNO] += 1
    return c


def statistika(base, now: float | None = None, dney: float = 1) -> dict:
    """Статистика вторых проходов за последние `dney` суток — только счёт, без потолка: {'dney', 'vsego', 'po_istochniku': {pokupatel, zachet, proba, neizvestno, bez_metki},
    'progony': {progon_id: n}, 'vorota': {'vsego', 'po_istochniku'}}. `vsego` — запись «дошли до вызова», включая остановленные воротами лимита подписки (они — в `vorota`)."""
    now = time.time() if now is None else now
    vyz = list(_stroki(base, RUNS_FILE, now, dney))
    vor = list(_stroki(base, VOROTA_FILE, now, dney))
    prog: dict = {}
    for d in vyz:
        if d.get('progon_id'):
            prog[str(d['progon_id'])] = prog.get(str(d['progon_id']), 0) + 1
    return {'dney': dney, 'vsego': len(vyz), 'po_istochniku': _po_istochniku(vyz), 'progony': prog, 'vorota': {'vsego': len(vor), 'po_istochniku': _po_istochniku(vor)}}


def stroki_statistiki(st: dict) -> list:
    """Печать: «вторых проходов за сутки: N (покупатели k, зачёт m, пробы p)» + (если есть) прочие метки, зачёт по прогонам и ворота лимита подписки."""
    p = st['po_istochniku']
    kogda = 'сутки' if st['dney'] == 1 else '%g сут.' % st['dney']
    extra = ''.join(f', {nm} {p[k]}' for k, nm in ((BEZ_METKI, 'без метки источника (старые записи)'), (NEIZVESTNO, 'неизвестный источник')) if p[k])
    out = [f'вторых проходов за {kogda}: {st["vsego"]} (покупатели {p["pokupatel"]}, зачёт {p["zachet"]}, пробы {p["proba"]}{extra})']
    if st['progony']:
        out.append('по прогонам (progon_id): ' + ', '.join(f'{k} — {v}' for k, v in sorted(st['progony'].items())))
    v = st['vorota']
    out.append(f'ворота лимита подписки (защита учётки, не наш потолок) остановили вызов: {v["vsego"]}' + (' (покупатели %d, зачёт %d, пробы %d)' % (v['po_istochniku']['pokupatel'], v['po_istochniku']['zachet'], v['po_istochniku']['proba']) if v['vsego'] else ''))
    return out


def zapisat_itog(base, job_id: str, itog: dict) -> None:
    """Строка в счётчик результатов: итог, был ли сбой правила замены (`pravilo_upalo` | `net_modulya` | null), статусы первого/нового плана."""
    sboj = next((p.get('kod') for p in itog.get('proverki') or [] if p.get('kod') in (SBOJ_UPALO, SBOJ_NET_MODULYA)), None)
    try:
        Path(base).mkdir(parents=True, exist_ok=True)
        with open(Path(base) / ITOGI_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'t': time.time(), 'job': job_id, 'itog': itog.get('itog'), 'sboj': sboj, 'pochemu': str(itog.get('pochemu') or '')[:200]}, ensure_ascii=False) + '\n')
    except OSError:
        pass


def schetchik(base) -> dict:
    """Счётчик результатов: {'zamenen': n, 'ostavlen': n, 'ne_nuzhen': n, 'pravilo_upalo': n, 'net_modulya': n}. Нет файла — нули."""
    c = {'zamenen': 0, 'ostavlen': 0, 'ne_nuzhen': 0, SBOJ_UPALO: 0, SBOJ_NET_MODULYA: 0}
    try:
        for ln in open(Path(base) / ITOGI_FILE, encoding='utf-8'):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if d.get('itog') in c:
                c[d['itog']] += 1
            if d.get('sboj') in c:
                c[d['sboj']] += 1
    except OSError:
        pass
    return c


# ── шаг цепочки ──────────────────────────────────────────────────────────────────────────────────────────────

def _kopiya(src: Path, dst: Path) -> None:
    """Папку src — поверх dst (ничего не удаляет). Нет src — молча."""
    if Path(src).is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)


def _otchet(res: dict, itog: dict) -> dict:
    blk = {k: itog.get(k) for k in ('byl', 'itog', 'pochemu', 'sec', 'oblast') if itog.get(k) is not None}
    blk['pochemu'] = str(blk.get('pochemu') or '')[:300]
    if isinstance(itog.get('obyavlenie'), dict):
        blk['obyavlenie'] = itog['obyavlenie']
    if itog.get('proverki'):
        blk['proverki'] = [{'kod': p['kod'], 'ok': p['ok'], 'tekst': p['tekst']} for p in itog['proverki']][:12]
    res.setdefault('etazhi', {})[RES_KEY] = blk
    return res


def step(ctx, col: dict, res: dict, peresobrat, zapusk_fn=None, polnyj_fn=None, install_fn=None, sobrat_fn=None, r: dict | None = None, listing_text: str = '',
         list_3d: bool = False, pre=None, mera_fn=None, podtyazhka_fn=None) -> dict:
    """→ итоговый `res` (первый или с новым планом). `peresobrat()` → (col2, res2): `collect` + `build_result` по файлам `<opus>` (вызывающий). Ничего не бросает; выкл — `res` как пришёл.
    `pre` — имена в `<opus>` ДО первой сборки результата: всё, что сборка добавила (резервные `plan-clean.do-*.json` и др.), перед повторной сборкой убирается в сторону переименованием
    (иначе `plan_po_pravilam` возьмёт резерв СТАРОГО плана вместо нового); нет `pre` — повторная сборка не запускается (остаётся первый план).
    `mera_fn(plan_path, sheet, fit_path, ov, walls_csv, kind) -> {'ocenka', 'klassy'}` — мерка В3 (по умолчанию `mera_v3`, подменяется в тестах); `podtyazhka_fn(ctx, col2, res2, itog) -> (col2, res2)` — подтяжка нового плана (T-30) ДО мерки и решения: возвращает `col2` с итоговым планом, привязкой и ЗАНОВО замеренным местом
    (`col2['overlay']`, `<opus>/overlay/walls.csv`) — мерка В3 нового берёт их."""
    r = r or rules()
    if r.get(OSHIBKI):                                          # настройки с ошибкой (T-20261206-18): безопасный путь — второй проход НЕ применён, но не молча: строка в отчёте, счётчике и консоли
        itog = {'byl': False, 'itog': 'nastroiki_oshibka', 'sec': 0.0,
                'pochemu': 'второй проход не применён: ошибка настроек try-vtoroj-prohod.json — ' + '; '.join(str(x) for x in r[OSHIBKI])[:240]}
        if getattr(ctx, 'runs_base', None):
            zapisat_itog(ctx.runs_base, getattr(ctx, 'job_id', ''), itog)
        print(f'[try_etazhi] второй проход: не применён, {itog["pochemu"]}', flush=True)
        return _otchet(res, itog)
    if not vklyucheno(r):
        return res
    t0 = time.time()
    itog: dict = {'byl': False, 'itog': 'ne_nuzhen', 'pochemu': '', 'sec': 0.0}
    opus = Path(ctx.opus)
    snap_opus = opus.with_name('opus.pervyj')
    tronuli = False
    mera = mera_fn or mera_v3
    try:
        a, klassy = mesto(col.get('overlay')), {}
        itog['pervyj'] = a
        if list_3d:
            itog['pochemu'] = 'лист — 3D-картинка, не трогаем'
        else:
            try:                                                # нынешний план — той же мерой В3, что и новый; нет мерки — не трогаем (Claude не зовём)
                m = mera(*vhod_pervogo(ctx, col, opus), KIND)       # T-20261206-18 (Д2): план, привязка, лист и замер первого плана — из одного состояния итога (`sostoyanie.zagruzit`), не из разных файлов
                a, klassy = m['ocenka'], m['klassy']
                itog['pervyj'] = a
            except Exception as e:  # noqa: BLE001 — мерку не посчитали: план не трогаем, причина видна в проверках и счётчике
                kod, tekst = sboj(e)
                itog.update(itog='ostavlen', pochemu=f'не заменён: мерка В3 нынешнего плана не посчиталась — {tekst}', proverki=[{'kod': kod, 'ok': False, 'tekst': tekst}])
                a = None
            if a is None:
                pass
            elif a['horoshij']:
                itog['pochemu'] = f'план хороший по В3 (место {a.get("status")!r}, на линии {a.get("na_linii")}) — не трогаем'
            else:                                               # потолка вызовов в сутки нет (владелец TG 3713, 06.12): счёт — только статистика; защита учётки — ворота лимита подписки в `zapusk`
                tronuli = True
                _vtoroj(ctx, col, res, a, klassy, r, itog, opus, snap_opus, peresobrat, zapusk_fn or zapusk, polnyj_fn, install_fn, sobrat_fn or sobrat, listing_text, pre, mera, podtyazhka_fn)
                if itog.get('res') is not None:
                    res = itog.pop('res')
    except Exception as e:  # noqa: BLE001 — любой сбой шага = остаётся первый план, причина в справке
        itog.update(itog='ostavlen', pochemu=f'сбой шага: {type(e).__name__}: {str(e)[:150]}')
        if tronuli:
            _otkat(ctx, opus, snap_opus)
    itog['sec'] = round(time.time() - t0, 1)
    itog.pop('res', None)
    if itog['byl'] or itog['itog'] != 'ne_nuzhen':
        try:
            (opus / DIR).mkdir(parents=True, exist_ok=True)
            _write(opus / DIR / ITOG, json.dumps(itog, ensure_ascii=False, indent=1, default=str))
        except OSError:
            pass
    if getattr(ctx, 'runs_base', None):
        zapisat_itog(ctx.runs_base, getattr(ctx, 'job_id', ''), itog)
    if isinstance(getattr(ctx, 't', None), dict):
        ctx.t[KEY] = itog['sec']
    print(f'[try_etazhi] второй проход: {itog["itog"]} ({itog["pochemu"]}), {itog["sec"]:g} с', flush=True)
    return _otchet(res, itog)


def _snimki(ctx) -> dict:
    """Что, кроме `<opus>`, меняют `install` и повторная сборка: `<root>/out` (результат переходника), `<run>/table.tsv` (ярлык листа), `<wd>/ruki.json` — копии «первого варианта»."""
    root, run, wd = Path(ctx.root), Path(ctx.run), Path(ctx.wd)
    kop = {'out': (root / 'out', root / 'out.pervyj'), 'table': (run / 'table.tsv', run / 'table.pervyj.tsv'), 'ruki': (wd / 'ruki.json', wd / 'ruki.pervyj.json')}
    for src, dst in kop.values():
        with contextlib.suppress(OSError):
            _kopiya(src, dst) if src.is_dir() else (src.is_file() and shutil.copyfile(src, dst))
    return kop


def _otkat(ctx, opus: Path, snap_opus: Path) -> None:
    """Вернуть первый вариант: копии поверх (ничего не удаляем — файлы второго прохода остаются для разбора): `opus.pervyj` → `<opus>`, `out.pervyj` → `<root>/out`, ярлык листа, `ruki.json`."""
    with contextlib.suppress(OSError):
        _kopiya(snap_opus, opus)
    root, run, wd = Path(ctx.root), Path(ctx.run), Path(ctx.wd)
    with contextlib.suppress(OSError):
        _kopiya(root / 'out.pervyj', root / 'out')
    for src, dst in ((run / 'table.pervyj.tsv', run / 'table.tsv'), (wd / 'ruki.pervyj.json', wd / 'ruki.json')):
        with contextlib.suppress(OSError):
            if src.is_file():
                shutil.copyfile(src, dst)


def _v_storonu(opus: Path, pre, kuda: Path) -> list:
    """Всё, что первая сборка результата добавила в `<opus>` (нет в `pre`), — в `kuda` переименованием; сам `vtoroj-prohod` и `.pervyj` не трогаем. → имена."""
    kuda.mkdir(parents=True, exist_ok=True)
    moved = []
    for p in sorted(Path(opus).iterdir()):
        if p.name in pre or p.name == DIR:
            continue
        os.replace(p, kuda / p.name)
        moved.append(p.name)
    return moved


POD_KOD = 'podtyazhka_novogo'                                # строка проверок: подтяжка нового плана до решения (ok=False — «нет подтяжки», справка, не отказ)
KIND = 'floor_plan'                                             # вид листа для мерки В3 (3D-листы сюда не доходят)


def _list_pokupatelya(ctx) -> Path:
    """Лист покупателя — исходный `plans/<sid>/plan.*` (не выправленный поиском): привязки и рамки — в его пикселях."""
    return next((p for p in sorted((Path(ctx.plans) / ctx.sid).glob('plan.*'))), None) or Path(ctx.sheet)


# ── страховка подтяжки нового плана (T-20261206-22 Б, совет 267 § 3, Astra: «весь сырой кандидат, решение = показанный комплект») ───────────────────

STRAH_KOD = 'podtyazhka_strahovka'
SYROJ_DIR = 'syroj-komplekt'                                    # <opus>/vtoroj-prohod/syroj-komplekt/<opus|out|table.tsv|ruki.json> + pechat.json: копия сырого комплекта ДО подтяжки
POD_SLED = 'podtyazhka-sled'                                    # <opus>/vtoroj-prohod/podtyazhka-sled/…: то, что подтяжка добавила и откат убрал в сторону (не удаляем)


def _sha_plana(plan) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False, default=float).encode('utf-8')).hexdigest()


def _reshit_komplekta(mera, col2, res2, sheet, opus: Path, old: dict, r: dict, listing_text: str) -> tuple:
    """Решение замены по комплекту нового плана, КАК ОН ЛЕЖИТ В `<opus>` СЕЙЧАС: мерка В3 нового (его наложение и walls.csv) + `pravilo_zameny`.
    → (ok, почему, проверки, оценка нового | None, sha плана, по которому решили | None). Мерка не посчиталась — не заменять, сбой виден."""
    try:
        m2 = mera(col2['plan'], sheet, col2.get('fit'), col2.get('overlay'), opus / 'overlay' / 'walls.csv', KIND)
    except Exception as e:  # noqa: BLE001 — мерки нового нет: не заменять, сбой виден
        kod, tekst = sboj(e)
        return False, f'не заменён: мерка В3 нового плана не посчиталась — {tekst}', [{'kod': kod, 'ok': False, 'tekst': tekst}], None, None
    plan = _load(col2['plan']) or {}
    new = {'plan': plan, 'ocenka': m2['ocenka'], 'celostnost': (res2.get('etazhi') or {}).get('celostnost') or [],
           'fit': _load(col2['fit']) if col2.get('fit') else None, 'klassy': m2['klassy'], 'kind': KIND}
    ok, pochemu, pr = pravilo_zameny(old, new, r, listing_text)
    return ok, pochemu, pr, new['ocenka'], _sha_plana(plan)


def _komplekt_puti(ctx, opus) -> list:
    """Из чего состоит показываемый комплект задания: (имя, путь, папка?) — `<opus>` (план, привязка, замеры, наложения, результат сборки), `<root>/out`, ярлык листа, `ruki.json`."""
    root, run, wd = Path(ctx.root), Path(ctx.run), Path(ctx.wd)
    return [('opus', Path(opus), True), ('out', root / 'out', True), ('table.tsv', run / 'table.tsv', False), ('ruki.json', wd / 'ruki.json', False)]


def _pechat_komplekta(ctx, opus) -> dict:
    """{имя: {относительный путь: sha256}} по всем файлам комплекта (в `<opus>` — без папки второго прохода)."""
    out: dict = {}
    for imya, p, papka in _komplekt_puti(ctx, opus):
        d: dict = {}
        if papka and p.is_dir():
            d = _pechat_papki(p, imya == 'opus')
        elif not papka and p.is_file():
            d[''] = hashlib.sha256(p.read_bytes()).hexdigest()
        out[imya] = d
    return out


PASPORT_FAJL = 'pasport.json'                                    # паспорт задания (T-19): в печать комплекта НЕ входит — общий установщик дописывает в него `ustanovki` при каждой записи (и при самом откате), это не порча результата


def _pechat_papki(p: Path, bez_vtorogo_prohoda: bool) -> dict:
    """{относительный путь: sha256} по файлам папки `p` (для `<opus>` — без папки второго прохода и без паспорта). Известное ограничение: паспорт откатом не возвращается и не сверяется — историю `ustanovki` ведёт установщик (T-19)."""
    d: dict = {}
    for f in sorted(p.rglob('*')):
        rel = f.relative_to(p)
        if f.is_file() and not (bez_vtorogo_prohoda and (rel.parts[0] == DIR or rel.as_posix() == PASPORT_FAJL)):
            d[rel.as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return d


def _komplekt_snyat(ctx, opus, kuda: Path) -> dict:
    """Копия ВСЕГО сырого комплекта в `kuda` (с сохранением времени изменения) + `pechat.json`. → печать."""
    for imya, p, papka in _komplekt_puti(ctx, opus):
        if papka and p.is_dir():
            shutil.copytree(p, kuda / imya, ignore=lambda d, names, p=p, imya=imya: [DIR] if imya == 'opus' and Path(d) == p else [], dirs_exist_ok=True)
        elif not papka and p.is_file():
            (kuda / imya).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, kuda / imya)
    pech = _pechat_komplekta(ctx, opus)
    _write(kuda / 'pechat.json', json.dumps(pech, ensure_ascii=False, indent=1))
    return pech


VERNUT_TMP = '.vernut'                                          # <sled>/.vernut/<out|table.tsv|ruki.json>: заготовка из снимка, лежит ВНУТРИ копии `<opus>` до обмена (оборванное до обмена уходит вместе с копией)
OTKAT_IDET, OTKAT_GOTOV = 'otkat-idet.json', 'otkat-gotov.json'   # метка в `<opus>/vtoroj-prohod`: идёт откат внешних частей комплекта (после обмена `<opus>`); откат закончен — метка переименована


def _papka_vernut(p: Path, snap: Path, bylo: dict, sled: Path, imya: str) -> list:
    """Папка комплекта `p` — ровно как в снимке `snap` (печать `bylo`): лишнее (добавила подтяжка) — переименованием в `sled` (файл — сам, целиком новая папка — одним переносом), изменённое и пропавшее — копией из снимка.
    → пути ушедших в сторону. Для `<opus>` `p` — КОПИЯ, которую держит общий установщик (до обмена её никто не читает)."""
    ushli = []
    est = _pechat_papki(p, imya == 'opus')
    for rel in sorted(set(est) - set(bylo)):
        parts = Path(rel).parts
        top = next(Path(*parts[:i]) for i in range(1, len(parts) + 1) if i == len(parts) or not (snap / Path(*parts[:i])).exists())
        src = p / top
        if not src.exists():                                      # папку уже унесли вместе с первым файлом
            continue
        dst = sled / top
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        ushli.append(f'{imya}/{top.as_posix()}')
    for rel, h in bylo.items():
        if est.get(rel) != h:
            (p / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap / rel, p / rel)
    return ushli


def _komplekt_vernut(ctx, opus, kuda: Path, pech: dict, sled: Path) -> list:
    """Комплект — ровно как в снимке `kuda`, ничего не удаляем (лишнее уходит в `sled`). Совет 271 п.7: откат — НЕ файл за файлом по живому `<opus>`.
    `<opus>`: через общий установщик (`try_polnyj.ustanovit_v_kopii`: замок, подбор остатков, копия, правка копии, один обмен) — оборвали до обмена: `<opus>` как был (подтянутый), после — целиком сырой.
    `out/`, `table.tsv`, `ruki.json` (вне `<opus>`): заготовка из снимка кладётся в копию `<opus>` и ПОСЛЕ обмена встаёт на место отдельным `os.replace` (папку `out/` подтянутый уходит в `sled` целиком); пока это идёт,
    в `<opus>/vtoroj-prohod` лежит `otkat-idet.json` (закончили — `otkat-gotov.json`): между обменом и последней подстановкой комплект из частей двух вариантов, и по метке это видно. → пути ушедших в сторону."""
    import try_polnyj as TP
    opus, kuda = Path(opus), Path(kuda)
    rel_sled = Path(sled).relative_to(opus)
    teper = _pechat_komplekta(ctx, opus)
    vne = [(imya, p, papka) for imya, p, papka in _komplekt_puti(ctx, opus) if imya != 'opus' and teper.get(imya, {}) != pech.get(imya, {})]
    ushli: list = []

    def napolnit(stage, put):
        stage = Path(stage)
        ushli.extend(_papka_vernut(stage, kuda / 'opus', pech.get('opus', {}), stage / rel_sled / 'opus', 'opus'))
        for imya, p, papka in vne:
            if (kuda / imya).exists():
                tmp = stage / rel_sled / VERNUT_TMP / imya
                tmp.parent.mkdir(parents=True, exist_ok=True)
                if papka:
                    shutil.copytree(kuda / imya, tmp, symlinks=True)
                else:
                    shutil.copy2(kuda / imya, tmp)
        if vne:
            _write(stage / DIR / OTKAT_IDET, json.dumps({'chasti': [imya for imya, _p, _k in vne]}, ensure_ascii=False))

    def posle(fakt, put):
        for imya, p, papka in vne:
            tmp, aside = opus / rel_sled / VERNUT_TMP / imya, opus / rel_sled / imya
            if p.exists():
                aside.parent.mkdir(parents=True, exist_ok=True)
                if papka or not tmp.exists():                      # папка подтянутого уходит целиком; файла нет в снимке — тоже уходит в сторону
                    os.replace(p, aside)
                    ushli.append(imya)
                else:                                              # файл есть в снимке: подтянутый сохраняем копией, на месте — атомарная замена
                    shutil.copy2(p, aside)
            if tmp.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                os.replace(tmp, p)
        if vne:
            os.replace(opus / DIR / OTKAT_IDET, opus / DIR / OTKAT_GOTOV)
    TP.ustanovit_v_kopii(opus, napolnit, posle)
    return ushli


def _so_strahovkoj(ctx, col2, res2, mera, podtyazhka_fn, r: dict, itog: dict, opus: Path, snap_opus: Path, wd: Path, sheet, old: dict, listing_text: str) -> None:
    """Подтяжка нового плана со страховкой (ключ `podtyazhka_strahovka`). Порядок «подтяжка → решение» прежний (директор 06.12: судим то, что отдаём покупателю); страховка — когда подтяжка срывает замену.
    1. Весь сырой комплект (`_komplekt_snyat`) + решение по СЫРОМУ (`reshit`, мерка В3 нового) — пока файлы сырые.
    2. Подтяжка → мерка и решение по подтянутому. Четыре сочетания «сырой / подтянутый»:
       прошёл подтянутый (сырой — как угодно) → показываем подтянутый, `res` подтяжки; сырой прошёл, подтянутый нет или подтяжка упала → комплект ВОССТАНОВЛЕН из снимка и показан СЫРОЙ (`itog.podtyazhka` «сорвала замену — откат»);
       не прошёл ни тот, ни тот → отказ, первый план (`_otkat`, как до страховки).
    3. Решение = показанный комплект: после восстановления печать комплекта и sha плана должны совпасть со снимком, иначе — отказ и первый план (в `itog['strahovka']` — что и почему)."""
    kom, sled = wd / SYROJ_DIR, wd / POD_SLED
    pech = _komplekt_snyat(ctx, opus, kom)
    col_s, res_s = copy.deepcopy(col2), copy.deepcopy(res2)
    ok_s, poch_s, pr_s, oc_s, sha_s = _reshit_komplekta(mera, col_s, res_s, sheet, opus, old, r, listing_text)
    sv: dict = {'syroj': {'ok': ok_s, 'pochemu': poch_s}}
    itog['strahovka'] = sv
    sboj_pod = col3 = res3 = None
    try:
        col3, res3 = podtyazhka_fn(ctx, col2, res2, itog)
    except Exception as e:  # noqa: BLE001 — файлы нового плана могли измениться наполовину: решает сырой (восстановим) или отказ
        sboj_pod = sboj(e)
    ok_p = False
    if sboj_pod is None:
        ok_p, poch_p, pr_p, oc_p, sha_p = _reshit_komplekta(mera, col3, res3, sheet, opus, old, r, listing_text)
        sv['podtyanutyj'] = {'ok': ok_p, 'pochemu': poch_p}
    else:
        sv['podtyanutyj'] = {'ok': None, 'pochemu': f'подтяжка упала — {sboj_pod[1]}'}
    pod_ok = {'kod': POD_KOD, 'ok': True, 'tekst': 'новый план — после подтяжки с защитой'}
    if ok_p:                                                    # подтянутый прошёл — показываем его (сырой — как угодно: «T-30 уже сказал не хуже»)
        if _sha_plana(_load(col3['plan']) or {}) != sha_p:
            ok_p = False                                        # план на диске не тот, по которому решили — не показываем (отказ при сомнении)
            sv['podtyanutyj']['pochemu'] = 'план в комплекте не совпал с тем, по которому решили'
        else:
            sv['pokazano'] = 'podtyanutyj'
            itog.update(podtyazhka=pod_ok['tekst'], novyj=oc_p, proverki=[pod_ok] + list(pr_p), pochemu=poch_p, itog='zamenen', res=res3)
            return
    if ok_s:                                                    # сырой прошёл, подтянутый нет — подтяжка сорвала замену: вернуть сырой комплект целиком и решить по нему
        tekst = 'сорвала замену — откат' if sboj_pod is None else 'упала — откат к сырому'
        ushli = _komplekt_vernut(ctx, opus, kom, pech, sled)
        sovpalo = _pechat_komplekta(ctx, opus) == pech and _sha_plana(_load(col_s['plan']) or {}) == sha_s
        sv['v_storonu'] = ushli
        if sovpalo:
            sv['pokazano'] = 'syroj'
            sv['plan_sha'] = sha_s
            itog.update(podtyazhka=tekst, novyj=oc_s, itog='zamenen', res=res_s,
                        proverki=[{'kod': POD_KOD, 'ok': False, 'tekst': f'подтяжка нового плана {tekst}'}] + list(pr_s),
                        pochemu=f'{poch_s} (подтяжка нового плана {tekst}; показан сырой новый)')
            return
        sv['pokazano'] = 'pervyj'
        sv['pochemu'] = 'после отката комплект не совпал со снимком сырого'
        itog.update(podtyazhka='откат к сырому не вышел', proverki=[{'kod': STRAH_KOD, 'ok': False, 'tekst': sv['pochemu']}],
                    pochemu='не заменён: восстановление сырого нового плана не совпало со снимком — откат к первому')
        _otkat(ctx, opus, snap_opus)
        return
    sv['pokazano'] = 'pervyj'                                   # не прошёл ни сырой, ни подтянутый — как без страховки: первый план
    if sboj_pod is not None:
        itog.update(podtyazhka='подтяжка упала', proverki=[{'kod': sboj_pod[0], 'ok': False, 'tekst': sboj_pod[1]}], pochemu=f'не заменён: подтяжка нового плана упала — {sboj_pod[1]}')
    else:
        itog.update(podtyazhka=pod_ok['tekst'], novyj=oc_p, proverki=[pod_ok] + list(pr_p), pochemu=poch_p)
    _otkat(ctx, opus, snap_opus)


def _vtoroj(ctx, col, res, a, klassy, r, itog, opus, snap_opus, peresobrat, zapusk_fn, polnyj_fn, install_fn, sobrat_fn, listing_text, pre, mera, podtyazhka_fn=None) -> None:
    st = getattr(ctx, 'stage', None)
    if callable(st):
        st('redraw')                                           # экран «Не получилось. Рисую 3D повторно»
    itog['byl'] = True
    itog['itog'] = 'ostavlen'
    base = getattr(ctx, 'runs_base', None)
    sheet = _list_pokupatelya(ctx)
    plan_old = _load(col['plan'])
    if not isinstance(plan_old, dict):
        itog['pochemu'] = 'нынешний план не читается'
        return
    fit_old = _load(col['fit']) if col.get('fit') else None
    wh = _razmer(sheet)
    box, vid, why = oblast(plan_old, fit_old, wh, a['status'], r)
    itog['oblast'] = vid
    wd = opus / DIR
    wd.mkdir(parents=True, exist_ok=True)
    dan = dannye_obyavleniya(getattr(ctx, 'obyavlenie', ''), getattr(ctx, 'sajt_text', ''), listing_text)
    per = sobrat_fn(wd, sheet, box, r, obyav=dan)
    ob = (per or {}).get('obyavlenie') or {}
    itog['obyavlenie'] = {'stroka': bool(ob.get('stroka')), 'pochemu': str(ob.get('pochemu') or '')[:200]}
    msg = _load_msg(wd / 'msg.json')
    ist, prog = istochnik(ctx), progon_id(ctx)
    if base:
        zapisat_vyzov(base, ctx.job_id, ist, prog)
    z = zapusk_fn(msg, r)
    if base and str(z.get('oshibka') or '').startswith('ворота лимита'):
        zapisat_vorota(base, ctx.job_id, z['oshibka'], ist, prog)
    itog['tokeny'] = z.get('tokeny')
    if not z.get('tekst'):
        itog['pochemu'] = 'Claude не ответил: ' + str(z.get('oshibka') or f'rc={z.get("rc")}')
        return
    _write(wd / 'otvet.txt', z['tekst'])
    try:
        raw = json_iz(z['tekst'])
        plan_new, fit_new, razn = perevesti(raw, per)
        err = skhema(plan_new)
        itog['graf'] = proverki_grafa(plan_new)
    except Exception as e:  # noqa: BLE001 — ответ не разобрался = остаётся первый план
        itog['pochemu'] = f'ответ не разобран: {type(e).__name__}: {str(e)[:120]}'
        return
    if err:
        itog['pochemu'] = 'новый план не по схеме: ' + '; '.join(err[:3])
        return
    _write(wd / 'plan.json', json.dumps(plan_new, ensure_ascii=False, indent=1))
    _write(wd / 'fit.json', json.dumps(fit_new, ensure_ascii=False, indent=1))
    if polnyj_fn is None:
        import try_polnyj as TP
        polnyj_fn, install_fn = TP.schitat, install_fn or TP.install
    elif install_fn is None:
        import try_polnyj as TP
        install_fn = TP.install
    if pre is None:
        itog['pochemu'] = 'нет списка файлов до первой сборки — повторную сборку не запускаем'
        return
    _kopiya(opus, snap_opus)                                   # первый вариант целиком — до любых правок opus/
    _snimki(ctx)                                               # и то, что лежит вне opus: out/, ярлык листа, ruki.json
    e = polnyj_fn(ctx, plan_path=wd / 'plan.json', out=DIR + '/polnyj')                         # чистка, наложение, сторож — как у первого
    if e:
        itog['pochemu'] = 'счёт нового плана: ' + str(e)[:150]
        return
    pc = wd / 'polnyj' / 'plan-clean.json'
    e = polnyj_fn(ctx, plan_path=pc, out=DIR + '/po-mestu', mesto=(pc, sheet, wd / 'fit.json'))  # те же проверки по ДАННОЙ привязке, место не ищем
    if e:
        itog['pochemu'] = 'проверка нового плана по привязке вырезки: ' + str(e)[:150]
        return
    import try_polnyj as TP
    install_fn(opus, Path(ctx.run), src=DIR + '/po-mestu', **TP.pasport_kw(ctx))      # T-18-pasport: без start установка убирает паспорт у нового итога — план выпал бы из зачёта
    _kopiya(wd / 'polnyj', opus / 'polnyj')                    # шаги build_result, читающие `<opus>/polnyj`, видят новый план
    itog['v_storonu'] = _v_storonu(opus, set(pre), wd / 'pervyj-sled')   # резервы и следы первой сборки — в сторону: повторная сборка начинает с чистого
    col2, res2 = peresobrat()
    old = {'plan': plan_old, 'ocenka': a, 'celostnost': (res.get('etazhi') or {}).get('celostnost') or [], 'fit': fit_old, 'klassy': klassy, 'kind': KIND}   # нынешний — ГОТОВЫЙ (то, что видит покупатель)
    if r.get('podtyazhka_strahovka') is True and r.get('podtyazhka_novogo') is True and podtyazhka_fn is not None:
        _so_strahovkoj(ctx, col2, res2, mera, podtyazhka_fn, r, itog, opus, snap_opus, wd, sheet, old, listing_text)   # T-20261206-22 Б: решаем по сырому и по подтянутому, показываем то, по чему решили
        return
    pod = {'kod': POD_KOD, 'ok': False, 'tekst': 'нет подтяжки нового плана'}
    stop = None
    if r.get('podtyazhka_novogo') is True and podtyazhka_fn is not None:
        try:                                                   # подтяжка нового ДО мерки и решения: сравниваем одинаковое с одинаковым (нынешний готовый ↔ новый после подтяжки)
            col2, res2 = podtyazhka_fn(ctx, col2, res2, itog)
            pod = {'kod': POD_KOD, 'ok': True, 'tekst': 'новый план — после подтяжки с защитой'}
        except Exception as e:  # noqa: BLE001 — файлы нового плана могли измениться наполовину: не заменять, откат
            kod, tekst = sboj(e)
            stop = (f'не заменён: подтяжка нового плана упала — {tekst}', [{'kod': kod, 'ok': False, 'tekst': tekst}])
    itog['podtyazhka'] = pod['tekst'] if stop is None else 'подтяжка упала'
    if stop is not None:
        ok, (pochemu, pr) = False, stop
    else:
        ok, pochemu, pr, oc, _sha = _reshit_komplekta(mera, col2, res2, sheet, opus, old, r, listing_text)     # новый план — той же мерой В3 (его наложение и walls.csv уже в <opus> после install / подтяжки)
        if oc is not None:
            itog['novyj'] = oc
    pr = pr if stop is not None else [pod] + list(pr)          # пометка про подтяжку — первой строкой проверок (нет подтяжки — видно в результате)
    itog['proverki'], itog['pochemu'] = pr, pochemu
    if ok:
        itog['itog'] = 'zamenen'
        itog['res'] = res2
    else:
        _otkat(ctx, opus, snap_opus)


def _razmer(sheet) -> tuple[int, int]:
    import cv2
    im = cv2.imread(str(sheet), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError(f'лист не открылся: {sheet}')
    return im.shape[1], im.shape[0]


def _load_msg(p: Path) -> dict:
    return json.loads(Path(p).read_text(encoding='utf-8'))


# ── команда статистики ───────────────────────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    """`python3 tools/floorplan/try_vtoroj_prohod.py statistika [--sutki 1] [--base ~/remlab-logs/trial]` — сколько вторых проходов ушло за N суток, по источникам; ворота лимита подписки — отдельной строкой."""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("statistika", help="вторых проходов за сутки (покупатели, зачёт, пробы) и остановки воротами лимита подписки")
    s.add_argument("--sutki", type=float, default=1.0, help="окно в сутках (по умолчанию 1)")
    s.add_argument("--base", default="~/remlab-logs/trial", help="папка счётчиков (runs-dir воркера)")
    a = ap.parse_args(argv)
    print("\n".join(stroki_statistiki(statistika(Path(os.path.expanduser(a.base)), dney=a.sutki))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
