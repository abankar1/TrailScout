---
type: Runbook
title: Hosting the Public Website
description: How TrailScout runs as a public website at trailscout.fyi with no accounts. Covers what public mode changes, agent mode on claude-haiku-5-5 and its limits, the settings and costs, and the steps to run it on your own server with systemd and Caddy (how trailscout.fyi runs) or on Fly.io, with Cloudflare DNS.
resource: deploy/server
tags: [hosting, deployment, self-hosting, systemd, caddy, fly-io, cloudflare, docker, public-site]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Hosting the Public Website

The [web UI](web-ui.md) can run as a public website, open to anyone with no sign-up. `trailscout.fyi` runs this way, on its own server ([Run on your own server](#run-on-your-own-server)). Setting `TRAIL_SCOUT_PUBLIC=1` turns on public mode; the server's environment file and the Docker image both set it.

## What public mode changes

| | Local tool (`python main.py ui`) | Public site (`TRAIL_SCOUT_PUBLIC=1`) |
|---|---|---|
| Who plans | Local Qwen (the default when it can run, else the rules), replay, hosted models or rules | Agent mode (the crew on `claude-haiku-5-5`), the default while the site has a key and plans left today; otherwise the rules. No recorded demos: the image has no cassettes, and a replay request is refused |
| Where | Your saved location, a place, or demo data | A place the visitor types, or demo data. The server's own location is never used |
| When | The demo calendar, your own times, or the busy times from a calendar file you import | The visitor's own times (the page suggests 06:30 to 08:00 for a run and 06:30 to 09:30 for a hike), or the busy times from a calendar file they import |
| Runs and hikes | Your run log in `data/run_log.csv` | Kept in the visitor's browser and sent with each plan. The server stores none |
| Trail preferences | `data/trail_prefs.csv` | Not used |
| Days | Any | Yesterday to a week ahead |

Everything else works the same: the choice of Run or Hike, the Flow, the crew, the scoring and the decision tree.

## Agent mode

The page has an **Agent mode** switch:

- **On:** the four agents plan on `claude-haiku-5-5`.
- **Off:** the rules plan, free and instant.

The switch starts on when the site has an `ANTHROPIC_API_KEY`, and a plan that doesn't name a planner runs in agent mode. It is greyed out, with the reason, when there's no key or once the day's agent-mode plans are used up. The browser remembers each visitor's choice.

An agent-mode plan costs about $0.003 to $0.006: roughly 7,000 input and 5,000 output tokens, at $0.10 and $0.50 per million. These limits keep the bill bounded:

- **Per visitor:** 3 agent-mode plans, then 1 more every 10 minutes (6 an hour).
- **Per day:** `TRAIL_SCOUT_AGENT_DAILY_CAP` agent-mode plans for the whole site. The default is 100, which is at most about $0.60 a day.
  - The count is kept in `hosted-usage.json` in the cache folder, so a restart doesn't reset it.
  - It resets at midnight UTC.
  - When 10 or fewer are left, the page shows how many.
- **Optional passphrase:** set `TRAIL_SCOUT_PASSPHRASE` and only visitors who type it get agent mode. Everyone else still gets the rules.

When a visitor hits a limit, the page says so and plans with the rules instead.

## Other limits

| What | Limit |
|---|---|
| Plans per visitor | 10, then 1 a minute |
| Place searches and run or hike checks per visitor | 40, then 60 a minute |
| Calendar imports per visitor | 6, then 2 a minute |
| Plans running at once | 4 rules or demo plans and 2 agent-mode plans. Up to 20 and 8 more wait in line; past that, the page says the site is busy |
| Request size | 64 KB, or 1 MB for a calendar file |

A visitor here means an IP address. The app reads it from the header named by `TRAIL_SCOUT_CLIENT_IP_HEADER`, which the proxy in front of it sets, so a visitor can't forge it:

- Behind Caddy it is `X-Real-IP`, set from the connection, replacing anything the visitor sent. The app listens on 127.0.0.1 only, so nothing reaches it except through Caddy.
- On Fly.io it is `Fly-Client-IP`, set by Fly's proxy.

Addresses stay in memory only, until that visitor's allowance refills (at most half an hour).

## Settings

| Variable | Meaning |
|---|---|
| `TRAIL_SCOUT_PUBLIC` | `1` for public mode. The Docker image sets it |
| `ANTHROPIC_API_KEY` | Turns agent mode on. Keep it in the server's environment file (readable by root only) or a Fly secret, never in the repository |
| `TRAIL_SCOUT_AGENT_DAILY_CAP` | Agent-mode plans a day for the whole site. Default 100; 0 turns agent mode off |
| `TRAIL_SCOUT_PASSPHRASE` | Optional. Limits agent mode to visitors who know it. Keep it where the key is |
| `TRAIL_SCOUT_CLIENT_IP_HEADER` | The header that holds the visitor's address behind a proxy: `X-Real-IP` behind Caddy, `Fly-Client-IP` on Fly (set in `fly.toml`) |
| `TRAIL_SCOUT_MODEL`, `TRAIL_SCOUT_WRITER_MODEL` | Other models for the agents ([crew.md](crew.md)) |
| `TRAIL_SCOUT_CACHE_DIR` | Where the trail cache and the daily count live: `/opt/trailscout/data/cache` on your own server, `/data/cache` on the volume in the image |
| `PORT` | The port the Docker image's server listens on (8080). On your own server the unit passes `--port 8080` to uvicorn |

## Try it locally

```bash
python main.py ui --public --port 8011              # public mode without Docker: http://127.0.0.1:8011
                                                    # (or Live preview in the local UI's header)
docker build -t trailscout .
docker run --rm -p 8080:8080 trailscout            # the image as deployed: http://localhost:8080
```

The image has no `config.json`. To try agent mode in it, pass the key from yours as an environment file, so it never appears on a command line:

```bash
docker run --rm -p 8080:8080 --env-file <(python3 -c 'import json; print("ANTHROPIC_API_KEY=" + json.load(open("config.json"))["ANTHROPIC_API_KEY"])') trailscout
```

Every agent-mode plan is billed, including plans made locally.

### Check the agents on Haiku first

```bash
python scripts/smoke_test_models.py
```

This check costs well under a cent. On 2026-11-27 it passed with `claude-opus-5-5` as the judgment model. It hasn't yet run with `claude-haiku-5-5` in that role, so run it before going live.

If the tool-loop check fails, set `TRAIL_SCOUT_MODEL=claude-opus-5-5` in the site's environment (the server's environment file, or `fly.toml`'s `[env]`) and lower the daily cap. With Opus a plan costs about $0.10 to $0.20, so a cap of 20 keeps the day under about $4.

## Run on your own server

`trailscout.fyi` runs on one small Linux server with systemd and Caddy, next to other services. `deploy/server/` has the files:

| File | What it does |
|---|---|
| `setup.sh` | One-time setup, run as root: a `trailscout` system user, a clone of the `release` branch in `/opt/trailscout/repo`, a Python 3.12 venv, the environment file and the units below. It then starts the app and the deploy timer |
| `trailscout.service` | Runs uvicorn as `trailscout` on 127.0.0.1:8080. Capped at half a core and 1 GB of memory, and sandboxed by systemd: it can write only to `/opt/trailscout/data` |
| `trailscout.env.example` | Public mode, the cache folder, the visitor-address header, the daily cap, and telemetry off. Installed as `/etc/trailscout/trailscout.env`, readable by root only |
| `deploy.sh`, `trailscout-deploy.service`, `trailscout-deploy.timer` | Every 5 minutes: fetch `release`, and if it moved, install the requirements, restart the app and check `/healthz`. If the new commit fails the check, go back to the one that was running |
| `trailscout.caddy` | The site for Caddy: HTTPS certificates, `www` and `http://` redirected to `https://trailscout.fyi`, the visitor's address in `X-Real-IP`, no access log, and a one-line answer while the app restarts |

The server, its firewall and the DNS are yours to set up:

1. On a server with systemd, git, Python 3.12 and Caddy, and ports 80 and 443 open, copy `deploy/server/` over and run this in it. It takes a few minutes on one core, mostly installing requirements, and ends by printing `{"ok":true}` from `/healthz`:

   ```bash
   sudo ./setup.sh
   ```

2. In Cloudflare's DNS for `trailscout.fyi`, point `A` records for `@` and `www` at the server, set to **DNS only** (grey cloud). Behind Cloudflare's proxy the app would see Cloudflare's addresses instead of visitors', so the per-visitor limits would lump visitors together.

3. Add `trailscout.caddy` to Caddy's config, then check it and reload. Caddy gets the certificates within a minute:

   ```bash
   sudo caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
   ```

4. For agent mode, add the key to the environment file without typing it on a command line. Run this from the repo on your own machine, with your server's SSH name in place of `SERVER`. It reads the key from `config.json`:

   ```bash
   python3 -c 'import json; print("ANTHROPIC_API_KEY=" + json.load(open("config.json"))["ANTHROPIC_API_KEY"])' | ssh SERVER 'sudo tee -a /etc/trailscout/trailscout.env >/dev/null && sudo systemctl restart trailscout'
   ```

From then on, merging `main` into `release` is the whole deploy: the timer picks it up within 5 minutes. To deploy at once, run `sudo systemctl start trailscout-deploy`. `journalctl -u trailscout-deploy` shows what each run did, and `journalctl -u trailscout` shows the app's log.

**No access log, on purpose.** `/api/places?q=` carries what a visitor types into the Where box, so an access log would hold visitors' addresses next to the places they searched. The privacy page promises no log does. So Caddy keeps none for the site, and its error handler keeps it from logging failed requests while the app restarts. There is no flood ban reading a log either: the app's per-visitor limits and the service's CPU and memory caps bound what one visitor can do.

## Or deploy on Fly.io

The repo has everything Fly needs:

- `Dockerfile`: Python 3.12, runs as a non-root user, public mode on. It copies no replay cassettes, so the site always plans live.
- `fly.toml`: one machine in `iad` that sleeps when idle, a volume at `/data` and a `/healthz` check.
- `.dockerignore`: keeps tests, docs, `config.json`, the cassettes and personal data out of the image.

The account, billing, secrets and DNS are yours to set up:

1. Install `flyctl` and sign in:

   ```bash
   brew install flyctl
   ```

   ```bash
   fly auth login
   ```

2. Create the app. If the name `trailscout` is taken, pick another and change `app` in `fly.toml`:

   ```bash
   fly apps create trailscout
   ```

3. Create the volume for the trail cache and the daily count:

   ```bash
   fly volumes create trailscout_data --region iad --size 1
   ```

4. Give the app the key without typing it on a command line. This reads it from `config.json`:

   ```bash
   python3 -c 'import json; print("ANTHROPIC_API_KEY=" + json.load(open("config.json"))["ANTHROPIC_API_KEY"])' | fly secrets import
   ```

   For a passphrase, set `TRAIL_SCOUT_PASSPHRASE` in `config.json` and import it the same way. Fly secrets are environment variables, and the environment always wins over `config.json`.

5. Deploy, then open `https://trailscout.fly.dev` to check it:

   ```bash
   fly deploy
   ```

6. Ask Fly for certificates for the domain:

   ```bash
   fly certs add trailscout.fyi
   ```

   ```bash
   fly certs add www.trailscout.fyi
   ```

7. In Cloudflare's DNS for `trailscout.fyi`, add these records, all set to **DNS only** (grey cloud). `fly ips list` shows the addresses.

   | Type | Name | Content |
   |---|---|---|
   | `A` | `@` | The app's IPv4 address |
   | `AAAA` | `@` | The app's IPv6 address |
   | `CNAME` | `www` | `trailscout.fly.dev` |

   Keep Cloudflare's proxy off, for two reasons. Fly issues the certificate itself, and behind the proxy Fly would see Cloudflare's addresses instead of visitors', so the per-visitor limits would lump visitors together. `fly certs show trailscout.fyi` says when the certificate is ready. The site then redirects `www` to the bare domain and turns on HSTS.

8. Optional: deploy from the `release` branch. Run `fly tokens create deploy`, then save the token as the repository secret `FLY_API_TOKEN`: either run `gh secret set FLY_API_TOKEN` and paste it when asked, or use the repository's settings page. From then on, each push to `release` runs the tests, builds the image, plans once with it, and deploys (`.github/workflows/deploy.yml`). Pushes and pull requests to `main` run the same checks but never deploy, so the live site changes only when `main` is merged into `release`. Without the secret, the workflow stops before deploying.

## What the server keeps

- **The trail cache** in `TRAIL_SCOUT_CACHE_DIR`: the OpenStreetMap trails for each place searched, named by its coordinates rounded to about 1 km. Not tied to any visitor. A place's trails are kept 6 months, and the cache is capped at 100 MB (about 11,000 places; on Fly, a tenth of the 1 GB volume). Past the cap, the places used least recently are dropped ([data-sources.md](data-sources.md#trails-openstreetmap)).
- **`hosted-usage.json`:** today's date and how many agent-mode plans were made.
- **In memory only:** finished plans for 15 minutes, so the page can fetch them, and visitor addresses for the limits.
- **The log:**
  - It records each request's method, path, status and time, and for a failed plan, the error's type and where in the code it happened.
  - It records no IP addresses, query text, places or calendar data.
  - The access log is off. The HTTP libraries log warnings only, because at INFO they log every outgoing URL, and those URLs hold the place a visitor typed.
  - On your own server, Caddy in front of the app keeps no access log for the site either ([Run on your own server](#run-on-your-own-server)).

The site's own privacy page (`/privacy`, from `trailscout/web/static/privacy.html`) explains this to visitors. [privacy.md](privacy.md) covers the repository.

## Costs

- **Your own server:** whatever it costs you. The app uses about 250 MB of memory and little CPU, so it fits beside other services on a small free-tier cloud server, as `trailscout.fyi` does. Caddy's certificates from Let's Encrypt are free.
- **Fly.io, if used instead:** one shared-CPU machine with 1 GB of memory that stops when nobody is using it, plus a 1 GB volume. Check Fly's pricing page. At this size it should be a few dollars a month at most.
- **The model:** about $0.003 to $0.006 per agent-mode plan. The daily cap allows at most about $0.60 a day.
- **Free services:** Cloudflare DNS, Open-Meteo and Overpass cost nothing. Open-Meteo's free API is for non-commercial use, so a commercial site would need its paid plan. The trail cache keeps Overpass requests down.

## One machine on purpose

The limits, the daily count and the plan queue all live on one machine. A second machine would keep its own of each and double the allowance. Before scaling out, move them to a shared store.

## Related

- [Web UI and Decision Tree](web-ui.md)
- [Privacy](privacy.md)
- [The Crew](crew.md)
- [Running and Operating TrailScout](operations.md)
- [Data Sources](data-sources.md)
- [Roadmap](roadmap.md)
- [Documentation Index](index.md)
