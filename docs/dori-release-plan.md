# Dori #150 deployment and rollback proposal

This is a plan for owner approval, not authorization to deploy or change settings.
PR #151 remains a draft. The 134-name frontend must not be published before the
backend accepts valid Dori pick and ban requests. The incumbent backend rejects
Dori as an unknown simulator hero, so successful frontend CI alone is insufficient.

## Verified repository configuration

- `.github/workflows/deploy-to-pages.yml` runs automatically after successful
  `CI` for a **push to `main`**, or by manual dispatch from `main`. The automatic
  build checks that the tested SHA is still current `main`, builds with repository
  variable `VITE_API_BASE_URL`, and deploys through the `github-pages` environment.
- `.github/workflows/deploy-backend-render.yml` is manual. Its job requires
  `RENDER_DOCKER_DEPLOY_ENABLED == 'true'` and `refs/heads/main`, verifies passing
  CI for current `main`, and submits the SHA to a secret Render deploy hook.
  A successful hook request establishes that deployment was queued, not readiness.
- Therefore the checked-in backend workflow **cannot deploy the PR branch's exact
  reviewed SHA before merging**. Dispatching it with the feature branch does not
  bypass the main-only gate.

These conclusions come from source inspection. The current Actions variable
values, environment reviewer rules, Render repository linkage, runtime, deployed
commit and auto-deploy setting have not been independently verified. No secret
value was accessed. The recorded service origin in
[`docker-cicd-runbook.md`](docker-cicd-runbook.md) is documentation, not fresh proof
of the production configuration.

[Render supports deploying a specific commit](https://render.com/docs/deploys),
including a commit reference in a [deploy hook](https://render.com/docs/deploy-hooks).
That platform capability does not prove that this service can access or deploy
the reviewed PR SHA. Before a pre-merge backend release, the owner would need to
verify the linked repository and accepted commit, obtain approval for that exact
revision and deployment action, then confirm the resulting live deploy's SHA.
Do not change the service's tracked branch or call its hook as an investigation.

## Proposed safe publication gate

If pre-merge exact-revision deployment is unavailable or unverified, use this
sequence after separate owner approval:

1. Record the last successful Pages and backend deployment IDs/SHAs, API origin,
   service settings and rollback targets. Verify whether Render auto-deploy is on.
2. **Before merging**, verify or configure an approved hold on Pages publication.
   The preferred hold is a required reviewer on the existing `github-pages`
   environment, with the release operator able to withhold approval and without
   a policy bypass that would publish early. Confirm repository-plan support and
   protection behavior; see [GitHub environment protections](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)
   and [reviewing deployments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments).
   If that protection is unavailable, obtain approval for an alternative hold,
   such as temporarily disabling the Pages workflow. Merely intending to cancel
   a run after merge is not a reliable gate. Do not merge until the hold is proven.
3. Merge through the approved process while Pages remains held. Record the actual
   resulting `main` SHA and require its CI, including Docker smoke, to pass.
   A squash or merge SHA can differ from the reviewed PR head; deploy and record
   the actual approved revision, rather than silently treating them as identical.
4. Deploy that tested `main` SHA to Render using the existing gated workflow if
   its runtime and configuration are approved, or an explicitly approved dashboard
   procedure. Confirm Render reports a successful deployment of that exact SHA.
5. On the intended public API origin, verify `/health`, all four draft routes,
   valid requests containing Dori as a pick and as a ban, and CORS for
   `https://djsudartha.github.io`. Recommendation provenance must report active
   artifact SHA-256 `5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac`.
   Check overrides do not exclude Dori. `/health` alone is insufficient.
6. Only after that evidence passes, approve the held Pages deployment (or restore
   the approved alternative hold and dispatch Pages from the tested current
   `main`). Verify the deployed UI uses the intended HTTPS API origin, renders
   Dori, completes pick/ban requests, and supports the existing full draft/reset.

No workflow file, Pages environment, Actions variable, Render setting or live
deployment is changed by this plan. Keep the hold active if backend validation
fails; the existing frontend remains compatible with the new backend catalog.

## Rollback order

- If backend validation fails while Pages is held, retain the existing frontend
  and restore the recorded backend deployment/settings if necessary. Do not
  release the held frontend.
- If the Dori frontend is already public, restore the last approved frontend
  **first**, using an approved Pages deployment or a normal revert PR. The current
  workflow only permits manual dispatch from `main`; dispatching an old SHA is
  not an available rollback shortcut. Verify the old frontend is served before
  considering backend rollback. Restore the prior API variable only if it changed.
- Browser tabs and cached clients may still contain Dori after frontend rollback.
  Keep a Dori-compatible backend available until those drafts are reset/retired
  or an explicit incident plan addresses them. Do not send remaining Dori clients
  to an incumbent-only backend. Then, if required, restore the recorded backend
  revision/settings and recheck health, draft contracts and CORS.
- Retain both committed artifacts and their pins. Rollback does not authorize
  artifact editing, historical eligibility changes, retraining or Git history
  rewriting.
