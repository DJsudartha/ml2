# Nine-hero snapshot POC results — 2026-12-13

Status: one owner-confirmed PH reconstruction; ID and MY remain unverified. Continue bounded development only. Do not expand the 30-game cohort.

## Baseline and safeguards

The POC branch is feat/nine-hero-snapshot-poc, isolated from the adaptive-layout worktree and based on PR #126 commit 17a10fd471a93f1e27da27560e4f2069466abecb. PR #126 remains open and unmerged. Its latest pull-request workflow run, 48930107431, completed successfully. No merge was performed.

The POC adds a bounded snapshot selector, reuse of the existing capture tracker and registered profiles, source-resolution crops, the current recognition-engine interface, roster-constrained identity checks, R5 set difference, seven-batch reconstruction, and a report-writing CLI. It does not change production capture behavior. Tests use the user-approved public CLI and reconstruction seams with synthetic frames and scores.

T2/T3 remain disabled. The cohort was not expanded. No protected evaluation, model training, V2 activation, threshold changes, gallery changes, or new VOD access attempts occurred. The MY video ID 8nwbWWiMqjM remains on the no-retry HTTP 403 list.

## Regional results

### MPL Philippines — owner-confirmed development result

Game: MPLPHS18W8_0004 G1, TNC Pro Team vs Team Falcons PH, VOD 6CCi0RTJRzo. The historical bounded crop review used frames at 405.0046s and 410.0096s. The pinned Hero Vision expanded gallery diagnostic at 405.0046s accepted nine visible identities against the official final team compositions and rejected the R5 player-photo crop as hero_vision_empty_or_unknown_class. R5 Alice was derived from the remaining TNC roster member.

The owner reviewed the reconstructed order on 2026-12-13 and confirmed it as accurate. Record this as owner-confirmed batch accuracy, not automatically verified chronology or an independent blinded evaluation. The historical inference was not rerun in this continuation. Its score record is: Atlas 0.963; Eudora 0.9985; Paquito 0.9925; Khufra 0.9933; Harley 0.9962; Aulus 0.997697; Valentina 0.993799; Carmilla 0.99732; Lukas 0.998446. The R5 player photo was rejected. Historical red-side team margin was 0.039798; no gate was changed.

| Batch | Owner-confirmed picks |
| --- | --- |
| 1 | Atlas |
| 2 | Aulus, Valentina |
| 3 | Eudora, Paquito |
| 4 | Carmilla |
| 5 | Lukas |
| 6 | Khufra, Harley |
| 7 | Alice |

The paired batches are unordered internally. The official final-composition page provides roster membership, not chronological labels. The owner’s confirmation supplies the development chronology label for this game. This does not show the automated lock-event tracker independently verified all nine commitments.

The historical model pass took 1,345.616 ms for one frame (439.113 ms preprocessing, 843.237 ms inference, 29 forward calls, 10 reference-cache hits, 0 query-cache hits). Full-game runtime and frame decoding cost were not measured. The original full frame was deleted under the earlier retention record; crop and model-input sheets remain. Reviewer independence outside the 150-crop benchmark is unknown.

Review files:
- Crop contact sheet: private/nine-hero-snapshot-poc-20261212-v1/ph-w8-0004-g1-crop-evidence-v1/ph-w8-0004-g1-crops-contact.jpg
- Recognition results and scores: private/nine-hero-snapshot-poc-20261212-v1/ph-w8-0004-g1-crop-evidence-v1/recognition-v1/ph-405-recognition-review.jpg
- Raw model inputs: private/nine-hero-snapshot-poc-20261212-v1/ph-w8-0004-g1-crop-evidence-v1/recognition-v1/ph-405-raw-model-inputs.jpg
- Machine-readable prior report: private/nine-hero-snapshot-poc-20261212-v1/nine-hero-snapshot-poc-report-v1.json

The full-frame hashes and deletion are recorded in private/nine-hero-snapshot-poc-20261212-v1/full-frame-retention-v1.json. No original full-frame screenshot is currently retained for display.

### MPL Indonesia — no eligible snapshot found in bounded evidence

Four source-matched, supported-roster games were inspected in bounded 60–480s windows using previously authorized development sources: R01-M002 G1 (vzZZ7w5JkIc), R02-M003 G1 (byJ-SMIAPQU), R03-M001 G1 (DBSsEQuMVro), and R04-M001 G1 (crq0r1vEtPg). Each ended with zero eligible snapshot candidates. Maximum observed valid lock-event counts were 2, 2, 2, and 4 respectively; none supplied the nine required distinct lock events together with verified-uncommitted R5 evidence.

R03-M001 G1 was automatically processed at 2 fps over the 420-second bounded window: 840 frames decoded, zero eligible candidates. Recorded scan time was 50.139s: 21.550s decoder wait, 28.067s layout detection, and 0.226s candidate analysis. Peak RSS was 81.6 MB for the process and 156.4 MB for the process tree. The other three scan runtime totals are unavailable in the retained summary and are not estimated.

The saved 352s R03 review shows only seven hero portraits, player-photo replacements in Blue B4/B5, and an R5 logo placeholder. It is not a valid nine-hero frame. The original completed-draft calibration was not changed.

Existing ID cohort inventory (per-game authorization coverage was verified in the 2026-12-12 audit; current labels remain development-only):

| Game | Video | Saved diagnostic coverage | Current evidence / blocker |
| --- | --- | --- | --- |
| R01-M001 G1 | DVwnJlLAVYQ | 15 frames, 60.010–286.353s | Six artwork cells/four logos; incomplete; source lineage unresolved |
| R01-M002 G1 | vzZZ7w5JkIc | 15 frames, 60.010–280.764s; bounded scan to 480s | Analysis/presenter content; zero eligible snapshot |
| R02-M001 G1 | m2ArfPQQa9Q | 17 frames, 60.010–285.352s | Prior HTTP 403; no retry |
| R02-M002 G1 | 4ahAkF7nJi8 | None | No retained stage window; unsupported Hirara in roster |
| R02-M003 G1 | byJ-SMIAPQU | None; bounded scan to 480s | Zero eligible snapshot |
| R03-M001 G1 | DBSsEQuMVro | None; bounded scan to 480s | Zero eligible snapshot; 840-frame scan above |
| R03-M002 G1 | exGcQ1kgjPw | None | No retained stage window; unsupported Hirara in roster |
| R04-M001 G1 | crq0r1vEtPg | None; bounded scan to 480s | Zero eligible snapshot |
| R01-M001 G4 | K_mbhYDC85I | None | No late-stage evidence; source lineage unresolved |
| R03-M001 G4 | SVad0ErQeGI | None | No supported exact roster/VOD join for this pilot |

The earlier R02-M001 403 remains respected. Two games have unresolved source lineage, and games with unsupported Hirara were not used to force identity assignment.

### MPL Malaysia — visual candidate only; recognition and commitment not verified

Game: MPLMYS18W8_0004 G1, AC Esports vs Team Rey, existing authorized local samples at 14106.566667s and 14113.233333s, 6.666666s apart. The latter 1280×720 frame shows nine portrait artworks and an R5 player portrait with a PICKING overlay. The same nine hero artworks persist in both saved frames. The unchanged owner-reviewed profile mpl_my_s18_dev_v2 and owner-confirmed Blue-left-to-right/Red-right-to-left mapping were used for crop placement.

The earlier snapshot-review JSON lists a manual proposal of Blue Freya, Kalea, Suyou, Kimmy, Paquito and Red Esmeralda, Nolan, Zetian, Gatotkaca, with Chou as a roster-set-difference proposal. This is not model output. Inspection of the retained frame shows the labels under the cells are player tags, not hero-name labels; the listed identities, especially Blue B4, remain unverified manual hypotheses and must not be counted as accepted recognition. The final roster has not been independently attested for this use. The UI and two saved frames are consistent with an active R5 selection, but the tracker did not verify nine distinct prior lock events. Therefore this is not a strict eligible snapshot and no seven-batch result is accepted for MY. The historical JSON wording that calls the labels hero names is not relied on.

The current workspace lacks the pinned Hero Vision files hero_student.onnx, hero_student_db.npz, and hero_student_labels.json. No model inference was run on these crops. No VOD request was made; 8nwbWWiMqjM remains blocked after HTTP 403.

Review files:
- Original 1280×720 frames: C:/Users/djsud/OneDrive/Documents/GitHub/mlbb-draft-website/private/t2_t3_reset_epoch_20261204/pipeline-diagnostics-10-games-v1/diagnostics/my/MPLMYS18W8_0004.json_series1_game1_1_3b8718e1e40155fd/t_14106.566667000/original.png and C:/Users/djsud/OneDrive/Documents/GitHub/mlbb-draft-website/private/t2_t3_reset_epoch_20261204/pipeline-diagnostics-10-games-v1/diagnostics/my/MPLMYS18W8_0004.json_series1_game1_1_3b8718e1e40155fd/t_14113.233333000/original.png
- Annotated later frame: C:/Users/djsud/.codex/worktrees/ml2-adaptive-layout-recognition/mlbb-draft-website/private/adaptive-layout-recognition-development/nine-hero-snapshot-poc-20261213-v4/my-w8-0004-g1-t14113.233-saved-review/frame_14113.233_annotated.jpg
- Two-frame comparison: same directory, two_frame_pre_r5_stability.jpg
- Ten-slot source-resolution crop sheet: same directory, ten_slot_crop_sheet.jpg
- Crop/identity/mapping provenance and limitations: same directory, snapshot-review.json

All generated MY review images are below 300 KB; original saved frames are preserved separately.

Alternative existing-game check: MPLMYS18W8_0006 G1 was reviewed from already-saved authorized frames at 2247.733333s; its source video remains on the no-retry HTTP 403 list. The historical `hero_vision_expanded_v1` diagnostic produced five Blue slot candidates (Nolan, Aulus, Valentina, Lukas, Gatotkaca) and four Red candidates (Zhuxin, Atlas, Suyou, Arlott); the R5 cell was a player-photo replacement with no usable portrait sample. Harith was generated by the final-roster set-difference code, but the frame has no verified lock-event or pre-R5 evidence, so that is not a qualifying R5 or a successful snapshot. The diagnostic status is identity-only; there are no independent per-slot labels for this game. Its recorded Red team margin was 0.0443, but the overall Red five-slot assignment declined because R5 had no usable sample. The recorded inference-plus-assignment time was 1298.103ms (model load 716.093ms shared). This prior output used Hero Vision revision `a85ba8a05ccdbdb2d35b2de0ed1dc1b1c59d8b8f`, preprocessing `hero-vision-pil-rgb-224-imagenet-v1:aspect_preserving_pad`, artifact signature `bacff5db6511c5f41ce58175933f4e814a7ddf8529db39adf71b2842ffa44215`, and gallery release `cdef30719ea6c1de9264d3606c72c3e612ab07a604f44275c684138c5eb57dd7`. It was not rerun in this continuation because the pinned local model assets are absent.

Additional MY W8_0006 review artifacts are in the adaptive-layout worktree: `C:\Users\djsud\.codex\worktrees\ml2-adaptive-layout-recognition\mlbb-draft-website\private\nine-hero-snapshot-poc-20261213-v2\my-w8-0006-g1-t2247p733\annotated-frame.jpg`, `all-ten-raw-crops.jpg`, `nine-model-inputs-with-results.jpg`, and `identity-diagnostic.json`. Each contact sheet is below 210 KB; the diagnostic binds the source frame SHA-256 and model/gallery release metadata.

Existing MY cohort inventory:

| Game | Video | Saved diagnostic coverage | Current evidence / blocker |
| --- | --- | --- | --- |
| W8_0007 G1 | xz9CL6vGkUo | None | Exact segment verification missing; source blocked by prior 403 |
| W8_0007 G2 | xz9CL6vGkUo | None | Exact segment verification missing; source blocked by prior 403 |
| W8_0006 G1 | xz9CL6vGkUo | 25 frames, 1917–2254.400s | Late-window bounded request previously returned 403; no retry |
| W8_0006 G2 | xz9CL6vGkUo | None | Exact segment verification missing; source blocked by prior 403 |
| W8_0005 G1 | 8nwbWWiMqjM | 25 frames, 24838–25161.167s | Candidate interval around 25138.7–25141.2s is obscured/ambiguous; source blocked by prior 403 |
| W8_0005 G2 | 8nwbWWiMqjM | None | Exact segment verification missing; source blocked by prior 403 |
| W8_0004 G1 | 8nwbWWiMqjM | 24 frames, 13864–14113.233s | Two-frame visual candidate above; commitment and model identity unverified |
| W8_0004 G2 | 8nwbWWiMqjM | None | Exact segment verification missing; source blocked by prior 403 |
| W8_0003 G1 | 8nwbWWiMqjM | 23 frames, 1980–2451.717s | Nine-artwork/player-photo pattern only; commitment not established |
| W8_0003 G2 | 8nwbWWiMqjM | None | Exact segment verification missing; source blocked by prior 403 |

The 2026-12-12 cohort audit found exact MY segment association for G1 only in W8_0003 through W8_0006; six other MY game segments lack exact segment verification. Both MY VOD IDs are already on the no-retry list. The audit report has the complete 30-game metadata, hashes, and bounded 403 receipts at C:/Users/djsud/.codex/worktrees/ml2-nine-hero-validation/mlbb-draft-website/docs/nine-hero-snapshot-feasibility.md.

## Prototype, tests, and remaining limits

Focused implementation lives in backend/services/data/nine_hero_snapshot.py and backend/scripts/extract_nine_hero_snapshots.py. The public CLI requires exact manifest/game/source binding, media-rights coverage, a bounded non-full-game window, a registered/manual layout, and pinned gallery/model files before inference. Eligibility preserves unknown states and requires nine distinct lock events, stable unobstructed portraits, verified uncommitted R5 evidence, valid slot mapping, and pre-swap confirmation.

The user-approved seam tests exercise the CLI with temporary manifests and synthetic decoded frames, and reconstruction with synthetic identities, profile mapping, and final-roster inputs. The initial prototype result was 19 passing tests. A review follow-up adds provenance, content-state, and temporary-frame regressions; see the dated implementation note below for the current result. Full backend/frontend suites were not run.

The prototype does not yet establish 3/3 eligible snapshots or integrate automatic recognition for ID/MY. Existing Hero Vision thresholds, OOD rejection, roster assignment, profile coordinates, exposure metadata, and protected evaluation boundaries remain unchanged. Keep the 30-game expansion paused until stage-reviewed ID/MY evidence and the missing pinned model artifacts are available.

## Implementation review corrections — 2026-12-13

The review follow-up narrows the public `--frames-manifest` seam to `synthetic_test` inputs with `synthetic_only` scope; its outputs are marked synthetic and cannot be treated as authorized game evidence. The authorized `--scan-vod` route remains the only media path and continues to validate the existing cohort, rights manifest, source identity, and bounded interval. Regression tests cover missing provenance rejection.

The capture tracker verifies geometry and temporal artwork persistence but does not semantically classify portraits. The adapter now records slot content as unknown rather than claiming every slot is unobstructed. Candidate frames remain provisional until the existing roster-constrained identity/OOD gates accept all nine visible identities; failed candidates remain review evidence and later bounded candidates may be tried under the configured cooldown. The default recognition cap is 60 candidates at a 1.5-second cooldown inside the 420-second maximum scan. This is not a standalone statistics-card/player-photo classifier, and no identity is force-accepted.

Candidate source frames now live only in a temporary directory, which is removed when the bounded scan exits. The saved observation manifest omits those temporary paths. The selected review package retains one original full-resolution frame plus its annotations and nine raw crops. Reports bind Hero Vision revision, artifact signature and verified model-file hashes, preprocessing version, gallery release ID and manifest hash; runtime fields capture VOD metadata/verification, decoder wait, tracker observation, candidate analysis/selection, source-crop extraction, recognition, roster-assignment overhead, engine preprocessing/inference/score-team timings, call/cache counts, and sampled memory. `roster_assignment_wall_ms` is the team matcher wall time minus the engine's score-team duration; it is an approximate separation of assignment and non-engine matcher work, while the full recognition wall time is reported independently. The current ID/MY blockers prevented running this instrumented inference path, so these fields are implementation capability, not new performance results. Tracker observation includes the existing layout/tracking/crop work and is not a pure layout-only timing.

At commit `5d19a35`, 22 focused regression tests and scoped Ruff passed. The current continuation added assertions for preprocessing-artifact hashes, explicit unresolved batch output, and no-retry failure receipts. The current focused suite passed 23 tests; scoped Ruff passed for the three changed Python files. Pytest and Ruff were installed only into a temporary target; repository dependency files were not changed. Direct public synthetic CLI checks also passed candidate selection, raw/preprocessed crop hashes, unresolved seven-batch reporting, obstruction abstention, and blocked-source preflight. The public reconstruction function passed a synthetic R5 singleton-difference/seven-batch check. In-memory syntax parsing passed. No VOD was requested or scanned in this continuation; regional evidence remains one owner-confirmed PH result, no eligible ID snapshot, and one unverified MY visual candidate. Independent review found no hard Standards violation; the Spec review still notes adaptive sampling and #121 error-classification limitations.

The streaming VOD path now attempts recognition as soon as two distinct stable observations establish a candidate, then stops after the first accepted nine-identity result. Candidate retries remain bounded by the configured cooldown and cap. Sampling is still fixed at 2 fps; adaptive sampling is not implemented. The report records this limitation, separates identity proposal from independent chronology review, and emits explicit unresolved slots/batches when recognition is unavailable or rejected. It also stores source crops alongside exact Hero Vision preprocessing previews and their hashes. These changes were not exercised against a VOD because pinned local model artifacts are absent and this continuation intentionally made no media requests. The metadata failure receipt records its stage/category and retry policy but cannot recover the actual HTTP status or retry count from the existing `video_info()` error wrapper; #121 remains open.

## Decision

Conditional GO for further bounded development from the owner-confirmed PH result. NO-GO for cohort expansion or readiness claims. Next required evidence: restore the pinned model artifacts through the governed local path; provide or identify already-saved, authorized ID late-draft frames; independently review MY commitment/R5 state and final roster provenance; then rerun only the targeted development cases. Keep all three regional outcomes distinct.


## Adaptive search repair and MPL ID acquisition blocker — 2026-12-13

### Why the prior scanner stopped

The earlier implementation's 420-second MAX_SCAN_SECONDS was the total scan bound. Its only successful early exit was an accepted recognition result; otherwise the decoder ended at the configured bound. The separate 60-candidate limit stopped additional recognition calls but did not stop frame decoding. It did not continue through the authorized VOD or replay the pre-R5 interval. Sampling at 2 fps leaves 0.5 seconds between frames and could miss shorter clean windows; the prior evidence does not prove that a suitable frame was missed.

The retained old scans ended at R02-M003 419.5s (837 observations), R01-M002 479.5s, R03-M001 479.5s, and R04-M001 479.5s. Recorded R5 state was true from 394.5s, 442s, and 386s respectively in the first three; R04-M001 was true from 473s through 479s, with its last 479.5s observation unknown. Maximum verified lock-slot counts were only 2, 2, 2, and 4, while each scan reported at most nine visible-art slots. Thus nine visible artworks and nine committed heroes were not established as equivalent. The old 2 fps records cannot show whether brief unobstructed moments occurred between samples.

### Search behavior now implemented

The initial --duration-sec is a window size, not a game limit. The scanner plans successive windows to the authorized VOD duration, continues through fewer than nine visible artworks, obstruction, layout switches and rejected recognition attempts, increases sampling from 2 fps to 8 fps after late-draft cues, and performs an 8 fps backward pass from the first verified R5 lock through the saved late-phase checkpoint. Search stops only on accepted snapshot, verified R5 plus completed backward search, authorized footage exhaustion, or acquisition error. Commitment, visible portrait content, and recognized identity remain separate states. No coordinates, recognition thresholds, or gates changed.

### Fresh MPL ID source outcome

Four distinct, previously scanned authorized ID sources were invoked separately on 2026-12-13: R02-M003 G1 (byJ-SMIAPQU), R01-M002 G1 (vzZZ7w5JkIc), R03-M001 G1 (DBSsEQuMVro), and R04-M001 G1 (crq0r1vEtPg). Each stopped at video_metadata_access with video_metadata_unavailable; each redacted receipt records http_status: null, adapter invocation count 1, actual retry count unavailable, and zero decoded frames. The existing yt-dlp adapter configures one retry, but its exception wrapper masks underlying HTTP/error details. No same-source retry or workaround was made. Therefore no search window was evaluated, R5 state and backward coverage remain unknown, and no valid MPL ID snapshot or adequate late-interval search is claimed. The pinned Hero Vision model assets are absent locally; no new recognition inference occurred.

Receipts: C:/Users/djsud/.codex/visualizations/2026/12/05/01a244ca-cd73-7923-964e-6bcc199bdc6a/ml2-id-r02-m003-adaptive-search-20261213-v1/nine-hero-snapshot-failure.json, and the corresponding ml2-id-r01-m002-adaptive-search-20261213-v1, ml2-id-r03-m001-adaptive-search-20261213-v1, and ml2-id-r04-m001-adaptive-search-20261213-v1 folders.

The focused suite now passes 29 tests and scoped Ruff passes. Synthetic production-path coverage verifies 2-to-8 fps late-stage sampling; boundary checks reject clean decoder EOF before the authorized window end and an incomplete backward R5 interval; accepted recognition exits the current sampling segment immediately. No real VOD behavior was validated because metadata failed before decoding. Historical 339.5s/372.5s ID review sheets remain obstruction examples only, not accepted snapshots. Continue only after receiving an authorized local ID video or owner-supplied late-draft capture; do not retry these URLs. MPL MY W8_0004 G1 and W8_0006 G1 are owner-confirmed development reconstructions, along with the previously confirmed MPL PH W8_0004 G1 result; these do not establish automatic commitment or formal qualification.