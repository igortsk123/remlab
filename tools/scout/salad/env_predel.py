"""Код воркера в окружении — частями, и сторож размера переменных тела группы Salad / заказа Clore (Z99 к6, ❓9 директора 21.12).

Зачем: Linux не запускает НИ ОДНОЙ программы, если строка окружения «ИМЯ=значение» длиннее MAX_ARG_STRLEN (128 КиБ = 131 072 байт):
execve отвечает E2BIG, Salad видит `Exited:255` по кругу, логов нет. 21.12 код воркера trellis одной переменной `TRIAL_WORKER_Z` дорос до 135 576 байт —
три группы к6 v2 впустую. Теперь код едет частями `<ИМЯ>0`, `<ИМЯ>1`, … (каждая ≤ CHAST знаков base64), число частей — `<ИМЯ>N`;
склейку на машине делает однострочник `raspakovat_py`, здесь — `skleit`. Сторож `otkaz_env` / `otkaz_tela` не пускает тело с переменной ≥ PREDEL байт
(вызывается в `kit_driver.api_retry` перед созданием группы — и Salad, и Clore; в `migrate_groups.api`; в `clore_driver.paket` до заказа).
Только стандартная библиотека: модуль читают и драйверы, и тесты, и проба старта на сборщике.
"""
from __future__ import annotations

import base64
import re
import zlib

PREDEL = 120_000          # строка «ИМЯ=значение» любой переменной тела — строго меньше (запас до 131 072)
CHAST = 100_000           # длина одной части сжатого кода (знаков base64 = байт)
_KOD = re.compile(r'.*_Z(\d+|N)?')     # имена переменных с кодом: `…_Z`, `…_Z0`, `…_Z1`, …, `…_ZN`


def szhat(src: bytes) -> str:
    """Исходник → zlib (уровень 9) + base64, как едет на машину."""
    return base64.b64encode(zlib.compress(src, 9)).decode()


def razrezat(imya: str, z: str, chast: int = CHAST) -> dict:
    """Сжатый код одной строкой → {`<ИМЯ>0`: часть, …, `<ИМЯ>N`: число частей}; каждая часть ≤ `chast` знаков, порядок — по номеру."""
    chasti = [z[i:i + chast] for i in range(0, len(z), chast)] or ['']
    env = {f'{imya}{i}': c for i, c in enumerate(chasti)}
    env[f'{imya}N'] = str(len(chasti))
    return env


def kod_env(imya: str, src: bytes, chast: int = CHAST) -> dict:
    """Исходник → переменные окружения с кодом частями (см. `razrezat`)."""
    return razrezat(imya, szhat(src), chast)


def skleika_py(imya: str) -> str:
    """Выражение Python (нужен импортированный `os`) → вся строка base64 из частей по порядку номеров."""
    return f"''.join(os.environ['{imya}%d'%i] for i in range(int(os.environ['{imya}N'])))"


def raspakovat_py(imya: str) -> str:
    """Выражение Python (нужны `base64`, `os`, `zlib`) → исходник байтами. Одно место на все команды старта."""
    return f'zlib.decompress(base64.b64decode({skleika_py(imya)}))'


def zapusk_py(imya: str) -> str:
    """Однострочник для `python -u -c`: склеить части, распаковать и исполнить код воркера."""
    return f'import base64,os,zlib;exec({raspakovat_py(imya)}.decode())'


def est(env: dict, imya: str) -> bool:
    return f'{imya}N' in env


def klyuchi(env: dict, imya: str) -> list:
    """Имена переменных кода `imya` в env (части и число частей)."""
    return [k for k in env if k == f'{imya}N' or (k.startswith(imya) and k[len(imya):].isdigit())]


def skleit(env: dict, imya: str) -> bytes:
    """Части из env → исходник байтами (та же склейка, что `raspakovat_py` на машине)."""
    return zlib.decompress(base64.b64decode(''.join(str(env[f'{imya}{i}']) for i in range(int(env[f'{imya}N'])))))


def eto_kod(k: str) -> bool:
    """Переменная с кодом воркера (в печать — только длина)."""
    return bool(_KOD.fullmatch(k))


def razmery(env: dict) -> list:
    """[(имя, байт строки «ИМЯ=значение»)] — от большей к меньшей."""
    return sorted(((k, len(f'{k}={"" if v is None else v}'.encode())) for k, v in env.items()), key=lambda r: -r[1])


def otkaz_env(env: dict | None, predel: int = PREDEL) -> str:
    """Причина отказа (пусто — можно): переменные, чья строка «ИМЯ=значение» ≥ `predel` байт."""
    za = [(k, n) for k, n in razmery(env or {}) if n >= predel]
    if not za:
        return ''
    spisok = ', '.join(f'{k} {n} байт' for k, n in za)
    return (f'переменная окружения не меньше {predel} байт ({spisok}) — Linux в контейнере не запустит ни одной программы (E2BIG, Exited:255); '
            f'код — частями по {CHAST} (`env_predel.kod_env`)')


def otkaz_tela(body) -> str:
    """То же для тела группы Salad (`container.environment_variables`)."""
    if not isinstance(body, dict):
        return ''
    return otkaz_env((body.get('container') or {}).get('environment_variables') or {})
