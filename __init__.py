# Assetto Corsa KN5 Studio
# High-precision exporter, importer, AI line, track spline, camera, and material toolset for Assetto Corsa.
# Compatible with Blender 3.6 LTS, 4.x, and 5.x.

bl_info = {
    "name": "Assetto Corsa KN5 Studio",
    "author": "Antigravity & Fatih (with leBluem AC CSV/AI tools)",
    "version": (2, 8, 0),
    "blender": (3, 6, 0),
    "location": "File > Import/Export > Assetto Corsa & Sidebar > KN5 Car / Track / Shader",
    "description": "Assetto Corsa KN5 3D model importer/exporter, AI Line (.ai), Track Splines (.csv), Cameras/Checkpoints (.ini), and .fbx.ini material persistence toolset.",
    "doc_url": "https://github.com",
    "tracker_url": "",
    "category": "Import-Export",
}

import os
import bpy
from bpy.app.handlers import persistent

if "materials" in globals() or "materials" in locals():
    import importlib
    for _name in ("materials", "tools", "exporter", "importer", "track_ai", "track_csv", "track_ini", "fbx_ini", "validation", "ui"):
        if _name in globals() and globals()[_name] is not None:
            try:
                importlib.reload(globals()[_name])
            except Exception:
                pass

try:
    from . import materials
    from . import tools
    from . import exporter
    from . import importer
    from . import track_ai
    from . import track_csv
    from . import track_ini
    from . import fbx_ini
    from . import ui
    from . import validation
except (ImportError, ValueError):
    import materials
    import tools
    import exporter
    import importer
    import track_ai
    import track_csv
    import track_ini
    import fbx_ini
    import ui
    import validation


DEFAULT_STEAM_CARS_DIR = r"D:\Saved Games\Steam\steamapps\common\assettocorsa\content\cars"


class KN5StudioPreferences(bpy.types.AddonPreferences):
    """Add-on preferences for Assetto Corsa installation paths."""
    bl_idname = __package__ or "KN5Export"

    steam_cars_dir: bpy.props.StringProperty(
        name="Assetto Corsa Cars Folder",
        description="Target Assetto Corsa content/cars folder used by Live Sync and Master Export",
        subtype='DIR_PATH',
        default=DEFAULT_STEAM_CARS_DIR,
    )

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="Assetto Corsa Installation", icon='FILE_FOLDER')
        box.prop(self, "steam_cars_dir")
        resolved = bpy.path.abspath(self.steam_cars_dir).strip()
        if resolved and os.path.isdir(resolved):
            box.label(text=f"Detected cars folder: {resolved}", icon='CHECKMARK')
        else:
            row = box.row()
            row.alert = True
            row.label(text="Folder does not exist yet (will be checked on sync).", icon='ERROR')


@persistent
def on_blend_load_auto_sync_inis(dummy):
    """Automatically loads and aligns vehicle cameras, viewpoints, and wiper helper empties when opening a car .blend file."""
    try:
        if not bpy.data.filepath:
            return
        blend_dir = os.path.dirname(os.path.abspath(bpy.data.filepath))
        # Check if blend is in a car directory or adjacent to data/
        candidates = [
            os.path.join(blend_dir, "data", "car.ini"),
            os.path.join(blend_dir, "car.ini"),
            os.path.join(os.path.dirname(blend_dir), "data", "car.ini"),
        ]
        if any(os.path.exists(p) for p in candidates):
            print("[KN5 Studio] Detected Assetto Corsa car project on load. Auto-synchronizing INIs into Blender...")
            # Use timer to ensure scene and context are fully initialized
            def run_sync():
                try:
                    bpy.ops.kn5.sync_all_inis_from_disk()
                except Exception as ex:
                    print(f"[KN5 Studio] Note on load sync: {ex}")
                return None
            bpy.app.timers.register(run_sync, first_interval=0.1)
    except Exception as e:
        print(f"[KN5 Studio] Blend load handler warning: {e}")


def register():
    bpy.utils.register_class(KN5StudioPreferences)
    materials.register()
    tools.register()
    exporter.register()
    importer.register()
    track_ai.register()
    track_csv.register()
    track_ini.register()
    fbx_ini.register()
    validation.register()
    ui.register()

    if on_blend_load_auto_sync_inis not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(on_blend_load_auto_sync_inis)


def unregister():
    if on_blend_load_auto_sync_inis in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(on_blend_load_auto_sync_inis)

    ui.unregister()
    validation.unregister()
    fbx_ini.unregister()
    track_ini.unregister()
    track_csv.unregister()
    track_ai.unregister()
    importer.unregister()
    exporter.unregister()
    tools.unregister()
    materials.unregister()
    try:
        bpy.utils.unregister_class(KN5StudioPreferences)
    except Exception:
        pass


if __name__ == "__main__":
    register()
