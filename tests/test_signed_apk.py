"""The fixture was built locally with aapt2 and apksigner. It contains no app code."""
import unittest
from pathlib import Path
from zipfile import ZipFile
from apk_extractor.core.apk_inspector import manifest, signing

FIXTURE = Path(__file__).parent / "fixtures/manifest-signed.apk"


class SignedFixture(unittest.TestCase):
    def test_binary_manifest(self):
        with ZipFile(FIXTURE) as apk:
            info = manifest(apk)
        self.assertEqual(info["label"], "REA Test")
        self.assertEqual(info["package"], "org.example.test")
        self.assertEqual(info["versionName"], "1.1")
        self.assertEqual(info["minSdkVersion"], "23")
        self.assertEqual(info["targetSdkVersion"], "35")
        self.assertEqual(info["compileSdkVersion"], "36")
        self.assertTrue(info["components"][0]["launcher"])
        self.assertEqual(info["components"][0]["exported"], "true")

    def test_signing(self):
        with ZipFile(FIXTURE) as apk:
            certs = signing(FIXTURE, apk)
        self.assertEqual({cert["scheme"] for cert in certs}, {"v1", "v2", "v3"})
        self.assertEqual({cert["subject"] for cert in certs}, {"CN=REA Test"})
        self.assertEqual({cert["sha256"] for cert in certs},
                         {"c338132602c0aa134e165739422f124a2c04d55ce62ac8bfac345a2add360419"})
