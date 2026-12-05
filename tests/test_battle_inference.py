from collections import Counter
from itertools import combinations_with_replacement
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pokerstats.battle import (
    BOUNTIES, average_bounty_micros, build_battle_dashboard, infer_paid_knockouts, micros, update_knockouts,
)
from pokerstats.importer import import_archive_bytes
from pokerstats.storage import TournamentFilters, ensure_database, open_connection
from test_battle import battle_text
from test_formats import archive_bytes


class InferenceTests(unittest.TestCase):
    def test_unique_sums_and_examples(self):
        for cents,place,knockouts in ((13,3,1),(12,2,2),(19,4,2)):
            with self.subTest(cents=cents):
                result=infer_paid_knockouts(25,cents*10000,place)
                self.assertEqual(result['possible_counts'],[knockouts])
                self.assertEqual(result['expected'],knockouts)
                self.assertEqual(result['hypotheses'][0]['probability_pct'],100)
                parts=result['hypotheses'][0]['decomposition']
                self.assertEqual(sum(p['bounty_cents']*p['count'] for p in parts),cents)
                self.assertEqual(sum(p['count'] for p in parts),knockouts)

    def test_published_draw_weights_not_uniform_decompositions(self):
        result=infer_paid_knockouts(25,180000,4)
        one=.23
        three=.2704892**3
        self.assertEqual(result['possible_counts'],[1,3])
        self.assertAlmostEqual(result['expected'],(one+3*three)/(one+three),12)
        self.assertEqual(result['most_likely'],1)

    def test_ambiguous_sum_matches_independent_multiset_enumeration(self):
        result=infer_paid_knockouts(25,970000,1)
        coins={micros(prize)//10000:weight/100000000 for prize,weight in BOUNTIES[25] if prize<=.97}
        masses={}
        for k in range(1,9):
            terms=[]
            for sequence in combinations_with_replacement(coins,k):
                if sum(sequence)!=97:continue
                counts=Counter(sequence)
                permutations=math.factorial(k)/math.prod(math.factorial(n) for n in counts.values())
                terms.append(permutations*math.prod(coins[coin]**n for coin,n in counts.items()))
            mass=math.fsum(terms)
            if mass:masses[k]=mass
        normalizer=math.fsum(masses.values())
        self.assertEqual(result['possible_counts'],[5,7,8])
        self.assertEqual(result['most_likely'],7)
        self.assertAlmostEqual(result['expected'],sum(k*p for k,p in masses.items())/normalizer,11)
        for hypothesis in result['hypotheses']:
            self.assertAlmostEqual(hypothesis['probability_pct'],masses[hypothesis['knockouts']]/normalizer*100,10)
            self.assertEqual(sum(p['bounty_cents']*p['count'] for p in hypothesis['decomposition']),97)

    def test_place_and_entered_total_knockouts_restrict_counts(self):
        self.assertEqual(infer_paid_knockouts(25,970000,4)['possible_counts'],[5])
        self.assertEqual(infer_paid_knockouts(25,970000,1,6)['possible_counts'],[5])
        self.assertIsNone(infer_paid_knockouts(25,970000,1,4))
        self.assertEqual(infer_paid_knockouts(25,180000,8)['possible_counts'],[1])
        self.assertIsNone(infer_paid_knockouts(25,60000,9))

    def test_no_fabrication_for_incompatible_sum_or_unknown_table(self):
        for stake,amount,place in ((25,90000,1),(25,95000,3),(500,1000000,3),(25,-1,3),(25,60000,19)):
            with self.subTest(stake=stake,amount=amount,place=place):
                self.assertIsNone(infer_paid_knockouts(stake,amount,place))
        self.assertEqual(infer_paid_knockouts(25,0,11)['expected'],0)

    def test_estimates_are_separate_from_actual_and_manual_values(self):
        with TemporaryDirectory() as temp:
            db=Path(temp)/'stats.sqlite3';ensure_database(db)
            import_archive_bytes(db,'one.zip',archive_bytes({'one.txt':battle_text()}))
            data=build_battle_dashboard(db,TournamentFilters())
            summary=data['summary'];row=data['recent_tournaments'][0]
            self.assertEqual(summary['net_profit_cents'],172)
            self.assertIsNone(summary['normalized_profit_cents'])
            self.assertIsNone(row['paid_knockouts'])
            expected=infer_paid_knockouts(25,970000,1)['expected']
            self.assertAlmostEqual(summary['estimated_paid_knockouts'],expected)
            self.assertAlmostEqual(summary['estimated_normalized_profit_cents'],75+expected*average_bounty_micros(25)/10000)
            self.assertAlmostEqual(summary['normalized_profit_minimum_cents'],75+5*average_bounty_micros(25)/10000)
            self.assertAlmostEqual(summary['normalized_profit_maximum_cents'],75+8*average_bounty_micros(25)/10000)
            with open_connection(db) as connection:
                self.assertIsNone(connection.execute('SELECT bounty_knockouts FROM battle_tournaments').fetchone()[0])
            update_knockouts(db,{'tournament_id':'1801','bounty_knockouts':3,'total_knockouts':5})
            manual=build_battle_dashboard(db,TournamentFilters())
            self.assertEqual(manual['summary']['estimated_tournaments'],0)
            self.assertEqual(manual['summary']['estimated_paid_knockouts'],3)
            self.assertEqual(manual['summary']['estimated_normalized_profit_cents'],manual['summary']['normalized_profit_cents'])
            self.assertIsNone(manual['recent_tournaments'][0]['ko_inference'])
            self.assertEqual(manual['summary']['net_profit_cents'],172)

    def test_missing_model_leaves_aggregate_estimate_unavailable(self):
        with TemporaryDirectory() as temp:
            db=Path(temp)/'stats.sqlite3';ensure_database(db)
            import_archive_bytes(db,'one.zip',archive_bytes({'one.txt':battle_text(payout='1.09')}))
            data=build_battle_dashboard(db,TournamentFilters())
            self.assertEqual(data['summary']['model_missing_tournaments'],1)
            self.assertIsNone(data['summary']['estimated_normalized_profit_cents'])
            self.assertIsNone(data['summary']['estimated_average_paid_knockouts'])


if __name__=='__main__':unittest.main()
