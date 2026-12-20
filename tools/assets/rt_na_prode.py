#!/usr/bin/env python3
"""Копии моделей вариантов демо — НА ПРОДЕ (ворота `tools/assets/demo_rt.sh`, T-20261218-vorota-priced3d).

Для каждой модели вариантов — HEAD на `/rt/<id>.glb` и `/rt/<id>-lite.glb`; не 200 — «не хватает». Раньше проверка не отличала
«модели нет» от «сети нет»: 19.12 в 10:11 сеть оборвалась, не ответили все 57×2 адреса, и ночь написала «не хватает 114» —
хотя не хватало двух. Теперь перед проверкой и после неё — один HEAD на заведомо живой адрес (`RT_BASE`, по умолчанию `/rt/`):
ответил любой код HTTP (даже 404) — связь есть, значит «не хватает» настоящее; не ответил — связи с продом нет, список не нужен.

Вывод: «<сколько не хватает> <первые 5 адресов>» (как раньше), код 0; нет связи — строка «нет связи с продом», код 75 (EX_TEMPFAIL).
Запуск: python tools/assets/rt_na_prode.py <demo-data.json>"""
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

NO_LINK = 75                                            # EX_TEMPFAIL, как у шага без базы в refresh_daily.sh:step
SUFFIXES = ("", "-lite")
BASE = os.environ.get("RT_BASE", "https://remont-lab.online/rt/")
TIMEOUT = float(os.environ.get("RT_HEAD_TIMEOUT", "20"))
DEAD_STREAK = 3                                         # столько ответов-«ничего» подряд — перепроверить связь, не тянуть до конца списка


def head(url: str, timeout: float = TIMEOUT):
    """Код HTTP ответа на HEAD; None — ответа нет вовсе (обрыв, таймаут, DNS)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:                 # сервер ответил (404/5xx) — связь есть
        return e.code
    except Exception:  # noqa: BLE001
        return None


def proverit(ids, base: str = BASE, head_fn=head):
    """Список адресов без копии на проде (id и id-lite) или None — нет связи с продом."""
    if head_fn(base) is None:
        return None
    bad, dead = [], 0
    for m in ids:
        for suf in SUFFIXES:
            code = head_fn(f"{base}{m}{suf}.glb")
            if code is not None and code < 300:         # 2xx — как раньше, когда любой ответ без исключения считался «есть»
                dead = 0
                continue
            bad.append(m + suf)
            dead = dead + 1 if code is None else 0
            if dead >= DEAD_STREAK:
                if head_fn(base) is None:
                    return None
                dead = 0
    if bad and head_fn(base) is None:                   # сеть могла оборваться посреди списка
        return None
    return bad


def main(argv):
    from runtime_mesh import demo_ids
    var, _ = demo_ids(argv[1])
    bad = proverit(var)
    if bad is None:
        print("нет связи с продом")
        return NO_LINK
    print(len(bad), " ".join(bad[:5]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
