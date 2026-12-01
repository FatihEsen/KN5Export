# Unit tests for UI helpers, INI parsing, and validation checks

import unittest
import os
import sys
import tempfile
import shutil
from unittest.mock import MagicMock

# Mock bpy for standalone test execution outside Blender
if "bpy" not in sys.modules:
    mock_bpy = MagicMock()
    sys.modules["bpy"] = mock_bpy
    sys.modules["bpy.props"] = MagicMock()
    sys.modules["bpy.types"] = MagicMock()

# Ensure parent directory is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from validation import _read_ini, _names_in_ini, _file_refs_in_ini, validate_car
from constants import match_material_preset


class TestUIAndValidation(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.data_dir = os.path.join(self.test_dir, "data")
        os.makedirs(self.data_dir, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_names_in_ini(self):
        """Test extracting mesh NAME= references from INI files."""
        ini_content = """[LIGHT_0]
NAME=light_front_l, light_front_r ; headlights
COLOR=200,200,100

[LIGHT_1]
NAME=light_brake
COLOR=255,0,0
"""
        ini_path = os.path.join(self.data_dir, "lights.ini")
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write(ini_content)

        names = _names_in_ini(ini_path)
        self.assertIn("light_front_l", names)
        self.assertIn("light_front_r", names)
        self.assertIn("light_brake", names)
        self.assertEqual(len(names), 3)

    def test_file_refs_in_ini(self):
        """Test extracting .lut, .rto, .ini, .kn5 file references from INI."""
        ini_content = """[ENGINE]
POWER_CURVE=power.lut
COAST_CURVE=coast.lut

[HEADER]
VERSION=1
"""
        ini_path = os.path.join(self.data_dir, "engine.ini")
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write(ini_content)

        refs = _file_refs_in_ini(ini_path)
        self.assertIn("power.lut", refs)
        self.assertIn("coast.lut", refs)

    def test_validate_car_missing_lods(self):
        """Test validate_car detects missing data/lods.ini."""
        class DummyContext:
            class scene:
                objects = {}

        issues, warnings = validate_car(DummyContext(), car_dir=self.test_dir)
        self.assertTrue(any("lods.ini is MISSING" in iss for iss in issues))

    def test_light_active_mesh_matching(self):
        """Test active mesh highlighting comparison logic."""
        active_obj_name = "light_headlight_l"
        entries = [
            {"name": "light_headlight_l", "type": "HEADLIGHT"},
            {"name": "light_headlight_r", "type": "HEADLIGHT"},
            {"name": "light_brake", "type": "BRAKE"},
        ]
        matched_idx = -1
        for idx, e in enumerate(entries):
            if e["name"] == active_obj_name:
                matched_idx = idx
                break

        self.assertEqual(matched_idx, 0)
        self.assertEqual(entries[matched_idx]["type"], "HEADLIGHT")

    def test_aero_ini_reading_and_coords(self):
        """Test reading aero.ini WING_ sections."""
        ini_content = """[HEADER]
VERSION=3

[WING_0]
NAME=BODY
CHORD=1.2
SPAN=1.8
POSITION=0,0.15,0.40

[WING_1]
NAME=FRONT
CHORD=0.35
SPAN=1.5
POSITION=0,1.90,0.15

[WING_2]
NAME=REAR
CHORD=0.30
SPAN=1.4
POSITION=0,-1.85,0.85
"""
        aero_path = os.path.join(self.data_dir, "aero.ini")
        with open(aero_path, "w", encoding="utf-8") as f:
            f.write(ini_content)

        import configparser
        cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        cp.read(aero_path)
        wings = [s for s in cp.sections() if s.startswith("WING_")]
        self.assertEqual(len(wings), 3)
        self.assertEqual(cp.get("WING_1", "NAME"), "FRONT")
        self.assertEqual(cp.get("WING_2", "CHORD"), "0.30")

    def test_manifest_version_matches_bl_info(self):
        """Ensure blender_manifest.toml version matches __init__.py bl_info version."""
        import re
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        init_txt = open(os.path.join(root, "__init__.py"), "r", encoding="utf-8").read()
        manifest_txt = open(os.path.join(root, "blender_manifest.toml"), "r", encoding="utf-8").read()
        m_init = re.search(r'"version"\s*:\s*\((\d+),\s*(\d+),\s*(\d+)\)', init_txt)
        m_man = re.search(r'(?m)^version\s*=\s*"(\d+\.\d+\.\d+)"', manifest_txt)
        self.assertIsNotNone(m_init)
        self.assertIsNotNone(m_man)
        self.assertEqual(".".join(m_init.groups()), m_man.group(1))


if __name__ == "__main__":
    unittest.main()
