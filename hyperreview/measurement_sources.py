"""Narrow, read-only producer channels for an explicitly granted repository."""

import os
import re
import selectors
import subprocess
import time

from . import intake, outcome_history, paired_counts, speclink, specification_metrics, worker
from .criterion_binding import Mapping
from .measurements import EXPERIMENT, OUTCOMES, STATIC, Review, count, hex_id, private_input, require


def local_history(path, digest, repository, revision):
    """Offline input only. This profile has no worker grant or publication authority."""
    raw = private_input(path, outcome_history.LIMIT)
    return outcome_history.decode(raw, digest, repository, revision)


def check_profile(grant):
    require(type(grant) is dict)
    if grant["profile"] == STATIC:
        require(grant.keys() == {"profile", "display", "workflow", "branch", "analyzer_sha",
                                 "contract_digest"}
                and grant["display"] == "project_and_functions.v1"
                and re.fullmatch(r"\.github/workflows/[A-Za-z0-9_-]+\.ya?ml", grant["workflow"])
                and re.fullmatch(r"[a-zA-Z0-9_/-]{1,100}", grant["branch"])
                and hex_id(grant["analyzer_sha"], 40) and hex_id(grant["contract_digest"]))
    else:
        mapping = None
        fields = {"profile", "display", "review", "receipt", "report", "receipt_sha256",
                  "declaration_revision", "source_id", "architecture_id"}
        if grant["profile"] == OUTCOMES:
            fields.update(("mapping", "metrics"))
            mapping = paired_counts.check_metrics(grant)
        else:
            require(grant["profile"] == EXPERIMENT and grant["display"] in (speclink.LEGACY, speclink.MAPPED))
            if grant["display"] == speclink.MAPPED:
                fields.add("mapping")
                mapping = Mapping.parse(grant["mapping"])
        require(grant.keys() == fields
                and hex_id(grant["receipt_sha256"]) and hex_id(grant["declaration_revision"], 40))
        if mapping is not None:
            require(mapping.revision == grant["declaration_revision"], "criterion_mismatch")
        Review(**grant["review"])
        for key in ("report", "receipt"):
            worker._private_directory(worker._path(grant[key]).parent)


def _download(repo, artifact_id, deadline):
    # Keep the binary transport out of the model intake fingerprint.
    require(repo in intake.ALLOWLIST and count(artifact_id, 1))
    command = ["gh", "api", "--hostname", "github.com",
               f"repos/{repo}/actions/artifacts/{artifact_id}/zip"]
    raw = bytearray()
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process, selectors.DefaultSelector() as streams:
        try:
            streams.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                require(remaining > 0 and streams.select(remaining), "artifact_timeout")
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                raw.extend(chunk)
                require(len(raw) <= specification_metrics.ARCHIVE_LIMIT, "artifact_size")
            require(process.wait(timeout=max(0, deadline - time.monotonic())) == 0, "artifact_unavailable")
        except subprocess.TimeoutExpired:
            raise intake.IntakeError("Artifact download timed out") from None
        finally:
            if process.poll() is None:
                process.kill()
    return bytes(raw)


def _metrics(projection, grant, api):
    review = projection.review
    repo = review.repository
    listing = api.get(f"repos/{repo}/actions/artifacts?per_page=100",
                      "[.artifacts[]|{id,name,expired,size_in_bytes,digest,workflow_run}]")
    require(type(listing) is list and len(listing) <= 100)
    prefix = f"specificationmetrics-pr-{review.pr}-{review.head_sha}-"
    candidates = [item for item in listing if item["expired"] is False
                  and re.fullmatch(prefix + r"[1-9][0-9]{0,9}", item["name"])]
    if not candidates:
        return None
    require(len(candidates) == 1, "ambiguous_artifact")
    artifact = candidates[0]
    artifact_id = count(artifact["id"], 1)
    require(count(artifact["size_in_bytes"], 1) <= specification_metrics.ARCHIVE_LIMIT
            and re.fullmatch(r"sha256:[0-9a-f]{64}", artifact["digest"]))
    origin = artifact["workflow_run"]
    run_id = count(origin["id"], 1)
    run = api.get(f"repos/{repo}/actions/runs/{run_id}",
                  "{id,status,conclusion,event,head_sha,head_branch,path,run_attempt,"
                  "repository:.repository.full_name,head_repository:.head_repository.full_name}")
    require(run["id"] == run_id and run["status"] == "completed" and run["conclusion"] == "success"
            and run["event"] == "workflow_run" and run["path"] == grant["workflow"]
            and run["repository"] == run["head_repository"] == repo
            and run["head_branch"] == origin["head_branch"] == grant["branch"]
            and run["head_sha"] == origin["head_sha"] and hex_id(run["head_sha"], 40)
            and artifact["name"] == prefix + str(count(run["run_attempt"], 1)), "untrusted_run")
    raw = _download(repo, artifact_id, min(api.deadline, time.monotonic() + 60))
    require(len(raw) == artifact["size_in_bytes"])
    result = specification_metrics.collect(projection, raw, artifact["digest"][7:])
    pins = result["provenance"]
    require(pins["analyzer_sha"] == grant["analyzer_sha"]
            and pins["contract_digest"] == grant["contract_digest"]
            and pins["trusted_workflow_sha"] == run["head_sha"]
            and pins["collection_run_id"] == str(run_id)
            and pins["collection_attempt"] == str(run["run_attempt"]), "producer_mismatch")
    pins.update(artifact_id=artifact_id, grant_sha256=intake.digest(grant))
    return result


def collect(projection, grant, api):
    check_profile(grant)
    if grant["profile"] == STATIC:
        return _metrics(projection, grant, api)
    if Review(**grant["review"]) != projection.review:
        return None
    receipt = private_input(grant["receipt"], speclink.RECEIPT_LIMIT)
    report = private_input(grant["report"], speclink.REPORT_LIMIT)
    adapter = paired_counts if grant["profile"] == OUTCOMES else speclink
    return adapter.collect(projection, receipt, report, grant, api)
