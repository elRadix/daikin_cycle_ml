"""Offline resolver fixtures: a stable alias or nightly is never a January beta."""

from __future__ import annotations

import unittest

from scripts import ha_compat as compat


class TestJanuaryCompatibility(unittest.TestCase):
    def test_selects_only_real_january_beta(self):
        for version in ("2026.12.3", "2027.1.0.dev202612250215", "2027.2.0b0",
                        "2027.1.0", "2027.1.0rc1"):
            with self.subTest(version=version):
                self.assertIsNone(compat.select(version, "2026.12.3")[0])
                self.assertEqual(len(compat.matrix(version, "2026.12.3")), 2)
        self.assertEqual(compat.select("2027.1.0b0", "2026.12.3"),
                         ("2027.1.0b0", "2027.1-prerelease"))
        self.assertEqual(len(compat.matrix("2027.1.0b0", "2026.12.3")), 4)

    def test_prefers_real_january_stable(self):
        self.assertEqual(compat.select("2027.1.0b3", "2027.1.0"),
                         ("2027.1.0", "2027.1-stable"))
        self.assertEqual(compat.select("2027.1.0b3", "2027.1.1"),
                         ("2027.1.1", "2027.1-stable"))

    def test_exact_x86_64_channel(self):
        data = {"channel": "beta", "homeassistant": {
            compat.MACHINE: "2027.1.0b0", "default": "2026.12.3"}}
        self.assertEqual(compat.channel_version(data, "beta"), "2027.1.0b0")
        with self.assertRaises(ValueError):
            compat.channel_version(data, "stable")
        with self.assertRaises(KeyError):
            compat.channel_version({"channel": "beta", "homeassistant": {}}, "beta")
        data["homeassistant"][compat.MACHINE] = "2027.1.0b0\n"
        with self.assertRaises(ValueError):
            compat.channel_version(data, "beta")

    def test_exact_runtime_version(self):
        compat.verified_version("2027.1.0b0", "2027.1.0b0")
        with self.assertRaises(ValueError):
            compat.verified_version("2027.1.0b0", "2026.12.3")

    def test_official_digest_only(self):
        digest = "sha256:" + "a" * 64
        self.assertEqual(compat.pinned_image("2027.1.0b0", compat.IMAGE + "@" + digest),
                         compat.IMAGE + ":2027.1.0b0@" + digest)
        for invalid in ("example.org/core@" + digest, compat.IMAGE + "@sha256:abc"):
            with self.assertRaises(ValueError):
                compat.pinned_image("2027.1.0b0", invalid)


if __name__ == "__main__":
    unittest.main()
