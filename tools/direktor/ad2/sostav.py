#!/usr/bin/env python3
"""AD2 · СОСТАВ ПРОЕКТА И ОБЩАЯ ГОТОВНОСТЬ (Z110 п. 5, аудит 17 раздел 2).

Общий процент — не доля принятых задач за день и не число из образца (68 %), а сумма ФИКСИРОВАННЫХ весов этапов, которые ПРОВЕРЕНЫ приёмкой:
  готовность = Σ вес этапа, у которого задача принята по текущей ревизии и событию accepted (`svodka_iz_bazy.priyomki`), от суммы всех весов (=100).
Направление — группа этапов; его % — доля принятых весов внутри него. Этап без принятия — 0 (частичного «60 %» у этапа нет: оно не проверяется).

Состав — файл, утверждённый владельцем/директором (в код не зашит; AD2_SOSTAV или ~/.local/state/remlab/ad2/sostav-proekta.json):
  {"utverzhdeno": {"kem": "...", "kogda": "ГГГГ-ММ-ДД", "tg": 1234},
   "prioritet": "что главное сейчас (необязательно)",
   "napravleniya": [{"id": "d1", "nazvanie": "...", "etapy": [{"z": "Z12", "chto": "этап простыми словами", "ves": 10}, ...]}]}
Правила: веса целые > 0, сумма всех = 100, номера задач (Zn) не повторяются, направление ≥ 1 этапа, `utverzhdeno` заполнено. Файла нет или он не по правилам —
«готовность пока не рассчитана» с причиной, число не придумывается. Отпечаток файла (sha) показывается в /plan как источник; смена отпечатка — событие
`ad2.sostav` в истории (когда веса изменили — видно).

Что считать принятым — поле состава `"prinyato_po"` (необязательное, Z104 22.12, решение директора; по умолчанию «priyomka»):
  "priyomka" — только приёмка AD2 (verdict pass + accepted), как выше;
  "reestr"   — ещё и задача, у которой в реестре 100 % (`prinyatye_po_rezhimu`). Нужен, пока приёмки в базе нет у задач, закрытых до AD2 (22.12: принято 2 из 109,
  остальные «legacy»/«ready» — готовность вышла 2 % при 83 % по реестру). Режим виден в /plan («как считается»), смена файла — событие `ad2.sostav`.
  Приёмки задним числом в базу НЕ пишем: запись «проверено» без проверки портит историю.

Задачи вне состава (Z76 этап 0, 22.12: Z112 в работе, а «Правка плана» — 100 %): открытая задача реестра (< 100 %, не принята), которой нет среди этапов,
в % не входит (её вес не утверждён), но ВИДНА: у направления — «состав неполон: Zn», и направление с ней не показывает 100 % (так же общая готовность).
К направлению её относит поле направления `"bez_vesa": ["Z112"]` (принадлежность без веса — веса и сумма 100 не меняются), иначе — раздел реестра,
если в этом разделе этапы только ОДНОГО направления; иначе задача — в общем списке «вне состава, направление не назначено» (не угадываем)."""
import hashlib
import json
import os
import re

PUT = '~/.local/state/remlab/ad2/sostav-proekta.json'
REZHIMY = ('priyomka', 'reestr')


class Oshibka(ValueError):
    pass


def put():
    return os.path.expanduser(os.environ.get('AD2_SOSTAV') or PUT)


def razobrat(tekst):
    """→ sostav (dict) или Oshibka(причина)."""
    try:
        d = json.loads(tekst)
    except ValueError as e:
        raise Oshibka(f'файл состава не разобран ({e.__class__.__name__})') from e
    u = d.get('utverzhdeno') if isinstance(d, dict) else None
    if not isinstance(u, dict) or not all(u.get(k) for k in ('kem', 'kogda', 'tg')):
        raise Oshibka('состав не утверждён (нет utverzhdeno: kem, kogda, tg)')
    nap = d.get('napravleniya')
    if not isinstance(nap, list) or not nap:
        raise Oshibka('в составе нет направлений')
    videli, ids, summa = set(), set(), 0
    for n in nap:
        if not isinstance(n, dict) or not n.get('id') or not n.get('nazvanie') or n['id'] in ids:
            raise Oshibka('у направления нет id или названия, либо id повторяется')
        ids.add(n['id'])
        et = n.get('etapy')
        if not isinstance(et, list) or (not et and not n.get('net_zadach')):          # пустое — только с причиной `net_zadach` (направление ещё без задач)
            raise Oshibka(f"в направлении {n['id']} нет этапов")
        for e in et:
            if not isinstance(e, dict) or not re.fullmatch('Z[0-9]+', str(e.get('z', ''))) or not str(e.get('chto', '')).strip():
                raise Oshibka(f"этап в {n['id']}: нужен номер задачи Zn и описание")
            v = e.get('ves')
            if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                raise Oshibka(f"этап {e['z']}: вес — целое больше 0")
            if e['z'] in videli:
                raise Oshibka(f"этап {e['z']} повторяется")
            videli.add(e['z'])
            summa += v
    if summa != 100:
        raise Oshibka(f'сумма весов {summa}, нужно 100')
    bez = set()
    for n in nap:
        b = n.get('bez_vesa', [])
        if not isinstance(b, list) or not all(re.fullmatch('Z[0-9]+', str(z)) for z in b):
            raise Oshibka(f"bez_vesa в {n['id']}: список номеров задач Zn")
        for z in b:
            if z in videli or z in bez:
                raise Oshibka(f'{z} в bez_vesa уже есть в составе')
            bez.add(z)
    if d.get('prinyato_po', 'priyomka') not in REZHIMY:
        raise Oshibka(f"prinyato_po — одно из {', '.join(REZHIMY)}")
    import napravleniya as ng                                      # цель, ориентир, главная задача, «прочее» — необязательные поля направления (шаг 2 плана «по направлениям»)
    for n in nap:
        ng.proverit_napravlenie(n, {e['z'] for e in n['etapy']})
    return d


def zagruzit(path=None):
    """→ (sostav|None, sha|None, prichina|None). Нет файла — (None, None, 'файла состава нет')."""
    p = path or put()
    try:
        b = open(p, 'rb').read()
    except OSError:
        return None, None, 'файла состава проекта нет'
    h = hashlib.sha256(b).hexdigest()
    try:
        return razobrat(b.decode('utf-8')), h, None
    except (Oshibka, UnicodeDecodeError) as e:
        return None, h, str(e)


def prinyatye_po_rezhimu(sostav, prinyatye, zz):
    """Режим «reestr»: к принятым по приёмке добавляются задачи со 100 % в реестре (zz — строки реестра: id, pr); режим «priyomka» (по умолчанию) — как есть.
    Приёмку не подделываем: добавленные помечены {'po': 'reestr'}, настоящие принятые остаются как были."""
    if sostav.get('prinyato_po', 'priyomka') != 'reestr':
        return prinyatye
    return {**{z['id']: {'po': 'reestr'} for z in zz if z['pr'] >= 100}, **prinyatye}


def _nomer(z):
    return int(z[1:]) if re.fullmatch('Z[0-9]+', z) else 10 ** 9


def vne_sostava(sostav, zz, prinyatye):
    """Открытые задачи реестра вне этапов состава (zz — строки реестра: id, pr, razdel) → (po_napr {id направления: [Zn]}, bez_napr [Zn]).
    Открытая — < 100 %, не принята и не снята («кто» начинается со «снят/отменена/не делаем», peresmotr.SNYATA). Направление: bez_vesa состава, иначе раздел реестра с этапами одного направления, иначе не назначено."""
    etapy = {e['z']: n['id'] for n in sostav['napravleniya'] for e in n['etapy']}
    bez_vesa = {z: n['id'] for n in sostav['napravleniya'] for z in n.get('bez_vesa', [])}
    razdel = {}
    for z in zz:
        if z['id'] in etapy and (z.get('razdel') or '').strip():          # пустой раздел — не раздел (круг 2 Astra А8: иначе притянет чужую задачу)
            razdel.setdefault(z['razdel'], set()).add(etapy[z['id']])
    from peresmotr import SNYATA                                   # снятая/отменённая (в начале «кто») — не открытая: то же правило, что у пересмотра (директор 22.12: Z104)
    po_napr, bez_napr = {}, []
    for z in zz:
        if z['id'] in etapy or z['pr'] >= 100 or z['id'] in prinyatye or z.get('zakryta_zhurnal') or SNYATA.search(z.get('kto') or ''):
            continue
        d = bez_vesa.get(z['id'])
        if d is None and (z.get('razdel') or '').strip() and len(razdel.get(z.get('razdel'), ())) == 1:
            d = next(iter(razdel[z['razdel']]))
        (po_napr.setdefault(d, []) if d else bez_napr).append(z['id'])
    return {d: sorted(v, key=_nomer) for d, v in po_napr.items()}, sorted(bez_napr, key=_nomer)


def gotovnost(sostav, prinyatye, sut_v_baze, zz=None):
    """sostav, prinyatye — {Zn: …} принятых по ревизии и событию, sut_v_baze — множество Zn, которые есть в базе, zz — строки реестра (для задач вне состава) →
    dict(obshchaya, napravleniya=[dict(id, nazvanie, pct, vesa, prinyato, vne=[Zn], etapy=[dict(z, chto, ves, prinyat, v_baze)])], ne_proveryaetsya=[Zn нет в базе],
    vne_bez_napr=[Zn]). Направление с открытой задачей вне состава — не выше 99 %, общая — тоже, если такие задачи есть (честно: работа не кончена)."""
    po_napr, bez_napr = vne_sostava(sostav, zz, prinyatye) if zz is not None else ({}, [])
    out, vse_ves, gotov = [], 0, 0
    zakr = {z['id'] for z in zz if z.get('zakryta_zhurnal')} if zz else set()
    def tverdo(z):                                                 # Z76 (Astra к1 п.5, решение советника): «принято» — приёмка или ЗАКРЫТ в журнале; 100 % в реестре без этого — «готово, ждёт приёмки» (вес в общем % тот же)
        if z not in prinyatye:
            return False
        v = prinyatye[z] if isinstance(prinyatye, dict) else None                # значение — как отдала приёмка (dict/число); только пометка режима «reestr» не приёмка
        return z in zakr or not (isinstance(v, dict) and v.get('po') == 'reestr')
    for n in sostav['napravleniya']:
        et = [dict(z=e['z'], chto=e['chto'], ves=e['ves'], prinyat=e['z'] in prinyatye, tverdo=tverdo(e['z']), v_baze=e['z'] in sut_v_baze) for e in n['etapy']]
        v = sum(e['ves'] for e in et)
        g = sum(e['ves'] for e in et if e['prinyat'])
        vse_ves += v
        gotov += g
        vne = po_napr.get(n['id'], [])
        pct = round(100 * g / v) if v else 0
        ph = None
        if zz is not None:                                         # % по ходу: средняя % задач из реестра с весами (принятая — 100); «принято N из M» — отдельно
            import napravleniya as ng
            ph = ng.pct_po_hodu(n['etapy'], {z['id']: z['pr'] for z in zz}, prinyatye)
            ph = min(ph, 99) if (ph is not None and vne) else ph
        out.append(dict(id=n['id'], nazvanie=n['nazvanie'], pct=min(pct, 99) if vne else pct, vesa=v, prinyato=g, vne=vne, etapy=et,
                        pct_hod=ph, prinyato_n=sum(1 for e in et if e['tverdo']), gotovo_n=sum(1 for e in et if e['prinyat'] and not e['tverdo']), vsego_n=len(et), cel=n.get('cel'), orientir=n.get('orientir'),
                        prochee=bool(n.get('prochee')), glavnaya=n.get('glavnaya'), net_zadach=n.get('net_zadach')))
    obshchaya = round(100 * gotov / vse_ves)                       # общая готовность — по ПРИНЯТЫМ весам, как раньше (% по ходу её не меняет)
    return dict(obshchaya=min(obshchaya, 99) if (po_napr or bez_napr) else obshchaya, napravleniya=out,
                ne_proveryaetsya=sorted(e['z'] for n in out for e in n['etapy'] if not e['v_baze']), vne_bez_napr=bez_napr)


def zapomnit(c, sha, sost, prichina):
    """Пока отпечаток файла состава не менялся — ничего; сменился (или состав стал непригоден) — событие ad2.sostav с весами этапов: когда и как менялись веса, видно по истории."""
    if sha is None:
        return
    r = c.execute("SELECT json_extract(details, '$.sha') FROM history WHERE kind='ad2.sostav' ORDER BY seq DESC LIMIT 1").fetchone()
    if r and r[0] == sha:
        return
    import store as s
    vesa = {e['z']: e['ves'] for n in sost['napravleniya'] for e in n['etapy']} if sost else None
    s.audit(c, 'ad2.sostav', sha[:16], sha=sha, utverzhdeno=sost['utverzhdeno'] if sost else None, prichina=prichina, vesa=vesa)


if __name__ == "__main__":                                         # `sostav.py orientir <№|id> "24.12 18:00" --sessiya …` · `sostav.py prioritet "фраза" --sessiya …` (Z165-n3) · `sostav.py md [--v файл]` (napravleniya.py)
    import sys
    import napravleniya
    sys.exit(napravleniya.main())
