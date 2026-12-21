# ML² draft pipeline stage diagnosis

## Scope and evidence

This diagnosis replays the six previously authorized development capture reports for ID R02-M001, PH W8_0005, and MY W8_0005. It reads saved JSON, crops, and contact sheets only. It does not reopen or redownload VODs, inspect protected evaluation data, change recognition thresholds, or treat model proposals as independent labels.

The capture reports were emitted by `complete_draft_v13`. They remain historical evidence. The chronology-eligibility propagation correction is in `complete_draft_v14`; no full-game scan was repeated after that correction. The diagnostic reads the report's top-level layout/chronology fields and does not trust the contradictory `provenance.chronology_usable` value in the old PH/MY automatic reports.

The reproducible artifact replay is [diagnostics.json](../private/adaptive-layout-recognition-development/stage-debugging-20261209-v1/diagnostics.json) and [diagnostics.md](../private/adaptive-layout-recognition-development/stage-debugging-20261209-v1/diagnostics.md). Every listed raw crop, preprocessed crop, and settled review crop was verified against its recorded SHA-256: 30/30 files for each run with crops. This verifies retained files, not whether a crop is a hero portrait.

## Replay coverage and remaining gap

The CLI supports report-only stage matrices and a real saved-crop recognition replay. It does **not** independently rerun acquisition, layout selection, structural mapping, or temporal lock/order logic on these six games. The matrix for those stages summarizes serialized capture fields; the existing synthetic component tests validate selected seams, not these games. No retained full-resolution source-frame bundle with manually verified layout, grid, identity, and lock inputs was available for a game-level downstream replay. Therefore Phase 3/4 of the debugging request is only partially complete: standalone artifact inspection and recognition replay work, but manually verified upstream-input replay for structural and temporal stages remains a specific evidence gap. The CLI refuses existing output destinations before writing so diagnostic runs cannot replace reports, crops, or prior review sheets.

## Execution flow

```mermaid
flowchart TD
    A[Authorized game manifest] --> B[Select game and verify VOD]
    B --> C[FFmpeg timestamped frame stream]
    C --> D[CompletionTracker and layout controller]
    D --> E[Profile and structural validation]
    E --> F[Source-resolution slot crops]
    F --> G[Content filtering and Hero Vision]
    G --> H[Roster-constrained one-to-one assignment]
    H --> I[Repeated identity observations]
    D --> J[Placeholder to persistent-artwork lock events]
    I --> K[Seven-batch reconstruction]
    J --> K
    E --> K
    K --> L[Human review report]
```

| Stage | Main implementation seam | Input → output | Important gate |
|---|---|---|---|
| Acquisition | `capture_complete_drafts.py::_selected_entries`, `_verify_game_video`; `complete_draft.py::decoded_frames` | Authorized manifest + VOD → timestamped frames and decode metrics | Game/VOD identity and frame stream must be supported; frame timestamps still need event-time validation. |
| Layout | `CompletionTracker.validate_layout`; `AdaptiveLayoutController.observe`; `adaptive_pick_panels.py::locate_pick_panels` | Downscaled frame + profile registry → active geometry, confidence/reason, transition state | Cached/manual geometry does not validate a layout transition or slot mapping. |
| Structural mapping | `capture_complete_drafts.py::capture_layout`; `CompletionTracker.identity_crops`; `vod_layouts.py::slot_bounds_for_frame` | Original frame + geometry → ten raw crops and layout state | Crop rectangle validity, grid validity, side orientation, physical-slot mapping, and chronology are separate checks. |
| Recognition | `portrait_recognition.py::PortraitRecognitionEngine`; `HeroVisionEngine.score_team`; `match_team_portraits` | Raw source crops + roster references → roster-bound candidate scores/rejections | OOD rejection, per-slot gates, and one-to-one team assignment remain enabled. A candidate is not a label. |
| Temporal/order | `CompletionTracker.observe_slot_locks`; `suggest_pick_order_from_game_evidence` | Identity observations + lock events + layout provenance → seven unordered/ordered batches and abstentions | Requires lock evidence, time-separated identity evidence, valid layout chronology, no cross-batch conflict, and roster consistency. |

## Stage matrix

| Game | Mode | Acquisition | Layout | Structural mapping | Recognition | Temporal/order | Earliest finding |
|---|---|---|---|---|---|---|---|
| ID R02-M001 G1 | Automatic | PASS: 75,522 decoded frames across retries; 25,174 tracker frames | FAIL: no supported complete transition; occupancy reached 10/10 | NOT_TESTED | NOT_TESTED: 0 Hero Vision forwards | NOT_TESTED | Automatic layout selection stopped the pipeline before crops or recognition. |
| ID R02-M001 G1 | Assisted | PASS: 19,515 decoded; 19,463 tracker frames | NEEDS_REVIEW: standard 60–120s and analysis 260s+ manually supplied | NEEDS_REVIEW: crop geometry recorded, mapping/grid not validated | NEEDS_REVIEW: 66 forwards; 0 accepted slot identities | NEEDS_REVIEW: candidate locks and batch sequence unverified | Structural mapping is the first unresolved downstream stage after the manual profile intervention. |
| PH W8_0005 G1 | Automatic | PASS: 18,870 decoded; 18,848 tracker frames | PASS for cached geometry reuse; transitions were not tested | NEEDS_REVIEW: crops exist, mapping unverified | NEEDS_REVIEW: 43 forwards; 0 accepted slot identities | NEEDS_REVIEW: time-separation, lock, tie, and batch-sequence reasons | Structural mapping fails before the identity proposals can become validated slots. |
| PH W8_0005 G1 | Assisted | PASS: 18,900 decoded; 18,848 tracker frames | NEEDS_REVIEW: manually registered profile | NEEDS_REVIEW: crop geometry is separate from unverified mapping | NEEDS_REVIEW: 9 candidate assignments; red fifth slot unknown | NEEDS_REVIEW: manual-layout chronology veto and red fifth lock unresolved | The nine names are candidates only; no verified draft order results. |
| MY W8_0005 G1 | Automatic | PASS: 18,251 decoded; 18,199 tracker frames | PASS for cached geometry reuse; transitions were not tested | NEEDS_REVIEW: crops exist, mapping unverified | NEEDS_REVIEW: 63 forwards; 0 accepted slot identities | NEEDS_REVIEW: four of ten lock flags pass the serialized checks; sequence/ties unresolved | Content/assignment abstention prevents identities; structure and lock sequence also remain unresolved. |
| MY W8_0005 G1 | Assisted | PASS: 18,251 decoded; 18,199 tracker frames | NEEDS_REVIEW: manually registered profile | NEEDS_REVIEW: crop geometry is separate from unverified mapping | NEEDS_REVIEW: 63 forwards; 0 accepted slot identities | NEEDS_REVIEW: nine of ten lock flags pass serialized checks; manual chronology veto remains | Manual geometry did not repair content/identity abstention or chronology. |

`PASS` on acquisition means a timestamped stream was decoded for the registered game. It does not prove exact pick-event timestamps or the draft-window boundaries. `PASS` on PH/MY automatic layout means cached registered geometry was accepted in that run; it does not mean their transition behavior was validated. Assisted runs are not described as fully automatic.

## Confirmed failures and uncertainties

### Stage 1 — Video and frame acquisition

The selected VOD IDs match the exact three game rows in the registered development manifest, and the six run reports use those same IDs. The existing media-rights manifest is present and still hashes to `52eb6a3c…393500`; MY's timestamped segment used the existing matching manual verification record. Each of the six runs yielded a substantial frame stream, so acquisition is not the earliest observed failure. Independent frame-to-broadcast timestamp accuracy and exact draft-window boundaries were not measured, so those subchecks remain unverified. The separate MY preflight report has zero decoded frames and is excluded from the six full runs; it records the earlier authorization preflight, not a capture result.

### Stage 2 — Layout detection

- **ID automatic is a confirmed layout-stage failure.** The scan examined 25,174 tracker frames, reached 10/10 occupancy, but recorded zero supported complete transitions and `no_observed_complete_transition`. Hero Vision was correctly skipped (0 forwards). Existing saved-frame analysis found weak seam/header evidence below the configured support floors; this points to the current profile/structural evidence gates, not the recognition engine, as the cause of this run's earliest failure.
- **ID assisted is not an automatic transition test.** The report used standard geometry for 60–120s and the analysis profile from 260s onward. The manually supplied gap and interval endpoints do not establish the true transition time. The [saved ID crop sheet](../private/adaptive-layout-recognition-development/full-game-pilots-20261208-v1/manually-assisted/mpl-id/evidence/m2ArfPQQa9Q_5a0215b4f12c968c/review_contact_sheet.jpg) shows the late-draft crops, but not validated structural-grid support.
- **PH and MY automatic runs reused cached geometry.** They are positive examples of profile reuse on the saved run, not profile-switch validation. No time-separated layout transition was tested in those single-layout games.

Earlier geometry replay in [layout-switch-reuse-20261207-v1](../private/adaptive-layout-recognition-development/layout-switch-reuse-20261207-v1/) found only 5/15 saved-frame matches to the known profile geometries. Synthetic switching works with idealized borders, but all such profiles remain provisional. No profile-switching success is claimed from this pilot set.

### Stage 3 — Structural mapping and crops

For PH and MY automatic runs and all assisted runs, 30/30 files per report (ten source crops, ten prepared crops, ten review crops) match their stored hashes. Their reports mark identity-slot crop geometry as available. However, `slot_mapping_validated` is false in every captured adaptive state; the automatic reports also lack proof that the structural grid and physical-to-draft-slot map are valid. The ID analysis grid remains a separate unresolved check. A geometrically intact crop therefore cannot be counted as a correctly mapped pick slot.

No saved-game structural replay was performed: the current report and crop artifacts do not bind each source frame to a manually verified panel/grid and expected physical-to-draft-slot mapping. The separate synthetic `capture_layout()` and calibration tests do not fill that game-level evidence gap.

Visual evidence:

- [ID assisted crop sheet, 384.568s](../private/adaptive-layout-recognition-development/full-game-pilots-20261208-v1/manually-assisted/mpl-id/evidence/m2ArfPQQa9Q_5a0215b4f12c968c/review_contact_sheet.jpg)
- [PH assisted crop sheet, 344.311s](../private/adaptive-layout-recognition-development/full-game-pilots-20261208-v1/manually-assisted/mpl-ph/evidence/88Og63WUGbk_b0cfd8f86632ed12/review_contact_sheet.jpg)
- [MY automatic crop sheet, 25141.167s](../private/adaptive-layout-recognition-development/full-game-pilots-20261208-v1/automatic/mpl-my-verified/evidence/8nwbWWiMqjM_074f9a66c2caaabd/review_contact_sheet.jpg)
- [ID saved-crop Hero Vision replay, 384.568s](../private/adaptive-layout-recognition-development/stage-debugging-20261209-v1/id-snapshot-contact-sheet.png)
- [PH saved-crop Hero Vision replay, 344.311s](../private/adaptive-layout-recognition-development/stage-debugging-20261209-v1/ph-snapshot-contact-sheet.png)
- [MY saved-crop Hero Vision replay, 25141.167s](../private/adaptive-layout-recognition-development/stage-debugging-20261209-v1/my-snapshot-contact-sheet.png)
- [Crop-only middle/near-completion snapshots](../private/adaptive-layout-recognition-development/pilot-timeline-crop-sheets-20261208-v3/index.json): ID 220s under both profile hypotheses and 380s analysis; PH 180s; MY 24990s. These omit full-frame context and do not prove transitions.
- [ID standard-to-analysis crop-only stream](../private/adaptive-layout-recognition-development/mpl-id-m001-provisional-stream-20261207-v1/mpl-id-m001-provisional-layout-stream.jpg): standard appearance at 60/120/180s and analytical blocks at 240s onward; this visual interval does not validate the controller's switch.

### Stage 4 — Hero recognition

Hero Vision was invoked on five of the six runs. The ID automatic run did not reach recognition. PH automatic mode generated 43 forwards but accepted no slot identities because identity observations were not time-separated and some candidates were unrecognized. PH assisted mode produced nine slot candidate names from the report, while the red fifth slot remained unknown. Those names are not independent labels or verified committed heroes.

Both MY runs invoked Hero Vision (63 forwards each) but accepted no slot identity. The saved MY sheets show statistics-card/placeholder content and a player photo among the sampled crops. That is direct evidence that temporary content contaminates the recognition input. It does not prove every MY abstention came from content alone: team-assignment ambiguity and inadequate temporal samples are also present. Earlier saved later-frame examples show portrait recovery in some slots, so sampling earlier/clearer portrait frames is a testable next step, not a confirmed repair.

The exact `cdef3071…` materialized gallery was found in `hero-vision-expanded-gallery-20261208-v1`; its frozen manifest matches the capture provenance. All three local Hero Vision model files also match their pinned SHA-256 values. A one-frame replay was run on the saved manually assisted crops for each region. It loaded ten original crops per game and decoded no video:

| Game | Crop time | HV forwards | Replay time | Replay result |
|---|---:|---:|---:|---|
| ID R02-M001 G1 | 384.568s | 46 | 1.93s | Six crops were rejected by the native unknown/OOD gate; the four remaining per-slot candidates had ambiguous team assignment; zero accepted identities. Hirara's crop is visibly a portrait, but the model returned `hero_vision_empty_or_unknown_class`. |
| PH W8_0005 G1 | 344.311s | 43 | 1.83s | Eight per-slot candidate assignments; one crop per team was rejected as `hero_vision_empty_or_unknown_class`, so both five-hero team assignments abstained. |
| MY W8_0005 G1 | 25141.167s | 43 | 1.88s | Four crops were rejected as OOD/unknown, including the two visible statistics cards and the Hirara player photo. The six remaining candidates had ambiguous team assignment; zero accepted identities. |

These are same-game, single-frame engineering replays using known roster constraints, not identity accuracy measurements. They do not change prior labels, the exposure manifest, recognition gates, or draft results. Native model rejection and global roster-assignment abstention are distinct: a plausible per-slot score does not pass the whole-team gate. Hirara is absent from the model's 136 native labels, so canonical aliasing cannot make the model identify it; the model still abstains here.

The new CLI replays one saved ten-crop snapshot without decoding video. It requires the exact gallery-manifest match, the local hash-pinned Hero Vision model, and an exact single-game roster file so it does not scan unrelated tournament rows. It marks identity accuracy `NOT_TESTED`, emits candidate scores only, creates a compact contact sheet, and does not feed results into chronology.

This is a recognition-engine replay with roster constraints, not a test using verified expected identities. The other engine configurations and preprocessing variants were not compared in this diagnostic turn because independently trusted labels are not yet available in this evidence set.

### Stage 5 — Locks, batches, and roster

All six reports remain `needs_review`; none has `identity_complete`, a completed seven-batch order, or a final accepted pick list. Serialized final-slot/artwork lock flags range from 0/10 (ID automatic) to 9/10 (PH/MY assisted), but every run still requires human lock confirmation or carries chronology, sequence, tie, or unresolved-identity reasons. In PH automatic and MY automatic, the serialized lock sequence also conflicts with the canonical draft batches. A final roster or correct physical slot position cannot fill this evidence gap.

The nine-locked-hero snapshot idea is **not testable as an optimization yet**: the runs do not establish nine verified identities and commitments at one valid layout state with the correct batch mapping. Keep it deferred.

No temporal replay was run from manually verified identity and lock observations. Stage 5 results above are serialized-report checks only; lock flags do not prove commitment or the seven-batch chronology.

## Runtime and memory

| Region | Mode | Wall time | Decoder wait | Layout/tracker stage | Crop extraction* | Matcher | Roster assignment | Chronology | Tree RSS peak | Decoded / examined frames | Hero Vision forwards |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ID | Automatic | 725.8s | 474.8s | 212.3s | 0.0ms | 0s | 0ms | 0ms | 564.6 MiB | 75,522 / 25,174 | 0 |
| ID | Assisted | 234.5s | 115.9s | 104.0s | 0.3ms | 2.38s | 13.2ms | 0.2ms | 372.3 MiB | 19,515 / 19,463 | 66 |
| PH | Automatic | 425.3s | 182.6s | 224.3s | 0.0ms | 2.02s | 8.5ms | 0.3ms | 384.7 MiB | 18,870 / 18,848 | 43 |
| PH | Assisted | 297.8s | 114.8s | 167.8s | 0.1ms | 1.96s | 10.1ms | 0.4ms | 386.6 MiB | 18,900 / 18,848 | 53 |
| MY | Automatic | 341.0s | 163.1s | 164.2s | 0.5ms | 2.33s | 15.2ms | 0.3ms | 382.5 MiB | 18,251 / 18,199 | 63 |
| MY | Assisted | 302.5s | 118.4s | 170.5s | 0.2ms | 2.28s | 15.1ms | 0.2ms | 378.1 MiB | 18,251 / 18,199 | 63 |

\*The saved `post_completion_crop_extraction_ms` is a separate post-completion pass. Source crops made inside tracker observations are included in the tracker/layout time. `decoder_wait_ms` is time waiting on the streaming decoder, not a pure decode CPU measurement. Recognition preprocessing/inference is inside matcher time, while roster assignment is a separately derived remainder. These boundaries overlap and must not be summed. The ID automatic run made three bounded attempts, explaining its larger decoded-frame count and wall time.

## Replay and test commands

From the repository root, the saved-report audit is:

```powershell
$pilot = 'private\adaptive-layout-recognition-development\full-game-pilots-20261208-v1'
$heroVisionModelDir = $env:ML2_HERO_VISION_MODEL_DIR
if (-not $heroVisionModelDir) { throw 'Set ML2_HERO_VISION_MODEL_DIR to the local pinned model directory.' }
python backend\scripts\diagnose_draft_pipeline.py `
  --report "$pilot\automatic\mpl-id\report.json" `
  --report "$pilot\automatic\mpl-ph\report.json" `
  --report "$pilot\automatic\mpl-my-verified\report.json" `
  --report "$pilot\manually-assisted\mpl-id\report.json" `
  --report "$pilot\manually-assisted\mpl-ph\report.json" `
  --report "$pilot\manually-assisted\mpl-my\report.json" `
  --artifact-root $pilot `
  --output 'private\adaptive-layout-recognition-development\stage-debugging-20261209-v1\diagnostics-new-run.json'
```

Choose a new output filename for each run. The CLI refuses existing JSON, Markdown, or contact-sheet destinations to protect saved reports and review artifacts.

Recognition-only saved-crop replay for PH W8_0005 (single game, no video access):

```powershell
$pilot = 'private\adaptive-layout-recognition-development\full-game-pilots-20261208-v1'
$heroVisionModelDir = $env:ML2_HERO_VISION_MODEL_DIR
if (-not $heroVisionModelDir) { throw 'Set ML2_HERO_VISION_MODEL_DIR to the local pinned model directory.' }
python backend\scripts\diagnose_draft_pipeline.py `
  --replay-recognition `
  --report "$pilot\manually-assisted\mpl-ph\report.json" `
  --game-id 'MPLPHS18W8_0005.json::series1::game1::1' `
  --artifact-root $pilot `
  --roster-json 'private\adaptive-layout-recognition-development\stage-debugging-20261209-v1\rosters\ph-game1-roster.json' `
  --gallery-dir 'private\adaptive-layout-recognition-development\hero-vision-expanded-gallery-20261208-v1' `
  --gallery-manifest 'private\adaptive-layout-recognition-development\hero-vision-expanded-gallery-20261208-v1\gallery_manifest.json' `
  --hero-vision-model-dir $heroVisionModelDir `
  --output 'private\adaptive-layout-recognition-development\stage-debugging-20261209-v1\ph-crop-replay-new-run.json'
```

The replay verifies the ten source-crop hashes, checks the frozen gallery release and model revision, and runs the recorded recognition engine on one stored crop per slot. It never accesses the VOD. It fails closed on a mismatched release.

Focused synthetic stage seams:

```powershell
python -m pytest tests\test_complete_draft.py -q
python -m pytest tests\test_adaptive_layout_controller.py tests\test_adaptive_pick_panels.py -q
python -m pytest tests\test_adaptive_capture_profile.py tests\test_calibrate_draft_panels.py -q
python -m pytest tests\test_hero_vision_recognition.py tests\test_portrait_recognition_engine.py tests\test_draft_pipeline_diagnostic.py -q
python -m pytest tests\test_pick_order_consistency_gate.py -q
```

These component tests use synthetic inputs. They do not replace saved-game visual review or independent hero labels.

## Prioritized repairs

| Rank | Repair | Correctness impact | Diagnosis confidence | Effort |
|---|---|---|---|---|
| 1 | Revalidate structural grids and physical-to-pick-slot mappings on the saved ID, PH, and MY crop/frames; keep crop-rectangle approval separate. | Very high: currently blocks trustworthy identity placement and chronology. | High that mapping is unverified; low on the specific corrected geometry until reviewed. | Medium |
| 2 | Replay cold ID profile selection and standard-to-analysis switching on saved full-frame evidence; test anchor/prior changes only after manually verified frame and grid annotations exist. | High for unattended ID capture. | High that the current automatic run failed at layout; the proposed correction remains untested. | Medium/high |
| 3 | With independent labels, assess Hero Vision identity accuracy and OOD rejection, including Hirara, while retaining current abstention gates. | High for trustworthy identity coverage. | High that Hirara is absent from the 136 native model labels; identity accuracy is unmeasured here. | Medium |
| 4 | Add independently labeled temporary-content examples and validate rejection for player photos, statistics cards, placeholders, previews, and transitions. | High for MY coverage without threshold changes. | High that contaminated crops occurred; medium that this explains all abstentions. | Medium |
| 5 | After verified layout, structure, identity, and lock inputs are available, replay time-separated evidence and seven-batch ordering while preserving manual review. | High for final draft extraction. | High that current serialized reports fail these gates; game-level replay is not yet available. | Medium |

Do not lower recognition or lock thresholds, mark any candidate chronology verified, expand the 30-game cohort, or enable T2/T3. Continue with targeted development evidence after structural geometry and the exact recognition release are independently replayable.

## Targeted repair results — 2026-12-09

This follow-up uses only saved development reports, crops and source frames. It does not run another VOD scan, change labels or exposure metadata, or alter formal evaluation gates.

### Indonesia layout selection

The incorrect profile at 384.568s came from the manually assisted capture schedule, not from a missing registered profile or changed coordinates. `full-game-pilots-20261208-v1/manually-assisted/mpl-id/report.json` records `id_s18_playoffs_analysis_candidate` from 260s through the end of the game. The broadcast returned to standard geometry at 384.584s, but the unbounded manual interval kept applying analysis coordinates. The prior standard and analysis profiles are both registered; their saved portrait rectangles were not edited.

The capture CLI now rejects an open-ended manual transition interval (unless the user explicitly selects one layout for the entire run) and continues observing the adaptive controller during finite manual intervals. A matching registered profile can supersede manual geometry only when automatic validation accepts it; rejected automatic results retain the manual fallback. The bounded saved-frame replay still matched 0/6 ID frames automatically (`no_matching_profile` / `no_supported_panel_pair`), so automatic recovery remains unresolved.

The same-frame comparison at 384.584s is [transition-before-after-review.png](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/id-layout/transition-before-after-review.png); exact coordinates and frame hash are in [visual-review-manifest.json](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/id-layout/visual-review-manifest.json). The standard profile's boxes align with the lower broadcast selection row. The frame still contains logos, player photographs and placeholders in several boxes, so it does not establish ten valid hero portraits, structural-grid validation, physical-to-pick mapping or chronology. Cold automatic profile discovery and verified switching remain open.

### Malaysia team assignment and candidate reporting

`backend/services/data/hero_portrait_matcher.py::assign_unique_heroes` searches all 5! roster assignments and requires a best-versus-runner-up team margin of 0.01. With missing/unknown slots, multiple roster permutations can tie at team margin 0. Nolan's individual native and slot evidence can pass while the roster-level assignment remains `ambiguous_team_assignment`; team-side mapping and commitment stay unverified. Strong individual observations are now retained separately from the accepted team result, while cross-slot conflicts, native content vetoes, assignment gates and chronology safeguards remain in force. `vod_pick_order_suggestions.py` also keeps Liquipedia set elimination as an explicitly unconfirmed candidate; it no longer turns the missing hero into an identity.

The old MY `red_pick2` report's apparent Uranus prediction was a lexical winner from an all-zero assignment tie: confidence 0, candidate margin 0, `no_usable_portrait_samples`, with every crop sample rejected by the native OOD gate. It was not an identity prediction. Unusable slots now export no assigned candidate or top candidates, and the downstream suggestion retains the rejection reason. The focused regression demonstrates this behavior. A current saved-crop replay loaded all 10 crops, decoded no video, and ran 43 forwards in 1,978.681 ms. It retained six individual identity observations (Nolan, Moskov, Zhuxin, Obsidia, Marcel, Selena), while both team assignments remained false at team margin 0. Red `pick2` remained unknown with native OOD rejection and no candidate. The [replay JSON](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/my-recognition/current-snapshot-replay.json) and [contact sheet](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/my-recognition/current-snapshot-replay-contact-sheet.png) show that result. The saved crop itself is the user-confirmed Hirara image (SHA-256 `5d05abdcc390b68eedd249729e309b4e48dccba1c1ff3de74a4b8b81244e1c8b`), not an independent Uranus query.

The pinned Hero Vision model has no Hirara native label. On the saved 96x128 MY `red_pick2` crop, its native top candidates were Chang'e (0.156584) and Nana (0.149831), rejected for low confidence, low margin, low prototype cosine, low database similarity and high entropy. Diagnostic embedding similarity to the expanded gallery was 0.854055 for Hirara's default portrait and 0.670366 for its default splash; the four Uranus references scored 0.404001–0.522357. Gallery similarity does not override native OOD rejection. The expanded pack still marks both Hirara assets `mapping_status=unmapped` with no canonical hero ID, despite its useful name-level gallery entries; do not treat this as a resolved gameplay-ID mapping. The [gallery review sheet](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/my-recognition/hirara_uranus_gallery_review.png) and [machine-readable findings](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/my-recognition/hirara_uranus_investigation.json) preserve raw/preprocessed crops, model revision, gallery release and reference provenance. The two legacy Uranus broadcast references still lack game, match and region lineage.

### Philippines temporal overlay recovery

On the manually calibrated PH `blue_pick5` crop, the 341.775s frame contains recognizable Suyou artwork (native top-1 probability 0.800755; top-2 Sora 0.049272; no OOD rejection). At 344.311s the same crop is a statistics card, rejected by the native `EMPTY_OR_UNKNOWN` class (0.927428). These are identity observations only; structural slot mapping and commitment remain unverified. The [side-by-side source-frame sheet](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/temporal-ph/same-slot-review/ph_blue_pick5_temporal_comparison.png) shows both frames, all crop boundaries and the B5 crops.

The saved crop pair reproduces a false lock condition: the prior max(spatial, color-histogram) similarity is 0.919730 (above the existing 0.85 threshold), while same-slot spatial similarity is 0.434627. Lock tracking now requires spatial similarity for the same physical slot. If artwork changes before the first lock, the candidate is held through the overlay; when the prior image returns, a fresh 0.3s stability window starts at that return rather than backdating the lock. If artwork changes after a lock, earlier lock evidence is preserved and the changed frame cannot certify final artwork persistence until matching settled artwork is visible again. The [overlay replay JSON](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/temporal-ph/same-slot-review/overlay_similarity_replay.json) records both crop hashes and values. A synthetic pre-lock regression covers an overlay that persists across multiple samples; spatial animation or a genuinely new hero image that does not return conservatively remains for review. This is a bounded saved-crop comparison, not end-to-end commitment validation.

### Remaining limits

No separate usable Uranus query was present in the bounded MY evidence reviewed here; the former “Uranus” output was the zero-score tie described above. Hirara remains rejected by the pinned native model and requires either a future model that supports it or a separately validated compatible recognition path; no acceptance threshold or OOD rule was relaxed. The ID cold matcher still fails, structural grids and slot chronology remain unverified, and the PH evidence does not prove a committed pick. T2/T3 remain disabled; no protected material, 30-game cohort, training run or nine-hero optimization was accessed or started.

## Automatic layout and structural mapping review — 2026-12-09

This scoped follow-up reads 13 hash-verified saved development frames: the six ID diagnostic frames, one additional standard-layout ID reference, and three saved frames each for PH and MY. It decoded zero VOD frames. The profile source is `private/adaptive-layout-recognition-development/hero-vision-capture-profiles-20261208-v1/capture-profiles.json` (SHA-256 `0c1c6e4766db6d29f79fe86e84f00aeca65da6dd73efa08f84967ab8cd594e10`). Portrait coordinates, structural thresholds, the gallery, recognition behavior and T2/T3 gates were not changed.

### Confirmed ID cold-detection causes

The registered standard and analysis profiles represent the visible portrait rows, but profile acceptance also requires the full structural grid to pass `_fixed_geometry()` in `backend/services/data/adaptive_pick_panels.py`. On the current 640×360 controller input, all six equally spaced separators per side must have support at least `0.55`, and both outer borders must have support at least `0.50`. Some expected red-side separators are obscured or visually absent under hero art, logos, player photos and broadcast content. For example, the analysis red separator 1 scored `0.297`, `0.312` and `0.406` on the three sampled analysis frames. The standard red separators 1/2 scored `0.284/0.459` at 384.584s and `0.270/0.473` at 386.002s. These fail the existing structural threshold even when manually calibrated portrait rectangles still align with the visible row. Crop geometry therefore does not establish structural-grid validity.

Cold discovery has a separate failure: `locate_pick_panels()` generates many plausible edge candidates from broadcast graphics, but cannot select a unique, supported blue/red panel pair. At 383.016s it generated 40 candidates per side; pair checks rejected 1,080 for overlap, 260 for relative direction and 260 for vertical alignment. At 386.002s the best and runner-up pair scores tied at `1.0`, so discovery correctly abstained as `ambiguous_panel_pair`. Other fresh probes produced 3–21 candidates per side and no supported pair. This is evidence of weak candidate discrimination under the current structural search, not evidence that the registered portrait rectangles are wrong.

The recorded border-anchor dHash scores do not cause these rejections. Each ID border anchor is `supplementary_only`; diagnostics report its expected normalized bounds, sampled pixel bounds, raw similarity and nominal `0.75` comparison threshold, but the anchor is not used for profile acceptance. The implementation samples the configured fixed coordinates; it does not search for or localize an anchor elsewhere in the frame. Low anchor similarity is therefore a diagnostic observation, not the acceptance failure.

The source frames are 1280×720. The capture path first calls `analysis_image()` and supplies 640×360 to the controller, so this replay uses the actual capture coordinate path and records the 1.0 search scale. An earlier 1280-to-960 replay was not the same call path. A trial that forced 640 inputs up to 960 introduced 3–5 pixel geometry shifts and failed five existing regression tests; that trial was reverted. No coordinate transform or matching threshold was changed.

The transition sample at 384.200s is a useful limit case: raw standard-profile geometry passes, but the controller has only one stable observation out of three and reports `validating_profile`; it does not switch. The next sample at 384.401s fails both fixed profiles on grid evidence. The original six-row sequence also contained two cached decisions: only four of its six rows were independently evaluated. The earlier “0/6” summary counted cached rows as additional decisions. New output records `frame_evaluated`, `validated_at_sec` and `cached_from_sec` so cached failures are not mistaken for fresh profile checks.

| Saved time (s) | Visible layout | Fixed-profile result | Fresh discovery result |
|---:|---|---|---|
| 285.352 | Analysis | Analysis profile rejected: red separator 1 = 0.297 | No supported pair; 3 candidates per side |
| 383.016 | Analysis | Analysis profile rejected: red separators 1/2 = 0.312/0.500 | No supported pair; 40 candidates per side |
| 384.000 | Analysis | Analysis profile rejected: red separators 1/2 = 0.406/0.500 | No supported pair; 21 candidates per side |
| 384.200 | Transition | Standard geometry passes; stability is 1/3, so no switch | Not attempted because profile is still being validated |
| 384.401 | Transition | Both profiles fail separator/border support | No supported pair; 8 candidates per side |
| 384.584 | Standard | Standard profile rejected: red separators 1/2 = 0.284/0.459 | No supported pair; 3 candidates per side |
| 386.002 | Standard reference | Standard profile rejected: red separators 1/2 = 0.270/0.473 | Ambiguous pair; 12 candidates per side, best/runner-up tie |

The machine-readable replay stores a direct fixed-validator check for **every active registered ID profile on each frame** under `candidate_profiles`. Those are per-profile geometry diagnostics; `fresh_controller_decision` and `sequence_controller_decision` separately record what the real controller did, including stability and cache behavior.

| Saved time (s) | Profile whose fixed anchors were scored | Blue top/bottom dHash | Red top/bottom dHash | Nominal anchor threshold | Used to accept profile? |
|---:|---|---:|---:|---:|---|
| 285.352 | Analysis | 0.547 / 0.844 | 0.531 / 0.484 | 0.75 | No; supplementary only |
| 383.016 | Analysis | 0.609 / 0.688 | 0.469 / 0.469 | 0.75 | No; supplementary only |
| 384.000 | Analysis | 0.547 / 0.797 | 0.438 / 0.453 | 0.75 | No; supplementary only |
| 384.200 | Standard | 0.094 / 0.438 | 0.609 / 0.625 | 0.75 | No; supplementary only |
| 384.401 | Standard | 0.656 / 0.531 | 0.656 / 0.281 | 0.75 | No; supplementary only |
| 384.584 | Standard | 0.547 / 0.578 | 0.656 / 0.531 | 0.75 | No; supplementary only |
| 386.002 | Standard | 0.375 / 0.500 | 0.656 / 0.500 | 0.75 | No; supplementary only |

This separates the two earlier findings: at 384.584s the incorrect analysis crops came from the unbounded manually assisted interval, while cold automatic detection remains unresolved because the structural validator and discovery path abstain on the saved evidence. No successful automatic transition is claimed.

### Regional physical grid review

The rectangles below describe physical broadcast positions at 1280×720, not verified chronology. Team labels visible in frames are recorded as observed left/right labels; Blue/Red assignment and physical-to-draft-slot mapping remain `needs_review`. All four relevant profile records retain `screen_slot_semantics=unordered_positions` and `chronology_usable=false`.

| Region/profile | Physical panel/grid bounds (px) | Visible left/right groups | Registered physical screen direction | Current status |
|---|---|---|---|---|
| ID analysis | Panels: left `[8, 451.2, 630.4, 242.2]`, right `[779.5, 446.6, 500.5, 246.7]`. Structural grids: left `[212.4, 458.4, 414.0, 124.8]`, right `[859.2, 457.2, 411.6, 127.2]`. | NAVI / AE | Blue key left-to-right; red key right-to-left | Grid evidence fails on sampled frames; side and draft-slot mapping `needs_review`. |
| ID standard | Panel and grid: left `[8, 545.0, 491.2, 148.3]`, right `[779.5, 545.0, 491.5, 148.3]`. | NAVI / AE | Blue key left-to-right; red key right-to-left | Saved crop bounds align visually with the standard selection row; structural support fails on red separators; mapping `needs_review`. |
| PH W8_0005 | Panels: left `[0, 508, 505, 188]`, right `[775, 544, 505, 152]`. Structural grids: left `[0, 566, 503, 115]`, right `[775, 565, 502, 114]`. | TLPH / ONIC | Blue key left-to-right; red key right-to-left | Cell positions stay visually fixed across three frames. Player labels move between cells, so player order cannot be inferred from physical position. Side and draft-slot mapping `needs_review`. |
| MY W8_0005 | Panel and structural grid: left `[23, 538, 480, 128]`, right `[776, 538, 480, 128]`. | iG / SRG | Blue key left-to-right; red key right-to-left | Cell positions persist while two left cells show statistics cards and a red inner cell shows a player photo. Content changes do not establish slot identity. Side and draft-slot mapping `needs_review`. |

The left/right groups and direction are visual/profile observations only. We did not verify team-side assignment against an independent game-side source, infer chronological pick order, or certify draft completion. The PH near-end frame displays `PICKING 36`, so it is not treated as proof of completion.

### Visual evidence and implementation status

The diagnostic evidence is [ID matching overview](../private/adaptive-layout-recognition-development/automatic-layout-structural-mapping-20261209-v4/id-layout-matching-overview.jpg) (489 KB) and [PH/MY physical grid overview](../private/adaptive-layout-recognition-development/automatic-layout-structural-mapping-20261209-v4/ph-my-physical-grid-overview.jpg) (435 KB). Individual 1280×720 annotated frames and crop rectangles are in the matching `id/`, `ph/` and `my/` subdirectories; each is 186–231 KB. Lossless, source-resolution, unpreprocessed slot crops are in `crops/`; the JSON records each crop's profile, slot, pixel bounds and file path. The historical same-frame comparison at [384.584s manual-profile review](../private/adaptive-layout-recognition-development/targeted-repair-20261209-v1/id-layout/transition-before-after-review.png) contrasts the analysis and standard profile crops. It compares coordinate outputs on one original frame, not an automatic-detector repair.

This iteration adds opt-in per-profile diagnostic records in `AdaptiveLayoutController` and `_fixed_geometry()`, including failed checks, supports, thresholds, configured anchor bounds/scores and cached-frame provenance. `locate_pick_panels()` now returns bounded candidate examples, candidate counts, pair-rejection counts and source/search resolution. Diagnostics are disabled by default. Review found and fixed a diagnostic-only acceptance regression for malformed supplementary anchor metadata, including an invalid comparison threshold; regression tests verify diagnostics-on/off acceptance equivalence. The layout acceptance thresholds and portrait coordinates remain unchanged. Five repeated observations on one saved frame measured median controller time of 43.57 ms with diagnostics off and 47.63 ms with them on. The ranges overlapped substantially, so this noisy single-frame sample is not a reliable overhead estimate or a production throughput benchmark.

Focused tests cover cached-frame provenance, registered-profile pass/reject explanations, non-gating anchor reporting, source/search resolution, and bounded ambiguity evidence. Existing synthetic tests also cover transitions, cooldowns, scale changes, invalid slot mapping, overlays and unresolved geometry. These are component tests, not proof of automatic success on the saved ID frames. The focused command/result for this follow-up is recorded in the handoff; the current saved-frame replay remains review evidence only.

Focused regression command (using the repository's installed Python environment):

```powershell
python -m pytest tests\test_adaptive_layout_controller.py tests\test_adaptive_pick_panels.py tests\test_adaptive_capture_profile.py tests\test_calibrate_draft_panels.py tests\test_capture_runtime.py -q
```

Result: **94 passed in 11.92s**. This result applies only to those five focused test files.

Reproduce the saved-frame review from the repository root without decoding VODs:

```powershell
$runTag = Get-Date -Format 'yyyyMMdd-HHmmss'
python private\adaptive-layout-recognition-development\replay_layout_detection_review.py `
  --output-dir "private\adaptive-layout-recognition-development\automatic-layout-structural-mapping-$runTag"
```

The replay refuses to overwrite an existing evidence directory; each rerun should use a new timestamp suffix.

Review remains open for manual verification of the annotated grids and physical slot labels. Frame coverage is sparse: ID frames cluster around the layout return/transition, PH includes an early and near-end frame but the near-end frame still says `PICKING 36`, and MY has only three saved timestamps. The existing evidence does not establish draft completion for any region. No hero assignment, chronology, commitment, cohort expansion, full-game scan, protected evaluation access or T2/T3 work was performed.

## Robust automatic layout validation — 2026-12-09

This follow-up repairs the known-profile validator and adaptive-discovery scoring without adding profiles or changing the manually confirmed portrait rectangles. The source profile release remains SHA256 `0c1c6e4766db6d29f79fe86e84f00aeca65da6dd73efa08f84967ab8cd594e10`. The new [seven-frame standard/analysis comparison](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/seven-frame-profile-comparison-contact-sheet.jpg) draws user-confirmed portrait crops in green and proposed full panels/structural grids in cyan/amber; those structural outlines still need the owner's approval. The saved layout labels are diagnostic metadata and are marked as such in the artifact. The final-code [bounded transition replay](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/transition-sequence-final/transition-sequence-contact-sheet.jpg) uses nine distinct, pre-existing authorized ID frames, including 381–384s analytical samples, both transition samples, and the existing 390.006s standard supplement. It decodes no VOD. The largest JPEG is 1,146,687 bytes.

Known-profile validation keeps the existing per-separator `0.55` and per-border `0.50` complete-grid floors. A partial-occlusion path is allowed only when both outer seams are present, at least four of six seams are supported (including the two outer seams), both row borders score at least `0.75`, and the supported seams average at least `0.80`. Additional directional-divider and slot-center alignment checks reject dense textures and shortened adjacent grids. This treats manual coordinates as a prior, not as evidence by themselves. When two registered profiles share the same panel/grid, confirmed-crop precedence now requires each named slot to stay in the same physical cell and within 0.25 grid pitch of its counterpart; reversed named-slot directions remain ambiguous. On the seven saved ID frames, baseline → proposed direct checks changed from **0/3** analytical and **0/2** standard correct-profile matches to **3/3** and **2/2**; the wrong registered variant stayed rejected on all five stable-layout frames. The transitional 384.200s frame changed from a raw standard-profile match to `insufficient_directional_alignment`; both profiles reject 384.401s.

The controller now counts only distinct frame hashes toward stability. A changed frame inside the validation interval returns no accepted crop coordinates, and the cached result is reusable only for unchanged image bytes. In the nine-frame sequence with `validation_interval_sec=0.1` and three required distinct frames, analysis accepts at 383.016s; both transition frames abstain without crop bounds; standard becomes pending at 384.584s, reaches 2/3 at 386.002s, and switches at 390.006s. This cadence is explicit diagnostic sampling. The default 0.25s cadence skips the saved 384.584s frame, leaving only two standard samples in this bounded evidence set; no default-cadence switch is claimed. The existing 386s user-standard discovery-prior case also remains rejected under the unchanged 0.75 confidence floor: best/runner-up scores are 0.699089/0.676799 (standard prior) and 0.673069/0.669039 (analysis prior). These are raw structural scores, not probabilities.

Cold-discovery ties were chiefly caused by support clipping: each feature was normalized by `0.60` and saturated at `1.0`, causing unrelated high-support candidates to tie. Raw support scoring removes that cap. A raw-score-only experiment then preferred a shortened false pair at 0.879, so the final correction also requires bilateral scale agreement and chooses near-duplicate border representatives relative to each prior. Distinct competing layouts still abstain. Supplementary dHash anchors remain diagnostics: expected-layout scores averaged 0.573 over the three analytical samples and 0.543 over the two standard samples, with substantial overlap and few/no scores reaching 0.75. They are not strong enough to gate acceptance.

The saved PH/MY checks show no regression among previously structurally supported frames: PH strict support passed 1/3 before and 2/3 after; MY passed 2/3 before and after, with zero old-pass/new-fail cases. PH at 344.344s now passes partial-occlusion validation (0.876462); PH 357.674s remains supported (0.944883), while PH 30.013s still rejects. MY 25141.183s and 25161.167s remain supported (0.976953/0.977682); MY 24838s still rejects for weak borders. This does not validate the regional slot/team mappings; frame-level old/new support evidence is in the [regional validation report](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/regional-validation.json).

The 386.002s cold-discovery replay confirms the tie mechanism on the identical saved frame. The v4 legacy-prior record had 12 candidates per side and best/runner-up scores of 1.0 / 1.0; the normalized feature scores had saturated. The new matcher returns 0.699089 / 0.676799 from the standard/legacy priors and 0.673069 / 0.669039 from the analysis prior, below the unchanged 0.75 minimum, and correctly abstains. The score and candidate evidence are in the [discovery score report](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/discovery-score-investigation.json). Synthetic positive discovery and genuinely ambiguous-pair regressions also pass; no unfamiliar real broadcast was promoted.

The five-file focused suite passed **107 tests** in 13.54s. Python compilation and `git diff --check` passed. Final Standards and Spec reviews found no remaining actionable issue; an earlier Spec review caught the reversed-slot alias case, which is now covered by a regression. Manual portrait coordinates, recognition, Hero Vision, galleries, roster assignment, chronology, gates, and historical v4 evidence were not changed. T2/T3 remain disabled. Cold discovery on a genuinely unfamiliar real broadcast, default-cadence switch completion, structural panel approval, and broader real non-draft rejection remain open.

Reproduce the bounded sequence from the repository root (no VOD decode):

```powershell
$runTag = Get-Date -Format 'yyyyMMdd-HHmmss'
python private\adaptive-layout-recognition-development\replay_registered_layout_transition.py `
  --output-dir "private\adaptive-layout-recognition-development\automatic-layout-robust-validation-replay-$runTag"
```

The script writes only a new evidence directory and refuses to overwrite it. The exact profile scores, source hashes, sequence outcomes, visual reference labels and diagnostic interval are in [the final-code 100 ms replay manifest](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/transition-sequence-final/transition-replay.json) and the [final-code default 250 ms replay manifest](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/transition-sequence-default-250ms-final/transition-replay.json); the profile comparison coordinates and hashes are in [the seven-frame manifest](../private/adaptive-layout-recognition-development/automatic-layout-robust-validation-20261209-v5/comparison-manifest.json).

## Final bounded layout validation — 2026-12-09

This follow-up validates one authorized MPL ID S18 Playoffs game (`MPLIDS18PL_R02-M001`, Game 1, VOD `m2ArfPQQa9Q`) through a contiguous seven-second source window. It uses the existing media-rights manifest and the production geometry sequence `capture_tracker()` → `CompletionTracker.validate_layout()` → `CompletionTracker.identity_crops()`, with a cold controller, no supplied profile schedule, default `0.25s` validation interval, and three distinct observations. The profile, media-rights, and development-manifest SHA256 values are recorded in the [run report](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/README.md). No application code, calibration coordinates, profile registry, recognition, assignment, or chronology code changed.

The decoder yielded 419 source frames from 381–388 VOD seconds; the controller evaluated 28 frames at approximately 250.25ms spacing. Analysis confirmed automatically at 381.514467s after observations at 381.013967, 381.264222, and 381.514467s (stability 1/3 → 2/3 → 3/3), 500.5ms after its first valid observation. It emitted ten crops only on the third valid observation. Analysis scores at 384.016967s were blue/red `0.966801/0.881510`. At 384.267222s the transition invalidated every registered profile and the controller emitted no crops. Standard became a candidate at 384.517467s (`0.949802/0.855820`), then abstained at 384.767722s and 385.268222s because red separator/directional evidence was weak. It confirmed after three distinct valid observations at 385.518467, 385.768722, and 386.018967s. On confirmation, standard scored `0.939596/0.860212`; mismatched analysis scored `0.636799/0.635410` and failed separator, border, and directional checks. Full per-sample profile scores, rejection reasons, stability counters, and crop-emission state are in [the score timeline](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/profile-score-timeline.csv) and [frame timeline](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/timeline.csv).

A separate 42-frame source-cadence capture brackets visible layout motion to `(384.133756, 384.150433]` and final standard settling to `(384.550833, 384.567522]`. The first evaluated rejection at 384.267222s gives 116.789–133.466ms transition-detection latency. Standard confirmation at 386.018967s gives 1.869–1.885s from motion onset, or 1.451–1.468s from final settling. The seven-second run took 12.901s wall time and 7.000s Python CPU, including evidence writes; metadata took 2.413s, decoder wait 6.286s, layout validation 1.458s, and source crop extraction 0.104s. Evaluated controller time was 9.753ms median, 17.084ms mean, 33.976ms p95, and 35.876ms maximum. Sampled Python working-set peak was 166,277,120 bytes; decoder child memory is not included. Eighteen valid evaluations emitted ten crops each. No rejected or awaiting-validation observation emitted crops, including from visible motion onset until standard confirmation.

The [ID structural review sheet](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/structural-review/id-structural-review-contact-sheet.jpg) shows all ten confirmed portrait rectangles plus proposed panel/grid outlines, physical numbering, and proposed side/key mapping. The [transition-boundary filmstrip](../private/adaptive-layout-recognition-development/final-bounded-layout-validation-20261209-v6/id-default-cadence-run3/structural-review/transition-boundary-filmstrip.jpg) and separately retained original frames show the motion interval. Use the `structural-review/` images; an earlier root `annotated/` rendering omitted structural outlines. Proposed team-side and physical-to-draft-slot mappings remain subject to owner approval.

Negative checks used three true non-draft frames from the same authorized ID game: a 10s stage/map-selection graphic and gameplay at 600s and 900s (the latter with a kill-banner overlay). All seven registered variants and all seven discovery priors rejected each; the cold controller emitted zero slots/crops. Five additional samples at 430, 450, 480, 500, and 540s retained draft panels with player/statistics content and are controls, not negatives. No full-screen caster/player, full-screen statistics, or broadcast-transition negative was obtained; the 0s seek returned no usable frame and was excluded. Details and source hashes are in [the negative assessment](../private/adaptive-layout-recognition-development/final-bounded-regional-negative-20261209-v2/reviewed-assessment.json) and [negative review sheet](../private/adaptive-layout-recognition-development/final-bounded-regional-negative-20261209-v2/non-draft-rejection-review.jpg).

PH and MY reuse the six original hash-verified frames and exactly match v5 acceptance: PH 2/3 and MY 2/3, with no previously accepted case regressing. PH temporary statistics and player-photo content remain inside the unchanged rectangles; MY statistics cards and a player photo likewise do not move the grid. PH 30.013s and MY 24838s continue to abstain on structural evidence. The [regional sheet](../private/adaptive-layout-recognition-development/final-bounded-regional-negative-20261209-v2/ph-my-structural-review.jpg) and each `{ph-*,my-*}/` folder preserve annotated review frames and original unannotated images. Portrait rectangles are confirmed; all structural mappings, team attribution, and chronology remain `NEEDS_OWNER_APPROVAL`/unverified. The proposed physical mapping is left blue cells L1→blue_pick1 through L5→blue_pick5 and right red cells R1→red_pick5 through R5→red_pick1 in both PH and MY. These are the current profile-key directions, not verified chronology or team assignment.

All visual artifacts are below 2 MB. The three ID evidence scripts and two regional/negative scripts compile; offline evidence assertions and `git diff --check` pass. The five focused layout/capture test modules pass **107 tests in 13.47s** using the repository Python 3.12 environment and existing user-site packages; no package was installed. No production code changed in this follow-up. Independent read-only Standards/Spec review found no actionable implementation issue and verified source/image hashes, controller assertions, timing, and crop-emission claims. It caught a PH red-key direction mismatch in the worker handoff; artifact mappings were checked, and the report now correctly records physical R1→`red_pick5` through R5→`red_pick1` for both PH and MY.

This is one successful analysis-to-standard transition in one game, not a reverse-transition or broader generalization claim. Intermittent weak structural evidence on standard frames still causes safe abstention and delays confirmation. Manual structural review is the next step; do not proceed to team assignment or chronology until that review is complete. T2/T3 remain disabled.

## Temporal recognition and team-assignment audit — 2026-12-09

### Observation-path audit

`CompletionTracker.observe()` retains source-resolution identity snapshots only for a stable, visually complete run and clears them for incomplete or unstable frames. `_sample_identity_frames()` uses the completion snapshot and at most two follow-up observations, separated by 0.5 seconds within 2.5 seconds, stopping on changed portraits or rejected geometry. The production path therefore does not generally retain earlier draft portraits for later completion recognition. Hero Vision already aggregates supplied usable samples per slot by median gallery similarity, excludes native-OOD-rejected samples, and feeds the unchanged five-hero assignment solver. No solver or threshold change was indicated.

### Saved-frame results

The replay used the three existing authorized game identities and decoded zero VOD frames. ID used the current automatic production layout path through 28 distinct saved frames, emitting ten crops on 18 frames across the analysis-to-standard transition. PH and MY use their existing manually selected regional profiles; these were not automatic-layout results.

| Region | Prior single-snapshot candidates | Saved-frame candidates | Best complete-team result | Remaining assignment state |
| --- | ---: | ---: | --- | --- |
| ID | 4 | 5: Paquito, Carmilla, Valentina, Kimmy, Suyou | Neither team accepted | Blue and Red both have tied best/runner-up scores; missing usable crops leave zero margin. |
| PH | 8 | 9, including Suyou at 341.775s and 357.674s | Blue accepted on the 357.674s frame, margin 0.0845; pooled diagnostic margin 0.0790 | Red has four usable identities. Its diagnostic best/runner-up margin is 0.0498, but Luo Yi has no usable portrait sample, so Red remains rejected. The solver's Luo Yi assignment to the missing slot is roster completion, not visual identity evidence. |
| MY | 6 | 8, including Hilda and Esmeralda at 25161.167s | Blue accepted on the 25161.167s frame, margin 0.0874 | Red has three usable identities and two missing slots; its best/runner-up scores tie at 0.5977 and the margin is zero. Hirara is rejected by native OOD and the other missing slot shows a player photo. |

The full per-slot score matrices and best/runner-up permutations are in [`saved-temporal-replay.json`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/saved-temporal-replay.json). A missing score row can still receive a name in a diagnostic permutation because the solver enumerates roster bijections. That name is unsupported elimination and is not accepted as an identity. The pooled diagnostic was not marked compatible with a single draft state: sparse frames do not establish the absence of previews or player swaps. No identity was converted into a committed pick.

### Hirara coverage and provenance

The expanded gallery release remains `cdef30719ea6c1de9264d3606c72c3e612ab07a604f44275c684138c5eb57dd7`. Its two Hirara assets are a default portrait (`8c05f9c3…fa25b`) and default splash (`9c0b6c05…73838`); both have `mapping_status=unmapped` and `canonical_hero_id=null`. Neither is broadcast-specific. The pack as a whole has 27 broadcast-skin references with missing game/match/region lineage. The pinned Hero Vision revision `a85ba8a05ccdbdb2d35b2de0ed1dc1b1c59d8b8f` has 136 labels and no Hirara label. On the user-confirmed crop, the native classifier has low-confidence, low-margin, low-prototype, low-gallery-similarity and high-entropy rejection reasons; gallery cosine 0.854 is diagnostic only because the native OOD gate runs first.

There is no active global numeric hero registry in this extraction path: `all_hero_stats.json` is keyed by names, and `match_hero_name()` matches against the roster names supplied for that game. The [community Hirara entry](https://mobile-legends.fandom.com/wiki/Hirara) and [hero data table](https://mobile-legends.fandom.com/wiki/Module:Hero/data) identify hero number 133 and game-file ID 1331; the [MLBBDex API documentation](https://mlbbdex.com/es/api-doc) attributes its hero data to that wiki. Existing pack `canonical_hero_id` values follow the hero-number convention. A versioned correction receipt now maps the two hashed Hirara assets to `canonical_hero_id=133`, with community-source attribution, while leaving the historical gallery release unchanged. The local roster name can resolve as `Hirara`, but neither that string nor a reference embedding adds the missing native classifier class. A gallery-only fallback would need independent calibration against unknown and non-hero crops before use; no fallback, OOD bypass or model update was introduced. See [`hirara-mapping-audit.json`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/hirara-mapping-audit.json).

### Bounded follow-up and artifacts

Three fixed windows were attempted at two-second sampling, each capped at 30 seconds: ID 390–420s, PH 358–388s and MY 25115–25141s. The existing hash-verified rights manifest and exact video/channel mapping covered all three. Each fresh stream request returned HTTP 403 before the first decoded frame (zero output bytes). Per-region preflight and redacted decoder receipts are preserved in [`bounded-id`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/bounded-id/), [`bounded-ph`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/bounded-ph/) and [`bounded-my`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/bounded-my/). No access workaround or full-game scan was attempted.

Saved-frame scoring took 24.55 seconds, with 342 forward calls, 260 exact query-cache hits and 932 reference-cache hits, excluding model initialization and VOD decoding. The [`observation timeline`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/observation-timeline.csv) and ten-slot [`ID`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/id-best-and-rejected.jpg), [`PH`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/ph-best-and-rejected.jpg) and [`MY`](../private/adaptive-layout-recognition-development/temporal-recognition-20261210-v1/my-best-and-rejected.jpg) sheets show best crops, rejection examples, timestamps, alternatives, margins and assignment status; each is under 200 KB. No production file, calibrated rectangle, recognition threshold, OOD rule, roster solver, commitment rule or chronology behavior changed. Focused regression tests passed (73); the replay and rendering scripts compile, and saved-result invariants passed. All ten identities and complete-team targets remain unmet. Stop before chronology pending accessible evidence and manual identity review.

## MPL ID crop recalibration and Hirara support — 2026-12-10

### ID portrait interiors

Saved authorized 1280×720 frames show that the red-side structural grid remains aligned while player-photo replacement artwork spreads horizontally into the nominal red portrait cells. The old R1/R2/R3 crops therefore included adjacent content. Source scaling and mirrored key mapping were ruled out; the diagnostic crop pixels match `CompletionTracker.identity_crops()`. The development-only standard and analysis profile corrections narrow/shift the affected red boxes and lightly inset the blue boxes. Structural grid coordinates and PH/MY profile data are unchanged. Exact rectangles, hashes, before/after overlays, all ten raw/preprocessed crops, and score/rejection records are in the [recalibration report](../private/adaptive-layout-recognition-development/id-crop-recalibration-20261210-v1/README.md).

The corrected config replays the same 28 distinct saved ID frames through the production controller at 250 ms: profile IDs and three-observation confirmations are unchanged, 18 frames emit crops, and transition samples emit none. Usable ID identities rise 5/10→6/10; Atlas becomes usable in 12 frames, Kimmy in 18 versus 12, while Suyou stays at 18. These are recognition observations, not labeled accuracy; neither team is complete. The run took 30.60 s and used 396 forwards/1,260 reference-cache hits; memory was not sampled, and old/new timing is confounded by cold-cache order. Corrected dimensions remain proposed pending owner review; no full VOD was decoded.

### Hirara identity metadata and model support

A separately versioned metadata release maps the two verified Hirara assets to canonical hero number 133, not game-file ID 1331. It preserves all image bytes and the historical image release ID. Future gallery builds now report heroes whose assets have noncanonical or missing/invalid IDs in both the builder result and provenance; metadata releases recompute this list. See the [Hirara report](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/README.md).

The pinned current model lacks Hirara and `score_team()` returns zero usable score with all five native OOD reasons; gallery cosine 0.854 is diagnostic only. A newer diagnostic model predicts Hirara on the two same-game user-confirmed crops but has no calibrated rejection contract and returns hero argmax on 9/73 nonheroes. Its 73/77 label agreement is below the current expanded gallery's 75/77; all 77 labels are exposed or unknown-exposure development material, not independent evaluation. The original 30-exposed/120-unknown manifest is preserved. No fallback, threshold, active model, roster, commitment, or chronology change was made.

### Checks and remaining work

Focused combined suite: 172 passed in 15.07 s, including the private pinned-model regression. Scoped Ruff, compilation, metadata-release validation, regional replay assertions, and diff checks passed. PH/MY profile values remain unchanged. Scoped Standards/Spec review found no actionable issues; the already-dirty shared worktree prevents a clean fixed-base review of surrounding changes. Peak memory was not sampled for either inference replay. Keep the current OOD abstention. Await owner review of ID portrait dimensions and Hirara evidence before full-game extraction or chronology.

### PH/MY saved-frame compatibility replay — 2026-12-10

To close the regional regression check, five PH and three MY saved authorized full frames were reprocessed through the current `capture_tracker()`/`identity_crops()`, Hero Vision, and team-assignment path. Existing registered regional profiles were explicitly selected (`automatic_layout=false`). Their profile objects are unchanged in the corrected config. All eight source hashes match the prior baseline; all 80 raw crops and 80 preprocessed model tensors match byte-for-byte, as do every individual observation/OOD exclusion and all 16 team decisions. PH remains 9/10 with Blue accepted at 357.673989s (margin 0.0845); MY remains 8/10 with Blue accepted at 25161.166667s (margin 0.0874); both Red sides remain incomplete. This is bounded saved-frame compatibility, not fully automatic or full-game validation. Runtime was 9.648s excluding model initialization (140 forwards; preprocessing 2.664s; inference 4.397s); peak memory was not sampled. Details, 80-row timeline, all crops, and two sub-212KB sheets are in the [regional replay report](../private/adaptive-layout-recognition-development/regional-regression-20261210-v1/README.md).

### Two saved MY gallery-top1 misses — 2026-12-10

The exact MY Blue B4/B5 query crops at 25141.183s are 96×128 and contain large 9.3%/65.9% BAN/PICK RATE cards covering much of the hero artwork. The preserved Bheau labels remain unchanged; original exposure is unknown. Current expanded-gallery top1 is Roger for the crop labeled Hilda (0.805544 vs Hilda 0.801416; 0.004128 margin) and Clint for the crop labeled Esmeralda (0.846904; target Esmeralda reference 0.696439). Current native top1s are Hilda 0.185536 and Clint 0.243684. Both observations are rejected by all five native OOD checks, so these are diagnostic ranking errors, not accepted wrong identities. The wrong nearest references are default landscape splashes; the target references are default portraits. That format difference is a possible contributor, not a proven cause. The actual input visibly lacks unobscured hero evidence; the same slots 19.984s later expose Hilda/Esmeralda and accept under the unchanged gate. No inference or retuning was performed. Original exposure and source/prediction/reference hashes are preserved in the [failure review](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/my-miss-review/README.md); its [compact sheet](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/my-miss-review/my-overlay-misses.jpg) is 130,921 bytes.

## Owner correction — MPL ID draft-state portrait geometry and Hirara identity — 2026-12-12

### Corrected crop interpretation

The project owner confirms that the original manually calibrated standard and analysis portrait rectangles are correct for a completed draft with all ten heroes present. The narrower rectangles in the 2026-12-10 recalibration are useful only as development evidence on the reviewed incomplete-draft frames, where selected hero artwork is compressed by the broadcast presentation and can expose neighboring artwork inside the original fixed crops. They are not approved as permanent profile replacements. This owner correction supersedes the earlier pending-promotion framing; neither calibration was edited in this follow-up.

Treat broadcast layout and portrait-cell geometry as separate variables. The production `CompletionTracker.identity_crops()` currently takes the selected profile's fixed `self.bounds` and maps those rectangles from the analysis frame to source pixels. It has no draft-state-conditioned cell-boundary step. Standard/analysis profile selection and switching remain unchanged. The two recalibration frames at 381.514467s (analysis) and 387.770722s (standard) are incomplete states per owner review, not completed-draft ground truth. Their old/new overlays show the original rectangles in red and narrower diagnostic interiors in green.

### Existing visual coverage and limits

The saved evidence gives sparse examples at 60.010s (standard), 272.072s and 285.352s (analysis), 380.000s (manual analysis profile), 381.514467s (analysis), and 387.770722s (standard). The 60.010s sheet shows placeholder/emblem content; the 272.072s and 285.352s sheets show partial draft artwork; the 380.000s crop sheet is explicitly single-frame and not commitment evidence. The late sheets show six hero artworks plus logos and a player photo. No retained frame is verified as a completed ten-hero state, and the saved set does not cover all seven pick batches or isolate a nine-hero state. These appearances do not establish selected counts, pick commitment, or chronology.

Visual references: [60.010s](../private/adaptive-layout-recognition-development/hero-vision-saved-frame-contact-sheets-20261208-v1/ID_MPLIDS18PL_R02-M001_60.010s.png), [272.072s](../private/adaptive-layout-recognition-development/hero-vision-saved-frame-contact-sheets-20261208-v1/ID_MPLIDS18PL_R02-M001_272.072s.png), [285.352s](../private/adaptive-layout-recognition-development/hero-vision-saved-frame-contact-sheets-20261208-v1/ID_MPLIDS18PL_R02-M001_285.352s.png), [380.000s crop sheet](../private/adaptive-layout-recognition-development/pilot-timeline-crop-sheets-20261208-v3/id_near_completion/crop_predictions.png), [381.514467s analysis overlay](../private/adaptive-layout-recognition-development/id-crop-recalibration-20261210-v1/evidence/analysis/old-new-full-frame.jpg), and [387.770722s standard overlay](../private/adaptive-layout-recognition-development/id-crop-recalibration-20261210-v1/evidence/standard/old-new-full-frame.jpg). The earlier 403 source restriction was not retried or bypassed; no VOD was decoded for this follow-up.

The current saved evidence cannot determine whether visible cell changes track per-side hero count, the active selection, an animation, an overlay, or another broadcast state. Collecting image borders and artwork edges across the canonical batches (`B1`, `{R1,R2}`, `{B2,B3}`, `R3`, `R4`, `{B4,B5}`, `R5`) requires stage-verified frames, not inferred screen-slot order. Next evidence must include already-authorized full-resolution frames for each batch boundary and both nine-hero and completed ten-hero states, with timestamp and source provenance. Until then, preserve the original completed-draft calibration and the narrower incomplete-frame diagnostics as separate evidence; do not select or promote a dynamic geometry method.

### Owner-confirmed Hirara identities

The owner visually confirms both supplied MY broadcast query crops as Hirara. The append-only [owner confirmation receipt](../private/adaptive-layout-recognition-development/hirara-support-20261210-v1/owner-confirmation-20261212.json) binds that identity-only confirmation to the two crop hashes and existing provenance. Their original exposure values remain `unknown`; the derived prior-prediction exposure field remains as recorded and does not establish independence. The confirmation does not establish model accuracy or approve V2. The pinned model's OOD rejection, thresholds, gallery, and active engine are unchanged.

No code, profile coordinates, PH/MY calibration, recognition threshold, V2 activation, roster assignment, commitment, chronology, or T2/T3 state changed. No tests or VOD scans were run.

## Development phase close-out — 2026-12-12

The owner considers the current automatic standard/analysis layout detection and switching sufficient to proceed. The bounded default-cadence replay is recorded above; manual calibration remains the fallback for unsupported geometry. Keep display-layout classification separate from portrait-cell geometry. The original MPL ID standard and analysis portrait coordinates remain the completed ten-hero calibration. The narrower rectangles remain incomplete-draft diagnostic evidence only; do not promote them or add one profile per intermediate draft state. A future dynamic-cell investigation should use authorized, stage-verified captures and remain a separate concern from standard/analysis switching. The existing interpolation issue [#117](https://github.com/DJsudartha/ml2/issues/117) covers calibration usability, not state-dependent broadcast cell sizes.

The confirmed default mapping is Blue left-to-right (`B1`–`B5`) and Red right-to-left (`R1`–`R5`); registered profiles can override it. This mapping identifies logical slot names, not hero commitment, lock time, or a verified chronological order.

Keep the pinned Hero Vision model and expanded MLBBDex gallery as the development primary for targeted validation. The reported recognition results are promising diagnostics, not production accuracy. Existing identity thresholds and native OOD rejection remain in force. Both reviewed Hirara query crops are owner-confirmed identity examples, and the versioned canonical mapping is preserved; automatic Hirara recognition remains unresolved. The V2 model and gallery-only fallback remain experimental and inactive.

### Next phase: nine-hero snapshot investigation

The owner confirms the current professional-draft convention that players cannot swap heroes before all ten have been selected; the broadcast may rearrange them after completion. This is a project design assumption for the next phase, not a validated extractor result. Investigate a small set of usable frames after B4/B5 commitment and before R5 commitment, recognize the nine heroes by logical slots, and identify R5 only from final-selection or independently verified completed-roster evidence. Reconstruct `B1 → {R1,R2} → {B2,B3} → R3 → R4 → {B4,B5} → R5`; preserve unordered membership within paired batches. Do not infer commitment from recognition or roster consistency alone.

This phase is closed for development pending PR review. Complete seven-batch extraction is unvalidated; the nine-hero strategy is not implemented; Hirara recognition remains unresolved; dynamic intermediate-state geometry is not established. T2/T3 remain disabled, no protected evaluation result was produced, and the 30-game cohort was not expanded. Saved media, crop evidence, manifests and model/gallery artifacts remain in the local private evidence tree and are excluded from the PR.

### Follow-up issues

- [#120 — Prototype authorized nine-hero snapshot extraction](https://github.com/DJsudartha/ml2/issues/120)
- [#121 — Diagnose authorized VOD acquisition failures without bypassing source controls](https://github.com/DJsudartha/ml2/issues/121)
- [#122 — Investigate Hirara OOD rejection and unmapped new heroes](https://github.com/DJsudartha/ml2/issues/122)
- [#123 — Measure MPL ID portrait-cell geometry across draft stages](https://github.com/DJsudartha/ml2/issues/123) (blocked pending stage-verified authorized frames)
- [#124 — Validate Hero Vision across bounded MPL ID, PH, and MY development crops](https://github.com/DJsudartha/ml2/issues/124)
- [#125 — Validate full-game team assignment and seven-batch chronology](https://github.com/DJsudartha/ml2/issues/125) (blocked by #120 and #124)

## Nine-hero snapshot POC continuation — 2026-12-13

The owner reviewed MPL PH W8_0004 G1 and confirms all seven reconstructed batches accurate: Atlas; {Aulus, Valentina}; {Eudora, Paquito}; Carmilla; Lukas; {Khufra, Harley}; Alice. Record this as owner-confirmed development chronology, not automatic lock-event verification. The historical pinned Hero Vision one-frame result remains 9/9 visible identity agreements at 405.0046s, with the R5 player photo rejected; its original full frame was deleted under the recorded retention disposition. Crop and recognition sheets remain available.

The new bounded snapshot prototype and synthetic public-seam regressions are in the isolated nine-hero worktree. The initial focused run passed 19 tests; a later baseline revision passed 22 tests with scoped Ruff. Four bounded ID scans yielded no eligible candidate; R03-M001 G1 decoded 840 frames from a 420-second window and had zero eligible candidates. MY W8_0004 G1 has two preserved source frames 6.667s apart with nine visible portraits and an R5 PICKING player card. This is a visual candidate only: no tracker-confirmed nine lock events, no current Hero Vision inference, and no independent final-roster attestation. The pinned model files are absent locally.

No extra VOD access was attempted, including the MY HTTP 403 sources. T2/T3, model, thresholds, and cohort boundaries are unchanged. See [the 2026-12-13 POC results](nine-hero-snapshot-poc-results-20261213.md), the retained [PH review sheets](../private/nine-hero-snapshot-poc-20261212-v1/ph-w8-0004-g1-crop-evidence-v1/recognition-v1/ph-405-recognition-review.jpg), and the [MY saved-frame review](../private/adaptive-layout-recognition-development/nine-hero-snapshot-poc-20261213-v4/my-w8-0004-g1-t14113.233-saved-review/snapshot-review.json).

### Nine-hero POC review follow-up — 2026-12-13

The prototype now restricts its public frame-manifest CLI to explicitly synthetic-only input. The production tracker reports portrait-content semantics as unknown; provisional candidates must still pass all nine existing roster-constrained identity/OOD gates before they can be called recognized. This preserves safe rejection behavior but does not add an independent visual obstruction classifier. Candidate full frames are temporary; only the selected source-resolution frame and its review crops persist. Recognition reports bind model-file hashes, model revision/signature, preprocessing and gallery release hashes, and timing fields include metadata, verification, decode, tracker, selection, engine and memory measurements. Focused tests now pass 22 cases and scoped Ruff passes. The full report records that no new inference or VOD access occurred and that ID/MY evidence remains blocked.

An existing MY W8_0006 G1 saved-frame diagnostic at 2247.733333s adds a stronger identity-only alternative: the prior pinned Hero Vision run returned five Blue and four Red slot candidates and generated Harith by roster difference, while the red-side five-slot gate declined because the R5 player-photo crop had no usable portrait. Its R5 state and commitment are unknown, so it remains nonqualifying. The source VOD stays on the existing no-retry 403 list; the historical diagnostic was not rerun. Annotated frame, crop sheet, model-input sheet and hash-bound JSON remain in the adaptive-layout worktree's `private/nine-hero-snapshot-poc-20261213-v2/my-w8-0006-g1-t2247p733/` directory.

### Nine-hero streaming/report correction — 2026-12-13

The scan now checks each stable pair during the bounded fixed-2-fps decode and can stop after the first accepted nine-identity result; adaptive sampling remains unimplemented. Reports save source crops and exact Hero Vision preprocessing previews with hashes, and emit explicit unresolved slots and seven batches when no identity result is accepted. The focused suite passed 23 tests and scoped Ruff passed; tools were installed only into a temporary target. Public synthetic CLI checks passed eligible-frame selection, artifact hashes, obstruction abstention, unresolved output, and blocked-source preflight; public reconstruction passed a synthetic singleton R5 difference and seven batches. No VOD or model access was performed. Independent review found no hard Standards violation; adaptive sampling and exact metadata failure classification/retry remain open.


## VOD metadata diagnosis — 2026-12-13 (#121)

### Root cause and limits of historical evidence

`complete_draft_vod.video_info()` previously used `subprocess.run(..., check=True)` and collapsed subprocess errors and malformed JSON into the same `RuntimeError("Video metadata unavailable within timeout")`. It discarded yt-dlp stderr, stdout, HTTP status and dependency errors. This explains why the four recent receipts cannot identify their underlying causes: all contain `video_metadata_unavailable`, `http_status: null`, and no downloader message. They cannot now be retrospectively classified.

A no-network local reproduction using the POC Python environment confirmed that `yt_dlp` is absent there and the previous adapter surfaced the same generic error for `No module named yt_dlp`. This is an environment/configuration hazard, but it is not established as the cause of the four earlier runs: those attempts explicitly supplied the existing user-site yt-dlp package.

### Dependency and authorization inventory

The POC virtual environment has no yt-dlp package. The existing Python 3.12 user-site package is yt-dlp 2026.03.17. Upstream published yt-dlp 2026.12.12 on 2026-12-13; upstream also notes that stable releases can become stale when sites change. This makes version compatibility a plausible but unproven risk; no dependency was installed or updated.

No local VOD media file or yt-dlp media cache was found in the POC/adaptive worktrees or the authorized cohort artifact directory. R02-M002 G1 (`MPLIDS18PL_R02-M002.json::series1::game1::1`, video `4ahAkF7nJi8`) is a different cohort source from the four failed URLs. Its 2026-12-03 metadata receipt identified the official MPL Indonesia channel and a 1,965-second per-game VOD. The existing `media-rights-development-v1.json` covers that channel and cohort, permits review-crop extraction, and prohibits retaining the complete VOD.

### One current no-retry attempt

The updated public scanner was invoked once for R02-M002 G1 with `--ignore-config`, `--retries 0`, and `--extractor-retries 0`. It stopped at `video_metadata_access` with safe category `network_failure`, `http_status: null`, and zero retries; no frame was decoded. The raw child-process message was not persisted, so a more specific DNS/TLS/connection/timeout cause cannot be recovered without retrying the source. No other blocked URL was retried. Receipt: [`nine-hero-snapshot-failure.json`](C:/Users/djsud/.codex/visualizations/2026/12/05/01a244ca-cd73-7923-964e-6bcc199bdc6a/issue121-id-r02-m002-20261213-v1/run/nine-hero-snapshot-failure.json).

### Local recognition inputs and remaining blocker

The pinned Hero Vision files were found in the existing private model cache and each of the three model-file hashes matches the code-pinned revision. The expanded gallery and Hirara mapping-corrected manifest validate against the same image release. The active scan Python environment lacks `onnxruntime`, however, so no inference can run there. The scanner now reports this as a recognition-runtime blocker and preserves geometry review as unresolved rather than accepting identities. This did not affect the failed VOD attempt because metadata acquisition failed before decoding.

### Changes and checks

The adapter now emits safe categories for HTTP status, rate limiting, unavailable videos, network failures, extractor failures, missing yt-dlp, timeouts and invalid metadata JSON. New receipts record status and retry count where known, redact downloader output, and the scanner sets both yt-dlp retry flags to zero. The CLI explicitly ignores ambient yt-dlp configuration. The scanner uses the module-level pinned Hero Vision file registry and handles a missing local inference runtime without crashing.

The approved fake-runner CLI matrix covers 429, 403, private/removed video, 404, other HTTP errors, DNS/network failure, missing dependency and invalid JSON; it checks redaction and zero retries. A synthetic preflight regression covers the module-level model registry and absent ONNX Runtime. Focused suite: 40 passed. Scoped Ruff and `git diff --check` passed. No Hero Vision model, gallery, thresholds, layouts, crop coordinates, PH/MY evidence, T2/T3 settings or cohort scope changed.

### Footage request

Current acquisition remains blocked at metadata access. To continue on the specific alternative above, provide an authorized local clip for **MPLIDS18PL_R02-M002 G1** ([official VOD](https://www.youtube.com/watch?v=4ahAkF7nJi8)) covering the complete draft from the first draft-panel appearance through R5 lock and the immediate post-draft transition. The saved evidence contains no valid timestamps for this game, so a narrower numeric clip interval would be invented. Preserve the original VOD-time offset and include a few seconds around each layout transition. No full VOD file is needed.
