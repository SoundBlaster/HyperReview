"""Check an opt-in, digest-only SpecDraft projection without reading the author's private notes."""

from .feedback import _parse_json_bytes
from .measurements import hex_id, private_input, require, sha


# The tuple order and speakers belong to the reviewed local SpecLink reader.
ORIGINS = (
    ("resume-frame", "human", "60abee6e690f44739f6dd9dc92d9d7c1"),
    ("resume-tolerance", "human", "42a928443da04db3b7f84326b02865c1"),
    ("resume-priority", "human", "eb324946dd4b48fa8329efb6369f18c1"),
    ("resume-diff-rules", "agent", "078c7332ded149788fecde0ae9d5fb16"),
    ("roadmap-m11", "agent", "9af87aa70a464ef4ab0aa68a31451912"),
)


def load(history, path, pin):
    raw = private_input(path, 4096)
    require(hex_id(pin) and sha(raw) == pin, "unbound_intent_projection")
    projection = _parse_json_bytes(raw.decode("utf-8"))
    data = history.data
    require(projection.keys() == {"schema", "node", "node_sha256", "criterion", "pointer", "entries"}
            and projection["schema"] == "speclink.resume_intent.v1" and projection["node"] == data["node"]
            and projection["node_sha256"] == data["provenance"]["node_sha256"]
            and projection["criterion"] == data["focus"]["criterion"] and projection["pointer"] == "/acceptance/0"
            and type(projection["entries"]) is list, "foreign_intent_projection")
    for entry, (name, speaker, revision) in zip(projection["entries"], ORIGINS, strict=True):
        require(hex_id(entry["source_sha256"]) and entry == dict(id=name, speaker=speaker, revision=revision,
                                                                source_sha256=entry["source_sha256"]),
                "unresolved_intent_address")
    return dict(status="projection_supplied", projection_sha256=pin, entries=projection["entries"],
                reader="Experiments/ResumePriority/intent.py", change_approval="not_inferred")
