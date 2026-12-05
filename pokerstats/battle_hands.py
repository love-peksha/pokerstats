"""Auditable Battle Royale knockouts reconstructed from chip accounting."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from fractions import Fraction
from functools import lru_cache
from itertools import combinations
import re
import sqlite3


def ensure_hand_schema(connection: sqlite3.Connection) -> None:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS battle_hands (
            hand_id TEXT PRIMARY KEY,
            tournament_id TEXT NOT NULL,
            played_at TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            source_archive TEXT NOT NULL,
            source_file TEXT NOT NULL,
            imported_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_battle_hands_tournament ON battle_hands(tournament_id,played_at);
    """)


def split_hands(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?=^Poker Hand #)", text.replace("\r\n", "\n").replace("\r", "\n").strip(), flags=re.M) if part.strip()]


def hand_header(text: str) -> dict:
    match = re.match(r"Poker Hand #(BR\d+): Tournament #(\d+), Mystery Battle Royale \$([\d.]+) Hold'em No Limit - Level(\d+)\([^\n]+\) - (\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})", text)
    if not match:
        raise ValueError("Не распознан заголовок раздачи Mystery Battle Royale.")
    return dict(hand_id=match[1], tournament_id=match[2], buy_in=match[3], level=int(match[4]), played_at=datetime.strptime(match[5], "%Y/%m/%d %H:%M:%S").isoformat(sep=" "))


def insert_hand(connection: sqlite3.Connection, text: str, archive: str, filename: str) -> bool:
    from pokerstats.storage import utc_now_iso
    header = hand_header(text)
    original = connection.execute("SELECT raw_text FROM battle_hands WHERE hand_id=?", (header['hand_id'],)).fetchone()
    if original:
        if original[0] != text:
            raise ValueError(f"Раздача {header['hand_id']} уже есть с другим содержимым.")
        return False
    connection.execute("INSERT INTO battle_hands VALUES (?,?,?,?,?,?,?)", (header['hand_id'], header['tournament_id'], header['played_at'], text, archive, filename, utc_now_iso()))
    return True


def _five_rank(cards: tuple[str, ...]) -> tuple:
    values = sorted(("23456789TJQKA".index(c[0])+2 for c in cards), reverse=True)
    counts = Counter(values)
    groups = sorted(((count,value) for value,count in counts.items()), reverse=True)
    unique = sorted(counts, reverse=True)
    straight = 5 if unique == [14,5,4,3,2] else unique[0] if len(unique)==5 and unique[0]-unique[-1]==4 else 0
    flush = len({c[1] for c in cards})==1
    if straight and flush: return (8,straight)
    if groups[0][0]==4: return (7,groups[0][1],groups[1][1])
    if [g[0] for g in groups]==[3,2]: return (6,groups[0][1],groups[1][1])
    if flush: return (5,*values)
    if straight: return (4,straight)
    if groups[0][0]==3: return (3,groups[0][1],*sorted((v for v in counts if v!=groups[0][1]),reverse=True))
    if [g[0] for g in groups][:2]==[2,2]: return (2,*sorted((v for v,c in counts.items() if c==2),reverse=True),next(v for v,c in counts.items() if c==1))
    if groups[0][0]==2: return (1,groups[0][1],*sorted((v for v,c in counts.items() if c==1),reverse=True))
    return (0,*values)


def _rank(cards: list[str]) -> tuple:
    if len(cards)!=7 or len(set(cards))!=7 or any(not re.fullmatch(r"[2-9TJQKA][cdhs]",c) for c in cards):
        raise ValueError("Недостаточно карт для проверки побочного банка.")
    return max(_five_rank(combo) for combo in combinations(cards,5))


@lru_cache(maxsize=8192)
def analyze_hand(text: str) -> dict:
    header = hand_header(text)
    before, separator, summary = text.partition("*** SUMMARY ***")
    if not separator:
        raise ValueError("Нет итога раздачи.")
    table = re.search(r"^Table '.+' (\d+)-max ", before,re.M)
    if not table or int(table[1]) not in (5,9):
        raise ValueError("Неизвестный этап Battle Royale.")
    stacks = {name:int(amount.replace(',','')) for name,amount in re.findall(r"^Seat \d+: (.+) \(([\d,]+) in chips\)$",before,re.M)}
    if 'Hero' not in stacks:
        raise ValueError("В раздаче нет Hero.")
    put = Counter(); street = Counter(); collected = Counter(); folded = set(); hole = {}
    def amount(value): return int(value.replace(',',''))
    for line in before.splitlines():
        if line.startswith(('*** FLOP ***','*** TURN ***','*** RIVER ***')):
            street.clear()
        refund = re.fullmatch(r"Uncalled bet \(([\d,]+)\) returned to (.+)",line)
        if refund:
            put[refund[2]] -= amount(refund[1]);street[refund[2]] -= amount(refund[1]);continue
        win = re.fullmatch(r"(.+) collected ([\d,]+) from pot",line)
        if win:
            collected[win[1]] += amount(win[2]);continue
        action = re.match(r"^(.+): (.+)$",line)
        if not action or action[1] not in stacks: continue
        name, move = action.groups()
        increment = 0; live = True
        if move=='folds': folded.add(name)
        elif move.startswith('posts the ante '): increment=amount(move.split()[3]); live=False
        elif re.match(r"posts (small|big) blind ",move): increment=amount(move.split()[3])
        elif move.startswith(('bets ','calls ')): increment=amount(move.split()[1])
        elif move.startswith('raises '):
            target=re.match(r"raises [\d,]+ to ([\d,]+)",move)
            if not target: raise ValueError("Не распознана ставка raise.")
            increment=amount(target[1])-street[name]
        elif move.startswith('shows '):
            cards=re.search(r"\[([^]]+)\]",move)
            if cards: hole[name]=cards[1].split()
        elif move!='checks': raise ValueError(f"Неизвестное действие: {move}")
        if increment<0: raise ValueError("Отрицательная ставка.")
        put[name]+=increment
        if live: street[name]+=increment
    pot=re.search(r"^Total pot ([\d,]+) \| Rake 0 \|",summary,re.M)
    if not pot or amount(pot[1])!=sum(put.values()) or sum(put.values())!=sum(collected.values()) or not set(collected)<=set(stacks):
        raise ValueError("Не сошёлся баланс банка.")
    ends={name:start-put[name]+collected[name] for name,start in stacks.items()}
    if any(put[name]<0 or put[name]>start or ends[name]<0 for name,start in stacks.items()):
        raise ValueError("Не сошёлся баланс стеков.")
    board_match=re.search(r"^Board \[([^]]+)\]",summary,re.M)
    board=board_match[1].split() if board_match else []
    victims=[name for name,end in ends.items() if end==0]
    events=[]
    for victim in victims:
        if victim=='Hero': continue
        # The bounty belongs to the winners of the last pot containing the victim's chips.
        eligible=[name for name in stacks if put[name]>=put[victim] and name not in folded]
        if len(eligible)==1: winners=eligible
        elif len(collected)==1:
            winners=list(collected)
            if winners[0] not in eligible: raise ValueError("Победитель не участвует в банке выбывшего.")
        else:
            if any(name not in hole for name in eligible):
                raise ValueError("Не хватает открытых карт для распределения KO между банками.")
            ranks={name:_rank(hole[name]+board) for name in eligible}
            best=max(ranks.values());winners=[name for name,rank in ranks.items() if rank==best]
            if any(collected[name]==0 for name in winners):
                raise ValueError("Карты не совпали с получателями банка.")
        if 'Hero' in winners:
            events.append({'victim':victim,'share':float(Fraction(1,len(winners)))})
    return {**header,'max_seats':int(table[1]),'seated':len(stacks),'table_chips':sum(stacks.values()),'hero_start':stacks['Hero'],'hero_end':ends['Hero'],'events':events,'victims':victims}


def history_facts(connection: sqlite3.Connection) -> dict[str,dict]:
    grouped=defaultdict(list)
    for row in connection.execute("SELECT tournament_id,raw_text FROM battle_hands ORDER BY played_at,hand_id"):
        grouped[row['tournament_id']].append(row['raw_text'])
    return {tid:analyze_history(texts) for tid,texts in grouped.items()}


def analyze_history(texts: list[str]) -> dict:
    hands=[];issues=[]
    for text in texts:
        try: hands.append(analyze_hand(text))
        except ValueError as error: issues.append(f"{hand_header(text)['hand_id']}: {error}")
    hands.sort(key=lambda hand:(hand['played_at'],int(hand['hand_id'][2:])))
    total=sum(len(h['events']) for h in hands)
    paid=sum(e['share'] for h in hands if h['max_seats']==9 for e in h['events'])
    finals=[h for h in hands if h['max_seats']==9]
    continuous=all(a['hero_end']==b['hero_start'] for a,b in zip(hands,hands[1:]))
    if hands and not continuous: issues.append("В цепочке стеков Hero есть разрывы.")
    opening=bool(hands and hands[0]['level']==1 and hands[0]['hero_start']==1000 and hands[0]['max_seats']==5)
    ending=bool(hands and (hands[-1]['hero_end']==0 or hands[-1]['hero_end']==18000))
    total_complete=opening and ending and continuous and not issues
    rush=[h for h in hands if h['max_seats']==5]
    # A KO in the final Rush hand can also carry a bounty. A later Rush hand
    # proves an earlier KO was outside that boundary; a nine-seat final proves
    # all Rush victims finished below ninth. Otherwise retain the ambiguity.
    boundary_ambiguous=bool(rush and rush[-1]['events'] and (not finals or finals[0]['seated']<9))
    boundary_potential=sum(event['share'] for event in rush[-1]['events']) if boundary_ambiguous else 0
    final_complete=bool(finals and finals[0]['seated']==9 and finals[0]['table_chips']==18000 and ending and not issues)
    paid_complete=(final_complete or total_complete) and not boundary_ambiguous
    return {'hand_count':len(texts),'parsed_hand_count':len(hands),'total_observed':total,'paid_observed':paid,'total_complete':bool(total_complete),'paid_complete':bool(paid_complete),'boundary_ambiguous':boundary_ambiguous,'boundary_potential':boundary_potential,'opening':opening,'ending':ending,'issues':issues,'buy_ins':sorted({h['buy_in'] for h in hands}),'hero_end':hands[-1]['hero_end'] if hands else None,'first_at':hands[0]['played_at'] if hands else None,'last_at':hands[-1]['played_at'] if hands else None,'events':[{'hand_id':h['hand_id'],'played_at':h['played_at'],'stage':'final' if h['max_seats']==9 else 'rush',**e} for h in hands for e in h['events']]}
