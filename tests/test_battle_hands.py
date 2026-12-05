import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pokerstats.battle import build_battle_dashboard, update_knockouts
from pokerstats.battle_hands import analyze_hand, analyze_history, hand_header
from pokerstats.importer import import_archive_bytes
from pokerstats.storage import ensure_database, open_connection, TournamentFilters
from test_battle import battle_text
from test_formats import archive_bytes


def hand(number, stacks, actions, winnings, *, seats=9, level=6, summary="", cards="", tid=1801):
    return (
        f"Poker Hand #BR{number}: Tournament #{tid}, Mystery Battle Royale $0.25 Hold'em No Limit - Level{level}(10/20(4)) - 2026/11/29 16:10:{number:02d}\n"
        f"Table '1' {seats}-max Seat #1 is the button\n"
        + ''.join(f"Seat {i}: {name} ({stack:,} in chips)\n" for i,(name,stack) in enumerate(stacks.items(),1))
        + actions + '\n' + cards + '\n*** SHOWDOWN ***\n'
        + ''.join(f"{name} collected {value:,} from pot\n" for name,value in winnings)
        + f"*** SUMMARY ***\nTotal pot {sum(v for _,v in winnings):,} | Rake 0 | Jackpot 0\n" + summary
    ).strip()


def complete_history(tid=1801):
    first=hand(1,{'Hero':1000,'A':1000},'Hero: posts big blind 20\nA: posts small blind 10\nA: folds\nUncalled bet (10) returned to Hero',[('Hero',20)],seats=5,level=1,tid=tid)
    second=hand(2,{'Hero':1010,'B':1000},'Hero: bets 1,010 and is all-in\nB: calls 1,000 and is all-in\nUncalled bet (10) returned to Hero',[('Hero',2000)],tid=tid)
    third=hand(3,{'Hero':2010,'C':15990},'Hero: bets 2,010 and is all-in\nC: calls 2,010',[('C',4020)],tid=tid)
    return [first,second,third]


class HandAccountingTests(unittest.TestCase):
    def test_raises_antes_refund_and_elimination(self):
        text=hand(1,{'Hero':1000,'A':600},'Hero: posts the ante 10\nA: posts the ante 10\nHero: posts small blind 10\nA: posts big blind 20\nHero: raises 980 to 990 and is all-in\nA: calls 570 and is all-in\nUncalled bet (400) returned to Hero',[('Hero',1200)])
        result=analyze_hand(text)
        self.assertEqual(result['hero_end'],1600)
        self.assertEqual(result['events'],[{'victim':'A','share':1.0}])

    def test_main_pot_winner_does_not_get_side_pot_knockout(self):
        text=hand(1,{'Hero':500,'A':1000,'B':1000},'Hero: bets 500 and is all-in\nA: calls 500\nB: raises 500 to 1,000 and is all-in\nA: calls 500 and is all-in',[('Hero',1500),('A',1000)],cards='Hero: shows [As Ac]\nA: shows [Ks Kc]\nB: shows [Qs Qc]',summary='Board [2d 3h 7s 8c 9d]')
        self.assertEqual(analyze_hand(text)['victims'],['B'])
        self.assertEqual(analyze_hand(text)['events'],[])
        # If Hero owns the deeper winning stack, that last side pot gives Hero the KO.
        deep=re.sub(r'\bA\b','Hero',text.replace('Hero','TEMP')).replace('TEMP','A')
        self.assertEqual(analyze_hand(deep)['events'],[{'victim':'B','share':1.0}])

    def test_split_last_pot_counts_half_paid_bounty(self):
        text=hand(1,{'Hero':1000,'A':1000,'B':500},'Hero: bets 1,000 and is all-in\nA: calls 1,000 and is all-in\nB: calls 500 and is all-in',[('Hero',750),('A',750),('Hero',500),('A',500)],cards='Hero: shows [2c 3c]\nA: shows [4d 5d]\nB: shows [6c 7c]',summary='Board [Ts Js Qs Ks As]')
        # Everybody ties the main pot, so B survives; no KO is awarded.
        with self.assertRaises(ValueError):analyze_hand(text)
        text=text.replace('Board [Ts Js Qs Ks As]','Board [Td Jd Qd Kd 9s]').replace('[2c 3c]','[Ac 3c]').replace('[4d 5d]','[Ah 5c]')
        self.assertEqual(analyze_hand(text)['events'],[{'victim':'B','share':.5}])

    def test_bad_accounting_is_rejected_and_partial_history_is_not_exact(self):
        first,second,third=complete_history()
        self.assertTrue(analyze_history([third,first,second])['total_complete'])
        self.assertEqual(analyze_history([third,first,second])['paid_observed'],1)
        self.assertFalse(analyze_history([second,third])['total_complete'])
        facts=analyze_history([first,third])
        self.assertFalse(facts['total_complete']);self.assertTrue(facts['issues'])
        with self.assertRaises(ValueError):analyze_hand(second.replace('Total pot 2,000','Total pot 2,001'))

    def test_last_rush_knockout_is_not_automatically_unpaid(self):
        rush=hand(1,{'Hero':1000,'A':1000},'Hero: bets 1,000 and is all-in\nA: calls 1,000 and is all-in',[('Hero',2000)],seats=5,level=1)
        end=hand(2,{'Hero':2000,'B':16000},'Hero: bets 2,000 and is all-in\nB: calls 2,000',[('B',4000)])
        facts=analyze_history([rush,end])
        self.assertTrue(facts['total_complete']);self.assertTrue(facts['boundary_ambiguous'])
        self.assertFalse(facts['paid_complete'])


class HandImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/'stats.sqlite3';ensure_database(self.db)

    def dashboard(self): return build_battle_dashboard(self.db,TournamentFilters())

    def test_boundary_bounty_uses_only_unique_count_from_complete_hands_and_payout(self):
        for tid,payout,expected in ((1811,'.81',2),(1812,'.63',1),(1813,'1.00',None),(1814,'.64',None)):
            with self.subTest(payout=payout):
                rush=hand(1,{'Hero':1000,'A':1000},'Hero: bets 1,000 and is all-in\nA: calls 1,000 and is all-in',[('Hero',2000)],seats=5,level=1,tid=tid)
                final=hand(2,{'Hero':2000,'B':1000,'C':6000,'D':9000},'Hero: bets 2,000\nB: calls 1,000 and is all-in\nC: folds\nD: folds\nUncalled bet (1,000) returned to Hero',[('Hero',2000)],tid=tid)
                end=hand(3,{'Hero':3000,'C':6000,'D':9000},'Hero: bets 3,000 and is all-in\nC: calls 3,000\nD: folds',[('C',6000)],tid=tid)
                # Hand IDs are globally unique, even across tournaments.
                texts=[text.replace(f'#BR{i}:',f'#BR{tid}{i}:') for i,text in enumerate([rush,final,end],1)]
                import_archive_bytes(self.db,f'{tid}.zip',archive_bytes({'h.txt':'\n\n'.join(texts),'r.txt':battle_text(tid,3,payout)}))
                row=next(row for row in self.dashboard()['recent_tournaments'] if row['tournament_id']==str(tid))
                self.assertEqual(row['total_knockouts'],2)
                self.assertEqual(row['paid_knockouts'],expected)
                self.assertIsNone(row['bounty_knockouts'])
                self.assertTrue(row['hand_history']['boundary_ambiguous'])
                if expected is not None:
                    self.assertEqual(row['paid_ko_source'],'hand_history_reconciled')
                    self.assertEqual(row['hand_history']['paid_reconciled'],expected)
                    self.assertIsNone(row['ko_inference'])
                else:
                    self.assertIsNone(row['normalized_profit_cents'])
                    self.assertNotIn('paid_reconciled',row['hand_history'])

    def test_boundary_reconciliation_does_not_promote_partial_history_to_exact(self):
        rush=hand(1,{'Hero':1500,'A':500},'Hero: bets 500\nA: calls 500 and is all-in',[('Hero',1000)],seats=5,tid=1801)
        final=hand(2,{'Hero':2000,'B':1000},'Hero: bets 1,000\nB: calls 1,000 and is all-in',[('Hero',2000)],tid=1801)
        end=hand(3,{'Hero':3000,'C':15000},'Hero: bets 3,000 and is all-in\nC: calls 3,000',[('C',6000)],tid=1801)
        import_archive_bytes(self.db,'partial-boundary.zip',archive_bytes({'h.txt':'\n\n'.join([rush,final,end]),'r.txt':battle_text(1801,3,'.81')}))
        row=self.dashboard()['recent_tournaments'][0]
        self.assertFalse(row['hand_history']['total_complete'])
        self.assertIsNone(row['paid_knockouts']);self.assertIsNone(row['normalized_profit_cents'])

    def test_hands_before_results_overlap_dedup_manual_priority_and_clear(self):
        hh=complete_history();content=archive_bytes({'hands.txt':'\n\n'.join(reversed(hh))})
        first=import_archive_bytes(self.db,'hands.zip',content)
        self.assertEqual(first.hands_inserted_count,3);self.assertEqual(first.inserted_count,0)
        self.assertEqual(self.dashboard()['summary']['total_tournaments'],0)
        self.assertEqual(import_archive_bytes(self.db,'same.zip',content).hands_duplicate_count,3)
        result=archive_bytes({'results.txt':battle_text(place=4,payout='.13')})
        import_archive_bytes(self.db,'results.zip',result)
        d=self.dashboard();s=d['summary'];row=d['recent_tournaments'][0]
        self.assertEqual(row['total_knockouts'],1);self.assertEqual(row['paid_knockouts'],1)
        self.assertEqual(row['paid_ko_source'],'hand_history');self.assertIsNone(row['bounty_knockouts'])
        self.assertEqual(s['estimated_tournaments'],0);self.assertEqual(s['hand_history_count'],3)
        self.assertAlmostEqual(s['normalized_profit_cents'],-1.3750003)
        update_knockouts(self.db,{'tournament_id':'1801','bounty_knockouts':2,'total_knockouts':3})
        self.assertEqual(self.dashboard()['recent_tournaments'][0]['paid_ko_source'],'manual')
        update_knockouts(self.db,{'tournament_id':'1801','bounty_knockouts':None,'total_knockouts':None})
        self.assertEqual(self.dashboard()['recent_tournaments'][0]['paid_knockouts'],1)
        with open_connection(self.db) as c:
            self.assertEqual(c.execute('select count(*) from tournaments').fetchone()[0],0)
            self.assertEqual(c.execute('select count(*) from battle_hands').fetchone()[0],3)

    def test_partial_and_failed_file_do_not_claim_zero_or_leave_half_a_file(self):
        hh=complete_history();import_archive_bytes(self.db,'r.zip',archive_bytes({'r.txt':battle_text(place=4,payout='.13')}))
        import_archive_bytes(self.db,'partial.zip',archive_bytes({'hh.txt':'\n\n'.join(hh[1:])}))
        row=self.dashboard()['recent_tournaments'][0]
        self.assertIsNone(row['total_knockouts']);self.assertIsNone(row['paid_knockouts'])
        self.assertEqual(row['hand_history']['total_observed'],1)
        bad=hh[0]+'\n\n'+hh[1].replace('Tournament #1801,','Tournament INVALID,')
        r=import_archive_bytes(self.db,'bad.zip',archive_bytes({'bad.txt':bad}))
        self.assertEqual(r.parse_error_count,1)
        self.assertEqual(self.dashboard()['summary']['hand_history_count'],2)
        with open_connection(self.db) as c:
            self.assertIsNone(c.execute('select hand_id from battle_hands where hand_id=?',(hand_header(hh[0])['hand_id'],)).fetchone())

    def test_conflicting_hand_does_not_overwrite_existing_and_spin_hands_skipped(self):
        hh=complete_history()
        import_archive_bytes(self.db,'first.zip',archive_bytes({'hh.txt':hh[0]}))
        r=import_archive_bytes(self.db,'conflict.zip',archive_bytes({'hh.txt':hh[0].replace('Hero: posts big blind 20','Hero: posts big blind 40'),'spin.txt':hh[0].replace('Mystery Battle Royale','Spin & Gold')}))
        self.assertEqual(r.parse_error_count,1);self.assertEqual(r.filtered_count,1)
        with open_connection(self.db) as c:self.assertEqual(c.execute('select raw_text from battle_hands').fetchone()[0],hh[0])


if __name__=='__main__':unittest.main()
