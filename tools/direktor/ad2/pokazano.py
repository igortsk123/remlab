#!/usr/bin/env python3
"""AD2 · «ГОТОВОЕ — ПОКАЗАТЬ ОДИН РАЗ И УБРАТЬ» (слово владельца TG 4908; план `T-20261223-svodka-gotovoe/plan.md`, ❓1–3 — да, директор 23.12).

Что было: блок направления каждый раз писал «Готово: …» и «Все этапы направления приняты», направления на 100 % рисовались в каждом выпуске.
Теперь (режим пункта `svodka_gotovoe` в rezhimy.json = vkl; ten — тень: текст прежний, в журнал пишется, что изменилось бы):
  • готовое (принятый этап, закрытое направление) выходит ОДИН раз строкой «✅ Сделано: …» / «✅ Направление «…» закрыто …» и дальше не повторяется;
  • «Готово:» из блока направления убрано, закрытое направление в «Детально» не рисуется (номера остальных не сдвигаются), вместо него в шапке «Закрыто направлений: N из M — в /plan»;
  • /plan (podrobno) — всегда полный.

«Показано» — по КВИТАНЦИИ, не по генерации: ключ считается показанным, если он был в тексте выпуска, чья доставка `confirmed` (номер сообщения бота).
Ключи — в снимке выпуска (reports.snapshot[2]: `pokazano` — вошло в текст, `pokazano_otkryto` — что в этом выпуске было ещё открыто), без новой таблицы и миграции;
`istoriya` проигрывает подтверждённые выпуски по порядку (history.seq): ключ добавляется, а выпуск, где задача/направление снова открыты, ключи этого токена снимает —
так возврат работает и в режиме «по реестру» (там у принятия нет вердикта), и когда задачу открыли заново, не сменив ревизию.
Нулевая точка (❓2): при первом выпуске в режиме vkl всё принятое на тот момент считается показанным — событие `ad2.pokazano_baseline` (история базы)."""
import hashlib
import json

NULEVAYA = 'ad2.pokazano_baseline'
MAKS_STROK_SDELANO = 3                       # строк «✅ Сделано» в сообщении; остальные — одной строкой «✅ ещё сделано: …» (ни одно не теряется)
ESHCHE_SDELANY = '✅ ещё сделано: '


def _cht(t, n=70):
    t = ' '.join(str(t).split())
    return t if len(t) <= n else t[:t.rfind(' ', 0, n - 1)].rstrip(' ,;:—') + ' …'


def klyuch_etapa(z, prinyatye):
    """etap|Zn|<id вердикта> — приёмка AD2; etap|Zn|reestr100 — принято по реестру (режим состава «reestr», вердикта нет)."""
    v = (prinyatye.get(z) or {}).get('verdikt')
    return f"etap|{z}|{str(v).replace('|', '_')}" if v else f'etap|{z}|reestr100'


def klyuch_napravleniya(nid, klyuchi_etapov):
    return f'napr|{nid}|' + hashlib.sha256(','.join(sorted(klyuchi_etapov)).encode()).hexdigest()[:10]


def token(k):
    return k.split('|')[1]


def istoriya(c, poluchatel):
    """→ (uzhe: множество ключей, есть_nulevaya). Проигрывает подтверждённые выпуски получателя и нулевую точку в порядке history.seq."""
    sob = []
    q = """SELECT h.seq, r.snapshot FROM history h JOIN reports r ON r.id=h.subject JOIN deliveries d ON d.report=r.id
           WHERE h.kind='frozen' AND d.state='confirmed'""" + (' AND r.recipient=?' if poluchatel else '')
    for seq, snap in c.execute(q, (poluchatel,) if poluchatel else ()):
        try:
            sob.append((seq, 'v', json.loads(snap)[2]))
        except (ValueError, IndexError, TypeError):
            continue
    est = False
    for seq, det in c.execute('SELECT seq, details FROM history WHERE kind=?', (NULEVAYA,)):
        d = json.loads(det)
        if not poluchatel or d.get('poluchatel') == poluchatel:
            sob.append((seq, 'n', d))
            est = True
    uzhe = set()
    for _, vid, d in sorted(sob, key=lambda x: x[0]):
        if vid == 'n':
            uzhe |= set(d.get('klyuchi', []))
            continue
        otkr = set(d.get('pokazano_otkryto', []))
        if otkr:
            uzhe = {k for k in uzhe if token(k) not in otkr}
        uzhe |= set(d.get('pokazano', []))
    return uzhe, est


def reshit(g, prinyatye, uzhe, nazvany_z=()):
    """Чистая функция. g — sg.gotovnost, prinyatye — {Zn: …} после режима состава, uzhe — показанные ключи, nazvany_z — задачи, чья строка «✅ Zn · …» уже в тексте.
    → dict: sdelano [строки], vozvrat [строки], vyvedeny [ключи, вошедшие в текст], otkryto [токены: Zn и id направлений, ещё не принятые],
            skryt {id закрытых направлений}, zakryto N, vse {ключи всего принятого и закрытого сейчас}."""
    kl, nazv_etapa, otkr_z = {}, {}, set()
    for n in g['napravleniya']:
        for e in n['etapy']:
            nazv_etapa[e['z']] = (e['chto'], n['nazvanie'])
            if e['prinyat']:
                kl[e['z']] = klyuch_etapa(e['z'], prinyatye)
            else:
                otkr_z.add(e['z'])
    zakr, otkr_n = {}, set()
    for n in g['napravleniya']:
        if all(e['prinyat'] for e in n['etapy']) and not n['vne']:
            zakr[n['id']] = (klyuch_napravleniya(n['id'], [kl[e['z']] for e in n['etapy']]), n)
        else:
            otkr_n.add(n['id'])
    vse = set(kl.values()) | {k for k, _ in zakr.values()}
    elementy, vyvedeny, v_zakrytyh = [], [], {e['z'] for _, n in zakr.values() for e in n['etapy']}
    for nid, (k, n) in zakr.items():
        if k not in uzhe:
            elementy.append((f"✅ Направление «{n['nazvanie']}» закрыто — принято этапов: {len(n['etapy'])}", f"«{n['nazvanie']}»"))
            vyvedeny.append(k)
            vyvedeny += [kl[e['z']] for e in n['etapy']]
    for z, k in kl.items():
        if z in v_zakrytyh or k in uzhe:
            continue
        vyvedeny.append(k)
        if z in nazvany_z:                                                # строка «✅ Zn · …» уже есть — вторую не пишем, но «показано» засчитано
            continue
        chto, napr = nazv_etapa[z]
        elementy.append((f'✅ Сделано: {napr} — {_cht(chto)}', z))
    sdelano = [t for t, _ in elementy[:MAKS_STROK_SDELANO]]
    if len(elementy) > MAKS_STROK_SDELANO:
        sdelano.append(ESHCHE_SDELANY + ', '.join(m for _, m in elementy[MAKS_STROK_SDELANO:]))
    vozvrat = []
    for z in sorted(otkr_z, key=lambda x: int(x[1:])):
        if any(token(k) == z for k in uzhe):                              # было показано как сделанное и снова не принято
            chto, napr = nazv_etapa[z]
            vozvrat.append(f'↩ Снова открыта: {z} — {_cht(chto)} ({napr})')
    return dict(sdelano=sdelano, vozvrat=vozvrat, vyvedeny=sorted(set(vyvedeny)), otkryto=sorted(otkr_z | otkr_n), skryt=set(zakr), zakryto=len(zakr), vse=vse)


def zapisat_nulevuyu(c, poluchatel, klyuchi):
    """Один раз: всё принятое к моменту включения считается показанным. Через audit базы (append-only)."""
    import store as s
    s.audit(c, NULEVAYA, 'svodka_gotovoe', poluchatel=poluchatel, klyuchi=sorted(klyuchi))
