from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pokerstats.battle import (
    BOUNTIES, average_bounty_micros, build_battle_dashboard, parse_battle_text, update_knockouts,
)
from pokerstats.importer import import_archive_bytes
from pokerstats.server import _parse_game, _build_handler
from pokerstats.storage import TournamentFilters, build_dashboard, ensure_database, open_connection
from test_formats import archive_bytes, tournament_text


def battle_text(tid=1801, place=1, payout="1.97", stake="0.125+0.02+0.105", started="2026/11/29 16:10:00"):
    suffix = {1:"st",2:"nd",3:"rd"}.get(place,"th")
    components = stake.split("+")
    return (
        f"Tournament #{tid}, Mystery Battle Royale $0.25, Hold'em No Limit\n"
        f"Buy-in: ${components[0]}+${components[1]}+${components[2]}\n18 Players\n"
        f"Total Prize Pool: $4.14\nTournament started {started} \n"
        f"{place}{suffix} : Hero, ${payout}\nYou finished the tournament in {place}{suffix} place.\n"
        f"You received a total of ${payout}.\n"
    )


class BattleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name)/"stats.sqlite3"
        ensure_database(self.db)

    def import_rows(self):
        content = archive_bytes({
            "first.txt":battle_text(),
            "ninth.txt":battle_text(1802,9,"0"),
            "tenth.txt":battle_text(1803,10,"0"),
            "spin.txt":tournament_text(6001,6,"1","4","2026/11/29 16:10:00",1,"4"),
        })
        return content,import_archive_bytes(self.db,"mixed.zip",content)

    def test_fractional_cent_buy_in_components_and_total_payout(self):
        record = parse_battle_text(battle_text(),source_file="one.txt",source_archive="one.zip")
        self.assertEqual(record["buy_in_micros"],250000)
        self.assertEqual(record["prize_contribution_micros"],125000)
        self.assertEqual(record["rake_micros"],20000)
        self.assertEqual(record["bounty_contribution_micros"],105000)
        self.assertEqual(record["payout_micros"],1970000)
        self.assertEqual(record["place"],1)
        self.assertEqual(parse_battle_text(battle_text().replace("\n","\r\n"),source_file="a",source_archive="a"),record|{"source_file":"a","source_archive":"a"})
        with self.assertRaises(ValueError):
            parse_battle_text(battle_text().replace("total of $1.97","total of $2"),source_file="a",source_archive="a")

    def test_official_bounty_expectations_use_all_jackpots_and_full_weights(self):
        for stake,expected in ((25,.236249997),(100,.945),(300,2.835),(1000,9.45),(2500,23.6249998)):
            with self.subTest(stake=stake):
                self.assertEqual(sum(weight for _,weight in BOUNTIES[stake]),100000000)
                self.assertAlmostEqual(average_bounty_micros(stake)/1000000,expected,8)
        self.assertIsNone(average_bounty_micros(500))

    def test_mixed_import_and_duplicate_preserve_game_separation(self):
        content,result = self.import_rows()
        self.assertEqual(result.inserted_by_players,{18:3,6:1})
        self.assertEqual(result.parse_error_count,0)
        duplicate=import_archive_bytes(self.db,"again.zip",content)
        self.assertEqual(duplicate.duplicate_count,4)
        self.assertEqual(build_dashboard(self.db,TournamentFilters())["summary"]["total_tournaments"],1)
        self.assertEqual(build_dashboard(self.db,TournamentFilters(players=3))["summary"]["total_tournaments"],0)
        data=build_battle_dashboard(self.db,TournamentFilters())
        self.assertEqual(data["summary"]["total_tournaments"],3)
        self.assertEqual(data["summary"]["final_tables"],2)
        self.assertEqual(data["summary"]["final_table_rate"],66.67)
        self.assertEqual(data["summary"]["total_buy_ins_cents"],75)
        self.assertEqual(data["summary"]["net_profit_cents"],122)
        self.assertEqual(data["summary"]["total_rake_cents"],6)
        self.assertEqual(data["summary"]["main_prizes_cents"],100)
        self.assertEqual(data["summary"]["bounties_cents"],97)

    def test_unknown_ko_is_not_zero_and_manual_ko_replaces_only_random_bounty(self):
        content,_=self.import_rows()
        data=build_battle_dashboard(self.db,TournamentFilters())
        self.assertIsNone(data["summary"]["normalized_profit_cents"])
        self.assertEqual(data["summary"]["missing_ev_tournaments"],1)
        self.assertEqual(data["summary"]["paid_ko_known_tournaments"],2)
        self.assertIsNone(data["summary"]["average_total_knockouts"])
        update_knockouts(self.db,{"tournament_id":"1801","bounty_knockouts":3,"total_knockouts":5})
        data=build_battle_dashboard(self.db,TournamentFilters())
        self.assertAlmostEqual(data["summary"]["normalized_profit_cents"],95.8749991,5)
        self.assertEqual(data["summary"]["net_profit_cents"],122)
        self.assertEqual(data["summary"]["average_paid_knockouts"],1)
        import_archive_bytes(self.db,"reimport.zip",content)
        with open_connection(self.db) as c:
            self.assertEqual(c.execute("SELECT bounty_knockouts FROM battle_tournaments WHERE tournament_id='1801'").fetchone()[0],3)
        update_knockouts(self.db,{"tournament_id":"1801","bounty_knockouts":None,"total_knockouts":None})
        self.assertIsNone(build_battle_dashboard(self.db,TournamentFilters())["summary"]["normalized_profit_cents"])

    def test_ko_validation_and_split_bounty_equivalents(self):
        self.import_rows()
        for payload in (
            {"bounty_knockouts":-1},{"bounty_knockouts":float('nan')},{"bounty_knockouts":True},
            {"bounty_knockouts":0},{"bounty_knockouts":18},{"total_knockouts":1.5},
            {"bounty_knockouts":3,"total_knockouts":2},
        ):
            with self.subTest(payload=payload),self.assertRaises(ValueError):
                update_knockouts(self.db,{"tournament_id":"1801",**payload})
        with self.assertRaises(ValueError):
            update_knockouts(self.db,{"tournament_id":"1802","bounty_knockouts":1})
        with self.assertRaises(ValueError):
            update_knockouts(self.db,{"tournament_id":"6001","bounty_knockouts":1})
        update_knockouts(self.db,{"tournament_id":"1801","bounty_knockouts":.5,"total_knockouts":1})
        one=next(r for r in build_battle_dashboard(self.db,TournamentFilters())["recent_tournaments"] if r['tournament_id']=='1801')
        self.assertAlmostEqual(one['normalized_profit_cents'],86.81249985,5)

    def test_filters_and_empty_battle_do_not_fall_back_to_spin(self):
        self.import_rows()
        data=build_battle_dashboard(self.db,TournamentFilters(buy_in_cents=[100]))
        self.assertEqual(data['summary']['total_tournaments'],0)
        self.assertEqual(data['recent_tournaments'],[])
        self.assertEqual(data['filters']['buy_ins_cents'],[25])
        self.assertIsNone(data['filters']['started_at_min'])
        data=build_battle_dashboard(self.db,TournamentFilters(weekdays=[7],time_slots=['day']))
        self.assertEqual(data['summary']['total_tournaments'],3)
        self.assertEqual(data['filters']['buy_ins_cents'],[25])

    def test_format_api_validation(self):
        self.assertEqual(_parse_game(''), 'spin_gold')
        self.assertEqual(_parse_game('game=battle_royale'), 'battle_royale')
        for query in ('game=all','game=','game=battle_royale&game=spin_gold','game=battle_royale&players=3','game=battle_royale&multiplier=2'):
            with self.subTest(query=query),self.assertRaises(ValueError):_parse_game(query)


class BattleApiTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.db_path=self.root/'stats.sqlite3'
        ensure_database(self.db_path)
        handler=_build_handler(db_path=self.db_path,static_dir=self.root,uploads_dir=self.root/'uploads')
        handler.log_message=lambda *args:None
        self.server=ThreadingHTTPServer(('127.0.0.1',0),handler)
        self.thread=Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01})
        self.thread.start();self.addCleanup(self.stop_server)
        self.url=f'http://127.0.0.1:{self.server.server_port}'

    def stop_server(self):
        self.server.shutdown();self.thread.join(timeout=5);self.server.server_close()

    def test_battle_http_and_ko_editor(self):
        import_archive_bytes(self.db_path,'battle.zip',archive_bytes({'one.txt':battle_text()}))
        with urlopen(self.url+'/api/dashboard?game=battle_royale') as response:data=json.load(response)
        self.assertEqual(data['players'],18)
        self.assertEqual(data['summary']['total_tournaments'],1)
        self.assertIsNone(data['summary']['normalized_profit_cents'])
        payload=json.dumps({'tournament_id':'1801','bounty_knockouts':2,'total_knockouts':3}).encode()
        request=Request(self.url+'/api/battle-royale/knockouts',payload,{'Content-Type':'application/json'})
        with urlopen(request) as response:self.assertTrue(json.load(response)['saved'])
        with urlopen(self.url+'/api/dashboard?game=battle_royale') as response:data=json.load(response)
        self.assertAlmostEqual(data['summary']['normalized_profit_cents'],122.2499994,5)


if __name__=='__main__':unittest.main()
