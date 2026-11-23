"""Offline contract tests for the signed, preview-only Phase B policy."""
from pathlib import Path
import sys
import unittest


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
from candidate_policy import (PHASE_B_CHANNEL, PHASE_B_PHASE, TARGET_PROFILE,
                              make_phase_b_policy, make_target_config,
                              validate_phase_b_policy, validate_release_policy)


DIGEST = "a" * 64


class PhaseBPolicyTests(unittest.TestCase):
    def policy(self):
        return make_phase_b_policy("1.1.0-target.2", TARGET_PROFILE, DIGEST)

    def test_target_two_cohort_is_explicit_but_target_one_schema_is_unchanged(self):
        self.assertNotIn("cohort", make_target_config("1.1.0-target.1", TARGET_PROFILE))
        target_two = make_target_config("1.1.0-target.2", TARGET_PROFILE)
        self.assertEqual(set(target_two["cohort"]), {"foundation", "a5CLI", "photo-enhance", "devtools-ui"})
        self.assertEqual(set(target_two["cohort"].values()), {"0.5.2"})
        with self.assertRaises(ValueError):
            make_target_config("1.1.0-target.1", TARGET_PROFILE, target_two["cohort"])

    def test_exact_preview_only_contract(self):
        policy = self.policy()
        self.assertEqual(policy["channel"], PHASE_B_CHANNEL)
        self.assertEqual(policy["phase"], PHASE_B_PHASE)
        self.assertFalse(policy["publishable"])
        self.assertFalse(policy["hardware_validated"])
        self.assertEqual(policy["default_state"], "off")
        self.assertEqual(policy["adapters"], ["preview-frame"])
        self.assertEqual(policy["package"], {"id": "sdk-example-preview-marker", "version": "0.1.0", "archive_sha256": DIGEST})
        self.assertEqual(validate_phase_b_policy(policy), policy)

    def test_rejects_unsafe_policy_variants(self):
        cases = [
            ("channel", "local-target-test"),
            ("phase", "A-four-package-migration"),
            ("publishable", True),
            ("hardware_validated", True),
            ("requires_operator_confirmation", 1),
            ("adapters", ["preview-frame", "jpeg-return"]),
            ("adapters", ["jpeg-return"]),
            ("default_state", "on"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                policy = self.policy(); policy[field] = value
                with self.assertRaises(ValueError): validate_phase_b_policy(policy)

    def test_rejects_phase_a_masquerade_and_bad_native_pin(self):
        phase_a = make_target_config("1.1.0-target.2", TARGET_PROFILE)
        with self.assertRaises(ValueError): validate_phase_b_policy(phase_a)
        for digest in ("A" * 64, "short", 1):
            with self.subTest(digest=digest):
                with self.assertRaises(ValueError):
                    make_phase_b_policy("1.1.0-target.2", TARGET_PROFILE, digest)

    def test_target_release_policy_remains_phase_a_only(self):
        release = make_target_config("1.1.0-target.2", TARGET_PROFILE)
        release["workbench"] = release["version"]
        release["phase_b_policy"] = self.policy()
        self.assertEqual(validate_release_policy(release)["target_test"]["phase"], "A-four-package-migration")

    def test_target_two_candidate_assembly_requires_phase_b_preview_flag(self):
        # Candidate assembly, rather than the pure Phase A config, owns this
        # requirement so target-gate callers can still read the Phase A plan.
        source = (REPO / "tools" / "build-candidate.py").read_text()
        self.assertIn("1.1.0-target.2 requires --phase-b-preview", source)
        verifier = (REPO / "tools" / "verify-candidate.py").read_text()
        self.assertIn("1.1.0-target.2 requires the signed Phase B preview policy", verifier)

