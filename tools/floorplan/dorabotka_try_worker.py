#!/usr/bin/env python3
"""«Поправить рамкой» на /try — воркер: запрос → вход модели → ответ → слияние кодом → мебель и 3D вне зоны → журнал → версия «после» (Z44 К5; план
`T-20261217-z44-plan/plan.md` v3 §§ 4–7, 12; владелец TG 6416, 6496). Соседний с этажным `dorabotka_worker.py` (его не трогает), модель зовёт ТЕМ ЖЕ вызовом
(`opus_agent.one`, подписка, перебор учёток).

ВЫКЛЮЧЕН по умолчанию: без `TRIAL_DORABOTKA=1` `vklyucheno()` ложно, и вызывающий цикл не берёт запросов `kind=oblast`.

Что делает `sdelat(z, R, sreda, …)` (всё, кроме сети и модели, — подменяемо для тестов):
  1. вход модели — 8 пунктов (§ 3): лист без пометок; лист с пурпурными рамками; рисунок плана в метрах с id и рамками; план ПОКАЗАННОЙ версии (с правками людей);
     список рамок; `v_oblasti` (считает код ДО модели); комментария нет (владелец, TG 6550: человек только обводит); история (до `istoriya_max` принятых доработок + элементы, исправленные людьми и прошлыми
     доработками). Промпт — активный Opus с разделом «0. Режим доработки» из `prompty/opus-edit/rezhim-oblast.md` (`sobrat_prompt_oblast`);
  2. ответ → `dorabotka_sliyanie.slit` (К1): вне зоны — база байт в байт; точка вне рамки, ушедшая от базы больше N, — ОТКАЗ (`otkaz`, см. rules/dorabotka-try.json);
  3. `sborka_result` → `sborka_tur` → `dorabotka_storozh.perenesti/proverit` (К2): комнаты вне зоны — байты прежней версии;
  4. журнал (К3) пишется ДО публикации, и принятая, и сбойная правка; не записался — версии нет;
  5. любой красный шаг — `Otkaz(prichina, kod)`: версии нет, причина человеку. «Позже» (окно лимита занято, нет входа) — `Pozzhe`: до модели не дошло, журнал не пишется,
     попытка не списывается. Публикацию версии и список «Принять / Вернуть» делает сайт (К4) — здесь только результат.
Числа — rules/dorabotka-try.json, rules/dorabotka-sliyanie.json и lib/trial/dorabotka.json (один источник каждое)."""
import copy
import hashlib
import io
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dorabotka_core as C  # noqa: E402
import dorabotka_sliyanie as S  # noqa: E402
import dorabotka_zhurnal as Z  # noqa: E402

RULES_PATH = HERE / 'rules' / 'dorabotka-try.json'
SITE_CFG_PATH = HERE.parent.parent / 'lib' / 'trial' / 'dorabotka.json'
REZHIM_PATH = HERE / 'prompty' / 'opus-edit' / 'rezhim-oblast.md'
OBYAZATELNO_REZHIM = ('## 0. Режим доработки (читать первым)', 'пурпурными рамками', '`v_oblasti`', 'замечено вне области',
                      'Ничего не спрашивай и ничего не проси у человека')
VIDY = C.VIDY


class Pozzhe(Exception):
    """Сейчас нельзя (окно лимита занято, нет входа): запрос вернуть в очередь, попытку не списывать."""


class Otkaz(Exception):
    """Версии не будет. `prichina` — человеку, простыми словами; `kod`: 'otkaz' (ответ не годится) | 'sbor' (сборка, журнал, окружение)."""

    def __init__(self, prichina, kod='otkaz'):
        super().__init__(prichina)
        self.prichina = prichina
        self.kod = kod


def log(msg):
    print('[dorabotka-try] %s' % msg, flush=True)


def vklyucheno(env=os.environ):
    return env.get('TRIAL_DORABOTKA') == '1'


def pravila(put=RULES_PATH):
    d = json.loads(Path(put).read_text(encoding='utf-8'))
    if d.get('vne_bolshe_N') not in ('otkaz', 'otvet', 'baza'):
        raise Otkaz('vne_bolshe_N в rules/dorabotka-try.json: otkaz, otvet или baza', 'sbor')
    return d


def sajt(put=SITE_CFG_PATH):
    return json.loads(Path(put).read_text(encoding='utf-8'))


# ── промпт ───────────────────────────────────────────────────────────────────────────────────────────────

def sobrat_prompt_oblast(katalog=None, rezhim=REZHIM_PATH):
    """→ (текст, мета). Активный промпт Opus (версия и sha256 — из `AKTIVNYE.json`, файл сверяется с sha256) без своего раздела «0.» + раздел «0. Режим доработки»
    из `rezhim-oblast.md` + разделы 1–8 активного промпта без единого изменения. Мета идёт в журнал: версия и sha основного промпта, md5 режима."""
    import prompty_aktivnye as PA
    osnova = PA.bajty('opus', katalog=katalog).decode('utf-8')
    i = osnova.find('\n## 1.')
    if i < 0:
        raise ValueError('в активном промпте Opus нет раздела «## 1.» — правка рамкой не собирается')
    shapka = '\n\n'.join(osnova[:i].strip('\n').split('\n\n')[:2])
    rb = Path(rezhim).read_bytes()
    rt = rb.decode('utf-8')
    net = [s for s in OBYAZATELNO_REZHIM if s not in rt]
    if net:
        raise ValueError('в rezhim-oblast.md нет обязательного: %s' % '; '.join(net))
    a = PA.aktivnye(katalog)['opus']
    meta = {'prompt_osnova_versiya': a['versiya'], 'prompt_osnova_sha256': a['sha256'], 'prompt_rezhim_md5': hashlib.md5(rb).hexdigest()}
    return shapka + '\n\n' + rt.strip('\n') + '\n' + osnova[i:], meta


# ── рамки и картинки ─────────────────────────────────────────────────────────────────────────────────────

def _rect(o):
    m = o['oblast_m']
    return [m['x1'], m['y1'], m['x2'], m['y2']]


def ramki_dlya_modeli(plan, oblasti):
    """Список рамок для модели и журнала: {n, uroven, oblast_m: [x1,y1,x2,y2] | 'ves_plan', oblast_px: [..] | None}. Пиксели — приблизительны (аффинная привязка по стенам);
    нет px у стен — None (на фото рамки не будет, на рисунке плана рамка точная)."""
    out = []
    for o in oblasti:
        ves = o.get('oblast_m') == 'ves_plan'
        uroven = C.uroven_ramki(plan, o.get('uroven'))
        px = None
        if not ves:
            try:
                px = C.ramka_px(plan, o['oblast_m'], uroven)
            except C.PlanError:
                px = None
        out.append({'n': o['n'], 'uroven': uroven, 'oblast_m': 'ves_plan' if ves else _rect(o), 'oblast_px': px})
    return out


def _shrift(razmer):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=max(10, int(razmer)))
    except TypeError:
        return ImageFont.load_default()


def kartinki_lista(foto, plan, ramki, R):
    """→ (лист для модели байтами, копия с пурпурными рамками и номерами | None). Размер листа = plan.image_px (на него завязаны px_from/px_to);
    лист — тем же `uvelich.for_model`, что при первом чтении."""
    from PIL import Image, ImageDraw
    import uvelich as UV
    im = Image.open(io.BytesIO(foto))
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        im = Image.alpha_composite(Image.new('RGBA', im.size, (255, 255, 255, 255)), im)
    data, _meta = UV.for_model(im.convert('RGB'))
    got = Image.open(io.BytesIO(data))
    nado = tuple(plan.get('image_px') or got.size)
    if got.size != nado:
        got = got.convert('RGB').resize(nado, Image.LANCZOS)
        data = UV.jpeg_bytes(got)
    s = got.convert('RGB')
    risovali = False
    d = ImageDraw.Draw(s)
    tol = max(R['ramka_tolshina_min_px'], max(s.size) // R['ramka_tolshina_delitel'])
    f = _shrift(max(s.size) // 50)
    for r in ramki:
        if r['oblast_px']:
            x1, y1, x2, y2 = r['oblast_px']
            d.rectangle([x1, y1, x2, y2], outline=tuple(R['ramka_cvet']), width=tol)
            d.text((x1 + tol + 2, y1 + tol + 2), str(r['n']), fill=tuple(R['ramka_cvet']), font=f)
            risovali = True
    return data, (UV.jpeg_bytes(s) if risovali else None)


def _tochki_urovnya(lv):
    for w in lv.get('walls') or []:
        for k in ('from', 'to'):
            if C._pt(w.get(k)):
                yield w[k]
    for r in lv.get('rooms') or []:
        for q in r.get('polygon') or []:
            if C._pt(q):
                yield q
    for fu in lv.get('furniture') or []:
        if C._pt(fu.get('center')):
            yield fu['center']


def risunok_plana(plan, ramki, R):
    """Рисунок текущего плана в метрах: подписаны id стен, проёмов, комнат, мебели; нарисованы те же рамки с теми же номерами (здесь границы рамок точные).
    → [(id этажа, PNG байтами)] — по одному на этаж, где есть рамка (или на каждый этаж при 'ves_plan')."""
    from PIL import Image, ImageDraw
    ves = any(r['oblast_m'] == 'ves_plan' for r in ramki)
    out = []
    for lv in plan.get('levels') or []:
        moi = [r for r in ramki if r['uroven'] == lv['id']]
        if not (ves or moi):
            continue
        pts = list(_tochki_urovnya(lv))
        for r in moi:
            if r['oblast_m'] != 'ves_plan':
                a, b, c, d_ = r['oblast_m']
                pts += [[a, b], [c, d_]]
        if not pts:
            continue
        x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
        w, h = max(p[0] for p in pts) - x0, max(p[1] for p in pts) - y0
        pad, side = R['risunok_otstup_px'], R['risunok_storona_px']
        k = (side - 2 * pad) / max(w, h, 1e-6)
        W, H = int(w * k + 2 * pad), int(h * k + 2 * pad)

        def px(p):
            return (pad + (p[0] - x0) * k, pad + (p[1] - y0) * k)
        im = Image.new('RGB', (W, H), (255, 255, 255))
        dr = ImageDraw.Draw(im)
        f = _shrift(max(12, side // 90))
        for r in lv.get('rooms') or []:
            pg = [px(q) for q in r.get('polygon') or [] if C._pt(q)]
            if len(pg) >= 3:
                dr.polygon(pg, fill=(236, 242, 250), outline=(150, 170, 200))
                cx, cy = sum(p[0] for p in pg) / len(pg), sum(p[1] for p in pg) / len(pg)
                dr.text((cx, cy), '%s %s' % (r.get('id'), r.get('name') or ''), fill=(30, 90, 160), font=f, anchor='mm')
        walls = {w_['id']: w_ for w_ in lv.get('walls') or [] if 'id' in w_}
        for w_ in walls.values():
            if C._pt(w_.get('from')) and C._pt(w_.get('to')):
                a, b = px(w_['from']), px(w_['to'])
                dr.line([a, b], fill=(40, 40, 40), width=4 if w_.get('kind') == 'exterior' else 2)
                dr.text(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), str(w_['id']), fill=(0, 120, 0), font=f, anchor='mm')
        for o in lv.get('openings') or []:
            os_ = C._os_proema(o, walls)
            if os_:
                a, b = px(os_[0]), px(os_[1])
                dr.line([a, b], fill=(220, 120, 0), width=6)
                dr.text(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 10), str(o.get('id')), fill=(200, 90, 0), font=f, anchor='mm')
        for fu in lv.get('furniture') or []:
            if C._pt(fu.get('center')):
                c = px(fu['center'])
                dr.ellipse([c[0] - 4, c[1] - 4, c[0] + 4, c[1] + 4], outline=(120, 0, 120))
                dr.text((c[0] + 6, c[1]), str(fu.get('id')), fill=(120, 0, 120), font=f, anchor='lm')
        for r in moi:
            if r['oblast_m'] == 'ves_plan':
                dr.rectangle([1, 1, W - 2, H - 2], outline=tuple(R['ramka_cvet']), width=5)
                dr.text((8, 8), str(r['n']), fill=tuple(R['ramka_cvet']), font=f)
            else:
                a, b, c, d_ = r['oblast_m']
                p1, p2 = px([a, b]), px([c, d_])
                dr.rectangle([min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1])], outline=tuple(R['ramka_cvet']), width=5)
                dr.text((min(p1[0], p2[0]) + 7, min(p1[1], p2[1]) + 7), str(r['n']), fill=tuple(R['ramka_cvet']), font=f)
        buf = io.BytesIO()
        im.save(buf, 'PNG')
        out.append((lv['id'], buf.getvalue()))
    return out


# ── история и вход модели ────────────────────────────────────────────────────────────────────────────────

def izmenennye_id(a, b):
    """id элементов, чьё содержимое в планах a и b различается (есть только в одном — тоже). {id этажа: {вид: [id…]}}, только непустое."""
    out = {}
    la, lb = {lv['id']: lv for lv in a.get('levels') or []}, {lv['id']: lv for lv in b.get('levels') or []}
    for lid in sorted(set(la) | set(lb)):
        for vid in VIDY:
            ea = {e['id']: e for e in (la.get(lid) or {}).get(vid) or [] if isinstance(e, dict) and 'id' in e}
            eb = {e['id']: e for e in (lb.get(lid) or {}).get(vid) or [] if isinstance(e, dict) and 'id' in e}
            ids = sorted(i for i in set(ea) | set(eb) if ea.get(i) != eb.get(i))
            if ids:
                out.setdefault(lid, {})[vid] = ids
    return out


def istoriya_dlya_modeli(zapisi, lyudi, R):
    """`zapisi` — принятые доработки задания по порядку {nomer, ramki, vektor_do, vektor_posle}; `lyudi` — {id этажа: {вид: [id]}} элементов, исправленных людьми
    руками. → {'dorabotki': [последние istoriya_max: номер, рамки, что изменено], 'ispravleno_lyudmi': …, 'ispravleno_dorabotkami': {id этажа: {вид: [id]}}}."""
    posl = list(zapisi)[-R['istoriya_max']:]
    vse = {}
    for z in zapisi:
        for lid, d in izmenennye_id(z['vektor_do'], z['vektor_posle']).items():
            for vid, ids in d.items():
                vse.setdefault(lid, {}).setdefault(vid, set()).update(ids)
    return {'dorabotki': [{'nomer': z['nomer'], 'ramki': z.get('ramki'),
                           'izmeneno': izmenennye_id(z['vektor_do'], z['vektor_posle'])} for z in posl],
            'ispravleno_lyudmi': lyudi or {},
            'ispravleno_dorabotkami': {lid: {vid: sorted(ids) for vid, ids in d.items()} for lid, d in vse.items()}}


def zadanie_modeli(prompt, plan, ramki, v_oblasti, istoriya, kartinki_n):
    """Текст входа модели: промпт ({W}/{H} — размер листа) + данные доработки. Картинки идут отдельно, порядок — как перечислен ниже.
    Текста человека нет (владелец, TG 6550): комментарий не принимается и не подставляется; раздел 0 v2 о комментарии не говорит."""
    W, H = plan.get('image_px') or (0, 0)
    j = lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':'))  # noqa: E731
    return (prompt.replace('{W}', str(W)).replace('{H}', str(H)) + '\n\n## Данные доработки\n\n'
            'Изображения по порядку: %s.\n\n'
            'Рамки (JSON): %s\n\n'
            'v_oblasti — id элементов, которые можно менять (JSON): %s\n\n'
            'История (JSON): %s\n\n'
            'Текущий план:\n```json\n%s\n```\n' % (kartinki_n, j(ramki), j(v_oblasti), j(istoriya), j(plan)))


# ── вызов модели ─────────────────────────────────────────────────────────────────────────────────────────

def sprosit_opus(vdir, tekst, img, dop, R):
    """Тот же вызов, что у /try: `opus_agent.one` (подписка, перебор учёток). Окно лимита не ждём — запрос уходит «позже». `dop` — [(подпись, байты)] картинок после листа."""
    import opus_agent as AG
    vdir = Path(vdir)
    vdir.mkdir(parents=True, exist_ok=True)
    AG.set_effort(R['usilie'])
    AG.A, AG.OUT = str(vdir / 'vetka-a'), str(vdir)
    AG.TIMEOUT = int(R['srok_popytki_s'])

    def ne_zhdat(_s):
        raise AG.AgentStop('пятичасовое окно лимита занято')
    AG.sleep = ne_zhdat
    os.makedirs(AG.A, exist_ok=True)
    try:
        AG.preflight(str(vdir), R['usilie'])
    except AG.AgentStop as e:
        raise Pozzhe(str(e))
    AG.KUSKI.pop(AG.sha(img), None)
    if dop:
        AG.KUSKI[AG.sha(img)] = {'pripiska': '', 'kuski': [
            {'podpis': p, 'data': b, 'box': None, 'dolya': None, 'k': 1.0, 'razmer': None, 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b)}
            for p, b in dop]}
    if not AG.one('dorabotka', 'opus', tekst, img):
        stroki = (vdir / 'vetka-a' / 'calls.jsonl').read_text(encoding='utf-8').splitlines()
        last = json.loads(stroki[-1]) if stroki else {}
        raise (Pozzhe if last.get('stop') else Otkaz)(last.get('error') or 'вызов не удался')
    return (vdir / 'vetka-a' / 'raw' / 'opus' / 'dorabotka.txt').read_text(encoding='utf-8')


# ── слияние с режимом otkaz ──────────────────────────────────────────────────────────────────────────────

def slit_s_rezhimom(baza, otvet, oblasti, R, nazvano=()):
    """→ (itog, otchet) К1. Режим `vne_bolshe_N` из rules/dorabotka-try.json: otvet|baza — как в К1; otkaz — слияние дважды (otvet и baza), и если итоги различны,
    значит точка элемента зоны вне рамки ушла от базы больше N (и в otvet её оставили): `Otkaz`. Ответ разбирается один раз."""
    if isinstance(otvet, str):
        try:
            otvet = C.extract_json(otvet)
        except C.PlanError as e:
            raise Otkaz('ответ не разобрать: %s' % e)
    try:
        if R['vne_bolshe_N'] != 'otkaz':
            return S.slit(baza, otvet, oblasti, {'vne_bolshe_N': R['vne_bolshe_N']}, nazvano)
        itog, ot = S.slit(baza, copy.deepcopy(otvet), oblasti, {'vne_bolshe_N': 'otvet'}, nazvano)
        itog_b, _ = S.slit(baza, copy.deepcopy(otvet), oblasti, {'vne_bolshe_N': 'baza'}, nazvano)
    except S.Otkaz as e:
        raise Otkaz(e.prichina)
    if json.dumps(itog, sort_keys=True) != json.dumps(itog_b, sort_keys=True):
        ot['vne_bolshe_N'] = 'otkaz'
        raise Otkaz('система сдвинула линии за пределами выделенного — правка не принята, версия осталась прежней')
    return itog, ot


# ── мебель и 3D вне зоны ─────────────────────────────────────────────────────────────────────────────────

def komnaty_vne(bundle_staryj, komnaty_novye, plan, zona):
    """{id комнаты тура в новой версии: id в прежней} для комнат ВНЕ зоны. Комната тура — пара (панель `p<i>`, `src_id` = id комнаты плана этажа i); `komnaty_novye` —
    [{'panel', 'src_id', 'id'}] новой версии. Комната вне зоны, которой нет в прежней версии, в карту не попадает (К2 тогда соберёт её заново)."""
    levels = plan['levels']
    staryj = {}
    for p in (bundle_staryj.get('trial') or {}).get('panels') or []:
        for r in p.get('rooms') or []:
            staryj[(str(p['id']), r.get('src_id'))] = r['id']
    out = {}
    for k in komnaty_novye:
        pid = str(k['panel'])
        i = int(pid[1:]) if pid[:1] == 'p' and pid[1:].isdigit() else -1
        if not 0 <= i < len(levels):
            continue
        if k['src_id'] in (zona.get(levels[i]['id']) or {}).get('rooms', ()):
            continue
        old = staryj.get((pid, k['src_id']))
        if old is not None:
            out[k['id']] = old
    return out


# ── журнал ───────────────────────────────────────────────────────────────────────────────────────────────

def proverit_zhurnal(papka_zadaniya):
    """До вызова модели: папка задания на томе сайта есть и в неё можно писать. Нет — запрос не идёт (условие владельца: не записывается журнал — нет правки)."""
    import tempfile
    p = Path(papka_zadaniya)
    if not p.is_dir():
        raise Otkaz('журнал правки недоступен: нет папки задания', 'sbor')
    try:
        (p / Z.PAPKA).mkdir(exist_ok=True)
        with tempfile.TemporaryFile(dir=str(p / Z.PAPKA)):
            pass
    except OSError as e:
        raise Otkaz('журнал правки недоступен: %s' % e, 'sbor')


def _zhurnal(sreda, nomer, chasti):
    try:
        return (sreda.get('zhurnal') or Z.zapisat)(sreda['papka_zadaniya'], nomer, chasti)
    except Z.ZhurnalOshibka as e:
        raise Otkaz('журнал правки не записан: %s' % e, 'sbor')


# ── одно задание ─────────────────────────────────────────────────────────────────────────────────────────

def proverit_zapros(z, S_cfg):
    oblasti = z.get('oblasti')
    if not isinstance(oblasti, list) or not 1 <= len(oblasti) <= S_cfg['ramok_max']:
        raise Otkaz('рамок должно быть от 1 до %d' % S_cfg['ramok_max'], 'sbor')
    return oblasti                                                      # текста человека нет (TG 6550): `z['tekst']`, если придёт, игнорируется


def sdelat(z, R, sreda, chitat=None, sborka_result=None, komnaty_novye=None, sborka_tur=None, sajt_cfg=None, katalog=None):
    """Один запрос → {'plan', 'result', 'tur', 'otchet', 'zhurnal', 'nomer', 'zametki', 'sek'} или `Pozzhe` / `Otkaz`.
    z: {'nomer', 'oblasti': [{n, uroven, oblast_m: {x1,y1,x2,y2} | 'ves_plan'}], 'request_id'?}; комментария нет (владелец, TG 6550).
    sreda: {'plan_baza' — план ПОКАЗАННОЙ версии, 'foto' — байты листа, 'bundle_baza' — тур показанной версии | None, 'istoriya' — принятые доработки, 'lyudi' — id,
            исправленные людьми, 'papka_zadaniya', 'vdir' — рабочая папка вызова модели, 'zhurnal' — подмена записи (тесты)}.
    chitat(vdir, zapros, img, dop) → сырой ответ; sborka_result(plan) → result; komnaty_novye(result, plan) → [{'panel','src_id','id'}];
    sborka_tur(result, plan, bundle_baza, vne) → тур новой версии. Подмены нужны тестам и сухой пробе; без них — боевая цепочка (`_boevye`)."""
    t0 = time.time()
    SC = sajt_cfg or sajt()
    oblasti = proverit_zapros(z, SC)
    nomer = z['nomer']
    baza = sreda['plan_baza']
    proverit_zhurnal(sreda['papka_zadaniya'])
    lim = S.zagruzit_lim()
    try:
        v_obl = S.v_oblasti(baza, oblasti, lim)                       # ДО модели: что разрешено менять
    except S.Otkaz as e:
        raise Otkaz(e.prichina)
    ramki = ramki_dlya_modeli(baza, oblasti)
    hist = istoriya_dlya_modeli(sreda.get('istoriya') or [], sreda.get('lyudi'), R)
    prompt, pmeta = sobrat_prompt_oblast(katalog)
    img, s_ramkami = kartinki_lista(sreda['foto'], baza, ramki, R)
    dop, nazv = [], ['лист без пометок']
    if s_ramkami:
        dop.append(('Тот же лист: места доработки обведены пурпурными рамками с номерами (положение приблизительное).', s_ramkami))
        nazv.append('тот же лист с пурпурными рамками')
    for lid, png in risunok_plana(baza, ramki, R):
        dop.append(('Рисунок текущего плана в метрах, этаж %s: подписаны id; те же рамки с теми же номерами (границы точные).' % lid, png))
        nazv.append('рисунок плана этажа %s с id и рамками' % lid)
    zapros = zadanie_modeli(prompt, baza, ramki, v_obl, hist, ', '.join('%d — %s' % (i + 1, n) for i, n in enumerate(nazv)))
    kartinka_dlya_zhurnala = s_ramkami
    boevye = _boevye(R, SC, sreda)
    chitat = chitat or (lambda vdir, zp, im, dp: sprosit_opus(vdir, zp, im, dp, R))
    vdir = sreda.get('vdir') or Path(tempfile.mkdtemp(prefix='dorabotka-try-%02d-' % nomer))
    raw = chitat(vdir, zapros, img, dop)                                # Pozzhe — наружу: журнала нет, попытка цела
    meta = {'vremya': time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()) + ' UTC', 'request_id': z.get('request_id'), 'nomer': nomer, 'pravok_iz': SC['pravok_max'],
            'ramok': len(oblasti), 'v_oblasti': len(v_obl), 'vne_bolshe_N': R['vne_bolshe_N'], **pmeta}
    itog = otchet = result = tur = None
    prichina, kod = None, 'otkaz'
    try:
        itog, otchet = slit_s_rezhimom(baza, raw, oblasti, R)
        if not otchet.get('hash_vne_ok'):
            raise Otkaz('хеш вне рамок не сошёлся — слияние сломано, версия не публикуется', 'sbor')
        result, tur = _sobrat_versiyu(itog, otchet, baza, sreda, R, sborka_result or boevye['result'], komnaty_novye or boevye['komnaty'],
                                      sborka_tur or boevye['tur'])
    except Otkaz as e:
        prichina, kod = e.prichina, e.kod
    except Exception as e:                                              # noqa: BLE001 — сборка упала: версии нет, причина в журнал
        prichina, kod = 'сборка версии не удалась: %s: %s' % (type(e).__name__, e), 'sbor'
    meta.update({'itog': 'prinyato' if prichina is None else kod, 'prichina': prichina, 'sek': round(time.time() - t0, 1)})
    chasti = {'foto_lista': sreda['foto'], 'vektor_do': baza, 'ramki': ramki, 'kommentarij': None,
              'prompt': {'tekst': zapros, 'kartinka': kartinka_dlya_zhurnala}, 'otvet_modeli': raw,
              'vektor_posle': {'plan': itog if itog is not None else baza, 'otchet': otchet if otchet is not None else {'otkaz': prichina}},
              'meta': meta}
    papka = _zhurnal(sreda, nomer, chasti)                              # ДО публикации; не записался — версии нет
    if prichina is not None:
        raise Otkaz(prichina, kod)
    notes = (itog.get('meta') or {}).get('notes') if isinstance(itog.get('meta'), dict) else None
    return {'nomer': nomer, 'plan': itog, 'result': result, 'tur': tur, 'otchet': otchet, 'zhurnal': str(papka), 'zametki': str(notes or '')[:4000],
            'sek': meta['sek']}


def _sobrat_versiyu(itog, otchet, baza, sreda, R, sborka_result, komnaty_novye, sborka_tur):
    result = sborka_result(itog)
    bundle = sreda.get('bundle_baza')
    if not bundle:
        return result, None
    zona = otchet['zona']
    vne = komnaty_vne(bundle, komnaty_novye(result, itog), itog, zona)
    import dorabotka_storozh as DS
    try:
        tur = sborka_tur(result, itog, bundle, vne)
        if vne:
            DS.perenesti(bundle, tur, vne)
            bad = DS.proverit(bundle, tur, vne)
            if bad:
                raise Otkaz('3D вне выделенного изменилось (%d нарушений) — версия не публикуется' % len(bad), 'sbor')
    except DS.OtkazPerenosa as e:
        raise Otkaz('3D вне выделенного перенести не вышло: %s' % e.prichina, 'sbor')
    return result, tur


def _boevye(R, SC, sreda):
    """Боевая цепочка сборки (на DEV, в окружении воркера /try): result — `try_etazhi.run_job(phase=build)` на копии рабочей папки задания с планом `plan`;
    тур — `opus_mebel_tur.build(old=…, vne=…)`. Ленивая: тестам и сухой пробе не нужна. НЕ проверена живым запуском (в этой задаче живых вызовов нет)."""
    def result(plan):
        f = sreda.get('sborka_result')
        if f is None:
            raise Otkaz('сборка итога не подключена к воркеру: нет sreda["sborka_result"]', 'sbor')
        return f(plan)

    def komnaty(res, plan):
        import trial_bundle as TB
        data = TB.build(sreda['job_id'], res, walls_only=True)
        return [{'panel': p['id'], 'src_id': r['src_id'], 'id': r['id']} for p in data['trial']['panels'] for r in p['rooms']]

    def tur(res, plan, bundle, vne):
        import opus_mebel_tur as T
        data, _stats = T.build(sreda['job_id'], res, plan, old=bundle, vne=vne or None)
        return data
    return {'result': result, 'komnaty': komnaty, 'tur': tur}
