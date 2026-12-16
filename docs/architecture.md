# Architecture

astra runs on one host (`saffron`), orchestrated by the HashiStack control plane in `/ruby/data/infra`
(`saffron-infra`): **Nomad** runs the long-running services, periodic jobs, and per-run Dagster batch
jobs; **Consul** handles service discovery; **OpenBao** stores all secrets; **Traefik** is the edge;
and **SigNoz** collects traces, metrics, and logs from all of them. Production always builds from the
deploy checkout at a pushed commit, and all runtime data lives under one data root.

```mermaid
flowchart LR
  drive[(Google Drive<br/>Craig recordings)] -->|craig-sync periodic| incoming[scribe/incoming]
  subgraph dagster [Dagster + NomadRunLauncher: one partition per session]
    scribe --> linguist --> mouthpiece[mouthpiece-backend]
    linguist --> chronicle[linguist chronicle]
    linguist --> wiki[session_wiki request]
  end
  incoming --> scribe
  wiki -->|request file| heartwood[heartwood agent<br/>Nomad periodic]
  linguist -->|writes| data[(astra-data clone)]
  heartwood -->|commits| data
  data -->|linguist-commit periodic<br/>commit + push| gh[(github astra-data)]
  data -->|build context| fe[akasha-frontend<br/>mouthpiece-frontend]
  mouthpiece --> episodes[(mouthpiece/episodes)]
  episodes --> fe
  traefik{{Traefik *.iridi.cc}} --> fe
  traefik --> svc[other services]
  dagster -.-> signoz[(SigNoz)]
  fe -.-> signoz
  svc -.-> signoz
```

## Where things run

| Concern | Runs as | Defined in |
|---|---|---|
| Session pipeline (scribe, linguist, mouthpiece, chronicle, heartwood request) | Dagster assets launched via `NomadRunLauncher` as parameterized Nomad batch jobs (`dagster-run`) using the `astra-dagster` image; `dagster-code` serves definitions and evaluates sensors/schedules, `dagster-daemon` dispatches runs | `dagster/definitions.py`, each app's `assets.py`, `/ruby/data/infra/jobs/astra/dagster*.nomad.hcl` |
| Long-running services (SSR frontends, Discord bots, overlay, render, portal, Postgres) | Nomad services in namespace `astra` (images built from `deploy/docker-compose.yml` build definitions and pushed to `127.0.0.1:5000`) | `/ruby/data/infra/jobs/astra/*.nomad.hcl`, `deploy/docker-compose.yml` |
| Edge (TLS, reverse proxy) | Traefik v3 (Nomad `platform` namespace) reading Consul service tags, Cloudflare DNS-01 wildcard TLS for `*.iridi.cc` | `/ruby/data/infra/jobs/platform/traefik.nomad.hcl`, Consul tags on each job |
| Secrets | OpenBao KV v2 (`secret/astra/*`): Nomad `vault {}` templates inject uppercase env vars into workloads; host CLIs use read-only AppRole `~/.config/astra/openbao-read.json` | `/ruby/data/infra/tofu/platform/openbao.tf`, `ontology/ontology-config/config.kdl` |
| Observability | SigNoz (Nomad `astra` namespace) and its OTel collector (also scrapes HashiStack control-plane metrics) | `/ruby/data/infra/jobs/astra/signoz.nomad.hcl`, `deploy/signoz/` |
| Periodic host jobs | Nomad periodic `raw_exec` batch jobs in namespace `astra` (wrapped by `deploy/nomad-periodic-run.sh`) | `/ruby/data/infra/jobs/astra/*.nomad.hcl`, `deploy/systemd/` scripts |
| CI | Forgejo Actions (`saffron-runner`); every job runs the `just` recipe of the same name | `.forgejo/workflows/ci.yml` |

The containers share no flat network. Each joins only the Docker networks it needs: the Node
apps share `telemetry` with the SigNoz collector, the Dagster services and run containers share
`pipeline` and `dagster-db`, each Postgres shares a network only with its app, and only the
collector joins SigNoz's own network. The table of who joins what and why is in
[`deploy/README.md`](../deploy/README.md) "Networks", and `deploy/tests/test_compose_networks.py`
pins it.

## Public hosts

All hosts are `*.iridi.cc` (a wildcard DNS record, so a new host needs no DNS change). Host ports
live in the 10350 to 10399 band.

| Host | Service | Port |
|---|---|---|
| `akasha.iridi.cc`, `heart.iridi.cc` | akasha-frontend (setting wiki, transcripts, chronicle) | 10365 |
| `api.akasha.iridi.cc` | `api-akasha` Caddy static file server over the astra-data linguist data | Nomad dynamic |
| `mouthpiece.iridi.cc` | mouthpiece-frontend (recap podcast) | 10366 |
| `codex.iridi.cc`, `2e.iridi.cc` | codex (PF2e reference, noindexed) | 10374 |
| `strider.iridi.cc` | strider (faction map; editor is local network only) | 10360 |
| `harrow.iridi.cc` | harrow (tarot reader) | 10369 |
| `builder.iridi.cc` | builder (D&D 5e character builder; private player and DM links) | 10375 |
| `orator.iridi.cc` | orator-backend (music bot API and web UI) | 10363 |
| `portal.iridi.cc` | portal server (MCP bridge to FoundryVTT) | 10372 |
| `otel.iridi.cc` | OTel collector OTLP/HTTP, for browser RUM and desktop clients | 10353 |
| `signoz.iridi.cc`, `dagster.iridi.cc` | SigNoz and Dagster UIs (local network only) | 10351, 10350 |

Not edge-routed: weal-bot (Discord only), portal-headless (10373, health only), the three
Postgres instances, node-exporter and smart-exporter.

## Deploy checkout

Production builds only from `/ruby/data/astra-deploy`, a plain clone of the code repo. `just
deploy` (`deploy/deploy.sh`) moves it to `origin/main` or a pushed `--sha`, builds images labeled
with the commit, pushes them to the local registry (`127.0.0.1:5000`), and rolls the matching Nomad
jobs in `/ruby/data/infra/jobs/astra/` using the scoped `astra-deployer` Nomad token
(`~/.config/astra/nomad-deployer.env`, or Nomad Workload Identity for bot-triggered deploys).
Nomad injects secrets directly from OpenBao via `vault {}` templates. A dirty checkout
or an unpushed commit is refused. Every periodic job also runs
from this checkout. Details: [`deploy/README.md`](../deploy/README.md) and
[ADR 0033](adr/0033-deploy-checkout-and-just-deploy.md).

## Data root

All runtime data lives under `/ruby/data/astra-state` (`config.kdl` `data.root`), one flat
directory per service. No container mounts a code checkout. Bind mounts use the same absolute path
inside and outside the container, so a path read from config means the same thing everywhere. The
full layout is the comment on the `data` block in
[`ontology/ontology-config/config.kdl`](../ontology/ontology-config/config.kdl).

App and Dagster containers run as uid 1000, so files they write are owned by the host user. The
Postgres containers keep their own uid 70, and their data dirs must stay mode 0700.

## astra-data

The pipeline's published datasets live in a separate repo, `git.iridi.cc/jbassin/astra-data` (push-mirrored to GitHub),
cloned at `/ruby/data/astra-state/astra-data` (`config.kdl` `data.content-root`): linguist
transcripts, data and timeline; the mouthpiece episode catalog; the akasha wiki content and
snapshot; heartwood's run ledger; the entity registry. The bots commit and push only there; nothing
commits to the code repo automatically. akasha-frontend and mouthpiece-frontend bake these datasets
at build time from the clone's committed HEAD, passed as a Docker build context. Tests and CI use
`fixtures/astra-data/` instead. See [ADR 0035](adr/0035-astra-data-repo.md).

## Periodic Nomad jobs

| Job | Schedule | Purpose |
|---|---|---|
| `craig-sync` | every 5 min | Copies new Craig zips from the Drive FUSE mount into `scribe/incoming` |
| `linguist-commit` | every 15 min | Commits and pushes new datasets in astra-data, then redeploys the frontends that bake them |
| `heartwood-request` | every 15 min | Runs the heartwood agent for pending Dagster request files and publishes its wiki edits |
| `astra-watchdog` | every 15 min | Checks the Drive mount, periodic job freshness, the NIC, backup and restore-test age, and entity.kdl drift; repairs the Drive mount itself |
| `astra-metrics` | every 2 min | Writes host/service health metrics to node-exporter's textfile dir |
| `astra-smoke` | every 10 min | Runs the live substrate smoke check (`just smoke`) |
| `astra-vellum-parity` | daily 04:00 | Checks Python/TS vellum parser parity |
| `astra-backup` | nightly 03:30 | Snapshots Postgres, the data root, and the SigNoz rules to the sda disk |
| `astra-restore-test` | weekly, Sunday 05:30 | Restores the newest snapshot into throwaway containers and verifies it |

Alerting has three paths: a SigNoz rule pages Discord on ERROR or FATAL logs, `deploy/nomad-periodic-run.sh`
calls `alert-notify.sh` on periodic job failure (reading the webhook rendered from OpenBao), and the
watchdog pages when something is silently absent. Recovery steps are in the [runbook](runbook.md).

## Code layout

```
apps/        apps/<domain>/<role>/: py (the uv member) or web, bot, controller,
             ingest (pnpm)
libs/py/     config, llm, observe, ontology, lexicon, sessions, vellum-lang, ops, pipeline-resources
libs/ts/     config, observe, ontology, gothic, site-kit, service-kit, content-build, backdrop,
             vellum-lang, codex-corpus, pg-migrate, weal-engine (the committed wasm build)
libs/rust/   weal-engine, the only Rust in the repo
ontology/    ontology-config (config.kdl and its schema), ontology-being (players, campaigns,
             hosts), ontology-entity (the setting's entity registry)
dagster/     the Dagster code location
deploy/      compose build defs, deploy.sh, host scripts, SigNoz, infra tests
fixtures/    committed test data, including fixtures/astra-data/
docs/        living docs; thoughts/ holds memory, the live plan and the archive
```
