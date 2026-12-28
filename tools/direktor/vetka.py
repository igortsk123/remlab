"""Целевая ветка доставки (Z172-n5, шаг 7 плана Astra): куда очередь пушей кладёт сданное и от какой ветки сторож считает «доставлено».
Сейчас — `main` (по умолчанию, как было). Когда в origin появится `test` и директор решит перейти — `REMLAB_VETKA=test` у очереди, сторожа и push-direktora.sh:
сдачи идут в test (стенд), main получает только то, что владелец одобрил. Без переменной ничего не меняется. Ветку `test` код сам НЕ создаёт."""
import os
import re

RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,60}$')


def vetka(env=None):
    """Имя целевой ветки. Недопустимое имя — ValueError (молча откатываться на main нельзя: сдача ушла бы не туда)."""
    v = (env if env is not None else os.environ).get('REMLAB_VETKA') or 'main'
    if not RE.fullmatch(v) or '..' in v or v.endswith('/') or v.endswith('.lock'):
        raise ValueError(f'REMLAB_VETKA={v!r}: недопустимое имя ветки')
    return v


def origin(env=None):
    """`origin/<ветка>` — основа для rebase, cherry и проверки «SHA в целевой ветке»."""
    return 'origin/' + vetka(env)
