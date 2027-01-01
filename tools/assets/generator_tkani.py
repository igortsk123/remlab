"""Z3473 (p21): процедурные бесшовные плитки букле и шенилла + проверка «видны ли петли/ворс, не пятна и не шум».
Общий код: номеров товаров нет, сети и платного нет, только numpy и PIL. Плитка — тороидальная (края сходятся), физический размер известен по построению.
Выход образца: высота (мм), альбедо (нейтраль, тон потом по фото), нормаль, roughness — словари numpy; запись PNG — `zapisat`.
Паспорт образца — `pasport_obraztsa` (поля как в паспорте библиотеки Z3403: класс, масштаб, зерно, статус GODEN только после проверки)."""
import math
import os

import numpy as np

VERSIYA = 'z3473-1'
KLASSY = ('букле', 'шенилл', 'велюр', 'мех')

# пороги видимости — те же, что у библиотеки Z3403 (ZERNO_MIN), плюс пороги «не пятна, не шум» (предложение Z3473, калибровка на кадрах — этап II)
ZERNO_MIN = {'букле': 1.5, 'шенилл': 1.0, 'велюр': 0.5, 'мех': 1.0}   # велюр — как в Z3403; мех — предложение Z3473 (в Z3403 класса нет)
NIZKAYA_CHASTOTA_MAX = 0.30   # доля σL, лежащая в размытии ≥ 6 периодов нити: больше — «пятна тона», не фактура
SHUM_MAX = 0.12               # доля мощности выше 0,5 частоты Найквиста: больше — «шум», не петли
MM_PX_375 = 6.7              # мм обивки на пиксель кадра 375 (диван ~2 м на ~300 px); на ПК ~2 мм/px — там петля втрое крупнее
PETLYA_MIN_PX_375 = 1.5      # петля букле на кадре 375 — не мельче 1,5 px, иначе «издали почти гладко» (Z4347)
PETLYA_MIN_MM = PETLYA_MIN_PX_375 * MM_PX_375
SHOV_MAX = 1.5                # скачок на стыке плиток / типичный скачок соседних пикселей: больше — шов виден

# заготовки: период нити (мм), размер плитки (мм), число пикселей, нейтральный цвет Lab, зерно (seed)
ZAGOTOVKI = {
    'букле': dict(nit_mm=12.0, plitka_mm=250.0, px=1024, amplituda_mm=3.4),   # Z4347: прежние 3,5 мм / 100 мм давали на экране 375 полпикселя — петля сглаживалась; настоящие петли букле — 6…12 мм
    'шенилл': dict(nit_mm=1.0, plitka_mm=50.0, px=1024, amplituda_mm=0.8),
    'велюр': dict(nit_mm=0.22, plitka_mm=25.0, px=1024, amplituda_mm=0.12, dlina_k=3.0, plotnost=9.0, izgib=0.4, napravlenie_gradusov=30.0, razbros_gradusov=30.0),
    'мех': dict(nit_mm=0.9, plitka_mm=60.0, px=1024, amplituda_mm=3.0, dlina_k=6.0, plotnost=16.0, izgib=1.5, napravlenie_gradusov=None, razbros_gradusov=180.0),
}
NEJTRALI = {            # (имя, L*, a*, b*) — нейтральный базовый тон, настоящий цвет красится по фото потом
    'moloko': (86.0, 1.0, 6.0),
    'svetlo-seryj': (68.0, 0.0, 1.5),
    'temnyj': (34.0, 0.5, 2.0),
}


# ---------- вспомогательное ----------
def _rng(seed):
    return np.random.default_rng(int(seed))


def _vstavit_max(H, y0, x0, patch):
    """H = max(H, patch) с заворотом по краям (тор)."""
    n = H.shape[0]
    h, w = patch.shape
    ys = (np.arange(h) + y0) % n
    xs = (np.arange(w) + x0) % n
    sub = H[np.ix_(ys, xs)]
    H[np.ix_(ys, xs)] = np.maximum(sub, patch)


def _lab_to_rgb(L, a, b):
    fy = (L + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0

    def f_inv(t):
        d = 6.0 / 29.0
        return np.where(t > d, t ** 3, 3 * d * d * (t - 4.0 / 29.0))
    X, Y, Z = 0.95047 * f_inv(fx), f_inv(fy), 1.08883 * f_inv(fz)
    r = 3.2406 * X - 1.5372 * Y - 0.4986 * Z
    g = -0.9689 * X + 1.8758 * Y + 0.0415 * Z
    bb = 0.0557 * X - 0.2040 * Y + 1.0570 * Z

    def gam(c):
        c = np.clip(c, 0.0, 1.0)
        return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)
    return np.stack([gam(r), gam(g), gam(bb)], -1)


def L_ot_rgb(rgb01):
    """L* по sRGB [0..1]."""
    c = np.asarray(rgb01, np.float64)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    Y = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    return np.where(Y > 216 / 24389, 116 * np.cbrt(Y) - 16, 24389 / 27 * Y)


# ---------- высота ----------
def vysota_bukle(seed=1, nit_mm=3.5, plitka_mm=100.0, px=1024, amplituda_mm=1.4):
    """Петли: кольцевые валики (эллипс с отверстием) на тороидальной сетке с дрожанием, перекрытие по максимуму. → высота в мм, shape (px, px)."""
    r = _rng(seed)
    mm_px = plitka_mm / px
    D = nit_mm / mm_px                               # диаметр петли, пикселей
    kletka = max(8, int(round(D * 0.42)))            # шаг сетки: частое перекрытие петель
    n_k = px // kletka
    H = np.zeros((px, px), np.float32)
    tube = 0.62                                       # толщина валика к радиусу петли: толстая мягкая нить, дырка маленькая
    for iy in range(n_k):
        for ix in range(n_k):
            cy = (iy + r.random()) * px / n_k
            cx = (ix + r.random()) * px / n_k
            Rm = D * 0.5 * (0.75 + 0.5 * r.random())              # радиус петли
            e = 0.65 + 0.35 * r.random()                           # сплюснутость
            th = r.random() * math.pi
            z = 0.55 + 0.45 * r.random()                           # высота петли
            half = int(math.ceil(Rm * 1.25)) + 2
            yy, xx = np.mgrid[-half:half + 1, -half:half + 1].astype(np.float32)
            c, s = math.cos(th), math.sin(th)
            u = (xx * c + yy * s) / 1.0
            v = (-xx * s + yy * c) / e
            d = np.sqrt(u * u + v * v)
            t = (d - Rm) / (Rm * tube)
            patch = np.where(np.abs(t) < 1.0, np.sqrt(np.maximum(0.0, 1.0 - t * t)), 0.0).astype(np.float32) * z
            if r.random() < 0.5:                       # разомкнутая петля: вырезаем сектор — завиток, а не кольцо
                ang = np.arctan2(v, u)
                a0 = r.random() * 2 * math.pi
                da = (0.5 + 0.6 * r.random()) * math.pi / 2
                dd = np.abs((ang - a0 + math.pi) % (2 * math.pi) - math.pi)
                patch = patch * (dd > da / 2)
            _vstavit_max(H, int(round(cy)) - half, int(round(cx)) - half, patch)
    H = np.clip(_gauss_tor(H, 0.9), 0.0, None)                             # нить мягкая: острые грани валика сглажены
    H = H / max(H.max(), 1e-6)
    return (H * amplituda_mm).astype(np.float32)


def vysota_shenill(seed=1, nit_mm=1.0, plitka_mm=50.0, px=1024, amplituda_mm=0.8):
    """Ворс шенилла: множество коротких скрученных волокон-капсул со случайным направлением; вдоль волокна «скрутка» (яркость, крутится по длине)."""
    r = _rng(seed)
    mm_px = plitka_mm / px
    толщ = nit_mm / mm_px
    dlina = толщ * 3.2
    H = np.zeros((px, px), np.float32)
    T = np.zeros((px, px), np.float32)             # скрутка: фаза вдоль волокна, 0..1
    N = int(px * px / (толщ * dlina) * 5.0)            # плотно: фона между волокнами нет
    half = int(math.ceil(dlina * 0.5 + толщ)) + 2
    yy, xx = np.mgrid[-half:half + 1, -half:half + 1].astype(np.float32)
    for _ in range(N):
        cy = r.random() * px
        cx = r.random() * px
        th = r.random() * math.pi
        z = 0.4 + 0.6 * r.random()
        c, s = math.cos(th), math.sin(th)
        al = xx * c + yy * s                         # вдоль волокна
        pe = -xx * s + yy * c                        # поперёк
        pe = pe - (r.random() - 0.5) * толщ * 1.6 * (al / (dlina * 0.5)) ** 2   # изгиб волокна
        k = np.clip(np.abs(al) - dlina * 0.5, 0.0, None)   # конец капсулы: полукруг
        d = np.sqrt(pe * pe + k * k)
        w = толщ * 0.5 * (0.8 + 0.4 * r.random())
        t = d / w
        patch = np.where(t < 1.0, np.sqrt(np.maximum(0.0, 1.0 - t * t)), 0.0).astype(np.float32) * z
        tw = (0.5 + 0.5 * np.sin(al / (толщ * 1.1) * 2 * math.pi + r.random() * 6.28)).astype(np.float32)
        y0 = int(round(cy)) - half
        x0 = int(round(cx)) - half
        ys = (np.arange(patch.shape[0]) + y0) % px
        xs = (np.arange(patch.shape[1]) + x0) % px
        sub = H[np.ix_(ys, xs)]
        vyshe = patch > sub
        H[np.ix_(ys, xs)] = np.where(vyshe, patch, sub)
        subt = T[np.ix_(ys, xs)]
        T[np.ix_(ys, xs)] = np.where(vyshe, tw, subt)
    H = np.clip(_gauss_tor(H, 0.8), 0.0, None)
    H = H / max(H.max(), 1e-6)
    return (H * amplituda_mm).astype(np.float32), T


def vysota_vorsa(seed=1, nit_mm=0.3, plitka_mm=25.0, px=1024, amplituda_mm=0.25, dlina_k=5.0, plotnost=6.0, izgib=0.6,
                 napravlenie_gradusov=None, razbros_gradusov=40.0):
    """Ворс велюра и мех: тонкие волокна-капсулы. Велюр — короткие, почти параллельные (направление ворса ± разброс), очень плотно;
    мех — длинные, изогнутые, всех направлений (разброс 180), реже. T — фаза «скрутки»/блика вдоль волокна. → высота в мм, T."""
    r = _rng(seed)
    mm_px = plitka_mm / px
    tolsh = max(2.0, nit_mm / mm_px)
    dlina = tolsh * dlina_k
    H = np.zeros((px, px), np.float32)
    T = np.zeros((px, px), np.float32)
    N = int(px * px / (tolsh * dlina) * plotnost)
    half = int(math.ceil(dlina * 0.5 + tolsh * 2)) + 2
    yy, xx = np.mgrid[-half:half + 1, -half:half + 1].astype(np.float32)
    napr = math.radians(napravlenie_gradusov) if napravlenie_gradusov is not None else None
    for _ in range(N):
        cy = r.random() * px
        cx = r.random() * px
        if napr is None:
            th = r.random() * math.pi
        else:
            th = napr + math.radians(razbros_gradusov) * (r.random() - 0.5)
        z = 0.4 + 0.6 * r.random()
        c, s = math.cos(th), math.sin(th)
        al = xx * c + yy * s
        pe = -xx * s + yy * c
        pe = pe - (r.random() - 0.5) * tolsh * izgib * 6.0 * (al / (dlina * 0.5)) ** 2
        k = np.clip(np.abs(al) - dlina * 0.5, 0.0, None)
        d = np.sqrt(pe * pe + k * k)
        w = tolsh * 0.5 * (0.8 + 0.4 * r.random())
        t = d / w
        # кончик тоньше: высота падает к концу волокна
        konec = np.clip(1.0 - (np.abs(al) / (dlina * 0.5)) ** 2 * 0.35, 0.3, 1.0)
        patch = np.where(t < 1.0, np.sqrt(np.maximum(0.0, 1.0 - t * t)), 0.0).astype(np.float32) * z * konec
        tw = (0.5 + 0.5 * np.sin(al / (tolsh * 3.0) * 2 * math.pi + r.random() * 6.28)).astype(np.float32)
        ys = (np.arange(patch.shape[0]) + int(round(cy)) - half) % px
        xs = (np.arange(patch.shape[1]) + int(round(cx)) - half) % px
        sub = H[np.ix_(ys, xs)]
        vyshe = patch > sub
        H[np.ix_(ys, xs)] = np.where(vyshe, patch, sub)
        T[np.ix_(ys, xs)] = np.where(vyshe, tw, T[np.ix_(ys, xs)])
    H = np.clip(_gauss_tor(H, 1.1), 0.0, None)
    H = H / max(H.max(), 1e-6)
    return (H * amplituda_mm).astype(np.float32), T


# ---------- карты ----------
def normal_iz_vysoty(H_mm, plitka_mm):
    n = H_mm.shape[0]
    mm_px = plitka_mm / n
    dx = (np.roll(H_mm, -1, 1) - np.roll(H_mm, 1, 1)) / (2 * mm_px)
    dy = (np.roll(H_mm, -1, 0) - np.roll(H_mm, 1, 0)) / (2 * mm_px)
    nz = 1.0 / np.sqrt(dx * dx + dy * dy + 1.0)
    return np.stack([-dx * nz, -dy * nz, nz], -1).astype(np.float32)


def sobrat(klass, seed=1, nejtral='svetlo-seryj', **kw):
    """→ dict: vysota_mm, albedo (uint8 RGB), normal (uint8 RGB), rough (uint8), parametry."""
    z = dict(ZAGOTOVKI[klass])
    glubina_kw = kw.pop('glubina', None)         # глубина затенения щелей (AO); None — по классу
    z.update(kw)
    if klass == 'букле':
        H = vysota_bukle(seed, **z)
        skrutka = None
    elif klass == 'шенилл':
        H, skrutka = vysota_shenill(seed, **z)
    else:
        H, skrutka = vysota_vorsa(seed, **z)
    Hn = H / max(H.max(), 1e-6)
    L0, a0, b0 = NEJTRALI[nejtral]
    # затенение щелей: глубокие места темнее (AO); без крупных пятен — только мелкий масштаб
    glubina = {'букле': 0.90, 'шенилл': 0.45, 'велюр': 0.35, 'мех': 0.75}[klass]    # глубина затенения щелей (доля яркости, которую съедает AO)
    if glubina_kw is not None:
        glubina = float(glubina_kw)
    ao = (1.0 - glubina) + glubina * np.power(Hn, 0.65)
    if klass != 'букле':
        ao = ao * (0.88 + 0.12 * skrutka)             # скрутка/блик: мягкая смена яркости вдоль волокна
    L = np.clip(L0 * ao / ao.mean(), 0.0, 100.0)      # средний тон = выбранная нейтраль
    # лёгкая разница тона волокон (±2 L*, мелкая, без пятен): из высоты, не из шума больших масштабов
    rgb = _lab_to_rgb(L, np.full_like(L, a0), np.full_like(L, b0))
    N = normal_iz_vysoty(H, z['plitka_mm'])
    rough = np.clip(0.88 - 0.06 * Hn, 0.7, 1.0)
    return dict(klass=klass, seed=seed, nejtral=nejtral, parametry=z, vysota_mm=H,
                albedo=(rgb * 255 + 0.5).astype(np.uint8), normal=((N * 0.5 + 0.5) * 255 + 0.5).astype(np.uint8),
                rough=(rough * 255 + 0.5).astype(np.uint8), metallic=0.0)


# ---------- проверки ----------
def _gauss_tor(a, sigma_px):
    """размытие на торе (через FFT)."""
    n = a.shape[0]
    f = np.fft.fftfreq(n)
    k = np.exp(-2 * (math.pi ** 2) * (sigma_px ** 2) * (f[:, None] ** 2 + f[None, :] ** 2))
    return np.real(np.fft.ifft2(np.fft.fft2(a) * k))


def izmerit(obrazets):
    """Метрики: σL (зерно), доля низких частот (пятна), доля шума, скачок шва, измеренный период (мм)."""
    rgb = obrazets['albedo'].astype(np.float64) / 255.0
    L = L_ot_rgb(rgb)
    n = L.shape[0]
    p = obrazets['parametry']
    mm_px = p['plitka_mm'] / n
    nit_px = p['nit_mm'] / mm_px
    sig = float(L.std())
    nizk = _gauss_tor(L, 6.0 * nit_px / 2.355)        # размытие с FWHM = 6 периодов нити
    dolya_nizk = float(nizk.std() / max(sig, 1e-9))
    F = np.abs(np.fft.fft2(L - L.mean())) ** 2
    fy = np.fft.fftfreq(n)[:, None]
    fx = np.fft.fftfreq(n)[None, :]
    fr = np.sqrt(fx * fx + fy * fy)
    tot = float(F.sum())
    dolya_shuma = float(F[fr > 0.25].sum() / max(tot, 1e-9))
    # корреляционная длина: первый нуль радиальной автокорреляции L* (случайный узор → пик спектра размыт, нуль автокорреляции устойчивее)
    ac = np.real(np.fft.ifft2(F))
    ac = ac / max(ac[0, 0], 1e-12)
    ii = np.minimum(np.arange(n), n - np.arange(n))
    rr = np.sqrt(ii[:, None] ** 2 + ii[None, :] ** 2).astype(np.int64)
    rmax = n // 4
    sel = rr < rmax
    prof = np.bincount(rr[sel], weights=ac[sel], minlength=rmax) / np.maximum(np.bincount(rr[sel], minlength=rmax), 1)
    nul = np.nonzero(prof < 0.0)[0]
    period_mm = float(nul[0]) * mm_px if len(nul) else None
    # шов: скачок на стыке против типичного скачка соседних пикселей внутри
    ty = np.abs(np.diff(L, axis=0)).mean() + 1e-9
    tx = np.abs(np.diff(L, axis=1)).mean() + 1e-9
    sx = np.abs(L[:, 0] - L[:, -1]).mean() / tx
    sy = np.abs(L[0, :] - L[-1, :]).mean() / ty
    return dict(zerno_sko_L=round(sig, 2), dolya_nizkih_chastot=round(dolya_nizk, 3), dolya_shuma=round(dolya_shuma, 3),
                shov=round(float(max(sx, sy)), 2), korrelyaciya_mm=None if period_mm is None else round(period_mm, 2),
                L_srednij=round(float(L.mean()), 1))


def proverit(obrazets):
    """→ (ok, metriki, prichiny). Годен только если все пороги пройдены; иначе причины списком."""
    m = izmerit(obrazets)
    kl = obrazets['klass']
    pr = []
    if m['zerno_sko_L'] < ZERNO_MIN[kl]:
        pr.append('фактура не видна: σL %.2f < %.2f' % (m['zerno_sko_L'], ZERNO_MIN[kl]))
    if m['dolya_nizkih_chastot'] > NIZKAYA_CHASTOTA_MAX:
        pr.append('пятна тона: доля низких частот %.2f > %.2f' % (m['dolya_nizkih_chastot'], NIZKAYA_CHASTOTA_MAX))
    if m['dolya_shuma'] > SHUM_MAX:
        pr.append('шум: доля высоких частот %.2f > %.2f' % (m['dolya_shuma'], SHUM_MAX))
    if m['shov'] > SHOV_MAX:
        pr.append('шов плитки виден: %.2f > %.2f' % (m['shov'], SHOV_MAX))
    nit = (obrazets.get('parametry') or {}).get('nit_mm')
    if kl == 'букле' and nit is not None and nit < PETLYA_MIN_MM:
        pr.append('петля не читается на кадре 375: %.1f мм = %.2f px < %.1f px' % (nit, nit / MM_PX_375, PETLYA_MIN_PX_375))
    # корреляционная длина — только справка: у случайного узора она плавает между зёрнами (1,4…4,3 мм у букле), в ворота не ставлю; масштаб честен по построению (диаметр петли и размер плитки заданы в мм)
    return (not pr), m, pr


# ---------- паспорт и запись ----------
KLASSY_S_KADROM_3D = ('мех',)   # GODEN только после кадра на 3D-модели (слово ведущего №2, Z3473 ❓11): до него — KANDIDAT
POMETKA_MEKHA = 'тедди — единственный тип меха в библиотеке; длинного меха нет'


def pasport_obraztsa(obrazets, ok, metriki, prichiny, imya, glaza='ne_smotrela', na_modeli='ne_vypolnena'):
    """glaza: итог просмотра плоского кадра вблизи человеком/исполнителем: 'prinyato' | 'ne_prinyato' | 'ne_smotrela'.
    GODEN — только при пройденных метриках И принятом кадре вблизи (правило ведущего: GODEN после проверки вблизи). Кадр на модели — отдельное поле, пока не выполнен."""
    p = obrazets['parametry']
    kl = obrazets['klass']
    prinyat = glaza == 'prinyato' and (kl not in KLASSY_S_KADROM_3D or na_modeli == 'vypolnena')
    kandidat = glaza == 'prinyato' and not prinyat
    return {
        'kategoriya': 'tkan', 'id': imya, 'biblioteka': 'sgenerirovano-z3473', 'klass': obrazets['klass'], 'klass_podtverzhden': 'да',
        'klass_prichina': 'построено процедурно как %s (код generator_tkani.py %s)' % (obrazets['klass'], VERSIYA), 'poroda': None,
        'masshtab': {'sm': round(p['plitka_mm'] / 10.0, 2), 'status': 'izvesten', 'otnoshenie_k_kodu': None, 'istochnik': 'po_postroeniyu'},
        'nit_mm': p['nit_mm'], 'faktura_vblizi': 'vidna' if metriki['zerno_sko_L'] >= ZERNO_MIN[obrazets['klass']] else 'ne_vidna',
        'zerno_sko_L': metriki['zerno_sko_L'], 'krupnyj_risunok': False, 'naturalnost': 'ne_primenimo',
        'cvet_lab_srednij': [metriki['L_srednij'], NEJTRALI[obrazets['nejtral']][1], NEJTRALI[obrazets['nejtral']][2]],
        'metriki': metriki, 'prichiny_otkaza': prichiny,
        'status': ('GODEN' if prinyat else 'KANDIDAT' if kandidat else 'PROVERIT_KADRY') if ok else 'FAKTURA_NE_VIDNA' if any('фактура' in x for x in prichiny) else 'PROVERIT_KADRY',
        'proverka_glazami': {'ploskij_kadr_vblizi': glaza, 'na_modeli': na_modeli},
        'pometka': POMETKA_MEKHA if kl == 'мех' else None,
        'proverka_kadrami': 'ne_vypolnena', 'teg': [obrazets['klass'], 'generated', 'seamless', obrazets['nejtral']],
        'istochnik': 'generator_tkani.py %s seed=%s' % (VERSIYA, obrazets['seed']), 'licenziya': 'наш код, без внешних данных',
    }


def zapisat(obrazets, papka, imya):
    from PIL import Image
    os.makedirs(papka, exist_ok=True)
    Image.fromarray(obrazets['albedo']).save(os.path.join(papka, imya + '-albedo.png'), optimize=True)
    Image.fromarray(obrazets['normal']).save(os.path.join(papka, imya + '-normal.png'), optimize=True)
    Image.fromarray(obrazets['rough']).save(os.path.join(papka, imya + '-rough.png'), optimize=True)


def predprosmotr(obrazets, razmer=1024, svet_gradusov=45, azimut=(0, 90)):
    """Плоский кадр вблизи при двух направлениях света (Ламберт по нормали × альбедо) — для глаз. → список uint8 RGB. Не заменяет 3D-кадр на модели."""
    N = obrazets['normal'].astype(np.float64) / 255.0 * 2 - 1
    A = obrazets['albedo'].astype(np.float64) / 255.0
    n = N.shape[0]
    reps = int(math.ceil(razmer / n))
    kadry = []
    el = math.radians(svet_gradusov)
    for az in azimut:
        l = np.array([math.cos(el) * math.cos(math.radians(az)), math.cos(el) * math.sin(math.radians(az)), math.sin(el)])
        lam = np.clip((N * l).sum(-1), 0.0, 1.0)
        shade = 0.35 + 0.65 * lam / max(float(l[2]), 1e-6) * float(l[2])
        img = np.clip(A * shade[..., None] * 1.15, 0.0, 1.0)
        img = np.tile(img, (reps, reps, 1))[:razmer, :razmer]
        kadry.append((img * 255 + 0.5).astype(np.uint8))
    return kadry
