import os
import tempfile
import unittest

import bpy

from KN5Export import tools


def _clear_scene_lights_and_meshes():
    lp = bpy.context.scene.kn5_lights
    lp.entries.clear()
    lp.active_index = 0
    lp.search_query = ""
    lp.filter_group = "ALL"
    for obj in list(bpy.data.objects):
        if obj.name.startswith("TEST_L_"):
            bpy.data.objects.remove(obj, do_unlink=True)


def _make_mesh_obj(name: str):
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


class TestLightsSystem(unittest.TestCase):
    def setUp(self):
        bpy.ops.preferences.addon_enable(module="KN5Export")
        _clear_scene_lights_and_meshes()

    def tearDown(self):
        _clear_scene_lights_and_meshes()

    def test_all_22_light_types_and_preserved_enum_ids(self):
        self.assertEqual(len(tools._LIGHT_TYPE_SPECS), 22)
        prop = tools.KN5_LightEntry.bl_rna.properties["light_type"]
        enum_map = {item.identifier: item.value for item in prop.enum_items}

        expected_preserved = {
            "HEADLIGHT": 0,
            "BRAKE": 1,
            "TURN": 2,
            "DRL": 3,
            "FOG_FRONT": 4,
            "FOG_REAR": 5,
            "REVERSE": 6,
            "EXTRA_A": 7,
            "EXTRA_B": 8,
        }
        for key, val in expected_preserved.items():
            self.assertIn(key, enum_map)
            self.assertEqual(enum_map[key], val, f"{key} enum ID must stay {val}")

        expected_new = {
            "HIGHBEAM": 9,
            "PARKING": 10,
            "HAZARD": 11,
            "OPENDOORS": 12,
            "DASH": 13,
            "DASH_TURN": 14,
            "HANDBRAKE": 15,
            "ABS": 16,
            "TRACTIONCONTROL": 17,
            "EXTRA_C": 18,
            "EXTRA_D": 19,
            "EXTRA_E": 20,
            "EXTRA_F": 21,
        }
        for key, val in expected_new.items():
            self.assertIn(key, enum_map)
            self.assertEqual(enum_map[key], val, f"{key} enum ID must be {val}")

    def test_guess_light_type_classification(self):
        cases = {
            "SIGNAL_Indicator_Left": "DASH_TURN",
            "Dash_Cluster_Backlight": "DASH",
            "Light_Highbeam_L": "HIGHBEAM",
            "Light_Parking_Front": "PARKING",
            "Light_Hazard_Switch": "HAZARD",
            "Light_Dome_OpenDoor": "OPENDOORS",
            "Indicator_Handbrake": "HANDBRAKE",
            "Dash_ABS_Warning": "ABS",
            "Dash_TCS_Icon": "TRACTIONCONTROL",
            "Light_Extra_C": "EXTRA_C",
            "Light_Extra_D": "EXTRA_D",
            "Light_Extra_E": "EXTRA_E",
            "Light_Extra_F": "EXTRA_F",
        }
        for name, expected in cases.items():
            self.assertEqual(
                tools._guess_light_type(name, ""),
                expected,
                f"_guess_light_type({name!r}, '') expected {expected}",
            )

    def test_export_import_roundtrip_and_preserve_csp_sections(self):
        lp = bpy.context.scene.kn5_lights
        specs = [
            ("TEST_L_HEAD", "HEADLIGHT"),
            ("TEST_L_BRAKE", "BRAKE"),
            ("TEST_L_HIGH", "HIGHBEAM"),
            ("TEST_L_PARK", "PARKING"),
            ("TEST_L_DASH", "DASH"),
            ("TEST_L_DASHTURN_L", "DASH_TURN"),
            ("TEST_L_HB", "HANDBRAKE"),
            ("TEST_L_EX_C", "EXTRA_C"),
            ("TEST_L_EX_F", "EXTRA_F"),
        ]
        for mname, ltype in specs:
            obj = _make_mesh_obj(mname)
            entry = lp.entries.add()
            tools._init_light_entry_from_obj(entry, obj, ltype)

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = os.path.join(tmpdir, "data")
            ext_dir = os.path.join(tmpdir, "extension")
            os.makedirs(data_dir, exist_ok=True)
            os.makedirs(ext_dir, exist_ok=True)
            lights_ini = os.path.join(data_dir, "lights.ini")
            ext_ini = os.path.join(ext_dir, "ext_config.ini")

            with open(ext_ini, "w", encoding="utf-8") as f:
                f.write("[SMART_MIRRORS]\nENABLED = 1\nREAL_MODE = 1\n")

            tools._export_lights_to_file(bpy.context, lights_ini)

            self.assertTrue(os.path.exists(lights_ini))
            self.assertTrue(os.path.exists(ext_ini))

            with open(lights_ini, "r", encoding="utf-8") as f:
                lights_text = f.read()
            self.assertIn("TEST_L_HEAD", lights_text)
            self.assertIn("TEST_L_BRAKE", lights_text)

            with open(ext_ini, "r", encoding="utf-8") as f:
                ext_text = f.read()
            self.assertIn("[SMART_MIRRORS]", ext_text)
            self.assertIn("REAL_MODE = 1", ext_text)
            self.assertIn("TEST_L_DASHTURN_L", ext_text)
            self.assertIn("LOCATION = NONE", ext_text)
            self.assertIn("CAST_LIGHT = 0", ext_text)
            self.assertIn("TOGGLE_VISIBILITY = 0", ext_text)

            # Clear and re-import round-trip
            lp.entries.clear()
            tools._import_lights_from_file(bpy.context, lights_ini)
            imported = {e.mesh_name: e.light_type for e in lp.entries}
            for mname, ltype in specs:
                self.assertEqual(
                    imported.get(mname),
                    ltype,
                    f"Round-trip failed for {mname}: got {imported.get(mname)} expected {ltype}",
                )

    def test_multi_add_and_quick_presets(self):
        o1 = _make_mesh_obj("TEST_L_MULTI_1")
        o2 = _make_mesh_obj("TEST_L_MULTI_2")
        bpy.ops.object.select_all(action="DESELECT")
        o1.select_set(True)
        o2.select_set(True)
        bpy.context.view_layer.objects.active = o2

        res = bpy.ops.kn5.add_light_entry()
        self.assertIn("FINISHED", res)
        lp = bpy.context.scene.kn5_lights
        self.assertEqual(len(lp.entries), 2)
        names = {e.mesh_name for e in lp.entries}
        self.assertEqual(names, {"TEST_L_MULTI_1", "TEST_L_MULTI_2"})

        lp.active_index = 0
        res_t = bpy.ops.kn5.apply_light_quick_preset(light_type="DASH_TURN")
        self.assertIn("FINISHED", res_t)
        self.assertEqual(lp.entries[0].light_type, "DASH_TURN")

        for cname in ("WARM", "XENON", "AMBER", "RED", "GREEN", "WHITE"):
            res_c = bpy.ops.kn5.set_light_color_preset(color=cname)
            self.assertIn("FINISHED", res_c, f"Color preset {cname} failed")

    def test_detect_lights_excludes_glass_and_naming_roles(self):
        created_objs = []
        created_mats = []
        try:
            mat_glass = bpy.data.materials.new("Glass")
            mat_glass.assettoCorsa.shader_name = "ksPerPixel"
            created_mats.append(mat_glass)

            mat_chrome = bpy.data.materials.new("Chrome")
            mat_chrome.assettoCorsa.shader_name = "ksPerPixelReflection"
            created_mats.append(mat_chrome)

            excluded_specs = [
                ("BODY_CHASSIS", None),
                ("ARROW_RPM.001", None),
                ("ARROW_FUEL.001", None),
                ("PEDAL_BRAKE", None),
                ("HANDBRAKE", None),
                ("Glass_TAILLIGHTS", mat_glass),
                ("Headlamp_Glass", mat_glass),
                ("LIGHT_HEADLIGHTS", mat_glass),
                ("DASHBOARD_GAUGE_GLASS", mat_glass),
                ("DISC_LF", None),
                ("CALIPER_LF", None),
            ]
            included_specs = [
                ("Light_Head_Refl", mat_chrome, "HEADLIGHT"),
                ("Head_Reflector", mat_chrome, "HEADLIGHT"),
                ("Brake_Lamp", mat_chrome, "BRAKE"),
                ("Light_signal_left_lamp", mat_chrome, "TURN"),
                ("INT_DOME_LIGHT", None, "OPENDOORS"),
                ("DASH_LIGHTS.001", None, "DASH"),
                ("SIGNAL_Indicator_Left", None, "DASH_TURN"),
                ("LIGHT_FOG_RF", None, "FOG_FRONT"),
                ("Light_Antifog_Rear_Ref", mat_chrome, "FOG_REAR"),
            ]

            for mname, mat in excluded_specs:
                o = _make_mesh_obj(mname)
                if mat:
                    o.data.materials.append(mat)
                created_objs.append(o)

            for mname, mat, _ in included_specs:
                o = _make_mesh_obj(mname)
                if mat:
                    o.data.materials.append(mat)
                created_objs.append(o)

            res = bpy.ops.kn5.detect_light_meshes(only_prefix=False)
            self.assertIn("FINISHED", res)

            detected = {e.mesh_name: e.light_type for e in bpy.context.scene.kn5_lights.entries}
            for mname, _ in excluded_specs:
                self.assertNotIn(mname, detected, f"Should exclude non-light/glass '{mname}'")

            for mname, _, expected_type in included_specs:
                self.assertIn(mname, detected, f"Should include emitter '{mname}'")
                self.assertEqual(
                    detected[mname], expected_type,
                    f"Wrong light_type for '{mname}': got {detected[mname]}, expected {expected_type}"
                )
        finally:
            bpy.context.scene.kn5_lights.entries.clear()
            for o in created_objs:
                if o.name in bpy.data.objects:
                    bpy.data.objects.remove(o, do_unlink=True)
            for m in created_mats:
                if m.name in bpy.data.materials:
                    bpy.data.materials.remove(m)


if __name__ == "__main__":
    unittest.main()
