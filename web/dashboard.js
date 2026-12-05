"use strict";

const $ = (id) => document.getElementById(id);
const storageKey = "emergency-landing-mas-learning-v1";
const policyNames = {
  baseline: "First eligible runway",
  utility: "Utility without PSO",
  pso: "PSO · fixed staging",
  learning: "PSO · learned staging",
};
const actionNames = {
  standby: "Standby",
  stage_west: "West access",
  stage_east: "East access",
  stage_junction: "Junction",
  hold_at_reserve: "Hold at reserve",
};
const state = {
  run: null,
  index: 0,
  timer: null,
  busy: false,
  applied: false,
  knowledge: readKnowledge(),
};

function activateTab(tabId, focus = false) {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  tabs.forEach((tab) => {
    const active = tab.id === tabId;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    tab.classList.toggle("active", active);
    $(tab.getAttribute("aria-controls")).hidden = !active;
  });
  if (focus) $(tabId).focus();
}

function bindTabs() {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateTab(tab.id));
    tab.addEventListener("keydown", (event) => {
      const direction = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
      const targetIndex = event.key === "Home" ? 0
        : event.key === "End" ? tabs.length - 1
          : direction ? (index + direction + tabs.length) % tabs.length : -1;
      if (targetIndex >= 0) {
        event.preventDefault();
        activateTab(tabs[targetIndex].id, true);
      }
    });
  });
}

function readKnowledge() {
  try {
    return JSON.parse(localStorage.getItem(storageKey)) || {};
  } catch {
    return {};
  }
}

function saveKnowledge() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(state.knowledge));
  } catch {
    // The current tab can still train when browser storage is disabled.
  }
}

function runwayView(side, name, frame) {
  const reading = frame.runways[name];
  const flights = Object.entries(frame.flights || {});
  const assignedFlight = flights.find(([, flight]) => flight.runway === name
    && ["active", "suspended", "landed"].includes(flight.reservation_state));
  const landedFlight = flights.find(([, flight]) => flight.runway === name && flight.landing_tick !== null);
  const suspended = assignedFlight?.[1].reservation_state === "suspended";
  const reserved = Boolean(assignedFlight) && !suspended;
  const landed = Boolean(landedFlight);
  const displayState = suspended ? "Unknown" : reserved ? "Reserved" : ({
    OPEN: "Available",
    OCCUPIED: "Occupied",
    CLOSED: "Closed",
    UNKNOWN: "Unknown",
  }[reading.status] || "Unknown");
  const strip = $("runway-" + side);
  strip.dataset.state = displayState.toLowerCase();
  const track = strip.querySelector(".centerline");
  track.classList.toggle("has-plane", landed);
  track.textContent = landed ? "✈" : "";
  $(side + "-state").textContent = displayState;
  $(side + "-detail").textContent = suspended
    ? "Reservation paused · weather unknown"
    : landed
      ? landedFlight[0] + " · touchdown"
      : reserved ? assignedFlight[0] + " · flight reserved"
        : reading.status === "UNKNOWN"
    ? (reading.last_seen === null ? "No previous reading" : "Last seen at tick " + reading.last_seen)
    : frame.lights[name] === "EMERGENCY" ? "Emergency lights" : "Hold lights";
}

function renderMessages(count) {
  const ledger = $("messages");
  const agentFilter = ($("log-agent").value || "").trim().toLowerCase();
  const performativeFilter = $("log-performative").value;
  const visibleEvents = state.run.events.slice(0, count).filter((event) => {
    const matchesAgent = !agentFilter
      || event.sender.toLowerCase().includes(agentFilter)
      || event.receiver.toLowerCase().includes(agentFilter);
    const matchesPerformative = !performativeFilter
      || event.performative === performativeFilter;
    return matchesAgent && matchesPerformative;
  });
  const items = visibleEvents.map((event) => {
    const listItem = document.createElement("li");
    const time = document.createElement("span");
    time.className = "event-tick";
    time.textContent = String(event.tick).padStart(2, "0");
    const body = document.createElement("div");
    const source = document.createElement("div");
    source.className = "event-agent";
    source.textContent = event.flight_id + " · " + event.sender + " → " + event.receiver;
    const action = document.createElement("span");
    action.textContent = " · " + event.performative;
    source.append(action);
    const message = document.createElement("p");
    message.textContent = event.content;
    listItem.title = "Conversation " + event.conversation_id;
    body.append(source, message);
    listItem.append(time, body);
    return listItem;
  });
  ledger.replaceChildren(...items);
  ledger.scrollTop = ledger.scrollHeight;
  $("message-count").textContent =
    visibleEvents.length + " / " + count + (visibleEvents.length === 1 ? " message" : " messages");
}

function importantEvents(frame) {
  return state.run.events.slice(0, frame.event_count).map((event) => {
    const content = event.content.toLowerCase();
    let kind = null;
    if (content.includes("mayday received")) kind = "mayday";
    else if (event.performative === "cancel" && content.includes("reservation")) kind = "cancel";
    else if (content.includes("reserved runway")) kind = "reservation";
    else if (content.includes("landed in the simulation")) kind = "landing";
    else if (content.includes("suspending") && content.includes("reservation")) kind = "suspended";
    return kind ? { ...event, kind } : null;
  }).filter(Boolean);
}

function renderDecisionTimeline(frame) {
  const events = importantEvents(frame);
  const timeline = $("timeline");
  $("timeline-empty").hidden = events.length > 0;
  timeline.replaceChildren(...events.slice(-7).map((event, index, visible) => {
    const item = document.createElement("li");
    item.className = "timeline-event";
    item.dataset.kind = event.kind;

    const tick = document.createElement("span");
    tick.className = "timeline-tick";
    tick.textContent = "T" + String(event.tick).padStart(2, "0");

    const body = document.createElement("div");
    const title = document.createElement("strong");
    const priorCancellation = visible.slice(0, index).some((previous) =>
      previous.kind === "cancel" && previous.flight_id === event.flight_id);
    const labels = {
      mayday: "Mayday",
      cancel: "Reservation cancelled",
      reservation: priorCancellation ? "Alternate runway reserved" : "Runway reserved",
      landing: "Landing",
      suspended: "Reservation suspended",
    };
    title.textContent = labels[event.kind];

    const detail = document.createElement("p");
    detail.textContent = event.content;
    body.append(title, detail);
    item.append(tick, body);
    return item;
  }));

  const decision = $("decision-card");
  const title = $("decision-title");
  const reason = $("decision-reason");
  const latest = events.at(-1);
  if (!latest) {
    decision.dataset.state = "idle";
    title.textContent = "Awaiting Mayday";
    reason.textContent = "Load a scenario and start the simulation to see decisions and their evidence.";
    return;
  }

  decision.dataset.state = latest.kind;
  if (latest.kind === "reservation") {
    const previousCancellation = [...events].reverse().find((event) =>
      event.kind === "cancel" && event.flight_id === latest.flight_id);
    const runway = latest.content.match(/09[LR]/)?.[0];
    title.textContent = previousCancellation
      ? "Reassigned to " + (runway || "alternate runway")
      : (runway || "Runway") + " reserved";
    reason.textContent = previousCancellation
      ? previousCancellation.content
      : latest.content;
  } else if (latest.kind === "cancel") {
    const runway = latest.content.match(/on (09[LR])/i)?.[1];
    title.textContent = "Reservation cancelled" + (runway ? " · " + runway : "");
    reason.textContent = latest.content;
  } else if (latest.kind === "landing") {
    const runway = latest.content.match(/runway (09[LR])/i)?.[1];
    title.textContent = "Landing confirmed" + (runway ? " · " + runway : "");
    reason.textContent = latest.content;
  } else if (latest.kind === "suspended") {
    title.textContent = "Weather check required";
    reason.textContent = latest.content;
  } else {
    title.textContent = "Mayday declared";
    reason.textContent = latest.content;
  }
}

function renderComparison(frame) {
  const complete = state.index === state.run.frames.length - 1;
  $("comparison-wrap").hidden = !complete;
  $("comparison-note").hidden = !complete;
  $("comparison-placeholder").hidden = complete;
  if (!complete) {
    $("comparison").replaceChildren();
    $("results-note").textContent = "Run to the final tick to compare all four policies.";
    return;
  }

  const rows = Object.entries(policyNames).map(([key, name]) => {
    const stats = state.run.comparison[key];
    const row = document.createElement("tr");
    const nameCell = document.createElement("th");
    nameCell.scope = "row";
    nameCell.textContent = name;
    row.append(nameCell);
    for (const value of [stats.runway, stats.landing_ticks, stats.response_ticks, stats.normal_delay, stats.conflicts]) {
      const cell = document.createElement("td");
      cell.textContent = value ?? "—";
      row.append(cell);
    }
    return row;
  });
  $("comparison").replaceChildren(...rows);
  $("results-note").textContent = "Same scenario and sensor seed across all policies.";
  const values = state.knowledge[state.run.scenario] || {};
  const entries = Object.entries(actionNames)
    .filter(([action]) => action in values)
    .map(([action, label]) => label + " " + values[action].toFixed(2));
  $("learning-values").textContent = entries.join(" · ") || "No completed runs for this scenario.";
}

function renderFlightResults(frame) {
  const complete = state.index === state.run.frames.length - 1;
  $("flight-results-wrap").hidden = !complete;
  $("flight-results-placeholder").hidden = complete;
  if (!complete) {
    $("flight-results").replaceChildren();
    return;
  }

  const flights = frame.flights || {};
  const rows = Object.entries(flights).map(([flightId, flight]) => {
    const row = document.createElement("tr");
    const values = [
      flightId,
      flightId === "FLT-314" ? "Wide-body" : "Narrow-body",
      flight.runway ?? "—",
      flight.first_reservation ?? "—",
      flight.landing_tick ?? "—",
      flight.team?.ready ? "Yes" : "No",
      flight.outcome ?? flight.reservation_state,
    ];
    values.forEach((value, index) => {
      const cell = document.createElement(index === 0 ? "th" : "td");
      if (index === 0) cell.scope = "row";
      cell.textContent = value;
      row.append(cell);
    });
    return row;
  });
  $("flight-results").replaceChildren(...rows);
}

function renderBenchmark() {
  if (!state.run || !state.run.benchmark) return;
  const rows = Object.entries(state.run.benchmark).map(([policy, summary]) => {
    const names = {
      baseline: "First eligible runway",
      utility: "Utility without PSO",
      pso: "PSO · fixed staging",
      learning: "PSO · learned staging",
    };
    const values = [
      names[policy],
      summary.experiments,
      (summary.success_rate * 100).toFixed(1) + "%",
      summary.landing_ticks?.mean ?? "—",
      summary.landing_ticks?.std ?? "—",
      summary.response_ticks?.mean ?? "—",
      summary.normal_delay?.mean ?? "—",
      summary.conflicts?.mean ?? "—",
    ];
    const row = document.createElement("tr");
    values.forEach((value, index) => {
      const cell = document.createElement(index === 0 ? "th" : "td");
      cell.textContent = value;
      row.append(cell);
    });
    return row;
  });
  $("benchmark-rows").replaceChildren(...rows);
  const metadata = state.run.run_metadata;
  $("benchmark-note").textContent =
    "Seeds " + metadata.benchmark_seed_start + "–" + metadata.benchmark_seed_end +
    " (" + metadata.benchmark_seed_count + " paired runs per policy).";
}

function renderSensitivity() {
  if (!state.run?.sensitivity) return;
  const { weights, particles } = state.run.sensitivity;
  const weightRows = weights.map((row) => {
    const tr = document.createElement("tr");
    [row.label, (row.success_rate * 100).toFixed(1) + "%",
      row.landing_mean ?? "—", row.delay_mean].forEach((value) => {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    });
    return tr;
  });
  $("weight-results").replaceChildren(...weightRows);

  const particleRows = particles.map((row) => {
    const tr = document.createElement("tr");
    const distribution = Object.entries(row.runway_distribution)
      .map(([runway, count]) => runway + ": " + count)
      .join(", ") || "—";
    [row.label, (row.success_rate * 100).toFixed(1) + "%",
      row.final_cost_mean ?? "—", distribution].forEach((value) => {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    });
    return tr;
  });
  $("particle-results").replaceChildren(...particleRows);
}

function renderConfidence(frame) {
  const entries = Object.entries(frame.runways).map(([runway, reading]) =>
    runway + ": " + reading.status + " · " +
    Math.round(reading.confidence * 100) + "% confidence · " +
    reading.length_m + " m"
  );
  $("confidence-state").textContent = entries.join(" | ");

  const trace = frame.pso_trace || [];
  const items = trace.map((step) =>
    "Iteration " + step.iteration + ": " + step.runway +
    " (cost " + step.best_cost + ")"
  ).map((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  });
  $("pso-trace").replaceChildren(...items);
  if (!items.length) {
    const li = document.createElement("li");
    li.textContent = "Utility/baseline policy: no PSO convergence trace.";
    $("pso-trace").replaceChildren(li);
  }
}

function exportCsv() {
  if (!state.run) return;
  const blob = new Blob([state.run.benchmark_csv], {
    type: "text/csv;charset=utf-8",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "emergency_landing_" + state.run.run_metadata.scenario + "_benchmark.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

function exportJson() {
  if (!state.run) return;
  const blob = new Blob([JSON.stringify({
    ...state.run.run_metadata,
    flight_results: state.run.flight_results,
    events: state.run.events,
    comparison: state.run.comparison,
    benchmark: state.run.benchmark,
    sensitivity: state.run.sensitivity,
  }, null, 2)], { type: "application/json;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "emergency_landing_" + state.run.scenario + "_evidence.json";
  link.click();
  URL.revokeObjectURL(link.href);
}

function updateButtons() {
  const active = !state.busy && state.run;
  const ended = state.run && state.index === state.run.frames.length - 1;
  $("load").disabled = state.busy;
  $("reset-learning").disabled = state.busy;
  $("step").disabled = !active || ended || state.timer !== null;
  $("play").disabled = !active || ended || state.timer !== null;
  $("pause").disabled = !active || state.timer === null;
  $("replay").disabled = !active || state.index === 0;
  $("export-csv").disabled = !active;
  $("export-json").disabled = !active;
}

function render() {
  const frame = state.run.frames[state.index];
  if (frame.outcome && !state.applied) {
    state.knowledge = state.run.knowledge;
    saveKnowledge();
    state.applied = true;
  }

  $("tick").textContent = String(frame.tick).padStart(2, "0");
  $("phase").textContent = frame.phase;
  $("priority").textContent = frame.priority ? "Mayday" : "Routine";
  $("reserved").textContent = frame.reserved ?? "—";
  $("delay").textContent = frame.normal_delay;
  $("visibility").textContent = frame.weather.visibility_km === null
    ? "UNKNOWN"
    : frame.weather.visibility_km + " km";
  $("crosswind").textContent = frame.weather.wind_kt === null
    ? "UNKNOWN"
    : frame.weather.wind_kt + " kt from " + frame.weather.direction + "°";
  $("fuel").textContent = frame.fuel + "%";
  const flights = Object.entries(frame.flights || {});
  $("aircraft-label").textContent = flights.map(([flightId, flight]) =>
    flightId + " · " + (flight.landing_tick !== null
      ? "touchdown"
      : frame.priority ? "emergency arrival" : "inbound")
  ).join("   /   ");
  $("aircraft").dataset.mode = flights.length > 0 && flights.every(([, flight]) =>
    flight.landing_tick !== null) ? "landed" : frame.priority ? "emergency" : "routine";
  runwayView("left", "09L", frame);
  runwayView("right", "09R", frame);
  const dispatchedTeams = flights.filter(([, flight]) => flight.team);
  const responseStrip = $("response-strip");
  responseStrip.dataset.status = dispatchedTeams.some(([, flight]) => flight.team.ready)
    ? "staged" : dispatchedTeams.length ? "enroute" : "standby";
  $("response-title").textContent = dispatchedTeams.length
    ? dispatchedTeams.map(([flightId, flight]) =>
      flightId + " · " + flight.team.name + (flight.team.ready ? " · staged" : " · en route")
    ).join(" / ")
    : "Response teams on standby";
  $("response-detail").textContent = dispatchedTeams.length
    ? dispatchedTeams.map(([flightId, flight]) =>
      flightId + ": " + (flight.team.ready
        ? "staged at " + flight.team.route.at(-1)
        : flight.team.route.join(" → ") + " · ETA tick " + flight.team.arrival)
    ).join(" | ")
    : "Reserve position: " + actionNames[state.run.action];
  const team = frame.team;
  if (team?.bdi) {
    $("bdi-state").innerHTML =
      "<strong>Beliefs:</strong> " + JSON.stringify(team.bdi.beliefs) +
      "<br><strong>Desires:</strong> " + team.bdi.desires.join(", ") +
      "<br><strong>Intentions:</strong> " + team.bdi.intentions.join(", ");
  } else {
    $("bdi-state").textContent = "BDI state appears when a response team is dispatched.";
  }
  renderMessages(frame.event_count);
  renderDecisionTimeline(frame);
  renderComparison(frame);
  renderFlightResults(frame);
  renderBenchmark();
  renderSensitivity();
  renderConfidence(frame);
  updateButtons();
}

function stopPlayback() {
  clearInterval(state.timer);
  state.timer = null;
}

function step() {
  if (state.index < state.run.frames.length - 1) {
    state.index += 1;
  }
  if (state.index === state.run.frames.length - 1) {
    stopPlayback();
  }
  render();
}

async function loadScenario() {
  if (!$("seed").reportValidity() || !$("benchmark-seeds").reportValidity()) {
    return;
  }
  stopPlayback();
  state.busy = true;
  $("error").hidden = true;
  updateButtons();
  try {
    const scenario = $("scenario").value;
    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scenario,
        seed: Number($("seed").value),
        benchmark_seeds: Number($("benchmark-seeds").value),
        knowledge: state.knowledge,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error);
    }
    state.run = { ...data, scenario };
    state.index = 0;
    state.applied = false;
    render();
  } catch (error) {
    $("error").textContent = "Could not load the simulation. " + error.message;
    $("error").hidden = false;
  } finally {
    state.busy = false;
    updateButtons();
  }
}

$("play").addEventListener("click", () => {
  if (state.timer === null) {
    state.timer = setInterval(step, 900);
    step();
  }
});
$("pause").addEventListener("click", () => {
  stopPlayback();
  updateButtons();
});
$("step").addEventListener("click", step);
$("replay").addEventListener("click", () => {
  stopPlayback();
  state.index = 0;
  render();
});
$("load").addEventListener("click", loadScenario);
$("reset-learning").addEventListener("click", () => {
  state.knowledge = {};
  if (state.run) {
    state.applied = true;
    render();
  }
  saveKnowledge();
  loadScenario();
});
$("export-csv").addEventListener("click", exportCsv);
$("export-json").addEventListener("click", exportJson);
$("log-agent").addEventListener("input", () => {
  if (state.run) renderMessages(state.run.events.length);
});
$("log-performative").addEventListener("change", () => {
  if (state.run) renderMessages(state.run.events.length);
});

bindTabs();
loadScenario();
