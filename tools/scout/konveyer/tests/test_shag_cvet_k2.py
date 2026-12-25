"""Цвет к2: главный материал, выравнивание полос только на ровной краске, пределы сдвига, мерка владельца. Без Chromium и без моделей."""
import numpy as np

from tools.scout.konveyer import shag_cvet_k2 as K2

P = K2.DEFAULTS


def test_centr_materiala_bolshoj_cvet_a_ne_shcheli_i_metall():
    lab = np.array([[48, 16, 20]] * 80 + [[12, 2, 2]] * 10 + [[75, 0, 0]] * 10, float)
    c = K2.centr_materiala(lab, np.ones(len(lab)))
    assert np.allclose(c, [48, 16, 20], atol=1)
    m = K2.v_materiale(lab, c, P)
    assert m.sum() == 80


def test_vyrovnyat_ubiraet_polosy_tolko_v_materiale():
    c = np.array([48.0, 16.0, 20.0])
    lab = np.tile(c, (10, 10, 1))
    lab[::2, :, 0] += 6                       # полосы
    lab[0, 0] = [10, 0, 0]                    # щель ящика
    out = K2.vyrovnyat(lab, K2.v_materiale(lab, c, P), c, P)
    assert np.abs(out[1:, :, 0] - 48).max() < 1.0 and np.allclose(out[0, 0], [10, 0, 0])


def test_rovnost_foto_otlichaet_krasku_ot_risunka():
    rng = np.random.default_rng(0)
    maska = np.ones((120, 120), bool)
    kraska = np.tile([48.0, 16.0, 20.0], (120, 120, 1))
    kraska[60, :, 0] = 8                      # одна щель
    derevo = np.tile([48.0, 16.0, 20.0], (120, 120, 1))
    derevo[..., 0] += rng.normal(0, 5, (120, 120))
    assert K2.rovnost_foto(kraska, maska, P) < P['rovno_mad'] < K2.rovnost_foto(derevo, maska, P)


def test_rovnyj_blesk_tolko_v_materiale(monkeypatch):
    import io
    import sys
    import types

    from PIL import Image
    karta = np.zeros((4, 4, 3), np.uint8)
    karta[...] = (200, 150, 100)
    karta[0, 0] = (255, 40, 250)                                   # металлическая опора вне материала
    buf = io.BytesIO()
    Image.fromarray(karta).save(buf, 'PNG')
    png = buf.getvalue()
    A = types.SimpleNamespace(image_bytes=lambda j, b, ii: b, view_bytes=lambda j, b, i: b)
    monkeypatch.setitem(sys.modules, 'a1_tone', A)
    j = {'materials': [{'pbrMetallicRoughness': {'metallicRoughnessTexture': {'index': 0}}}], 'textures': [{'source': 0}],
         'images': [{'bufferView': 0}], 'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(png)}], 'buffers': [{'byteLength': len(png)}]}
    maska = np.ones((4, 4), bool)
    maska[0, 0] = False
    nj, nb, ok = K2.rovnyj_blesk(j, png, maska)
    v = nj['bufferViews'][0]
    out = np.array(Image.open(io.BytesIO(nb[v['byteOffset']:v['byteOffset'] + v['byteLength']])).convert('RGB'))
    assert ok and tuple(out[1, 1]) == (255, 150, 0) and tuple(out[0, 0]) == (255, 40, 250)


def test_tablica_cvetov_vozvrashaet_te_zhe_pikseli():
    rng = np.random.default_rng(1)
    tex = rng.integers(0, 4, (32, 16, 3)).astype(np.uint8) * 80
    cveta, nomer = K2.tablica_cvetov(tex)
    assert len(cveta) <= 64 and nomer.shape == (32, 16) and np.array_equal(cveta[nomer], tex)


def test_merka_vladelca_i_predel_sdviga():
    foto = np.array([48.0, 16.0, 20.0])
    assert K2.merka(foto, foto + [-4, 1, 1], P)['ok']
    assert not K2.merka(foto, foto + [-6, 0, 0], P)['ok']     # темнее чем на 5
    assert not K2.merka(foto, foto + [4, 3, 3], P)['ok']      # ΔE больше 5
    assert np.allclose(K2.ogranichit(np.array([40.0, -40.0, 3.0]), P), [18, -12, 3])


def test_cveta_net_na_foto_eto_brak_i_pri_vernom_glavnom_cvete(tmp_path):
    """Совет 318 P2: мерка главного материала сошлась, но «цвета нет на фото» (paint_color_check) — брак, как в общем cvet."""
    import trimesh
    from PIL import Image, ImageDraw
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    cvet = (150, 100, 60)
    box = trimesh.creation.box(extents=(0.8, 0.5, 0.4)).subdivide().subdivide()
    box.unmerge_vertices()
    box.visual = TextureVisuals(uv=np.full((len(box.vertices), 2), 0.5), material=PBRMaterial(baseColorTexture=Image.new('RGB', (64, 64), cvet), metallicFactor=0.0))
    glb, foto = str(tmp_path / 'm.glb'), str(tmp_path / 'f.png')
    box.export(glb)
    im = Image.new('RGBA', (400, 400), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle([40, 100, 360, 300], fill=cvet + (255,))
    im.save(foto)

    def tur(glb_, foto_, yaw, el, px):
        return np.full((px, px, 3), cvet, np.uint8)

    brak = {'итог': 'брак', 'причины': [{'проверка': 'color_excess', 'причина': 'серое, которого нет на фото'}]}
    r = K2.vypolnit(glb, foto, str(tmp_path / 'a.glb'), tur=tur, pcc=lambda *a, **k: brak)
    assert r['статус'] == K2.C.NE_PROSHLA and r['причина'] == 'paint_color_check: брак — серое, которого нет на фото', r
    assert 'iou' in r['числа']['risunok'], r                                # наблюдение «рисунок» пишется и у конвейера 2
    assert r['числа']['paint_color_check'] == {k: brak[k] for k in ('итог', 'причины', 'ошибка') if k in brak}, r
    r = K2.vypolnit(glb, foto, str(tmp_path / 'b.glb'), tur=tur, pcc=lambda *a, **k: {'итог': 'не измерено', 'ошибка': 'нет текстуры', 'кадры': 3})          # сбой проверки — не брак
    assert r['статус'] == K2.C.PROSHLA and r['числа']['paint_color_check'] == {'итог': 'не измерено', 'ошибка': 'нет текстуры'}, r
    r = K2.vypolnit(glb, foto, str(tmp_path / 'c.glb'), tur=tur)                                                    # настоящая проверка дочитывает выход шага
    assert r['числа']['paint_color_check'].get('итог') not in (None, 'не измерено'), r


def test_vtoroj_cvet_foto_na_odnotonnoj_modeli_eto_brak(tmp_path):
    """Ложный проход ночи 13.12: серый стеллаж вышел чёрным, а мерка сравнила его с тёмной нишей фото и пропустила. Крупное пятно другого цвета — брак, тонкие полоски фактуры — нет."""
    import trimesh
    from PIL import Image, ImageDraw
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    temnyj, seryj = (30, 30, 30), (110, 110, 110)
    box = trimesh.creation.box(extents=(0.8, 0.5, 0.4)).subdivide().subdivide()
    box.unmerge_vertices()
    box.visual = TextureVisuals(uv=np.full((len(box.vertices), 2), 0.5), material=PBRMaterial(baseColorTexture=Image.new('RGB', (64, 64), temnyj), metallicFactor=0.0))
    glb = str(tmp_path / 'm.glb')
    box.export(glb)

    def tur(glb_, foto_, yaw, el, px):
        return np.full((px, px, 3), temnyj, np.uint8)

    def proverit(imya, polosy):
        im = Image.new('RGBA', (400, 400), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([40, 100, 360, 300], fill=temnyj + (255,))
        for y0, y1 in polosy:
            d.rectangle([40, y0, 360, y1], fill=seryj + (255,))
        foto = str(tmp_path / f'{imya}.png')
        im.save(foto)
        return K2.vypolnit(glb, foto, str(tmp_path / f'{imya}.glb'), tur=tur, pcc=lambda *a, **k: {})

    r = proverit('yashiki', [(220, 300)])                       # 40 % фото — серые ящики
    assert r['статус'] == K2.C.NE_PROSHLA and 'другого цвета' in r['причина'], r
    assert r['числа']['второй_цвет_фото']['доля'] >= P['pyatno_dolya'] and r['числа']['ΔE'] <= P['de_ok'], r      # главная мерка при этом «сошлась»
    r = proverit('polosy', [(y, y + 3) for y in range(110, 290, 16)])      # блики и жилки: то же количество тонкими полосками
    assert r['статус'] == K2.C.PROSHLA and 'второй_цвет_фото' not in r['числа'], r


def test_predel_svetloty_vyshe_tolko_u_rovnoj_kraski(tmp_path):
    """13.12: ровно-серые товары генератор красил почти чёрными, сдвиг упирался в 18. Ровной краске можно до 40, рисунку (дерево, ткань) — по-прежнему 18."""
    import color_fidelity as CF
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    temnyj, seryj = (30, 30, 30), 110
    box = trimesh.creation.box(extents=(0.8, 0.5, 0.4)).subdivide().subdivide()
    box.unmerge_vertices()
    box.visual = TextureVisuals(uv=np.full((len(box.vertices), 2), 0.5), material=PBRMaterial(baseColorTexture=Image.new('RGB', (64, 64), temnyj), metallicFactor=0.0))
    glb = str(tmp_path / 'm.glb')
    box.export(glb)

    def tur(glb_, foto_, yaw, el, px):                        # «свет тура» отдаёт цвет записанной текстуры как есть
        tex = np.asarray(CF.load_glb(glb_)[3])
        return np.full((px, px, 3), tex[0, 0, :3], np.uint8)

    def proverit(imya, shum):
        rgb = np.full((400, 400), float(seryj)) + np.random.default_rng(0).normal(0, shum, (400, 400))
        alfa = np.zeros((400, 400), np.uint8)
        alfa[100:300, 40:360] = 255
        foto = str(tmp_path / f'{imya}.png')
        Image.fromarray(np.dstack([np.clip(rgb, 0, 255).astype(np.uint8)] * 3 + [alfa]), 'RGBA').save(foto)
        return K2.vypolnit(glb, foto, str(tmp_path / f'{imya}.glb'), tur=tur, pcc=lambda *a, **k: {})

    r = proverit('rovnaya', 0.0)
    assert r['числа']['выровнено'] and r['статус'] == K2.C.PROSHLA and r['числа']['сдвиг'][0] > P['sdvig_l'], r
    vverh = {**P, 'sdvig_l_vverh': P['sdvig_l_rovnaya']}       # осветлить можно сильнее, затемнить — нет
    assert np.allclose(K2.ogranichit(np.array([50.0, 0.0, 0.0]), vverh), [P['sdvig_l_rovnaya'], 0, 0])
    assert np.allclose(K2.ogranichit(np.array([-50.0, 0.0, 0.0]), vverh), [-P['sdvig_l'], 0, 0])
    r = proverit('risunok', 14.0)
    assert not r['числа']['выровнено'] and r['статус'] == K2.C.NE_PROSHLA and r['числа']['сдвиг'][0] <= P['sdvig_l'], r


def test_myagkij_kraj_ves_sdviga():
    """Z116 (директор 25.12): полный сдвиг внутри ab_in, плавно до 0 к ab_kraj; другая светлота (щели, ножки) — 0, как раньше."""
    c = np.array([70.0, -17.0, 45.0])
    lab = np.array([[70, -17, 45], [70, -13, 38], [70, -13, 36], [70, -17, 29], [70, -17, 25], [40, -17, 45], [70, -17, 40]], float)
    w = K2.ves_sdviga(lab, c, P)
    assert w[0] == 1.0 and w[6] == 1.0 and w[3] == 0.0 and w[4] == 0.0 and w[5] == 0.0, w
    assert 0.7 < w[2] < 0.8 and w[1] > w[2], w                 # остров дивана 947901: цветность дальше на 9,8 при той же светлоте — сдвиг около 0,77 (в тесте ниже остров 9,5 после округления в RGB)


def test_myagkij_kraj_net_ostrovov_posle_sdviga(tmp_path):
    """Z116, диван 947901: острова той же светлоты чуть дальше ab_in по цветности жёсткая граница не сдвигала — материал затемнили, острова стали светлыми пятнами.
    Через весь шаг: доля «того же оттенка, получил меньше половины сдвига» ≈ 0; тёмная щель — не тронута."""
    import color_fidelity as CF
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial

    def rgb(lab):
        return tuple(int(x) for x in np.round(CF.lab_to_rgb(np.array([lab], float))[0][0]))

    glavnyj, ostrov, shchel, cel = rgb([70, -17, 45]), rgb([70, -13, 37]), rgb([20, 0, 0]), rgb([55, -9, 33])
    tex = np.zeros((64, 64, 3), np.uint8)
    tex[:] = glavnyj
    tex[8:24, 40:56] = ostrov                                  # острова — 6 % картинки, вне точки, по которой меряется материал
    tex[40:44, 40:60] = shchel
    box = trimesh.creation.box(extents=(0.8, 0.5, 0.4)).subdivide().subdivide()
    box.unmerge_vertices()
    box.visual = TextureVisuals(uv=np.tile([0.2, 0.5], (len(box.vertices), 1)), material=PBRMaterial(baseColorTexture=Image.fromarray(tex), metallicFactor=0.0))
    glb, foto = str(tmp_path / 'm.glb'), str(tmp_path / 'f.png')
    box.export(glb)
    alfa = np.zeros((400, 400), np.uint8)
    alfa[100:300, 40:360] = 255
    Image.fromarray(np.dstack([np.full((400, 400, 3), cel, np.uint8), alfa]), 'RGBA').save(foto)

    def tur(glb_, foto_, yaw, el, px):                        # «свет тура» отдаёт цвет главного материала записанной текстуры
        t = np.asarray(CF.load_glb(glb_)[3])
        return np.full((px, px, 3), t[32, 12, :3], np.uint8)

    r = K2.vypolnit(glb, foto, str(tmp_path / 'a.glb'), tur=tur, pcc=lambda *a, **k: {})
    sdvig = np.array(r['числа']['сдвиг'], float)
    assert sdvig[0] < -8, r                                    # материал заметно затемнён — иначе тест ничего не проверяет
    do = CF.rgb_to_lab(tex).astype(float)
    posle_rgb = np.asarray(CF.load_glb(str(tmp_path / 'a.glb'))[3])[..., :3]
    posle = CF.rgb_to_lab(posle_rgb).astype(float)
    c = do[32, 12]
    assert K2.netronutye_ostrova(do, posle, c, sdvig, P) < 0.01, K2.netronutye_ostrova(do, posle, c, sdvig, P)
    assert np.abs(posle[41, 50] - do[41, 50]).max() < 2.0, (do[41, 50], posle[41, 50])      # тёмная щель — как была
    zhestko = do.copy()                                        # контроль мерки: жёсткая граница оставила бы острова целиком
    zhestko[K2.v_materiale(do, c, P)] += sdvig
    assert K2.netronutye_ostrova(do, zhestko, c, sdvig, P) > 0.05          # острова — 6 % «того же оттенка»
