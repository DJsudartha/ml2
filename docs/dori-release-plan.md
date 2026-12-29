# Dori #150 release and rollback plan

This runbook describes a staged release for PR #151. It does not authorize a
merge, deployment, or live setting change. Keep Pages held until the Dori-capable
backend is deployed and passes the checks below.

## Verified configuration and current gaps

Read-only GitHub metadata inspection found:

- Pages is served from GitHub Actions at
  `https://djsudartha.github.io/ml2/`; HTTPS is enforced.
- The active `.github/workflows/deploy-to-pages.yml` starts after successful CI
  on a push to `main`, and also allows manual dispatch from `main`. Its deploy
  job uses the `github-pages` environment.
- The live `github-pages` environment currently allows only `main`, has **no
  required reviewer**, and allows administrator bypass. It does not currently
  provide a reliable hold. Do not merge on the assumption that the environment
  will pause publication.
- The verified Pages Actions variable `VITE_API_BASE_URL` is the public origin
  `https://ml2-backend-sfy3.onrender.com`. It is build configuration, not a
  credential. Confirm it again before release.
- The last successful Pages deployment is ID `8767404714`, run
  [51132257665](https://github.com/DJsudartha/ml2/actions/runs/51132257665),
  from source SHA `86a5517ff6a8bdcf74d745fe4711bf2554b44630`. The old Pages
  artifact is no longer available. `upload-pages-artifact` defaults to one day
  of retention, and the artifacts endpoint returned no retained artifact.

The checked-in Render workflow is manual, main-only, and inert unless the
repository variable `RENDER_DOCKER_DEPLOY_ENABLED` is exactly `true`. A
read-only lookup returned 404 for that variable; treat it as unset or
unverified. The workflow submits the current main SHA through a secret deploy
hook. A green workflow means that the request was queued, not that Render is
serving that revision.

The Render dashboard could not be inspected in this session. The service's
linked repository and branch, runtime, live commit, root directory, health
path, and auto-deploy mode remain unverified. Do not infer them from the Docker
workflow or the previously documented service URL. No secret values or hook
URLs were accessed.

## Hold Pages before release

The environment reference in YAML alone is not a hold. Before a merge, the
owner must configure the existing `github-pages` environment in GitHub
repository Settings:

1. Add an eligible independent required reviewer. If only one maintainer can
   approve, either add another reviewer or make an explicit owner decision about
   self-review; do not leave the environment with nobody able to release.
2. Disable administrator bypass of protection rules and keep the deployment
   branch policy restricted to `main`.
3. Confirm the environment rule is saved. GitHub documents required reviewers
   and the administrator bypass setting in
   [deployment environment protections](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).
4. After the protection is configured, dispatch the Pages workflow on the
   current pre-Dori `main` and confirm the deploy job waits for approval while
   the currently served Pages deployment remains unchanged. Do not approve the
   test run; cancel it after confirming the pending gate. **Do not run this
   probe while the environment still has no reviewer**, because it would
   publish immediately.

The merge must remain blocked until the hold is proven. A workflow that is
cancelled after publishing is not a hold. The Pages workflow starts for every
CI completion, but only the `deploy` job enters the `pages` concurrency group;
its condition admits successful CI for a push to `main` and manual dispatch
from `main`. Pull-request CI and other ineligible completions skip that job and
cannot cancel or occupy the release queue.

The deploy job sets `cancel-in-progress: false` and `queue: max`. This matters
because the default concurrency queue holds only one pending job: a new job
would cancel and replace the existing pending job even with cancellation of
running jobs disabled. `queue: max` preserves eligible deployments in their
queue order, up to 100 pending jobs. If that limit is reached, GitHub cancels
new arrivals; the owner must stop generating release runs, review the pending
queue, and retain only intentional deployments. See GitHub's
[workflow concurrency documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).
The queue serializes publication; it does not replace the `github-pages`
approval gate. Review each queued run by its source SHA before approving it.

## Verify Render before choosing a backend path

The owner must inspect the Render service in the dashboard without copying
secret values into the issue, PR, or work log. Record only:

- linked repository and branch;
- runtime (Python or Docker), root directory, build/start commands, and health
  check path;
- auto-deploy mode (On Commit, After CI Checks Pass, or Off);
- current live deploy SHA and the supported rollback target.

Render's service settings and specific-commit behavior are documented in
[Deploys](https://render.com/docs/deploys). If auto-deploy is enabled for main,
the owner must account for that merge-triggered deployment while Pages remains
held. If using the checked-in manual workflow, verify the service is compatible
with the Docker runtime and that the non-secret enable variable and secret
hook are intentionally configured. Never print, paste, or commit the hook URL.
If these settings cannot be confirmed, stop before merge.

## Release steps

1. Obtain separate owner approval for the live Pages environment protection and
   the selected Render deployment path. The code changes in this PR do not
   configure either live service.
2. Confirm the Pages hold passes the pending-deployment probe above. Record the
   current Pages deployment ID/source SHA and the verified Render settings.
3. Merge only through the approved process. Record the resulting `main` SHA;
   require successful CI on that exact SHA, including the backend, frontend,
   selector-isolation, and Docker jobs. A merge SHA can differ from the PR
   head.
4. Keep the Pages deployment waiting for approval. Deploy the exact tested
   `main` SHA to Render using the owner-approved path. Wait for Render to show
   that exact SHA as **Live**; a queued hook or green GitHub request is not
   enough.
5. From a machine authorized to make live smoke requests, run:

   ```powershell
   $api = 'https://ml2-backend-sfy3.onrender.com'
   python .github/scripts/smoke_backend.py $api --catalog-hero Dori --expected-artifact-sha256 5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac --timeout 60
   ```

   This makes strict Dori-as-pick and Dori-as-ban requests, validates the
   recommendation response contract and exclusions, and checks the response's
   active artifact digest. Its 60-second timeout accommodates a cold Render
   start. Also verify production-origin CORS for
   `https://djsudartha.github.io`. Do not add a production pool override to
   force Dori into the returned top-k list; a deterministic test-only pool
   covers recommendation rows that actually contain Dori.
6. Only after backend readiness and the exact artifact digest pass, approve the
   held Pages deployment. Verify its source SHA, HTTPS API origin, Dori catalog
   selection and image, and successful pick/ban recommendation calls. Confirm
   the new frontend still supports reset and the complete draft flow.

The backend smoke checks acceptance of Dori in draft state; the test-only
recommendation fixture verifies that a response row containing Dori passes the
frontend contract and renders the Dori image. No production request is expected
to recommend Dori on demand.

## Frontend/backend compatibility

The recommendation API contract remains unchanged. The frontend validator
accepts a recommendation row with a non-empty hero name, integer rank, finite
score, string reasons, and no duplicate or already unavailable hero; it does
not reject names absent from a local catalog. A synthetic Dori response is
covered at the API client and recommendation-card seams, and backend HTTP
smokes exercise Dori pick and ban requests.

The pre-Dori frontend at the recorded Pages SHA can accept the JSON row and
display the Dori name, but its image resolver points to the legacy
`HeroIcon/Dori.png` location, which is not present. The Dori-enabled frontend
uses the isolated `SimulatorHeroIcon/Dori.png` placeholder and is covered by a
rendering test. During a backend-first window or a frontend rollback, a Dori
recommendation from the old frontend can therefore show a missing image even
though the API request and response shape remain compatible. Keep that window
short and record this visual limitation in the release verification. Do not
copy the placeholder into `HeroIcon/` or alter recognition paths as part of
this release.

## Reproducible frontend-only rollback

The last known-good frontend source is the deployed SHA
`86a5517ff6a8bdcf74d745fe4711bf2554b44630`. Do **not** rerun Pages run
51132257665 after `main` advances: its workflow-run path requires the CI-tested
SHA to still equal current `main`. Do not dispatch Pages on `main` without a
source input; that would build the Dori frontend. The old uploaded Pages
artifact has expired.

The revised Pages workflow supports a manual `frontend_source_sha` input. For
a rollback, dispatch the workflow from current `main` with the previous
known-good frontend source SHA:

```powershell
gh workflow run deploy-to-pages.yml --repo DJsudartha/ml2 --ref main `
  -f frontend_source_sha=86a5517ff6a8bdcf74d745fe4711bf2554b44630
```

The workflow requires a full lowercase SHA that is an ancestor of current
`main`, checks out and builds that frontend revision, and sends the resulting
static artifact through the same `github-pages` environment gate. It uses the
current verified `VITE_API_BASE_URL`. This restores only the frontend; it does
not revert backend source, serving artifact, or Render settings. The build
summary records the frontend source SHA. This is a reproducible rebuild from
the prior known-good source revision, not a claim that the expired original
artifact was recovered byte-for-byte.

After approving the rollback deployment, verify the Pages run built the
recorded source SHA and the page serves the pre-Dori catalog. Keep the backend
Dori-compatible so cached or already-open Dori drafts continue to receive API
responses. Do not roll back Render until Dori-era clients are retired and the
owner separately approves that step. Preserve both serving artifacts and their
hash pins; do not revert the whole PR or rewrite Git history as a frontend
rollback.

### Keep the rollback in place during an incident

The rollback deploys one historical frontend build; it does not change the
source on `main`. A later successful main push remains eligible to build the
current frontend and enters the Pages queue. To keep the rollback live until
the underlying issue is fixed:

1. Keep the `github-pages` required-review protection enabled and administrator
   bypass disabled. Do not remove the hold after the rollback succeeds.
2. Do not approve later Pages runs while the incident is open. Inspect each
   run's recorded source SHA; reject or cancel stale/faulty candidates rather
   than letting a queued build replace the rollback.
3. Keep the Dori-capable backend live. Cached Dori drafts may still call it.
4. After the fix is merged, wait for CI on the exact current `main` SHA, inspect
   the queued runs, reject obsolete candidates, and approve only the verified
   fixed frontend. Confirm the published Pages source SHA and full draft flow.

If the approval gate cannot be maintained, stop new main pushes and do not
dispatch Pages until the gate is restored. The concurrency queue protects
pending runs from replacement but is not a substitute for release approval.

## Stop conditions and owner actions

- No merge until the Pages required-review hold is configured and proven.
- No backend deployment until Render branch, runtime, auto-deploy mode and
  deploy revision are verified by the owner.
- No Pages release until Render reports the tested Dori-capable SHA live and
  the Dori pick/ban, artifact-hash and CORS checks pass.
- No rollback until the full frontend source SHA is checked and the rollback
  deployment is approved through `github-pages`.
- Keep the Pages approval gate active after rollback; approve no later frontend
  until the underlying issue is fixed and the exact repaired main build is
  verified. Review the up-to-100 pending-run limit if releases accumulate.
- If any check fails, keep Pages held, preserve the current known-good UI, and
  use the recorded service deployment history. Do not expose credentials or
  change live settings through this PR.
