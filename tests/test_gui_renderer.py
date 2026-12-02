"""Offline tests for the Foundation data-only GUI renderer boundary."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "foundation" / "runtime"))

from capability_gui import GuiPageBridge, SCHEMA
from capability_renderer import CapabilityRenderer, DISPLAY_LIST_SCHEMA


SHA_A = "a" * 64
SHA_B = "b" * 64


def model(toggle=True):
    return {"schema": SCHEMA, "pages": [{"id": "look", "title": "Look", "controls": [
        {"id": "caption", "kind": "label", "label": "Status", "value": "ready"},
        {"id": "enabled", "kind": "toggle", "label": "Enabled", "value": toggle},
        {"id": "apply", "kind": "button", "label": "Apply"},
    ]}]}


class RendererTests(unittest.TestCase):
    def setUp(self):
        self.bridge = GuiPageBridge({"first": SHA_A, "second": SHA_B})
        self.renderer = CapabilityRenderer({"first": SHA_A, "second": SHA_B})

    def test_mount_update_toggle_and_unmount(self):
        first = self.bridge.mount("first", model())
        display = self.renderer.mount(first)
        self.assertEqual(display["schema"], DISPLAY_LIST_SCHEMA)
        self.assertEqual(display["pages"][0]["type"], "page")
        self.assertEqual(display["pages"][0]["controls"][1], {
            "type": "toggle", "object_id": "sdk/first/look/enabled", "label": "Enabled",
            "enabled": True, "value": True,
        })
        changed = self.bridge.mount("first", model(False), expected_revision=1)
        self.assertFalse(self.renderer.update(changed)["pages"][0]["controls"][1]["value"])
        copy = self.renderer.snapshot("first")
        copy["pages"].clear()
        self.assertEqual(len(self.renderer.snapshot("first")["pages"]), 1)
        self.renderer.unmount("first")
        with self.assertRaises(ValueError):
            self.renderer.snapshot("first")

    def test_two_owners_and_explicit_generation_remount(self):
        first = self.bridge.mount("first", model())
        second = self.bridge.mount("second", model())
        self.renderer.mount(first)
        self.renderer.mount(second)
        self.renderer.unmount("first")
        self.assertEqual(self.renderer.snapshot("second")["package_id"], "second")
        self.bridge.remove("first")
        fresh = self.bridge.mount("first", model())
        self.assertNotEqual(first["generation"], fresh["generation"])
        self.renderer.mount(fresh)
        with self.assertRaisesRegex(ValueError, "already mounted"):
            self.renderer.mount(fresh)

    def test_stale_bridge_events_and_renderer_updates_are_rejected(self):
        first = self.bridge.mount("first", model())
        self.renderer.mount(first)
        # GuiPageBridge itself refuses stale user events before any renderer.
        self.bridge.mount("first", model(False), expected_revision=1)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.bridge.event_request("first", "look", "enabled", "toggle", True,
                                      revision=1, generation=first["generation"])
        with self.assertRaisesRegex(ValueError, "nonmonotonic"):
            self.renderer.update(first)
        replacement = self.bridge.snapshot("first")
        replacement["generation"] = "0" * 32
        with self.assertRaisesRegex(ValueError, "generation"):
            self.renderer.update(replacement)

    def test_forged_pointer_cross_owner_and_extra_model_data_are_rejected(self):
        source = self.bridge.mount("first", model())
        forged = self.bridge.snapshot("first")
        forged["pages"][0]["controls"][1]["object_id"] = "sdk/second/look/enabled"
        with self.assertRaisesRegex(ValueError, "object_id"):
            self.renderer.mount(forged)
        extra = self.bridge.snapshot("first")
        extra["pages"][0]["controls"][0]["native_pointer"] = 123
        with self.assertRaises(ValueError):
            self.renderer.mount(extra)
        self.assertEqual(source["package_id"], "first")

    def test_huge_page_or_control_models_are_rejected_by_model_limits(self):
        huge_pages = {"schema": SCHEMA, "pages": [
            {"id": f"page{i}", "title": "x", "controls": []} for i in range(5)
        ]}
        with self.assertRaises(ValueError):
            self.bridge.mount("first", huge_pages)
        huge_controls = {"schema": SCHEMA, "pages": [{"id": "many", "title": "x", "controls": [
            {"id": f"c{i}", "kind": "button", "label": "x"} for i in range(17)
        ]}]}
        with self.assertRaises(ValueError):
            self.bridge.mount("first", huge_controls)


if __name__ == "__main__":
    unittest.main()
