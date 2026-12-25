"""Промпты /try как ДАННЫЕ (T-20261208-12, владелец TG 4538): `prompty/opus/<версия>.md`, `prompty/gemini/<версия>.md`, какая активна — `prompty/AKTIVNYE.json`
(версия + sha256 файла). Тексты — слова владельца: менять только с его согласия (TG 4408), заменой — `tools/ops/prompt_swap.py`; готовую версию не переписывают.
Читатель Gemini берёт активный текст отсюда; Opus — сборщик снимка (`tools/ops/make_snapshot_sha.py`) кладёт активный файл в `planwalk-src/repo/docs/PROMPT.md`."""
import hashlib
import json
import re
import importlib.util
from pathlib import Path


def _katalog_ishodnyj() -> Path:
    """Каталог промптов: закрытая папка (Z118, `private_dir`), если там есть, иначе репо. Нет модуля рядом (старая копия) — как раньше."""
    here = Path(__file__).resolve().parent
    pd = here / 'private_dir.py'
    if not pd.is_file():
        return here / 'prompty'
    spec = importlib.util.spec_from_file_location('remlab_private_dir', pd)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.put('tools/floorplan/prompty')


KATALOG_ISHODNYJ = _katalog_ishodnyj()   # не меняется: prompt_swap подставляет в KATALOG промпты КАНДИДАТА, а правки-режимы читателей берут отсюда
KATALOG = KATALOG_ISHODNYJ
AKTIVNYE = 'AKTIVNYE.json'
KTO = ('opus', 'gemini')
IMYA_VERSII = re.compile(r'v\d+(?:-\d+)*')
# без чего код сайта не сможет разобрать ответ или подставить размер листа: нет в тексте — замена останавливается
OBYAZATELNO = {'opus': ('{W}', '{H}', 'image_px', 'px_from', 'px_to', 'sheet_view', '"walls"', '"rooms"'),
               'gemini': ('"plan"', '"rooms"')}


class PromptyNeNajdeny(FileNotFoundError):
    """Z118: промптов /try нет ни в закрытой папке, ни в репо. Это понятная остановка задания, а не пустой промпт (подкласс FileNotFoundError — прежние `except` работают)."""


def ne_najden(chto: str, katalog=None) -> PromptyNeNajdeny:
    """Ошибка с объяснением, куда смотрели и что сделать (воркер печатает её причиной остановки задания)."""
    kat = _katalog(katalog)
    return PromptyNeNajdeny(
        'нет промптов /try (%s): искали в %s. Они лежат в закрытой папке проекта, не в публичном репо: задайте REMLAB_PRIVATE_DIR=<папка remlab-private> '
        'или положите её как <репо>/private/ (описание — tools/floorplan/PRIVATE-PROMPTY.md). Пустой промпт не подставляем — задание остановлено.' % (chto, kat))


def _katalog(katalog=None) -> Path:
    return Path(katalog) if katalog else KATALOG


def aktivnye(katalog=None) -> dict:
    """→ {'opus': {'versiya', 'sha256'}, 'gemini': {…}}."""
    fajl = _katalog(katalog) / AKTIVNYE
    if not katalog and not fajl.is_file():                   # свой каталог (кандидат prompt_swap, тесты) читается как есть; основной — с объяснением
        raise ne_najden(AKTIVNYE)
    d = json.loads(fajl.read_text(encoding='utf-8'))
    for kto in KTO:
        a = d.get(kto)
        if not isinstance(a, dict) or not IMYA_VERSII.fullmatch(str(a.get('versiya'))) or not re.fullmatch(r'[0-9a-f]{64}', str(a.get('sha256'))):
            raise ValueError('%s: у «%s» нет versiya вида v4 / v3-2 и sha256' % (AKTIVNYE, kto))
    return d


def put(kto: str, versiya: str, katalog=None) -> Path:
    return _katalog(katalog) / kto / ('%s.md' % versiya)


def versii(kto: str, katalog=None) -> list:
    if not katalog and not (_katalog() / kto).is_dir():      # нет каталога — не «версий нет», а «промптов нет»
        raise ne_najden('каталог %s' % kto)
    return sorted(p.stem for p in (_katalog(katalog) / kto).glob('*.md') if IMYA_VERSII.fullmatch(p.stem))


def bajty(kto: str, versiya: str | None = None, katalog=None) -> bytes:
    """Байты версии (по умолчанию активной). Активная сверяется с sha256 из AKTIVNYE.json: файл поправили на месте — задание не собирается."""
    a = aktivnye(katalog)[kto]
    v = versiya or a['versiya']
    fajl = put(kto, v, katalog)
    if not katalog and not fajl.is_file():
        raise ne_najden('%s/%s.md' % (kto, v))
    b = fajl.read_bytes()
    if not b.strip():
        raise ValueError('промпт %s %s пуст' % (kto, v))
    if v == a['versiya'] and hashlib.sha256(b).hexdigest() != a['sha256']:
        raise ValueError('промпт %s %s: sha256 файла не тот, что в %s — текст изменён мимо prompt_swap' % (kto, v, AKTIVNYE))
    return b


def chego_net(kto: str, b: bytes) -> list:
    """Обязательные для кода куски, которых в тексте нет."""
    t = b.decode('utf-8')
    return [s for s in OBYAZATELNO[kto] if s not in t]
