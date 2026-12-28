"""Z113: учёт расхода запросов к Azure Astra (советник, рабочие, Codex CLI). Режимы: pered (проверка суточного потолка до запроса) | posle <папка-результата> <файл-вопроса>
(строка расхода в журнал). Журнал: rashod-azure.tsv (время, служба, модель, вход, из кэша, выход, долл., вопрос, ответ). День — по Лондону.
Цены — НЕ здесь: одна формула и одна таблица с сторожем (`azure_storozh.cena_zaprosa`, четыре цены Azure: вход, чтение кэша, запись кэша, выход; длинный контекст не учтён).
Круг 1 Astra по Azure, п. 4 (25.12): прежняя копия считала весь вход запроса по длинной ступени 16/60, если он больше 200 тыс. токенов, — но 200 тыс. были суммой за все ходы
Codex, а не одним запросом, и завышала расход почти вдвое (ad2-krug1: 2,37 вместо около 1,4 долл.)."""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import azure_storozh as AZ  # noqa: E402  — рядом, как у сторожа
import gpt_vorota as V  # noqa: E402  — Z113 2.4: общий замок и резерв до запроса

ZHURNAL = '/home/pakar/remlab-logs/T-20261222-azure/rashod-azure.tsv'
REZERVY = '/home/pakar/remlab-logs/T-20261222-azure/gpt-rezervy.json'   # резервы ворот (режим — рядом, файл `.rezhim`; нет файла — «schitaet»: только считает)
NA_ZAPROS = 1.0       # запас на один запрос: не начинать, если до потолка меньше
MODEL = 'gpt-6.3-astra'


def seichas():
    return datetime.now(ZoneInfo('Europe/London'))


def _za(prefiks):
    s = 0.0
    try:
        for ln in open(ZHURNAL, encoding='utf-8'):
            c = ln.rstrip('\n').split('\t')
            if len(c) >= 7 and c[0].startswith(prefiks) and c[1] == 'gpt':
                s += float(c[6])
    except FileNotFoundError:
        pass
    return s


def za_segodnya():
    return _za(seichas().strftime('%Y-%m-%d'))


def za_mesyac():
    return _za(seichas().strftime('%Y-%m'))


def otsenka_sverhu(vhod_tokenov, vyhod_tokenov):
    """Верхняя оценка цены запроса: весь вход как запись в кэш (самая дорогая цена), без чтения из кэша — по формуле и таблице сторожа."""
    return AZ.cena_zaprosa(MODEL, int(vhod_tokenov), 0, int(vyhod_tokenov))


def vorota(id_, summa):
    """Резерв в воротах ДО запроса. Возвращает (код, строка): в «schitaet»/«proverka» запрос идёт всегда (строка — «отказал бы»), в «otkazy» отказ даёт код 1."""
    try:
        r = V.zarezervirovat(REZERVY, ZHURNAL, id_, summa, datetime.now(V.timezone.utc), REZERVY + '.rezhim')
    except V.Otkaz as e:
        return 1, f'ворота GPT: СТОП — {e}'
    if r['reshenie'] == 'otkazano':
        return 0, f'ворота GPT ({r["rezhim"]}): отказал бы — {"; ".join(r["prichiny"])}; запрос идёт, резерв {summa:.2f} долл. держится до закрытия'
    return 0, f'ворота GPT ({r["rezhim"]}): резерв {summa:.2f} долл. под номером {id_}'


def pered(id_=None, summa=None):
    s = za_segodnya()
    m = za_mesyac()
    SUTKI, MESYAC, pometki = V.predely()                                     # потолки — из порогов сторожа (gpt_sutki, potolki.gpt), нет файла — 30 и 1000 с пометкой
    for p in pometki:
        print('ПОМЕТКА: ' + p)
    print(f'расход gpt за сегодня (по Лондону): {s:.2f} из {SUTKI:.0f} долл.; за месяц {m:.2f} из {MESYAC:.0f}')
    if s + NA_ZAPROS > SUTKI:
        print(f'СТОП: до суточного потолка {SUTKI:.0f} осталось меньше {NA_ZAPROS:.0f} долл. — запрос не делаю')
        return 1
    if m + NA_ZAPROS > MESYAC:
        print(f'СТОП: до месячного потолка {MESYAC:.0f} осталось меньше {NA_ZAPROS:.0f} долл. — запрос не делаю')
        return 1
    if id_:                                                                 # с номером запроса — ещё и резерв в воротах (старые проверки выше остаются как были)
        rc, stroka = vorota(id_, NA_ZAPROS if summa is None else summa)
        print(stroka)
        return rc
    return 0


def tokeny_papki(papka):
    """Сумма токенов всех ходов Codex в папке результата: (вход всего, из кэша, выход)."""
    vh = ch = vy = 0
    try:
        for ln in open(os.path.join(papka, 'sobytiya.jsonl'), encoding='utf-8'):
            try:
                x = json.loads(ln)
            except ValueError:
                continue
            if x.get('type') == 'turn.completed':
                u = x.get('usage', {})
                vh += u.get('input_tokens', 0)
                ch += u.get('cached_input_tokens', 0)
                vy += u.get('output_tokens', 0)
    except FileNotFoundError:
        pass
    return vh, ch, vy


def posle(papka, vopros, id_=None):
    vh, ch, vy = tokeny_papki(papka)
    doll = AZ.cena_zaprosa(MODEL, vh, ch, vy)
    ok = os.path.isfile(os.path.join(papka, 'otvet.md')) and os.path.getsize(os.path.join(papka, 'otvet.md')) > 0
    st = f'{seichas().strftime("%Y-%m-%d %H:%M")}\tgpt\t{MODEL}\t{vh}\t{ch}\t{vy}\t{doll:.4f}\t{vopros}\t{papka}/otvet.md' + ('' if ok else '\t(ответа нет)')
    with open(ZHURNAL, 'a', encoding='utf-8') as f:
        f.write(st + '\n')
    SUTKI, _, pometki = V.predely()
    for p in pometki:
        print('ПОМЕТКА: ' + p)
    print(f'расход: вход {vh} (из кэша {ch}), выход {vy}, около {doll:.3f} долл.; за сегодня {za_segodnya():.2f} из {SUTKI:.0f}')
    if id_:                                                                 # строка расхода уже в журнале — закрываем резерв фактом, ровно раз
        try:
            print(f'ворота GPT: резерв {id_} — {V.zakryt(REZERVY, id_, doll, datetime.now(V.timezone.utc))}')
        except V.Otkaz as e:
            print(f'ворота GPT: резерв {id_} не закрыт — {e}')
    return 0


if __name__ == '__main__':
    if sys.argv[1:2] == ['pered']:
        # pered [<номер запроса> [<вход токенов> <выход токенов>]]
        a = sys.argv[2:]
        sm = otsenka_sverhu(a[1], a[2]) if len(a) >= 3 else None
        sys.exit(pered(a[0] if a else None, sm))
    if sys.argv[1:2] == ['posle'] and len(sys.argv) >= 4:
        sys.exit(posle(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) >= 5 else None))
    sys.exit('режимы: pered [<номер> [<вход> <выход>]] | posle <папка> <файл-вопроса> [<номер>]')
