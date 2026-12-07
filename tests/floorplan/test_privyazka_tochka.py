"""План-точка в КОНЕЧНОМ ответе /try (T-20261207-02; neftekamsk-14887290: 0,012 px/см — план 7×17 px уходил в result.json готовым).
`etazhi/podgonka.py` (tochka_v_rezultate, perepriviazat), `etazhi/rules/privyazka_tochka.json`, `try_etazhi.run_job`. Без сети и моделей (CI, job planner).
  • точка = И короткая длинная сторона, И малая доля ОБЛАСТИ ЧЕРТЕЖА; маленький верный план на большом листе с полями, подписями и соседями проходит (Astra 22);
  • точка → другая привязка (поиск формы `h` / вторая подгонка), нечем — отказ `no_plan`, result.json нет; замер — «не измерено»;
  • −контроли: обычный план проходит как прежде; выключатель `vkl: false` — прежнее поведение (точка уходит в ответ)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tests' / 'floorplan'))
import podgonka as PG  # noqa: E402
import test_podgonka as TP  # noqa: E402
import test_try_etazhi as TE  # noqa: E402
import try_etazhi as te  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402

R = PG.tochka_rules()
POINT = 0.012                                            # px/см живого дефекта


def result_of(s, x0=100.0, y0=80.0, h=None, imageWH=(1200, 900)):
    """result.json (см): одна комната 9 × 6,5 м на листе."""
    sheet = {'x0': x0, 'y0': y0, 'pxPerCm': s, **({'h': h} if h else {})}
    return {'source': {'imageW': imageWH[0], 'imageH': imageWH[1]},
            'panels': [{'id': 'p0', 'sheet': sheet, 'rooms': [{'contour': [[0, 0], [900, 0], [900, 650], [0, 650]]}], 'walls': [], 'openings': []}]}


def big_sheet(tmp_path):
    """лист 2400×2400: поля, строки подписей, соседние квартиры и маленький план 9 × 6,5 м при 0,15 px/см (135 × 98 px) посередине."""
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    rng = np.random.default_rng(1)
    img = np.clip(236 + rng.normal(0, 3, (2400, 2400, 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    ink = (30, 30, 30)
    for y in (200, 260, 2150, 2210):
        cv2.putText(img, 'PLAN ETAZHA  KVARTIRA 65  M 1:100  PRIMECHANIYA', (200, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, ink, 3)
    for x, y in ((250, 500), (1850, 500), (250, 1700), (1850, 1700)):
        cv2.rectangle(img, (x, y), (x + 300, y + 220), ink, 4)
    for (x0, y0, x1, y1) in TP.GRID:
        cv2.rectangle(img, (int(1100 + x0 * 15), int(1150 + y0 * 15)), (int(1100 + x1 * 15), int(1150 + y1 * 15)), ink, 2)
    p = tmp_path / 'big.png'
    cv2.imwrite(str(p), cv2.GaussianBlur(img, (0, 0), 1.0))
    return p


# ── правило ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_porogi_v_json_s_obyasneniem():
    assert R['vkl'] is True and R['min_dlinnaya_storona_px'] == 80 and R['min_dolya_oblasti'] == 0.02
    for k in ('_why', '_why_vkl', '_why_min_dlinnaya_storona_px', '_why_min_dolya_oblasti'):
        assert len(R[k]) > 40, k


def test_nuzhny_oba_priznaka():
    obl = (0.0, 0.0, 700.0, 900.0)
    assert PG.tochka((223.0, 795.0, 230.0, 812.0), obl, R)                      # живой случай: 7 × 17 px
    assert PG.tochka((0.0, 0.0, 135.0, 98.0), (0.0, 0.0, 5000.0, 5000.0), R) is None      # доля мала, но план читаемый
    assert PG.tochka((0.0, 0.0, 70.0, 60.0), (0.0, 0.0, 300.0, 250.0), R) is None         # сторона мала, но это заметная часть чертежа


def test_malenkij_vernyj_plan_na_bolshom_liste_prohodit(tmp_path):
    p = big_sheet(tmp_path)
    res = result_of(0.15, 1100.0, 1150.0, imageWH=(2400, 2400))
    r = PG.ramka_rezultata(res)
    assert PG._ploshchad(r) / (2400 * 2400) < 0.05                              # по доле всего листа (5 %) его бы отвергли
    assert PG.tochka_v_rezultate(res, p) is None
    assert PG.perepriviazat(res, TP.plan(), TP.fit_of(0.15, [1100.0, 1150.0]), p) is None
    assert res['panels'][0]['sheet'] == {'x0': 1100.0, 'y0': 1150.0, 'pxPerCm': 0.15}


def test_tochka_na_tom_zhe_bolshom_liste(tmp_path):
    v = PG.tochka_v_rezultate(result_of(POINT, 1100.0, 1150.0, imageWH=(2400, 2400)), big_sheet(tmp_path))
    assert v and v['plan_px'] == [10.8, 7.8] and 'план на листе' in v['prichina']


def test_bez_ramki_lista_i_bez_kartinki(tmp_path):
    res = result_of(POINT)
    assert PG.tochka_v_rezultate(res, tmp_path / 'net.png')                     # листа нет — область = весь лист из ответа
    del res['panels'][0]['sheet']
    assert PG.tochka_v_rezultate(res, tmp_path / 'net.png') is None


def test_poisk_formy_daet_ramku_vmesto_tochki(tmp_path):
    p = TP.sheet_png(tmp_path)
    res = result_of(POINT, h=[0.9, 0, 150.0, 0, 0.9, 100.0, 0, 0, 1])
    assert PG.tochka_v_rezultate(res, p) is None and PG.tochka_v_rezultate(res, p, po_h=False)
    assert PG.perepriviazat(res, TP.plan(), None, p) == 'поиск формы'
    sh = res['panels'][0]['sheet']
    assert (sh['x0'], sh['y0'], sh['pxPerCm']) == (150.0, 100.0, 0.9) and sh['h'][0] == 0.9
    assert PG.tochka_v_rezultate(res, p, po_h=False) is None


def test_nechem_perepriviazat_ramka_kak_byla(tmp_path):
    res = result_of(POINT)
    assert PG.perepriviazat(res, TP.plan(), TP.fit_of(POINT), tmp_path / 'net.png') is None
    assert res['panels'][0]['sheet']['pxPerCm'] == POINT


def test_zamer_ne_izmeren_ne_voskreshaetsya_iz_walls_csv(tmp_path):
    csv = tmp_path / 'walls.csv'
    csv.write_text('стена,длина_px,доля_на_чернилах,класс,между_гранями\nw1,10,1.0,на линии,\n', encoding='utf-8')
    ov = {'overlay_status': 'не легло', 'на_линии': None, 'ne_izmereno': 'привязка вырождена'}
    m = VT.mesto(ov, csv, po_granyam=True)
    assert m['na_linii'] is None and m['status'] == 'не легло' and 'na_linii_po_granyam' not in m
    with pytest.raises(ValueError):
        VT.mesto(ov, csv, strogo=True)


# ── конечный ответ задания ────────────────────────────────────────────────────────────────────────────────────

def chain_with_fit(tmp, fit, plan=None):
    ch = TE.fake_chain(tmp, plan=plan or TE.PLAN)
    inner = ch['agent']
    seen = {}

    def agent(ctx):
        rc = inner(ctx)
        (ctx.opus / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
        (ctx.opus / 'overlay.json').write_text(json.dumps({'overlay_status': 'не легло', 'на_линии': 1.0, 'на_линии_по_граням': 1.0, 'покрыто': 0.013}), encoding='utf-8')
        from PIL import Image
        Image.new('RGB', (400, 374), (10, 10, 10)).save(ctx.opus / 'overlay' / 'overlay.png')
        seen['opus'] = ctx.opus
        return rc
    return dict(ch, agent=agent), seen


def run(tmp_path, sheet, monkeypatch, fit, plan=None):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = TE.job_args(tmp_path, sheet)
    ch, seen = chain_with_fit(tmp_path, fit, plan)
    rc = te.run_job(a, ch)
    return rc, Path(a.workdir), seen['opus']


sheet = TE.sheet                                          # лист 400×300 с двумя линиями (фикстура)
BAD = {'shift_px': [200, 150], 'scale_px_per_unit_cm': POINT}


def test_itog_tochka_ne_otdayotsya_gotovoj(tmp_path, sheet, monkeypatch):
    from PIL import Image
    rc, wd, opus = run(tmp_path, sheet, monkeypatch, BAD)
    assert rc == 3 and not (wd / 'result.json').exists()
    err = json.loads((wd / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'no_plan' and err['retryable'] is False and 'план не распознан' in err['detail']
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert ov['на_линии'] is None and ov['на_линии_по_граням'] is None and ov['покрыто'] is None and 'не измерено' in ov['ne_izmereno']
    with Image.open(opus / 'overlay' / 'overlay.png') as im:
        assert im.getpixel((399, 70)) == (255, 255, 255) and im.getpixel((399, 100)) == (10, 10, 10)    # переписана только шапка


def test_itog_obychnyj_plan_kak_prezhde(tmp_path, sheet, monkeypatch):
    rc, wd, opus = run(tmp_path, sheet, monkeypatch, {'shift_px': [10, 20], 'scale_px_per_unit_cm': 0.5})
    assert rc == 0 and not (wd / 'error.json').exists()
    assert json.loads((wd / 'result.json').read_text(encoding='utf-8'))['panels'][0]['sheet'] == {'x0': 10, 'y0': 20, 'pxPerCm': 0.5}
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert ov['на_линии'] == 1.0 and 'ne_izmereno' not in ov


def test_vyklyuchatel_vozvrashchaet_prezhnee(tmp_path, sheet, monkeypatch):
    off = tmp_path / 'off.json'
    off.write_text(json.dumps(dict(R, vkl=False)), encoding='utf-8')
    monkeypatch.setattr(PG, 'TOCHKA_PATH', off)
    rc, wd, _opus = run(tmp_path, sheet, monkeypatch, BAD)
    assert rc == 0 and json.loads((wd / 'result.json').read_text(encoding='utf-8'))['panels'][0]['sheet']['pxPerCm'] == POINT


def test_itog_perepriviazan_vtoroj_podgonkoj(tmp_path, monkeypatch):
    p = TP.sheet_png(tmp_path, 'in.png')                  # настоящий чертёж плана при 0,9 px/см, подгонка стянута в точку
    rc, wd, _opus = run(tmp_path, p, monkeypatch, TP.fit_of(POINT, [600.0, 400.0], inl=1.0), plan=TP.plan())
    assert rc == 0, (wd / 'error.json').read_text(encoding='utf-8')
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    sh = res['panels'][0]['sheet']
    assert sh['pxPerCm'] == pytest.approx(0.9, rel=0.05) and sh['x0'] == pytest.approx(150, abs=15) and sh['y0'] == pytest.approx(100, abs=15)
    assert PG.tochka_v_rezultate(res, p) is None and res['source']['preview']['crops'][0]['panel'] == 'p0'
