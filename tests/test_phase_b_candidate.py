"""Offline contract tests for the signed, preview-only Phase B policy."""
from pathlib import Path
import sys
import unittest
import subprocess
import tempfile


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

    def test_target_two_and_three_candidate_assembly_require_phase_b_preview_flag(self):
        for version in ('1.1.0-target.2','1.1.0-target.3','1.1.0-target.4','1.1.0-target.5','1.1.0-target.6'):
            with self.subTest(version=version),tempfile.TemporaryDirectory() as work:
                output=Path(work)/'unused'
                result=subprocess.run([sys.executable,str(REPO/'tools/build-candidate.py'),'--target-test','--version',version,
                    '--packages',str(Path(work)/'missing-packages'),'--output',str(output),
                    '--signing-private-key',str(Path(work)/'missing-key'),
                    '--signing-public-key',str(Path(work)/'missing-public'),
                    '--signing-identity',str(Path(work)/'missing-identity')],capture_output=True,text=True)
                self.assertNotEqual(result.returncode,0)
                self.assertIn(version+' requires --phase-b-preview',result.stderr)
                self.assertFalse(output.exists())

    def test_target_three_policy_has_distinct_version_but_same_off_contract(self):
        two=self.policy();three=make_phase_b_policy('1.1.0-target.3',TARGET_PROFILE,DIGEST)
        self.assertEqual(validate_phase_b_policy(three),three)
        self.assertEqual({**two,'version':'1.1.0-target.3'},three)
        four=make_phase_b_policy('1.1.0-target.4',TARGET_PROFILE,DIGEST)
        self.assertEqual(validate_phase_b_policy(four),four)
        self.assertEqual({**three,'version':'1.1.0-target.4'},four)
        for version in ('1.1.0-target.1','1.1.0-target.7','1.1.0-rc.1'):
            with self.subTest(version=version),self.assertRaises(ValueError):
                make_phase_b_policy(version,TARGET_PROFILE,DIGEST)

    def test_target_five_changes_only_foundation_cohort(self):
        policy=make_phase_b_policy('1.1.0-target.5',TARGET_PROFILE,DIGEST)
        self.assertEqual(policy['cohort'],{name:('0.5.3' if name=='foundation' else '0.5.2') for name in ('foundation','a5CLI','photo-enhance','devtools-ui')})
        self.assertEqual(validate_phase_b_policy(policy),policy)
        for version in ('1.1.0-target.2','1.1.0-target.3','1.1.0-target.4'):
            self.assertEqual(set(make_target_config(version,TARGET_PROFILE)['cohort'].values()),{'0.5.2'})

    def test_target_six_keeps_five_cohort_and_exact_default_off_policy(self):
        five=make_phase_b_policy('1.1.0-target.5',TARGET_PROFILE,DIGEST)
        six=make_phase_b_policy('1.1.0-target.6',TARGET_PROFILE,DIGEST)
        self.assertEqual(six,{**five,'version':'1.1.0-target.6'})
        self.assertEqual(validate_phase_b_policy(six),six)
        config=make_target_config('1.1.0-target.6',TARGET_PROFILE)
        self.assertEqual(config['cohort'],five['cohort'])
        for field,value in [('version','1.1.0-target.7'),('publishable',True),('default_state','on'),('adapters',['preview-frame','jpeg-return'])]:
            with self.subTest(field=field),self.assertRaises(ValueError):validate_phase_b_policy({**six,field:value})
        changed={**six,'cohort':{**six['cohort'],'foundation':'0.5.2'}}
        with self.assertRaises(ValueError):validate_phase_b_policy(changed)
