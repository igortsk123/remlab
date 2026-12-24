#!/usr/bin/env python3
"""Сверка чисел в сообщении директора владельцу с источником (очередь 3 плана Astra-2, 9.1; промах 23.12: владельцу написали «6 заявок Azure», а было 0).

  chisla.py [--tekst-file Ф] [--blok]      текст — из файла или stdin; печатает ❗ по каждому расхождению; код 0 (пометка) или 2 при --blok и расхождении
  chisla.py --hook [--blok]                 stdin — JSON вызова инструмента (PreToolUse telegram reply: tool_input.text); пометка — как additionalContext, блок — код 2 + stderr
  chisla.py --itog                          за 48 ч: проверок, с расхождением, без источника, не разобрано, охват (утверждений / чисел в текстах) — мерило «0 расхождений за 2 суток», потом — блок
  Источник не читается или вызов крюка не разобран (чужой JSON, нет известного поля текста): пометка пишет «⚠ не сверено …», блок (--blok) не пропускает — раньше такое молча разрешало отправку.

Числа с известным источником (остальные не трогаем — ложное ❗ хуже пропуска):
  • «N заявок Azure» (слово Azure в той же строке) — ТОЛЬКО боевые заявки таблицы `zayavki` пробной базы контроллера (`~/.local/state/remlab/azure/kontroller-proba.sqlite`; базы нет — заявок 0);
    «N имитаций/имитация» в той же строке — число имитаций. Раньше сверялось и с общим числом: «6 заявок», когда боевых 0, а всего 6 (с имитацией), проходило (Astra, п.6).
  • «Работников: N», «👷 машина — N», «N работников на машине» — те же данные, что строит сводка (`svodka_shablon.rabotniki`: свежий цикл AD2). Цикл старше SVEZHO_CH — «источник устарел», это не расхождение.
  • «N задач в работе» — журнал задач (ПРИНЯЛ/ХОД/ЖДУ). ПОМЕТКА (r6, 24.12): сверка приблизительная — в очереди, сданные и на паузе сюда не входят, а директор может называть «в работе» шире; расхождение читать как «проверь формулировку», не как ошибку числа.
Устанавливает крюк сам директор (настройка `.claude` его сессии): сперва пометка, блок — после 2 суток без ложных (план Astra-2, очередь 3). Модель не вызывается."""
import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'ad2'), os.path.join(HERE, 'db')]

AD2 = os.path.expanduser('~/.local/state/remlab/ad2/ad2.sqlite')
AZURE = os.path.expanduser('~/.local/state/remlab/azure/kontroller-proba.sqlite')
ZHURNAL = os.path.expanduser('~/.local/state/remlab/chisla-zhurnal.jsonl')
MASHINY = ('pakardev', 'common', 'algor', 'router')

RX_ZAYAVKI = (re.compile(r'(\d+)\s+(?:боев\w+\s+)?заяв(?:ок|ки|ка|ку|ке)\b'), re.compile(r'заяв(?:ок|ки|ка)\s*(?:Azure)?\s*[:=—-]\s*(\d+)', re.I))
RX_IMITACII = re.compile(r'(\d+)\s+имитац\w*', re.I)
RX_RAB_VSEGO = (re.compile(r'Работников:\s*(\d+)'), re.compile(r'всего\s+(\d+)\s+работник'))
RX_RAB_MASHINA = (re.compile(r'👷\s*(pakardev|common|algor|router)\s*[—-]\s*(\d+)'), re.compile(r'(\d+)\s+работник\w*\s+на\s+(pakardev|common|algor|router)\b'))
RX_V_RABOTE = (re.compile(r'(\d+)\s+задач\w*\s+в\s+работе'), re.compile(r'в\s+работе:\s*(\d+)\s+задач'))


def utverzhdeniya(tekst):
    """→ [dict(fakt, chislo, kusok)] по строкам текста; один и тот же кусок — один раз."""
    out = []
    for stroka in tekst.splitlines():
        s = stroka.strip()
        if re.search(r'azure', s, re.I):
            for rx in RX_ZAYAVKI:
                for m in rx.finditer(s):
                    out.append(dict(fakt='zayavok_azure', chislo=int(m.group(1)), kusok=m.group(0)))
            for m in RX_IMITACII.finditer(s):
                out.append(dict(fakt='zayavok_azure_imit', chislo=int(m.group(1)), kusok=m.group(0)))
        for rx in RX_RAB_VSEGO:
            for m in rx.finditer(s):
                out.append(dict(fakt='rabotnikov', chislo=int(m.group(1)), kusok=m.group(0)))
        for m in RX_RAB_MASHINA[0].finditer(s):
            out.append(dict(fakt='rabotnikov:' + m.group(1), chislo=int(m.group(2)), kusok=m.group(0)))
        for m in RX_RAB_MASHINA[1].finditer(s):
            out.append(dict(fakt='rabotnikov:' + m.group(2), chislo=int(m.group(1)), kusok=m.group(0)))
        for rx in RX_V_RABOTE:
            for m in rx.finditer(s):
                out.append(dict(fakt='zadach_v_rabote', chislo=int(m.group(1)), kusok=m.group(0)))
    uniq, videli = [], set()
    for u in out:
        k = (u['fakt'], u['chislo'], u['kusok'])
        if k not in videli:
            videli.add(k)
            uniq.append(u)
    return uniq


def _fakt(znach, istochnik, svezho=True):
    return dict(znach=znach, istochnik=istochnik, svezho=svezho)


def fakty(now=None, ad2=None, azure=None, zhurnal_dir=None):
    """{имя: dict(znach — число | набор допустимых | None, istochnik, svezho)}. Источник не читается — факта нет (сверять нечем)."""
    now = now or datetime.now(timezone.utc)
    f = {}
    azure = azure or AZURE
    try:
        if os.path.isfile(azure):
            c = sqlite3.connect(f'file:{azure}?mode=ro', uri=True)
            try:
                vse = c.execute('SELECT count(*) FROM zayavki').fetchone()[0]
                boevye = c.execute('SELECT count(*) FROM zayavki WHERE imitaciya=0').fetchone()[0]
            finally:
                c.close()
            f['zayavok_azure'] = _fakt({boevye}, f'{azure}: боевых заявок {boevye} (всего с имитацией {vse})')
            f['zayavok_azure_imit'] = _fakt({vse - boevye}, f'{azure}: имитаций {vse - boevye} (всего {vse}, боевых {boevye})')
        else:
            f['zayavok_azure'] = _fakt({0}, f'{azure} не создана: заявок контроллеру не подавали (0)')
            f['zayavok_azure_imit'] = _fakt({0}, f'{azure} не создана: имитаций нет (0)')
    except sqlite3.Error as e:
        f['zayavok_azure'] = _fakt(None, f'база заявок не прочиталась: {type(e).__name__}')
        f['zayavok_azure_imit'] = _fakt(None, f'база заявок не прочиталась: {type(e).__name__}')
    ad2 = ad2 or AD2
    try:
        if os.path.isfile(ad2):
            import svodka_shablon as sh
            c = sqlite3.connect(f'file:{ad2}?mode=ro', uri=True)
            try:
                _, svezho = sh.tsikl(c, now)
                rab = sh.rabotniki(c, now)
            finally:
                c.close()
            izv = {m: n for m, n in rab.items() if n is not None}
            f['rabotnikov'] = _fakt({sum(izv.values())} if izv and len(izv) == len(rab) else None, f'ad2.sqlite, свежий цикл: {"да" if svezho else "нет (старше SVEZHO_CH)"}', bool(izv))
            for m, n in rab.items():
                f['rabotnikov:' + m] = _fakt({n} if n is not None else None, f'ad2.sqlite: {m}', n is not None)
    except Exception as e:  # noqa: BLE001 — сверка не должна падать из-за источника
        f['rabotnikov'] = _fakt(None, f'ad2.sqlite не прочиталась: {type(e).__name__}', False)
    try:
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(zhurnal_dir)
        n = sum(1 for zs in st['z'].values() if zs['status'] in ZZ.RABOCHIE)
        f['zadach_v_rabote'] = _fakt({n}, f'журнал задач: ПРИНЯЛ/ХОД/ЖДУ = {n} (приблизительно: очередь, сданные и пауза не входят — проверь формулировку)') if st['z'] else _fakt(None, 'журнал задач пуст', False)
    except Exception as e:  # noqa: BLE001
        f['zadach_v_rabote'] = _fakt(None, f'журнал задач не прочитался: {type(e).__name__}', False)
    return f


def sverit(tekst, fk):
    """→ dict(rashozhdeniya [строки ❗], bez_istochnika [строки], ok [число совпавших])."""
    uu = utverzhdeniya(tekst)
    r = dict(rashozhdeniya=[], bez_istochnika=[], ok=0, utv=len(uu), chisel=len(re.findall(r'\d+', tekst)), problema=None)
    for u in uu:
        f = fk.get(u['fakt'])
        if not f or f['znach'] is None or not f['svezho']:
            r['bez_istochnika'].append(f'«{u["kusok"]}»: источник не отвечает ({(f or {}).get("istochnik", "факт не читается")}) — сверить нечем')
        elif u['chislo'] in f['znach']:
            r['ok'] += 1
        else:
            r['rashozhdeniya'].append(f'❗ «{u["kusok"]}»: в источнике {" или ".join(str(x) for x in sorted(f["znach"]))} — {f["istochnik"]}; поправь число или источник')
    return r


TEKST_POLYA = ('text', 'content', 'message', 'caption', 'body')


def tekst_iz_vyzova(syroe):
    """JSON вызова инструмента → (текст, проблема | None). Незнакомая форма — проблема, а не молчаливый «текста нет» (Astra, п.6): ответ только с файлами — не проблема."""
    try:
        j = json.loads(syroe)
    except ValueError:
        return '', 'вызов не разобран как JSON'
    ti = j.get('tool_input') if isinstance(j, dict) else None
    if not isinstance(ti, dict):
        return '', 'в вызове нет tool_input'
    chasti = [ti[k] for k in TEKST_POLYA if isinstance(ti.get(k), str)]
    if not chasti and not ti.get('files'):
        return '', 'в tool_input нет известного поля текста (поля: ' + ', '.join(sorted(ti)) + ')'
    return '\n'.join(chasti), None


def zapisat(res, rezhim, put=None):
    p = put or os.environ.get('CHISLA_ZHURNAL') or ZHURNAL
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(ts=datetime.now(timezone.utc).isoformat(timespec='seconds'), rezhim=rezhim, ok=res['ok'], rashozhdeniya=res['rashozhdeniya'], bez_istochnika=len(res['bez_istochnika']), utv=res.get('utv', 0), chisel=res.get('chisel', 0), problema=res.get('problema')), ensure_ascii=False) + '\n')
    except OSError:
        pass


def itog(put=None, now=None, chasov=48):
    p = put or os.environ.get('CHISLA_ZHURNAL') or ZHURNAL
    now = now or datetime.now(timezone.utc)
    ot = (now - timedelta(hours=chasov)).isoformat(timespec='seconds')
    vsego = rash = bez = nerazobrano = utv = chisel = 0
    try:
        for s in open(p, encoding='utf-8'):
            e = json.loads(s)
            if e['ts'] >= ot:
                vsego += 1
                rash += bool(e['rashozhdeniya'])
                bez += bool(e['bez_istochnika'])
                nerazobrano += bool(e.get('problema'))
                utv += e.get('utv', 0)
                chisel += e.get('chisel', 0)
    except OSError:
        pass
    return dict(provereno=vsego, s_rashozhdeniem=rash, bez_istochnika=bez, ne_razobrano=nerazobrano, utverzhdenij=utv, chisel_v_tekstah=chisel,
                ohvat_pct=(round(100 * utv / chisel) if chisel else None), chasov=chasov)


def main(argv=None, stdin=None, out=None, err=None, fk=None):
    out, err = out or sys.stdout, err or sys.stderr
    ap = argparse.ArgumentParser(prog='chisla')
    ap.add_argument('--tekst-file')
    ap.add_argument('--blok', action='store_true')
    ap.add_argument('--hook', action='store_true')
    ap.add_argument('--itog', action='store_true')
    x = ap.parse_args(argv)
    if x.itog:
        print(json.dumps(itog(), ensure_ascii=False), file=out)
        return 0
    syroe = open(x.tekst_file, encoding='utf-8').read() if x.tekst_file else (stdin or sys.stdin).read()
    tekst, problema = (tekst_iz_vyzova(syroe) if x.hook else (syroe, None))
    res = sverit(tekst, fk if fk is not None else fakty())
    res['problema'] = problema
    zapisat(res, 'blok' if x.blok else 'pometka')
    ne_sverano = ([f'⚠ сверка чисел не прочитала вызов: {problema}; числа не сверены'] if problema else []) + [f'⚠ не сверено: {x_}' for x_ in res['bez_istochnika']]
    soobshchenie = '\n'.join(res['rashozhdeniya'] + ne_sverano)
    if (res['rashozhdeniya'] or ne_sverano) and x.blok:                       # блок не пропускает и то, что сверить нечем (источник молчит, вызов не разобран) — иначе это «разрешено»
        print('ЧИСЛА НЕ СВЕРЕНЫ С ИСТОЧНИКОМ — сообщение не отправлено:\n' + soobshchenie, file=err)
        return 2
    if x.hook:
        if soobshchenie:
            print(json.dumps(dict(hookSpecificOutput=dict(hookEventName='PreToolUse', additionalContext='ЧИСЛА НЕ СВЕРЕНЫ С ИСТОЧНИКОМ (пометка, сообщение не заблокировано; поправь и отправь заново):\n' + soobshchenie)), ensure_ascii=False), file=out)
        return 0
    if soobshchenie:
        print(soobshchenie, file=out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
