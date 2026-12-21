# ML² adaptive layout and hero recognition roadmap

## Reconciliation status

The original five-phase plan was not found in the repository or the opted-in
ML² Obsidian overview/work log. Two earlier supplied requests were reviewed:
one was a read-only recognition research task and one specified a two-phase
MLBBDex gallery plus external-model benchmark. Neither is the missing five-phase
plan. The prior two-phase implementation is present on the separate
`feat/hero-reference-gallery-benchmark` branch (latest inspected commit
`84c6194`), not in this branch. It added MLBBDex candidate synchronization and
measured inference performance, but independent-label accuracy comparison is
pending. Its candidate release has 133 default portraits, 116 unambiguous
splash candidates, and 27 retained broadcast references. Keep that work
isolated and do not repeat its sync or promote its gallery here. The 27
broadcast references lack per-file game/region provenance, so they are not
verified MPL ID references or a disjoint validation set.

The existing matcher remains the selectable rollback and benchmark baseline.
As of the 2026-12-08 checkpoint below, Hero Vision is selected as the
development-primary engine with the expanded MLBBDex gallery and
aspect-preserving preprocessing; this is not production selection or formal
qualification. The prior PH/MY run had no independent labels. The completed
development rescore uses user-directed exposure metadata and does not establish
reviewer independence. Keep gallery provenance, versioning, hashing, and
release safeguards. Preserve raw crops and preprocessing-specific previews.

The user confirms that three of five phases are complete. Their original names,
acceptance evidence, and exact relationship to the revised objectives remain
unknown. This roadmap preserves that status without assigning new names to the
original phases or treating Objectives A–E as an automatic replacement. The
original-phase mapping is provisional until the source plan is available.

## Findings to preserve

- Earlier saved-frame experiments are development evidence, not formal T2/T3
  evaluation. The original structural detector accepted 0/9 selected frames.
  ID scan-start returned `no_supported_panel_pair`; later ID frames returned
  `ambiguous_panel_pair` and `structural_search_budget_exceeded`. The MY replay
  also returned no supported panel pair. The current adaptive implementation
  adds a separate program-viewport path; results below do not erase those
  original failures.
- The detector relies on profile-local morphology and support gates for six
  separators and both row borders. On the replayed MY frames, some seams had
  zero or below-floor support. A more permissive dilation experiment produced
  21 competing grids; the closest red candidate was only 0.737 IoU from the
  measured geometry. Loosening the same gates is not a verified fix.
- The adaptive controller now accepts an arbitrary profile registry, samples
  cached geometry, recognizes repeated layout transitions, and rate-limits
  automatic discovery. A unique complete near-16:9 program viewport can
  transform an existing profile's slots; discovered geometry stays provisional.
  The tracker preserves prior draft evidence across geometry interruptions and
  blocks new identity observations unless the active layout has an explicitly
  verified identity slot mapping. Nonidentity mappings are rejected until the
  observation path applies remapping. No mapping is verified for the current ID
  profiles, so current crops are for geometry review only.
- The candidate's four anchor hashes are placeholder-like repeated byte
  patterns rather than a verified anchor set. They cannot support automatic
  variant selection until replaced and validated against both layouts.
- The original ID seed profile candidates (before the four-task manual
  calibration session) both trace to the 271.972s analysis frame; neither
  calibrates the standard layout. They have no separately measured structural
  grid, so the crop union is used as the grid prior. On the
  source frame, three of six seam supports fall below the retained 0.55 floor
  (blue includes 0.097; red includes 0.274 and 0.048); on 286.353s, red includes
  0.484 and 0.065. This explains detector abstention as missing geometry
  evidence, not a hero-recognition failure. The four thin-band hashes are not
  searchable templates for translation or scale.
- The viewport path was first developed on M001, then frozen before checking
  M002 and R02. On the saved analysis samples, it accepted 4/14 for M001,
  4/14 for M002, and 3/13 for R02 after the required stable observations.
  M002 and R02 used the unchanged M001 provisional profile; all 11 sampled
  known-profile analysis checks matched. Cold discovery remained 0/15 on M002
  and 0/17 on R02, standard-layout frames abstained, and R02's two transition
  samples abstained. These are sparse development geometry checks, not cohort
  readiness or identity results. M002 cold discovery proposed truncated Hough
  border segments even though the frozen M001 viewport had full border support.
- Existing authorized diagnostics visually show both layout states in the same
  ID game: the standard layout at 60.010s and the analytical information block
  at 271.972s and 273.006s. These sparse samples establish that both states
  occur, but not the exact transition time or validated geometry. See the
  [standard sample](../private/t2_t3_reset_epoch_20261204/adaptive-panel-validation-v2/mpl_id_playoffs_scan_start-overview.png),
  [analysis-block sample](../private/t2_t3_reset_epoch_20261204/adaptive-panel-validation-v2/mpl_id_playoffs_first_visible-overview.png),
  and [later sample](../private/t2_t3_reset_epoch_20261204/adaptive-panel-validation-v2/mpl_id_playoffs_completion_validation-overview.png).
- The user-flagged 60.010s scan-start sample has empty pick slots; the ban row
  and player-camera panels are not pick-identity queries. Keep it for layout
  geometry only and exclude it from recognition evaluation. Recognition samples
  must show actual pick-portrait content and receive separate label review.
- A local Tk calibration tool now draws complete blue/red panels, independent
  structural-grid bands, and ten screen-slot crops; it supports per-slot edits,
  live previews, and saves a new versioned profile without overwriting its
  input. It stores layout variants in the capture profile registry. New
  variants clear inherited slot-mapping verification; they remain provisional
  and require structural revalidation.
- The capture adapter now forwards saved variants and adaptive settings to the
  tracker while retaining legacy fixed-profile behavior. Synthetic integration
  tests exercise a calibrated variant through the adapter and tracker. A
  verified identity mapping is required before the tracker accepts new identity
  observations; nonidentity mappings remain unsupported.
- On the saved 273.507s M001 frame, the adaptive tracker
  accepted provisional analysis-block geometry after three stable
  observations. The contact sheet shows a mix of portrait artwork and
  emblem/empty content in the ten slots. It is layout/crop evidence only: the
  slot mapping is unverified, and no identity matcher ran. Ten raw source crops
  are retained at 78–80×124 pixels, versus the former 40×64 analysis crops
  (about 3.78–3.88× the pixels per crop); that improves input resolution but does not
  establish recognition accuracy. `private/adaptive-layout-recognition-development/mpl-id-provisional-layout-and-raw-crops.png`
  is 1,351,942 bytes; its JSON manifest records frame/crop hashes, geometry,
  timestamps, and status.
- The source-resolution identity-crop API now maps analysis geometry back to
  original-frame pixels and retains crop bounds, timestamps, raw pixels, and
  layout state. Debug mode can save the lossless source crop and the selected
  visual matcher's prepared image separately. `aspect_preserving_v1` is
  opt-in and limited to the supported visual-reference/team-unique path; the
  current matcher remains a diagnostic baseline, with no permanent engine
  selected. On five synthetic queries across seven short runs, mean similarity
  was 0.8113 for legacy reduced crops, 0.9906 for source-resolution baseline
  preprocessing, and 0.9850 for source-resolution aspect-preserving
  preprocessing. Mean wall time per team was 157.99, 156.41, and 158.74 ms;
  process CPU time was 1,341.52, 1,080.36, and 1,200.89 ms. These deterministic
  synthetic lighting variants are not independent labels and the timings
  include tracing overhead; the score changes do not establish accuracy.
- Before the latest structural-fallback change, ten repeated passes over the
  same 15 saved M001 frames measured adaptive layout validation at 4.14 ms mean
  wall time per observation (0.62 ms median, 14.96 ms p90), versus 0.23 ms mean
  for the fixed-layout no-op path. Process peak working set was 74.5 MiB
  adaptive versus 67.0 MiB fixed in separate short runs. These measurements
  exclude VOD decoding and do not measure full-game or long-run resource use.
- The full regression suite excluding `tests/test_draft_api.py` passed 159 tests;
  the 88 focused adaptive-layout, calibration, crop, and tracker tests passed.
  Ruff and `git diff --check` passed. The excluded API module's
  `TestClient` health test blocks while Windows asyncio's fallback
  `socket.socketpair()` waits in local `accept()`; a standalone socket-pair
  probe reproduced the sandbox issue. On that earlier implementation snapshot,
  Standards and Spec reviews found no actionable findings. For the current
  incremental changes, the initial independent Spec review attempt hit a usage
  limit. Follow-up Standards and Spec reviews of the fixes and final document
  found no actionable findings; the implementation remains partial as recorded
  below.
- On the separate gallery/benchmark worktree at `84c6194`, the approved seams
  passed: 14 fake-MLBBDex-server/temporary-gallery tests, 16 synthetic
  benchmark-metric tests, and 8 benchmark-runner tests. The gallery tests needed
  local-loopback access; no real upstream sync ran, and the separate worktree
  remained clean. These checks validate plumbing and metric behavior, not
  recognition accuracy.
- The inspected broadcast gallery had 27 crops across 19 heroes. Existing
  broadcast references lack source game/region provenance, so they cannot be
  assumed eligible as ID references or as a disjoint validation set.
- The separate gallery task documents a 276-asset candidate release
  (133 default portraits, 116 splash candidates, and 27 broadcast crops),
  with 17 splash relationships left unresolved and the upstream-only `hirara`
  identity unmapped. It is candidate-only and outside the current base branch.
  The separate PH/MY recognition benchmark documents zero independently
  verified labels; its accuracy metrics are unavailable, not zero.
- On 2026-12-07, a crop-only continuous stream of the existing development game
  MPLIDS18PL_R01-M001 G1 covered VOD seconds 60–300 at one sampled frame per
  second. The visual sheet shows the standard row at 60/120/180s and the
  analytical blocks at 240/271/277/286s, so both observed states occur in this
  game; the precise visual transition is between 180 and 240s. The controller
  matched 0/240 frames and reported zero transitions, with 48 bounded
  discovery attempts at a 5s cooldown. On saved standard frame 60.010s, fixed
  geometry fails because blue seam/border support bottoms at 0.014/0.374 and
  red seam support at 0.203, below the retained 0.55/0.5 floors. On saved
  analysis frame 273.006s, the blue seam bottoms at 0.432 and the left-header
  anchor scores 0.672 against 0.75; the red grid and other anchor pass. Both
  frames' structural discovery returns `no_supported_panel_pair`, with zero
  blue and red candidates. These are geometry/prior and structural-support
  failures, not recognition results. The profile remains provisional and no
  identity matcher or slot mapping was accepted. See the [crop-only stream
  sheet](../private/adaptive-layout-recognition-development/mpl-id-m001-start-to-analysis-20261207-v1/mpl-id-m001-provisional-layout-stream.jpg),
  [saved-frame gate analysis](../private/adaptive-layout-recognition-development/mpl-id-m001-start-to-analysis-20261207-v1/failure-root-cause.json),
  and the [projected crop sheet](../private/adaptive-layout-recognition-development/mpl-id-m001-provisional-crop-review-20261207-v1/candidate-crops-contact-sheet.jpg).
- The 240s stream measured 8.723ms mean, 3.223ms median, and 30.658ms p90
  per controller observation. Total wall time was 22.4s and process CPU time
  11.219s, including metadata/network and decode work; memory and whole-game
  throughput were not measured. The contact sheet is 256,270 bytes. Only panel
  crops and hashed metadata were retained; no full VOD or full broadcast frame
  was stored.
- Failed program-viewport discovery now runs one independent panel-structure
  search within the same cooldown, and records both attempt results. A separate
  ten-pass replay over the same 15 saved M001 frames with a viewport-enabled
  candidate measured 5.510ms mean, 1.005ms median, and 20.586ms p90 per
  observation versus 0.242ms mean for the fixed path. Peak working set was
  76.3MiB adaptive versus 66.6MiB fixed in separate short processes. Geometry
  was accepted on 4/15 first-pass observations, but all accepted observations
  remained unmapped (`slot_mapping_validated=false`). This candidate adds the
  viewport option to the saved profile for the measurement; the existing M001
  capture profile has no viewport option, so its earlier 240s timing is
  unchanged by this fallback. These repeated saved-frame measurements exclude
  decoding and are not full-game throughput or stable production resource
  estimates.
- Adaptive capture now validates only an explicitly verified identity
  `slot_mapping`, because downstream crops and observations still use screen
  slot keys. Nonidentity and malformed mappings are rejected until remapping is
  applied throughout the observation path.
- On 2026-12-07, the user saved four manually calibrated variants in one
  session: ID standard, ID analysis-block, representative PH, and representative
  MY. The latest cumulative export is
  `private/adaptive-layout-recognition-development/prepared-mpl-s18-calibration-v1/profiles/capture-profiles-20261207T094015731020Z.json`
  (SHA256 `2f64c4a75d785b7d29ff9c0d2d9d10a29d52f0a35392dad18500eb044c07dc1d`).
  Its four source hashes match the manifest. `capture_layout()` resolved ten
  crops per variant with zero pixel-boundary round-trip error; all variants
  remain provisional with `slot_mapping_verified=false` and chronology
  unavailable. The source-frame review found ID standard geometry aligned to
  ten empty/emblem cells; ID analysis grids cover only 20.94% of blue and
  29.69% of red edited slot area, and the blue panel includes the analysis
  sidebar; PH grid bands are offset from the portrait-row boundaries; MY
  panel/grid/slots align on its source frame. The ID analysis frame has six
  portrait-art crops and four emblems; PH and MY each have nine portrait-art
  crops and a player photo in `red_pick5`. These are visual content checks, not
  identity labels or accuracy results. The [crop-only contact sheet](../private/adaptive-layout-recognition-development/calibration-validation-4profiles-20261207-v1/calibration-profiles-crop-review.png)
  is 286,150 bytes; the [validation report](../private/adaptive-layout-recognition-development/calibration-validation-4profiles-20261207-v1/validation-report.json)
  records crop bounds and the source hashes. No VOD decode, inference, or
  cross-frame reuse validation was performed.
- A derived, non-overwriting profile export prepopulates the ID-analysis and PH
  structural-grid rectangles from the bounding unions of the five user-saved
  crop rectangles per side. The original cumulative export and every portrait
  coordinate remain unchanged; all four `capture_layout()` crop outputs were
  byte-identical before and after. This is a geometry prior, not proof of panel
  borders, grid separators, side orientation, or slot mapping. The candidate
  export and 287,149-byte crop-only sheet are in
  `private/adaptive-layout-recognition-development/calibration-validation-4profiles-20261207-v1/`.
  The only remaining manual bounds review is the ID-analysis blue panel, which
  currently includes the analytical sidebar. PH grid bounds are prefilled and
  need saved-frame structural validation, not portrait-coordinate edits. The
  ID-standard source frame has no portraits, and PH/MY `red_pick5` are player
  photos in their current snapshots; these are frame/content issues, not crop
  geometry corrections.
- The controller regression now treats absent separator support as an
  inconclusive observation when a profile is already confirmed: that frame is
  rejected for new crops, while the profile, epoch, and prior evidence remain;
  the first clean same-layout frame is reusable. Registered-profile switches
  still use the existing stable-frame gate. This behavior is covered by the
  focused tests but was not observed on the real segment because no layout was
  confirmed there. The lightweight slot-content seam rejects malformed or
  exactly uniform crops and leaves all nonuniform content unknown; it does not
  classify hero art, previews, emblems, player photos, or analysis cards.
- The existing blind-label pack in the separate gallery worktree contains 200
  hash-bound PH/MY development crops across seven games; all review rows remain
  pending and no labels were entered. Its new `--labels-only` CLI path exports
  blank or supplied human-review labels without loading a gallery or model.
  The 27 original broadcast references still lack game/region provenance, so
  game-disjoint accuracy comparison remains unavailable. No models ran and no
  engine was selected.
- The combined changed-area regression run passed 109 tests; scoped Ruff and
  `git diff --check` passed. Standards review had no actionable findings. The
  independent follow-up Spec review found no actionable findings after the
  slot-mapping and viewport-recovery fixes. The implementation remains partial
  against the user spec, especially verified standard/analysis profiles,
  transition geometry, and semantic slot content.
- The follow-on four-profile UI/capture/crop/slot-content regression suite
  passed 79 tests; the separate prediction-free benchmark label-mode suite
  passed 27 tests and five subtests. Scoped Ruff and diff checks passed, and
  follow-up Standards and Spec reviews found no actionable findings for the
  calibration UI and label-only mode. The runtime export review is not a
  generalization test: only four source screenshots were checked.
- The ten-game workbook has no complete chronological order or manual labels.
  Nine-hero snapshot optimization remains unimplemented and deferred.

## Four-profile saved-frame diagnostics — 2026-12-07

The latest cumulative user profile export is
`private/adaptive-layout-recognition-development/prepared-mpl-s18-calibration-v1/profiles/capture-profiles-20261207T094015731020Z.json`
(SHA-256 `2f64c4a7…`). It contains the four manually calibrated variants. The
derived structural-grid-prefill candidate is kept separately; all portrait
coordinates were asserted unchanged and `capture_layout()` produced
byte-identical crops before and after the prefill. The remaining calibration
review item is the ID-analysis blue panel boundary, which includes the
analytical sidebar. The PH grid has a candidate prefill from its unchanged
portrait rectangles and still needs structural validation.

The prefilled grids track their five-slot crop unions closely: ID standard
blue `(8,545,491,148)` and red `(780,545,492,148)`; ID analysis blue
`(212,458,414,125)` and red `(859,457,412,127)`; PH blue `(0,566,503,115)`
and red `(775,565,502,114)`; MY blue `(23,538,480,128)` and red
`(776,538,480,128)`. The ID-analysis blue panel `(8,451,630,242)` includes
204 px of analysis sidebar before the slot grid at x=212; its red panel is
`(780,447,500,247)`. This is the one panel-bound decision for review. The PH
blue grid starts at x=0 and its panel bounds have asymmetric vertical offsets;
the crop-derived grid itself matches its slot union to within one pixel.

The authorized saved-frame sample covers two ID Playoffs games, one PH game,
and two MY games: 15 frames and 150 source-resolution crops from 1280×720
frames. All 150 crop rectangles visually aligned on those selected frames.
This is crop-geometry validation only; it does not certify panel/grid
geometry, visual anchors, team-side mapping, chronological mapping, or
cross-frame switching. The two ID 60.010s frames and PH 30.013s frame contain
only empty/placeholders; ID mid/late samples contain six portrait candidates
and four placeholders; PH 344.344s contains eight portraits, a statistics
card at blue_pick5, and an empty red_pick5; by 357.674s blue_pick5 is portrait
art and red_pick5 is a player photo. Both MY games also have later saved frames
with a player photo in red_pick5; earlier saved frames include statistics
cards at MY 0005 blue_pick4/blue_pick5 and MY 0006 blue_pick5. These are
visually audited content states, not hero identity labels or pick-order
evidence.

On the same 15 saved frames, fixed-profile geometry validation accepted 5/15
and automatic panel localization accepted 0/15. Common fixed-profile failures
were separator or border support below existing 0.55/0.50 floors. PH 30.013s
exhausted its structural search budget; PH 344.344s had two near-equal panel
pairs (0.974 and 0.966); PH 357.674s passed fixed validation but localization
still found no unique pair. All four candidate layouts have only
`supplementary_only` panel-edge hashes, which fixed validation skips. Keep
support floors unchanged; these remain geometry-only development results.

Synthetic tests cover repeated registered-profile switching, translation and
independent-axis scaling, viewport movement, and preserving verified draft
facts across transitions. The selected saved frames do not show a continuous
layout transition, so real same-game switching/scale changes remain
unmeasured. The read-only replay found no reason to adjust any portrait crop
rectangle; structural anchors and separators still need work before further
VOD decoding.

The recognition diagnostics compared five configurations on the identical
150 crops: current matcher/current gallery, current matcher/expanded gallery,
Hero Vision with both galleries, and SHAYYZ. Mean/P95 milliseconds per crop:
2.257/3.283, 4.983/7.720, 95.140/138.359, 97.243/140.274, and
6.373/15.821 respectively. There were zero independently verified labels,
so all accuracy and coverage metrics remain unavailable. Gallery provenance
does not establish game-disjoint exposure; 44 same-slot crop pairs have
perceptual-hash distance ≤8, so the observations are not independent. No
engine was selected. This holds source-resolution input constant and does not
measure the legacy 40×64-to-64×64 resize effect; that preprocessing ablation
remains open. On the separate visual-content audit, provisional
acceptance flags included 6/65 placeholders for the current matcher, 12/65
for the expanded matcher, 0/65 for each Hero Vision lane, and 27/65 for
SHAYYZ; SHAYYZ also flagged all seven player portraits. These descriptive
counts are not false-positive-rate estimates.

Prediction-free label sheets with blank identity and content fields are
separate from the machine-prediction sheets. Both remain private development
artifacts. The exact run report, diagnostic images, and blank review CSV are
recorded in the separate gallery worktree's `docs/hero-recognition-benchmark.md`.
No VOD was decoded, the cohort was not expanded, and T2/T3/training remain off.

## Revised objectives against the original plan

| Revised objective | Roadmap treatment | Dependencies |
|---|---|---|
| A. Hybrid adaptive layouts | In progress. Registry wiring, cached geometry, transition epochs, cooldown discovery, viewport transform, and manual calibration UI are implemented. Four variants are user-confirmed but still provisional; ID-analysis and PH grid priors are prefilled from their unchanged manual crop rectangles. The ID-analysis full panel and slot grid are now explicitly separate, and the blue grid was confirmed on one authorized saved frame. | Validate panel/grid structure, anchors, mappings, and registered-profile switching across additional authorized saved frames. |
| B. Recognition baseline and verified gallery | Hero Vision with the expanded MLBBDex candidate gallery and aspect-preserving preprocessing is the development primary. The existing matcher remains selectable as rollback. Manual crop rectangles that validate on a frame may feed development diagnostics independently of unresolved grids. The development rescore does not establish reviewer independence or formal eligibility. | Obtain independently governed labels and game-disjoint references; resolve broadcast-reference provenance; review end-to-end failures before any broader promotion. |
| C. Slot content and draft state | Partial integration. Layout and draft state are separate; verified lock evidence is preserved through mapped transitions. Current ID mappings are unverified, and mixed slot content needs a separate validator. | Verified per-layout slot mapping and content checks for hero art, emblems, statistics cards, player portraits, previews, and transitions. |
| D. Nine-hero snapshot | Retain, defer. | A–C validated; evidence that nine heroes are simultaneously visible before R5; valid batch mapping and a fallback. |
| E. Generalization and efficiency | Retain as staged development validation, with MPL ID Playoffs primary and PH/MY secondary. | Disjoint ID development games; processing and memory measurements; unresolved failures documented. |

## Current execution status

1. **Roadmap reconciliation:** completed provisionally against the repository,
   Obsidian project memory, both earlier supplied requests, and the separate
   gallery branch. Recover the original five-phase document when available;
   until then do not attribute specific work to original phase numbers.
2. **Layout and recognition improvements:** in progress. The adaptive controller,
   provisional viewport recovery, local calibration UI, capture registry
   adapter, source-resolution crop API, and optional matcher preprocessing are
   implemented. The pre-calibration ID profile failed all 240 frames in a
   continuous development segment, and automatic discovery found zero
   supported blue/red panel grids. The user has saved four manual candidates;
   `capture_layout()` consumes each and yields ten source-frame crops. A new
   derived candidate prepopulates the ID-analysis and PH structural grids
   without altering portrait coordinates. Development recognition diagnostics
   may proceed directly from validated manual crop rectangles while structural
   grid and switching checks continue independently.
   ID standard is geometrically aligned on an empty/emblem frame, while the MY
   geometry aligns on its one frame. Cross-frame layout switching, cold-
   discovery generalization, per-layout OCR regions, and verified ID slot
   mappings remain unresolved. Nonidentity slot maps are rejected until the
   observation path applies them. Slot-content status is conservative and not
   yet integrated into identity acceptance.
3. **Integration:** partial. Tracker layout state is separate from draft
   evidence; only profiles with an explicitly verified identity mapping may
   permit new identity observations after a layout change. Synthetic tests cover saved
   registry switching and lock evidence across empty or reframed transitions.
   An ID end-to-end transition with verified mapping remains unvalidated.
4. **Draft reconstruction optimization:** deferred until A–C provide reliable
   evidence.
5. **Development validation and roadmap resumption:** in progress on saved
   frames. Reuse manual crops where portrait geometry fits; validate panel/grid
   structure, mapping, and same-game switching separately. The approved
   ID-analysis full panel remains `[8,451,630,242]`; its blue structural slot
   grid is `[212,458,414,125]`, confirmed as the union of the five unchanged
   manual portrait crops on an authorized ID M002 frame. Cross-frame structure
   and automatic switching remain unverified.
   Keep ID primary and PH/MY secondary; report crop, content, recognition, and
   layout results separately. Do not expand the 30-game cohort or label
   development results as formal evaluation.

Formal T2 qualification, T3 evaluation, professional strategic review, model
training/activation, protected evaluation access, and large-scale expansion
remain paused. No readiness claim follows from the existing pilot or synthetic
tests.

## Manual calibration fallback

Automatic matching and structural discovery failed on the current ID standard
and analytical-block samples. Run these commands from the feature worktree
root. Each opens the local calibration window for one saved variant:

The user-confirmed four-task session is available at
`private/adaptive-layout-recognition-development/prepared-mpl-s18-calibration-v1/session.json`
and can be opened with its [Windows launcher](../private/adaptive-layout-recognition-development/prepared-mpl-s18-calibration-v1/Launch%20Calibration.cmd).
The latest export is cumulative and versioned. To correct a saved task, select
its existing task in the session and edit the panel/grid before confirming; the
tool writes a new export. The ID-analysis blue full-panel rectangle includes
the analytical sidebar and remains distinct from its confirmed slot grid. The
PH structural-grid rectangle has a derived prefill from unchanged manual crops;
validate it on saved frames before further editing. Do not treat one-frame
confirmation or grid prefill as cross-frame validation or verified identity
mapping. See the [ID-analysis grid confirmation](../private/adaptive-layout-recognition-development/calibration-validation-4profiles-20261207-v1/id-analysis-grid-confirmation-20261208-v1.json), [saved-frame crop overlay](../private/worktrees/hero-reference-gallery-benchmark/private/manual-profile-inference-20261207-v1/layout_crop_overlays/MPLIDS18PL_R01-M002_t267.517_manual_blind.png), and [four-profile grid review](../private/adaptive-layout-recognition-development/calibration-validation-4profiles-20261207-v1/calibration-profiles-grid-prefill-review.png).

```powershell
# Set ML2_FRAME_PATH, ML2_ANALYSIS_FRAME_PATH, and ML2_PROFILE_PATH to authorized local files.
python -m backend.scripts.calibrate_draft_panels --image $env:ML2_FRAME_PATH --profiles $env:ML2_PROFILE_PATH --profile-key mpl_id_playoffs_dev_v2 --layout-name standard_candidate --output 'private\adaptive-layout-recognition-development\calibrated-profiles-standard-v1.json'

python -m backend.scripts.calibrate_draft_panels --image $env:ML2_ANALYSIS_FRAME_PATH --profiles 'private\adaptive-layout-recognition-development\calibrated-profiles-standard-v1.json' --profile-key mpl_id_playoffs_dev_v2 --layout-name analysis_candidate --output 'private\adaptive-layout-recognition-development\calibrated-profiles-standard-analysis-v1.json'
```

In each window, draw the complete blue and red panels, then each team's
structural grid band. The grid band needs all six vertical boundaries and both
horizontal borders. Set each side's arrangement and screen direction, adjust
individual slot rectangles as needed, and inspect all ten crop previews before
saving. The first output becomes the input for the second calibration. Both
outputs are provisional; reuse them only after geometry revalidation and
independent slot-mapping verification. The tool refuses to overwrite an
existing output.

## Saved-frame recognition follow-up — 2026-12-07

### Layout switching and cross-game reuse checkpoint

The hash-bound 15-frame development replay uses two ID games, two MY games,
and one PH game. All 15 full-frame source hashes were rechecked. With the
unchanged manual profiles and existing validation floors, known-profile
geometry matched ID 0/6, PH 1/3, and MY 4/6 frames. ID analysis lacks one red
separator (support 0.28–0.39 versus the retained 0.55 floor); the same separator
remains weak within five analysis pixels on either side, so no coordinate or
threshold adjustment was made. The ID standard samples also lack several
separators. The earliest MY samples lose bottom-border support. Missing
structural support does not invalidate the separately reviewed portrait crops.

Each sparse game sequence contains three saved samples. The full ID and PH
registries accepted no observations after the normal two-frame stability gate.
MY 0006 accepted its final sample; MY 0005 accepted none because its middle
frame matched both the legacy and manual profiles. A diagnostic registry using
only the manually calibrated candidate accepted the final sample in each MY
game, demonstrating limited reuse across those two saved games without
recalibration. This does not justify removing the older registry entry silently.
No real ID standard-to-analysis switch was accepted. A separate synthetic
border sequence at the unchanged calibrated coordinates exercised repeated
standard/analysis/standard/analysis switching with four accepted endpoints and
three switches; this verifies controller behavior, not broadcast performance.

Sustained inconclusive active-layout observations now request bounded discovery
after `inconclusive_grace_sec` (default five seconds), followed by the existing
discovery cooldown. The active calibration and verified draft evidence survive
failed attempts. A new profile must still pass the existing multiple-observation
geometry gate, and all discovered profiles remain provisional. Short missing
evidence does not trigger immediate expensive recovery.

The replay report and five prediction-free geometry contact sheets are under
`private/adaptive-layout-recognition-development/layout-switch-reuse-20261207-v1/`.
Each sheet shows the original frame, unchanged crop/grid boundaries, and all ten
source crops at three timestamps, and is below 1.56 MB. One-pass controller
timings include cold discovery when attempted; they are recorded per
observation and are not estimates of full-game CPU or memory overhead.

The separate benchmark worktree now has a searchable manual labeler using the
canonical hero list, content categories, exposure tracking, progress, and
atomic save/resume. The user-confirmed resume copy retains labels through crop
11 and leaves the remaining crops blank; the original preview CSV is preserved.
All 11 saved labels are `previously_exposed`, so the five configurations have
zero independent labels and identity accuracy, accepted precision, coverage,
and non-hero false-accept rates remain unavailable. Continue in the same
output file at crop 12. Predictions stay out of the labeling interface.

Four preprocessing conditions were compared on the same 150 hash-bound crops
with the same five configurations and acceptance criteria: source crops, exact
640-wide frame-resize replay, aspect-preserving square padding, and a separate
half-resolution-to-square crop simulation. Exact replay verified all 15 saved
frame hashes and all 150 crop pixel equalities before extraction. Machine
acceptance counts (not accuracy or coverage) were:

| Configuration | Source | Exact 640-frame replay | Aspect pad | Half-to-square simulation |
|---|---:|---:|---:|---:|
| Current matcher / current gallery | 10 | 20 | 96 | 20 |
| Current matcher / expanded gallery | 21 | 27 | 110 | 34 |
| Hero Vision / current gallery | 72 | 56 | 73 | 44 |
| Hero Vision / expanded gallery | 72 | 56 | 73 | 44 |
| SHAYYZ | 91 | 20 | 71 | 18 |

These large acceptance changes do not establish better identity recognition;
the preprocessing effect must be judged against independent labels. The saved
comparison sheets show source, legacy, and aspect-padded versions of all ten
crops, with development-only proposals and rejection reasons in separate
visual artifacts. Prediction-free review sheets remain separate.

Hero Vision forward inference measured 31.003 ms/crop sequentially,
29.528 ms/crop at batch size 5, and 29.710 ms/crop at batch size 10. Exact
tensor-cache replay had zero cold hits and 150 warm hits at 1.254 ms/crop;
same-profile exact change detection found zero identical repeats. Approximate
thumbnail reuse found 15 candidates but changed two output signatures, so it
remains disabled. These are forward/lookup timings, not whole-game or VOD
processing costs. No recognition engine, gallery release, or threshold was
selected or changed; T2/T3 remain disabled and the 30-game cohort is unchanged.

Benchmark details and compact evidence are in the companion
`hero-reference-gallery-benchmark` worktree under
`private/manual-profile-ablation-20261207-v1/comparison/`; labeling and resume
instructions are in `docs/hero-recognition-labeling.md`. The ID crop sheet is
`ID_source_legacy_aspect_267.517.png` (604,726 bytes); PH and MY examples are
also below 1 MB. Per-region identity and content accuracy remain unavailable
until prediction-unexposed independent labels are recorded.

## Recognition engine interface and content handling — 2026-12-07

`PortraitRecognitionEngine.score_team()` receives read-only original BGR
portraits grouped by slot and temporal sample, plus the roster-bound reference
images. Each adapter owns its query/reference preprocessing and temporal score
aggregation. It returns a finite [0,1] score for exactly the supplied slots and
candidate heroes, with optional native content/OOD vetoes. Shared matching
retains the exhaustive one-to-one assignment, existing similarity/margin gates,
and unknown results. `VisualReferenceEngine` wraps the current descriptor and
median aggregation and remains the default. There is no engine-selection CLI,
model download, or alternate model activation. A future adapter's score
calibration and native rejection require validation before activation; fitting
the numeric range alone does not establish equivalence to current thresholds.

Capture may inject an engine into the existing identity observation function;
that path requires visual-reference mode, team-unique assignment, source-frame
snapshots, and the existing slot-mapping validation. Downstream identity and
temporal evidence keep their existing shape, with added engine identity and
excluded-sample reasons. An excluded replacement frame cannot extend a slot's
first/last accepted evidence timestamp.

The content filter removes invalid or spatially uniform crops. It also accepts
explicitly supplied, manually verified nonhero reference crops for exact
original-shape/dtype/pixel equality. Supported reference categories are
placeholders, player photos, statistics cards, analytical overlays, hero
previews, and transitions. It performs no approximate template rejection,
learns no references, and cannot turn content into an accepted hero or reset
draft state. Filtering applies per temporal observation, preserving earlier
usable portrait evidence when a later frame is an exact verified replacement.
No actual nonhero templates have been activated while manual labels are
pending; predictions, calibration crops, and unverified QA tags are not trusted
reference sources.

On the existing 150-crop ID/PH/MY development pack, all 150 remain `unknown`
under this content check, including the visually audited photos, cards and
placeholders. Broad semantic rejection remains unresolved. The replay read no
labels or predictions, verified every crop hash, and loaded zero templates.
Content assessment totaled 65.812 ms across 150 predecoded crops (including
the first call); this does not measure engine or VOD processing overhead.
See `private/adaptive-layout-recognition-development/recognition-boundary-content-20261207-v1/saved-crop-content-report.json`
and its 277,095-byte `saved-content-unknown-examples.png`. Public synthetic
engine/content tests plus capture, matcher, and source-preprocessing regressions
passed 72 tests; scoped Ruff passed. These checks establish the interface and
conservative exclusion behavior, not real recognition accuracy or chronology.

## Hero Vision integration and chronological reconstruction — 2026-12-08

### Development selection and recognition diagnostics

Hero Vision with the expanded MLBBDex gallery and original-resolution,
aspect-preserving padding is the development-primary recognizer. The current
visual matcher remains available as a selectable rollback. This selection is
limited to development integration; the saved comparison is not formal
qualification and its `confirmed_unexposed` values came from the user-directed
derived review copy. Reviewer independence is explicitly false. The original
review CSV and exposure manifest remain unchanged. The Hirara correction is a
saved-prediction rescore; no predictions, thresholds, or inference outputs were
tuned or rewritten.

On the 150-crop pack, the selected configuration has 75/77 top-1 identity
agreement (74/74 clear portraits), 73/73 accepted precision, zero incorrect
acceptances, 73/73 nonhero rejections, and 73/150 overall coverage. Per region,
top-1 identity agreement is ID 24/24, PH 17/17, and MY 34/36; acceptance
precision and nonhero rejection are 100% in each region. Coverage across all
selected crops is ID 24/60, PH 17/30, and MY 32/60. These are development label
agreement results only. The two Malaysian top-1 misses are crop 74 (Hilda's
crop retrieved Roger at 0.80554, with Hilda second at 0.80142) and crop 75
(Esmeralda retrieved Clint at 0.84690). Both were rejected by the unchanged
native OOD gates, so neither became an incorrect accepted identity; the same
slots are recognized later at 25161.167s. User-confirmed Hirara crops 77/87
now resolve to a recognition-only canonical identity, but both still abstain
under OOD thresholds. No gameplay ID or application roster mapping was
invented. Future MLBBDex sync reports heroes without canonical recognition
mapping instead of silently omitting them.

The four-condition preprocessing ablation shows the selected Hero Vision
configuration at 97.4% top-1 agreement / 48.7% coverage with aspect padding,
97.4% / 48.0% on the source-resolution variant, 77.9% / 37.3% on the legacy
frame-resolution variant, and 66.2% / 29.3% on the legacy half-resolution then
square variant. The comparison reused saved predictions (`inference_run=false`);
it is not an independently governed evaluation. Across the reference release,
133 assets are default portraits, 116 are default splash candidates, and 27
retained broadcast crops still lack game, match, and region lineage. Those 27
must not be described as MPL-specific or game-disjoint references. Exact
release/model/crop/review hashes and the full per-region four-condition table
are in the benchmark worktree's saved comparison report.

### Capture integration and chronology safeguards

`capture_complete_drafts.py` now selects one engine per run with
`--identity-engine hero_vision` or the `visual_reference` rollback. Hero Vision
loads only the locally cached, hash-pinned model artifacts; the CLI does not
download a model. It receives original BGR crops, applies its own square-pad
preprocessing, keeps exact tensor-keyed embedding reuse, and uses its native
unknown/OOD rejection. Shared roster constraints, exhaustive one-to-one team
assignment, ambiguity handling, unknown output, temporal evidence, commitment
checks, and manual review remain downstream. No approximate cache reuse or
permanent ensemble was introduced. The local model loads and the public capture
path is covered with an injected engine. Authorized Hero Vision full-game runs
are recorded in the pilot section below.

The four manually calibrated variants are registered for development crops:
ID standard, ID analysis, PH representative, and MY representative. The
derived profile allowlist marks only those variants as crop-geometry verified;
the saved portrait coordinates are unchanged. Geometry validity remains
separate from panel/grid support and chronological slot mapping. The capture
does not treat a layout switch as a new pick, nor trust physical slot numbers
as pick order. The canonical seven batches are B1, {R1,R2}, {B2,B3}, R3, R4,
{B4,B5}, R5. For profiles with unknown physical-slot semantics, lock timestamps
may establish batch membership; pair order remains unordered, cross-batch
sequence conflicts abstain, and missing/nonfinite timestamps produce an
incomplete review result. A regression found during Standards/Spec review was
fixed and is covered by invalid-timestamp tests.

### Evidence and current limits

Nine compact source-resolution sheets cover ID R02-M001, PH 0005, and MY 0005.
Each shows an original sampled frame, all ten crop bounds, raw crop, exact Hero
Vision preprocessing preview, stored prediction/score or rejection reason, and
the reviewed content category. The retained timestamps do not provide a true
beginning/middle/end sequence for every game: PH and MY lack a unified
mid-draft full-frame view, and ID lacks a saved frame near final completion.
Five supplementary crop-only Hero Vision sheets add snapshots for PH at 180s,
MY at 24990s, and ID at 220s under both profile hypotheses, plus an ID
analysis-profile sample at 380s. They show all ten raw crops beside
preprocessed views, candidate scores, and rejection reasons, but omit the full
broadcast frame. ID's 60s
standard and 272s/285s analytical-layout examples are from the same VOD, but
the controller did not validate the live transition or its exact time. The MY
examples include statistics-card misses and later portrait recovery. Separate
Hirara and Malaysia miss sheets include raw crops and matched references. All
generated PNG evidence is below 1 MB. The nine full-frame sheets reuse saved
predictions; the five crop-only sheets are single-frame Hero Vision diagnostics
and not new full-game runs. Original full-frame beginning/middle/end coverage
remains incomplete; the middle crop-only sheets are the retained substitute for
those timepoints.

At the saved-frame checkpoint immediately before the targeted full-game pilots,
no complete-game runtime or memory measurements were available, and the
worktree-relative rights/registry inputs had not been resolved. The VOD runs
below supersede that earlier status: the existing manifest was found in the
original repository and its authorization was reused. The real ID transition
still was not automatically validated, and the pilots produced no verified
seven-batch order or commitment timeline. Runtime, frame counts, sampled RSS,
inference calls, and timing boundaries from those runs are recorded in the
following section and its linked review artifact.

At the pre-pilot checkpoint, focused regression validation on Python 3.12 passed
169 tests; scoped Ruff, Python compilation, and `git diff --check` passed in the
main worktree. The benchmark identity, saved-comparison, and runner checks
passed 55 tests plus 22 subtests; the Tk and local-loopback suites were not
rerun in that pass. The independent Standards and Spec reviews identified the
invalid timestamp crash; the fix passed the focused regressions. The later
full-game pilot checks and chronology-eligibility follow-up are recorded below.
T2/T3 remain disabled. No model training, protected evaluation, nine-hero
optimization, or 30-game expansion occurred.

Evidence: [nine saved-frame sheets](../private/adaptive-layout-recognition-development/hero-vision-saved-frame-contact-sheets-20261208-v1/report.json), [MY overlay miss sheet](../private/worktrees/hero-reference-gallery-benchmark/private/hero-vision-integration-diagnostics-20261208-v1/MY_statistics_overlay_misses.png), [Hirara identity sheet](../private/worktrees/hero-reference-gallery-benchmark/private/hero-vision-integration-diagnostics-20261208-v1/Hirara_recognition_identity.png), and [saved comparison metrics](../private/worktrees/hero-reference-gallery-benchmark/private/manual-profile-recognition-comparison-bheau-hirara-dev-20261208-v1/summary.md).

The [crop-only midpoint supplement](../private/adaptive-layout-recognition-development/pilot-timeline-crop-sheets-20261208-v3/index.json) and reproducible bounded sampler retain each exact raw/preprocessed crop plus a compact prediction/rejection sheet. These samples do not include the full broadcast frame.

## Targeted full-game pilots — 2026-12-08

The media-rights blocker was a path/configuration issue. The existing authorized manifest in the original repository was found and hash-verified (`52eb6a3c…393500`). The capture worktree referenced the wrong source registry; `--source-registry` now points to the original registry explicitly. Malaysia's VOD is an authorized timestamped segment, and the validator now accepts its existing manual verification only when game, video, channel, kind, reviewer, and evidence match. The earlier no-verification preflight remains recorded with zero decoded frames. No rights check was bypassed.

One pre-registered game was run for each region, in automatic and manually assisted layout modes. The ID run included `m2ArfPQQa9Q`; automatic discovery examined 25,174 tracker frames, filled at most 10 slots, and found no complete supported transition, so recognition did not run. Manual diagnostic intervals used the saved standard profile at 60–120s and analysis profile from 260s onward; the gap remained automatic. This establishes neither the exact transition time nor valid structural grids. PH automatic mode found cached geometry but withheld identity because observations were not time-separated; manual mode produced eight portrait-assignment candidate identities, a Suyou candidate by roster-set elimination only, and an unknown red fifth slot. MY automatic and manual captures withheld all identity assignments due ambiguous/no-portrait samples; the crop examples include statistics cards and a player photo. Hirara remains OOD-rejected under the unchanged native gate.

All six full capture reports are `needs_review`; none validates the seven batches, a final roster, or a commitment timeline. Candidate lock timestamps require human confirmation. Paired membership remains unordered. The report distinguishes physical slots from proposed batch positions, including an ID batch-to-slot mismatch. Manual-profile captures are reported as assisted, not automatic.

The captures retained ten source-resolution crop reviews per run and no full VOD. Runtime was 234.5–725.8s per attempt; wall time, decoder wait, tracker/layout time, preprocessing, inference, assignment, chronology, sampled process/tree RSS, decoded/examined frame counts, and Hero Vision forward calls are recorded in the [pilot review](../private/adaptive-layout-recognition-development/full-game-pilots-20261208-v1/pilot-review.md). Stage timings overlap; decoder wait is not pure decode time. Nine compact saved-frame sheets show crop boundaries, original crop, preprocessing preview, predictions/rejections, timestamps, and layout examples; all are below 1 MB.

The focused adaptive-layout, capture, crop, recognition, chronology, and runtime regression suite passed 185 tests; scoped Ruff and `git diff --check` passed. Follow-up Standards review found no hard violations or material smell; follow-up Spec review confirmed the chronology veto fix and requested explicit historical labeling of the preserved v13 pilot reports. The public CLI regression checks that adaptive chronology rejection reaches both provenance and final output while legacy fixed-profile behavior remains intact. Capture identity is now v14, so stale v13 completed results are not reused. The six pilot reports remain unchanged historical evidence; none had a complete order, and no full-game scan was rerun after the fix. These are development diagnostics, not independent accuracy or readiness evidence. Structural slot mapping, automatic ID switching, recognition abstention on obstructed content, commitment validation, and chronology remain incomplete. Original full-frame midpoint screenshots remain unavailable; crop-only midpoint evidence is linked above. Keep T2/T3, protected evaluation, training, nine-hero optimization, and the 30-game cohort paused.

## Automatic layout and structural mapping follow-up — 2026-12-09

A saved-frame replay checked 13 hash-verified development images (seven ID, three PH and three MY) without decoding any VOD. It directly evaluated all three active registered ID profiles on each ID frame and retained 150 lossless source-resolution slot crops. No ID frame was automatically accepted; at 384.200s the standard profile passed the raw fixed-geometry check once but remained at one of three required stable observations. The earlier six-row result included two cached rows, so “0/6” was not six independent evaluations. The main fixed-profile failure is weak or obscured grid separators under unchanged 0.55 separator and 0.50 border floors; discovery produces unsupported or tied panel pairs amid broadcast edges. Supplementary border dHashes are diagnostics, not gates. The diagnostics-on/off acceptance leak for malformed supplementary anchor metadata was fixed and regression-tested without changing thresholds or portrait coordinates.

PH/MY saved frames support stable physical cell positions despite temporary cards and player photos. Team-side assignment, physical-to-draft-slot mapping, and chronology remain `needs_review`. Sampled frames do not establish draft completion; the ID samples cluster around a layout transition, and PH's near-end frame still says `PICKING 36`. The focused suite passed 94 tests; compilation and `git diff --check` passed; Ruff was unavailable. Standards review found no remaining actionable issue. Automatic ID acceptance/switching and requested temporal coverage remain open for manual review. See the [detailed diagnosis](draft-pipeline-debugging.md), [saved-frame report](../private/adaptive-layout-recognition-development/automatic-layout-structural-mapping-20261209-v4/layout-detection-review.json), [ID layout overview](../private/adaptive-layout-recognition-development/automatic-layout-structural-mapping-20261209-v4/id-layout-matching-overview.jpg), and [PH/MY physical grids](../private/adaptive-layout-recognition-development/automatic-layout-structural-mapping-20261209-v4/ph-my-physical-grid-overview.jpg). No recognition, chronology, full-game scan, cohort expansion or T2/T3 work was performed.

## Robust automatic layout validation — 2026-12-09

The known-profile validator now tolerates partial separator occlusion only with both outer seams, at least four supported dividers, strong row borders, mean seam support, directional alignment, and slot-center alignment; the original complete-grid floors (`0.55` separators / `0.50` borders) remain. Equal-grid alias precedence now checks named slot cell membership and direction before using confirmed crops; reversed names remain ambiguous. The discovery score no longer saturates at `1.0`, and bilateral scale agreement prevents raw support from accepting a shortened false pair. Stability requires three distinct image hashes; changed unsampled frames return no crop coordinates. No profile or portrait rectangle changed.

On a bounded nine-frame existing MPL ID sequence, the analysis profile reached three-frame acceptance, transition frames abstained, and standard switched after three distinct standard frames with an explicit `0.1s` diagnostic sampling interval. The default `0.25s` interval skipped the 384.584s sample and did not complete this sparse sequence. PH/MY saved-frame regression checks preserved previously supported samples. Structural panel approval, cold discovery of an unfamiliar real layout, and physical/chronological mappings remain open. See the [implementation, score comparison, visual evidence and limits](draft-pipeline-debugging.md#robust-automatic-layout-validation--2026-12-09) and [machine-readable final-code replay](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/transition-sequence-final/transition-replay.json). T2/T3 remain disabled; recognition and chronology were not touched.

### Final bounded default-cadence validation — 2026-12-09

The production geometry path automatically confirmed the ID analysis profile and switched to standard at the default 250ms validation interval, from a cold controller and without a profile schedule. A seven-second authorized decode evaluated 28 frames; three distinct observations were required for each confirmation, and no crops were emitted from visible layout motion through the switch. Three true non-draft ID frames were rejected by all registered profiles and discovery priors; five overlay frames were correctly treated as draft controls. PH/MY retained their v5 2/3 acceptance results. Structural/team/key mappings remain provisional and await owner review; stop here before assignment or chronology. See the [full timeline and visual evidence](draft-pipeline-debugging.md#final-bounded-layout-validation--2026-12-09) and the [bounded ID run report](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/README.md). No production code or calibrated portrait coordinates changed; T2/T3 remain disabled.

## Owner-confirmed physical slot mapping — 2026-12-09

The project owner confirms the default broadcast convention for current MLBB tournaments, including MPL ID, PH, and MY: the left panel is Blue and runs left-to-right as B1–B5; the right panel is Red and runs right-to-left as R1–R5. The capture adapter resolves this default from the ten registered portrait rectangles by their horizontal centers. A profile can override it with a complete `slot_mapping` object from the existing physical geometry keys (`blue_pick1`…`blue_pick5`, `red_pick1`…`red_pick5`) to the ten canonical logical keys. Each registered layout carries its own mapping, and a profile switch or automatic geometry recovery keeps downstream crop keys in the same canonical namespace. The calibrated rectangles are not changed.

Mapping validation checks that all ten source rectangles map once each to the ten unique `blue_pick1`…`blue_pick5` and `red_pick1`…`red_pick5` keys. The adaptive geometry validator currently requires the existing physical key schema; profiles with arbitrary physical key names are rejected at configuration load. Structural separator checks continue to use physical panel rectangles after crop names are remapped. Broadcast-name OCR uses the active registered profile and selects the roster from the mapped logical side; it abstains when only a provisional, unregistered layout is active. Mapping validation is separate from `identity_slot_geometry_validated`; a valid mapping does not certify crop coordinates. The mapping also does not prove hero identity, commitment, chronological pick order, or that players have not swapped portraits. `role_slot_map` and the seven-batch chronology remain separate and unchanged.

The saved Malaysia snapshot replay at [`current-snapshot-replay.json`](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/my-recognition/current-snapshot-replay.json) explains the zero-margin roster assignment: each side had three usable portrait observations and two slots with no usable portrait samples. The three observed slots retained individual candidates, but two zero-evidence rows left tied one-to-one roster permutations and a team margin of 0. The existing solver correctly abstains. The owner-confirmed side/slot convention supplies no missing image evidence, so no assignment algorithm or threshold was changed.

Focused regression tests cover the left/right default, explicit profile overrides, invalid and duplicate targets, logical crop identities across layout switches and automatic recovery, mapped OCR roster selection, physical-grid validation under a team override, and continued zero-margin abstention. Recognition samples from adaptive profiles still require independently validated crop geometry. The capture extractor version is now v15 so prior completed outputs cannot be silently reused under the new mapping semantics; historical reports and crops remain intact.

## Temporal recognition and team-assignment audit — 2026-12-09

The v15 production path was audited before adding an accumulator. It only keeps identity snapshots for a visually complete stable run and samples up to two nearby follow-up frames. Hero Vision already median-aggregates usable samples when they are supplied and ignores OOD-rejected samples; the unchanged assignment solver abstains when evidence is missing. A saved-frame replay from the same authorized ID, PH and MY games found five, nine and eight distinct individual candidates, respectively. PH Blue and MY Blue reached natural complete assignments at margins 0.0845 and 0.0874. ID remained incomplete; PH Red lacked usable Luo Yi evidence; MY Red lacked two slots and retained zero margin. No compatible-state boundary was verified, so exploratory cross-frame pools remain diagnostics and do not feed the production pipeline.

Hirara's displayed name is usable when supplied in a game roster, but the expanded gallery provenance leaves its default portrait and splash unmapped (`canonical_hero_id=null`). The pinned 136-label Hero Vision revision has no Hirara class and its native OOD gate rejects the user-confirmed crop before gallery similarity can be used. A versioned audit receipt records `canonical_hero_id=133` for both asset hashes based on the community hero-number source; the prior pack remains unchanged. No classifier fallback or OOD bypass was added.

Three evidence-led windows (ID 390–420s, PH 358–388s, MY 25115–25141s) were attempted at sparse cadence after saved-frame gaps remained. All exact video/channel associations were authorized, but each fresh stream returned HTTP 403 before decoding. The replay decoded zero VOD frames and did not change production files. Per-game contact sheets, timeline, score matrices, provenance and bounded-access receipts are in [`temporal-recognition-20261210-v1`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/README.md). Recognition identity, team assignment and chronological commitment remain separate; all ten-identity/complete-team targets remain unmet. T2/T3 and chronology remain paused.

## Saved-frame crop and Hirara follow-up — 2026-12-10

**Layout/crop status — proposed pending owner review.** A development-only profile release corrects portrait interiors for the ID standard and analysis layouts while preserving their structural grids and the physical-to-logical mapping. On the same 28 saved frames at default 250 ms cadence, profile selection, three-distinct-observation confirmation, transition abstention, and 18 crop-emitting observations are unchanged. Usable ID identities increase from 5/10 to 6/10, but neither team is complete and these observations are not independent accuracy. PH/MY profile data is unchanged. See the [crop report](../private/adaptive-layout-recognition-development/id-crop-recalibration-20261210-v1/README.md).

**Hirara metadata — versioned; recognition unresolved.** Two verified assets now carry canonical ID 133 in a new metadata release; the game-file ID 1331 is rejected. Historical images and release hashes are preserved. Gallery builds expose missing or invalid canonical mappings. The active model still abstains on Hirara. The v2 diagnostic model has Hirara coverage but unacceptable uncalibrated nonhero argmax and regressions on existing heroes, so neither it nor a gallery-only fallback is selected. Development labels retain their original exposure provenance; they do not establish independent accuracy. See the [Hirara report](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/README.md).

**Next gate.** Obtain owner review of crop geometry and the Hirara evidence before promoting the profiles or resuming full-game/chronology work. Keep native OOD rejection, T2/T3 gates, protected-data boundaries, and cohort limits unchanged. Scoped Standards/Spec review found no actionable issues; a clean fixed-base review of surrounding changes was unavailable because the shared worktree was already dirty.

## PH/MY saved-frame compatibility replay — 2026-12-10

Five PH and three MY saved frames were replayed with explicitly selected registered profiles through source crops, Hero Vision, and team assignment. The profile objects, all 80 raw crops/model inputs, per-slot observations, OOD reasons, and 16 team decisions match prior evidence exactly. PH stays at 9/10 with Blue accepted at margin 0.0845; MY stays at 8/10 with Blue accepted at margin 0.0874; Red stays incomplete in both. The replay is manually assisted and bounded, not an automatic full-game result. Runtime was 9.648s excluding initialization; memory was not sampled. See the [regional replay](../private/adaptive-layout-recognition-development/regional-regression-20261210-v1/README.md).

### MY apparent top-1 errors — content overlays, not accepted identities

The Hilda/Roger and Esmeralda/Clint gallery ranking misses are from B4/B5 crops largely covered by BAN/PICK RATE analysis cards. Both native OOD paths reject them; later unobstructed portraits are accepted with the existing gate. This supports distinguishing slot-content validity from hero identity and preserving abstention during overlays. The saved labels and original unknown exposure flags remain unchanged. No causal gallery fix is established; splash-vs-portrait reference differences remain a hypothesis. See the [MY failure review](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/my-miss-review/README.md).

## Owner correction — ID crop geometry and Hirara identity — 2026-12-12

The owner confirms the original MPL ID standard and analysis portrait calibrations for completed ten-hero drafts. The narrower 2026-12-10 rectangles remain development evidence for incomplete-draft frames only and are not approved as permanent replacements. Keep display-layout detection/profile switching independent from portrait-cell geometry; the current crop path still uses fixed per-profile bounds and does not condition crop edges on draft state. PH/MY profiles are untouched.

Existing authorized ID evidence is sparse: contact sheets at 60.010s, 272.072s and 285.352s; a single manual-analysis crop sheet at 380.000s; and reviewed incomplete-draft overlays at 381.514467s (analysis) and 387.770722s (standard). No verified completed ten-hero frame, stage-verified seven-batch sequence, or isolated nine-hero state is retained. Do not infer batch or commitment from physical slot order or crop appearance. Keep both calibration versions, and await stage-verified, already-authorized frames before choosing or promoting dynamic geometry.

The owner confirms both Hirara query crops as identity examples. The [identity confirmation receipt](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/owner-confirmation-20261212.json) preserves their source hashes and original exposure (`unknown`). It establishes identity only; it does not establish independent model accuracy or V2 approval. The pinned recognition engine, thresholds, native OOD safeguards, and gallery remain unchanged. No new VOD request, decode, test, chronology work, or T2/T3 gate activity occurred. See the [updated debugging report](draft-pipeline-debugging.md) and its linked saved-frame comparisons.

## Phase close-out and next development objective — 2026-12-12

The automatic registered-layout detection and switching work is sufficient for the next development phase; retain manual calibration as fallback. Preserve the original MPL ID standard/analysis coordinates for completed ten-hero drafts and the narrower incomplete-draft rectangles as experiments only. Do not add per-intermediate-state profiles in this phase. The confirmed default logical mapping is Blue left-to-right and Red right-to-left, with profile-level overrides supported.

Keep the pinned Hero Vision model and expanded gallery as the development-primary configuration for targeted validation. The diagnostic accuracy evidence is not production accuracy. Preserve current recognition thresholds and OOD safeguards. Both supplied Hirara crops are owner-confirmed identity labels, but the pinned model's automatic Hirara recognition is unresolved. The V2 model and gallery-only fallback are experiments and remain inactive.

The next phase should investigate the owner-confirmed nine-hero snapshot direction: capture several authorized frames after B4/B5 are committed and before R5 is committed; recognize nine logical slots; establish R5 only from final-selection or independently verified completed-roster evidence; then reconstruct `B1 → {R1,R2} → {B2,B3} → R3 → R4 → {B4,B5} → R5`, with paired batches unordered. The owner-confirmed no-swap-before-completion convention is a design assumption, not validation. Keep commitment, identity, and chronology evidence separate. Dynamic portrait-cell geometry may become a follow-up if stage-reviewed evidence requires it; #117 concerns manual geometry interpolation/normalization, not state-dependent crop cells.

This development phase is closed pending PR review. Seven-batch extraction and the nine-hero method remain unvalidated/unimplemented, Hirara automation remains unresolved, and intermediate MPL ID geometry remains experimental. T2/T3 gates remain disabled; no protected evaluation results were produced; the 30-game cohort was not expanded. Private visual/media evidence and manifests are retained outside Git.

### Follow-up issues

- [#120 — Prototype authorized nine-hero snapshot extraction](https://github.com/DJsudartha/ml2/issues/120)
- [#121 — Diagnose authorized VOD acquisition failures without bypassing source controls](https://github.com/DJsudartha/ml2/issues/121)
- [#122 — Investigate Hirara OOD rejection and unmapped new heroes](https://github.com/DJsudartha/ml2/issues/122)
- [#123 — Measure MPL ID portrait-cell geometry across draft stages](https://github.com/DJsudartha/ml2/issues/123) (blocked pending stage-verified authorized frames)
- [#124 — Validate Hero Vision across bounded MPL ID, PH, and MY development crops](https://github.com/DJsudartha/ml2/issues/124)
- [#125 — Validate full-game team assignment and seven-batch chronology](https://github.com/DJsudartha/ml2/issues/125) (blocked by #120 and #124)

## Nine-hero snapshot development checkpoint — 2026-12-13

The owner-confirmed MPL PH W8_0004 G1 result establishes that the seven-batch proposal for that reviewed game is accurate. This is owner-reviewed development evidence; it does not mean the tracker independently verified commitments or that a three-region proof of concept passed.

The bounded prototype is implemented on an isolated branch based on PR #126. The initial focused suite passed 19 tests; a subsequent baseline revision passed 22 with scoped Ruff. Four bounded ID source-matched game scans have no eligible nine-lock/pre-R5 candidate. MY W8_0004 G1 has a useful saved-frame candidate with nine visible artworks and an R5 PICKING card, but commitment, R5 state, model identity, and independent roster provenance remain unresolved. Current pinned Hero Vision artifacts are absent locally. Keep the expansion NO-GO; retain the original layouts, thresholds, roster and OOD safeguards, no-retry 403 boundaries, and disabled T2/T3 gates. Detailed inventory, results, and artifact paths are in [the POC results report](nine-hero-snapshot-poc-results-20261213.md).

### Nine-hero prototype review follow-up — 2026-12-13

The public frame-manifest seam is now restricted to synthetic-only inputs. The production tracker leaves slot-content status unknown until all nine roster-constrained identity/OOD gates pass; no standalone obstruction classifier has been added. Intermediate candidate frames are held temporarily, with only the selected original frame and review crops retained. Recognition output now binds the model artifact hashes/revision/signature, preprocessing version, and frozen gallery release; the scan report records timing and cache counters. The focused regression suite passes 22 tests and Ruff passes. These code changes do not resolve the blocked ID/MY footage and model-artifact gaps or change the no-expansion recommendation.

An already-saved MY W8_0006 G1 diagnostic at 2247.733333s returned five Blue and four Red identity candidates and a Harith roster-difference proposal, but the R5 cell was a player-photo replacement and its uncommitted/lock state is unknown. The full Red gate did not accept the fifth crop. This alternative does not count as a valid snapshot or independent identity accuracy; its source VOD remains blocked and was not retried.

### Streaming/report correction — 2026-12-13

Stable candidates are now recognized during the bounded fixed-2-fps decode, with an early stop after an accepted nine-identity result; adaptive sampling is not implemented. Selected outputs retain original crops and exact preprocessing previews with hashes. The CLI reports unresolved slots/batches without labels when recognition is absent or rejected. The focused suite passed 23 tests and scoped Ruff passed using tools installed only into a temporary target. No VOD or model request was made; the ID/MY and model-artifact blockers still prevent a three-region GO. Review found no hard Standards violation; exact metadata failure classification/retry and adaptive sampling remain open.


### Nine-hero search status — 2026-12-13

The snapshot scanner now extends successive windows through authorized VOD duration, switches to 8 fps when late-draft evidence appears, continues after rejected frames, and scans backward at 8 fps after verified R5 commitment. Synthetic regressions pass (29 focused tests; scoped Ruff passes). The production path is covered with synthetic frames for the late-sampling switch and fail-closed search-boundary checks. Real MPL ID validation is blocked before frame decoding: four previously scanned authorized ID VODs each returned video_metadata_unavailable with unknown underlying status/retry count. No late interval was evaluated and no valid ID result is claimed. See the POC result and failure receipts in nine-hero-snapshot-poc-results-20261213.md. Keep T2/T3 disabled and the 30-game expansion paused; wait for authorized local footage or a late-draft capture.