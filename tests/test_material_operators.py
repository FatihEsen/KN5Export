import unittest
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import bpy
from materials import get_context_material, KN5_OT_ApplyMaterialPreset
import ui


class TestMaterialOperators(unittest.TestCase):
    def setUp(self):
        # Clear objects and materials
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for mat in list(bpy.data.materials):
            bpy.data.materials.remove(mat, do_unlink=True)

        # Create a mesh with material
        mesh = bpy.data.meshes.new("TestMesh")
        self.obj = bpy.data.objects.new("TestMesh", mesh)
        bpy.context.scene.collection.objects.link(self.obj)
        bpy.context.view_layer.objects.active = self.obj
        self.obj.select_set(True)

        self.mat = bpy.data.materials.new("Car_Paint_Test")
        self.obj.data.materials.append(self.mat)

    def test_get_context_material_in_view3d(self):
        # In background/view3d context, context.material does NOT exist
        self.assertFalse(hasattr(bpy.context, "material"))
        # get_context_material must resolve to active object's material
        mat = get_context_material(bpy.context)
        self.assertIsNotNone(mat)
        self.assertEqual(mat.name, "Car_Paint_Test")

    def test_apply_material_preset_poll_in_view3d(self):
        # Operator poll must return True without raising AttributeError
        can_run = KN5_OT_ApplyMaterialPreset.poll(bpy.context)
        self.assertTrue(can_run)

    def test_draw_shader_studio_content_no_crash(self):
        # Mock layout to test drawing
        class MockLayout:
            def box(self):
                return self
            def row(self, align=False):
                return self
            def column(self, align=False):
                return self
            def label(self, text='', icon='NONE'):
                pass
            def prop(self, data, prop_name, text='', slider=False):
                pass
            def operator(self, op_id, text='', icon='NONE'):
                return self
            def template_ID(self, obj, prop, new=''):
                pass
            def template_list(self, *args, **kwargs):
                pass

        class MockPanel:
            def __init__(self):
                self.layout = MockLayout()

        # Test with active mesh
        ui._draw_shader_studio_content(MockPanel(), bpy.context)

        # Test with no active object
        bpy.context.view_layer.objects.active = None
        for o in list(bpy.context.selected_objects):
            o.select_set(False)
        ui._draw_shader_studio_content(MockPanel(), bpy.context)

    def test_sync_all_materials_nodes_exists_and_runs(self):
        # Register addon so operator RNA is available
        bpy.ops.preferences.addon_enable(module="KN5Export")
        self.assertTrue(hasattr(bpy.ops.kn5, "sync_all_materials_nodes"))
        res = bpy.ops.kn5.sync_all_materials_nodes(scope="SCENE")
        self.assertEqual(res, {'FINISHED'})
        self.assertTrue(self.mat.use_nodes)

    def test_export_sync_skins_defaults_false(self):
        bpy.ops.preferences.addon_enable(module="KN5Export")
        rna = bpy.ops.export_scene.kn5.get_rna_type()
        self.assertFalse(rna.properties["sync_skins"].default)

    def test_addon_preferences_and_steam_path_resolver(self):
        bpy.ops.preferences.addon_enable(module="KN5Export")
        from tools import get_steam_cars_dir, DEFAULT_STEAM_CARS_DIR
        addon = bpy.context.preferences.addons.get("KN5Export")
        self.assertIsNotNone(addon)
        prefs = addon.preferences
        orig = prefs.steam_cars_dir
        try:
            prefs.steam_cars_dir = r"C:\Custom\AC\content\cars"
            self.assertEqual(get_steam_cars_dir(bpy.context), os.path.normpath(r"C:\Custom\AC\content\cars"))
            prefs.steam_cars_dir = ""
            self.assertEqual(get_steam_cars_dir(bpy.context), DEFAULT_STEAM_CARS_DIR)
        finally:
            prefs.steam_cars_dir = orig


if __name__ == '__main__':
    unittest.main()

