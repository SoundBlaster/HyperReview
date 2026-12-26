import argparse
import hashlib
import sys
from pathlib import Path

from .intake import IntakeError, collect, collect_historical, digest, encoded, save
from .model_contract import ContractError, prepare_request
from .storage import StorageError, read_json, write_bundle


def _load_declarative_grants(path):
    from .worker import WorkerError, _private_directory, _private_file
    try:
        grant_file = _private_file(path)
        _private_directory(grant_file.parent)
        return read_json(grant_file, max_bytes=16384)
    except WorkerError as error:
        raise IntakeError("Declarative grants require an owner-private file and directory") from error


def main():
    parser = argparse.ArgumentParser(description="Prepare and validate local PR explanations.")
    commands = parser.add_subparsers(dest="command", required=True)
    worker_config = commands.add_parser("worker-config", help="Prepare private worker settings")
    worker_config.add_argument("--repo", action="append", required=True)
    worker_config.add_argument("--interval-seconds", type=int, default=300)
    worker_config.add_argument("--state-root", type=Path)
    worker_config.add_argument("--output-root", type=Path,
                               default=Path.home() / ".local/share/hyperreview/worker-configs")
    worker_config.add_argument("--private-preview", action="store_true")
    worker_config.add_argument("--allow-cloud-source", action="store_true")
    worker_config.add_argument("--codex-executable", type=Path)
    worker_config.add_argument("--codex-sha256")
    worker_config.add_argument("--compiler", type=Path)
    worker_config.add_argument("--compiler-sha256")
    worker_config.add_argument("--model")
    worker_config.add_argument("--reasoning-effort", choices=("low", "medium", "high"))
    worker_config.add_argument("--preview-timeout-seconds", type=int)
    worker_config.add_argument("--authorize-review-gates", action="store_true")
    worker_config.add_argument("--review-gate-repository", action="append")
    worker_config.add_argument("--gate-refresh-workflow", action="append", metavar="REPO=WORKFLOW@REF",
                               help="Authorize a repository workflow dispatch after gate closure")
    worker_config.add_argument("--declarative-grants", type=Path,
                               help="Owner-private JSON list of exact declarative intake grants")
    worker_config.add_argument("--review-gate-eta-seconds", type=int)
    worker_config.add_argument("--review-gate-state-root", type=Path)
    for name in ("worker-tick", "worker-run", "worker-status"):
        command = commands.add_parser(name, help="Run or inspect configured intake/private-preview worker")
        command.add_argument("--config", required=True, type=Path)
    launchd = commands.add_parser("worker-launchd-plan", help="Prepare a launchd plist without installing it")
    launchd.add_argument("--config", required=True, type=Path)
    launchd.add_argument("--python", required=True, type=Path)
    launchd.add_argument("--output-root", type=Path,
                         default=Path.home() / ".local/share/hyperreview/launchd-plans")
    pubconfig = commands.add_parser("publication-worker-config", help="Grant standing comment publication for selected preview repositories")
    pubconfig.add_argument("--preview-config", required=True, type=Path)
    pubconfig.add_argument("--authorize-repository", action="append", required=True)
    pubconfig.add_argument("--authorize-mode", required=True, choices=("comment",))
    pubconfig.add_argument("--interval-seconds", type=int, default=300)
    pubconfig.add_argument("--state-root", type=Path, default=Path.home() / ".local/share/hyperreview/publication-worker")
    pubconfig.add_argument("--publication-state-root", type=Path, default=Path.home() / ".local/share/hyperreview/publication-state")
    pubconfig.add_argument("--output-root", type=Path, default=Path.home() / ".local/share/hyperreview/publication-worker-configs")
    pubconfig.add_argument("--runtime-python", type=Path, default=Path.home() / ".local/share/hyperreview/runtime/bin/python")
    pubconfig.add_argument("--database", type=Path, default=Path.home() / ".local/share/hyperreview/mlflow/tracking.db")
    pubconfig.add_argument("--artifacts-root", type=Path, default=Path.home() / ".local/share/hyperreview/mlflow/artifacts")
    pubconfig.add_argument("--spool-root", type=Path, default=Path.home() / ".local/share/hyperreview/tracking-spool")
    for name in ("publication-worker-tick", "publication-worker-status", "publication-worker-launchd-plan"):
        pubcommand = commands.add_parser(name)
        pubcommand.add_argument("--config", required=True, type=Path)
        if name.endswith("launchd-plan"):
            pubcommand.add_argument("--python", required=True, type=Path)
            pubcommand.add_argument("--output-root", type=Path, default=Path.home() / ".local/share/hyperreview/launchd-plans")
    review = commands.add_parser("review")
    review.add_argument("--repo", required=True)
    review.add_argument("--pr", required=True, type=int)
    review.add_argument("--preview", action="store_true", required=True)
    review.add_argument("--declarative-grants", type=Path)
    review.add_argument(
        "--output-root", type=Path,
        default=Path.home() / ".local/share/hyperreview/evidence",
    )
    historical = commands.add_parser(
        "review-historical", help="Collect a merged PR for local read-only historical analysis",
    )
    historical.add_argument("--repo", required=True)
    historical.add_argument("--pr", required=True, type=int)
    historical.add_argument("--preview", action="store_true", required=True)
    historical.add_argument("--declarative-grants", type=Path)
    historical.add_argument(
        "--output-root", type=Path,
        default=Path.home() / ".local/share/hyperreview/evidence",
    )
    prepare = commands.add_parser("prepare", help="Prepare a filtered model request without inference")
    prepare.add_argument("--evidence", required=True, type=Path)
    prepare.add_argument("--include-path", action="append")
    prepare.add_argument("--max-source-bytes", type=int, default=4096)
    prepare.add_argument("--output-root", type=Path,
                         default=Path.home() / ".local/share/hyperreview/requests")
    generation = commands.add_parser("generate", help="Propose a result with Codex (Luna 6 low by default)")
    generation.add_argument("--request", required=True, type=Path)
    generation.add_argument("--provider", default="codex", choices=("codex", "lmstudio", "ollama"))
    generation.add_argument("--endpoint")
    generation.add_argument("--model")
    generation.add_argument("--reasoning-effort", choices=("low", "medium", "high"))
    generation.add_argument("--codex-executable", type=Path)
    generation.add_argument("--isolate-process", action="store_true",
                            help="Require outer macOS filesystem/process/egress isolation for Codex")
    generation.add_argument("--allow-cloud-source", action="store_true",
                            help="Acknowledge sending filtered source to the Codex cloud service")
    generation.add_argument("--instruction-role", choices=("system", "developer"))
    generation.add_argument("--context-tokens", type=int)
    generation.add_argument("--max-tokens", type=int)
    generation.add_argument("--timeout-seconds", type=int, default=120)
    generation.add_argument("--output-root", type=Path,
                            default=Path.home() / ".local/share/hyperreview/generated")
    compilation = commands.add_parser("compile", help="Validate paired projections and render a private preview")
    compilation.add_argument("--evidence", required=True, type=Path)
    compilation.add_argument("--request", required=True, type=Path)
    compilation.add_argument("--result", required=True, type=Path)
    compilation.add_argument("--generation-receipt", required=True, type=Path)
    compilation.add_argument("--compiler", required=True, type=Path)
    compilation.add_argument("--compiler-sha256", required=True)
    compilation.add_argument("--timeout-seconds", type=int, default=60)
    compilation.add_argument("--output-root", type=Path,
                             default=Path.home() / ".local/share/hyperreview/previews")
    tracking = commands.add_parser("track", help="Deliver metadata-only receipts to local MLflow")
    tracking_mode = tracking.add_mutually_exclusive_group(required=True)
    tracking_mode.add_argument("--bundle", type=Path)
    tracking_mode.add_argument("--reconcile", action="store_true")
    tracking.add_argument("--runtime-python", type=Path,
                          default=Path.home() / ".local/share/hyperreview/runtime/bin/python")
    tracking.add_argument("--database", type=Path,
                          default=Path.home() / ".local/share/hyperreview/mlflow/tracking.db")
    tracking.add_argument("--artifacts-root", type=Path,
                          default=Path.home() / ".local/share/hyperreview/mlflow/artifacts")
    tracking.add_argument("--spool-root", type=Path,
                          default=Path.home() / ".local/share/hyperreview/tracking-spool")
    tracking.add_argument("--timeout-seconds", type=int, default=120)
    feedback = commands.add_parser("feedback", help="Save a local assessment of one compact preview")
    feedback.add_argument("--bundle", required=True, type=Path)
    feedback.add_argument("--assessment", required=True, choices=("ok", "not_ok"))
    feedback.add_argument("--note")
    feedback.add_argument("--expected-preview-sha256")
    feedback.add_argument("--output-root", type=Path,
                          default=Path.home() / ".local/share/hyperreview/feedback")
    publication = commands.add_parser("publish-plan", help="Check live PR state and prepare a local comment dry-run")
    publication.add_argument("--bundle", required=True, type=Path)
    publication.add_argument("--expected-preview-sha256", required=True)
    publication.add_argument("--review-gate-url",
                             help="Link to an already-created HyperReview review-gate thread")
    publication.add_argument("--output-root", type=Path,
                             default=Path.home() / ".local/share/hyperreview/publication-plans")
    gate_plan = commands.add_parser("review-gate-plan",
                                    help="Prepare a local plan for a changed-line review gate")
    gate_plan.add_argument("--repo", required=True)
    gate_plan.add_argument("--pr", required=True, type=int)
    gate_plan.add_argument("--path", required=True)
    gate_plan.add_argument("--line", required=True, type=int)
    gate_plan.add_argument("--expected-completion", required=True,
                           help="ISO 8601 UTC timestamp, for example 2026-10-19T12:00Z")
    gate_plan.add_argument("--output-root", type=Path,
                           default=Path.home() / ".local/share/hyperreview/review-gate-plans")
    gate = commands.add_parser("review-gate",
                               help="Create one explicitly authorized inline review-gate thread")
    gate.add_argument("--plan-dir", required=True, type=Path)
    gate.add_argument("--expected-plan-sha256", required=True)
    gate.add_argument("--expected-comment-sha256", required=True)
    gate.add_argument("--authorize-repository", required=True)
    gate.add_argument("--state-root", type=Path,
                      default=Path.home() / ".local/share/hyperreview/publication-state")
    publish = commands.add_parser("publish", help="Publish one explicitly authorized reviewed comment")
    publish.add_argument("--plan-dir", required=True, type=Path)
    publish.add_argument("--expected-plan-sha256", required=True)
    publish.add_argument("--expected-comment-sha256", required=True)
    publish.add_argument("--authorize-repository", required=True)
    publish.add_argument("--authorize-mode", required=True, choices=("comment",))
    publish.add_argument("--state-root", type=Path,
                         default=Path.home() / ".local/share/hyperreview/publication-state")
    pilot = commands.add_parser("pilot", help="Run controlled boundaries and prepare an unfilled human worksheet")
    pilot.add_argument("--compiler", required=True, type=Path)
    pilot.add_argument("--compiler-sha256", required=True)
    pilot.add_argument("--output-root", type=Path,
                       default=Path.home() / ".local/share/hyperreview/pilot")
    args = parser.parse_args()
    try:
        if args.command.startswith("publication-worker-"):
            import json
            import sqlite3
            from . import publication_worker
            from .launchd import LaunchdError
            from .worker import WorkerError
            from .tracking import TrackingError
            from .publication import PublicationError
            try:
                if args.command == "publication-worker-config":
                    destination = publication_worker.create_config(
                        preview_config=args.preview_config, repositories=args.authorize_repository,
                        mode=args.authorize_mode, state_root=args.state_root, output_root=args.output_root,
                        publication_state_root=args.publication_state_root,
                        interval_seconds=args.interval_seconds,
                        tracking_options={key: getattr(args, key) for key in
                                          ("runtime_python", "database", "artifacts_root", "spool_root")})
                    print(f"Publication worker config: {destination / 'config.json'}")
                    return 0
                if args.command == "publication-worker-launchd-plan":
                    destination = publication_worker.write_launchd_plan(
                        config_path=args.config, python=args.python, output_root=args.output_root)
                    print(f"Publication launchd plan: {destination / 'agent.plist'}")
                    print("Not installed; standing comment authority follows the reviewed configuration")
                    return 0
                result = (publication_worker.tick(args.config) if args.command.endswith("-tick")
                          else publication_worker.status(args.config))
                print(json.dumps(result, sort_keys=True))
                return 1 if result["status"] in ("delivery_failed", "capacity_reached") else 0
            except (WorkerError, LaunchdError, TrackingError, PublicationError,
                    StorageError, ContractError, sqlite3.Error,
                    OSError, ValueError, TypeError, KeyError):
                print("HyperReview: publication worker failed; inspect its private journal; remote outcome may require reconciliation", file=sys.stderr)
                return 1
        if args.command.startswith("worker-"):
            import json
            import sqlite3
            from .worker import WorkerError, create_config, run, status, tick
            from .launchd import LaunchdError, write_launchd_plan
            from .automatic_review_gate import GateError
            try:
                if args.command == "worker-config":
                    preview = None
                    review_gate = None
                    gate_refresh = None
                    declared_grants = None
                    if args.declarative_grants is not None:
                        declared_grants = _load_declarative_grants(args.declarative_grants)
                    if args.authorize_review_gates:
                        if not args.private_preview or not args.review_gate_repository:
                            parser.error("Review gates require private preview and explicit repository grants")
                        review_gate = {"repositories": args.review_gate_repository,
                                       "eta_seconds": args.review_gate_eta_seconds if args.review_gate_eta_seconds is not None else 600,
                                       "state_root": str(args.review_gate_state_root or
                                                         (Path.home() / ".local/share/hyperreview/automatic-review-gates"))}
                    elif any(value is not None for value in (args.review_gate_repository,
                                                             args.review_gate_eta_seconds,
                                                             args.review_gate_state_root)):
                        parser.error("Review gate options require --authorize-review-gates")
                    if args.gate_refresh_workflow:
                        if review_gate is None:
                            parser.error("Workflow refresh requires authorized review gates")
                        gate_refresh = {}
                        for item in args.gate_refresh_workflow:
                            try:
                                repo, target = item.split("=", 1)
                                workflow, ref = target.split("@", 1)
                            except ValueError:
                                parser.error("Expected REPO=WORKFLOW@REF")
                            if repo in gate_refresh:
                                parser.error("Duplicate workflow refresh repository")
                            gate_refresh[repo] = {"workflow": workflow, "ref": ref}
                    if args.private_preview:
                        if not args.allow_cloud_source or any(value is None for value in (
                                args.codex_executable, args.codex_sha256, args.compiler, args.compiler_sha256)):
                            parser.error("Private preview requires cloud acknowledgement and pinned Codex/compiler")
                        preview = {"allow_cloud_source": True,
                                   "codex_executable": str(args.codex_executable), "codex_sha256": args.codex_sha256,
                                   "compiler": str(args.compiler), "compiler_sha256": args.compiler_sha256,
                                   "model": args.model if args.model is not None else "gpt-6-luna",
                                   "reasoning_effort": args.reasoning_effort or "low",
                                   "timeout_seconds": args.preview_timeout_seconds if args.preview_timeout_seconds is not None else 180}
                    elif (args.allow_cloud_source or any(value is not None for value in (
                            args.codex_executable, args.codex_sha256, args.compiler, args.compiler_sha256,
                            args.model, args.reasoning_effort, args.preview_timeout_seconds))):
                        parser.error("Preview settings require --private-preview")
                    state_root = args.state_root or (Path.home() / ".local/share/hyperreview" /
                                                     ("preview-worker" if preview is not None else "worker"))
                    destination = create_config(repositories=args.repo, state_root=state_root,
                                                interval_seconds=args.interval_seconds,
                                                output_root=args.output_root, preview=preview,
                                                review_gate=review_gate, gate_refresh=gate_refresh,
                                                declarative_grants=declared_grants)
                    print(f"Worker config: {destination / 'config.json'}")
                    return 0
                if args.command == "worker-launchd-plan":
                    destination = write_launchd_plan(config_path=args.config, python=args.python,
                                                     output_root=args.output_root)
                    print(f"Launchd plan: {destination / 'agent.plist'}")
                    print("Not installed; authority follows the reviewed worker config")
                    return 0
                result = (run(args.config) if args.command == "worker-run" else
                          tick(args.config) if args.command == "worker-tick" else status(args.config))
                print(json.dumps(result, sort_keys=True))
                return 1 if result["status"] in ("failed", "preview_failed", "preview_capacity_reached") else 0
            except (WorkerError, LaunchdError, GateError, IntakeError, StorageError, ContractError,
                    sqlite3.Error, OSError, ValueError, TypeError, KeyError):
                print("HyperReview: worker operation failed; inspect the private journal; remote outcomes may require reconciliation",
                      file=sys.stderr)
                return 1
        if args.command == "publish-plan":
            from .publication import PublicationError, plan_publication
            try:
                destination, plan = plan_publication(
                    args.bundle, expected_preview_sha256=args.expected_preview_sha256,
                    output_root=args.output_root, review_gate_url=args.review_gate_url,
                    include_ci=True)
            except (PublicationError, IntakeError, StorageError, ContractError,
                    OSError, ValueError, KeyError, TypeError) as error:
                print(f"HyperReview: {type(error).__name__}; publication plan was not saved", file=sys.stderr)
                return 1
            print(f"Publication dry-run: {destination / 'plan.json'}")
            print(f"Comment draft: {destination / 'comment.md'}")
            print("Plan SHA256: " + hashlib.sha256((destination / "plan.json").read_bytes()).hexdigest())
            print("Comment SHA256: " + hashlib.sha256((destination / "comment.md").read_bytes()).hexdigest())
            print(f"Status: {plan['status']}; GitHub writes: 0")
            if plan["blockers"]:
                print("Blocked: " + ", ".join(plan["blockers"]))
            return 0 if plan["status"] == "ready" else 2
        if args.command == "review-gate-plan":
            from .review_gate import plan_review_gate
            from .publication import PublicationError
            try:
                destination, plan = plan_review_gate(
                    repository=args.repo, pr_number=args.pr, path=args.path, line=args.line,
                    expected_completion=args.expected_completion, output_root=args.output_root)
            except (PublicationError, IntakeError, StorageError, OSError,
                    ValueError, KeyError, TypeError) as error:
                print(f"HyperReview: {type(error).__name__}; review-gate plan was not saved",
                      file=sys.stderr)
                return 1
            print(f"Review-gate plan: {destination / 'plan.json'}")
            print(f"Comment draft: {destination / 'comment.md'}")
            print("Plan SHA256: " + hashlib.sha256((destination / "plan.json").read_bytes()).hexdigest())
            print("Comment SHA256: " + hashlib.sha256((destination / "comment.md").read_bytes()).hexdigest())
            print("Status: ready; GitHub writes: 0")
            return 0
        if args.command == "review-gate":
            from .review_gate import publish_review_gate
            from .publication import PublicationError
            try:
                receipt = publish_review_gate(
                    args.plan_dir, expected_plan_sha256=args.expected_plan_sha256,
                    expected_comment_sha256=args.expected_comment_sha256,
                    authorized_repository=args.authorize_repository, state_root=args.state_root)
            except (PublicationError, IntakeError, StorageError, OSError,
                    ValueError, KeyError, TypeError) as error:
                print(f"HyperReview: {type(error).__name__}; review gate was not confirmed",
                      file=sys.stderr)
                return 1
            print(f"Review gate: {receipt['status']}; {receipt['html_url']}")
            return 0 if receipt["status"] in ("created", "already_published") else 2
        if args.command == "publish":
            from .publication import PublicationError, publish_comment
            try:
                receipt = publish_comment(
                    args.plan_dir, expected_plan_sha256=args.expected_plan_sha256,
                    expected_comment_sha256=args.expected_comment_sha256,
                    authorized_repository=args.authorize_repository,
                    authorized_mode=args.authorize_mode, state_root=args.state_root)
            except (PublicationError, IntakeError, StorageError, OSError,
                    ValueError, KeyError, TypeError) as error:
                print(f"HyperReview: {type(error).__name__}; publication did not complete", file=sys.stderr)
                return 1
            print(f"Publication: {receipt['status']}; comment ID: {receipt['comment_id']}")
            return 0 if receipt["status"] in ("published", "already_published") else 2
        if args.command == "feedback":
            from .feedback import FeedbackError, save_feedback
            try:
                destination = save_feedback(
                    args.bundle, args.assessment, note=args.note,
                    expected_preview_sha256=args.expected_preview_sha256,
                    output_root=args.output_root)
            except (FeedbackError, StorageError, ContractError, OSError, ValueError, KeyError, TypeError) as error:
                print(f"HyperReview: {type(error).__name__}; feedback was not saved", file=sys.stderr)
                return 1
            print(f"Feedback saved: {destination / 'feedback.json'}")
            print(f"Assessment: {args.assessment}; local only; no publication performed")
            return 0
        if args.command == "pilot":
            from .pilot import run_pilot
            completed = run_pilot(args.compiler, args.compiler_sha256, args.output_root)
            print(f"Controlled cases: {completed['destination']}")
            print(f"Expected validator outcomes: {'matched' if completed['all_expected_outcomes_matched'] else 'FAILED'}")
            print("Human accuracy, missed violations and review time remain unmeasured")
            return 0 if completed["all_expected_outcomes_matched"] else 1
        if args.command == "track":
            from .tracking import TrackingError, pending_events, reconcile, update_bundle_tracking
            options = {"spool_root": args.spool_root, "runtime_python": args.runtime_python,
                       "database": args.database, "artifacts_root": args.artifacts_root,
                       "timeout_seconds": args.timeout_seconds}
            receipt = None
            try:
                if args.bundle:
                    event = update_bundle_tracking(args.bundle)
                else:
                    event = next(pending_events(args.spool_root), None)
                    if event is None:
                        print("Tracking outbox is empty")
                        return 0
                receipt = reconcile(event, **options)
                if args.bundle:
                    update_bundle_tracking(args.bundle, receipt)
                    from .render import render_preview, render_compact_preview
                    from .tracking import _atomic_bytes
                    request = read_json(args.bundle / "request.json")
                    result = read_json(args.bundle / "result.json", max_bytes=1024 * 1024)
                    compiler_receipt = read_json(args.bundle / "compiler-receipt.json")
                    diff = read_json(args.bundle / "diff.json", max_bytes=1024 * 1024)
                    preview = render_preview(request, result, compiler_receipt, diff,
                                             tracking_status="confirmed")
                    # Private bundle is operator-controlled; do not follow an artifact symlink.
                    preview_path = args.bundle / "preview.md"
                    if preview_path.is_symlink():
                        raise TrackingError("Preview output must not be a symlink")
                    compact_path = args.bundle / "preview-compact.md"
                    if compact_path.is_symlink():
                        raise TrackingError("Preview output must not be a symlink")
                    compact = render_compact_preview(
                        request, result, compiler_receipt, diff, tracking_status="confirmed")
                    _atomic_bytes(preview_path, preview)
                    _atomic_bytes(compact_path, compact)
                print(f"Tracking confirmed: run {receipt['run_id']}, trace {receipt['trace_id']}")
                print("Claims remain inferred; no publication performed")
                return 0
            except (TrackingError, StorageError, ContractError, OSError, ValueError, KeyError, TypeError) as error:
                status = "tracking confirmed; preview refresh incomplete" if receipt is not None else "tracking remains pending"
                detail = str(error) if isinstance(error, TrackingError) else type(error).__name__
                print(f"HyperReview: {detail}; {status}", file=sys.stderr)
                return 1
        if args.command == "compile":
            from .compiled_preview import PreviewError, compile_preview
            from .render import render_preview, render_compact_preview
            import json
            evidence = read_json(args.evidence)
            request = read_json(args.request)
            selection = request["source_selection"]
            rebuilt = prepare_request(evidence, max_source_bytes=selection["max_source_bytes"],
                                      include_paths=selection["include_paths"])
            if rebuilt != request:
                raise ContractError("Request does not match this evidence and selection")
            result = read_json(args.result, max_bytes=1024 * 1024)
            generation_receipt = read_json(args.generation_receipt)
            if (generation_receipt.get("stage") != "model_generated"
                    or generation_receipt.get("request_digest") != request["request_digest"]
                    or generation_receipt.get("result_digest") != digest(result)):
                raise ContractError("Generation receipt does not bind this request and result")
            try:
                compiled = compile_preview(request, result, compiler=args.compiler,
                                           compiler_sha256=args.compiler_sha256,
                                           timeout_seconds=args.timeout_seconds)
            except PreviewError as error:
                print(f"HyperReview: {error}; no validated preview saved", file=sys.stderr)
                return 1
            artifacts = compiled["artifacts"]
            semantic_diff = json.loads(artifacts["diff.json"])
            artifacts["preview.md"] = render_preview(request, result, compiled["receipt"], semantic_diff)
            artifacts["preview-compact.md"] = render_compact_preview(
                request, result, compiled["receipt"], semantic_diff)
            artifacts["evidence.json"] = encoded(evidence)
            artifacts["generation-receipt.json"] = encoded(generation_receipt)
            from uuid import uuid4
            artifacts["metadata.json"] = encoded({
                "schema": "hyperreview.preview.v1", "stage": "projections_validated",
                "tracking_correlation_id": str(uuid4()), "tracking_status": "not_started",
                "request_digest": request["request_digest"], "result_digest": digest(result),
                "delivery_mode": "preview", "attempt": 1,
            })
            destination = write_bundle(artifacts, args.output_root)
            print(f"Validated structural preview: {destination / 'preview-compact.md'}")
            print("Stage: projections_validated; claims remain inferred; tracking not started")
            return 0
        if args.command == "generate":
            from .local_provider import DEFAULT_CONTEXT_TOKENS, ProviderConfig, ProviderError, generate
            request = read_json(args.request)
            if args.provider == "codex":
                from .codex_provider import CodexConfig, CodexError, generate as generate_codex
                if not args.allow_cloud_source:
                    parser.error("Codex requires --allow-cloud-source to acknowledge source transmission")
                if any(value is not None for value in
                       (args.endpoint, args.instruction_role, args.context_tokens, args.max_tokens)):
                    parser.error("Codex does not accept local HTTP endpoint, role, context or output-token options")
                config = CodexConfig(model=args.model or "gpt-6-luna",
                                     reasoning_effort=args.reasoning_effort or "low",
                                     executable=str(args.codex_executable) if args.codex_executable is not None else None,
                                     isolate_process=args.isolate_process,
                                     timeout_seconds=args.timeout_seconds,
                                     allow_cloud_source=args.allow_cloud_source)
                generator = generate_codex
                provider_errors = (CodexError,)
            else:
                if args.allow_cloud_source:
                    parser.error("--allow-cloud-source is only supported with --provider codex")
                if args.reasoning_effort is not None or args.codex_executable is not None or args.isolate_process:
                    parser.error("Codex executable and reasoning options require --provider codex")
                if not args.model:
                    parser.error("Local HTTP generation requires --model")
                endpoint = args.endpoint or {
                    "lmstudio": "http://127.0.0.1:1234/v1",
                    "ollama": "http://127.0.0.1:11434/api",
                }[args.provider]
                config = ProviderConfig(args.provider, endpoint, args.model,
                                        args.context_tokens if args.context_tokens is not None else DEFAULT_CONTEXT_TOKENS,
                                        args.max_tokens if args.max_tokens is not None else 1024,
                                        args.timeout_seconds, args.instruction_role or "system")
                generator = generate
                provider_errors = (ProviderError,)
            try:
                proposed = generator(request, config)
            except provider_errors as error:
                print(f"HyperReview: {error}; no result bundle saved", file=sys.stderr)
                return 1
            receipt = {**proposed["receipt"], "stage": "model_generated",
                       "hypercode_validation": "not_started", "tracking_status": "not_started"}
            destination = write_bundle({"request.json": encoded(request),
                                        "composition-plan.json": encoded(proposed["plan"]),
                                        "result.json": encoded(proposed["result"]),
                                        "receipt.json": encoded(receipt)}, args.output_root)
            print(f"Proposed result: {destination / 'result.json'}")
            print(f"Receipt: {destination / 'receipt.json'}")
            print("Stage: model_generated; Hypercode validation and tracking not started")
            return 0
        if args.command == "prepare":
            request = prepare_request(read_json(args.evidence),
                                      max_source_bytes=args.max_source_bytes,
                                      include_paths=args.include_path)
            destination = write_bundle({"request.json": encoded(request)}, args.output_root)
            print(f"Prepared request: {destination / 'request.json'}")
            print(f"Included records: {len(request['sources'])}; omissions: {len(request['omissions'])}")
            print("Stage: request_prepared; no provider or tracking call made")
            return 0
        declared_grants = None
        if args.declarative_grants is not None:
            declared_grants = _load_declarative_grants(args.declarative_grants)
        collector = collect_historical if args.command == "review-historical" else collect
        pack = (collector(args.repo, args.pr) if declared_grants is None else
                collector(args.repo, args.pr, declarative_grants=declared_grants))
        destination = save(pack, args.output_root)
    except (IntakeError, ContractError, StorageError, OSError, ValueError, KeyError, TypeError) as error:
        # API output and source text are never interpolated into diagnostics.
        print(f"HyperReview: {type(error).__name__}: intake did not complete", file=sys.stderr)
        if isinstance(error, (IntakeError, StorageError)):
            print(str(error), file=sys.stderr)
        return 1
    print(f"Evidence preview: {destination / 'preview.md'}")
    print(f"Pack: {destination / 'evidence.json'}")
    print("Stage: evidence_collected; architecture analysis and tracking not started")
    if args.command == "review-historical":
        print("Mode: historical read-only; GitHub writes: 0; publication disabled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
