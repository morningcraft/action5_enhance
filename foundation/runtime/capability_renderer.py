"""Foundation-owned offline GUI display-list renderer.

This is deliberately *not* an OEM GUI adapter.  It accepts only a snapshot
from :class:`capability_gui.GuiPageBridge`, verifies its host-owned object
identifiers, and converts it into JSON primitives for a future target-gated
renderer.  No OEM pointers, callbacks, file/URL access, or shell boundary is
present here.
"""
from __future__ import annotations

import copy
import json
import re
from types import MappingProxyType
from typing import Any, Mapping

from capability_gui import SCHEMA, validate_model
from capability_manifest import identifier


DISPLAY_LIST_SCHEMA = "a5-foundation-display-list/v1"
MAX_DISPLAY_LIST_BYTES = 32 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GENERATION = re.compile(r"^[0-9a-f]{32}$")


def _fail(message: str) -> None:
    raise ValueError(f"invalid GUI renderer snapshot: {message}")


def _exact_keys(value: Mapping[str, Any], expected: set[str], where: str) -> None:
    if set(value) != expected:
        _fail(f"{where} has unknown or missing keys")


class CapabilityRenderer:
    """Bounded, data-only display-list store for approved package snapshots.

    A package can be mounted once per generation.  A replacement must arrive
    through ``update`` with the immediately following revision and matching
    generation.  To accept a new generation, callers must explicitly unmount
    the old one first.  This is an offline contract only; OEM mounting remains
    target-gated and is intentionally not represented by an API here.
    """

    def __init__(self, bindings: Mapping[str, str]):
        approved: dict[str, str] = {}
        for package_id, archive_sha256 in bindings.items():
            identifier(package_id)
            if not isinstance(archive_sha256, str) or not _SHA256.fullmatch(archive_sha256):
                raise ValueError("renderer binding must use a lowercase SHA-256")
            approved[package_id] = archive_sha256
        self.bindings = MappingProxyType(approved)
        self._mounted: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _object_id(package_id: str, page_id: str, control_id: str) -> str:
        return f"sdk/{package_id}/{page_id}/{control_id}"

    def _validated_snapshot(self, snapshot: Any) -> tuple[str, dict[str, Any]]:
        if not isinstance(snapshot, dict):
            _fail("snapshot must be an object")
        _exact_keys(snapshot, {
            "schema", "package_id", "archive_sha256", "revision", "generation", "pages",
        }, "snapshot")
        package_id = snapshot["package_id"]
        if not isinstance(package_id, str) or package_id not in self.bindings:
            _fail("package has no renderer binding")
        if snapshot["schema"] != SCHEMA:
            _fail("wrong schema")
        if snapshot["archive_sha256"] != self.bindings[package_id]:
            _fail("archive hash does not match package binding")
        if type(snapshot["revision"]) is not int or snapshot["revision"] < 1:
            _fail("revision must be a positive integer")
        if not isinstance(snapshot["generation"], str) or not _GENERATION.fullmatch(snapshot["generation"]):
            _fail("generation must be a host generation token")
        if not isinstance(snapshot["pages"], list):
            _fail("pages must be a list")

        # Strip host object ids before reusing the bridge's strict model
        # validator.  We retain them separately and prove each was exactly the
        # id Foundation would have assigned; callers never choose an id.
        source_model: dict[str, Any] = {"schema": snapshot["schema"], "pages": []}
        source_ids: list[tuple[str, str, Any]] = []
        for page_index, page in enumerate(snapshot["pages"]):
            if not isinstance(page, dict):
                _fail(f"page {page_index} must be an object")
            _exact_keys(page, {"id", "title", "controls"}, f"page {page_index}")
            if not isinstance(page["controls"], list):
                _fail(f"page {page_index} controls must be a list")
            controls: list[dict[str, Any]] = []
            for control_index, control in enumerate(page["controls"]):
                if not isinstance(control, dict):
                    _fail(f"control {control_index} must be an object")
                if "object_id" not in control:
                    _fail("control is missing host object_id")
                clean = dict(control)
                object_id = clean.pop("object_id")
                controls.append(clean)
                source_ids.append((page["id"], clean.get("id"), object_id))
            source_model["pages"].append({"id": page["id"], "title": page["title"], "controls": controls})
        model = validate_model(source_model)
        for page_id, control_id, object_id in source_ids:
            expected = self._object_id(package_id, page_id, control_id)
            if object_id != expected:
                _fail("forged or cross-owner object_id")

        display_pages: list[dict[str, Any]] = []
        for page in model["pages"]:
            primitives: list[dict[str, Any]] = []
            for control in page["controls"]:
                primitive: dict[str, Any] = {
                    "type": "text" if control["kind"] == "label" else control["kind"],
                    "object_id": self._object_id(package_id, page["id"], control["id"]),
                    "label": control["label"],
                    "enabled": control.get("enabled", True),
                }
                if control["kind"] in {"label", "toggle"}:
                    primitive["value"] = control["value"]
                primitives.append(primitive)
            display_pages.append({
                "type": "page",
                "object_id": f"sdk/{package_id}/{page['id']}",
                "title": page["title"],
                "controls": primitives,
            })
        display_list = {
            "schema": DISPLAY_LIST_SCHEMA,
            "package_id": package_id,
            "archive_sha256": self.bindings[package_id],
            "revision": snapshot["revision"],
            "generation": snapshot["generation"],
            "pages": display_pages,
        }
        try:
            encoded = json.dumps(display_list, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, UnicodeError) as exc:
            _fail(f"display list is not JSON serializable: {exc}")
        if len(encoded) > MAX_DISPLAY_LIST_BYTES:
            _fail("display list exceeds 32 KiB")
        return package_id, display_list

    def mount(self, snapshot: Any) -> dict[str, Any]:
        """Accept the first valid snapshot for its package generation."""
        package_id, display_list = self._validated_snapshot(snapshot)
        if package_id in self._mounted:
            raise ValueError("package is already mounted; unmount before remount")
        self._mounted[package_id] = display_list
        return copy.deepcopy(display_list)

    def update(self, snapshot: Any) -> dict[str, Any]:
        """CAS-update one mounted package with its next bridge revision."""
        package_id, display_list = self._validated_snapshot(snapshot)
        current = self._mounted.get(package_id)
        if current is None:
            raise ValueError("package has no mounted display list")
        if display_list["generation"] != current["generation"]:
            raise ValueError("stale or replacement GUI generation")
        if display_list["revision"] != current["revision"] + 1:
            raise ValueError("nonmonotonic GUI revision")
        self._mounted[package_id] = display_list
        return copy.deepcopy(display_list)

    def unmount(self, package_id: str) -> None:
        """Remove only the named package's Foundation-owned display list."""
        if not isinstance(package_id, str) or package_id not in self.bindings:
            raise ValueError("package has no renderer binding")
        self._mounted.pop(package_id, None)

    def snapshot(self, package_id: str | None = None) -> dict[str, Any]:
        """Return deep-copied display-list state, never a live object."""
        if package_id is not None:
            if not isinstance(package_id, str) or package_id not in self.bindings:
                raise ValueError("package has no renderer binding")
            if package_id not in self._mounted:
                raise ValueError("package has no mounted display list")
            return copy.deepcopy(self._mounted[package_id])
        return {package: copy.deepcopy(self._mounted[package]) for package in sorted(self._mounted)}
