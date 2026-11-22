"""Pure policy helpers for signed Action 5 target-test candidates."""
import re

TARGET_CHANNEL = "local-target-test"
TARGET_PHASE = "A-four-package-migration"
TARGET_PROFILE = "ac204-b4deabe-5.15.123-ab602"
TARGET_VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-target\.[1-9][0-9]*\Z")
TARGET_ACTIVATION_POLICY = {
    "target_adapters": "disabled",
    "hardware_acceptance": "not-performed",
    "default_launcher": "target-test-offline-first",
}


def make_target_config(version, profile):
    """Return the complete, immutable public policy for a Phase A candidate."""
    return {
        "schema": 1,
        "version": version,
        "channel": TARGET_CHANNEL,
        "publishable": False,
        "profile": profile,
        "activation_policy": dict(TARGET_ACTIVATION_POLICY),
        "target_test": {
            "phase": TARGET_PHASE,
            "adapters": "disabled",
            "requires_operator_confirmation": True,
            "hardware_validated": False,
        },
    }


def validate_target_version(version):
    if not isinstance(version, str) or not TARGET_VERSION_RE.fullmatch(version):
        raise ValueError("invalid target-test version")
    return version


def validate_release_policy(payload):
    """Reject malformed or unsafe target-test policy fields without side effects."""
    if not isinstance(payload, dict):
        raise ValueError("target-test policy must be an object")
    if type(payload.get("schema")) is not int or payload["schema"] != 1:
        raise ValueError("target-test schema must be integer 1")
    version = payload.get("workbench", payload.get("version"))
    validate_target_version(version)
    if payload.get("profile") != TARGET_PROFILE:
        raise ValueError("invalid target-test profile")
    required = make_target_config(version, payload.get("profile"))
    for field in ("schema", "channel", "publishable", "profile", "activation_policy", "target_test", "version"):
        if payload.get(field) != required[field]:
            raise ValueError("invalid target-test policy field: " + field)
    if "workbench" in payload and payload["version"] != payload["workbench"]:
        raise ValueError("target-test version differs from workbench version")
    if "workbench" not in payload and set(payload) != set(required):
        raise ValueError("target-test config has unexpected fields")
    target = payload["target_test"]
    if type(payload["publishable"]) is not bool:
        raise ValueError("target-test publishable must be a boolean")
    for field in ("requires_operator_confirmation", "hardware_validated"):
        if type(target.get(field)) is not bool:
            raise ValueError("target-test " + field + " must be a boolean")
    return required
