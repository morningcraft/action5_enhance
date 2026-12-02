"""Foundation-owned, data-only GUI model bridge for native capabilities.

This module deliberately knows nothing about an OEM GUI toolkit.  A capability
may describe a small page tree as JSON; Foundation validates it, assigns the
only object identifiers, and later forwards bounded event requests.  Native
pointers, callbacks, and OEM objects never cross this boundary.
"""
from __future__ import annotations

import copy
import json
import re
import uuid
import time
from types import MappingProxyType
from typing import Any, Mapping


SCHEMA = "a5-gui-model/v1"
MAX_MODEL_BYTES = 16 * 1024
MAX_PAGES = 4
MAX_CONTROLS_PER_PAGE = 16
MAX_CONTROLS = 32
MAX_LOCAL_NAME = 32
MAX_TEXT = 512
_LOCAL_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RESERVED_IDS = frozenset({"root", "system", "factorymode", "debugpage"})


def _fail(message: str) -> None:
    raise ValueError(f"invalid GUI model: {message}")


def _plain_text(value: Any, field: str) -> str:
    if not isinstance(value, str):
        _fail(f"{field} must be a string")
    if len(value) > MAX_TEXT or any(ord(character) < 0x20 or ord(character) == 0x7F
                                for character in value):
        _fail(f"{field} contains disallowed text")
    return value


def _local_name(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _LOCAL_NAME.fullmatch(value):
        _fail(f"{field} must be a lowercase local name")
    if value in _RESERVED_IDS:
        _fail(f"{field} is reserved")
    return value


def _exact_keys(value: Mapping[str, Any], required: set[str], optional: set[str], where: str) -> None:
    keys = set(value)
    if keys - required - optional or required - keys:
        _fail(f"{where} has unknown or missing keys")


def validate_model(value: Any) -> dict[str, Any]:
    """Validate and return an independent, strict GUI model dictionary.

    The result contains only JSON primitives and the schema declared by this
    module.  It can safely be serialized to a native worker boundary.
    """
    if not isinstance(value, dict):
        _fail("model must be an object")
    _exact_keys(value, {"schema", "pages"}, set(), "model")
    if value["schema"] != SCHEMA or not isinstance(value["pages"], list):
        _fail("wrong schema or pages")
    if len(value["pages"]) > MAX_PAGES:
        _fail("too many pages")

    pages: list[dict[str, Any]] = []
    page_ids: set[str] = set()
    total_controls = 0
    for page_index, page in enumerate(value["pages"]):
        if not isinstance(page, dict):
            _fail(f"page {page_index} must be an object")
        _exact_keys(page, {"id", "title", "controls"}, set(), f"page {page_index}")
        page_id = _local_name(page["id"], f"page {page_index} id")
        if page_id in page_ids:
            _fail("duplicate page id")
        page_ids.add(page_id)
        title = _plain_text(page["title"], f"page {page_id} title")
        controls_value = page["controls"]
        if not isinstance(controls_value, list) or len(controls_value) > MAX_CONTROLS_PER_PAGE:
            _fail(f"page {page_id} has too many controls")
        controls: list[dict[str, Any]] = []
        control_ids: set[str] = set()
        for control_index, control in enumerate(controls_value):
            if not isinstance(control, dict):
                _fail(f"control {control_index} must be an object")
            kind = control.get("kind")
            if kind not in {"label", "toggle", "button"}:
                _fail("unknown control kind")
            required = {"id", "kind", "label"}
            if kind in {"label", "toggle"}:
                required.add("value")
            _exact_keys(control, required, {"enabled"}, f"control {control_index}")
            control_id = _local_name(control["id"], f"control {control_index} id")
            if control_id in control_ids:
                _fail(f"duplicate control id in {page_id}")
            control_ids.add(control_id)
            sanitized: dict[str, Any] = {
                "id": control_id,
                "kind": kind,
                "label": _plain_text(control["label"], f"control {control_id} label"),
            }
            if kind == "label":
                sanitized["value"] = _plain_text(control["value"], f"control {control_id} value")
            elif kind == "toggle":
                if type(control["value"]) is not bool:
                    _fail(f"control {control_id} toggle value must be boolean")
                sanitized["value"] = control["value"]
            if "enabled" in control:
                if type(control["enabled"]) is not bool:
                    _fail(f"control {control_id} enabled must be boolean")
                sanitized["enabled"] = control["enabled"]
            controls.append(sanitized)
        total_controls += len(controls)
        if total_controls > MAX_CONTROLS:
            _fail("too many controls")
        pages.append({"id": page_id, "title": title, "controls": controls})

    result = {"schema": SCHEMA, "pages": pages}
    try:
        encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, UnicodeError) as exc:
        _fail(f"not JSON serializable: {exc}")
    if len(encoded) > MAX_MODEL_BYTES:
        _fail("model exceeds 16 KiB")
    return result


class GuiPageBridge:
    """Own small, isolated page models for operator-approved capability archives."""

    def __init__(self, bindings: Mapping[str, str]):
        approved: dict[str, str] = {}
        for package_id, archive_sha256 in bindings.items():
            from capability_manifest import identifier
            identifier(package_id)
            if not isinstance(archive_sha256, str) or not _SHA256.fullmatch(archive_sha256):
                raise ValueError("GUI binding must use a lowercase SHA-256")
            approved[package_id] = archive_sha256
        self.bindings = MappingProxyType(approved)
        self._models: dict[str, dict[str, Any]] = {}
        self._revisions: dict[str, int] = {}
        self._generations: dict[str, str] = {}

    def _require_owner(self, package: str) -> str:
        if package not in self.bindings:
            raise ValueError("package has no operator-approved GUI binding")
        return self.bindings[package]

    @staticmethod
    def _object_id(package: str, page_id: str, control_id: str) -> str:
        return f"sdk/{package}/{page_id}/{control_id}"

    def mount(self, package: str, model: Any, expected_revision: int | None = None, deadline: float | None = None) -> dict[str, Any]:
        """Atomically replace one package's model after ownership/CAS checks."""
        archive_sha256 = self._require_owner(package)
        current = self._revisions.get(package)
        if expected_revision is not None and (type(expected_revision) is not int or current != expected_revision):
            raise ValueError("stale GUI model revision")
        sanitized = validate_model(model)  # validate before any model mutation
        revision = (current or 0) + 1
        if deadline is not None and time.monotonic()>=deadline:raise TimeoutError("GUI model deadline exceeded before commit")
        if package not in self._models:self._generations[package]=uuid.uuid4().hex
        self._models[package] = sanitized
        self._revisions[package] = revision
        return self._snapshot_one(package, archive_sha256)

    def _snapshot_one(self, package: str, archive_sha256: str) -> dict[str, Any]:
        model = self._models[package]
        pages = copy.deepcopy(model["pages"])
        for page in pages:
            for control in page["controls"]:
                control["object_id"] = self._object_id(package, page["id"], control["id"])
        return {"schema": SCHEMA, "package_id": package, "archive_sha256": archive_sha256,
                "revision": self._revisions[package], "generation": self._generations[package], "pages": pages}

    def snapshot(self, package: str | None = None) -> dict[str, Any]:
        """Return one package snapshot or every mounted package, never live state."""
        if package is not None:
            archive_sha256 = self._require_owner(package)
            if package not in self._models:
                raise ValueError("package has no mounted GUI model")
            return self._snapshot_one(package, archive_sha256)
        return {package_id: self._snapshot_one(package_id, self.bindings[package_id])
                for package_id in sorted(self._models)}

    def event_request(self, package: str, page_id: str, control_id: str, event: str,
                      value: Any = None, revision: int | None = None, generation: str | None = None) -> dict[str, Any]:
        """Create a bounded data-only event request; no callback is invoked here."""
        self._require_owner(package)
        if package not in self._models:
            raise ValueError("package has no mounted GUI model")
        if generation is not None and generation != self._generations[package]:raise ValueError("stale GUI generation")
        if revision is not None and (type(revision) is not int or revision != self._revisions[package]):
            raise ValueError("stale GUI event revision")
        page_id = _local_name(page_id, "page id")
        control_id = _local_name(control_id, "control id")
        page = next((item for item in self._models[package]["pages"] if item["id"] == page_id), None)
        if page is None:
            raise ValueError("page is not owned by package")
        control = next((item for item in page["controls"] if item["id"] == control_id), None)
        if control is None:
            raise ValueError("control is not owned by package")
        if control.get("enabled", True) is False:
            raise ValueError("control is disabled")
        if control["kind"] == "label":
            raise ValueError("labels cannot receive callbacks")
        if control["kind"] == "toggle":
            if event != "toggle" or type(value) is not bool:
                raise ValueError("toggle requires toggle event and boolean value")
            return {"schema": SCHEMA, "kind": "event", "page_id": page_id,
                    "control_id": control_id, "event": event, "value": value,
                    "revision": self._revisions[package], "generation": self._generations[package]}
        if event != "activate" or value is not None:
            raise ValueError("button requires activate event without value")
        return {"schema": SCHEMA, "kind": "event", "page_id": page_id,
                "control_id": control_id, "event": event,
                "revision": self._revisions[package], "generation": self._generations[package]}

    def remove(self, package: str) -> None:
        """Remove exactly the calling package's Foundation-owned page objects."""
        self._require_owner(package)
        self._models.pop(package, None)
        self._revisions.pop(package, None)
        self._generations.pop(package, None)
