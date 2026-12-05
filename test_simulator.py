import csv
import json
from io import StringIO
import unittest

from app import run_api_request
from simulator import (
    ACTIONS,
    SCENARIOS,
    benchmark,
    run_comparison,
    sensitivity_analysis,
    simulate,
)


class EmergencyLandingSimulatorTests(unittest.TestCase):
    def test_run_api_request_validates_and_returns_simulation(self):
        result, status = run_api_request(
            json.dumps({
                "scenario": "wind_shift",
                "seed": 7,
                "benchmark_seeds": 1,
                "knowledge": {},
            }).encode("utf-8")
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["run_metadata"]["scenario"], "wind_shift")
        self.assertEqual(result["run_metadata"]["seed"], 7)

        error, status = run_api_request(b'{"scenario":"invalid"}')
        self.assertEqual(status, 400)
        self.assertIn("error", error)

    def test_all_documented_scenarios_complete_a_run(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario):
                result = simulate(scenario, 7, {})
                self.assertIn("frames", result)
                self.assertGreater(len(result["frames"]), 2)
                self.assertEqual(result["metrics"]["conflicts"], 0)
                for flight in result["flight_results"].values():
                    validation = flight["landing_validation"]
                    self.assertTrue(validation is None or validation["eligible"])

    def test_weather_scenario_excludes_crosswind_or_low_visibility(self):
        result = simulate("weather", 7, {})
        self.assertTrue(any(
            event["performative"] == "refuse"
            for event in result["events"]
        ))

    def test_team_failure_has_no_response_team(self):
        result = simulate("team_failure", 7, {})
        dispatched = [frame["team"] for frame in result["frames"] if frame["team"]]
        self.assertTrue(dispatched)
        self.assertTrue(all(team["name"] not in {"Reserve", "Response West"} for team in dispatched))

    def test_dual_scenario_tracks_secondary_aircraft(self):
        result = simulate("dual", 7, {})
        self.assertTrue(any(
            frame["aircraft"]["secondary"] == "FLT-315 · touchdown"
            for frame in result["frames"]
        ))
        primary = result["flight_results"]["FLT-314"]
        secondary = result["flight_results"]["FLT-315"]
        self.assertEqual(primary["runway"], "09R")
        self.assertEqual(secondary["runway"], "09L")
        self.assertNotEqual(primary["runway"], secondary["runway"])
        self.assertEqual(primary["landing_tick"], 3)
        self.assertEqual(secondary["landing_tick"], 6)
        self.assertNotEqual(primary["team"]["name"], secondary["team"]["name"])
        self.assertTrue(primary["landing_validation"]["eligible"])
        self.assertTrue(secondary["landing_validation"]["eligible"])
        self.assertTrue(any(
            event["flight_id"] == "FLT-315"
            and "landed" in event["content"]
            for event in result["events"]
        ))
        self.assertTrue(all(
            frame["flights"]["FLT-314"]["runway"] == "09R"
            for frame in result["frames"] if frame["tick"] >= 5
        ))

    def test_learning_actions_include_all_staging_options(self):
        self.assertEqual(
            set(ACTIONS),
            {"standby", "stage_west", "stage_east", "stage_junction", "hold_at_reserve"},
        )

    def test_benchmark_and_comparison_shapes(self):
        summary = benchmark("clear", {}, seed_count=3)
        self.assertEqual(set(summary), {"baseline", "utility", "pso", "learning"})
        self.assertTrue(all(row["experiments"] == 3 for row in summary.values()))
        result = run_comparison("clear", 7, {}, benchmark_seeds=3)
        self.assertEqual(set(result["comparison"]), {"baseline", "utility", "pso", "learning"})
        self.assertEqual(set(result["benchmark"]), {"baseline", "utility", "pso", "learning"})
        self.assertEqual(result["run_metadata"]["benchmark_seed_start"], 7)
        self.assertEqual(result["run_metadata"]["benchmark_seed_end"], 9)
        csv_rows = list(csv.DictReader(StringIO(result["benchmark_csv"])))
        self.assertEqual(len(csv_rows), 4)
        self.assertEqual(csv_rows[0]["experiments"], "3")
        self.assertIn("landing_std", csv_rows[0])
        self.assertIn("conflicts_mean", csv_rows[0])

    def test_fipa_contract_net_uses_agree_and_reject_messages(self):
        result = simulate("clear", 7, {})
        performatives = {event["performative"] for event in result["events"]}
        self.assertIn("cfp", performatives)
        self.assertIn("propose", performatives)
        self.assertIn("agree", performatives)
        self.assertIn("accept-proposal", performatives)
        self.assertIn("refuse", performatives)

    def test_atc_agent_validates_aircraft_and_runway_length(self):
        result = simulate("clear", 7, {})
        atc_events = [
            event for event in result["events"]
            if event["sender"] == "Air Traffic Control"
        ]
        self.assertTrue(atc_events)
        self.assertTrue(any(event["performative"] in {"agree", "refuse"} for event in atc_events))

    def test_utility_policy_is_available_in_benchmark(self):
        result = run_comparison("clear", 7, {}, benchmark_seeds=3)
        self.assertIn("utility", result["comparison"])
        self.assertIn("utility", result["benchmark"])

    def test_wind_shift_cancels_and_reallocates_using_weather_rules(self):
        result = simulate("wind_shift", 7, {})
        events = result["events"]
        first_reservation = next(
            index for index, event in enumerate(events)
            if "Reserved runway" in event["content"]
        )
        weather_shift = next(
            index for index, event in enumerate(events)
            if event["sender"] == "Weather Sensor" and "Weather shift" in event["content"]
        )
        cancellation = next(
            index for index, event in enumerate(events)
            if event["performative"] == "cancel" and "crosswind" in event["content"]
        )
        replacement = next(
            index for index, event in enumerate(events)
            if index > cancellation and "Reserved runway" in event["content"]
        )
        landing = next(
            index for index, event in enumerate(events)
            if "landed in the simulation" in event["content"]
        )
        self.assertLess(first_reservation, weather_shift)
        self.assertLess(weather_shift, cancellation)
        self.assertLess(cancellation, replacement)
        self.assertLess(replacement, landing)
        self.assertEqual(events[first_reservation]["tick"], 2)
        self.assertIn("09R", events[first_reservation]["content"])
        self.assertIn("direction 180", events[weather_shift]["content"])
        self.assertIn("09L", events[replacement]["content"])
        self.assertIn("09L", events[landing]["content"])
        self.assertTrue(all(
            frame["runways"]["09R"]["status"] != "CLOSED"
            for frame in result["frames"]
        ))
        self.assertEqual(result["flight_results"]["FLT-314"]["landing_tick"], 4)
        self.assertTrue(result["flight_results"]["FLT-314"]["landing_validation"]["eligible"])
        self.assertEqual(result["metrics"]["conflicts"], 0)

    def test_unknown_weather_suspends_booking_until_reading_returns(self):
        result = simulate("sensor_loss", 7, {})
        flight = result["flight_results"]["FLT-314"]
        self.assertEqual(flight["reserved_tick"], 2)
        self.assertEqual(flight["landing_tick"], 6)
        self.assertTrue(flight["landing_validation"]["eligible"])
        self.assertTrue(any(
            frame["flights"]["FLT-314"]["reservation_state"] == "suspended"
            for frame in result["frames"]
        ))
        self.assertTrue(any(
            event["performative"] == "inform" and "weather reading is UNKNOWN" in event["content"]
            for event in result["events"]
        ))
        self.assertFalse(any(
            event["performative"] == "cancel" and "FLT-314" in event["content"]
            for event in result["events"]
        ))

    def test_low_visibility_after_reservation_cancels_and_delays_landing(self):
        result = simulate("visibility_drop", 7, {})
        flight = result["flight_results"]["FLT-314"]
        cancellations = [
            event for event in result["events"]
            if event["performative"] == "cancel" and "visibility" in event["content"]
        ]
        self.assertEqual(flight["reserved_tick"], 2)
        self.assertEqual(flight["landing_tick"], 7)
        self.assertTrue(cancellations)
        self.assertEqual(cancellations[0]["tick"], 3)
        self.assertTrue(flight["landing_validation"]["eligible"])
        self.assertTrue(all(
            frame["flights"]["FLT-314"]["landing_tick"] is None
            for frame in result["frames"] if frame["tick"] < 6
        ))
        self.assertEqual(result["metrics"]["conflicts"], 0)

    def test_no_alternate_after_cancellation_waits_without_landing(self):
        result = simulate("no_alternative", 7, {})
        flight = result["flight_results"]["FLT-314"]
        self.assertEqual(flight["reserved_tick"], 2)
        self.assertIsNone(flight["landing_tick"])
        self.assertEqual(flight["outcome"], "unresolved")
        self.assertTrue(any(
            event["performative"] == "cancel" and "runway status CLOSED" in event["content"]
            for event in result["events"]
        ))
        self.assertFalse(any("landed in the simulation" in event["content"] for event in result["events"]))
        self.assertEqual(result["frames"][-1]["phase"], "Waiting for verified runway")

    def test_runway_confidence_and_pso_trace_exist_in_frames(self):
        result = simulate("clear", 7, {})
        for frame in result["frames"]:
            for reading in frame["runways"].values():
                self.assertIn("confidence", reading)
                self.assertIn("length_m", reading)
        self.assertTrue(any(frame["pso_trace"] for frame in result["frames"]))

    def test_sensitivity_analysis_contains_weights_and_particle_cases(self):
        result = sensitivity_analysis("clear", seed_count=3)
        self.assertEqual(len(result["weights"]), 3)
        self.assertEqual(len(result["particles"]), 3)


if __name__ == "__main__":
    unittest.main()
