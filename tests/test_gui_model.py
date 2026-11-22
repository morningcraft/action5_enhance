"""Offline contract tests for the Foundation-owned GUI model bridge."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "foundation" / "runtime"))

from capability_gui import GuiPageBridge, SCHEMA, validate_model


SHA_A = "a" * 64
SHA_B = "b" * 64


def model(toggle=True, enabled=True):
    return {"schema": SCHEMA, "pages": [
        {"id": "look", "title": "Look", "controls": [
            {"id": "status", "kind": "label", "label": "Status", "value": "ready"},
            {"id": "enabled", "kind": "toggle", "label": "Enabled", "value": toggle,
             "enabled": enabled},
            {"id": "apply", "kind": "button", "label": "Apply"},
        ]},
    ]}


class GuiModelTests(unittest.TestCase):
    def setUp(self):
        self.bridge = GuiPageBridge({"first": SHA_A, "second": SHA_B})

    def test_mount_snapshot_and_events_are_data_only(self):
        snapshot = self.bridge.mount("first", model())
        self.assertEqual(snapshot["revision"], 1)
        control = snapshot["pages"][0]["controls"][1]
        self.assertEqual(control["id"], "enabled")
        self.assertEqual(control["object_id"], "sdk/first/look/enabled")
        event = self.bridge.event_request("first", "look", "enabled", "toggle", False, 1)
        self.assertEqual({k:v for k,v in event.items() if k!="generation"}, {"schema": SCHEMA, "kind": "event", "page_id": "look",
                                 "control_id": "enabled", "event": "toggle", "value": False,
                                 "revision": 1})
        self.assertEqual(self.bridge.event_request("first", "look", "apply", "activate", revision=1)["kind"], "event")

    def test_forged_oem_path_reserved_and_unknown_fields_are_rejected(self):
        forged = model()
        forged["pages"][0]["id"] = "oem/gui"
        with self.assertRaises(ValueError):
            validate_model(forged)
        reserved = model()
        reserved["pages"][0]["controls"][0]["id"] = "debugpage"
        with self.assertRaises(ValueError):
            validate_model(reserved)
        extra = model()
        extra["pages"][0]["controls"][0]["callback"] = "native-pointer"
        with self.assertRaises(ValueError):
            validate_model(extra)

    def test_overflow_duplicate_and_control_text_are_rejected(self):
        overflow = {"schema": SCHEMA, "pages": [
            {"id": f"p{i}", "title": "x", "controls": []} for i in range(5)]}
        with self.assertRaises(ValueError):
            validate_model(overflow)
        duplicate = model()
        duplicate["pages"][0]["controls"].append(
            {"id": "apply", "kind": "button", "label": "again"})
        with self.assertRaises(ValueError):
            validate_model(duplicate)
        controls = [{"id": f"c{i}", "kind": "label", "label": "x", "value": "x"}
                    for i in range(17)]
        with self.assertRaises(ValueError):
            validate_model({"schema": SCHEMA, "pages": [{"id": "many", "title": "x", "controls": controls}]})
        bad_text = model()
        bad_text["pages"][0]["title"] = "bad\ntext"
        with self.assertRaises(ValueError):
            validate_model(bad_text)

    def test_stale_cross_owner_disabled_and_label_requests_are_blocked(self):
        first = self.bridge.mount("first", model())
        self.bridge.mount("first", model(False), expected_revision=first["revision"])
        with self.assertRaises(ValueError):
            self.bridge.event_request("first", "look", "enabled", "toggle", True, revision=1)
        with self.assertRaises(ValueError):
            self.bridge.event_request("second", "look", "enabled", "toggle", True)
        with self.assertRaises(ValueError):
            self.bridge.event_request("first", "look", "status", "activate", revision=2)
        self.bridge.mount("second", model(enabled=False))
        with self.assertRaises(ValueError):
            self.bridge.event_request("second", "look", "enabled", "toggle", True, revision=1)
        with self.assertRaises(ValueError):
            self.bridge.event_request("first", "look", "apply", "activate", value=False, revision=2)

    def test_invalid_model_is_atomic_and_remove_preserves_other_owner(self):
        self.bridge.mount("first", model())
        self.bridge.mount("second", model())
        broken = model()
        broken["pages"][0]["controls"][1]["value"] = "yes"
        with self.assertRaises(ValueError):
            self.bridge.mount("first", broken, expected_revision=1)
        self.assertEqual(self.bridge.snapshot("first")["revision"], 1)
        self.bridge.remove("first")
        with self.assertRaises(ValueError):
            self.bridge.snapshot("first")
        second = self.bridge.snapshot("second")
        self.assertEqual(second["pages"][0]["controls"][1]["object_id"], "sdk/second/look/enabled")


    def test_replaced_generation_rejects_old_event_after_remount(self):
        first=self.bridge.mount("first",model())
        self.bridge.remove("first");second=self.bridge.mount("first",model())
        self.assertNotEqual(first["generation"],second["generation"])
        with self.assertRaisesRegex(ValueError,"generation"):
            self.bridge.event_request("first","look","enabled","toggle",True,1,first["generation"])


class GuiHeaderTests(unittest.TestCase):
    def test_header_declares_data_only_export_and_budgets(self):
        header = (ROOT / "foundation/sdk/include/a5_gui_model.h").read_text()
        self.assertIn('#include "a5_capability.h"', header)
        self.assertIn("a5_slot_gui_model", header)
        self.assertIn("A5_GUI_MODEL_INIT_BUDGET_MS 100u", header)
        self.assertIn("A5_GUI_MODEL_EVENT_BUDGET_MS 20u", header)



if __name__ == "__main__":
    unittest.main()
