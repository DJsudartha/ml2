"""Mutation check for tests/test_contextual_scorer_characterization.py (procedure: README.md).

Each mutation rewrites ONE expression of backend/services/modeling/contextual_mvp.py *in
memory*: an import hook compiles the altered source, so no file on disk is modified and no
bytecode is written. The suite then runs in a fresh interpreter. A mutant that leaves the suite
green "survives" and marks behavior the suite does not pin. Only a genuine test failure counts
as a kill; an import error or a broken mutant is reported as an error, never as a kill.

    python tests/mutation/contextual_scorer_mutations.py                  # baseline + every mutant
    python tests/mutation/contextual_scorer_mutations.py --list
    python tests/mutation/contextual_scorer_mutations.py --only trim      # name substring
    python tests/mutation/contextual_scorer_mutations.py --suite COPY.py  # e.g. an older revision

Exit status is 0 only when the unmutated baseline passes and every selected mutant is killed.
The tool reads only the scorer's source; it never opens the serving artifact or any dataset.
"""
from __future__ import annotations

import argparse
from importlib.machinery import SourceFileLoader
import os
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
TARGET_MODULE = "backend.services.modeling.contextual_mvp"
TARGET = ROOT / "backend" / "services" / "modeling" / "contextual_mvp.py"
DEFAULT_SUITE = "tests/test_contextual_scorer_characterization.py"
BASELINE = "(baseline)"


class Mutation(NamedTuple):
    name: str
    old: str  # exact source text (LF-normalized), found `copies` times in the unmutated scorer
    new: str
    which: int = 0  # which occurrence (0-based) of `old` is replaced
    copies: int = 1


MUTATIONS = [
    Mutation("smoothing denominator", "denominator = sum(values.values()) + strength",
             "denominator = sum(values.values()) + strength + 1"),
    Mutation("weights ignored", 'protocol["weights"][k] * parts[k][h]', "parts[k][h]"),
    Mutation("tie-break reversed", 'key=lambda h: (-scored.get(h, {}).get("score", 0.0), h))',
             'key=lambda h: (-scored.get(h, {}).get("score", 0.0), [-ord(c) for c in h]))'),
    Mutation("pick phase_bans boundary", "phase_bans = 3 if index <= 3 else 5",
             "phase_bans = 3 if index <= 2 else 5"),
    Mutation("pick phase_index boundary", '"phase_index": 1 if index <= 3 else 2',
             '"phase_index": 1 if index <= 4 else 2'),
    Mutation("open-pair trim on requested side",
             "prior[expected_side] = prior[expected_side][:-partial]",
             "prior[side] = prior[side][:-partial]"),
    Mutation("open-pair trim drops first-listed pick",
             "prior[expected_side] = prior[expected_side][:-partial]",
             "prior[expected_side] = prior[expected_side][partial:]"),
    Mutation("open-pair trim never applied",
             "prior[expected_side] = prior[expected_side][:-partial]", "pass"),
    # Late-pair mutants: wrong only for one pair, so a suite whose late states carry no distinct
    # conditional statistics cannot see them. Against the previous suite revision (1307bb5) the
    # count-8 and first-listed-pick mutants survived; the count-4 one was already caught.
    Mutation("open pair at count 4 never trimmed",
             "    if partial:\n        prior[expected_side] = prior[expected_side][:-partial]",
             "    if partial and count != 4:\n        prior[expected_side] = prior[expected_side][:-partial]"),
    Mutation("open pair at count 8 never trimmed",
             "    if partial:\n        prior[expected_side] = prior[expected_side][:-partial]",
             "    if partial and count != 8:\n        prior[expected_side] = prior[expected_side][:-partial]"),
    Mutation("late open pair drops first-listed pick",
             "prior[expected_side] = prior[expected_side][:-partial]",
             "prior[expected_side] = (prior[expected_side][:-partial] if count < 6\n"
             "                                else prior[expected_side][partial:])"),
    Mutation("strict side check removed", "if strict_turn and side != expected_side:",
             "if False and side != expected_side:"),
    Mutation("list size limit 6", "if any(len(v) > 5 for v in values):",
             "if any(len(v) > 6 for v in values):"),
    Mutation("ban_rate denominator", '"ban_rate": n / 17', '"ban_rate": n / 16'),
    Mutation("rerank_pool_size ignored", "min(len(eligible), rerank_pool_size or len(eligible))",
             "len(eligible)"),
    Mutation("turn_override pick always false", '"turn_override": side != expected_side}',
             '"turn_override": False}'),
    Mutation("inference mode inverted",
             'if partial else "unordered_prebatch_marginal_hero_scores"',
             'if not partial else "unordered_prebatch_marginal_hero_scores"'),
    Mutation("closer profile boundary", "batch >= 4", "batch >= 5"),
    Mutation("ban phase boundary", "phase = 1 if count < 6 else 2", "phase = 1 if count < 7 else 2"),
    Mutation("bool top_k accepted", "type(top_k) is not int or", "not isinstance(top_k, int) or"),
    Mutation("prior_score not mirrored", 'components["prior_score"] = score', "pass"),
    Mutation("bans not excluded from candidates", "excluded = set(sum(values, []))",
             "excluded = set(sum(values[:2], []))"),
    Mutation("limitations shared not copied", 'dict(load_snapshot()["limitations"])',
             'load_snapshot()["limitations"]'),
    Mutation("pick terminal off by one", "if count >= 10:", "if count > 10:", which=0, copies=2),
    Mutation("ban terminal off by one", "if count >= 10:", "if count > 10:", which=1, copies=2),
    Mutation("ban phase-two pick requirement", "((0, 0) if count < 6 else (3, 3))",
             "((0, 0) if count < 7 else (3, 3))"),
    Mutation("duplicate check removed", "if len(flat) != len(set(flat)):", "if False:"),
    Mutation("fallback reason text",
             "Deterministic simulator-pool fallback; no observed support", "Fallback"),
    Mutation("unordered context made ordered", "for h in sorted(set(context))",
             "for h in context[:1]"),
    Mutation("pick_order off by one", '"pick_order": len(blue if side == "blue" else red) + 1',
             '"pick_order": len(blue if side == "blue" else red)'),
    Mutation("complete_bans flag", "complete_bans=len(bb) == len(rb) == phase_bans",
             "complete_bans=len(bb) == len(rb) > 0"),
]


def mutated_source(mutation: Mutation) -> str:
    source = TARGET.read_text(encoding="utf-8").replace("\r\n", "\n")
    pieces = source.split(mutation.old)
    if len(pieces) - 1 != mutation.copies:
        raise SystemExit(f"{mutation.name!r}: pattern occurs {len(pieces) - 1}x, expected "
                         f"{mutation.copies}x. The scorer changed; update this mutation.")
    head = mutation.old.join(pieces[: mutation.which + 1])
    tail = mutation.old.join(pieces[mutation.which + 1:])
    return head + mutation.new + tail


def child(name: str, suite: str) -> int:
    """Run the suite once in this fresh interpreter, with the named mutation compiled in."""
    extra = os.environ.get("ML2_EXTRA_SITE_PACKAGES")  # only if pytest lives in another interpreter
    if extra:
        sys.path.append(extra)
    sys.path.insert(0, str(ROOT))
    sys.dont_write_bytecode = True
    os.chdir(ROOT)
    if name != BASELINE:
        source = mutated_source(next(m for m in MUTATIONS if m.name == name))
        original = SourceFileLoader.get_code

        def get_code(self, fullname):
            if fullname == TARGET_MODULE:
                return compile(source, str(TARGET), "exec", dont_inherit=True)
            return original(self, fullname)

        SourceFileLoader.get_code = get_code
    import pytest

    return int(pytest.main([suite, "-q", "-x", "-p", "no:cacheprovider", "--no-header"]))


def run(name: str, suite: str):
    command = [sys.executable, str(Path(__file__).resolve()), "--child", name, "--suite", suite]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    lines = proc.stdout.strip().splitlines()
    summary = lines[-1] if lines else (proc.stderr.strip().splitlines() or ["no output"])[-1]
    failed = next((ln[len("FAILED "):].split(" - ")[0] for ln in lines if ln.startswith("FAILED ")), "")
    return proc.returncode, summary, failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--list", action="store_true", help="print the mutation names and exit")
    parser.add_argument("--only", help="run only mutations whose name contains this text")
    parser.add_argument("--suite", default=DEFAULT_SUITE, help="test file to run (default: %(default)s)")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args.child, args.suite)
    chosen = [m for m in MUTATIONS if not args.only or args.only.lower() in m.name.lower()]
    if args.list:
        print("\n".join(m.name for m in MUTATIONS))
        return 0
    code, summary, _ = run(BASELINE, args.suite)
    print(f"baseline: {summary}")
    if code != 0:
        print("The unmutated suite must pass before mutants mean anything.")
        return 1
    survivors = errors = 0
    print("\n| result | mutation | first failing test |\n|---|---|---|")
    for mutation in chosen:
        code, summary, failed = run(mutation.name, args.suite)
        result = {0: "SURVIVED", 1: "killed"}.get(code, "ERROR")
        survivors += result == "SURVIVED"
        errors += result == "ERROR"
        print(f"| {result} | {mutation.name} | {failed or summary} |")
    print(f"\n{len(chosen) - survivors - errors} killed, {survivors} survived, {errors} errors of {len(chosen)}")
    return 0 if not survivors and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
