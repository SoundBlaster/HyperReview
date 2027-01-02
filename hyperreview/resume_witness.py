"""One reviewable Swift case and its bounded provider observation. No program loading."""

from uuid import UUID

from . import player_journal
from .feedback import _parse_json_bytes
from .measurements import count, hex_id, private_input, require, sha
from .outcome_revisions import _identities


# Byte-for-byte contract with SpecLink's Experiments/ResumePriority/m11.py.
EXAMPLE = b'''import Foundation

@main
struct ResumePriority: Encodable {
    let run, operation: UUID
    let apiMS, playerFirstMS, apiFirstMS: Int
    let prior, first: Observation

    @MainActor
    static func main() throws {
        let playerFirstMS = 0
        let apiFirstMS = 42_000
        let player = Player(media: "clip-a", apiMS: 42_000, enabled: true, mode: .normal)
        let prior = try player.pause(Prior(media: "clip-a", positionMS: 0))
        guard prior.media == player.media, prior.positionMS == 0 else { throw Invalid.setup }

        let run = UUID()
        var first: Observation?
        let receipt = player.resume(run: run) { slot, operation, media, start in
            guard slot == .first, first == nil else { throw Invalid.capture }
            let shown = try Presentation.shared.present(media: media, startMS: start)
            first = Observation(slot: .first, operation: operation, frame: shown)
        }
        guard player.calls == 1, player.firstError == nil, player.laterError == nil,
              let first, first.operation == receipt.operation else { throw Invalid.capture }
        let capture = Self(run: run, operation: receipt.operation, apiMS: player.apiMS,
                           playerFirstMS: playerFirstMS, apiFirstMS: apiFirstMS,
                           prior: prior, first: first)
        FileHandle.standardOutput.write(try JSONEncoder().encode(capture))
    }

    enum Invalid: Error { case setup, capture }
}
'''
EXAMPLE_SHA256 = "35832c3c0286073baa35168d58843c967c16e2a58f14f1cde6daa05bc88b3b2b"
EXPECTED = dict(player_first=0, api_first=42000)


def _presentation(reading, slot, operation, previous):
    fields = {"media", "position_ms", "marker", "presented_time"}
    require(type(reading) is dict and reading.keys() == (fields | {"operation"} if slot == "first" else fields)
            and reading["media"] in player_journal.TAGS and reading.get("operation", operation) == operation)
    frame = dict(media=reading["media"], positionMS=reading["position_ms"], marker=reading["marker"],
                 presentedTime=reading["presented_time"], slot=slot, operation=operation, droppedBeforePresentation=0)
    return player_journal._frame(frame, slot, operation, previous)


def load(history, path, pin, reviewed):
    """Both pins come from the operator. No report or archive declares approval."""
    require(hex_id(pin) and reviewed == EXAMPLE_SHA256 == sha(EXAMPLE), "unreviewed_example")
    raw = private_input(path, 4096)
    require(sha(raw) == pin, "untrusted_example_result")
    record = _parse_json_bytes(raw.decode("utf-8"))
    data = history.data
    keys = ("schema repository commit node node_sha256 criterion pointer example_sha256 artifact_sha256 "
            "review run operation media api_ms prior expected_ms first")
    require(type(record) is dict and record.keys() == set(keys.split())
            and record["schema"] == "speclink.resume_priority.v1" and record["review"] == "reviewed_example"
            and record["repository"] == data["provenance"]["repository"] and hex_id(record["commit"], 40)
            and record["node"] == data["node"] and record["node_sha256"] == data["provenance"]["node_sha256"]
            and record["criterion"] == data["focus"]["criterion"] and record["pointer"] == "/acceptance/0"
            and record["example_sha256"] == EXAMPLE_SHA256 and hex_id(record["artifact_sha256"])
            and record["media"] == "clip-a" and count(record["api_ms"]) == 42000
            and record["expected_ms"] == EXPECTED and count(record["expected_ms"]["player_first"]) == 0
            and count(record["expected_ms"]["api_first"]) == 42000, "foreign_resume_witness")

    seen = set(_identities(history))
    for key in ("run", "operation"):
        require(str(UUID(record[key], version=4)) == record[key])
        player_journal._identity(record[key], seen)
    prior, first = record["prior"], record["first"]
    time = _presentation(prior, "prior", None, 0)
    require(prior["position_ms"] == 0 and prior["media"] == record["media"])
    _presentation(first, "first", record["operation"], time)
    return dict(attempt=player_journal._identity(record["operation"]), observation_sha256=pin,
                artifact_sha256=record["artifact_sha256"], commit=record["commit"],
                execution_scope=sha((record["run"] + record["operation"] + record["artifact_sha256"]).encode("ascii")),
                requested_media="clip-a",
                node_sha256=record["node_sha256"], criterion=record["criterion"], pointer=record["pointer"],
                session_scope="one_reviewed_player", review="reviewed_example", observer="presentation_marker",
                api_ms=42000, known_ms=0, target_ms=0, target_source="player",
                recorded=None, frames=[dict(slot="first", same_media=first["media"] == record["media"],
                                            ms=first["position_ms"])])
