"""Calendar releases throughout 2027: no stable alias or nightly counts as beta."""

from __future__ import annotations

import unittest

from scripts import ha_compat as compat


class TestForwardCompatibility(unittest.TestCase):
    def test_every_month_uses_current_stable_and_new_beta(self):
        for month in range(1, 13):
            previous = "2026.12.3" if month == 1 else f"2027.{month - 1}.2"
            beta = f"2027.{month}.0b0"
            with self.subTest(month=month):
                self.assertEqual(compat.select(beta, previous),
                                 (beta, f"2027.{month}-prerelease"))
                self.assertEqual(
                    [(row["branch"], row["version"]) for row in compat.matrix(beta, previous)],
                    [(branch, version) for branch in ("main", "beta") for version in (previous, beta)],
                )
                stable = f"2027.{month}.0"
                self.assertIsNone(compat.select(stable, stable)[0])
                # The prior beta becoming stale must not count as a prerelease.
                self.assertIsNone(compat.select(beta, stable)[0])
                self.assertEqual(
                    [row["version"] for row in compat.matrix(stable, stable)],
                    [stable, stable],
                )

    def test_alias_nightly_and_malformed_candidate_never_pass_as_beta(self):
        for version in ("2027.3.2", "2027.4.0.dev202703250215", "2027.4.0rc1",
                        "2027.3.0b2", "2027.13.0b0", "2027.04.0b0", "beta", "2027.4.0b-1"):
            with self.subTest(version=version):
                self.assertIsNone(compat.select(version, "2027.3.2")[0])
                self.assertEqual(len(compat.matrix(version, "2027.3.2")), 2)

    def test_newer_patch_beta_and_cross_year(self):
        self.assertEqual(compat.select("2027.2.2b1", "2027.2.1"),
                         ("2027.2.2b1", "2027.2-prerelease"))
        self.assertEqual(compat.select("2028.1.0b3", "2027.12.4"),
                         ("2028.1.0b3", "2028.1-prerelease"))
        self.assertEqual(compat.select("2028.12.0b12", "2028.11.3"),
                         ("2028.12.0b12", "2028.12-prerelease"))

    def test_invalid_stable_channel_fails_instead_of_falling_back(self):
        for invalid in ("stable", "2027.5.0b0", "2027.5.0.dev20270401", "2027.13.0"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compat.matrix("2027.6.0b0", invalid)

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
        with self.assertRaises(ValueError):
            compat.verified_version("2027.5.0.dev20270401", "2027.5.0.dev20270401")
        with self.assertRaises(ValueError):
            compat.verified_version("beta", "beta")
        compat.verified_version("2027.12.0", "2027.12.0")

    def test_official_digest_only(self):
        digest = "sha256:" + "a" * 64
        self.assertEqual(compat.pinned_image("2027.1.0b0", compat.IMAGE + "@" + digest),
                         compat.IMAGE + ":2027.1.0b0@" + digest)
        for invalid in ("example.org/core@" + digest, compat.IMAGE + "@sha256:abc"):
            with self.assertRaises(ValueError):
                compat.pinned_image("2027.1.0b0", invalid)


if __name__ == "__main__":
    unittest.main()
