# Log detective

Find what changed in a log before the errors began, with the lines that show it.

![A log of an invented parcel service: the timeline, the moment errors begin to rise, and a changed setting three minutes earlier](docs/images/main.png)

## What it does

For the engineer who is on call and has a log, but not yet a cause.

- Upload or paste a log. It is grouped into kinds of message, and placed on a timeline.
- See where errors began to rise, which messages are new since then, and which deployments, restarts or changed
  settings came shortly before.
- See bursts of one message, and times when the log went silent.
- Every finding lists the lines that show it. One click opens them.
- If you ask for them, get up to three possible causes from the AI, with quotes, what would disprove them and what to
  check next.
- Keep notes with the log. Investigations are shared with everybody in your organization.

## How it works

```
log ─► remove secrets ─► save ─► read time, level, source ─► group into kinds of message
                                          │
        findings with line numbers ◄──────┴─► timeline ─► moment when errors begin to rise
                  │
                  └─► up to 220 lines ─► AI hypotheses, if asked for ─► check every quote
```

1. Four forms are understood: text with ISO times (also `level=error msg="…"`), syslog, web access logs, and one JSON
   object per line. Lines of a stack trace belong to the line above them.
2. Numbers, addresses and ids are masked, so `Order 51 accepted` and `Order 52 accepted` count as one kind.
3. The start of the incident is the first error at the point that best separates a low from a high share of errors.
   Lines are compared by time, so exports that start with the newest line and joined files work too.
4. Changes are looked for in the 15 minutes before that moment, by words such as deploy, config, restart and migrate.
   Close in time does not prove cause, and the page says so.

## Where AI is used, and how it is checked

- **Findings use no AI.** They are counts and rules, and the same log always gives the same result.
- **Hypotheses** come from Claude, only when you ask. It gets the evidence of the findings, the lines around the
  start of the errors, and one example of each kind of message.
- Code then checks that each quote is on the line it cites. Quotes that are not are shown as rejected, and the confidence
  of that hypothesis is set to low.
- This proves that the quoted text is in the log. It does not prove the cause. The confidence is the AI's own judgement.
- Without AI everything else works, and the page says why there are no hypotheses.

## How good it is

There is one labelled example: an invented checkout incident of 2,066 lines, where a smaller connection pool causes
errors. The product puts the start at line 768, which is the first failed connection, and lists the changed pool setting
among its first four findings.

```sh
uv run pytest -q tests/unit/test_log_detective.py -k sample_incident
```

This shows that the method works on a clear, synthetic case. It says nothing about how often it finds the cause in real
logs, which has not been measured. The hypotheses have been tested with prepared replies only: live model output has
not been tried.

## Try it with the API

```sh
curl https://app.example.com/api/v1/log-detective/investigations/files -H "Authorization: Bearer $KEY" -F file=@parcels.log
```
```json
{"id": "01a2a69b-e550-…", "name": "parcels.log", "status": "analysing", "lines": 1866, "redacted": 0, …}
```

Read it until the status is `ready`:

```sh
curl https://app.example.com/api/v1/log-detective/investigations/$ID -H "Authorization: Bearer $KEY"
```
```json
{"status": "ready", "analysis": {"events": 1866, "timed": 1866, "onset": {"line": 1158, "time": 1793696135.0},
  "findings": [
    {"kind": "new", "title": "New after errors began: service=labels msg=\"label printer did not answer in time\" …",
     "detail": "First seen at line 1158. 146 times in this log.", "lines": [1158, 1164, 1173, …], …},
    {"kind": "change", "title": "Change before errors began: service=labels msg=\"config reloaded: print.timeout_ms changed from 5000 to 500\" …",
     "detail": "3.4 minutes before the first error of the incident (line 1158). Close in time does not prove cause.",
     "lines": [1086], …}, …], …}, …}
```

## Limits

- **Size:** 5 MB and 200,000 lines for each log, and 10,000 characters for each line. The free plan keeps 25 MB of logs, the
  team plan 250 MB, the business plan 1,000 MB.
- **Format:** plain UTF-8 text. Unpack `.gz` files first. Other time formats, such as `Tue May 12 14:00:00 2026`, are
  read as text without a time. The page says when many lines have no time.
- **Times:** without a zone they are read as UTC, so two servers in different zones do not line up. Syslog has
  no year; the latest one that is not in the future is used. One line with a wildly wrong date stretches the timeline.
- **Start of errors:** it needs at least 20 lines with a time and 3 errors, and a quiet period before them. If the log
  begins during the incident, there is nothing to compare with.
- **Levels:** a line without a level counts as an error when it has a word such as "failed" or "timeout", also in
  "0 failed". Errors that are logged as INFO are missed.
- **Language:** level names and the words for changes are English.
- **Not live:** it reads one file at a time and does not follow a running system.

## Data and privacy

- **Stored:** the lines of the log, the findings, the hypotheses and the notes, with the email address of the person who
  added the log or last changed the notes.
- **Removed before saving:** passwords, keys, tokens and cookies that are recognized. The page shows how many. Names,
  addresses and customer numbers stay, so check your log first.
- **Who sees it:** everybody in your organization, and programs with one of its API keys. Every member can delete
  investigations.
- **Sent to Anthropic:** up to 220 lines and the findings, only when you ask for hypotheses. Email addresses are taken
  out; other personal data may remain.
- **How long:** until somebody deletes the investigation. This removes the log, findings, hypotheses and notes at once;
  backups keep them for 14 days.


## Run it on your computer

Needs [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
deploy/dev.sh up                                                        # database, Redis, migrations
uv run uvicorn --factory entrypoints.api:create --port 8000 --reload    # http://127.0.0.1:8000
uv run platform-worker                                                  # in a second terminal
```

Sign up on the page. Without a mail server, the link to confirm your address is printed in the worker's log.
Everything except the AI features works without a key. To switch them on, set `ANTHROPIC_API_KEY` for the worker.

## Put it online

```sh
deploy/setup.sh                 # asks for domain, email and AI settings; creates passwords
deploy/deploy.sh --monitoring   # builds, backs up, migrates and starts everything with HTTPS
```

One server with 2 CPUs and 4 GB memory is enough to start. [docs/OPERATIONS.md](docs/OPERATIONS.md) covers the first
deployment, updates and undoing them, backups and restore, and what to do when something is wrong.

## What it comes with

| Part | What it does |
|---|---|
| Accounts | Sign-up, email confirmation, password reset, teams with roles, API keys, history |
| Separate customers | Every query names the customer, and Postgres row-level security enforces it again |
| AI spending limits | Per customer and for the whole service, reserved before each call |
| Background jobs | A queue in Postgres, saved together with the change that needs it |
| Monitoring | Grafana dashboard, Prometheus, and warnings by email: errors, speed, jobs, AI cost, database, disk, backups |
| Backups | Every day, checked when they are made, with a tested restore script |
| Build | GitHub checks lint, types and all tests against real Postgres and Redis, then publishes the image |

## Code

```
src/
  products/log_detective/
    domain/             rules and calculations, without any framework
    application/        use cases, and the interfaces they need
    infrastructure/     Postgres and other outside systems
    api/  web/          HTTP routes, pages
  foundation/           accounts, limits, jobs, AI access, in the same layers
  entrypoints/          API server, worker, operator's commands
migrations/  deploy/  tests/  docs/
```

- [API](docs/API.md): every route. A running service describes each field at `/docs`.
- [Architecture](docs/ARCHITECTURE.md): how the parts work together, and why.

```sh
uv run ruff check . && uv run mypy && uv run pytest -q -n 4    # needs deploy/dev.sh up
```

## Not included

- Payments. Plans exist and are enforced; an operator sets them with `platform-admin set-plan`.
- Terms of service and a privacy policy. You need both before you take customers. Customers' texts are sent to
  Anthropic for the AI features, so name it as a processor of their data.
- Two-factor sign-in, single sign-on, and running on more than one server without changes to `compose.yaml`.

This repository is generated from a larger one that shares the foundation between products.
