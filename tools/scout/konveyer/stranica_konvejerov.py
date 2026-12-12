"""Одна страница на все конвейеры (владелец TG 5250): вкладка на конвейер, по каждому товару — фото | крутящаяся исходная 3D-модель | годен / брак и почему. Все модели, и брак.

    python3 -m tools.scout.konveyer.stranica_konvejerov --vyhod <папка> [--bez-szhatiya] [--publikovat] [--sledit МИН --chasov Ч]

Откуда берётся — `konvejery.json` рядом (пути можно с ~ и *):
  progony — папки прогонов с паспортами `<товар>/pasport.json`: итог и причина из паспорта, тот же разбор, что на странице 75;
  modeli  — маски файлов .glb пробных запусков: номер товара берётся из имени файла или папки («112923_1058…»);
  itogi   — файлы .jsonl, строка на товар: {"nomer": "112923:…", "itog": "годен|брак|не проверен", "pochemu": "простыми словами", "glb": путь, "foto": путь};
            решение человека главнее паспорта, по товару действует последняя строка; все поля, кроме nomer, необязательны.
  pereschet — .jsonl пересчёта формы новой проверкой (те же поля; "itog": годна|брак|на глаз): главнее старой проверки из паспорта, решение человека (itogi) главнее обоих.
Источники только читаются. 0 денег, нейросеть не вызывается. Сжатие тяжёлых моделей — под `tools/ops/heavy-slot.sh`.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import kontrakt as K
from . import stranica as S

HERE = os.path.dirname(os.path.abspath(__file__))
NASTROJKA = os.path.join(HERE, 'konvejery.json')
NOMER = re.compile(r'(?<!\d)(\d{4,6})_(\d{10,25})(?!\d)')
VIDY = (('ok', 'ГОДЕН'), ('brak', 'БРАК'), ('?', 'НЕ ПРОВЕРЕН'), ('net', 'НЕТ МОДЕЛИ'))
ITOG_SLOVOM = {'годен': 'ok', 'брак': 'brak'}


def razvernut(maski: list[str] | None) -> list[str]:
    return sorted({p for m in maski or [] for p in glob.glob(os.path.expanduser(m), recursive=True)})


def nomer_iz_puti(put: str) -> str | None:
    m = NOMER.findall(put)
    return f'{m[-1][0]}:{m[-1][1]}' if m else None


def est_model(put: str) -> bool:
    return bool(put) and os.path.isfile(put) and os.path.getsize(put) > 5000


def chitat_itogi(fajly: list[str]) -> dict:
    out = {}
    for put in fajly:
        with open(put, encoding='utf-8') as f:
            for s in f:
                try:
                    z = json.loads(s)
                except ValueError:
                    continue
                if isinstance(z, dict) and z.get('nomer'):
                    out.setdefault(z['nomer'], {}).update({k: v for k, v in z.items() if v})
    return out


def iz_pasportov(progony: list[str], kart: dict) -> dict:
    vse, bitye = S.chitat_progony(progony)
    for p in bitye:
        print('паспорт не читается:', p, flush=True)
    out = {}
    for nomer, spisok in vse.items():
        _, d, _ = S.vybrat_pasport(spisok)
        g, nadpis = S.razobrat(d, (kart.get(nomer) or {}).get('role') or '')
        syraya = next((p for papka, _ in reversed(spisok) if est_model(p := os.path.join(papka, 'glb_syroy.glb'))), '')
        m = S.model_tovara(spisok)
        syraya = syraya or (m[1] if m else '')
        gotovaya = m[1] if m and m[0] == 'glb' and m[1] != syraya else ''
        if g == 'gen' and syraya:
            g, nadpis = 'vrabote', 'Модель есть от прежней попытки, её не проверяли.'
        if g == 'gotovo' or (g in ('zerkalo', 'ne3d') and d['itog']['status'] == 'gotovo'):
            vid, pochemu = 'ok', 'Прошёл проверки программы.' if g == 'gotovo' else nadpis
        elif g in ('forma', 'cvet'):
            vid, pochemu = 'brak', nadpis.removeprefix('Брак: ')
        else:
            vid, pochemu = ('?' if syraya else 'net'), nadpis
        out[nomer] = {'vid': vid, 'pochemu': pochemu[:1].upper() + pochemu[1:], 'model': syraya, 'gotovaya': gotovaya, 'foto': S.foto_tovara(nomer, spisok, None),
                      'gruppa': g}
    return out


def novaya_proverka(t: dict, z: dict) -> None:
    """Пересчёт ФОРМЫ новой проверкой поверх паспорта. «Форма годна» не делает товар годным, если дальше формы он не шёл; брак по цвету пересчёт формы не снимает."""
    itog = str(z.get('itog') or '').strip().lower()
    pochemu = z.get('pochemu') or (S.nadpis_formy(z['kod']) if z.get('kod') else '')
    pochemu = pochemu[:1].upper() + pochemu[1:]
    if itog == 'брак':
        t.update(vid='brak', pochemu=pochemu or 'Форма не как у товара.')
    elif itog in ('годна', 'годен'):
        if t.get('gruppa') in ('forma', 'forma_glaz'):
            t.update(vid='?', pochemu='Форма годна, цвет ещё не проверялся.')
    elif itog == 'на глаз':
        if t.get('gruppa') != 'cvet':
            t.update(vid='?', pochemu='Программа не уверена в форме — нужно посмотреть глазами.' + (f' {pochemu}' if pochemu else ''))
    else:
        return
    t['proverka'] = 'новая'


def tovary_konvejera(k: dict, kart: dict) -> dict:
    """→ {номер: {vid, pochemu, model, gotovaya, foto}} по всем источникам вкладки."""
    out = iz_pasportov(razvernut(k.get('progony')), kart)
    if k.get('pereschet'):
        for t in out.values():
            if t['model']:
                t['proverka'] = 'старая'
        for nomer, z in chitat_itogi(razvernut(k['pereschet'])).items():
            if nomer in out and out[nomer]['model']:
                novaya_proverka(out[nomer], z)
    for put in sorted(razvernut(k.get('modeli')), key=os.path.getmtime):          # свежий файл — поверх старого
        nomer = nomer_iz_puti(put)
        if not nomer or not est_model(put):
            continue
        t = out.setdefault(nomer, {'vid': '?', 'pochemu': 'Ещё не оценена.', 'model': '', 'gotovaya': '', 'foto': None})
        t['model'] = put
        if t['vid'] == 'net':
            t.update(vid='?', pochemu='Ещё не оценена.')
    for nomer, z in chitat_itogi(razvernut(k.get('itogi'))).items():
        t = out.setdefault(nomer, {'vid': '?', 'pochemu': 'Ещё не оценена.', 'model': '', 'gotovaya': '', 'foto': None})
        if est_model(os.path.expanduser(z.get('glb') or '')):
            t['model'] = os.path.expanduser(z['glb'])
        if z.get('foto') and os.path.isfile(os.path.expanduser(z['foto'])):
            t['foto'] = os.path.expanduser(z['foto'])
        if z.get('itog'):
            t['proverka'] = 'глазами'
            t['vid'] = ITOG_SLOVOM.get(z['itog'], '?')
            t['pochemu'] = z.get('pochemu') or ('Принят глазами.' if t['vid'] == 'ok' else 'Причина не записана.')
        elif t['vid'] == 'net' and t['model']:
            t.update(vid='?', pochemu=z.get('pochemu') or 'Ещё не оценена.')
    return out


def model_na_stranitsu(src: str, nomer: str, out: str, kesh: list[str], szhimat: bool) -> str:
    """→ относительный путь копии ≤5 МБ; '' — ещё не сжата или не сжимается."""
    imya = f'{nomer.replace(":", "_", 1)}-{K.sha_fayla(src)[:12]}.glb'
    rel = f'modeli/{imya}'
    dst = os.path.join(out, rel)
    if os.path.exists(dst):
        return rel
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    gotovaya = next((p for d in kesh if os.path.isfile(p := os.path.join(d, imya))), '')
    if gotovaya:
        shutil.copyfile(gotovaya, dst)
        return rel
    if not szhimat and os.path.getsize(src) > S.LIM:
        return ''
    ok, msg = S.legkaya_kopiya(src, dst)
    if not ok:
        print('модель не сжалась до 5 МБ:', src, msg, flush=True)
    return rel if ok else ''


def foto_na_stranitsu(src: str | None, nomer: str, out: str) -> str:
    if not src:
        return ''
    rel = f'foto/{nomer.replace(":", "_", 1)}.jpg'
    os.makedirs(os.path.join(out, 'foto'), exist_ok=True)
    try:
        S.foto_jpg(src, os.path.join(out, rel), 480)
    except OSError as e:
        print('фото не читается:', src, e, flush=True)
        return ''
    return rel


CSS = ('body{font:15px/1.4 system-ui,sans-serif;margin:auto;padding:10px;background:#fafafa;color:#222;max-width:1100px}h1{font-size:21px;margin:4px 0}'
       '.tabs{display:flex;gap:6px;flex-wrap:wrap;position:sticky;top:0;background:#fafafa;padding:8px 0;z-index:2}'
       '.tabs button{font:inherit;min-height:44px;padding:8px 12px;border:1px solid #999;border-radius:8px;background:#eee}.tabs button.on{background:#222;color:#fff}'
       '.sum{font-weight:600;margin:8px 0}.help{color:#555;font-size:13px}.row{background:#fff;border:1px solid #ddd;border-radius:10px;padding:10px;margin:8px 0;overflow-wrap:anywhere}'
       '.h{display:flex;justify-content:space-between;gap:8px;align-items:center}.v{font-weight:700;border-radius:6px;padding:3px 10px;white-space:nowrap}'
       '.v.ok{background:#cfc}.v.brak{background:#fcc}.v.q{background:#ffe9b0}.v.net{background:#e5e5e5}.why{margin:4px 0}'
       '.pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:8px;align-items:center}img{max-width:100%;height:auto;border-radius:6px}'
       '.mv{height:380px;background:#f1f1f1;border-radius:8px;display:flex;align-items:center;justify-content:center;color:#777;font-size:13px}'
       '.mv model-viewer{width:100%;height:100%}.alt{font:inherit;margin-top:6px;min-height:40px;padding:6px 12px}section{display:none}section.on{display:block}'
       '@media(max-width:600px){.tabs{flex-wrap:nowrap}.tabs button{flex:1;min-width:0;padding:6px 4px;font-size:12px;line-height:1.2}.pair{grid-template-columns:1fr}.pair img{max-height:220px;margin:auto}.mv{height:320px}}')
JS = ('<script>var A=' + json.dumps(S.ATTRS + ' auto-rotate auto-rotate-delay="0" rotation-per-second="30deg"') + ';'
      'function on(b){if(!b.firstElementChild||b.firstElementChild.tagName!=="MODEL-VIEWER")b.innerHTML=\'<model-viewer src="\'+b.dataset.src+\'" \'+A+\'></model-viewer>\'}'
      'function off(b){b.textContent="3D-модель загружается…"}'
      'var io=new IntersectionObserver(function(es){es.forEach(function(e){e.isIntersecting?on(e.target):off(e.target)})},{rootMargin:"300px"});'
      'document.querySelectorAll(".mv[data-src]").forEach(function(b){io.observe(b)});'
      'function tab(k){document.querySelectorAll("section,.tabs button").forEach(function(x){x.classList.toggle("on",x.dataset.k===k)})}'
      'document.querySelectorAll(".tabs button").forEach(function(b){b.addEventListener("click",function(){history.replaceState(null,"","#"+b.dataset.k);tab(b.dataset.k);window.scrollTo(0,0)})});'
      'var h=location.hash.slice(1),first=document.querySelector(".tabs button");tab(document.querySelector(\'section[data-k="\'+h+\'"]\')?h:first.dataset.k);'
      'document.addEventListener("click",function(e){var a=e.target.closest(".alt");if(!a)return;var b=a.previousElementSibling,was=b.dataset.src;'
      'b.dataset.src=a.dataset.src;a.dataset.src=was;var t=a.textContent;a.textContent=a.dataset.t;a.dataset.t=t;off(b);on(b)});</script>')


def stroka(nomer: str, t: dict, imya: str, out: str, kesh: list[str], szhimat: bool) -> str:
    slovo = dict(VIDY)[t['vid']]
    cls = 'q' if t['vid'] == '?' else t['vid']
    foto = foto_na_stranitsu(t.get('foto'), nomer, out)
    pic = f'<img src="{foto}" alt="фото товара" loading=lazy>' if foto else '<div class=help>фото нет</div>'
    mv = ''
    if t['model']:
        rel = model_na_stranitsu(t['model'], nomer, out, kesh, szhimat)
        mv = f'<div><div class=mv data-src="{rel}">3D-модель загружается…</div>' if rel else '<div><div class=mv>модель ещё готовится</div>'
        rel2 = model_na_stranitsu(t['gotovaya'], nomer, out, kesh, szhimat) if rel and t['gotovaya'] else ''
        if rel2:
            mv += f'<button class=alt type=button data-src="{rel2}" data-t="Показать исходную модель">Показать после обработки</button>'
        mv += '</div>'
    return (f'<div class=row data-n="{S.esc(nomer)}" data-v="{cls}"><div class=h><b>{S.esc(imya or nomer)}</b><span class="v {cls}">{slovo}</span></div>'
            f'<div class=why>{S.esc(t["pochemu"])}</div>'
            + (f'<div class=help>проверка: {S.esc(t["proverka"])}</div>' if t.get('proverka') else '') + f'<div class=pair>{pic}{mv}</div></div>')


def sobrat(nastrojka: dict, out: str, szhimat: bool = True) -> dict:
    """Пишет `out/index.html` (+ foto/, modeli/). → {ключ вкладки: {всего, ok, brak, ?, net, моделей, не_сжато}}."""
    os.makedirs(out, exist_ok=True)
    kart = S.chitat_kartochki(razvernut(nastrojka.get('kartochki')))
    kesh = razvernut(nastrojka.get('kesh'))
    vkladki = [(k, tovary_konvejera(k, kart)) for k in nastrojka['konvejery']]
    obshchie_foto = {}
    for _, tovary in vkladki:
        for n, t in tovary.items():
            if t.get('foto'):
                obshchie_foto.setdefault(n, t['foto'])
    itog, knopki, sekcii = {}, [], []
    for k, tovary in vkladki:
        key = k['klyuch']
        for n, t in tovary.items():
            t['foto'] = t.get('foto') or obshchie_foto.get(n)
        poryadok = [v for v, _ in VIDY]
        ryady = sorted(tovary.items(), key=lambda x: (not x[1]['model'], poryadok.index(x[1]['vid']), (kart.get(x[0]) or {}).get('name') or x[0]))
        s_modelyu = [(n, t) for n, t in ryady if t['model']]
        bez = [(n, t) for n, t in ryady if not t['model']]
        schet = {v: sum(t['vid'] == v for t in tovary.values()) for v in poryadok}
        html_ryady = [stroka(n, t, (kart.get(n) or {}).get('name') or '', out, kesh, szhimat) for n, t in s_modelyu]
        ne_szhato = sum('модель ещё готовится' in r for r in html_ryady)
        itog[key] = dict(schet, всего=len(tovary), моделей=len(s_modelyu), не_сжато=ne_szhato)
        knopki.append(f'<button type=button data-k={key}>{S.esc(k["nazvanie"])} ({len(s_modelyu)})</button>')
        telo = (f'<div class=sum>Моделей: {len(s_modelyu)} · годен {schet["ok"]} · брак {schet["brak"]} · не проверен {schet["?"]}</div>'
                + (f'<div class=help>{S.esc(k["pro"])}</div>' if k.get('pro') else '')
                + (''.join(html_ryady) or '<p>Моделей пока нет — появятся здесь сами после прогона.</p>'))
        if bez:
            telo += (f'<details><summary>Без модели — {len(bez)} товаров (почему)</summary>'
                     + ''.join(stroka(n, t, (kart.get(n) or {}).get('name') or '', out, kesh, szhimat) for n, t in bez) + '</details>')
        sekcii.append(f'<section data-k={key}>{telo}</section>')
    now = datetime.now(ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')
    html = (f'{S.HEAD}<title>Конвейеры 3D-моделей</title><style>{CSS}</style></head><body><h1>Конвейеры 3D-моделей</h1>'
            f'<div class=help>Обновлено {now} (Лондон). «Годен» и «брак» — по проверкам программы, если рядом нет решения человека. Модель крутится сама; пальцем или мышью — повернуть.</div>'
            f'<div class=tabs>{"".join(knopki)}</div>{"".join(sekcii)}{S.VIEWER}{JS}</body></html>')
    tmp = os.path.join(out, 'index.html.new')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(html)
    os.replace(tmp, os.path.join(out, 'index.html'))
    return itog


def publikovat(out: str, sayt: dict, run=subprocess.run) -> None:
    """Только дописывает и обновляет файлы своей папки на сайте (без --delete)."""
    host, papka = sayt['host'], sayt['papka']
    ssh = 'ssh -o BatchMode=yes'
    run([*ssh.split(), host, f'mkdir -p {papka}'], check=True)
    chto = [p for p in ('modeli', 'foto', 'index.html') if os.path.exists(os.path.join(out, p))]
    run(['rsync', '-a', '-e', ssh, *[os.path.join(out, p) for p in chto], f'{host}:{papka}/'], check=True)
    run([*ssh.split(), host, f'chmod -R a+rX {papka}'], check=True)


def otpechatok(nastrojka: dict) -> tuple:
    """Что изменилось в источниках: пути и время паспортов, моделей и решений."""
    puti = []
    for k in nastrojka['konvejery']:
        puti += [p for d in razvernut(k.get('progony')) for p in glob.glob(os.path.join(d, '*', 'pasport.json'))]
        puti += razvernut(k.get('modeli')) + razvernut(k.get('itogi')) + razvernut(k.get('pereschet'))
    return tuple(sorted((p, os.path.getmtime(p)) for p in puti if os.path.exists(p)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python3 -m tools.scout.konveyer.stranica_konvejerov', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--vyhod', required=True)
    ap.add_argument('--nastrojka', default=NASTROJKA)
    ap.add_argument('--bez-szhatiya', action='store_true', help='тяжёлые модели без готовой копии пока не сжимать (быстрая первая версия)')
    ap.add_argument('--publikovat', action='store_true')
    ap.add_argument('--sledit', type=int, help='пересобирать при изменении источников, проверяя каждые МИН минут')
    ap.add_argument('--chasov', type=float, default=8.0)
    a = ap.parse_args(argv)
    konec = time.time() + a.chasov * 3600
    byl = None
    while True:
        with open(a.nastrojka, encoding='utf-8') as f:
            nastrojka = json.load(f)
        est = otpechatok(nastrojka)
        if est != byl:
            byl = est
            try:
                print(json.dumps(sobrat(nastrojka, a.vyhod, not a.bez_szhatiya), ensure_ascii=False), flush=True)
                if a.publikovat:
                    publikovat(a.vyhod, nastrojka['sayt'])
                    print('опубликовано:', nastrojka['sayt']['url'], datetime.now(ZoneInfo('Europe/London')).strftime('%H:%M'), flush=True)
            except (OSError, ValueError, subprocess.CalledProcessError) as e:
                if not a.sledit:
                    raise
                byl = None
                print(f'сбой сборки: {type(e).__name__}: {e}', flush=True)
        if not a.sledit or time.time() > konec:
            return 0
        time.sleep(a.sledit * 60)


if __name__ == '__main__':
    sys.exit(main())
