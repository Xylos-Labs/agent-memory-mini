# Sector pack pilot - shadow mode first

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.

A pilot pack is how a sector pack (bank, SOC, hospital, government,
law, university, coding - see `docs/PACK-SDK.md`) earns trust in a
real deployment without risking real people on day one. The rule is
simple and non-negotiable: **shadow mode first**. The pack observes,
records what it would have done, and humans keep making every actual
decision. Only measured shadow results can open the gate to step-up
actions, and only a named human can approve blocking anything.

This guide is the checklist, the metric definitions and the gate.
`examples/packs/pilot_metrics.py` computes the metrics,
`examples/packs/pilot_checklist.example.json` is the machine-readable
checklist, and `examples/packs/demo_packs.py` shows the packs running
on synthetic data (`docs/DEMO-PACKS.md`).

## What shadow mode means

- The pack records a would-have action for each event: `allow`,
  `review` or `block`. Nothing is actually allowed, reviewed or
  blocked by the pack.
- The existing system stays in charge: the bank login flow, the SOC
  analyst, the clinician, the developer. If the pack is switched
  off mid-pilot, nothing breaks.
- Humans label outcomes afterwards: `legitimate`, `confirmed_bad`
  or `unknown`. Unknown stays unknown. A label is never guessed to
  make the numbers look better.
- No passwords, secrets, card numbers or tokens ever enter the
  store. A pilot event needs a sector, a prediction, a label and a
  latency. The pack guardrails already refuse credential-shaped
  fields; the pilot data list must not ask for them in the first
  place.

## Phases

| Phase | Typical length | What happens | Exit evidence |
| --- | --- | --- | --- |
| 0. Discovery | 2 weeks | One narrow scope, baseline numbers, metrics and thresholds agreed, stop rules written | Signed scope and thresholds |
| 1. Shadow run | 4 to 6 weeks | Pack observes and records, humans decide and label, metrics computed weekly | Labelled events and weekly metric reports |
| 2. Step-up live | About 4 weeks | Only if the gate passes: medium risk gets step-up (for example MFA) or an analyst alert, high risk still alerts only | Friction and completion numbers |
| 3. Blocking | About 4 weeks | Only if phase 2 holds: high risk may be blocked with a human call-back or appeal path | Block review log |

Lengths are starting points from the bank and all-sector plans, not
promises. A university lab pilot can be shorter; a hospital or
government pilot will usually be longer. Skipping phase 1 is not an
option in any sector.

## Checklist

Copy `examples/packs/pilot_checklist.example.json`, set `done` to
true only when there is evidence, and keep the file with the pilot
records. The script validates it and reports required completion:

```bash
python examples/packs/pilot_metrics.py \
  --checklist examples/packs/pilot_checklist.example.json
```

The 22 example items sit in five phases:

- **Discovery** - one owner on each side, one narrow scope (one
  sector, one workflow, one site or team), a recorded baseline,
  metrics and thresholds agreed before data flows, stop rules and
  rollback in writing.
- **Data and security** - every field listed and minimised, no
  credentials in the store, store location and access confirmed,
  retention and deletion set including the exit date, sector legal
  and compliance review done for this scope.
- **Shadow run** - verified that shadow mode cannot block, step up,
  isolate or notify anyone; human labelling; weekly metrics with
  false positives reviewed by hand; latency tracked; surprises and
  near misses logged as pack records.
- **Review** - precision, recall and false positive rate on labelled
  events only; friction estimated as if review and block had been
  live; analyst time compared with the baseline using measured
  numbers only; worst false positives and false negatives written
  down with reasons.
- **Go or no-go** - every agreed threshold met on labelled data or
  the pilot stops; a named human approves any move out of shadow;
  exit plan ready (export, delete or hand over pilot records).

## Metrics

Feed labelled shadow events to the script as JSONL, one object per
line, or run it with no input to see invented synthetic events:

```bash
python examples/packs/pilot_metrics.py
python examples/packs/pilot_metrics.py --json
python examples/packs/pilot_metrics.py --input events.jsonl
```

```json
{"sector": "bank", "predicted": "review", "actual": "legitimate", "latency_ms": 12.5}
```

Optional `analyst_minutes` and `baseline_minutes` fields feed the
time-saved estimate. Definitions, exactly as computed:

| Metric | Definition | Why it matters |
| --- | --- | --- |
| Label coverage | labelled events / all events | Low coverage means the other numbers rest on little evidence |
| Flag rate | would review or block / all events | The workload and friction the pack would create |
| Review rate | would review / all events | Human queue size if step-up went live |
| Would-block rate | would block / all events | How many people would have been stopped |
| Precision | true positives / all flagged labelled | Of the flags, how many were right |
| Recall | true positives / all confirmed bad | Of the real bad events, how many were caught |
| False positive rate | false positives / all legitimate labelled | Friction on innocent people - the trust killer |
| False negative rate | false negatives / all confirmed bad | What slipped through as allow |
| Latency p50 and p95 | nearest-rank percentiles of `latency_ms` | Whether the pack fits the live path budget |
| Minutes saved | baseline minutes - analyst minutes, where both are recorded | Analyst time value, measured not claimed |

Unknown-labelled events count towards coverage and flag rates only.
They never enter precision, recall or the error rates. Per-sector
breakdowns are reported beside the overall numbers, because a good
average can hide one bad sector.

## Example thresholds - agree yours before the pilot

These are starting points for the discovery conversation, drawn from
the bank defence plan. They are not guarantees and not sector
standards. The pilot contract should name its own numbers before
phase 1 starts:

- Step-up (review) rate under 3 percent of normal, legitimate
  events in a bank login pilot.
- False positive rate low enough that the review queue the team
  actually has can clear it daily - compute the queue from the flag
  rate and real volumes, not from hope.
- Recall measured only on confirmed bad events, with the count of
  such events stated beside it. Recall on three events proves
  nothing.
- Label coverage high enough to trust the review - if most outcomes
  stay unknown, extend shadow mode instead of guessing.
- Latency p95 inside the budget the host system sets for its live
  path, measured in the deployment network, not on a laptop.

## Weekly review cadence

1. Compute metrics on the week of labelled events.
2. Read every false positive and false negative by hand. Tune
   thresholds or pack rules only from labelled evidence, and record
   each change as a pack decision record so the pilot stays
   point-in-time auditable.
3. Check label coverage and queue estimates. If coverage is falling,
   fix labelling before tuning anything.
4. Confirm the stop rules still hold. Anyone on either side can
   call a stop; shadow mode makes stopping free.

## The go or no-go gate

Move out of shadow only when all of these are true:

- Every threshold agreed in discovery is met on labelled data, with
  event counts stated.
- The checklist required items are complete with evidence.
- The worst false positives have a human appeal or call-back path
  designed before anyone can be blocked.
- A named human on the customer side approves the move in writing.
- Rollback to shadow mode is one switch and has been tested.

If any item fails, the honest outcomes are extend shadow mode, narrow
the scope, or stop. A stopped pilot with clean numbers is a success
of the method, not a failure to hide.

## Sector notes

- **Bank and fintech** - start with login-risk shadow scoring beside
  the existing MFA flow. Fraud loss avoided is reported only with
  bank-verified numbers.
- **SOC** - shadow beside the SIEM, measure analyst time per
  incident and recall on confirmed incidents.
- **Hospital** - one ward, handover notes only, clinician led, no
  patient-facing use in the pilot.
- **Government** - one department, one service, shadow alongside
  the existing paper or portal process.
- **Law** - one practice group, closed matters first, search value
  before any live-matter use.
- **University** - one lab or department, friendly scope, reference
  value and contributors.
- **Coding** - already the home sector; pilot new pack rules on one
  repository before rolling them wider.

## Honest limits

- Shadow metrics describe the past weeks of one narrow scope. They
  do not prove production safety, sector compliance or future
  fraud, incident or error rates.
- The metrics script computes; it does not label, tune, enforce or
  decide. Labels come from humans and confirmed outcomes.
- No compliance claim is made for any sector until the sector legal
  and compliance review, penetration test and other required work
  are actually done and evidenced.
- Synthetic events in the script and demo are invented. Pilot
  results are published only with customer permission and with
  counts beside every rate.

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
