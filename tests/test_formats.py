from __future__ import annotations

from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

from pokerstats.importer import import_archive_bytes
from pokerstats.parser import parse_tournament_text
from pokerstats.server import _build_handler, _parse_filters
from pokerstats.storage import (
    EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_025,
    EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_100,
    EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_300,
    TournamentFilters,
    build_dashboard,
    copy_filters,
    ensure_database,
    fetch_filter_options,
    open_connection,
)


def tournament_text(
    tournament_id: int,
    players: int,
    buy_in: str,
    prize_pool: str,
    started_at: str,
    place: int,
    payout: str,
) -> str:
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(place, "th")
    return (
        f"Tournament #{tournament_id}, Spin&Gold, Hold'em No Limit\n"
        f"Buy-in: ${buy_in}\n{players} Players\n"
        f"Total Prize Pool: ${prize_pool}\nTournament started {started_at}\n"
        f"{place}{suffix} : Hero, ${payout}\n"
        f"You finished in {place}{suffix} place.\n"
    )


def archive_bytes(files: dict[str, str]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


MIXED_ARCHIVE = archive_bytes(
    {
        "six-1.txt": tournament_text(6001, 6, "1", "6", "2026/03/23 01:00:00", 6, "0"),
        "six-2.txt": tournament_text(6002, 6, "0.25", "1", "2026/03/24 14:00:00", 1, "1"),
        "three-1.txt": tournament_text(3001, 3, "1", "6", "2026/07/04 07:00:00", 1, "6"),
        "three-2.txt": tournament_text(3002, 3, "7", "14", "2026/07/05 21:00:00", 3, "0"),
        "other.txt": tournament_text(9001, 9, "99", "900", "2026/12/31 10:00:00", 9, "0"),
    }
)


class FormatTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "stats.sqlite3"
        ensure_database(self.db_path)


class FormatTests(FormatTestCase):
    def test_query_requires_one_supported_format_and_defaults_to_six(self) -> None:
        self.assertEqual(_parse_filters("").players, 6)
        self.assertEqual(_parse_filters("players=3").players, 3)
        self.assertEqual(_parse_filters("players=6").players, 6)
        self.assertEqual(
            _parse_filters("players=3&started_at_from=&buy_in=&prize_pool_min=").players,
            3,
        )
        for query in (
            "players=", "players", "players=all", "players=0", "players=9",
            "players=3,6", "players=3&players=6", "players=6&players=6",
            "players=3&players=", "players=3.0",
        ):
            with self.subTest(query=query), self.assertRaises(ValueError):
                _parse_filters(query)
        for value in (None, 0, 9, "3", 3.0, True, [3, 6]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                TournamentFilters(players=value)

    def test_clearing_filters_cannot_clear_format(self) -> None:
        selected = TournamentFilters(
            players=3, buy_in_cents=[100], multipliers=[6], weekdays=[6],
            time_slots=["morning"], prize_pool_min_cents=600,
            started_at_from="2026-07-04 00:00:00",
        )
        copied = copy_filters(
            selected, include_buy_in=False, include_multipliers=False,
            include_weekdays=False, include_time_slots=False,
            include_prize_pool=False, include_started_at=False,
        )
        self.assertEqual(copied, TournamentFilters(players=3))
        copied.players = None
        with self.assertRaises(ValueError):
            build_dashboard(self.db_path, copied)

    def test_mixed_import_keeps_players_and_deduplicates_both_formats(self) -> None:
        first = import_archive_bytes(self.db_path, "mixed.zip", MIXED_ARCHIVE)
        second = import_archive_bytes(self.db_path, "mixed-again.zip", MIXED_ARCHIVE)
        self.assertEqual(first.inserted_count, 5)
        self.assertEqual(first.inserted_by_players, {6: 2, 3: 2, 9: 1})
        self.assertEqual(first.parse_error_count, 0)
        self.assertEqual(second.inserted_count, 0)
        self.assertEqual(second.duplicate_count, 5)
        self.assertEqual(second.inserted_by_players, {})
        with open_connection(self.db_path) as connection:
            self.assertEqual(
                [tuple(row) for row in connection.execute(
                    "SELECT players, COUNT(*) FROM tournaments GROUP BY players"
                )],
                [(3, 2), (6, 2), (9, 1)],
            )

    def test_every_dashboard_section_and_filter_option_is_isolated(self) -> None:
        import_archive_bytes(self.db_path, "mixed.zip", MIXED_ARCHIVE)
        for players, ids, buy_ins, pools, weekdays, slots, bounds in (
            (6, {"6001", "6002"}, [25, 100], [100, 600], [1, 2], ["night", "day"],
             ("2026-03-23 01:00:00", "2026-03-24 14:00:00")),
            (3, {"3001", "3002"}, [100, 700], [600, 1400], [6, 7], ["morning", "evening"],
             ("2026-07-04 07:00:00", "2026-07-05 21:00:00")),
        ):
            with self.subTest(players=players):
                data = build_dashboard(self.db_path, TournamentFilters(players=players))
                self.assertEqual(data["players"], players)
                self.assertEqual(data["summary"]["total_tournaments"], 2)
                self.assertEqual({r["tournament_id"] for r in data["recent_tournaments"]}, ids)
                self.assertTrue(all(r["players"] == players for r in data["recent_tournaments"]))
                self.assertEqual(sum(r["count"] for r in data["distribution"]), 2)
                self.assertTrue(all(r["place"] <= players for r in data["distribution"]))
                self.assertTrue(all(
                    r["expected_percentage"] == round(100 / players, 2)
                    for r in data["distribution"]
                ))
                for section in ("buy_in_breakdown", "prize_pool_breakdown"):
                    self.assertEqual(sum(r["tournaments"] for r in data[section]), 2)
                self.assertEqual(sum(g["total_tournaments"] for g in data["prize_pool_frequency_by_buy_in"]), 2)
                self.assertEqual(data["filters"]["buy_ins_cents"], buy_ins)
                self.assertEqual(data["filters"]["prize_pools_cents"], pools)
                self.assertEqual(data["filters"]["multipliers"], [4, 6] if players == 6 else [2, 6])
                self.assertEqual(data["filters"]["weekdays"], weekdays)
                self.assertEqual(data["filters"]["time_slots"], slots)
                self.assertEqual(data["filters"]["started_at_min"], bounds[0])
                self.assertEqual(data["filters"]["started_at_max"], bounds[1])
                self.assertEqual(fetch_filter_options(self.db_path, players), data["filters"])

        three = build_dashboard(self.db_path, TournamentFilters(players=3))
        self.assertEqual(three["summary"]["total_buy_ins_cents"], 800)
        self.assertEqual(three["summary"]["total_entry_buy_ins_cents"], 2400)
        self.assertEqual(three["summary"]["total_prize_pools_cents"], 2000)
        self.assertEqual(three["summary"]["net_profit_cents"], -200)
        self.assertEqual(three["summary"]["roi_pct"], -25)
        # Even a shared x6 multiplier must not receive the 6-max reference.
        for group in three["prize_pool_frequency_by_buy_in"]:
            for row in group["rows"]:
                self.assertIsNone(row["expected_percentage"])
                self.assertIsNone(row["delta_percentage_points"])

    def test_025_three_max_reference_covers_all_screenshot_multipliers(self) -> None:
        expected_percentages = {
            2: 47.86, 3: 44.62, 4: 2.65, 5: 2.50,
            10: 2.35, 50: 0.01, 100: 0.0, 40_000: 0.0,
        }
        content = archive_bytes({
            f"three-{multiplier}.txt": tournament_text(
                3100 + index, 3, "0.25", str(multiplier / 4),
                "2026/11/20 01:00:00", 1, str(multiplier / 4),
            )
            for index, multiplier in enumerate(expected_percentages)
        })
        result = import_archive_bytes(self.db_path, "all-three-multipliers.zip", content)
        self.assertEqual(result.parse_error_count, 0)
        self.assertEqual(sum(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_025.values()), 100_000_000)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_025[40_000], 50)
        data = build_dashboard(self.db_path, TournamentFilters(players=3))
        group = data["prize_pool_frequency_by_buy_in"][0]
        self.assertEqual(group["total_tournaments"], 8)
        self.assertEqual(len(group["rows"]), 8)
        for row in group["rows"]:
            multiplier = row["prize_pool_cents"] // 25
            with self.subTest(multiplier=multiplier):
                expected = expected_percentages[multiplier]
                self.assertEqual(row["expected_percentage"], expected)
                self.assertEqual(row["delta_percentage_points"], round(12.5 - expected, 2))

    def test_025_reference_is_scoped_to_its_buy_in_and_format(self) -> None:
        content = archive_bytes({
            "three-025-2.txt": tournament_text(3201, 3, "0.25", "0.5", "2026/11/20 01:00:00", 1, "0.5"),
            "three-025-3.txt": tournament_text(3202, 3, "0.25", "0.75", "2026/11/20 01:00:00", 1, "0.75"),
            "three-100.txt": tournament_text(3203, 3, "1", "2", "2026/11/20 01:00:00", 1, "2"),
            "three-050.txt": tournament_text(3204, 3, "0.5", "1", "2026/11/20 01:00:00", 1, "1"),
            "six-4.txt": tournament_text(6201, 6, "0.25", "1", "2026/11/20 01:00:00", 1, "1"),
            "six-6.txt": tournament_text(6202, 6, "0.25", "1.5", "2026/11/20 01:00:00", 1, "1.5"),
        })
        import_archive_bytes(self.db_path, "stakes-and-formats.zip", content)
        three = build_dashboard(self.db_path, TournamentFilters(players=3))
        groups = {group["buy_in_cents"]: group for group in three["prize_pool_frequency_by_buy_in"]}
        # With only x2 and x3 visible, use their conditional probabilities.
        self.assertEqual([row["expected_percentage"] for row in groups[25]["rows"]], [51.75, 48.25])
        for row in groups[50]["rows"]:
            self.assertIsNone(row["expected_percentage"])
            self.assertIsNone(row["delta_percentage_points"])
        self.assertEqual(groups[100]["rows"][0]["expected_percentage"], 100.0)
        self.assertEqual(groups[100]["rows"][0]["delta_percentage_points"], 0.0)
        six = build_dashboard(self.db_path, TournamentFilters(players=6))
        self.assertEqual(six["summary"]["total_tournaments"], 2)
        self.assertEqual(
            [row["expected_percentage"] for row in six["prize_pool_frequency_by_buy_in"][0]["rows"]],
            [51.75, 48.25],
        )

    def test_dollar_three_max_reference_covers_its_screenshot(self) -> None:
        expected_percentages = {
            2: 47.86, 3: 44.62, 4: 2.65, 5: 2.50,
            10: 2.35, 50: 0.01, 100: 0.0, 100_000: 0.0,
        }
        content = archive_bytes({
            f"dollar-{multiplier}.txt": tournament_text(
                3400 + index, 3, "1", str(multiplier),
                "2026/11/23 01:00:00", 1, str(multiplier),
            )
            for index, multiplier in enumerate(expected_percentages)
        })
        result = import_archive_bytes(self.db_path, "all-dollar-multipliers.zip", content)
        self.assertEqual(result.parse_error_count, 0)
        self.assertEqual(sum(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_100.values()), 100_000_000)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_100[2], 47_863_940)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_100[3], 44_624_040)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_100[100_000], 20)
        data = build_dashboard(self.db_path, TournamentFilters(players=3))
        group = data["prize_pool_frequency_by_buy_in"][0]
        self.assertEqual(group["buy_in_cents"], 100)
        self.assertEqual(len(group["rows"]), 8)
        for row in group["rows"]:
            multiplier = row["prize_pool_cents"] // 100
            with self.subTest(multiplier=multiplier):
                expected = expected_percentages[multiplier]
                self.assertEqual(row["expected_percentage"], expected)
                self.assertEqual(row["delta_percentage_points"], round(12.5 - expected, 2))

    def test_three_dollar_three_max_reference_covers_its_screenshot(self) -> None:
        expected_percentages = {
            2: 47.86, 3: 44.62, 4: 2.65, 5: 2.50,
            10: 2.35, 50: 0.01, 100: 0.0, 100_000: 0.0,
        }
        content = archive_bytes({
            f"three-dollar-{multiplier}.txt": tournament_text(
                3600 + index, 3, "3", str(multiplier * 3),
                "2026/11/23 01:00:00", 1, str(multiplier * 3),
            )
            for index, multiplier in enumerate(expected_percentages)
        })
        result = import_archive_bytes(self.db_path, "three-dollar-multipliers.zip", content)
        self.assertEqual(result.parse_error_count, 0)
        self.assertEqual(sum(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_300.values()), 100_000_000)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_300[2], 47_863_940)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_300[3], 44_624_040)
        self.assertEqual(EXPECTED_PRIZE_POOL_WEIGHTS_3_MAX_300[100_000], 20)
        data = build_dashboard(self.db_path, TournamentFilters(players=3, buy_in_cents=[300]))
        group = data["prize_pool_frequency_by_buy_in"][0]
        self.assertEqual(group["buy_in_cents"], 300)
        self.assertEqual(len(group["rows"]), 8)
        for row in group["rows"]:
            multiplier = row["prize_pool_cents"] // 300
            with self.subTest(multiplier=multiplier):
                expected = expected_percentages[multiplier]
                self.assertEqual(row["expected_percentage"], expected)
                self.assertEqual(row["delta_percentage_points"], round(12.5 - expected, 2))
        # $3 data must not appear in the $1 or 6-max views.
        for filters in (TournamentFilters(players=3, buy_in_cents=[100]), TournamentFilters(players=6)):
            self.assertEqual(build_dashboard(self.db_path, filters)["summary"]["total_tournaments"], 0)

    def test_three_max_references_keep_jackpots_specific_to_each_buy_in(self) -> None:
        content = archive_bytes({
            "025-jackpot.txt": tournament_text(3501, 3, "0.25", "10000", "2026/11/23 01:00:00", 3, "2000"),
            "dollar-jackpot.txt": tournament_text(3502, 3, "1", "100000", "2026/11/23 01:00:00", 3, "20000"),
            "025-other-jackpot.txt": tournament_text(3503, 3, "0.25", "25000", "2026/11/23 01:00:00", 3, "0"),
            "dollar-other-jackpot.txt": tournament_text(3504, 3, "1", "40000", "2026/11/23 01:00:00", 3, "0"),
            "unconfigured-buy-in.txt": tournament_text(3505, 3, "5", "10", "2026/11/23 01:00:00", 3, "0"),
        })
        import_archive_bytes(self.db_path, "buy-in-specific-jackpots.zip", content)
        for buy_in, multiplier in ((25, 40_000), (100, 100_000)):
            with self.subTest(buy_in=buy_in):
                configured = build_dashboard(
                    self.db_path, TournamentFilters(players=3, buy_in_cents=[buy_in], multipliers=[multiplier])
                )
                self.assertEqual(configured["prize_pool_frequency_by_buy_in"][0]["rows"][0]["expected_percentage"], 100.0)
                all_rows = build_dashboard(self.db_path, TournamentFilters(players=3, buy_in_cents=[buy_in]))
                self.assertTrue(all(
                    row["expected_percentage"] is None
                    for row in all_rows["prize_pool_frequency_by_buy_in"][0]["rows"]
                ))
        unconfigured = build_dashboard(self.db_path, TournamentFilters(players=3, buy_in_cents=[500]))
        self.assertIsNone(unconfigured["prize_pool_frequency_by_buy_in"][0]["rows"][0]["expected_percentage"])

    def test_unknown_three_max_multiplier_never_uses_six_max_reference(self) -> None:
        content = archive_bytes({
            "known.txt": tournament_text(3301, 3, "0.25", "0.5", "2026/11/20 01:00:00", 1, "0.5"),
            "unknown.txt": tournament_text(3302, 3, "0.25", "1.5", "2026/11/20 01:00:00", 1, "1.5"),
        })
        import_archive_bytes(self.db_path, "unknown-three-multiplier.zip", content)
        data = build_dashboard(self.db_path, TournamentFilters(players=3))
        for row in data["prize_pool_frequency_by_buy_in"][0]["rows"]:
            self.assertIsNone(row["expected_percentage"])
            self.assertIsNone(row["delta_percentage_points"])

    def test_other_filters_never_expand_into_another_format(self) -> None:
        import_archive_bytes(self.db_path, "mixed.zip", MIXED_ARCHIVE)
        queries = (
            "players=3&buy_in=1", "players=3&multiplier=6", "players=3&weekday=6",
            "players=3&time_slot=morning", "players=3&prize_pool_min=6&prize_pool_max=6",
            "players=3&started_at_from=2026-07-04&started_at_to=2026-07-04",
        )
        for query in queries:
            with self.subTest(query=query):
                data = build_dashboard(self.db_path, _parse_filters(query))
                self.assertEqual(data["summary"]["total_tournaments"], 1)
                self.assertEqual(data["recent_tournaments"][0]["tournament_id"], "3001")
                self.assertNotIn(25, data["filters"]["buy_ins_cents"])
                self.assertNotIn("night", data["filters"]["time_slots"])

    def test_empty_format_does_not_fall_back_to_existing_history(self) -> None:
        content = archive_bytes({"six.txt": tournament_text(
            6001, 6, "1", "6", "2026/03/23 01:00:00", 6, "0"
        )})
        import_archive_bytes(self.db_path, "only-six.zip", content)
        data = build_dashboard(self.db_path, TournamentFilters(players=3))
        self.assertEqual(data["summary"]["total_tournaments"], 0)
        for section in ("distribution", "buy_in_breakdown", "prize_pool_breakdown",
                        "prize_pool_frequency_by_buy_in", "recent_tournaments"):
            self.assertEqual(data[section], [])
        self.assertEqual(data["filters"]["buy_ins_cents"], [])
        self.assertIsNone(data["filters"]["started_at_min"])
        self.assertIsNone(data["filters"]["started_at_max"])

    def test_three_max_rejects_impossible_finish_place(self) -> None:
        text = tournament_text(3003, 3, "1", "2", "2026/07/04 07:00:00", 4, "0")
        with self.assertRaises(ValueError):
            parse_tournament_text(text, source_file="bad.txt", source_archive="bad.zip")


class FormatApiTests(FormatTestCase):
    def setUp(self) -> None:
        super().setUp()
        import_archive_bytes(self.db_path, "mixed.zip", MIXED_ARCHIVE)
        handler = _build_handler(
            db_path=self.db_path, static_dir=self.root, uploads_dir=self.root / "uploads"
        )
        handler.log_message = lambda *args: None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def stop_server(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()

    def test_get_defaults_to_six_and_rejects_combined_requests(self) -> None:
        for query, players in (("", 6), ("?players=3", 3)):
            with urlopen(self.url + "/api/dashboard" + query, timeout=5) as response:
                data = json.load(response)
            self.assertEqual(data["players"], players)
            self.assertEqual(data["summary"]["total_tournaments"], 2)
            self.assertTrue(all(r["players"] == players for r in data["recent_tournaments"]))
        for query in ("players=all", "players=3&players=6", "players="):
            with self.subTest(query=query), self.assertRaises(HTTPError) as caught:
                urlopen(self.url + "/api/dashboard?" + query, timeout=5)
            self.assertEqual(caught.exception.code, 400)

    def test_mixed_upload_returns_dashboard_for_selected_format(self) -> None:
        mixed = archive_bytes({
            "three.txt": tournament_text(3003, 3, "1", "2", "2026/11/20 01:00:00", 2, "0"),
            "six.txt": tournament_text(6003, 6, "1", "4", "2026/11/20 02:00:00", 1, "4"),
        })
        boundary = "test-poker-formats"
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"archives\"; "
            f"filename=\"new-mixed.zip\"\r\nContent-Type: application/zip\r\n\r\n"
        ).encode() + mixed + f"\r\n--{boundary}--\r\n".encode()
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        request = Request(self.url + "/api/import?players=3&buy_in=1", body, headers)
        with urlopen(request, timeout=5) as response:
            data = json.load(response)
        self.assertEqual(data["results"][0]["inserted_by_players"], {"3": 1, "6": 1})
        self.assertEqual(data["dashboard"]["players"], 3)
        self.assertEqual(data["dashboard"]["summary"]["total_tournaments"], 2)
        self.assertEqual(
            {r["tournament_id"] for r in data["dashboard"]["recent_tournaments"]},
            {"3001", "3003"},
        )

    def test_invalid_import_format_rejects_request_before_writing(self) -> None:
        request = Request(self.url + "/api/import?players=3&players=6", data=b"", method="POST")
        with self.assertRaises(HTTPError) as caught:
            urlopen(request, timeout=5)
        self.assertEqual(caught.exception.code, 400)
        self.assertFalse((self.root / "uploads").exists())
        with open_connection(self.db_path) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM tournaments").fetchone()[0], 5)


if __name__ == "__main__":
    unittest.main()
