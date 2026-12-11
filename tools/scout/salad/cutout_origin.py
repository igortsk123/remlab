#!/usr/bin/env python3
"""ПРОИСХОЖДЕНИЕ ВХОДА ФОРМЫ — метка версии единой цепочки вырезки и запись «откуда этот вход» (T-20261127-175/9, Fable 29 шаги 1–2).

ЗАЧЕМ. Форму TRELLIS.2 строят по вырезке. В банке жили три способа вырезки; вход мог быть сделан любым, а по самому файлу не отличить. Теперь вход делает один
модуль (`cutout_one.py`), а эта запись — его паспорт: кто сделал (способ + версия цепочки + набор шагов), из какой маски (источник + версия весов), каким кодом,
из какого фото (sha256), когда. Запись лежит в ДВУХ местах: поле `origin` в `inputs.json` и текстовая метка `remlab.origin` внутри самого PNG (файл, унесённый
отдельно от inputs.json, остаётся опознаваемым). Проверка «метка актуальна» — `check()` / `check_png()`: на старте круга (задача 175/10) и в `trellis_trial.py`.

МЕТКА ВЕРСИИ `CHAIN_VERSION` — НЕ `preprocess.ASSESSOR_VERSION`: та входит в ключ кэша оценок (`photo_assessment`, ~16,6 тыс. фото) и менять её = пересчитать весь пул.
`CHAIN_VERSION` ключа кэша не меняет: поднимать при любой правке шагов цепочки, влияющей на байты вырезки (тогда старые входы формы станут «неактуальными»
и откажутся на старте круга, а ночная оценка пула останется как есть — её версия своя).

Модуль лёгкий (stdlib; PIL — только внутри функций с PNG): его читают проверки, у которых нет torch/scipy.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import subprocess

CHAIN_VERSION = 'c2'                   # версия единой цепочки `cutout_one.cut_shape` (см. выше; НЕ ASSESSOR_VERSION). c2 (27.11, решение Fable по 9.3): «хвосты у пола» убраны, у пар стульев берётся левый
ORIGIN_FORMAT = 1                      # версия формата записи
METHOD = 'cutout_one'                  # способ вырезки (единственный разрешённый для входа формы)
MASK_SOURCE = 'birefnet-full-cpu-fp32'  # источник сырой маски входа формы: ПОЛНАЯ BiRefNet на ЦП, float32 (fal-Light — только ночная оценка)
MASK_SOURCE_GPU = 'birefnet-full-gpu-fp32'  # маска той же сети на видеокарте Salad в float32, TF32 выключен (T-20261208-42, совет 290): свой источник, с ядерным не смешивается
MASK_SOURCE_DIVAN = 'divan-mcp-alpha'  # «готовая альфа магазина» divan.ru (plans/divan-mcp-01.md, `divan_alpha.py`): PNG с прозрачным фоном вместо BiRefNet; допуск — ТОЛЬКО записью в `rules/cutout-mask-sources.json` после листа кадров директору
MASK_SOURCES = ('birefnet-full-cpu-fp32', MASK_SOURCE_GPU, MASK_SOURCE_DIVAN)
SOURCES_RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'cutout-mask-sources.json')
BIREFNET_REPO = 'ZhengPeng7/BiRefNet'
# Ревизия закреплена полным хешем (T-46/3): без неё transformers тянет свежий код автора и исполняет его без проверки. Смена — только с пробой.
BIREFNET_REVISION = 'e2bf8e4460fc8fa32bba5ea4d94b3233d367b0e4'
STEPS_ALL = ('main_object',)           # необязательные шаги старой цепочки в едином модуле: только «главный предмет» (роль «стул»); «хвосты у пола» убраны — резали настоящие ножки
STEPS_OPTIONAL = ('fill_glass', 'keep_lowest')   # шаги по РОЛИ (T-20261210-forma75): включает правило rules/cutout-role-steps.json (enabled + roles); `cutout_one.make_input` по умолчанию берёт STEPS_ALL + шаги роли, `check(…, role=)` требует их в метке: зеркало — залить стекло (вырезка съедает прозрачное, форма → шар/клин); стенка — оставить только нижнюю тумбу (ТВ на стене отдельным куском). Набор по роли включает правило (шаг keep_lowest сейчас выключен) или явный steps вызывающего — метка пишет только применённое; байты остальных товаров не меняют, CHAIN_VERSION прежний
ROLE_STEPS_RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'cutout-role-steps.json')
_RS = None
PNG_KEY = 'remlab.origin'              # ключ текстовой метки внутри PNG
PICKS = ('none', 'larger_of_two', 'left_of_two')   # шаг «главный предмет»: не резал / взят больший из пары / взят один из двух РАВНЫХ — левый
FIELDS = ('format', 'method', 'chain_version', 'steps', 'pick', 'mask', 'code', 'photo_sha256', 'pixels_sha256', 'created')


def step_roles(step: str) -> tuple:
    """Роли, для которых шаг включён правилом (rules/cutout-role-steps.json: enabled + roles); выключен или правила нет — пусто."""
    global _RS
    if _RS is None:
        try:
            _RS = json.load(open(ROLE_STEPS_RULES, encoding='utf-8'))
        except (OSError, ValueError):
            _RS = {}
    r = _RS.get(step) or {}
    return tuple(r.get('roles') or ()) if r.get('enabled') else ()


def required_steps(role: str | None) -> tuple:
    """Шаги по роли (STEPS_OPTIONAL), которые правило включает для этой роли: именно их метка входа этой роли обязана содержать."""
    r = ((role or '').split() or [''])[0]
    return tuple(s for s in STEPS_OPTIONAL if r and r in step_roles(s))


def code_version(root: str | None = None) -> str:
    """Короткий хеш коммита кода (`git rev-parse --short HEAD` в каталоге модуля); нет git — 'unknown' (проверка такой код не принимает)."""
    root = root or os.path.dirname(os.path.abspath(__file__))
    try:
        r = subprocess.run(['git', '-C', root, 'rev-parse', '--short=9', 'HEAD'], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        v = r.stdout.strip()
        return v if r.returncode == 0 and re.fullmatch(r'[0-9a-f]{7,40}', v) else 'unknown'
    except (OSError, subprocess.SubprocessError):
        return 'unknown'


def pixels_sha256(img) -> str:
    """Хеш СОДЕРЖИМОГО вырезки: sha256 от «ШxВ:RGBA» и байтов пикселей (не файла). От даты, текстовых меток и кодировщика PNG не зависит — по нему программа
    сравнения («вход равнозначен», задача 175/10) узнаёт ту же вырезку в любом файле. Хеш ФАЙЛА — `input_png_sha256` в inputs.json (включает метку с датой)."""
    im = img.convert('RGBA')
    return hashlib.sha256(f'{im.width}x{im.height}:RGBA:'.encode() + im.tobytes()).hexdigest()


def weights_fingerprint(files: dict) -> str:
    """Один отпечаток весов и кода модели по `{имя файла: sha256}` (порядок имён не важен): по нему допущенный источник узнаёт «те самые» веса."""
    return hashlib.sha256('\n'.join(f'{k}:{v}' for k, v in sorted(files.items())).encode()).hexdigest()


def allowed_sources(path: str | None = None) -> list[dict]:
    """Допущенные источники маски — из `rules/cutout-mask-sources.json` (`allowed`: source, repo, revision, у видеокарты ещё `weights`). Нет файла / битый / пустой —
    только ядерный (закреплённый в коде): ничего нового молча не допускаем. Новый источник добавляется в файл только после пробы."""
    base = [{'source': MASK_SOURCE, 'repo': BIREFNET_REPO, 'revision': BIREFNET_REVISION}]
    try:
        d = json.load(open(path or SOURCES_RULES, encoding='utf-8'))
        got = [x for x in d.get('allowed', []) if isinstance(x, dict) and x.get('source') in MASK_SOURCES and x.get('repo') and x.get('revision')]
    except Exception:  # noqa: BLE001
        got = []
    return got or base


def build(raw: bytes, steps=(), now: datetime.datetime | None = None, code: str | None = None, *, shape=None, pixels: str | None = None, pick: str = 'none', mask_cache: str | None = None,
          mask_source: str | None = None, mask_weights: str | None = None, mask_repo: str | None = None, mask_revision: str | None = None) -> dict:
    """Запись происхождения входа, сделанного из фото `raw` (исходные байты) единой цепочкой с набором шагов `steps`; `shape` — готовая вырезка полного холста (RGBA) или (для тестов) готовый `pixels` — хеш содержимого."""
    if shape is None and pixels is None:
        raise ValueError('нужна готовая вырезка (shape) — хеш её содержимого входит в запись')
    st = sorted(set(steps))
    bad = [s for s in st if s not in STEPS_ALL + STEPS_OPTIONAL]
    if bad:
        raise ValueError(f'неизвестные шаги цепочки {bad}: допустимо {STEPS_ALL + STEPS_OPTIONAL}')
    if pick not in PICKS:
        raise ValueError(f'pick={pick!r}: допустимо {PICKS}')
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if mask_source not in (None, *MASK_SOURCES):
        raise ValueError(f'mask_source={mask_source!r}: допустимо {MASK_SOURCES}')
    mask = {'source': mask_source or MASK_SOURCE, 'repo': BIREFNET_REPO, 'revision': BIREFNET_REVISION}
    if mask['source'] == MASK_SOURCE_DIVAN:     # не сеть: «репозиторий» и «ревизия» — правило снятия тени (версия + порог), без них метку не пишем
        if not (mask_repo and mask_revision):
            raise ValueError('маска divan-mcp-alpha без mask_repo/mask_revision (версия правила и порог) — метку не пишем')
        mask['repo'], mask['revision'] = mask_repo, mask_revision
    if mask['source'] == MASK_SOURCE_GPU:
        if not mask_weights:
            raise ValueError('маска с видеокарты без отпечатка весов (mask_weights) — метку не пишем')
        mask['weights'] = mask_weights
    if mask_cache:
        mask['cache'] = mask_cache          # дисковый кэш сырой маски включён (T-175/mask-cache): правило в метке; выключен — поля нет, метка прежняя
    return {'format': ORIGIN_FORMAT, 'method': METHOD, 'chain_version': CHAIN_VERSION, 'steps': st, 'pick': pick,
            'mask': mask,
            'code': code if code is not None else code_version(),
            'photo_sha256': hashlib.sha256(raw).hexdigest(),
            'pixels_sha256': pixels if pixels is not None else pixels_sha256(shape),
            'created': now.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}


def check(origin, allowed: list[dict] | None = None, role: str | None = None) -> list[str]:
    """Ошибки записи происхождения (пусто = вход сделан актуальной цепочкой). Каждая — фраза для человека, без исключений. С `role` — ещё и шаги цепочки,
    которые правило включает этой роли (зеркало, стенка), обязаны быть в метке: вход, вырезанный до правила, устарел (CHAIN_VERSION для остальных ролей не меняется)."""
    if not isinstance(origin, dict):
        return ['нет метки происхождения (поле origin): вход сделан не единым модулем вырезки — сделай его заново `salad/trellis/make_inputs.py`']
    errs = []
    miss = [k for k in FIELDS if k not in origin]
    if miss:
        errs.append(f'в метке нет полей {miss}')
    if origin.get('format') != ORIGIN_FORMAT:
        errs.append(f'формат метки {origin.get("format")!r} ≠ {ORIGIN_FORMAT}')
    if origin.get('method') != METHOD:
        errs.append(f'способ вырезки {origin.get("method")!r} ≠ {METHOD!r}')
    if origin.get('chain_version') != CHAIN_VERSION:
        errs.append(f'версия цепочки {origin.get("chain_version")!r} ≠ актуальной {CHAIN_VERSION!r} — вход устарел, пересчитать')
    st = origin.get('steps')
    if not isinstance(st, list) or any(s not in STEPS_ALL + STEPS_OPTIONAL for s in st):
        errs.append(f'steps={st!r}: допустимо подмножество {STEPS_ALL + STEPS_OPTIONAL}')
    miss_steps = [s for s in required_steps(role) if isinstance(st, list) and s not in st]
    if miss_steps:
        errs.append(f'роль {role!r}: правило включает шаги {miss_steps}, а в метке входа их нет (steps={st!r}) — вход сделан до правила, пересчитать')
    if origin.get('pick') not in PICKS:
        errs.append(f'pick={origin.get("pick")!r}: допустимо {PICKS}')
    m = origin.get('mask')
    ok_src = allowed if allowed is not None else allowed_sources()
    if not isinstance(m, dict) or not any((m.get('source'), m.get('repo'), m.get('revision')) == (x['source'], x['repo'], x['revision'])
                                          and (not x.get('weights') or m.get('weights') == x['weights']) for x in ok_src):
        errs.append(f'источник маски {m!r} не в списке допущенных (rules/cutout-mask-sources.json): '
                    + ', '.join(f'{x["source"]}@{x["revision"][:8]}' + ('+веса' if x.get('weights') else '') for x in ok_src))
    code = origin.get('code')
    if not isinstance(code, str) or not re.fullmatch(r'[0-9a-f]{7,40}', code):
        errs.append(f'версия кода {code!r}: нужен хеш коммита (git недоступен при сборке входа?)')
    ph = origin.get('photo_sha256')
    if not isinstance(ph, str) or not re.fullmatch(r'[0-9a-f]{64}', ph):
        errs.append('photo_sha256: нужен sha256 исходных байтов фото (64 hex)')
    px = origin.get('pixels_sha256')
    if not isinstance(px, str) or not re.fullmatch(r'[0-9a-f]{64}', px):
        errs.append('pixels_sha256: нужен sha256 содержимого вырезки (64 hex)')
    cr = origin.get('created')
    try:
        datetime.datetime.strptime(cr, '%Y-%m-%dT%H:%M:%SZ')
    except (TypeError, ValueError):
        errs.append(f'created={cr!r}: нужна дата ГГГГ-ММ-ДДTЧЧ:ММ:ССZ')
    return errs


def png_text(origin: dict) -> str:
    """Канонический текст метки для PNG (ключи по алфавиту, без пробелов): одна и та же запись → один и тот же текст."""
    return json.dumps(origin, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def png_bytes(img, origin: dict) -> bytes:
    """PNG картинки с текстовой меткой `remlab.origin`. Пиксели те же, что без метки (метка — отдельный блок файла)."""
    import io
    from PIL import PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text(PNG_KEY, png_text(origin))
    buf = io.BytesIO()
    img.save(buf, 'PNG', pnginfo=info)
    return buf.getvalue()


def read_png(path: str) -> dict | None:
    """Метка из PNG (разбор блоков tEXt/iTXt без PIL: проверка работает и там, где Pillow нет); нет метки / файл не PNG / битая — None."""
    import struct
    import zlib
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError:
        return None
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    key = PNG_KEY.encode()
    i, text = 8, None
    try:
        while i + 8 <= len(data):
            n, typ = struct.unpack('>I4s', data[i:i + 8])
            body = data[i + 8:i + 8 + n]
            i += 12 + n
            if typ == b'tEXt':
                k, _, v = body.partition(b'\0')
                if k == key:
                    text = v.decode('latin-1')
            elif typ == b'iTXt':
                k, rest = body.split(b'\0', 1)
                if k == key:
                    flag, rest = rest[0], rest[2:]               # флаг сжатия, метод
                    _, rest = rest.split(b'\0', 1)               # язык
                    _, rest = rest.split(b'\0', 1)               # перевод ключа
                    text = (zlib.decompress(rest) if flag else rest).decode('utf-8')
            elif typ == b'IEND':
                break
        v = json.loads(text) if text else None
    except (ValueError, struct.error, zlib.error, IndexError):
        return None
    return v if isinstance(v, dict) else None


def placeholder_png(origin: dict) -> bytes:
    """ДЛЯ ТЕСТОВ: минимальный PNG 1×1 с меткой `remlab.origin` — без Pillow (тесты проб, где настоящая вырезка не нужна, а файл рядом с inputs.json должен быть)."""
    import struct
    import zlib

    def chunk(t, b):
        return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
            + chunk(b'tEXt', PNG_KEY.encode() + b'\0' + png_text(origin).encode('latin-1', 'replace'))
            + chunk(b'IDAT', zlib.compress(b'\0\0\0\0\0')) + chunk(b'IEND', b''))


def check_png(path: str, entry: dict | None = None, role: str | None = None) -> list[str]:
    """Проверка файла входа: метка внутри PNG есть и актуальна; если дана запись товара `entry` из inputs.json — метка совпадает с её `origin`, а sha256 файла —
    с её `input_png_sha256`."""
    entry = entry or {}
    want = entry.get('origin')
    got = read_png(path)
    errs = [f'в PNG {os.path.basename(path)}: ' + e for e in check(got, role=role or entry.get('role'))]
    if got is not None and isinstance(want, dict) and got != want:
        errs.append(f'метка внутри PNG {os.path.basename(path)} расходится с origin в inputs.json')
    sha = entry.get('input_png_sha256')
    if sha and os.path.exists(path):
        h = hashlib.sha256(open(path, 'rb').read()).hexdigest()
        if h != sha:
            errs.append(f'sha256 файла {os.path.basename(path)} ({h[:12]}…) ≠ input_png_sha256 ({str(sha)[:12]}…): файл подменён после записи')
    return errs


def inputs_errors(inputs: dict, skus, inputs_dir: str | None = None) -> list[str]:
    """Для проверки перед платным запуском: у каждого товара из `skus` запись `origin` актуальна; если рядом лежит `<товар>.rgba.png` — и метка внутри него."""
    errs = []
    for sku in skus:
        e = (inputs or {}).get(sku)
        if not isinstance(e, dict):
            errs.append(f'{sku}: нет записи в inputs.json')
            continue
        errs += [f'{sku}: {x}' for x in check(e.get('origin'), role=e.get('role'))]
        if inputs_dir:
            p = os.path.join(inputs_dir, sku.replace(':', '_') + '.rgba.png')
            if os.path.exists(p):
                errs += [f'{sku}: {x}' for x in check_png(p, e)]
            else:      # проверка не смогла сработать — говорим об этом, а не молчим «чисто»
                errs.append(f'{sku}: файла вырезки {os.path.basename(p)} нет в {inputs_dir} — метку внутри PNG проверить нечем')
    return errs


def write_test_inputs(inputs_dir: str, skus) -> dict:
    """ТОЛЬКО для тестов: пишет `inputs.json` с актуальной меткой и минимальный `<товар>.rgba.png` с той же меткой и честным sha256 — вход, который проверка пропускает."""
    png = placeholder_png(example())
    sha = hashlib.sha256(png).hexdigest()
    inp = {}
    for sku in skus:
        open(os.path.join(inputs_dir, sku.replace(':', '_') + '.rgba.png'), 'wb').write(png)
        inp[sku] = {'input_png_sha256': sha, 'origin': example(), 'role': 'диван'}      # роль нужна сторожу «ковёр — не 3D» (роли нет → не отправляем)
    with open(os.path.join(inputs_dir, 'inputs.json'), 'w', encoding='utf-8') as f:
        json.dump(inp, f)
    return inp


def example(now: datetime.datetime | None = None) -> dict:
    """Пример АКТУАЛЬНОЙ записи (для тестов, где нужен «годный» inputs.json без настоящего фото)."""
    return build(b'example', (), now=now or datetime.datetime(2026, 11, 27, tzinfo=datetime.timezone.utc), code='0000000', pixels=hashlib.sha256(b'example-pixels').hexdigest())


if __name__ == '__main__':
    import sys
    if '--selftest' in sys.argv:
        o = example()
        assert check(o) == [], check(o)
        assert check(dict(o, chain_version='a0')) and check(None) and check(dict(o, code='unknown'))
        assert check(dict(o, mask=dict(o['mask'], revision='0' * 40)))
        print('cutout_origin: OK')
    else:
        print(f'CHAIN_VERSION={CHAIN_VERSION} METHOD={METHOD} MASK={MASK_SOURCE} {BIREFNET_REPO}@{BIREFNET_REVISION}')
