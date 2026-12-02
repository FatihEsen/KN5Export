# Assetto Corsa KN5 Studio - Modern User Interface Panels & Lists
# Specialized Categories: "KN5 Car", "KN5 Track", "KN5 Shader"
# Compatible with Blender 3.6 LTS, 4.x, and 5.x

import bpy
import os

try:
    from .constants import (
        TRACK_SURFACES,
        TRACK_DUMMIES,
    )
    from .tools import find_car_directory
except (ImportError, ValueError):
    from constants import (
        TRACK_SURFACES,
        TRACK_DUMMIES,
    )
    from tools import find_car_directory


# ---------------------------------------------------------------------------
# UI Lists
# ---------------------------------------------------------------------------

class KN5_UL_ShaderPropertyList(bpy.types.UIList):
    """UI list for displaying uniform shader parameters."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=item.name, icon='PROPERTIES')
            row.prop(item, "valueA", text="", slider=True)
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.name)


class KN5_UL_TextureSlotList(bpy.types.UIList):
    """UI list for displaying texture slot bindings."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=item.slot_name, icon='IMAGE_DATA')
            if item.image:
                row.label(text=item.image.name, icon='CHECKMARK')
            elif item.override_filename:
                row.label(text=item.override_filename, icon='FILE')
            else:
                row.alert = True
                row.label(text="(unassigned)", icon='ERROR')
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.slot_name)


def _draw_checklist_row(box_check, context, label, is_ok, role_name):
    row = box_check.row(align=True)
    if is_ok:
        row.label(text=f"✔ {label}", icon='CHECKMARK')
    else:
        row.label(text=f"✖ {label}", icon='ERROR')
        if context.active_object:
            op = row.operator("kn5.quick_rename_role", text="Assign", icon='ADD')
            op.role_name = role_name


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 1. Hero Header & Project Center
# ---------------------------------------------------------------------------

class KN5_PT_CarHeader(bpy.types.Panel):
    """Primary Project Hub: Active Car Status, 1-Click Master Pipeline & Steam Sync."""
    bl_label = "KN5 Car Studio"
    bl_idname = "KN5_PT_CarHeader"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 0

    def draw(self, context):
        layout = self.layout

        # 1. Project Status Card
        car_dir = find_car_directory(context)
        card = layout.box()
        r_title = card.row(align=True)
        r_title.label(text="Active Car Project", icon='AUTO')

        if car_dir and os.path.isdir(car_dir):
            car_name = os.path.basename(car_dir)
            has_data = os.path.isdir(os.path.join(car_dir, "data"))
            is_steam = "steamapps" in car_dir.lower()

            r_name = card.row(align=True)
            r_name.label(text=car_name, icon='TRIA_RIGHT')
            if is_steam:
                r_name.label(text="Steam Content", icon='CHECKMARK')
            else:
                r_name.label(text="Custom Folder", icon='FILE_FOLDER')

            if not has_data:
                r_w = card.row(align=True)
                r_w.alert = True
                r_w.label(text="data/ folder not found adjacent to blend!", icon='ERROR')
        else:
            r_none = card.row(align=True)
            r_none.label(text="No active car folder detected", icon='INFO')
            r_none.operator("kn5.open_car_project", text="Open Project", icon='FILE_FOLDER')

        # 2. Master 1-Click Operations (Hero Actions)
        box_ops = layout.box()
        box_ops.label(text="Master Pipeline", icon='FILE_REFRESH')

        col_hero = box_ops.column(align=True)
        col_hero.scale_y = 1.35
        col_hero.operator("kn5.export_all_car_project", text="Master Export (KN5 + INIs + Steam)", icon='FILE_REFRESH')

        r_sub = box_ops.row(align=True)
        r_sub.scale_y = 1.15
        r_sub.operator("kn5.sync_to_steam_content", text="Live Sync to Steam", icon='GHOST_ENABLED')
        r_sub.operator("kn5.open_car_project", text="Open Car (.blend)", icon='FILE_FOLDER')

        # 3. Classic Import / Export
        box_io = layout.box()
        box_io.label(text="File Import / Export", icon='EXPORT')
        r_io = box_io.row(align=True)
        r_io.operator("export_scene.kn5", text="Export KN5", icon='EXPORT')
        r_io.operator("import_scene.kn5", text="Import KN5", icon='IMPORT')
        r_lods = box_io.row(align=True)
        r_lods.operator("export_scene.kn5_batch_lods", text="Batch Export LODs", icon='DUPLICATE')


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 1. Diagnostics & Texture Audit
# ---------------------------------------------------------------------------

class KN5_PT_CarDiagnostics(bpy.types.Panel):
    """Live Scene & INI Diagnostics Hub with Interactive UIList and Quick Fixes."""
    bl_label = "1. Diagnostics & Texture Audit"
    bl_idname = "KN5_PT_CarDiagnostics"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 1
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        diag = getattr(context.scene, "kn5_diagnostics", None)
        if not diag:
            return
        row = self.layout.row(align=True)
        if diag.error_count > 0:
            row.alert = True
            row.label(text=f"{diag.error_count} Err", icon='CANCEL')
        elif diag.warning_count > 0:
            row.label(text=f"{diag.warning_count} Warn", icon='ERROR')
        elif diag.last_scan_time:
            row.label(text="OK", icon='CHECKMARK')

    def draw(self, context):
        layout = self.layout
        diag = getattr(context.scene, "kn5_diagnostics", None)
        if not diag:
            layout.label(text="Diagnostics properties not registered.")
            return

        # Top Control Row
        box_top = layout.box()
        r_ctrl = box_top.row(align=True)
        r_ctrl.scale_y = 1.2
        r_ctrl.operator("kn5.run_diagnostics", text="Scan Scene", icon='VIEWZOOM')
        r_ctrl.operator("kn5.auto_fix_scene", text="Auto-Fix All", icon='MODIFIER')

        # Counters & Status
        r_stats = box_top.row(align=True)
        if diag.error_count > 0:
            r_stats.alert = True
            r_stats.label(text=f"✖ {diag.error_count} Errors", icon='CANCEL')
        else:
            r_stats.label(text="✔ 0 Errors", icon='CHECKMARK')

        if diag.warning_count > 0:
            r_stats.label(text=f"⚠ {diag.warning_count} Warnings", icon='ERROR')
        else:
            r_stats.label(text="✔ 0 Warnings", icon='CHECKMARK')

        if diag.last_scan_time:
            r_stats.label(text=f"Last: {diag.last_scan_time}", icon='TIME')

        # Filters
        box_flt = layout.box()
        r_f1 = box_flt.row(align=True)
        r_f1.prop(diag, "filter_level", expand=True)
        r_f2 = box_flt.row(align=True)
        r_f2.prop(diag, "filter_category", expand=True)

        # UIList
        row_list = layout.row()
        row_list.template_list(
            "KN5_UL_DiagnosticsList", "",
            diag, "issues",
            diag, "active_index",
            rows=4
        )

        # Active Issue Detail Box
        if 0 <= diag.active_index < len(diag.issues):
            issue = diag.issues[diag.active_index]
            box_detail = layout.box()
            if issue.level == 'ERROR':
                box_detail.alert = True
                box_detail.label(text=f"CRITICAL ERROR: {issue.message}", icon='CANCEL')
            else:
                box_detail.label(text=f"WARNING: {issue.message}", icon='ERROR')

            r_act = box_detail.row(align=True)
            if issue.target_name and issue.target_name in context.scene.objects:
                op_sel = r_act.operator("kn5.select_diagnostic_target", text=f"Focus '{issue.target_name}'", icon='RESTRICT_SELECT_OFF')
                op_sel.target_name = issue.target_name
            if issue.fix_action:
                op_fx = r_act.operator("kn5.fix_diagnostic_issue", text="Apply Recommended Fix", icon='MODIFIER')
                op_fx.index = diag.active_index

        # Secondary Texture Diagnostics
        box_tex = layout.box()
        box_tex.label(text="Texture Link Audit", icon='IMAGE')
        r_t = box_tex.row(align=True)
        op_a = r_t.operator("kn5.audit_repair_textures", text="Audit Textures", icon='IMAGE')
        op_a.repair = False
        op_r = r_t.operator("kn5.audit_repair_textures", text="Repair Broken Links", icon='FILE_REFRESH')
        op_r.repair = True


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 2. INI Inspector & Sync
# ---------------------------------------------------------------------------

class KN5_PT_CarIniInspector(bpy.types.Panel):
    """Live INI Inspector: Cross-check scene meshes against data/*.ini & ext_config.ini."""
    bl_label = "2. INI Inspector & Sync"
    bl_idname = "KN5_PT_CarIniInspector"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 2
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        inspector = getattr(context.scene, "kn5_ini_inspector", None)
        if not inspector:
            layout.label(text="INI Inspector properties not registered.")
            return

        box_ctrl = layout.box()
        box_ctrl.prop(inspector, "selected_file", text="File")
        r_actions = box_ctrl.row(align=True)
        r_actions.operator("kn5.load_ini_to_inspector", text="Reload INI", icon='FILE_REFRESH')
        r_actions.operator("kn5.save_ini_from_inspector", text="Save to Disk", icon='EXPORT')

        r_flt = box_ctrl.row(align=True)
        r_flt.prop(inspector, "search_query", text="", icon='VIEWZOOM')
        r_flt.prop(inspector, "filter_missing_only", text="Missing Only", toggle=True, icon='ERROR')

        # Entries UIList
        row_list = layout.row()
        row_list.template_list(
            "KN5_UL_IniEntryList", "",
            inspector, "entries",
            inspector, "active_index",
            rows=5
        )

        # Global Purge
        box_purge = layout.box()
        r_p = box_purge.row(align=True)
        r_p.operator("kn5.purge_dead_references", text="Purge All Dead References in INIs", icon='TRASH')


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 3. Hierarchy & Wheel Rig
# ---------------------------------------------------------------------------

class KN5_PT_CarHierarchy(bpy.types.Panel):
    """Car structure, standard hierarchy, wheel/rim rigging, and dummies."""
    bl_label = "3. Hierarchy & Wheel Rig"
    bl_idname = "KN5_PT_CarHierarchy"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 3
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        scene_objs = context.scene.objects
        active_obj = context.active_object

        # 1A. Hierarchy & Naming helpers
        box = layout.box()
        box.label(text="Hierarchy & Naming", icon='OUTLINER_OB_ARMATURE')
        col = box.column(align=True)
        col.operator("kn5.setup_car_hierarchy", text="Create Standard Hierarchy", icon='ADD')
        r1 = col.row(align=True)
        r1.operator("kn5.create_missing_dummies", text="Create Dummies", icon='ADD')
        r1.operator("kn5.smart_auto_rename", text="Smart Rename", icon='FILE_REFRESH')
        col.operator("kn5.sync_object_mesh_names", text="Sync Object & Mesh Names", icon='LINKED')

        # 1B. Wheels & driver rig
        bw = layout.box()
        bw.label(text="Wheels & Driver Rig", icon='MOD_ARMATURE')
        col = bw.column(align=True)
        col.operator("kn5.auto_rig_wheels", text="Auto-Rig Wheels & Rims", icon='AUTO')
        r_blur = col.row(align=True)
        r_blur.operator("kn5.sync_blurred_objects_ini", text="Sync Rim Blur → INI", icon='FILE_REFRESH')
        r_blur.operator("kn5.create_rim_blur_meshes", text="Create Blur Meshes", icon='ADD')
        r_rig = col.row(align=True)
        r_rig.operator("kn5.create_driver_dummies", text="Driver Dummies", icon='EMPTY_AXIS')
        r_rig.operator("kn5.create_exhaust_dummy", text="Exhaust Dummy", icon='EMPTY_SINGLE_ARROW')

        # 1C. Live structure checklist
        bc = layout.box()
        bc.label(text="Structure Checklist", icon='CHECKBOX_HLT')
        _draw_checklist_row(bc, context, "COCKPIT_HR",
                            any("COCKPIT_HR" in o.name for o in scene_objs), "COCKPIT_HR")
        _draw_checklist_row(bc, context, "STEER_HR",
                            any("STEER_HR" in o.name for o in scene_objs), "STEER_HR")
        _draw_checklist_row(bc, context, "BODY",
                            any(k in o.name for o in scene_objs for k in ["BODY", "GEO_BODY", "EXT_body"]), "BODY")

        wheels_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"WHEEL_{w}" in o.name for o in scene_objs)]
        row_w = bc.row(align=True)
        if len(wheels_found) == 4:
            row_w.label(text="✔ Wheels: 4/4", icon='CHECKMARK')
        else:
            row_w.label(text=f"✖ Wheels: {len(wheels_found)}/4", icon='ERROR')
            row_w.operator("kn5.auto_rig_wheels", text="Auto-Rig", icon='AUTO')

        susp_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"SUSP_{w}" in o.name for o in scene_objs)]
        row_s = bc.row(align=True)
        if len(susp_found) == 4:
            row_s.label(text="✔ Suspensions: 4/4", icon='CHECKMARK')
        else:
            row_s.label(text=f"✖ Suspensions: {len(susp_found)}/4", icon='ERROR')
            row_s.operator("kn5.create_missing_dummies", text="Fix", icon='ADD')

        blur_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"RIM_BLUR_{w}" in o.name for o in scene_objs)]
        if len(blur_found) == 4:
            row_b = bc.row(align=True)
            row_b.label(text="✔ Rim Blur: 4/4", icon='CHECKMARK')
        elif len(blur_found) > 0:
            row_b = bc.row(align=True)
            row_b.label(text=f"⚠ Rim Blur: {len(blur_found)}/4", icon='INFO')
            row_b.operator("kn5.sync_blurred_objects_ini", text="Sync INI", icon='FILE_REFRESH')

        discs_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"DISC_{w}" in o.name for o in scene_objs)]
        row_d = bc.row(align=True)
        if len(discs_found) == 4:
            row_d.label(text="✔ Brake Discs: 4/4", icon='CHECKMARK')
        elif len(discs_found) > 0:
            row_d.label(text=f"⚠ Brake Discs: {len(discs_found)}/4", icon='INFO')
            row_d.operator("kn5.sync_brakes_ini", text="Sync INI", icon='FILE_REFRESH')
        else:
            row_d.label(text="✖ Brake Discs: 0/4", icon='INFO')

        mirrors_found = [m for m in ["MIRROR_L", "MIRROR_R", "MIRROR_C"] if any(m in o.name for o in scene_objs)]
        row_m = bc.row(align=True)
        if len(mirrors_found) == 3:
            row_m.label(text="✔ Mirrors: 3/3", icon='CHECKMARK')
        else:
            row_m.label(text=f"⚠ Mirrors: {len(mirrors_found)}/3", icon='INFO')
            row_m.operator("kn5.sync_mirrors_ini", text="Sync INI", icon='FILE_REFRESH')

        _draw_checklist_row(bc, context, "DRIVER_POS + EYES",
                            any("DRIVER_POS" in o.name for o in scene_objs), "DRIVER_POS")


class KN5_PT_CarRolePalette(bpy.types.Panel):
    """Collapsible 1-click role assignment palette for the active object."""
    bl_label = "Quick Role Palette"
    bl_idname = "KN5_PT_CarRolePalette"
    bl_parent_id = "KN5_PT_CarHierarchy"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def draw(self, context):
        layout = self.layout
        active_obj = context.active_object
        if not active_obj:
            return
        bq = layout.box()
        bq.label(text=f"Selected: '{active_obj.name}'", icon='OBJECT_DATA')
        button_rows = [
            [("Steering", "STEER_HR"), ("Cockpit", "COCKPIT_HR"), ("Body", "BODY"), ("Glass", "EXT_GLASS")],
            [("Door LF", "DOOR_LF"), ("Door RF", "DOOR_RF"), ("Door LR", "DOOR_LR"), ("Door RR", "DOOR_RR")],
            [("Front Bumper", "FRONT_BUMPER"), ("Rear Bumper", "REAR_BUMPER"), ("Hood", "MOTORHOOD"), ("Trunk", "TRUNK")],
            [("Left Mirror", "MIRROR_L"), ("Right Mirror", "MIRROR_R"), ("Center Mirror", "MIRROR_C"), ("Wing", "WING")],
            [(f"WHEEL_{w}", f"WHEEL_{w}") for w in ["LF", "RF", "LR", "RR"]],
            [(f"RIM_{r}", f"RIM_{r}") for r in ["LF", "RF", "LR", "RR"]],
            [(f"RIM_BLUR_{b}", f"RIM_BLUR_{b}") for b in ["LF", "RF", "LR", "RR"]],
            [(f"DISC_{d}", f"DISC_{d}") for d in ["LF", "RF", "LR", "RR"]],
            [(f"CALIPER_{c}", f"CALIPER_{c}") for c in ["LF", "RF", "LR", "RR"]],
            [("Shifter", "SHIFT_HR"), ("Handbrake", "HANDBRAKE"), ("Paddle L", "PADDLE_L"), ("Paddle R", "PADDLE_R")],
            [("Gas Pedal", "PEDAL_GAS"), ("Brake Pedal", "PEDAL_BRAKE"), ("Clutch Pedal", "PEDAL_CLUTCH"), ("Footrest", "FOOTREST")],
            [("Speed Needle", "SPEED_NEEDLE"), ("RPM Needle", "RPM_NEEDLE"), ("Fuel Needle", "FUEL_NEEDLE"), ("Water Needle", "WATER_NEEDLE")],
            [("Left Wiper", "WIPER_L"), ("Right Wiper", "WIPER_R"), ("Exhaust", "EXHAUST_0"), ("Driver Eyes", "DRIVEREYES")],
            [("Seats", "SEATS"), ("Seat Belts", "BELTS"), ("Rollcage", "ROLLCAGE"), ("Engine", "ENGINE")],
        ]
        for row_items in button_rows:
            r = bq.row(align=True)
            for text, role in row_items:
                op = r.operator("kn5.quick_rename_role", text=text)
                op.role_name = role


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 4. Lights, Paint & AO
# ---------------------------------------------------------------------------

class KN5_PT_CarLights(bpy.types.Panel):
    """Car lighting system (lights.ini & CSP) with active viewport mesh highlighting, skins, and AO."""
    bl_label = "4. Lights, Paint & AO"
    bl_idname = "KN5_PT_CarLights"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 4
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        active_obj = context.active_object
        lights_props = getattr(context.scene, "kn5_lights", None)

        # 1. Active Selection Highlight Banner
        matched_idx = -1
        matched_type = ""
        if lights_props and active_obj:
            for idx, entry in enumerate(lights_props.entries):
                ename = entry.mesh_name or (entry.mesh_object.name if entry.mesh_object else "")
                if ename == active_obj.name or entry.mesh_object == active_obj:
                    matched_idx = idx
                    matched_type = entry.light_type
                    break

        bl = layout.box()
        bl.label(text="Lighting System (lights.ini & CSP)", icon='LIGHT_SUN')

        # 1-Click Car INI Bar + Manual File Pickers
        row_ini = bl.row(align=True)
        row_ini.operator("kn5.quick_load_lights", text="Load Car", icon='IMPORT')
        row_ini.operator("kn5.quick_save_lights", text="Save Car", icon='EXPORT')
        row_ini.operator("kn5.import_lights_ini", text="", icon='FILE_FOLDER')
        row_ini.operator("kn5.export_lights_ini", text="", icon='DISK_DRIVE')

        if matched_idx >= 0:
            box_match = bl.box()
            r_m = box_match.row(align=True)
            r_m.label(text=f"Active Mesh: '{active_obj.name}' [{matched_type}]", icon='STRIP_COLOR_04')
            op_f = r_m.operator("kn5.select_light_mesh", text="Focus Details", icon='RESTRICT_SELECT_OFF')
            op_f.index = matched_idx

        col = bl.column(align=True)
        row_l = col.row(align=True)
        op_auto = row_l.operator("kn5.detect_light_meshes", text="Auto-Detect All", icon='AUTO')
        op_auto.only_prefix = False
        row_l.operator("kn5.add_light_entry", text="Add Selected", icon='ADD')

        if lights_props and len(lights_props.entries) > 0:
            r_flt = bl.row(align=True)
            r_flt.prop(lights_props, "search_query", text="", icon='VIEWZOOM')
            r_grp = bl.row(align=True)
            r_grp.prop(lights_props, "filter_group", expand=True)

            row = bl.row()
            row.template_list(
                "KN5_UL_LightEntryList", "",
                lights_props, "entries",
                lights_props, "active_index",
                rows=4
            )
            side = row.column(align=True)
            side.operator("kn5.add_light_entry", text="", icon='ADD')
            side.operator("kn5.remove_light_entry", text="", icon='REMOVE')
            side.operator("kn5.sort_light_entries", text="", icon='SORTALPHA')
            side.operator("kn5.select_light_mesh", text="", icon='RESTRICT_SELECT_OFF')
            side.separator()
            side.operator("kn5.clear_light_entries", text="", icon='TRASH')

            idx = lights_props.active_index
            if 0 <= idx < len(lights_props.entries):
                entry = lights_props.entries[idx]
                detail = bl.box()
                r = detail.row(align=True)
                r.prop(entry, "mesh_object", text="Mesh")
                r.operator("kn5.select_light_mesh", text="Sel", icon='RESTRICT_SELECT_OFF')
                detail.prop(entry, "mesh_name", text="Name")
                detail.prop(entry, "light_type", text="Type")

                # 1-Click Quick Type Presets
                qp = detail.column(align=True)
                r_qp1 = qp.row(align=True)
                for lbl, ltype in (
                    ("Head", "HEADLIGHT"),
                    ("High", "HIGHBEAM"),
                    ("Park", "PARKING"),
                    ("Brake", "BRAKE"),
                    ("Turn", "TURN"),
                ):
                    op_t = r_qp1.operator("kn5.apply_light_quick_preset", text=lbl, depress=(entry.light_type == ltype))
                    op_t.light_type = ltype
                r_qp2 = qp.row(align=True)
                for lbl, ltype in (
                    ("Rev", "REVERSE"),
                    ("Dash", "DASH"),
                    ("DashTurn", "DASH_TURN"),
                    ("ExtraA", "EXTRA_A"),
                ):
                    op_t = r_qp2.operator("kn5.apply_light_quick_preset", text=lbl, depress=(entry.light_type == ltype))
                    op_t.light_type = ltype

                detail.prop(entry, "color", text="Color")
                r_cp = detail.row(align=True)
                for lbl, cname in (
                    ("Warm", "WARM"),
                    ("Xenon", "XENON"),
                    ("Amber", "AMBER"),
                    ("Red", "RED"),
                    ("Green", "GREEN"),
                    ("White", "WHITE"),
                ):
                    op_c = r_cp.operator("kn5.set_light_color_preset", text=lbl)
                    op_c.color = cname

                detail.prop(entry, "off_color", text="Off Color")
                if entry.light_type in ('TURN', 'HEADLIGHT'):
                    r_flags = detail.row()
                    r_flags.prop(entry, "pitline", text="Pitline")
                    r_flags.prop(entry, "special", text="Special")

        # 2. Paint, Skins & AO
        ba = layout.box()
        ba.label(text="Paint, Skins & AO", icon='SHADING_RENDERED')
        col = ba.column(align=True)
        col.operator("kn5.sync_car_skins", text="Sync Textures to Skins", icon='FILE_REFRESH')
        row_p = col.row(align=True)
        row_p.operator("kn5.bake_car_ao", text="Bake Car Body AO", icon='RENDER_STILL')
        row_p.operator("kn5.create_clean_paint", text="Create Clean Paint", icon='COLOR')


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Car" — 5. Cameras, Physics & CSP
# ---------------------------------------------------------------------------

class KN5_PT_CarCamerasPhysics(bpy.types.Panel):
    """Car cameras rig, viewpoints, physics sync, colliders, and CSP extras."""
    bl_label = "5. Cameras, Physics & CSP"
    bl_idname = "KN5_PT_CarCamerasPhysics"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Car"
    bl_order = 5
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout

        # 1. Cameras Rig & Viewport Switcher
        bc = layout.box()
        bc.label(text="Vehicle Cameras & Viewpoints", icon='CAMERA_DATA')
        col = bc.column(align=True)
        row_cam_ops = col.row(align=True)
        row_cam_ops.operator("kn5.setup_car_cameras", text="Setup Camera Rig", icon='CAMERA_DATA')
        row_cam_ops.operator("kn5.sync_cameras_to_ini", text="Sync Cameras → INI", icon='FILE_REFRESH')
        bc.label(text="Tip: Move/rotate cameras in viewport — auto-syncs on Export!", icon='INFO')

        bc.label(text="Switch Viewpoint in Viewport:")
        grid = bc.grid_flow(columns=3, align=True)
        for text, ctype in [
            ("Cockpit (35mm)", "DRIVEREYES"),
            ("Dash (31mm)", "DASH"),
            ("Bonnet (31mm)", "BONNET"),
            ("Bumper (26mm)", "BUMPER"),
            ("Chase (42mm)", "CHASE"),
        ]:
            op = grid.operator("kn5.switch_active_camera", text=text, icon='VIEW_CAMERA')
            op.camera_type = ctype

        row_c_ini = bc.row(align=True)
        row_c_ini.operator("kn5.import_car_cameras", text="Import Cameras", icon='IMPORT')
        row_c_ini.operator("kn5.export_car_cameras", text="Export Cameras", icon='EXPORT')

        # Active Camera Optical Settings Inspector
        active_cam = context.scene.camera
        if active_cam and active_cam.type == 'CAMERA' and active_cam.name.startswith("AC_CAM_"):
            c_box = bc.box()
            row_head = c_box.row()
            row_head.label(text=f"Optics: {active_cam.name}", icon='CAMERA_DATA')
            col_opt = c_box.column(align=True)
            col_opt.prop(active_cam.data, "lens", text="Focal Length (mm)")
            r_clip = col_opt.row(align=True)
            r_clip.prop(active_cam.data, "clip_start", text="Clip Start")
            r_clip.prop(active_cam.data, "clip_end", text="Clip End")

        # 2. Physics & Data Sync
        bp = layout.box()
        bp.label(text="Physics & Data INI Sync", icon='MOD_PHYSICS')
        col = bp.column(align=True)
        col.operator("kn5.sync_model_to_physics_ini", text="Sync Model → Physics INIs", icon='FILE_REFRESH')
        r_sync1 = col.row(align=True)
        r_sync1.operator("kn5.sync_blurred_objects_ini", text="Sync Rim Blur (INI)", icon='FILE_REFRESH')
        r_sync1.operator("kn5.sync_brakes_ini", text="Sync Brakes (INI)", icon='MOD_DISPLACE')
        r_sync2 = col.row(align=True)
        r_sync2.operator("kn5.sync_mirrors_ini", text="Sync Mirrors (INI)", icon='CAMERA_DATA')
        r_sync2.operator("kn5.sync_damage_ini", text="Sync Damage (INI)", icon='MOD_EXPLODE')
        col.operator("kn5.sync_instruments_ini", text="Sync Analog Gauges (instruments.ini)", icon='IPO_BEZIER')
        row_phy = col.row(align=True)
        row_phy.operator("kn5.align_wheels_physics", text="Check Wheels vs INI", icon='SNAP_VERTEX')
        row_phy.operator("kn5.generate_power_graph", text="Power Graph", icon='IPO_BEZIER')

        # 3. Aerodynamics & Wings (aero.ini)
        bw = layout.box()
        bw.label(text="Aerodynamic Wings (aero.ini)", icon='MOD_FLUID')
        col_w = bw.column(align=True)
        r_w = col_w.row(align=True)
        r_w.operator("kn5.setup_aero_wings", text="Setup / Import Wings", icon='ADD')
        r_w.operator("kn5.export_aero_wings_to_ini", text="Sync Wings → aero.ini", icon='FILE_REFRESH')
        coll_wings = bpy.data.collections.get("AERO_WINGS")
        if coll_wings and len(coll_wings.objects) > 0:
            bw.label(text=f"Active in Collection: {len(coll_wings.objects)} wing(s)", icon='CHECKMARK')

        # 4. Collider (100% Quad Hull)
        bc_box = layout.box()
        bc_box.label(text="Collider Mesh (Quad Hull)", icon='PHYSICS')
        row_col = bc_box.row(align=True)
        row_col.operator("kn5.create_auto_collider", text="Generate Quad Collider", icon='MOD_PHYSICS')
        row_col.operator("kn5.export_collider", text="Export collider.kn5", icon='EXPORT')

        # 5. CSP Extras & Auxiliary Exporters
        bx = layout.box()
        bx.label(text="CSP Extensions & LODs", icon='EXPORT')
        col_x = bx.column(align=True)
        r_csp = col_x.row(align=True)
        r_csp.operator("kn5.sync_exhaust_flames_csp", text="Exhaust Flames (CSP)", icon='LIGHT_SUN')
        r_csp.operator("kn5.sync_wipers_csp", text="Procedural Wipers (CSP)", icon='MOD_OCEAN')
        r_lod = col_x.row(align=True)
        r_lod.operator("kn5.generate_lods", text="Generate LODs (B/C/D)", icon='MOD_DECIM')
        r_lod.operator("kn5.export_lod", text="Export LOD", icon='ARROW_LEFTRIGHT')
        col_x.operator("kn5.export_driver_knh", text="driver_base_pos.knh", icon='ARMATURE_DATA')
        col_x.operator("kn5.generate_csp_config", text="Generate CSP Config (ext_config.ini)", icon='SCRIPT')

        # 6. Animation
        ba = layout.box()
        ba.label(text="Animation (ksEditor FBX)", icon='ANIM')
        row_a = ba.row(align=True)
        row_a.operator("kn5.create_part_animation", text="Animation Pivot", icon='EMPTY_AXIS')
        row_a.operator("kn5.export_animation_fbx", text="Export FBX", icon='EXPORT')


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Track" — Dedicated Track Studio
# ---------------------------------------------------------------------------

class KN5_PT_TrackStudio(bpy.types.Panel):
    """Dedicated Assetto Corsa Track Tools: Spawns, Physics Surfaces, AI & Splines."""
    bl_label = "KN5 Track Studio"
    bl_idname = "KN5_PT_TrackStudio"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Track"

    def draw(self, context):
        layout = self.layout

        bs = layout.box()
        bs.label(text="Spawns & Timing Dummies", icon='EMPTY_AXIS')
        col = bs.column(align=True)
        for prefix, label, _desc in TRACK_DUMMIES[:7]:
            op = col.operator("kn5.create_track_dummy", text=f"+ {label}")
            op.dummy_type = prefix

        bf = layout.box()
        bf.label(text="Physical Surface Tagging", icon='MOD_PHYSICS')
        grid = bf.grid_flow(columns=3, align=True)
        for prefix, _label, _desc in TRACK_SURFACES:
            op = grid.operator("kn5.tag_surface", text=prefix)
            op.surface_prefix = prefix + "_"

        bt = layout.box()
        bt.label(text="AI Lines, Splines & INI Data", icon='CURVE_DATA')
        row = bt.row(align=True)
        row.operator("import_scene.ac_ai", text="Import .AI", icon='IMPORT')
        row.operator("export_scene.ac_ai", text="Export .AI", icon='EXPORT')
        row = bt.row(align=True)
        row.operator("import_scene.ac_csv", text="Import .CSV", icon='IMPORT')
        row.operator("export_scene.ac_csv", text="Export .CSV", icon='EXPORT')
        row = bt.row(align=True)
        row.operator("import_scene.ac_ini", text="Import .INI", icon='IMPORT')
        row.operator("export_scene.ac_ini", text="Export .INI", icon='EXPORT')
        bt.operator("import_scene.ac_fbx_ini", text="Apply .fbx.ini Settings", icon='COLOR')


# ---------------------------------------------------------------------------
# CATEGORY: "KN5 Shader" — Shader Studio (3D Viewport & Shader Editor)
# ---------------------------------------------------------------------------

def _draw_shader_studio_content(self, context):
    layout = self.layout

    # Robust multi-context material resolver (Properties, 3D View, Node Editor)
    obj = getattr(context, "active_object", None)
    mat = getattr(context, "material", None)
    if not mat and obj and hasattr(obj, "active_material") and obj.active_material:
        mat = obj.active_material
    if not mat:
        for o in getattr(context, "selected_objects", []):
            if hasattr(o, "active_material") and o.active_material:
                mat = o.active_material
                break
    if not mat and len(bpy.data.materials) > 0:
        mat = bpy.data.materials[0]

    # 1. Mesh & Active Material Selection Header
    box_sel = layout.box()
    if obj and obj.type == 'MESH':
        row_o = box_sel.row(align=True)
        row_o.label(text=f"Active Mesh: {obj.name}", icon='MESH_DATA')
        row_m = box_sel.row(align=True)
        row_m.template_ID(obj, "active_material", new="material.new")
        if obj.active_material:
            mat = obj.active_material
    else:
        box_sel.label(text="Scene Material Studio", icon='MATERIAL')
        row_m = box_sel.row(align=True)
        if mat:
            row_m.label(text=f"Active: {mat.name}", icon='SHADING_TEXTURE')
        else:
            box_sel.operator("material.new", text="Create First Material", icon='ADD')

    # 2. Batch Operations (Always Available)
    box_batch = layout.box()
    box_batch.label(text="Batch Material Tools", icon='AUTO')
    r_b1 = box_batch.row(align=True)
    r_b1.operator("kn5.auto_detect_all_materials", text="Auto-Detect All", icon='SHADING_RENDERED')
    r_b1.operator("kn5.setup_glossy_paint_chrome", text="Apply Paint & Chrome", icon='COLOR')
    r_b2 = box_batch.row(align=True)
    r_b2.operator("kn5.sync_all_materials_nodes", text="Sync All to Nodes", icon='NODETREE')
    r_b2.operator("kn5.sync_all_from_nodes", text="Sync Slots from Nodes", icon='IMPORT')
    audit_all = box_batch.operator("kn5.audit_repair_textures", text="Audit All Textures", icon='VIEWZOOM')
    audit_all.current_material = False

    if not mat:
        box_empty = layout.box()
        box_empty.label(text="Select a mesh object in 3D Viewport to inspect its material.", icon='INFO')
        return

    ac = getattr(mat, "assettoCorsa", None)
    if not ac:
        box_no_ac = layout.box()
        box_no_ac.label(text="KN5 Material properties not registered on this material.", icon='ERROR')
        return

    # 3. Preset & Auto-Detect
    box_pre = layout.box()
    box_pre.label(text=f"Shader Presets ({mat.name})", icon='PRESET')
    row = box_pre.row(align=True)
    row.prop(ac, "preset_selector", text="")
    row.operator("kn5.apply_material_preset", text="Apply Preset", icon='CHECKMARK')

    row_auto = box_pre.row(align=True)
    row_auto.operator("kn5.auto_detect_material", text="Auto-Detect", icon='AUTO')
    row_auto.operator("kn5.sync_from_nodes", text="Auto-Detect from Nodes", icon='VIEWZOOM')

    # 4. Bidirectional Blender Node Synchronization
    box_nodes = layout.box()
    box_nodes.label(text="Blender Node Sync", icon='NODETREE')
    col_n = box_nodes.column(align=True)
    col_n.operator("kn5.sync_to_nodes", text="Sync to Principled BSDF", icon='NODETREE')

    # 5. Shader Name & Render Modes
    box = layout.box()
    box.label(text=f"Shader: {ac.shader_name or '(none)'}", icon='MATERIAL')
    box.prop(ac, "shader_name", text="Shader")
    r_modes = box.row(align=True)
    r_modes.prop(ac, "blend_mode", text="Blend")
    r_modes.prop(ac, "alpha_tested", text="Alpha")
    box.prop(ac, "depth_mode", text="Depth")

    # 6. Texture Slots Map
    tex_box = layout.box()
    tex_box.label(text="Texture Slots", icon='TEXTURE')
    row = tex_box.row()
    row.template_list(
        "KN5_UL_TextureSlotList", "",
        ac, "texture_slots",
        ac, "texture_slots_active",
        rows=3
    )
    col = row.column(align=True)
    col.operator("kn5.add_texture_slot", text="", icon='ADD')
    col.operator("kn5.remove_texture_slot", text="", icon='REMOVE')

    if 0 <= ac.texture_slots_active < len(ac.texture_slots):
        active_slot = ac.texture_slots[ac.texture_slots_active]
        sub = tex_box.box()
        sub.prop(active_slot, "slot_name", text="Slot")
        sub.prop(active_slot, "image", text="Image")
        sub.prop(active_slot, "override_filename", text="File")

    row = tex_box.row(align=True)
    audit_op = row.operator("kn5.audit_repair_textures", text="Audit Material Textures", icon='VIEWZOOM')
    audit_op.current_material = True
    repair_op = row.operator("kn5.audit_repair_textures", text="Repair Links", icon='FILE_REFRESH')
    repair_op.current_material = True
    repair_op.repair = True

    # 7. Uniform Shader Properties
    prop_box = layout.box()
    prop_box.label(text="Shader Properties (Uniforms)", icon='SCRIPTPLUGINS')
    row = prop_box.row()
    row.template_list(
        "KN5_UL_ShaderPropertyList", "",
        ac, "shader_properties",
        ac, "shader_properties_active",
        rows=3
    )
    col = row.column(align=True)
    col.operator("kn5.add_shader_property", text="", icon='ADD')
    col.operator("kn5.remove_shader_property", text="", icon='REMOVE')

    if 0 <= ac.shader_properties_active < len(ac.shader_properties):
        active_prop = ac.shader_properties[ac.shader_properties_active]
        sub = prop_box.box()
        sub.prop(active_prop, "name", text="Name")
        sub.prop(active_prop, "valueA", text="A", slider=True)
        sub.prop(active_prop, "valueB", text="B")
        sub.prop(active_prop, "valueC", text="C")
        sub.prop(active_prop, "valueD", text="D")


class KN5_PT_ShaderStudio_3D(bpy.types.Panel):
    """Assetto Corsa Shader Studio in 3D Viewport."""
    bl_label = "KN5 Shader Studio"
    bl_idname = "KN5_PT_ShaderStudio_3D"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Shader"

    def draw(self, context):
        _draw_shader_studio_content(self, context)


class KN5_PT_ShaderStudio_Nodes(bpy.types.Panel):
    """Assetto Corsa Shader Studio in Shader / Node Editor Sidebar."""
    bl_label = "KN5 Shader Studio"
    bl_idname = "KN5_PT_ShaderStudio_Nodes"
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = "KN5 Shader"

    def draw(self, context):
        _draw_shader_studio_content(self, context)


# ---------------------------------------------------------------------------
# Properties Windows (Material & Object)
# ---------------------------------------------------------------------------

class KN5_PT_MaterialProperties(bpy.types.Panel):
    """Assetto Corsa Material Editor Panel in Material Properties window."""
    bl_label = "Assetto Corsa Material"
    bl_idname = "KN5_PT_MaterialProperties"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"

    @classmethod
    def poll(cls, context):
        return getattr(context, "material", None) is not None

    def draw(self, context):
        _draw_shader_studio_content(self, context)


class KN5_PT_ObjectProperties(bpy.types.Panel):
    """Assetto Corsa Object Flags and LOD Panel in Object Properties window."""
    bl_label = "Assetto Corsa Object Flags"
    bl_idname = "KN5_PT_ObjectProperties"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "object"

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if not obj:
            return

        ac = getattr(obj, "assettoCorsa", None)
        if not ac:
            layout.label(text="Assetto Corsa object properties not registered.")
            return

        box = layout.box()
        box.label(text="Render Flags", icon='RESTRICT_RENDER_OFF')
        col = box.column(align=True)
        col.prop(ac, "renderable", text="Renderable")
        col.prop(ac, "cast_shadows", text="Cast Shadows")
        col.prop(ac, "transparent", text="Transparent")
        col.prop(ac, "visible", text="Visible")

        box = layout.box()
        box.label(text="LOD & Layer", icon='ARROW_LEFTRIGHT')
        col = box.column(align=True)
        col.prop(ac, "lod_in", text="LOD In")
        col.prop(ac, "lod_out", text="LOD Out")
        col.prop(ac, "layer", text="Layer")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

REGISTER_CLASSES = (
    KN5_UL_ShaderPropertyList,
    KN5_UL_TextureSlotList,
    KN5_PT_CarHeader,
    KN5_PT_CarDiagnostics,
    KN5_PT_CarIniInspector,
    KN5_PT_CarHierarchy,
    KN5_PT_CarRolePalette,
    KN5_PT_CarLights,
    KN5_PT_CarCamerasPhysics,
    KN5_PT_TrackStudio,
    KN5_PT_ShaderStudio_3D,
    KN5_PT_ShaderStudio_Nodes,
    KN5_PT_MaterialProperties,
    KN5_PT_ObjectProperties,
)


def register():
    for cls in REGISTER_CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(REGISTER_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
