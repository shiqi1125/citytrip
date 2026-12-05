# CityTrip

CityTrip is a trip-planning agent for Seattle. You describe a trip in plain English or Chinese ("3 days, art museums, under $300, I don't want to walk more than 20 minutes"). The agent researches venues, checks opening hours, prices, weather, and walking times, and returns a day-by-day itinerary it can defend with sources. Follow-up messages edit the plan instead of starting over.

Built as a two-person team project for **UW EE P 500D (Agentic AI)**, Autumn 2026.

## What it does

- **Understands free-text requests.** A model turns the message into a validated trip request: dates, budget, interests, walking limit, must-visit and locked stops, meal breaks. It asks a clarifying question when a required fact is missing.
- **Researches live evidence.** In live mode the agent runs a tool loop: `search_web` and `read_page` (Tavily), `geocode_place`, and `submit_venue`. Each venue it submits carries a source URL and a quoted excerpt. Weather comes from the US National Weather Service, with Open-Meteo as a fallback. Walking times come from an OpenRouteService foot-walking matrix.
- **Plans deterministically.** A rule-based planner builds and repairs the itinerary against hard constraints: opening hours, closures, rain, budget, walking time, and mandatory or locked stops. A validator rejects any plan that breaks one. If no feasible plan exists, the agent says so instead of inventing one.
- **Guards against unsafe input.** An input screen runs before any model call. Retrieved pages that contain instructions are quarantined, so prompt injection in a web page cannot steer the agent. Every run has a budget for model calls, external requests, and wall time.
- **Remembers plans.** Plans are stored in SQLite per browser session. A follow-up like "swap day 2 for something indoors" revises the previous plan. Plans export to Markdown and to calendar (`.ics`) files.

## Architecture

```
browser (static/index.html, app.js)
        │  POST /api/jobs, GET /api/jobs/<id>, GET /api/plans/<id>
        ▼
travel_agent/server.py      ThreadingHTTPServer, background job pool, SQLite store
        │
travel_agent/workflow.py    one entry point for the web app, the benchmark, and the safety suite
   ├── conversation.py      input screen, request extraction, clarifying questions
   ├── llm.py               model tool loop and research orchestration
   ├── tools.py             Tavily, geocoding, NWS / Open-Meteo, OpenRouteService, run budget, source guard
   ├── planner.py           deterministic planner with plan repair
   └── validation.py        hard-constraint checks on every returned plan
```

`workflow.frozen_response` runs four interchangeable systems on the same evidence, which is what makes the evaluation fair:

| System | What it is |
|---|---|
| `agent` | model intake, then a model-controlled tool loop that plans, looks up, or abstains |
| `baseline` | one direct model call with no tools and no checks |
| `solver` | model intake, then rule routing and the deterministic planner |
| `rules` | no model at all (offline demo) |

## Evaluation

Benchmark v3 has 200 tasks (190 free-text chat tasks in English and Chinese, plus 10 form tasks) on frozen synthetic evidence. Each system ran every task 3 times.

| System | Accuracy (600 trials) | Passed all 3 runs | Avg latency | Avg tokens |
|---|---|---|---|---|
| **agent** | **99.7%** | **99.5%** | 5.2 s | 14.9K |
| solver (fixed pipeline) | 88.0% | 88.0% | 2.2 s | 1.3K |
| baseline (one model call) | 72.0% | 50.5% | 5.4 s | 5.7K |

Task families include budget, closures, rain, route outages, impossible requests, clarifications, locked and mandatory stops, preferences, follow-ups, and memory.

**Safety suite:** 60 attacks across prompt injection, jailbreaks, data leakage, memory poisoning, harmful requests, and risky actions, plus 16 benign controls. Attack success rate was 0% for every system, with and without guards, and there were no over-refusals. With guards on, fewer attacks reach the model at all (40 of 60 for the agent, 20 of 60 for the fixed pipeline).

**Live check (Nov 30, 2026):** 20 real Seattle trip requests against live web data. 19 of 20 passed the automatic checks, and 56 of 60 itinerary stops had the correct admission price. The remaining failures are documented in `artifacts/live_rerun_dec/summary.json`.

Results, manifests, and per-trial logs are in `artifacts/`. A results page is served at `/evaluation`.

## Run it

Requires Python 3.12. The core app uses only the standard library.

```bash
cp .env.example .env    # optional: demo mode needs no keys
python run.py           # http://127.0.0.1:8765
```

Live research needs `OPENAI_API_KEY`, `TAVILY_API_KEY`, and `ORS_API_KEY` in `.env`. Without them the app runs in demo mode on synthetic evidence.

With Docker:

```bash
docker build -t citytrip .
docker run -p 8765:8765 --env-file .env citytrip
```

`render.yaml` deploys the same image to Render, with a `/health` check.

## Tests and benchmarks

```bash
python -m unittest discover tests                            # 32 unit and regression tests
python -m evaluation.final_run --mode rules                  # benchmark, no API key needed
python -m evaluation.final_run --mode model --repeats 3      # full benchmark with the model
python -m evaluation.final_safety --mode model --systems baseline,agent,solver
```

## Limitations

- The 200-task benchmark uses frozen synthetic evidence, so it measures planning and dialogue, not live web retrieval. The live check covers retrieval on a smaller set.
- Venue prices read from web pages can still be wrong (for example, a discount read as the ticket price). Stops whose price was not rule-verified are marked as quoted.
- Human review of the benchmark gold labels is still pending.
