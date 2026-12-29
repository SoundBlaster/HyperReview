"""Private, offline replay. No GitHub credentials, model or worker state required."""

import argparse
from pathlib import Path

from . import intake, publication, specification_metrics, speclink, symbol_graph, worker
from .feedback import FeedbackError
from .measurements import private_input, read_projection, render_suffix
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
    for command in (metrics, experiment, symbols):
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--sha256", required=True)
        command.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        root = publication._safe_output_root(args.output_root, getattr(args, "bundle", None))
        if args.profile == "metrics":
            projection = read_projection(args.bundle, args.preview_sha256)
            raw = private_input(args.input, specification_metrics.ARCHIVE_LIMIT)
            record = specification_metrics.collect(projection, raw, args.sha256)
            suffix = render_suffix(projection.review, [record])
            files = {"measurement.json": intake.encoded(record), "suffix.md": suffix.encode()}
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
        parser.error("Unavailable or mismatched measurement input")


if __name__ == "__main__":
    main()
