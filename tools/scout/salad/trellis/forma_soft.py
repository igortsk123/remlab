"""forma_soft.py — мягкая мебель (диван, кресло): есть ли спинка и нет ли пустоты внутри (T-20261210-forma75, диван Мелоу: спереди годен, а на косых ракурсах — две плиты, спинки нет).

ЗАЧЕМ. Проверка силуэта и сквозных дыр смотрит спереди: диван без спинки, но с тем же контуром, она пропускает. Здесь — карта высот сверху внутри основания модели:
  • ось фронта и сторона — как у `forma_back._axis` (по камере, подогнанной по силуэту);
  • сетка n×n по габариту в плане, в каждой клетке — высота самой верхней точки поверхности (доля высоты модели);
  • клетки внутри — без крайних колонок `arm_cols` слева и справа (подлокотники); `сиденье` — медиана клеток в рядах 15–50 % глубины от переднего края, `спинка_доля` — доля клеток в рядах 85–100 %, приподнятых над сиденьем на ≥ `back_min`;
  • камера дальше `yaw_max` (45°) от фронта: ось фронта `forma_back._axis` переключается на боковую → «не проверено», не огрех и не ok.
Огрех «нет сиденья»: у всех мягких типов, если в середине (15–50 % глубины, без боков) клеток нет — две плиты, пустая рама (раньше nan молча давал ok).
Огрех «нет спинки»: тип ждёт спинку (роль из `back_roles`, название без слов из `no_back_words`, каталожная высота, если известна, ≥ `back_min_h_cm`) И `спинка_доля < back_share_min`
  (у Мелоу 0; короткая отдельная спинка модульного дивана уже половины ширины — доля больше, медиана ряда её не видела, приёмка 304).
Огрех «пустота внутри» (все `soft_roles`): ряд между 25 и 80 % глубины ниже более низкого из «перед» (8–20 %) и «зад» на ≥ `pit_max` — провал глубоко под сиденьем между передом и задом.
Пуф, банкетка, кушетка, низкое угловое кресло без спинки не бракуются: спинку ждёт только тип с `back_roles` и не из `no_back_words`.
"""
import numpy as np


def hmap(glb: str, yaw_deg: float, n: int = 36):
    """карта высот сверху: (H[ряд глубины 0=перед, столбец], габарит). Поверхность — 400 тыс. точек по площади граней."""
    import trimesh
    import forma_back as FB
    import forma_check as FC
    V, F = FC.load_mesh(glb, skip_patch=True)
    ax, ax2, sg = FB._axis(yaw_deg)
    np.random.seed(1)
    P = trimesh.Trimesh(V, F, process=False).sample(400000)
    y0, y1 = V[:, 1].min(), V[:, 1].max()
    h = (P[:, 1] - y0) / max(y1 - y0, 1e-9)
    t = -sg * P[:, ax]
    u = P[:, ax2]
    t = (t - t.min()) / max(np.ptp(t), 1e-9)
    u = (u - u.min()) / max(np.ptp(u), 1e-9)
    ti = np.minimum((t * n).astype(int), n - 1)
    ui = np.minimum((u * n).astype(int), n - 1)
    H = np.full((n, n), np.nan)
    np.fmax.at(H, (ti, ui), h)
    return H, V.max(0) - V.min(0)


def camera_ok(yaw_deg: float, R: dict) -> bool:
    """Ось фронта по камере надёжна, только пока камера в пределах `yaw_max` от оси z (фронт модели). Дальше `forma_back._axis` переключается на боковую ось — карта высот
    считалась бы вдоль бока (обычное кресло → ложная «пустота внутри»); подбор камеры по силуэту идёт до ±56°, так что такое бывает."""
    w = (yaw_deg + 180.0) % 360.0 - 180.0
    return min(abs(w), 180.0 - abs(w)) < R.get('yaw_max', 45.0)


def features(H: np.ndarray, R: dict | None = None) -> dict:
    """признаки карты высот. Сиденье и «зад» — по клеткам внутри (без крайних колонок `arm_cols` слева и справа — подлокотники), не по медиане ряда:
    короткая отдельная спинка (модульный диван) уже половины ширины, медиана ряда её не видит. Спинка — доля клеток у задней кромки, приподнятых над сиденьем на ≥ `back_min`."""
    R = R or {}
    n = len(H)
    arm = int(round(R.get('arm_cols', 0.15) * n))
    Hi = H[:, arm:n - arm] if n - 2 * arm >= 3 else H

    def cells(a, b):
        x = Hi[int(a * n):max(int(b * n), int(a * n) + 1)].ravel()
        return x[np.isfinite(x)]
    seat_c, rear_c = cells(0.15, 0.5), cells(0.85, 1.0)
    seat = float(np.median(seat_c)) if len(seat_c) >= 3 else float('nan')
    rear = float(np.median(rear_c)) if len(rear_c) >= 3 else float('nan')
    share = float((rear_c >= seat + R.get('back_min', 0.08)).mean()) if len(rear_c) >= 3 and np.isfinite(seat) else float('nan')
    rows = np.array([np.nanmedian(r) if np.isfinite(r).sum() >= 3 else np.nan for r in H])

    def band(a, b):
        x = rows[int(a * n):int(b * n)]
        return float(np.nanmedian(x)) if np.isfinite(x).any() else float('nan')
    mid = rows[int(0.25 * n):int(0.8 * n)]
    ref = np.nanmin([band(0.08, 0.2), band(0.85, 1.0)]) if np.isfinite([band(0.08, 0.2), band(0.85, 1.0)]).any() else float('nan')   # провал меряем от более низкого из «перед»/«зад»: корыто с бортами спереди и сзади — провал, диван с ровным сиденьем — нет
    pit = float(np.nanmin(mid) - ref) if np.isfinite(mid).any() and np.isfinite(ref) else 0.0
    r3 = lambda v: None if not np.isfinite(v) else round(v, 3)       # nan в отчёте JSON не нужен
    return {'сиденье': r3(seat), 'зад': r3(rear), 'зад_минус_сиденье': r3(rear - seat), 'спинка_доля': r3(share), 'провал_под_сиденьем': round(pit, 3)}


def expects_back(role: str | None, name: str | None, dims_h_cm: float | None, R: dict) -> bool:
    r = ((role or '').split() or [''])[0].lower()
    s = f'{role or ""} {name or ""}'.lower()
    if r not in R['back_roles'] or any(w in s for w in R['no_back_words']):
        return False
    return dims_h_cm is None or dims_h_cm >= R['back_min_h_cm']


def defect(glb: str, yaw_deg: float, role: str | None, name: str | None, R: dict, dims_h_cm: float | None = None) -> dict:
    """{'проверяли': bool, 'ждём_спинку', признаки, 'огрех': bool, 'причина': str|None}; тип не из soft_roles — проверяли = False."""
    r = ((role or '').split() or [''])[0].lower()
    if r not in R['soft_roles']:
        return {'проверяли': False, 'огрех': False, 'причина': None}
    if not camera_ok(yaw_deg, R):
        return {'проверяли': False, 'огрех': False, 'причина': None, 'не_проверено': f'мягкая мебель: камера подогнана на {round(yaw_deg)}° (> {R.get("yaw_max", 45.0)}° от фронта) — ось фронта по камере ненадёжна, спинку и пустоту внутри не проверить'}
    H, e = hmap(glb, yaw_deg, R.get('grid', 36))
    f = features(H, R)
    f['проверяли'] = True
    f['ждём_спинку'] = expects_back(role, name, dims_h_cm, R)
    why = None
    if f['сиденье'] is None:
        why = 'нет сиденья: в середине модели (15–50 % глубины, без боков) нет поверхности — две плиты или пустая рама'
    elif f['ждём_спинку'] and (f['спинка_доля'] is None or f['спинка_доля'] < R['back_share_min']):
        why = f'нет спинки: у задней кромки над сиденьем ({f["сиденье"]} высоты) на {R["back_min"]} и выше только {f["спинка_доля"] or 0} клеток внутри (без подлокотников), нужно ≥ {R["back_share_min"]}'
    elif f['провал_под_сиденьем'] <= -R['pit_max']:
        why = f'пустота внутри: между передом и задом верх ниже сиденья на {-f["провал_под_сиденьем"]} высоты (≥ {R["pit_max"]})'
    f['огрех'] = bool(why)
    f['причина'] = why
    return f
