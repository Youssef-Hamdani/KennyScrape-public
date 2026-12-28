# KennyScrape

KennyScrape reads the inventory of four scrapyards around Montréal and looks for used parts that are worth pulling and reselling.

I started it after buying a Chrysler 200 that turned out to have collision damage nobody had told me about. I spent a lot of time reading about suspension parts, compatibility, prices and scrapyards to deal with it. Along the way I noticed that some parts sit in local yards for far less than they sell for online. Scraping the inventory was the easy part. The harder question is which parts are worth buying.

## The triage loop

![Triage loop design: every new car goes through cache checks, scoring and a cost check before it reaches the market agent](docs/triage-loop.png)

Looking up resale prices for every part on every car would be slow and expensive. This loop decides which cars deserve a lookup, and which parts to check on them. The canvas is the design I work from, so it includes a few steps that aren't coded yet (see [Status](#status)).

## How the agents fit together

```mermaid
flowchart TD
    IN[New arrivals] --> DB[(SQLite)]
    DB --> TRI

    subgraph LOOP[For each car]
        TRI[Triage agent] -->|worth researching| MKT[Market agent]
        TRI -->|not worth a lookup yet| DIS[Discovery target]
        MKT --> SCO[Scoring]
    end

    MKT -->|evidence contradicts it| BLK[Blocked]
    SCO --> OPP[Ranked opportunities]
    DIS --> OPP
    OPP --> YARD[Trip to the yard]
    YARD --> FB[Field feedback]
    FB -->|part history and past failures| TRI

    MKT -.-> FIT[Fitment agent]
    YARD -.-> LST[Listing agent]

    classDef planned stroke-dasharray: 5 5
    class FIT,LST planned
```

Dashed boxes are planned.

- **Triage agent:** scores each car's parts using cost, part type, past results and similar vehicles. It keeps up to 8 candidates: some that look like safe bets and some unproven ones.
- **Market agent:** looks up sold listings, throws out titles that don't match the part, and checks how often it sells.
- **Scoring:** combines the triage score, expected profit, demand and history, and saves how it got there.
- **Field feedback:** records what happened at the yard. If a part turned out to be the wrong match or too hard to remove, similar parts lose points next time.

### Inside an agent

Triage and market research both run on plain rules. Each one can also use an LLM (DeepSeek or a local Ollama model) that calls tools in a loop until it has an answer or runs out of steps.

```mermaid
flowchart LR
    C[Context] --> L[LLM]
    L -->|tool call| T[Tool executor]
    T -->|result| L
    L -->|final answer| V[Validate and merge]
    R[Rule-based result] --> V
```

The LLM can only move a score by a limited amount, so the rules still have the final say.

## Problems I had to think about

**A good margin isn't enough.** A part that makes $100 but takes six months to sell ties up money I could have used on other parts. The market agent looks at how recent and how regular past sales are, and that counts toward the final score.

**A missing car doesn't mean a sale.** Yard listings can be out of date, so a change in inventory isn't reliable proof of demand. Demand comes from sold listings instead.

**Research costs money.** Cheap checks run first, and only a few parts per car get a market lookup. Scores from earlier cars of the same make and model are reused.

**Proven parts only teach you so much.** The shortlist mixes parts that look safe with a few unproven ones, so the system can still find something new.

## Data collected so far

From June 16 to 26, 2026:

| Yards | Vehicles | Vehicle snapshots | Part listings |
| ---: | ---: | ---: | ---: |
| 4 | 635 | 780 | 372,745 |

## Running it

Needs Python 3.10 or newer.

```sh
pip install -r requirements.txt
python src/main.py scrape
python src/main.py opportunities
python scripts/run_operator_web.py
```

Market research needs a sold-listings API key in `SOLD_COMPS_API_KEY`. The DeepSeek option needs `DEEPSEEK_API_KEY`.

The database isn't included, so run a scrape first. The scripts in `src/scripts` are smoke tests. Most of them need a local database with data in it.

## Project layout

| Folder | Contents |
| --- | --- |
| `src/clients` | Yard scraper, VIN lookup, sold listings |
| `src/pipelines` | Scrape and opportunity pipelines |
| `src/agent` | Triage, market research, scoring, LLM tools |
| `src/db` | Schema and queries |
| `src/operator_web` | Flask dashboard |

## What I learned

I spent about two weeks on the architecture and sequence diagrams before building the agents, which I wrote with AI help. The code grew quickly, and small changes started to require understanding too much of it at once. I had added abstractions I didn't need and dependencies that were hard to see. I refactored several times to fix that, and I now pay much more attention to whether someone could follow the code without me explaining it.

## Status

This is a working prototype. Scraping, triage, market research, scoring, feedback and the dashboard are coded. The fitment agent, listing agent, pull budget manager and automatic runs when new cars arrive are still designs.

Independent project, not affiliated with any scrapyard.
