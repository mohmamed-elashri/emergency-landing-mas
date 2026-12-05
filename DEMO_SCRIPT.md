# Emergency Landing MAS - Demo Script

## 1. Preparation

1. Start the server with `py app.py`.
2. Open `http://127.0.0.1:8000`.
3. Set the seed to `7`.
4. Set benchmark seeds to `30`.
5. Clear learning before the learning demonstration.
6. Explain that all aircraft, weather, runway limits, and outcomes are fictional teaching assumptions. The simulator has six agents: Surface Tracking, Air Traffic Control, Runway Safety, Ground Response, Dispatch, and Readiness Learning.

## 2. Main demonstration - 5 minutes

1. Select `Both runways open`.
2. Load the scenario and press `Play`.
3. At tick 2 (Mayday), explain:
   - The Surface Tracking Agent uses internal state.
   - Runway Safety rechecks runway status, visibility, wind/crosswind limits, and aircraft length requirements.
   - ATC validates aircraft type and runway length.
   - Dispatch compares the same eligible candidates with First Eligible, Utility without PSO, PSO, and PSO with Learning.
4. Pause after the reservation and show the flight-specific outcome row.
5. Explain the utility and PSO columns in the comparison table.
6. Continue until the response team is staged.

## 3. Contract Net and BDI - 2 minutes

1. Select the `Agent messages` ledger.
2. Filter for `cfp`, `propose`, `accept-proposal`, and `reject-proposal`.
3. Explain Ground Response beliefs, desires, and intentions.
4. Use the sender/receiver filter to show a specific agent conversation.

## 4. Recovery scenarios - 3 minutes

1. Run `Weather sensor loss`: at tick 2 the aircraft is assigned; at tick 3 the weather becomes UNKNOWN and the reservation is suspended. The aircraft cannot land until readings return at tick 6 and eligibility is rechecked.
2. Run `Visibility drops after reservation` and show the reservation and staging order being canceled for the visibility minimum; the system waits until visibility returns before reserving again.
3. Run `Runway closes after reservation` and show the reasoned cancellation, withdrawal of the associated team order, and rebooking on 09L.
4. Run `No eligible alternate after reservation`: both runways become unavailable after the first booking, so the booking is canceled and the aircraft waits without landing.
5. Clear learning, then run `Wind changes after reservation` with seed 7. Expected order:
   - Tick 2: reserve 09R.
   - Tick 3: wind shifts to 180° at 30 kt.
   - Tick 3: cancel 09R because its assumed crosswind limit is 25 kt; cancel the old response staging order.
   - Tick 3: reserve 09L, whose assumed limit is 35 kt.
   - Tick 4: land on 09L after a fresh eligibility check.
6. Run `Ground-response team unavailable` and show fallback to an available team. Run `Low-fuel aircraft` and show the priority request.
7. Run `Two aircraft require coordination`: inspect separate FLT-314/FLT-315 reservations, landing times, outcomes, and flight IDs in the event ledger and JSON export. The primary uses 09R; the secondary is independently checked and uses 09L.

## 5. Evidence and learning - 3 minutes

1. Show the 30-seed benchmark.
2. Compare First Eligible, Utility without PSO, PSO, and PSO with Learning.
3. Open the utility weight sensitivity table.
4. Open the particle/iteration sensitivity table.
5. Show PSO convergence trace and runway confidence.
6. After clearing learning, complete the same scenario five times to populate each staging action; run once more to show the current learned choice.
7. Export the CSV and JSON. Point out the recorded seed range, experiment count, success rate, landing mean/std, conflicts, and per-flight results.
8. The measured 30-seed comparison used seeds 7–36 for each of 13 scenarios (1,560 runs). Utility without PSO and PSO had identical results on every paired seed in every scenario; report this rather than claiming a PSO gain.

## 6. Questions

- Why is the environment partially observable?
- Why is the safety agent Simple Reflex?
- Why is the dispatch agent Utility-Based?
- Why is the response agent Goal-Based and BDI-based?
- What did the experiment show about PSO versus directly evaluating the same utility candidates?
- What is episodic learning and where are the four learning components?
- How do conflict goals trade response time against routine traffic delay?
- Which assumptions are fictional and where would real airport sensors replace them?
