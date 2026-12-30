#!/usr/bin/env python3
"""Включение/откат выдачи задач кодом (Z180-n33ф2 → Z180-f2-vkl-pravki: правки r14 из отчёта по включению; только на router, перенос из ~/.local/bin в репозиторий).
  vydacha-vkl status               — что понимает обход: файл, «эффективно», мусор, с какого часа, очередь по направлениям, кто получит выдачу, предупреждения, живой ли обход
  vydacha-vkl 7 [--slovo «TG …»]   — включить выдачу на №7 (несколько: 7,3 · 7 3 · 7;3; все: all; допустимо только 1–7 и all) + строка «ПРОБА выдачи» в ХОД
  vydacha-vkl off                  — откат: файл удалён, выдача сухая; печатает «взято ВЫДАЧЕЙ и не сдано» (только с отметкой выдачи в событии и после включения; рабочие, взявшие сами, — не в списке) готовыми командами osvobodit; строка «ОТКАТ выдачи» в ХОД
Файл — тот, что читает obhod_rabochie.vydacha_vkl(). Включать — только по слову директора. Ключи окружения для проб: VYDACHA_FILE, VYDACHA_PINKI, VYDACHA_LOG, VYDACHA_HOD_KOM (команда записи в ХОД, текст — в stdin)."""
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

KOD = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, KOD)
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

MALO_GOTOVYH = 3             # меньше готовых на включённом направлении — предупреждение (план пробы: ≥3)
OBHOD_STAROJ_MIN = 12        # последний круг старше — ❗ обход не идёт
HOD_ZAPIS_PO_UMOLCHANIYU = 'r /home/pakar/igor/remlab/tools/direktor/bin/hod-zapis'
TOKEN = re.compile(r'^(all|[1-7])$')


def put_fajla():
    return os.path.expanduser(os.environ.get('VYDACHA_FILE') or O.VYDACHA_VKL)


def put_pinki():
    return os.path.expanduser(os.environ.get('VYDACHA_PINKI') or O.STATE)


def put_zhurnala():
    return os.path.expanduser(os.environ.get('VYDACHA_LOG') or '~/.local/state/remlab/obhod-rabochie.log')


def chm(teper):
    return datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London')).strftime('%H:%M')


def razbor(tekst):
    """→ (хорошие токены, мусор). Разделители — запятая, «;», пробел."""
    toks = [t for t in re.split(r'[,;\s]+', tekst.strip()) if t]
    return [t for t in toks if TOKEN.match(t)], [t for t in toks if not TOKEN.match(t)]


def napravleniya(vkl):
    """Множество включённых направлений (числа 1–7); None/пусто → пусто; all → все."""
    if not vkl:
        return set()
    return set(Q.NAPR) if 'all' in vkl else {int(x) for x in vkl}


def adresaty(vkl):
    """→ (получат, не получат): по pinki.json «ved машина окно» с надёжным адресом (src=='sil') на включённых направлениях / со слабым (hod, sl)."""
    nap = napravleniya(vkl)
    poluchat, ne_poluchat = [], []
    try:
        d = json.load(open(put_pinki(), encoding='utf-8'))
    except (OSError, ValueError):
        return poluchat, ne_poluchat
    for k, v in sorted(d.items()):
        if not k.startswith('ved ') or not isinstance(v, dict) or not str(v.get('n', '')).isdigit() or int(v['n']) not in nap:
            continue
        (poluchat if v.get('src') == 'sil' else ne_poluchat).append((k[4:], int(v['n']), v.get('src', '?')))
    return poluchat, ne_poluchat


def obhod_zhivoj(teper):
    """→ (строки, ❗-признак): время последнего круга, последние 3 «выдача:», число «ОШИБКА» в кругах за последний час."""
    try:
        ln = open(put_zhurnala(), encoding='utf-8', errors='replace').read().splitlines()
    except OSError:
        return ['❗ журнал обхода не читается: ' + put_zhurnala()], True
    seichas = int(chm(teper)[:2]) * 60 + int(chm(teper)[3:])
    posl, oshibok, tek, vyd = None, 0, None, []
    for s in ln:
        m = re.match(r'^\[(\d\d):(\d\d)\] обход', s)
        if m:
            tek = (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440
            posl = (m.group(1) + ':' + m.group(2), tek)
        elif s.startswith('выдача:'):
            vyd.append(s[:140])
            if 'ОШИБКА' in s and tek is not None and tek <= 60:
                oshibok += 1
    if not posl:
        return ['❗ в журнале нет ни одного круга обхода'], True
    staryj = posl[1] > OBHOD_STAROJ_MIN
    out = [f'обход: {posl[0]}, {posl[1]} мин назад' + (f' — ❗ старше {OBHOD_STAROJ_MIN} мин, обход не идёт?' if staryj else '') + f' · «выдача: ОШИБКА» за час: {oshibok}']
    out += ['  ' + s for s in vyd[-3:]]
    return out, staryj or oshibok > 0


def status(teper=None, c=None):
    teper = int(teper if teper is not None else time.time())
    F = put_fajla()
    out = []
    vkl = O.vydacha_vkl(F)
    ok, musor = [], []
    if os.path.exists(F):
        syroj = open(F, encoding='utf-8-sig').read().strip()
        ok, musor = razbor(syroj)
        out.append(f'ВКЛЮЧЕНО: {syroj or "(пусто = сухо)"} · {F}')
        out.append('эффективно: ' + (', '.join(sorted(vkl)) if vkl else 'ничего — выдача сухая'))
        if musor:
            out.append('мусор в файле: ' + ' '.join(musor))
        mt = os.path.getmtime(F)
        out.append(f'включено с {chm(mt)} (Лондон), {max(0, int(teper - mt) // 60)} мин назад')
    else:
        out.append(f'СУХО (файла нет): {F}')
    nap = napravleniya(vkl)
    try:
        c = c or Q.otkryt()
        zapas = Q.zapas(c)
        for n in Q.NAPR:
            d = zapas[n]
            if n in nap or d['zapas'] or d['vzyata'] or d['na_priemke']:
                out.append(f'  №{n}{" (выдача включена)" if n in nap else ""}: готово {d["gotova"]} · взято {d["vzyata"]} · на приёмке {d["na_priemke"]} · возвращено {d["vozvrashchena"]} · запас {d["zapas"]}')
        malo = [n for n in sorted(nap) if zapas[n]['zapas'] < MALO_GOTOVYH]
    except Exception as e:      # noqa: BLE001
        out.append('  очередь недоступна: ' + str(e)[:120])
        malo = []
    if nap:
        poluchat, ne_poluchat = adresaty(vkl)
        out.append('получат выдачу: ' + (', '.join(f'{o} (№{n})' for o, n, _ in poluchat) or 'никто'))
        if ne_poluchat:
            out.append('не получат (слабый адрес): ' + ', '.join(f'{o} (№{n}, {s})' for o, n, s in ne_poluchat))
        if 'all' in (vkl or ()):
            out.append('❗ включено all — выдача на ВСЕХ направлениях')
        if malo:
            out.append('❗ готовых мало (<%d): ' % MALO_GOTOVYH + ', '.join(f'№{n}' for n in malo) + ' — выдавать нечего')
        if not poluchat:
            out.append('❗ нет ни одного окна с надёжным адресом (sil) на включённых направлениях — выдача никому не уйдёт')
        if not hasattr(O, 'vydacha_kruga'):
            out.append('❗ код обхода без выдачи (нет vydacha_kruga)')
        zh, _ = obhod_zhivoj(teper)
        out += zh
    return out


def zapisat_hod(tekst):
    """→ строка итога. Команда — VYDACHA_HOD_KOM (по умолчанию r …/hod-zapis); текст — в stdin."""
    kom = shlex.split(os.environ.get('VYDACHA_HOD_KOM') or HOD_ZAPIS_PO_UMOLCHANIYU)
    try:
        r = subprocess.run(kom, input=tekst, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return f'❗ в ХОД не записано ({type(e).__name__}) — допиши вручную: {tekst}'
    return 'в ХОД записано' if r.returncode == 0 else f'❗ в ХОД не записано (код {r.returncode}) — допиши вручную: {tekst}'


def vkluchit(argv, teper=None):
    teper = int(teper if teper is not None else time.time())
    slovo = ''
    if '--slovo' in argv:
        i = argv.index('--slovo')
        slovo = ' '.join(argv[i + 1:i + 2]).strip()
        if not slovo or slovo.startswith('--'):
            return 2, ['не включено: после --slovo нужно слово директора в кавычках (--slovo "TG 782"); без слова выдачу не включаю']
        argv = argv[:i] + argv[i + 2:]
    ok, musor = razbor(' '.join(argv))
    if musor or not ok:
        return 2, [f'не включено: допустимы номера 1–7 и all (через запятую, «;» или пробел), получено «{" ".join(argv)}»' + (f'; не понял: {" ".join(musor)}' if musor else '')
                   + ('; слово директора — в кавычках одним аргументом: --slovo "TG 782"' if slovo else '')]
    F = put_fajla()
    os.makedirs(os.path.dirname(F), exist_ok=True)
    tmp = F + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(' '.join(ok) + '\n')
    os.replace(tmp, F)      # атомарно: обход не прочтёт половину файла
    vkl = O.vydacha_vkl(F)
    out = [f'ВКЛЮЧЕНО: {" ".join(ok)} · эффективно: {", ".join(sorted(vkl or []))} · со следующего круга обхода (≤5 мин)']
    poluchat, _ = adresaty(vkl)
    nomera = ' '.join(sorted(vkl or []))
    hod = (f'ПРОБА выдачи №{nomera}' + (' (ВСЕ направления — all)' if 'all' in (vkl or ()) else '') + f': с {chm(teper)} до {chm(teper + 3600)}; окна получателей {", ".join(o for o, _, _ in poluchat) or "нет"}; '
           f'откат — vydacha-vkl off (директор/r13); взятое выдачей — ochered-rabochih osvobodit Z --kto direktor "откат пробы"; по слову: {slovo or "не указано"}')
    out.append(zapisat_hod(hod))
    out += status(teper)
    return 0, out


def otkat(teper=None, c=None):
    teper = int(teper if teper is not None else time.time())
    F = put_fajla()
    out = []
    byl = os.path.exists(F)
    nomera = ' '.join(sorted(O.vydacha_vkl(F) or [])) if byl else ''
    vklyucheno = os.path.getmtime(F) if byl else None      # момент включения — до удаления файла
    if byl:
        os.remove(F)
        out.append('ОТКАТ: файл удалён, выдача сухая со следующего круга (≤5 мин)')
    else:
        out.append('уже сухо (файла нет)')
    try:
        c = c or Q.otkryt()
        if vklyucheno is None:      # файла нет — момент включения неизвестен: чужие задачи отбирать нечем и не по чему
            out.append('«взято выдачей» не определить: файла включения нет; команды освободить не печатаю — смотри ochered-rabochih spisok')
        else:
            komandy = []
            for s in c.execute("SELECT z, ispolnitel FROM zadachi WHERE sost='vzyata' ORDER BY id"):
                e = c.execute("SELECT t, tekst FROM sobytiya WHERE z=? AND dejstvie='vzyata' ORDER BY id DESC LIMIT 1", (s['z'],)).fetchone()      # ПОСЛЕДНЕЕ взятие: сделано обходом и после включения
                if e and (e['tekst'] or '') == Q.METKA_VYDACHA and e['t'] >= int(vklyucheno):
                    komandy.append(f'ochered-rabochih osvobodit {s["z"]} --kto direktor "откат пробы"      # у {s["ispolnitel"]}')
            out.append(f'взято выдачей с {chm(vklyucheno)} и ещё не сдано: {len(komandy)}' + (' — освободить:' if komandy else ''))
            out += ['  ' + k for k in komandy]
    except Exception as e:      # noqa: BLE001
        out.append('очередь недоступна, «взято выдачей» не проверено: ' + str(e)[:120])
    if byl:
        out.append(zapisat_hod(f'ОТКАТ выдачи №{nomera or "?"} в {chm(teper)}; выдача сухая; взятое выдачей — освободить командами из ответа vydacha-vkl off'))
    return 0, out


def main(argv=None, teper=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ('status', '-s'):
        rc, out = 0, status(teper)
    elif a[0] == 'off':
        rc, out = otkat(teper)
    elif a[0] in ('-h', '--help'):
        rc, out = 0, [__doc__]
    else:
        rc, out = vkluchit(a, teper)
    print('\n'.join(out))
    return rc


if __name__ == '__main__':
    sys.exit(main())
