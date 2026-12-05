from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
import math
from pathlib import Path
import re
import sqlite3

SOURCE_URL = "https://ggpoker.com/poker-games/mystery-battle-royale/"
REFERENCE_DATE = "2026-11-30"
# Official frequencies per 100M bounty draws, verified on REFERENCE_DATE.
BOUNTIES = {
    25: [(5000,30),(250,400),(25,4000),(2.5,3500000),(.5,3600000),(.37,3800000),(.25,4000000),(.18,23000000),(.13,35046650),(.06,27048920)],
    100: [(10000,60),(1000,400),(100,4000),(10,3500000),(2,3600000),(1.5,3800000),(1,4000000),(.75,23000000),(.5,33704460),(.25,28391080)],
    300: [(30000,80),(3000,400),(300,4000),(30,3500000),(6,3600000),(4.5,3800000),(3,4000000),(2.25,23000000),(1.5,32904480),(.75,29191040)],
    1000: [(100000,100),(10000,400),(1000,4000),(100,3500000),(20,3600000),(15,3800000),(10,4000000),(7.5,23000000),(5,32104500),(2.5,29991000)],
    2500: [(250000,100),(25000,400),(2500,4000),(250,3500000),(50,3600000),(37,3800000),(25,4000000),(18,23000000),(13,33618140),(6,28477360)],
}


def micros(value: str | float | int) -> int:
    amount = Decimal(str(value)) * 1_000_000
    if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
        raise ValueError("Некорректная денежная сумма Battle Royale.")
    return int(amount)


def average_bounty_micros(buy_in_cents: int) -> float | None:
    table = BOUNTIES.get(buy_in_cents)
    if not table:
        return None
    assert sum(weight for _, weight in table) == 100_000_000
    return sum(micros(amount) * weight for amount, weight in table) / 100_000_000


@lru_cache(maxsize=4096)
def infer_paid_knockouts(buy_in_cents: int, bounty_micros: int, place: int, total_knockouts: int | None = None) -> dict | None:
    """Conditional estimate: whole bounties, ordinary nine-seat final elimination order.

    Use a uniform prior over admissible KO counts and the published independent
    draw probabilities. Filter impossible sums without renormalizing draw weights.
    Manual values and split bounties are handled outside this model.
    """
    table = BOUNTIES.get(buy_in_cents)
    if table is None or bounty_micros < 0 or bounty_micros % 10_000 or not 1 <= place <= 18:
        return None
    target = bounty_micros // 10_000
    maximum = 8 if place == 1 else max(0, 9 - place)
    if total_knockouts is not None:
        maximum = min(maximum, total_knockouts)
    minimum = 1 if place == 1 or target > 0 else 0
    if minimum > maximum:
        return None
    prizes = tuple(sorted((micros(amount) // 10_000, weight / 100_000_000) for amount,weight in table if micros(amount) <= bounty_micros))
    if not prizes:
        return {"expected":0.0,"minimum":0,"maximum":0,"possible_counts":[0],"most_likely":0,"most_likely_probability_pct":100.0,"hypotheses":[{"knockouts":0,"probability_pct":100.0,"decomposition":[]}]} if target == 0 and minimum == 0 else None
    smallest, largest = prizes[0][0], prizes[-1][0]

    @lru_cache(maxsize=None)
    def likelihood(count: int, remaining: int) -> float:
        if count == 0:
            return 1.0 if remaining == 0 else 0.0
        if remaining < count * smallest or remaining > count * largest:
            return 0.0
        return math.fsum(probability * likelihood(count-1,remaining-prize) for prize,probability in prizes if prize <= remaining)

    @lru_cache(maxsize=None)
    def example(count: int, remaining: int, first: int = 0) -> tuple | None:
        if count == 0:
            return () if remaining == 0 else None
        if first >= len(prizes) or remaining < count * prizes[first][0] or remaining > count * largest:
            return None
        for index in range(first,len(prizes)):
            prize = prizes[index][0]
            if prize > remaining:
                break
            tail = example(count-1,remaining-prize,index)
            if tail is not None:
                return (prize,*tail)
        return None

    masses = {count:likelihood(count,target) for count in range(minimum,maximum+1)}
    masses = {count:mass for count,mass in masses.items() if mass > 0}
    if not masses:
        return None
    total_mass = math.fsum(masses.values())
    probabilities = {count:mass/total_mass for count,mass in masses.items()}
    most_likely = max(probabilities,key=lambda count:(probabilities[count],-count))
    hypotheses = []
    for count,probability in probabilities.items():
        parts = Counter(example(count,target) or ())
        hypotheses.append({"knockouts":count,"probability_pct":probability*100,"decomposition":[{"bounty_cents":prize,"count":quantity} for prize,quantity in sorted(parts.items())]})
    return {
        "expected":math.fsum(count*probability for count,probability in probabilities.items()),
        "minimum":min(probabilities),"maximum":max(probabilities),
        "possible_counts":list(probabilities),"most_likely":most_likely,
        "most_likely_probability_pct":probabilities[most_likely]*100,"hypotheses":hypotheses,
    }


def ensure_battle_schema(connection: sqlite3.Connection) -> None:
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS battle_tournaments (
            tournament_id TEXT PRIMARY KEY,
            tournament_name TEXT NOT NULL,
            buy_in_micros INTEGER NOT NULL,
            prize_contribution_micros INTEGER NOT NULL,
            rake_micros INTEGER NOT NULL,
            bounty_contribution_micros INTEGER NOT NULL,
            players INTEGER NOT NULL,
            prize_pool_micros INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            place INTEGER NOT NULL,
            payout_micros INTEGER NOT NULL,
            source_archive TEXT NOT NULL,
            source_file TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            bounty_knockouts REAL,
            total_knockouts INTEGER,
            ko_updated_at TEXT,
            imported_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_battle_started ON battle_tournaments(started_at);
        CREATE INDEX IF NOT EXISTS idx_battle_buyin ON battle_tournaments(buy_in_micros);
    """)
    from pokerstats.battle_hands import ensure_hand_schema
    ensure_hand_schema(connection)


def parse_battle_text(text: str, *, source_file: str, source_archive: str) -> dict:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    def match(pattern: str) -> re.Match:
        result = re.search(pattern, text, re.M)
        if result is None:
            raise ValueError("Не распознан результат Mystery Battle Royale.")
        return result
    title = match(r"^Tournament #(\d+),\s*(Mystery Battle Royale [^,\n]+),")
    components = match(r"^Buy-in:\s*\$([\d.]+)\+\$([\d.]+)\+\$([\d.]+)\s*$")
    prize, rake, bounty = (micros(part) for part in components.groups())
    players = int(match(r"^(\d+) Players$").group(1))
    place = int(match(r"^You finished (?:the tournament in|in) (\d+)(?:st|nd|rd|th) place\.$").group(1))
    if players != 18 or not 1 <= place <= 18:
        raise ValueError("Поддерживаются результаты Mystery Battle Royale на 18 игроков.")
    payout = micros(match(r"^You received a total of \$([\d.]+)\.$").group(1))
    result = match(r"^(\d+)(?:st|nd|rd|th)\s*:\s*.+?,\s*\$([\d.]+)$")
    if int(result.group(1)) != place or micros(result.group(2)) != payout:
        raise ValueError("Итоговая выплата или место расходятся со строкой результата.")
    total = prize + rake + bounty
    if total <= 0:
        raise ValueError("Бай-ин должен быть положительным.")
    return {
        "tournament_id": title.group(1), "tournament_name": title.group(2),
        "buy_in_micros": total, "prize_contribution_micros": prize,
        "rake_micros": rake, "bounty_contribution_micros": bounty,
        "players": players, "prize_pool_micros": micros(match(r"^Total Prize Pool:\s*\$([\d.]+)$").group(1)),
        "started_at": datetime.strptime(match(r"^Tournament started\s+(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s*$").group(1), "%Y/%m/%d %H:%M:%S").isoformat(sep=" "),
        "place": place, "payout_micros": payout, "source_archive": source_archive,
        "source_file": source_file, "raw_text": text,
    }


def insert_battle(connection: sqlite3.Connection, record: dict) -> bool:
    from pokerstats.storage import utc_now_iso
    values = {**record, "imported_at": utc_now_iso()}
    columns = ", ".join(values)
    cursor = connection.execute(
        f"INSERT OR IGNORE INTO battle_tournaments ({columns}) VALUES ({', '.join('?' for _ in values)})",
        list(values.values()),
    )
    return cursor.rowcount == 1


def enrich(record: dict, hands: dict | None = None) -> dict:
    stake = record["buy_in_micros"] / 10_000
    # The main prize pool has 18 * half the entry, paid 4x/3x/2x to places 1/2/3.
    main_prize = record["buy_in_micros"] * {1:4, 2:3, 3:2}.get(record["place"], 0) if stake in BOUNTIES or record["place"] > 3 else None
    bounty_cash = record["payout_micros"] - main_prize if main_prize is not None else None
    if bounty_cash is not None and bounty_cash < 0:
        main_prize = bounty_cash = None
    hands = dict(hands) if hands else None
    if hands:
        issues = list(hands['issues'])
        if {micros(value) for value in hands['buy_ins']} != {record['buy_in_micros']}:
            issues.append("Бай-ин раздач не совпал с результатом турнира.")
        if hands['first_at'] is not None and hands['first_at'] < record['started_at']:
            issues.append("Раздачи начались раньше турнира.")
        if hands['ending'] and ((hands['hero_end']==18000) != (record['place']==1)):
            issues.append("Последний стек не совпал с итоговым местом.")
        if hands['paid_complete'] and bounty_cash is not None and ((bounty_cash==0) != (hands['paid_observed']==0)):
            issues.append("Оплаченные KO из раздач расходятся с наличием выплаты баунти.")
        if issues:
            hands.update(issues=issues,total_complete=False,paid_complete=False)
        # A complete history bounds the remaining uncertainty to the last Rush
        # hand. Reconcile whole, unsplit KO with the actual bounty sum. Only a
        # single feasible count is exact; probability weights are not used here.
        if hands['total_complete'] and hands['boundary_ambiguous'] and bounty_cash is not None and all(event['share']==1 for event in hands['events']):
            candidates = infer_paid_knockouts(stake,bounty_cash,record['place'],hands['total_observed'])
            possible = [count for count in candidates['possible_counts'] if hands['paid_observed'] <= count <= hands['paid_observed']+hands['boundary_potential']] if candidates else []
            hands['paid_candidates'] = possible
            if len(possible)==1:
                hands['paid_reconciled'] = possible[0]
    paid_ko = record["bounty_knockouts"]
    paid_source = 'manual' if paid_ko is not None else None
    total_ko = record['total_knockouts']
    total_source = 'manual' if total_ko is not None else None
    if total_ko is None and hands and hands['total_complete']:
        total_ko = hands['total_observed']; total_source = 'hand_history'
    if paid_ko is None and hands and hands['paid_complete']:
        paid_ko = hands['paid_observed']; paid_source = 'hand_history'
    if paid_ko is None and hands and hands.get('paid_reconciled') is not None:
        paid_ko = hands['paid_reconciled']; paid_source = 'hand_history_reconciled'
    if paid_ko is None and bounty_cash == 0:
        paid_ko = 0.0; paid_source = 'payout_zero'
    average = average_bounty_micros(stake)
    normalized = main_prize + paid_ko * average if main_prize is not None and paid_ko is not None and average is not None else None
    inference = infer_paid_knockouts(stake,bounty_cash,record["place"],total_ko) if paid_ko is None and bounty_cash is not None else None
    estimated_ko = paid_ko if paid_ko is not None else inference["expected"] if inference else None
    minimum_ko = paid_ko if paid_ko is not None else inference["minimum"] if inference else None
    maximum_ko = paid_ko if paid_ko is not None else inference["maximum"] if inference else None
    def estimated_profit(count):
        return (main_prize + count * average - record["buy_in_micros"])/10_000 if main_prize is not None and count is not None and average is not None else None
    return {
        **record, "buy_in_cents": stake, "payout_cents": record["payout_micros"] / 10_000,
        "manual_total_knockouts":record['total_knockouts'],"total_knockouts":total_ko,
        "paid_ko_source":paid_source,"total_ko_source":total_source,"hand_history":hands,
        "main_prize_cents": main_prize / 10_000 if main_prize is not None else None,
        "bounty_cash_cents": bounty_cash / 10_000 if bounty_cash is not None else None,
        "average_bounty_cents": average / 10_000 if average is not None else None,
        "paid_knockouts": paid_ko, "normalized_payout_cents": normalized / 10_000 if normalized is not None else None,
        "profit_cents": (record["payout_micros"] - record["buy_in_micros"]) / 10_000,
        "normalized_profit_cents": (normalized - record["buy_in_micros"]) / 10_000 if normalized is not None else None,
        "ko_inference":inference,"estimated_paid_knockouts":estimated_ko,
        "paid_knockouts_minimum":minimum_ko,"paid_knockouts_maximum":maximum_ko,
        "estimated_normalized_profit_cents":estimated_profit(estimated_ko),
        "normalized_profit_minimum_cents":estimated_profit(minimum_ko),
        "normalized_profit_maximum_cents":estimated_profit(maximum_ko),
        "final_table": record["place"] <= 9,
    }


def _filtered_rows(connection: sqlite3.Connection, filters) -> list[dict]:
    clauses = []; values = []
    if filters.buy_in_cents:
        clauses.append(f"buy_in_micros IN ({','.join('?' for _ in filters.buy_in_cents)})")
        values.extend(int(Decimal(str(value)) * 10_000) for value in filters.buy_in_cents)
    for column, value, operator in (("started_at",filters.started_at_from,">="),("started_at",filters.started_at_to,"<=")):
        if value is not None:
            clauses.append(f"{column} {operator} ?"); values.append(value)
    if filters.weekdays:
        clauses.append("((CAST(strftime('%w',started_at) AS INTEGER)+6)%7)+1 IN (" + ','.join('?' for _ in filters.weekdays) + ")")
        values.extend(filters.weekdays)
    if filters.time_slots:
        from pokerstats.storage import TIME_SLOT_SQL_EXPRESSION
        clauses.append(f"{TIME_SLOT_SQL_EXPRESSION} IN ({','.join('?' for _ in filters.time_slots)})")
        values.extend(filters.time_slots)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return [dict(row) for row in connection.execute(f"SELECT * FROM battle_tournaments {where} ORDER BY started_at, tournament_id", values)]


def _summary(rows: list[dict]) -> dict:
    n = len(rows); finals = sum(row["final_table"] for row in rows)
    buyins = sum(row["buy_in_cents"] for row in rows)
    actual = sum(row["profit_cents"] for row in rows)
    normalized_rows = [row for row in rows if row["normalized_profit_cents"] is not None]
    paid_known = [row for row in rows if row["paid_knockouts"] is not None]
    total_known = [row for row in rows if row["total_knockouts"] is not None]
    normalized = sum(row["normalized_profit_cents"] for row in rows) if len(normalized_rows) == n else None
    estimates = [row for row in rows if row["estimated_normalized_profit_cents"] is not None]
    def complete_sum(field):
        return math.fsum(row[field] for row in rows) if all(row[field] is not None for row in rows) else None
    estimated_normalized = complete_sum("estimated_normalized_profit_cents")
    estimated_ko = complete_sum("estimated_paid_knockouts")
    def rate(value, total=n): return round(value / total * 100, 2) if total else 0
    return {
        "total_tournaments": n, "final_tables": finals, "final_table_rate": rate(finals),
        "wins": sum(row["place"] == 1 for row in rows), "top_three": sum(row["place"] <= 3 for row in rows),
        "win_rate": rate(sum(row["place"] == 1 for row in rows)),
        "top_three_rate": rate(sum(row["place"] <= 3 for row in rows)),
        "average_place": round(sum(row["place"] for row in rows) / n, 2) if n else 0,
        "average_final_place": round(sum(row["place"] for row in rows if row["final_table"]) / finals, 2) if finals else None,
        "cash_rate": rate(sum(row["payout_cents"] > 0 for row in rows)),
        "total_buy_ins_cents": buyins, "total_payout_cents": sum(row["payout_cents"] for row in rows),
        "main_prizes_cents": sum(row["main_prize_cents"] for row in rows) if all(row["main_prize_cents"] is not None for row in rows) else None,
        "bounties_cents": sum(row["bounty_cash_cents"] for row in rows) if all(row["bounty_cash_cents"] is not None for row in rows) else None,
        "net_profit_cents": actual, "roi_pct": round(actual / buyins * 100, 2) if buyins else 0,
        "total_rake_cents": sum(row["rake_micros"] for row in rows) / 10_000,
        "normalized_profit_cents": normalized, "normalized_roi_pct": round(normalized / buyins * 100, 2) if normalized is not None and buyins else None,
        "normalized_known_tournaments": len(normalized_rows), "missing_ev_tournaments": n-len(normalized_rows),
        "paid_ko_known_tournaments": len(paid_known), "total_ko_known_tournaments": len(total_known),
        "paid_knockouts": sum(row["paid_knockouts"] for row in paid_known) if len(paid_known) == n else None,
        "average_paid_knockouts": round(sum(row["paid_knockouts"] for row in paid_known) / n, 3) if n and len(paid_known) == n else None,
        "average_total_knockouts": round(sum(row["total_knockouts"] for row in total_known) / n, 3) if n and len(total_known) == n else None,
        "known_total_knockouts":sum(row['total_knockouts'] for row in total_known),
        "average_known_total_knockouts":sum(row['total_knockouts'] for row in total_known)/len(total_known) if total_known else None,
        "hand_history_tournaments":sum(row['hand_history'] is not None for row in rows),
        "hand_history_count":sum(row['hand_history']['hand_count'] for row in rows if row['hand_history']),
        "complete_hand_histories":sum(bool(row['hand_history'] and row['hand_history']['total_complete']) for row in rows),
        "estimated_normalized_profit_cents":estimated_normalized,
        "normalized_profit_minimum_cents":complete_sum("normalized_profit_minimum_cents"),
        "normalized_profit_maximum_cents":complete_sum("normalized_profit_maximum_cents"),
        "estimated_paid_knockouts":estimated_ko,
        "paid_knockouts_minimum":complete_sum("paid_knockouts_minimum"),
        "paid_knockouts_maximum":complete_sum("paid_knockouts_maximum"),
        "estimated_average_paid_knockouts":estimated_ko/n if estimated_ko is not None and n else None,
        "estimated_tournaments":sum(row["ko_inference"] is not None for row in rows),
        "unambiguous_inferred_tournaments":sum(row["ko_inference"] is not None and len(row["ko_inference"]["possible_counts"])==1 for row in rows),
        "model_covered_tournaments":len(estimates),"model_missing_tournaments":n-len(estimates),
    }


def build_battle_dashboard(db_path: Path, filters) -> dict:
    from pokerstats.storage import open_connection, copy_filters
    from pokerstats.battle_hands import history_facts
    with open_connection(db_path) as connection:
        hands = history_facts(connection)
        rows = [enrich(row,hands.get(row['tournament_id'])) for row in _filtered_rows(connection, filters)]
        options = {}
        for dimension, key in (("buy_in_cents","buy_ins_cents"),("weekdays","weekdays"),("time_slots","time_slots")):
            kwargs = {"include_buy_in": dimension != "buy_in_cents", "include_weekdays": dimension != "weekdays", "include_time_slots": dimension != "time_slots"}
            candidates = _filtered_rows(connection, copy_filters(filters, **kwargs))
            if key == "buy_ins_cents": values = {row["buy_in_micros"] / 10_000 for row in candidates}
            elif key == "weekdays": values = {datetime.fromisoformat(row["started_at"]).isoweekday() for row in candidates}
            else: values = {("night","morning","day","evening")[datetime.fromisoformat(row["started_at"]).hour//6] for row in candidates}
            options[key] = sorted(values) if key != "time_slots" else [slot for slot in ("night","morning","day","evening") if slot in values]
        bounds = _filtered_rows(connection, copy_filters(filters, include_started_at=False))
    options.update({"multipliers":[], "prize_pools_cents":[], "started_at_min":bounds[0]["started_at"] if bounds else None,"started_at_max":bounds[-1]["started_at"] if bounds else None})
    summary = _summary(rows)
    places = Counter(row["place"] for row in rows)
    by_stake = defaultdict(list)
    for row in rows: by_stake[row["buy_in_cents"]].append(row)
    actual = 0; normalized = 0; estimated_normalized = 0; cumulative_buyins = 0; cumulative_rake = 0; trend = []
    for index, row in enumerate(rows, 1):
        actual += row["profit_cents"]
        cumulative_buyins += row["buy_in_cents"]
        cumulative_rake += row["rake_micros"] / 10_000
        if summary["normalized_profit_cents"] is not None: normalized += row["normalized_profit_cents"]
        if summary["estimated_normalized_profit_cents"] is not None: estimated_normalized += row["estimated_normalized_profit_cents"]
        trend.append({"index":index,"actual_profit_cents":actual,"normalized_profit_cents":normalized if summary["normalized_profit_cents"] is not None else None,"estimated_normalized_profit_cents":estimated_normalized if summary["estimated_normalized_profit_cents"] is not None else None,"buy_ins_cents":cumulative_buyins,"rake_cents":cumulative_rake})
    recent = [{key:value for key,value in row.items() if key not in {"raw_text"}} for row in reversed(rows)]
    return {
        "players":18,"game":"battle_royale","summary":summary,"filters":options,
        "distribution":[{"place":place,"count":places[place],"percentage":round(places[place]/len(rows)*100,2) if rows else 0,"final_percentage":round(places[place]/summary["final_tables"]*100,2) if summary["final_tables"] and place<=9 else 0} for place in range(1,19)],
        "stakes":[{"buy_in_cents":stake,**_summary(items)} for stake,items in sorted(by_stake.items())],
        "trend":trend,"recent_tournaments":recent,
        "references":[{"buy_in_cents":stake,"average_bounty_cents":average_bounty_micros(stake)/10_000,"prizes":[{"payout_cents":amount*100,"weight":weight,"probability_pct":weight/1_000_000} for amount,weight in table]} for stake,table in BOUNTIES.items()],
        "source_url":SOURCE_URL,"reference_date":REFERENCE_DATE,
    }


def update_knockouts(db_path: Path, payload: dict) -> dict:
    from pokerstats.storage import open_connection, utc_now_iso
    tournament_id = str(payload.get("tournament_id", ""))
    def number(name, integer=False):
        value = payload.get(name)
        if value is None or value == "": return None
        if isinstance(value, bool) or not isinstance(value, (float,int)) or not math.isfinite(value) or not 0 <= value <= 17 or (integer and int(value)!=value):
            raise ValueError("KO должны быть числом от 0 до 17; все KO — целым числом.")
        return int(value) if integer else float(value)
    paid = number("bounty_knockouts"); total = number("total_knockouts", True)
    if paid is not None and total is not None and paid > total:
        raise ValueError("Оплаченных KO не может быть больше, чем всех KO.")
    with open_connection(db_path) as connection:
        original = connection.execute("SELECT * FROM battle_tournaments WHERE tournament_id=?", (tournament_id,)).fetchone()
        if original is None: raise ValueError("Турнир Battle Royale не найден.")
        row = enrich(dict(original))
        if paid is not None and row["bounty_cash_cents"] is not None and ((row["bounty_cash_cents"]==0 and paid>0) or (row["bounty_cash_cents"]>0 and paid==0)):
            raise ValueError("Число оплаченных KO противоречит фактической сумме баунти.")
        connection.execute("UPDATE battle_tournaments SET bounty_knockouts=?, total_knockouts=?, ko_updated_at=? WHERE tournament_id=?", (paid,total,utc_now_iso(),tournament_id))
        connection.commit()
    return {"saved":True,"tournament_id":tournament_id}
