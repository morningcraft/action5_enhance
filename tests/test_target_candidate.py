"""Unit coverage for the pure, test-only candidate policy contract."""
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
from candidate_policy import (TARGET_CHANNEL, TARGET_PROFILE, make_target_config, validate_release_policy, validate_target_version)


class TargetCandidatePolicyTests(unittest.TestCase):
    def config(self):
        return make_target_config("1.1.0-target.1", TARGET_PROFILE)

    def test_exact_phase_a_contract(self):
        payload = self.config()
        self.assertEqual(payload["channel"], TARGET_CHANNEL)
        self.assertFalse(payload["publishable"])
        self.assertEqual(payload["activation_policy"]["target_adapters"], "disabled")
        self.assertFalse(payload["target_test"]["hardware_validated"])
        self.assertEqual(validate_release_policy(payload), payload)

    def test_rejects_unsafe_or_missing_target_fields(self):
        for field, value in (
            ("publishable", True),
            ("channel", "local-candidate"),
            ("activation_policy", {"target_adapters": "enabled"}),
            ("target_test", {"phase": "A-four-package-migration", "adapters": "enabled", "requires_operator_confirmation": True, "hardware_validated": False}),
            ("target_test", {"phase": "A-four-package-migration", "adapters": "disabled", "requires_operator_confirmation": True, "hardware_validated": True}),
        ):
            payload = self.config(); payload[field] = value
            with self.assertRaises(ValueError):
                validate_release_policy(payload)

    def test_rejects_truthy_non_booleans_and_wrong_version_shape_is_builder_concern(self):
        payload = self.config(); payload["publishable"] = 0
        with self.assertRaises(ValueError): validate_release_policy(payload)
        payload = self.config(); payload["target_test"]["hardware_validated"] = 0
        with self.assertRaises(ValueError): validate_release_policy(payload)

    def test_strict_target_version(self):
        self.assertEqual(validate_target_version("1.1.0-target.1"), "1.1.0-target.1")
        for version in ("1.1.0-rc.1", "1.1.0-target.0", "1.1.0-target.01", "1.1.0-target.x"):
            with self.assertRaises(ValueError): validate_target_version(version)

    def test_rejects_bool_schema_wrong_profile_and_extra_config_field(self):
        payload = self.config(); payload["schema"] = True
        with self.assertRaises(ValueError): validate_release_policy(payload)
        payload = self.config(); payload["profile"] = "other-profile"
        with self.assertRaises(ValueError): validate_release_policy(payload)
        payload = self.config(); payload["unexpected"] = "no"
        with self.assertRaises(ValueError): validate_release_policy(payload)

