"""Private, offline replay. No GitHub credentials, model or worker state required."""

import argparse
from pathlib import Path

from . import intake, measurement_sources, publication, specification_metrics, speclink, symbol_graph, worker
from .feedback import FeedbackError
from .measurements import outcome_bundle, private_input, read_projection, render_suffix
from .storage import StorageError, write_bundle


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="profile", required=True)
    metrics = commands.add_parser("metrics")
    metrics.add_argument("--bundle", type=Path, required=True)
    metrics.add_argument("--preview-sha256", required=True)
    experiment = commands.add_parser("speclink")
    experiment.add_argument("--review-digest", required=True)
    symbols = commands.add_parser("symbols")
    symbols.add_argument("--base-sha", required=True)
    symbols.add_argument("--head-sha", required=True)
    symbols.add_argument("--before-bindings-sha256")
    symbols.add_argument("--after-bindings-sha256")
    symbols.add_argument("--unverified-selection", action="store_true",
                         help="Replay historical selections as addresses only, discarding role claims")
    outcomes = commands.add_parser("outcomes")
    outcomes.add_argument("--repository", required=True)
    outcomes.add_argument("--revision", required=True)
    outcomes.add_argument("--previous", type=Path, help="Compare criterion addresses only")
    outcomes.add_argument("--previous-sha256")
    outcomes.add_argument("--previous-revision")
    diff = commands.add_parser("outcome-diff", allow_abbrev=False)
    diff.add_argument("--repository", required=True)
    diff.add_argument("--output-root", type=Path, required=True)
    for side in ("base", "head"):
        diff.add_argument(f"--{side}-input", type=Path, required=True)
        diff.add_argument(f"--{side}-sha256", required=True)
        diff.add_argument(f"--{side}-sha", required=True)
        diff.add_argument(f"--{side}-scenarios", type=Path)
        diff.add_argument(f"--{side}-scenarios-sha256")
        diff.add_argument(f"--{side}-catalog", type=Path)
    summary = "Compare First with hypothetical Any on one Player.resume() recording, separate from IR and outcome-diff"
    semantic = commands.add_parser("semantic-diff", allow_abbrev=False, help=summary, description=summary)
    semantic.add_argument("--repository", required=True)
    semantic.add_argument("--revision", required=True)
    semantic.add_argument("--scenarios", type=Path, required=True)
    semantic.add_argument("--scenarios-sha256", required=True)
    semantic.add_argument("--catalog", type=Path, required=True)
    semantic.add_argument("--journal-root", type=Path, help="Private PlayerResume format 2 archive")
    for command in (metrics, experiment, symbols, outcomes, semantic):
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--sha256", required=True)
        command.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    failure = "Unavailable or mismatched measurement input"
    try:
        bundle = args.journal_root if args.profile == "semantic-diff" else getattr(args, "bundle", None)
        root = publication._safe_output_root(args.output_root, bundle)
        if args.profile == "metrics":
            projection = read_projection(args.bundle, args.preview_sha256)
            raw = private_input(args.input, specification_metrics.ARCHIVE_LIMIT)
            record = specification_metrics.collect(projection, raw, args.sha256)
            suffix = render_suffix(projection.review, [record])
            files = {"measurement.json": intake.encoded(record), "suffix.md": suffix.encode()}
        elif args.profile == "semantic-diff":
            from . import outcome_scenarios, semantic_diff
            failure = "Check the private history v2, its SHA-256, repository and execution commit"
            history = measurement_sources.local_history(args.input, args.sha256, args.repository, args.revision)
            failure = "Check the pinned scenarios, catalog and PlayerResume criterion binding"
            bdd = outcome_scenarios.load(history, args.scenarios, args.scenarios_sha256, args.catalog,
                                         validate_catalog=semantic_diff.validate_catalog)
            failure = "Check the PlayerResume policy, declaration mapping and recorded First verdicts"
            if args.journal_root is not None:
                failure = ("Check the format 2 plan, outcomes and attempt journals against the history. "
                           "Omit --journal-root for a history-only review")
            result = semantic_diff.review(history, bdd, args.journal_root)
            failure = "Check the private semantic diff output destination"
            files = {"semantic-diff.json": intake.encoded(result),
                     "semantic-diff.md": semantic_diff.render(result).encode()}
        elif args.profile == "outcome-diff":
            from . import outcome_revisions, outcome_revision_preview, outcome_scenarios
            base = measurement_sources.local_history(args.base_input, args.base_sha256,
                                                     args.repository, args.base_sha)
            head = measurement_sources.local_history(args.head_input, args.head_sha256,
                                                     args.repository, args.head_sha)
            inputs = [(args.base_scenarios, args.base_scenarios_sha256, args.base_catalog),
                      (args.head_scenarios, args.head_scenarios_sha256, args.head_catalog)]
            bdd = None
            if any(value is not None for side in inputs for value in side):
                if not all(all(side) for side in inputs):
                    parser.error("BDD comparison requires scenarios, SHA-256 and catalog on both sides")
                bdd = (outcome_scenarios.load(base, *inputs[0]), outcome_scenarios.load(head, *inputs[1]))
            result = outcome_revisions.compare_revisions(base, head, bdd=bdd)
            files = {"outcome-diff.json": intake.encoded(result),
                     "outcome-diff.md": outcome_revision_preview.render(result).encode()}
        elif args.profile == "outcomes":
            history = measurement_sources.local_history(args.input, args.sha256, args.repository, args.revision)
            previous = None
            pins = (args.previous, args.previous_sha256, args.previous_revision)
            if any(value is not None for value in pins):
                if not all(pins):
                    parser.error("Previous input requires both its digest and revision")
                previous = measurement_sources.local_history(args.previous, args.previous_sha256,
                                                             args.repository, args.previous_revision)
            files = outcome_bundle(history, previous)
        elif args.profile == "symbols":
            result = symbol_graph.compare(args.input, args.sha256, args.base_sha, args.head_sha,
                                          before_pin=args.before_bindings_sha256,
                                          after_pin=args.after_bindings_sha256,
                                          addresses_only=args.unverified_selection)
            files = {"symbols.json": intake.encoded(result),
                     "symbols.md": symbol_graph.render(result).encode()}
        else:
            report = speclink.decode(private_input(args.input, speclink.REPORT_LIMIT),
                                     args.sha256, args.review_digest)
            files = {"diagnostic.json": intake.encoded({"attributed": False, "result": report})}
        print(write_bundle(files, root))
    except (worker.WorkerError, StorageError, publication.PublicationError, FeedbackError,
            OSError, KeyError, ValueError, TypeError, RecursionError, OverflowError, AttributeError):
        parser.error(failure)


if __name__ == "__main__":
    main()
