# MLBB Draft Data

This context describes the professional-match evidence used to derive and evaluate
chronological MLBB draft orders.

## Language

**Development game**:
A game whose media or labels may influence layout calibration, reference galleries,
thresholds, or extractor behavior.
_Avoid_: Training holdout, test game

**Holdout game**:
A match-disjoint game reserved for blind evaluation and excluded from development,
gallery construction, and model training.
_Avoid_: Development sample, gallery source

**Exclusion registry**:
The versioned record of games and matches that cannot enter a holdout because they
have already influenced development.
_Avoid_: Ignore list, temporary exclusions

**Retired holdout**:
A holdout that is no longer valid for evaluation after its evidence influenced a
pipeline change. Its games may become development games, but never re-enter a holdout.
_Avoid_: Failed holdout

**Review suggestion**:
An automatically proposed chronological pick order that has not been confirmed by a
human reviewer.
_Avoid_: Annotation, ground truth

**Confirmed annotation**:
A human-verified chronological pick order eligible for curated datasets unless the
game is reserved as a permanent holdout.
_Avoid_: Suggestion, inferred order

**Frozen gallery**:
An immutable, hash-identified set of reviewer-confirmed hero references used for one
evaluation cycle.
_Avoid_: Live gallery, mutable references

## Draft recommendation

These terms describe how the simulator and its API talk about a draft. Implementation
detail lives in `docs/backend-recommendation-mvp.md`.

**Draft turn**:
One ban or pick action in the 20-action sequence of ten bans and ten picks. The
simulator sends the whole draft state and the API resolves whose turn is next.
_Avoid_: Round, move

**Pick batch**:
A group of picks made together in the chronological order
`B1 -> {R1,R2} -> {B2,B3} -> R3 -> R4 -> {B4,B5} -> R5`. A double pick is one batch
with two members.
_Avoid_: Pick slot, pick phase

**Strict turn**:
The request mode (default on) that requires the requested side to be the side on turn
and, for picks, the current phase's bans to be complete. With it off, the API may
preview a pick for the other side or accept incomplete bans. A state that is not a
canonical draft prefix, or that repeats a hero, is rejected either way.
_Avoid_: Validation flag

**Serving artifact**:
The committed, hash-checked data file the recommendation routes read at runtime. It
holds aggregate counts only, never raw games, review exports, or holdout payloads.
_Avoid_: Model file, dataset

**Pick-fit**:
The earlier, order-agnostic ranking target that scores which hero best completes a
final team given the final enemy draft and bans. It does not use confirmed pick order.
_Avoid_: Pick order prediction
