"""forma_soft.py — мягкая мебель (диван, кресло): есть ли спинка и нет ли пустоты внутри (T-20261210-forma75, диван Мелоу: спереди годен, а на косых ракурсах — две плиты, спинки нет).

ЗАЧЕМ. Проверка силуэта и сквозных дыр смотрит спереди: диван без спинки, но с тем же контуром, она пропускает. Здесь — карта высот сверху внутри основания модели:
  • ось фронта и сторона — как у `forma_back._axis` (по камере, подогнанной по силуэту);
  • сетка n×n по габариту в плане, в каждой клетке — высота самой верхней точки поверхности (доля высоты модели);
  • по рядам вдоль глубины: медиана верха ряда; `сиденье` — ряды 15–50 % глубины от переднего края, `зад` — ряды 85–100 %.
Огрех «нет спинки»: тип ждёт спинку (роль из `back_roles`, название без слов из `no_back_words`, каталожная высота, если она известна, ≥ `back_min_h_cm`) И `зад − сиденье < back_min`
  (у настоящей спинки полоса у задней кромки заметно выше сиденья; у Мелоу −0,06, у годных диванов/кресел 75 — 0,13…0,45).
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


def features(H: np.ndarray) -> dict:
    n = len(H)
    rows = np.array([np.nanmedian(r) if np.isfinite(r).sum() >= 3 else np.nan for r in H])

    def band(a, b):
        x = rows[int(a * n):int(b * n)]
        return float(np.nanmedian(x)) if np.isfinite(x).any() else float('nan')
    seat, rear = band(0.15, 0.5), band(0.85, 1.0)
    mid = rows[int(0.25 * n):int(0.8 * n)]
    ref = np.nanmin([band(0.08, 0.2), rear])                 # провал меряем от более низкого из «перед»/«зад»: корыто с бортами спереди и сзади — провал, диван с ровным сиденьем — нет
    pit = float(np.nanmin(mid) - ref) if np.isfinite(mid).any() else 0.0
    return {'сиденье': round(seat, 3), 'зад': round(rear, 3), 'зад_минус_сиденье': round(rear - seat, 3), 'провал_под_сиденьем': round(pit, 3)}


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
    H, e = hmap(glb, yaw_deg, R.get('grid', 36))
    f = features(H)
    f['проверяли'] = True
    f['ждём_спинку'] = expects_back(role, name, dims_h_cm, R)
    why = None
    if f['ждём_спинку'] and f['зад_минус_сиденье'] < R['back_min']:
        why = f'нет спинки: у задней кромки верх {f["зад"]} высоты, сиденье {f["сиденье"]} (разница {f["зад_минус_сиденье"]} < {R["back_min"]})'
    elif f['провал_под_сиденьем'] <= -R['pit_max']:
        why = f'пустота внутри: между передом и задом верх ниже сиденья на {-f["провал_под_сиденьем"]} высоты (≥ {R["pit_max"]})'
    f['огрех'] = bool(why)
    f['причина'] = why
    return f
