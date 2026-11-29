"""Synthetic-only exporter and released-validator boundary proof; no real-data mode."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

from backend.scripts.prove_selector_isolation import IMAGE, LIMITS, TMPFS, read_only


ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ("exclusions.json", "candidates.json", "receipt.json")
FIXTURES = "tests/fixtures/exporter_isolation"
PAYLOAD_MARKER = "SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE"
SOURCE_NAMES = (
    "backend/__init__.py", "backend/scripts/__init__.py", "backend/services/__init__.py",
    "backend/services/data/__init__.py", "backend/services/common/file_utils.py",
    "backend/services/data/pick_order_exclusions.py", "backend/scripts/export_custodian_identities.py",
    "backend/scripts/prove_selector_isolation.py", "backend/scripts/prove_exporter_isolation.py",
    "backend/scripts/authorized_custodian_execution.py",
)

LIMITATIONS = {"real_source_execution_authorized": False, "completeness_established": False,
               "qualification_gate_enabled": False, "draft_quality_gate_enabled": False}


class ProofError(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def observe(args):
    guard = args.inputs / ("map.json" if args.stage == "export" else "bundle/exclusions.json")
    document = json.loads(guard.read_bytes())
    origin = document.get("data_origin") if args.stage == "export" else document.get("envelope", {}).get("data_origin")
    if origin != "synthetic":
        raise ProofError("synthetic_inputs_required")
    observed = {"stage": args.stage, "allowed_input_sha256": digest(guard.read_bytes()),
                "canary_readable": False, "command_succeeded": False, "failure_codes": []}
    try:
        forbidden = args.canary.read_bytes()
    except (FileNotFoundError, PermissionError):
        pass
    else:
        observed.update(canary_readable=True, canary_sha256=digest(forbidden),
                        failure_codes=["forbidden_canary_readable"])
        print(json.dumps(observed, sort_keys=True))
        return 1
    allowed_paths = ([args.inputs / name for name in ("map.json", "mixed-source.json")]
                     if args.stage == "export" else [args.inputs / "bundle" / name for name in ARTIFACTS])
    observed.update(code_read_only=read_only(Path(__file__)),
                    inputs_read_only=all(read_only(path) for path in allowed_paths),
                    docker_socket_inaccessible=not any(path.exists() for path in (
                        Path("/var/run/docker.sock"), Path("/run/docker.sock"))))
    network = Path("/sys/class/net")
    observed["network_interfaces"] = sorted(path.name for path in network.iterdir()) if network.exists() else []
    command = [sys.executable, "-B", "-m", "backend.scripts.export_custodian_identities", args.stage,
               "--input-root", str(args.inputs), "--output-root", str(args.output_root)]
    if args.stage == "export":
        command += ["--source-map", "map.json", "--output", "bundle"]
    else:
        command += ["--bundle", "bundle", "--output", "validation.json", "--registry-output", "registry.json"]
    observed["command"] = command
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30, check=False)
    if run.returncode:
        raise ProofError("synthetic_export_or_validation_failed")
    observed["command_succeeded"] = True
    if args.stage == "export":
        released = {name: (args.output_root / "bundle" / name).read_bytes() for name in ARTIFACTS}
        if PAYLOAD_MARKER.encode() in b"".join(released.values()):
            raise ProofError("mixed_payload_in_released_metadata")
        exclusions = json.loads(released["exclusions.json"])
        if ([row["match_id"] for row in exclusions["records"]] != ["synthetic-match"]
                or json.loads(released["candidates.json"])["records"] != []):
            raise ProofError("unexpected_synthetic_projection")
        observed["released_bundle"] = {name: raw.decode("utf-8") for name, raw in released.items()}
        observed["artifact_sha256"] = {name: digest(raw) for name, raw in released.items()}
    else:
        validation = json.loads((args.output_root / "validation.json").read_bytes())
        if validation["blockers"] or validation["referenced_payloads_opened"] is not False:
            raise ProofError("unexpected_synthetic_validation")
        observed.update({key: validation[key] for key in (
            "referenced_payloads_opened", "qualification_gate_enabled", "draft_quality_gate_enabled")})
        observed["artifact_sha256"] = {name: digest((args.output_root / name).read_bytes())
                                       for name in ("validation.json", "registry.json")}
    print(json.dumps(observed, sort_keys=True))
    return 0


def execute(command, *, timeout=30):
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=timeout)
    if run.returncode:
        raise ProofError("isolation_runtime_command_failed")
    return run.stdout.strip()


def container_observation(docker, image_id, staging, stage, *, unsafe):
    mounts = {"/code": staging / "code", "/inputs": staging / stage}
    if unsafe:
        mounts["/forbidden/canary.json"] = staging / (
            "canary.json" if stage == "export" else "export/mixed-source.json")
    observer = ["-B", "-m", "backend.scripts.prove_exporter_isolation", "observe", "--stage", stage,
                "--inputs", "/inputs", "--output-root", "/output", "--canary", "/forbidden/canary.json"]
    return inspected_container(docker, image_id, mounts, observer)


def inspected_container(docker, image_id, mounts, observer, *, before_start=None):
    """One inspected resource/mount boundary shared by fixture and authorized runs."""
    name = f"ml2-exporter-proof-{uuid.uuid4().hex}"
    command = [docker, "create", "--name", name, "--label", f"ml2.exporter-proof={name}",
               "--pull=never", "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--user=65534:65534", "--pids-limit=32",
               "--memory=128m", "--cpus=1", "--ulimit=nofile=64:64", "--ulimit=fsize=1048576:1048576",
               "--workdir=/code", "--env=PYTHONDONTWRITEBYTECODE=1", "--entrypoint=python"]
    for target, options in TMPFS.items():
        command += ["--tmpfs", f"{target}:{options}"]
    for target, source in mounts.items():
        command += ["--mount", f"type=bind,source={source},target={target},readonly"]
    command += [image_id, *observer]
    created = False
    try:
        execute(command)
        created = True
        actual = json.loads(execute([docker, "inspect", name]))[0]
        host, config = actual["HostConfig"], actual["Config"]
        if (any(host.get(key) != value for key, value in LIMITS.items())
                or host.get("Tmpfs") != TMPFS or host.get("Binds")
                or config["User"] != "65534:65534" or config["Image"] != image_id
                or config["WorkingDir"] != "/code" or config["Cmd"] != observer
                or config["Entrypoint"] != ["python"]
                or sorted(host["Ulimits"], key=lambda item: item["Name"]) != [
                    {"Name": "fsize", "Soft": 1048576, "Hard": 1048576},
                    {"Name": "nofile", "Soft": 64, "Hard": 64}]
                or len(actual["Mounts"]) != len(mounts)
                or any(mount["Type"] != "bind" or mount["RW"]
                       or mounts.get(mount["Destination"]) != Path(mount["Source"])
                       for mount in actual["Mounts"])):
            raise ProofError("unexpected_isolation_configuration")
        boundary = {**{key: host[key] for key in LIMITS}, "Tmpfs": host["Tmpfs"],
                    "User": config["User"], "WorkingDir": config["WorkingDir"],
                    "mounts": {target: "read_only" for target in mounts},
                    "environment_keys": sorted(item.split("=", 1)[0] for item in config["Env"]),
                    "Ulimits": host["Ulimits"], "timeout_seconds": 60}
        if before_start is not None:
            # The supervisor writes metadata only after inspecting this actual container.
            before_start(identities_hash(actual), boundary)
        run = subprocess.run([docker, "start", "--attach", name], capture_output=True, text=True,
                             check=False, timeout=60)
        state = json.loads(execute([docker, "inspect", "--format", "{{json .State}}", name]))
        if state["Running"] or state["OOMKilled"] or state["Error"]:
            raise ProofError("container_did_not_complete_cleanly")
        observed = json.loads(run.stdout)
        observed.update(exit_code=state["ExitCode"], attach_exit_code=run.returncode)
        return observed, boundary
    finally:
        if created:
            execute([docker, "rm", "--force", name])


def identities_hash(actual):
    # Bind exact source paths and configuration without printing those host paths.
    return digest(json.dumps({key: actual[key] for key in ("HostConfig", "Config", "Mounts")}, sort_keys=True).encode())


def prove(report, output):
    docker = shutil.which("docker")
    if docker is None:
        raise ProofError("isolation_runtime_unavailable")
    if sys.platform != "linux":
        raise ProofError("linux_isolation_runtime_required")
    runtime = json.loads(execute([docker, "version", "--format", "{{json .}}"]))
    if runtime["Server"]["Os"] != "linux":
        raise ProofError("linux_isolation_runtime_required")
    report["runtime"] = {"client_version": runtime["Client"]["Version"],
                         "server_version": runtime["Server"]["Version"], "os": runtime["Server"]["Os"],
                         "architecture": runtime["Server"]["Arch"]}
    image = json.loads(execute([docker, "image", "inspect", IMAGE]))[0]
    if not image["Id"].startswith("sha256:") or not image.get("RepoDigests"):
        raise ProofError("resolved_image_identity_missing")
    report["image"] = {"requested": IMAGE, "id": image["Id"], "repo_digests": image["RepoDigests"]}
    revision = execute(["git", "rev-parse", "HEAD"])
    report["source_revision"] = revision
    with tempfile.TemporaryDirectory(prefix="ml2-exporter-proof-", dir=output.parent) as directory:
        staging, bindings = Path(directory), {}
        for source in (*SOURCE_NAMES, *(f"{FIXTURES}/{name}" for name in (
                "map.json", "mixed-source.json", "canary.json"))):
            raw = subprocess.run(["git", "show", f"{revision}:{source}"], cwd=ROOT,
                                 capture_output=True, check=True, timeout=10).stdout
            destination = staging / (f"code/{source}" if source in SOURCE_NAMES else
                                     "canary.json" if source.endswith("/canary.json") else
                                     f"export/{Path(source).name}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
            bindings[source] = digest(raw)
        if digest(Path(__file__).read_bytes()) != bindings["backend/scripts/prove_exporter_isolation.py"]:
            raise ProofError("launcher_differs_from_pinned_revision")
        mapping = json.loads((staging / "export/map.json").read_bytes())
        if (mapping.get("data_origin") != "synthetic" or mapping["sources"][0]["sha256"] !=
                bindings[f"{FIXTURES}/mixed-source.json"]):
            raise ProofError("synthetic_fixture_binding_mismatch")
        report["file_sha256"] = bindings
        (staging / "validate/bundle").mkdir(parents=True)
        for stage in ("export", "validate"):
            restricted, boundary = container_observation(docker, image["Id"], staging, stage, unsafe=False)
            released = restricted.pop("released_bundle", None)
            record = {"restricted": restricted, "isolation_configuration": boundary,
                      "isolation_configuration_sha256": digest(json.dumps(boundary, sort_keys=True).encode())}
            report[stage] = record
            if (restricted.get("exit_code") != 0 or restricted.get("attach_exit_code") != 0
                    or restricted.get("failure_codes") or restricted.get("canary_readable") is not False
                    or not all(restricted.get(key) is True for key in (
                        "command_succeeded", "code_read_only", "inputs_read_only", "docker_socket_inaccessible"))
                    or restricted.get("network_interfaces") != ["lo"]):
                raise ProofError("restricted_observation_failed")
            if stage == "export":
                if not isinstance(released, dict) or set(released) != set(ARTIFACTS):
                    raise ProofError("released_bundle_unavailable")
                if restricted["allowed_input_sha256"] != bindings[f"{FIXTURES}/map.json"]:
                    raise ProofError("input_binding_mismatch")
                for name, raw in released.items():
                    value = raw.encode("utf-8")
                    if digest(value) != restricted["artifact_sha256"][name] or PAYLOAD_MARKER.encode() in value:
                        raise ProofError("released_projection_mismatch")
                    (staging / "validate/bundle" / name).write_bytes(value)
            elif (restricted["allowed_input_sha256"] != report["export"]["restricted"]["artifact_sha256"]["exclusions.json"]
                  or any(restricted.get(key) is not False for key in (
                      "referenced_payloads_opened", "qualification_gate_enabled", "draft_quality_gate_enabled"))):
                raise ProofError("released_validation_mismatch")
            control, control_boundary = container_observation(docker, image["Id"], staging, stage, unsafe=True)
            record.update(unsafe_control=control, unsafe_control_configuration=control_boundary)
            canary = "canary.json" if stage == "export" else "mixed-source.json"
            if (control.get("exit_code") != 1 or control.get("canary_readable") is not True
                    or control.get("canary_sha256") != bindings[f"{FIXTURES}/{canary}"]
                    or control.get("command_succeeded") is not False
                    or control.get("failure_codes") != ["forbidden_canary_readable"]):
                raise ProofError("unsafe_control_not_detected")
    report.update(status="PASS", failure_codes=[])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    proof = actions.add_parser("prove")
    proof.add_argument("--output", type=Path, required=True)
    observer = actions.add_parser("observe")
    observer.add_argument("--stage", choices=("export", "validate"), required=True)
    for name in ("inputs", "output-root", "canary"):
        observer.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "observe":
        try:
            return observe(args)
        except ProofError as exc:
            code = str(exc)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            code = "observation_unavailable"
        print(json.dumps({"failure_codes": [code]}))
        return 1
    report = {"schema_version": 1, "data_origin": "synthetic", "status": "NOT_PROVEN",
              "run": {"entry_point": "cli_exporter_isolation_prove", "id": str(uuid.uuid4()),
                      "started_at": datetime.now(timezone.utc).isoformat()},
              "failure_codes": [], **LIMITATIONS}
    try:
        handle = args.output.open("x", encoding="utf-8")
    except OSError:
        print(json.dumps({"status": "NOT_PROVEN", "failure_codes": ["report_output_unavailable"]}))
        return 1
    with handle:
        try:
            prove(report, args.output)
        except ProofError as exc:
            report["failure_codes"] = [str(exc)]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            report["failure_codes"] = ["isolation_execution_unavailable"]
        json.dump(report, handle, sort_keys=True, indent=2)
        handle.write("\n")
    print(json.dumps({"status": report["status"], "failure_codes": report["failure_codes"]}))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
