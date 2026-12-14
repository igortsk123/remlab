"""Общий предел потоков OCR и OpenCV в конвейерах.

onnxruntime (RapidOCR) не слушает `OMP_NUM_THREADS` и берёт все ядра: 13.12 четыре OCR листа дали по 23 потока и load 83–93 на pakardev
(в 1 поток — 2 потока на процесс, load 47). Замороженный `words_on_sheet.py` не правим (побайтный страж образа Salad) — предел ставится
снаружи, до создания движка. Свой предел: `REMLAB_OCR_POTOKI` (целое ≥ 1)."""
from __future__ import annotations

import os

POTOKI = 2


def potoki(env=None) -> int:
    v = str((os.environ if env is None else env).get('REMLAB_OCR_POTOKI') or '').strip()
    return int(v) if v.isdigit() and int(v) >= 1 else POTOKI


def ogranichit(n: int | None = None) -> bool:
    """Звать ДО первого создания движка. OpenCV — `setNumThreads`; `rapidocr.RapidOCR` получает предел onnxruntime по умолчанию (явные params вызывающего
    важнее). → True, если предел поставлен на RapidOCR; нет пакета — False, не ошибка."""
    n = n or potoki()
    try:
        import cv2
        cv2.setNumThreads(n)
    except ImportError:
        pass
    try:
        import rapidocr
    except ImportError:
        return False
    orig = rapidocr.RapidOCR
    if not getattr(orig, '_remlab_potoki', False):
        def s_predelom(*a, params=None, **kw):
            predel = {'EngineConfig.onnxruntime.intra_op_num_threads': n, 'EngineConfig.onnxruntime.inter_op_num_threads': 1}
            return orig(*a, params={**predel, **(params or {})}, **kw)

        s_predelom._remlab_potoki = True
        rapidocr.RapidOCR = s_predelom
    return True
