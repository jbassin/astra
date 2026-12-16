---
name: deploy-apply-with-just
description: a change is live only after commit, push and `just deploy` from the deploy checkout (builds + pushes to local registry + rolls Nomad jobs); local edits never ship
metadata:
  type: feedback
---

Production builds only from the deploy checkout `/ruby/data/astra-deploy` at a pushed commit.
"I changed deploy or app code" is done only after: commit, push, `just deploy [service...]`
(which builds images, pushes to `127.0.0.1:5000`, and rolls the Nomad jobs in `/ruby/data/infra/jobs/astra/`
using the scoped `astra-deployer` token), then a check (a curl, `nomad job status -namespace=astra`,
or the image's `org.opencontainers.image.revision` label). Edge routing and Nomad job specs live in
`/ruby/data/infra` (`saffron-infra`, Consul + Traefik).

**Why:** deploys from the shared working tree shipped other agents' half-finished edits, and nobody
could say which commit was live ([ADR 0033](../../../docs/adr/0033-deploy-checkout-and-just-deploy.md)).

**How to apply:** never edit the deploy checkout; an unpushed commit or a dirty checkout is refused.
A changed Nomad job spec or Traefik tag goes in `/ruby/data/infra/jobs/astra/` and is applied with
`nomad job run`; a changed host script goes live once `/ruby/data/astra-deploy` is updated by `just deploy`.
Details and exit codes: [`deploy/README.md`](../../../deploy/README.md) and the header of `deploy/deploy.sh`.
