"""Pure policy helpers for signed Action 5 target-test candidates."""
import re

TARGET_CHANNEL = "local-target-test"
TARGET_PHASE = "A-four-package-migration"
PHASE_B_CHANNEL = "local-target-test-adapter"
PHASE_B_PHASE = "B-adapter-acceptance"
TARGET_PROFILE = "ac204-b4deabe-5.15.123-ab602"
TARGET_VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-target\.[1-9][0-9]*\Z")
COHORT_IDS = ("foundation", "a5CLI", "photo-enhance", "devtools-ui")
PHASE_B_VERSIONS = frozenset(f"1.1.0-target.{number}" for number in (2,3,4,5,6))
CONTROLLER_TARGET_VERSIONS = frozenset(("1.1.0-target.5", "1.1.0-target.6"))
PHASE_B_PACKAGE = {"id": "sdk-example-preview-marker", "version": "0.1.0"}
TARGET_ACTIVATION_POLICY = {
    "target_adapters": "disabled",
    "hardware_acceptance": "not-performed",
    "default_launcher": "target-test-offline-first",
}


def _target_number(version):
    validate_target_version(version)
    return int(version.rsplit(".", 1)[1])


def _cohort(version, cohort):
    """Return the fixed four-package cohort for the target-test generation."""
    generation = _target_number(version)
    if generation == 1:
        if cohort is not None:
            raise ValueError("target.1 does not carry a cohort field")
        return None
    expected = {name: "0.5.2" for name in COHORT_IDS}
    if generation >= 5: expected["foundation"] = "0.5.3"
    if cohort is None:
        return expected
    if not isinstance(cohort, dict) or cohort != expected:
        raise ValueError("target-test requires the exact version-bound four-package cohort")
    return dict(cohort)


def make_target_config(version, profile, cohort=None):
    """Return the complete, immutable public policy for a Phase A candidate."""
    config = {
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
    selected = _cohort(version, cohort)
    if selected is not None:
        config["cohort"] = selected
    return config


def make_phase_b_policy(version, profile, archive_sha256, cohort=None):
    """Return the independent, preview-only Phase B test policy.

    This is deliberately not an activation request: it records an OFF default
    and the single signed example archive that a later confirmed session may
    consider.  It is valid only for the explicitly supported target.2 through target.6 version-bound cohorts.
    """
    if not isinstance(version,str) or version not in PHASE_B_VERSIONS:
        raise ValueError("Phase B preview policy requires an explicitly supported target.2 through target.6 version")
    if profile != TARGET_PROFILE:
        raise ValueError("invalid Phase B profile")
    selected = _cohort(version, cohort)
    if not isinstance(archive_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", archive_sha256):
        raise ValueError("invalid Phase B native archive digest")
    return {
        "schema": 1,
        "version": version,
        "channel": PHASE_B_CHANNEL,
        "phase": PHASE_B_PHASE,
        "profile": profile,
        "publishable": False,
        "hardware_acceptance": "not-performed",
        "hardware_validated": False,
        "requires_operator_confirmation": True,
        "default_state": "off",
        "adapters": ["preview-frame"],
        "package": {**PHASE_B_PACKAGE, "archive_sha256": archive_sha256},
        "cohort": selected,
    }


def validate_phase_b_policy(doc):
    """Strictly validate the standalone, signed preview-only Phase B policy."""
    fields = {"schema", "version", "channel", "phase", "profile", "publishable",
              "hardware_acceptance", "hardware_validated", "requires_operator_confirmation",
              "default_state", "adapters", "package", "cohort"}
    if not isinstance(doc, dict) or set(doc) != fields:
        raise ValueError("Phase B policy fields differ")
    package = doc.get("package")
    if not isinstance(package, dict) or set(package) != {"id", "version", "archive_sha256"}:
        raise ValueError("Phase B package fields differ")
    if type(doc.get("schema")) is not int or doc["schema"] != 1:
        raise ValueError("Phase B schema must be integer 1")
    for field in ("publishable", "hardware_validated", "requires_operator_confirmation"):
        if type(doc.get(field)) is not bool:
            raise ValueError("Phase B " + field + " must be a boolean")
    expected = make_phase_b_policy(doc.get("version"), doc.get("profile"), package.get("archive_sha256"), doc.get("cohort"))
    if doc != expected:
        raise ValueError("invalid Phase B preview policy")
    return expected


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
    cohort = payload.get("cohort") if _target_number(version) >= 2 else None
    required = make_target_config(version, payload.get("profile"), cohort)
    for field in ("schema", "channel", "publishable", "profile", "activation_policy", "target_test", "version", "cohort"):
        if field not in required and field not in payload:
            continue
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
