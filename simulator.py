import csv
from io import StringIO
from dataclasses import dataclass
from heapq import heappop, heappush
from math import radians, sin
from random import Random


RUNWAYS = ("09L", "09R")
SCENARIOS = {
    "clear": "Both runways open",
    "occupied": "Runway 09L occupied",
    "signal": "Uncertain runway status",
    "closure": "Runway closes after reservation",
    "closed": "Both runways closed",
    "no_alternative": "No eligible alternate after reservation",
    "weather": "Crosswind and low visibility",
    "visibility_drop": "Visibility drops after reservation",
    "sensor_loss": "Weather sensor loss",
    "team_failure": "Ground-response team unavailable",
    "low_fuel": "Low-fuel aircraft",
    "dual": "Two aircraft require simultaneous coordination",
    "wind_shift": "Wind changes direction after runway reservation",
}
RUNWAY_ACCESS = {"09L": "West access", "09R": "East access"}
RUNWAY_HEADING = {"09L": 90, "09R": 90}
RUNWAY_MAX_CROSSWIND = {"09L": 35, "09R": 25}
GRAPH = {
    "West station": {"West access": 4, "Junction": 4},
    "East station": {"East access": 2, "Junction": 3},
    "Reserve station": {"Junction": 4},
    "Junction": {"West access": 3, "East access": 3},
}
TEAMS = {
    "Response West": "West station",
    "Response East": "East station",
    "Reserve": "Reserve station",
}
ACTIONS = {
    "standby": "Reserve station",
    "stage_west": "West access",
    "stage_east": "East access",
    "stage_junction": "Junction",
    "hold_at_reserve": "Reserve station",
}
EMERGENCY_TICK = 2
MAX_TICK = 12
MIN_REWARD = -(2 * (MAX_TICK - EMERGENCY_TICK) + 2)
RUNWAY_LENGTHS = {"09L": 3200, "09R": 2600}
AIRCRAFT_REQUIREMENTS = {
    "FLT-314": {"required_length": 2400, "minimum_visibility_km": 3, "type": "Wide-body"},
    "FLT-315": {"required_length": 2200, "minimum_visibility_km": 3, "type": "Narrow-body"},
}


@dataclass(frozen=True)
class Reading:
    status: str
    tick: int


@dataclass(frozen=True)
class Plan:
    runway: str
    normal_delay: int
    response_eta: int
    response_weight: float = 0.75
    delay_weight: float = 0.25

    @property
    def cost(self):
        return self.response_weight * (self.response_eta / 10) + self.delay_weight * (self.normal_delay / 8)


def scenario_readings(scenario, tick, signal_restored):
    """Generate fictional sensor readings for a single time step."""
    readings: dict[str, str | None] = {"09L": "OPEN", "09R": "OPEN"}
    if scenario == "occupied" and tick < 6:
        readings["09L"] = "OCCUPIED"
    if scenario == "signal" and tick >= EMERGENCY_TICK:
        if tick < signal_restored:
            readings["09L"] = None
        # The other runway is also initially unavailable in this scenario.
        if tick < signal_restored + 1:
            readings["09R"] = "CLOSED"
    if scenario == "closure" and tick > EMERGENCY_TICK:
        readings["09R"] = "CLOSED"
    if scenario == "closed" and tick >= EMERGENCY_TICK:
        readings = dict.fromkeys(RUNWAYS, "CLOSED")
    if scenario == "no_alternative" and tick > EMERGENCY_TICK:
        readings = dict.fromkeys(RUNWAYS, "CLOSED")
    if scenario == "sensor_loss" and tick >= EMERGENCY_TICK:
        if tick < signal_restored:
            readings["09R"] = None
    return readings


def weather_reading(scenario, tick, seed):
    """Return deterministic fictional weather information for a simulation tick."""
    rng = Random(seed * 31 + tick)
    visibility = 6
    wind = 8
    direction = "090" if tick % 2 == 0 else "270"
    if scenario == "weather" and tick >= EMERGENCY_TICK:
        visibility = 2
        wind = 28
    elif scenario == "low_fuel":
        visibility = 4
        wind = 18
    if scenario == "sensor_loss" and tick >= EMERGENCY_TICK + 1:
        if tick < 6:
            return {"visibility_km": None, "wind_kt": None, "direction": "UNKNOWN"}
    if scenario == "visibility_drop" and 3 <= tick < 6:
        visibility = 1
    if scenario == "wind_shift" and tick >= 3:
        wind = 31
        direction = "180"
        visibility = 4
    return {
        "visibility_km": visibility + rng.randint(-1, 1),
        "wind_kt": wind + rng.randint(-2, 2),
        "direction": direction,
    }


class Blackboard:
    def __init__(self):
        self.tick = 0
        self.runways: dict[str, dict[str, str | int | float | None]] = {}
        self.lights: dict[str, str] = {}
        self.weather = {"visibility_km": None, "wind_kt": None, "direction": "UNKNOWN"}
        self.fuel = 100
        self.aircraft = {"primary": "FLT-314", "secondary": None}
        self.priority = False
        self.flight_states = {
            "FLT-314": self._new_flight_state(),
        }
        self.active_flight = "FLT-314"
        self.reserved: str | None = None
        self.landing_tick: int | None = None
        self.phase = "Routine traffic"
        self.team: dict | None = None
        self.normal_delay = 0
        self.first_reservation: int | None = None
        self.first_response: int | None = None
        self.outcome: str | None = None
        self.logs = []
        self.pso_trace = []

    @staticmethod
    def _new_flight_state():
        return {
            "runway": None,
            "status": "inbound",
            "reservation_state": "unassigned",
            "reserved_tick": None,
            "first_reservation": None,
            "landing_tick": None,
            "response_tick": None,
            "team": None,
            "outcome": None,
            "normal_delay": 0,
            "landing_validation": None,
        }

    def sync_primary(self):
        primary = self.flight_states["FLT-314"]
        self.reserved = primary["runway"]
        self.landing_tick = primary["landing_tick"]
        self.team = primary["team"]
        self.first_reservation = primary["first_reservation"] if "first_reservation" in primary else None
        self.first_response = primary["response_tick"]
        self.outcome = primary["outcome"]
        self.normal_delay = primary["normal_delay"]

    def message(self, sender, receiver, performative, content, conversation=None):
        flight_id = self.active_flight
        self.logs.append({
            "tick": self.tick,
            "flight_id": flight_id,
            "sender": sender,
            "receiver": receiver,
            "performative": performative,
            "content": content,
            "language": "JSON",
            "ontology": "airport-simulation",
            "conversation_id": conversation or flight_id,
        })

    def snapshot(self):
        flights = {
            flight_id: {
                **state,
                "team": dict(state["team"]) if state["team"] else None,
            }
            for flight_id, state in self.flight_states.items()
        }
        return {
            "tick": self.tick,
            "runways": self.runways.copy(),
            "lights": self.lights.copy(),
            "weather": self.weather.copy(),
            "fuel": self.fuel,
            "aircraft": self.aircraft.copy(),
            "phase": self.phase,
            "priority": self.priority,
            "reserved": self.reserved,
            "landing_tick": self.landing_tick,
            "team": self.team,
            "normal_delay": self.normal_delay,
            "outcome": self.outcome,
            "flights": flights,
            "event_count": len(self.logs),
            "pso_trace": list(self.pso_trace),
        }


class SurfaceTrackingAgent:
    """Model-based reflex agent with remembered readings and conservative expiry."""

    name = "Surface Tracking"

    def __init__(self):
        self.internal_state = {}
        self.previous_view = {}

    def step(self, board, readings):
        for runway, status in readings.items():
            if status is not None:
                self.internal_state[runway] = Reading(status, board.tick)
            last = self.internal_state.get(runway)
            visible_status = status if status is not None else "UNKNOWN"
            board.runways[runway] = {
                "status": visible_status,
                "last_seen": last.tick if last else None,
                "last_status": last.status if last else None,
                "confidence": 1.0 if status is not None else (
                    max(0.25, 0.85 - (board.tick - last.tick) * 0.1) if last else 0.25
                ),
                "length_m": RUNWAY_LENGTHS[runway],
            }
            board.lights[runway] = "HOLD"
            if self.previous_view.get(runway) != visible_status:
                detail = f"Runway {runway}: {visible_status}"
                if status is None and last:
                    detail += f" (last seen {last.status.lower()} at tick {last.tick})"
                board.message(self.name, "Blackboard", "inform", detail)
            self.previous_view[runway] = visible_status


class ATCAgent:
    """Flight-coordination agent that validates aircraft constraints before dispatch."""

    name = "Air Traffic Control"

    def __init__(self, aircraft="FLT-314"):
        self.aircraft = aircraft

    def validate(self, board, runway, flight_id=None):
        flight_id = flight_id or self.aircraft
        requirement = AIRCRAFT_REQUIREMENTS[flight_id]
        available_length = RUNWAY_LENGTHS[runway]
        low_fuel = board.fuel < 25
        safe_length = available_length >= requirement["required_length"]
        board.message(
            self.name,
            "Dispatch",
            "agree" if safe_length else "refuse",
            (
                f"{flight_id} validated for runway {runway}: "
                f"{requirement['type']}, {available_length} m available, "
                f"{requirement['required_length']} m required, fuel {board.fuel}%."
                if safe_length
                else f"{flight_id} requires more runway length than {runway} provides."
            ),
        )
        if low_fuel:
            board.message(
                self.name,
                "Dispatch",
                "request",
                f"Low-fuel priority for {flight_id}: allocate the nearest suitable runway.",
            )
        return safe_length


def runway_eligibility(board, runway, flight_id):
    """Apply the same current-state safety and aircraft checks to every allocation."""
    reasons = []
    reading = board.runways[runway]
    requirement = AIRCRAFT_REQUIREMENTS[flight_id]
    weather = board.weather
    status = reading["status"]
    if status != "OPEN":
        reasons.append(f"runway status {status}")
    if (weather["visibility_km"] is None or weather["wind_kt"] is None
            or weather["direction"] == "UNKNOWN"):
        reasons.append("weather UNKNOWN")
    else:
        if weather["visibility_km"] < requirement["minimum_visibility_km"]:
            reasons.append(
                f"visibility {weather['visibility_km']} km below "
                f"{requirement['minimum_visibility_km']} km minimum"
            )
        direction = int(weather["direction"])
        angle = radians(direction - RUNWAY_HEADING[runway])
        crosswind = abs(weather["wind_kt"] * sin(angle))
        wind_limit = min(
            RUNWAY_MAX_CROSSWIND[runway],
            requirement.get("max_crosswind_kt", float("inf")),
        )
        if crosswind > wind_limit:
            reasons.append(
                f"crosswind {crosswind:.1f} kt exceeds runway limit {wind_limit:g} kt"
            )
    if RUNWAY_LENGTHS[runway] < requirement["required_length"]:
        reasons.append(
            f"runway length {RUNWAY_LENGTHS[runway]} m below "
            f"{requirement['required_length']} m requirement"
        )
    for other_flight, state in board.flight_states.items():
        if other_flight != flight_id and state["runway"] == runway:
            reasons.append(f"runway allocated to {other_flight}")
            break
    return reasons


class RunwaySafetyAgent:
    """Simple reflex agent that revalidates bookings against current evidence."""

    name = "Runway Safety"

    def __init__(self, scenario):
        self.scenario = scenario

    def step(self, board, mayday, flight_id="FLT-314"):
        board.active_flight = flight_id
        if mayday:
            board.priority = True
            board.phase = "Emergency priority"
            board.message(
                self.name, "All agents", "request",
                "Mayday received. Hold routine arrivals and activate emergency response.",
            )
        flight = board.flight_states[flight_id]
        runway = flight["runway"]
        if runway is not None and flight["landing_tick"] is None:
            reasons = runway_eligibility(board, runway, flight_id)
            if reasons == ["weather UNKNOWN"] and self.scenario == "sensor_loss":
                if flight["reservation_state"] != "suspended":
                    board.message(
                        self.name, "Dispatch", "inform",
                        f"Suspending {flight_id} reservation on {runway}: required weather reading is UNKNOWN.",
                    )
                flight["reservation_state"] = "suspended"
                board.phase = "Reservation suspended · weather UNKNOWN"
            elif reasons:
                reason = "; ".join(reasons)
                board.message(
                    self.name, "Dispatch", "cancel",
                    f"Cancel {flight_id} reservation on {runway}: {reason}.",
                )
                if flight["team"]:
                    board.message(
                        self.name, flight["team"]["name"], "cancel",
                        f"Withdraw staging order for {flight_id} on {runway}: {reason}.",
                    )
                flight["runway"] = None
                flight["reservation_state"] = "unassigned"
                flight["reserved_tick"] = None
                flight["team"] = None
                flight["response_tick"] = None
                board.sync_primary()
            else:
                flight["reservation_state"] = "active"

        eligible = []
        for candidate in RUNWAYS:
            reasons = runway_eligibility(board, candidate, flight_id)
            if not reasons:
                eligible.append(candidate)
            elif board.priority:
                board.message(
                    self.name, "Dispatch", "refuse",
                    f"Runway {candidate} excluded for {flight_id}: {'; '.join(reasons)}.",
                )
        if not eligible and flight["runway"] is None:
            board.phase = "Waiting for verified runway"
        return eligible


def shortest_route(start, destination):
    """Dijkstra's algorithm on the fictional ground network."""
    edges = {node: links.copy() for node, links in GRAPH.items()}
    for node, links in GRAPH.items():
        for neighbor, travel_time in links.items():
            edges.setdefault(neighbor, {})[node] = travel_time
    frontier: list[tuple[int, tuple[str, ...]]] = [(0, (start,))]
    visited = set()
    while frontier:
        duration, route = heappop(frontier)
        node = route[-1]
        if node in visited:
            continue
        if node == destination:
            return duration, route
        visited.add(node)
        for neighbor, travel_time in edges[node].items():
            if neighbor not in visited:
                heappush(frontier, (duration + travel_time, route + (neighbor,)))
    raise ValueError(f"No route to {destination}")


class GroundResponseAgent:
    """Goal-based agent that plans routes and contracts a response team."""

    name = "Ground Response"

    def __init__(self, action, scenario=""):
        self.stations = {**TEAMS, "Reserve": ACTIONS[action]}
        self.scenario = scenario
        self.beliefs = {}
        self.desires = []
        self.intentions = []

    def proposals(self, runway, unavailable_teams=()):
        destination = RUNWAY_ACCESS[runway]
        offers = []
        for team, station in self.stations.items():
            if team in unavailable_teams:
                continue
            if self.scenario == "team_failure" and team == "Reserve":
                continue
            if self.scenario == "team_failure" and team == "Response West":
                continue
            eta, route = shortest_route(station, destination)
            offers.append((eta, team, route))
        return sorted(offers)

    @staticmethod
    def unavailable_teams(board, flight_id):
        return {
            state["team"]["name"]
            for other_flight, state in board.flight_states.items()
            if other_flight != flight_id and state["team"] is not None
        }

    def dispatch(self, board, runway, flight_id="FLT-314"):
        board.active_flight = flight_id
        flight = board.flight_states[flight_id]
        self.beliefs = {
            "reserved_runway": runway,
            "runway_access": RUNWAY_ACCESS[runway],
            "weather": board.weather,
            "flight_id": flight_id,
        }
        self.desires = ["stage response team", "minimize arrival delay"]
        self.intentions = ["send CFP", "select fastest team", "stage at runway access"]
        conversation = f"CNP-{flight_id}-{board.tick}-{runway}"
        offers = self.proposals(
            runway, self.unavailable_teams(board, flight_id)
        )
        if not offers:
            board.message(
                self.name, "Response teams", "failure",
                "No eligible ground-response team is available.", conversation,
            )
            flight["team"] = None
            board.sync_primary()
            return
        board.message(
            self.name, "Response teams", "cfp",
            f"Request arrival-time proposals for {RUNWAY_ACCESS[runway]}.", conversation,
        )
        for eta, team, _ in offers:
            board.message(team, self.name, "propose", f"Estimated response: {eta} ticks.", conversation)
        eta, winner, route = offers[0]
        board.message(winner, self.name, "agree", "Proposal accepted for execution.", conversation)
        board.message(self.name, winner, "accept-proposal", "Proceed to the staging point.", conversation)
        for _, team, _ in offers[1:]:
            board.message(team, self.name, "refuse", "Team cannot commit to the current request.", conversation)
            board.message(self.name, team, "reject-proposal", "Another team has a lower ETA.", conversation)
        flight["team"] = {
            "name": winner,
            "route": list(route),
            "arrival": board.tick + eta,
            "ready": False,
            "bdi": {"beliefs": self.beliefs, "desires": self.desires, "intentions": self.intentions},
        }
        board.sync_primary()


def particle_swarm(candidates, rng, particle_count=20, iterations=15, return_trace=False):
    """Search one random-key dimension per candidate and decode by argmax."""
    width = len(candidates)
    positions = [[rng.random() for _ in candidates] for _ in range(particle_count)]
    velocities = [[0.0] * width for _ in positions]
    personal_bests = [position.copy() for position in positions]

    def decode(position):
        return max(range(width), key=position.__getitem__)

    def score(position):
        plan = candidates[decode(position)]
        return plan.cost, plan.runway

    global_best = min(personal_bests, key=score).copy()
    trace = []
    trace.append({"iteration": 0, "best_cost": round(score(global_best)[0], 4), "runway": candidates[decode(global_best)].runway})
    for _ in range(iterations):
        for particle, position in enumerate(positions):
            personal = personal_bests[particle]
            for dim in range(width):
                velocity = (
                    0.55 * velocities[particle][dim]
                    + 1.35 * rng.random() * (personal[dim] - position[dim])
                    + 1.35 * rng.random() * (global_best[dim] - position[dim])
                )
                velocities[particle][dim] = velocity
                position[dim] = max(0.0, min(1.0, position[dim] + velocity))
            if score(position) < score(personal):
                personal_bests[particle] = position.copy()
        global_best = min(personal_bests, key=score).copy()
        trace.append({
            "iteration": len(trace),
            "best_cost": round(score(global_best)[0], 4),
            "runway": candidates[decode(global_best)].runway,
        })
    winner = candidates[decode(global_best)]
    return (winner, trace) if return_trace else winner


class RunwayDispatchAgent:
    """Utility-based agent that ranks eligible runway allocations."""

    name = "Dispatch"

    def __init__(self, rng, use_pso: bool | str, atc=None, response_weight=0.75, delay_weight=0.25,
                 particle_count=20, iterations=15):
        self.rng = rng
        self.use_pso = use_pso
        self.atc = atc
        self.response_weight = response_weight
        self.delay_weight = delay_weight
        self.particle_count = particle_count
        self.iterations = iterations

    def step(self, board, eligible, response, flight_id="FLT-314"):
        if not eligible:
            board.phase = "Waiting for verified runway"
            return
        candidates = []
        for runway in eligible:
            offers = response.proposals(
                runway, response.unavailable_teams(board, flight_id)
            )
            response_eta = offers[0][0] if offers else 99
            candidates.append(Plan(
                runway,
                normal_delay={"09L": 3, "09R": 1}[runway],
                response_eta=response_eta,
                response_weight=self.response_weight,
                delay_weight=self.delay_weight,
            ))
        pso_trace = []
        if self.use_pso is True:
            plan, pso_trace = particle_swarm(
                candidates,
                self.rng,
                particle_count=self.particle_count,
                iterations=self.iterations,
                return_trace=True,
            )
        elif self.use_pso == "utility":
            plan = min(candidates, key=lambda item: item.cost)
        else:
            plan = candidates[0]
        if self.atc and not self.atc.validate(board, plan.runway, flight_id):
            safe_candidates = [
                candidate for candidate in candidates
                if RUNWAY_LENGTHS[candidate.runway]
                >= AIRCRAFT_REQUIREMENTS[flight_id]["required_length"]
            ]
            if safe_candidates:
                plan = min(safe_candidates, key=lambda item: item.cost)
            else:
                board.phase = "No runway satisfies aircraft requirements"
                return
        flight = board.flight_states[flight_id]
        flight["runway"] = plan.runway
        flight["reservation_state"] = "active"
        flight["reserved_tick"] = board.tick
        flight["first_reservation"] = (
            board.tick if flight["first_reservation"] is None else flight["first_reservation"]
        )
        board.sync_primary()
        board.phase = "Emergency runway reserved"
        mode = "PSO" if self.use_pso is True else "utility without PSO" if self.use_pso == "utility" else "first eligible runway"
        board.message(
            self.name, "Blackboard", "inform",
            f"Reserved runway {plan.runway} for {flight_id} via {mode}. Utility {(-plan.cost):.3f}.",
        )
        board.pso_trace = pso_trace
        response.dispatch(board, plan.runway, flight_id)


class ReadinessLearningAgent:
    """One-decision episodic Q-learning for pre-positioning the reserve team."""

    name = "Readiness Learning"

    def __init__(self, scenario, knowledge, rng, enabled):
        self.scenario = scenario
        self.knowledge = {key: row.copy() for key, row in knowledge.items()}
        self.rng = rng
        self.enabled = enabled

    def problem_generator(self):
        return self.rng.choice(tuple(ACTIONS))

    def performance_element(self):
        if not self.enabled:
            return "standby"
        values = self.knowledge.setdefault(self.scenario, {})
        untried = [action for action in ACTIONS if action not in values]
        if untried:
            return untried[0]
        if self.rng.random() < 0.1:
            return self.problem_generator()
        return max(ACTIONS, key=values.__getitem__)

    def critic(self, board, action):
        stage_cost = 0.4 if action != "standby" else 0
        landed = board.landing_tick
        if landed is None or board.first_response is None:
            return MIN_REWARD + 1 - stage_cost
        return round(-((landed - EMERGENCY_TICK) + (board.first_response - EMERGENCY_TICK) + stage_cost), 2)

    def learning_element(self, action, reward):
        values = self.knowledge.setdefault(self.scenario, {})
        old = values.get(action, reward)
        values[action] = round(old + 0.35 * (reward - old), 4)


def simulate(scenario, seed, knowledge, use_pso: bool | str = True, learn=True,
             response_weight=0.75, delay_weight=0.25,
             particle_count=20, iterations=15):
    board = Blackboard()
    if scenario == "dual":
        board.flight_states["FLT-315"] = board._new_flight_state()
        board.aircraft["secondary"] = "FLT-315 · awaiting route"
    tracker = SurfaceTrackingAgent()
    safety = RunwaySafetyAgent(scenario)
    atc = ATCAgent("FLT-314")
    dispatcher = RunwayDispatchAgent(
        Random(seed + 1),
        use_pso,
        atc=atc,
        response_weight=response_weight,
        delay_weight=delay_weight,
        particle_count=particle_count,
        iterations=iterations,
    )
    learner = ReadinessLearningAgent(scenario, knowledge, Random(seed + 2), learn)
    action = learner.performance_element()
    response = GroundResponseAgent(action, scenario)
    board.fuel = 18 if scenario == "low_fuel" else 100
    restored_tick = Random(seed).randint(5, 7)
    board.message(learner.name, response.name, "inform", f"Reserve staging: {ACTIONS[action]}.")
    frames = []

    for tick in range(MAX_TICK + 1):
        board.tick = tick
        previous_weather = board.weather
        board.weather = weather_reading(scenario, tick, seed)
        if ((scenario == "wind_shift" and tick == 3)
                or (scenario == "sensor_loss" and tick in {3, 6})
                or (scenario == "visibility_drop" and tick in {3, 6})):
            visibility = board.weather["visibility_km"]
            wind = board.weather["wind_kt"]
            restored = (
                previous_weather["visibility_km"] is None and visibility is not None
            ) or (scenario == "visibility_drop" and tick == 6)
            board.message(
                "Weather Sensor", "Runway Safety", "inform",
                (
                    "Weather reading restored: " if restored
                    else "Weather shift: "
                )
                + f"direction {board.weather['direction']}°, wind {wind if wind is not None else 'UNKNOWN'} kt, "
                + f"visibility {visibility if visibility is not None else 'UNKNOWN'} km.",
            )
        tracker.step(board, scenario_readings(scenario, tick, restored_tick))
        if scenario == "low_fuel" and tick >= EMERGENCY_TICK:
            board.fuel = max(0, board.fuel - 2)
            board.phase = "Low-fuel priority · immediate landing required"
        if scenario == "dual" and tick == 5:
            board.aircraft["secondary"] = "FLT-315 · holding"
            board.active_flight = "FLT-315"
            board.message(
                "Air Traffic", "All agents", "request",
                "Second aircraft (FLT-315) requires coordinated runway allocation.",
            )

        for flight_id, flight in board.flight_states.items():
            if flight["outcome"] is not None:
                continue
            if flight_id == "FLT-314" and tick < EMERGENCY_TICK:
                continue
            if flight_id == "FLT-315" and tick < 5:
                continue

            board.active_flight = flight_id
            eligible = safety.step(
                board,
                mayday=flight_id == "FLT-314" and tick == EMERGENCY_TICK,
                flight_id=flight_id,
            )
            if flight["runway"] is None:
                if eligible:
                    dispatcher.step(board, eligible, response, flight_id)
            elif (flight["reservation_state"] == "active"
                  and flight["reserved_tick"] is not None
                  and flight["reserved_tick"] < tick):
                runway = flight["runway"]
                reasons = runway_eligibility(board, runway, flight_id)
                flight["landing_validation"] = {
                    "eligible": not reasons,
                    "reasons": reasons,
                    "runway_status": board.runways[runway]["status"],
                    "weather": board.weather.copy(),
                    "aircraft_requirements": AIRCRAFT_REQUIREMENTS[flight_id].copy(),
                }
                if not reasons:
                    flight["landing_tick"] = tick
                    flight["reservation_state"] = "landed"
                    flight["normal_delay"] += {"09L": 3, "09R": 1}[runway]
                    board.message(
                        safety.name,
                        "All agents",
                        "inform",
                        f"{flight_id} landed in the simulation on runway {runway}.",
                    )
                    if flight_id == "FLT-315":
                        board.aircraft["secondary"] = "FLT-315 · touchdown"
                    else:
                        board.aircraft["primary"] = "FLT-314 · touchdown"
                else:
                    raise RuntimeError(
                        f"Safety gate admitted an ineligible landing for {flight_id} on {runway}: "
                        + "; ".join(reasons)
                    )

            if flight["runway"]:
                board.lights[flight["runway"]] = "EMERGENCY"
            team = flight["team"]
            if team and not team["ready"] and tick >= team["arrival"]:
                flight["team"] = {**team, "ready": True}
                flight["response_tick"] = tick
                board.message(
                    team["name"], response.name, "inform",
                    f"Response team staged for {flight_id} at the runway access point.",
                )
            if flight["landing_tick"] is not None and flight["team"] and flight["team"]["ready"]:
                flight["outcome"] = "completed"
                flight["status"] = "completed"
                if flight_id == "FLT-315":
                    board.aircraft["secondary"] = "FLT-315 · completed"
                else:
                    board.aircraft["primary"] = "FLT-314 · completed"
            elif tick == MAX_TICK:
                flight["outcome"] = "unresolved"
                flight["status"] = "unresolved"
                if flight_id == "FLT-315":
                    board.aircraft["secondary"] = "FLT-315 · unresolved"

            if flight_id == "FLT-314" and board.priority and flight["landing_tick"] is None:
                flight["normal_delay"] += 1
            board.sync_primary()

        all_complete = all(
            flight["outcome"] is not None
            for flight in board.flight_states.values()
        )
        if all_complete and learn:
            reward = learner.critic(board, action)
            learner.learning_element(action, reward)
            board.active_flight = "FLT-314"
            board.message(
                learner.name, "Blackboard", "inform",
                f"Training feedback: {reward:g} for {action.replace('_', ' ')}.",
            )
        frames.append(board.snapshot())
        if all_complete:
            break

    flight_results = {
        flight_id: {
            "flight_id": flight_id,
            "aircraft_type": AIRCRAFT_REQUIREMENTS[flight_id]["type"],
            "runway": flight["runway"],
            "reserved_tick": flight["first_reservation"],
            "landing_tick": flight["landing_tick"],
            "response_tick": flight["response_tick"],
            "team": (
                {"name": flight["team"]["name"], "ready": flight["team"]["ready"]}
                if flight["team"] else None
            ),
            "outcome": flight["outcome"],
            "landing_validation": flight["landing_validation"],
        }
        for flight_id, flight in board.flight_states.items()
    }
    secondary = flight_results.get("FLT-315", {})
    metrics = {
        "runway": board.reserved,
        "reservation_ticks": None if board.first_reservation is None else board.first_reservation - EMERGENCY_TICK,
        "landing_ticks": None if board.landing_tick is None else board.landing_tick - EMERGENCY_TICK,
        "response_ticks": None if board.first_response is None else board.first_response - EMERGENCY_TICK,
        "second_landing_ticks": (
            None if secondary.get("landing_tick") is None
            else secondary["landing_tick"] - EMERGENCY_TICK
        ),
        "normal_delay": board.normal_delay,
        "conflicts": sum(
            result["landing_validation"] is not None
            and not result["landing_validation"]["eligible"]
            for result in flight_results.values()
        ),
        "flight_results": flight_results,
    }
    return {
        "frames": frames, "events": board.logs, "metrics": metrics,
        "knowledge": learner.knowledge, "action": action,
        "flight_results": flight_results,
    }


def benchmark(scenario, knowledge, start_seed=0, seed_count=30):
    policies = {"baseline": [], "utility": [], "pso": [], "learning": []}
    learning_knowledge = {
        key: row.copy() for key, row in knowledge.items()
    }
    for seed in range(start_seed, start_seed + seed_count):
        baseline = simulate(scenario, seed, {}, use_pso=False, learn=False)
        utility = simulate(scenario, seed, {}, use_pso="utility", learn=False)
        optimized = simulate(scenario, seed, {}, learn=False)
        learned = simulate(scenario, seed, learning_knowledge)
        learning_knowledge = learned["knowledge"]
        policies["baseline"].append(baseline["metrics"])
        policies["utility"].append(utility["metrics"])
        policies["pso"].append(optimized["metrics"])
        policies["learning"].append(learned["metrics"])

    def summarize(rows):
        numeric_fields = ("reservation_ticks", "landing_ticks", "response_ticks", "normal_delay", "conflicts")
        result = {}
        for field in numeric_fields:
            values = [row[field] for row in rows if row[field] is not None]
            if not values:
                result[field] = {"mean": None, "std": None, "max": None}
                continue
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / len(values)
            result[field] = {
                "mean": round(mean, 3),
                "std": round(variance ** 0.5, 3),
                "max": max(values),
            }
        result["success_rate"] = round(
            sum(row["landing_ticks"] is not None for row in rows) / len(rows),
            3,
        )
        result["experiments"] = len(rows)
        return result

    return {name: summarize(rows) for name, rows in policies.items()}


def benchmark_csv(scenario, summaries, seed_start, seed_count):
    output = StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow((
        "scenario", "policy", "experiments", "seed_start", "seed_end",
        "success_rate", "landing_mean", "landing_std", "response_mean",
        "delay_mean", "delay_std", "conflicts_mean", "conflicts_std",
    ))
    for policy, summary in summaries.items():
        writer.writerow((
            scenario,
            policy,
            summary["experiments"],
            seed_start,
            seed_start + seed_count - 1,
            summary["success_rate"],
            summary["landing_ticks"]["mean"],
            summary["landing_ticks"]["std"],
            summary["response_ticks"]["mean"],
            summary["normal_delay"]["mean"],
            summary["normal_delay"]["std"],
            summary["conflicts"]["mean"],
            summary["conflicts"]["std"],
        ))
    return output.getvalue()


def sensitivity_analysis(scenario, seed_count=20):
    weight_cases = [
        ("0.50 / 0.50", 0.50, 0.50),
        ("0.75 / 0.25", 0.75, 0.25),
        ("0.90 / 0.10", 0.90, 0.10),
    ]
    particle_cases = [
        ("10 / 5", 10, 5),
        ("20 / 15", 20, 15),
        ("50 / 30", 50, 30),
    ]
    weight_results = []
    for label, response_weight, delay_weight in weight_cases:
        landing_ticks = []
        normal_delays = []
        successes = 0
        for seed in range(seed_count):
            result = simulate(
                scenario, seed, {}, use_pso=True, learn=False,
                response_weight=response_weight, delay_weight=delay_weight,
            )
            if result["metrics"]["landing_ticks"] is not None:
                landing_ticks.append(result["metrics"]["landing_ticks"])
                successes += 1
            normal_delays.append(result["metrics"]["normal_delay"])
        weight_results.append({
            "label": label,
            "success_rate": round(successes / seed_count, 3),
            "landing_mean": round(sum(landing_ticks) / len(landing_ticks), 3) if landing_ticks else None,
            "delay_mean": round(sum(normal_delays) / len(normal_delays), 3),
        })

    particle_results = []
    for label, particle_count, iterations in particle_cases:
        runway_counts = {}
        final_costs = []
        successes = 0
        for seed in range(seed_count):
            result = simulate(
                scenario, seed, {}, use_pso=True, learn=False,
                particle_count=particle_count, iterations=iterations,
            )
            runway = result["metrics"]["runway"]
            if runway:
                runway_counts[runway] = runway_counts.get(runway, 0) + 1
            if result["metrics"]["landing_ticks"] is not None:
                successes += 1
            traces = [
                frame["pso_trace"]
                for frame in result["frames"]
                if frame["pso_trace"]
            ]
            if traces:
                final_costs.append(traces[0][-1]["best_cost"])
        particle_results.append({
            "label": label,
            "success_rate": round(successes / seed_count, 3),
            "runway_distribution": runway_counts,
            "final_cost_mean": round(sum(final_costs) / len(final_costs), 4) if final_costs else None,
        })
    return {"weights": weight_results, "particles": particle_results}


def run_comparison(scenario, seed, knowledge, benchmark_seeds=30):
    baseline = simulate(scenario, seed, {}, use_pso=False, learn=False)
    utility = simulate(scenario, seed, {}, use_pso="utility", learn=False)
    optimized = simulate(scenario, seed, {}, learn=False)
    learned = simulate(scenario, seed, knowledge)
    learned["comparison"] = {
        "baseline": baseline["metrics"],
        "utility": utility["metrics"],
        "pso": optimized["metrics"],
        "learning": learned["metrics"],
    }
    learned["benchmark"] = benchmark(
        scenario, knowledge, start_seed=seed, seed_count=benchmark_seeds
    )
    learned["sensitivity"] = sensitivity_analysis(scenario, seed_count=min(benchmark_seeds, 20))
    learned["run_metadata"] = {
        "scenario": scenario,
        "seed": seed,
        "benchmark_seed_start": seed,
        "benchmark_seed_count": benchmark_seeds,
        "benchmark_seed_end": seed + benchmark_seeds - 1,
        "policies": ["baseline", "utility", "pso", "learning"],
        "learning_action": learned["action"],
    }
    learned["benchmark_csv"] = benchmark_csv(
        scenario, learned["benchmark"], seed, benchmark_seeds
    )
    return learned
