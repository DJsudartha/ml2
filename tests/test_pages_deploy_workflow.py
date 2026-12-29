"""Guard the Pages scheduler contract without invoking a deployment."""

from pathlib import Path
import re


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/deploy-to-pages.yml"


def block(text: str, heading: str) -> str:
    """Return a literal YAML block, stopping at its next sibling."""
    lines = text.splitlines()
    start = lines.index(heading)
    indentation = len(heading) - len(heading.lstrip())
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line.strip() and len(line) - len(line.lstrip()) <= indentation:
            break
        end += 1
    return "\n".join(lines[start + 1:end])


def test_only_eligible_pages_deployments_enter_the_non_replacing_queue():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert not re.search(r"^concurrency:", workflow, re.MULTILINE), (
        "Workflow-level concurrency allows unrelated CI completions to join the release queue"
    )
    deploy = block(workflow, "  deploy:")
    condition = " ".join(block(deploy, "    if: >-").split())
    assert condition == (
        "(github.event_name == 'workflow_run' && "
        "github.event.workflow_run.conclusion == 'success' && "
        "github.event.workflow_run.event == 'push' && "
        "github.event.workflow_run.head_branch == 'main') || "
        "(github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')"
    ), "Only successful main-push CI or manual main dispatch may reach the deployment queue"
    assert "    needs: build" in deploy
    concurrency = block(deploy, "    concurrency:")
    assert re.search(r'^      group: ["\']?pages["\']?$', concurrency, re.MULTILINE)
    assert re.search(r"^      queue: max$", concurrency, re.MULTILINE), (
        "Default single-pending concurrency replaces held release or rollback jobs"
    )
    assert re.search(r"^      cancel-in-progress: false$", concurrency, re.MULTILINE), (
        "A new eligible deployment must not cancel the running or approval-held deployment"
    )
