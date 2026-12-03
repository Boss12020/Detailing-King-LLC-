"""
blender_town.py - builds the voxel town in Blender (bpy) and renders each shot.
Driven by make_short.py:

    python3.13 blender_town.py plan.json            # full render (every frame)
    python3.13 blender_town.py plan.json --test     # one frame per scene at 540x960

Everything is built from cubes/cylinders with flat colours. No add-ons.
"""
import json
import math
import os
import random
import sys

import bpy  # noqa: I001  (bpy must come first)
import bmesh
from mathutils import Vector

R = math.radians
HERE = os.path.dirname(os.path.abspath(__file__))

# ======================================================================  materials
FOG = None
MATS = {}


def fog_group():
    ng = bpy.data.node_groups.new("Fog", "ShaderNodeTree")
    ng.interface.new_socket("Color", in_out="INPUT", socket_type="NodeSocketColor")
    ng.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    n, l = ng.nodes, ng.links
    gi, go = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    cam = n.new("ShaderNodeCameraData")
    mr = n.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 40, 130
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 0.0, 0.42
    mr.clamp = True
    rgb = n.new("ShaderNodeRGB")
    rgb.name = "FOGCOL"
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    a = [s for s in mix.inputs if s.name == "A" and s.type == "RGBA"][0]
    b = [s for s in mix.inputs if s.name == "B" and s.type == "RGBA"][0]
    res = [s for s in mix.outputs if s.type == "RGBA"][0]
    l.new(cam.outputs["View Distance"], mr.inputs["Value"])
    l.new(mr.outputs["Result"], mix.inputs["Factor"])
    l.new(gi.outputs[0], a)
    l.new(rgb.outputs[0], b)
    l.new(res, go.inputs[0])
    return ng


def set_fog(col):
    FOG.nodes["FOGCOL"].outputs[0].default_value = (*col, 1)


def mat(name, color, emit=0.0, rough=0.75, alpha=1.0, fog=True, image=None):
    key = (name, tuple(color), emit, alpha, image)
    if key in MATS:
        return MATS[key]
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    src = None
    if image:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(image, check_existing=True)
        tex.interpolation = "Closest" if image.endswith("_px.png") else "Linear"
        src = tex.outputs["Color"]
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        m.surface_render_method = "DITHERED"
    else:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*color, 1)
        src = rgb.outputs[0]
    if fog:
        g = nt.nodes.new("ShaderNodeGroup")
        g.node_tree = FOG
        nt.links.new(src, g.inputs[0])
        src = g.outputs[0]
    nt.links.new(src, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    if emit:
        bsdf.inputs["Emission Color"].default_value = (*color, 1)
        bsdf.inputs["Emission Strength"].default_value = emit
        if image:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    if alpha < 1:
        bsdf.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
        try:
            m.use_transparency_overlap = False
        except Exception:  # noqa: BLE001
            pass
    MATS[key] = m
    return m


def cobble_mat():
    m = bpy.data.materials.new("cobble")
    try:
        m.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Scale"].default_value = 1.6
    br.inputs["Mortar Size"].default_value = 0.03
    br.inputs["Color1"].default_value = (0.42, 0.40, 0.44, 1)
    br.inputs["Color2"].default_value = (0.52, 0.48, 0.50, 1)
    br.inputs["Mortar"].default_value = (0.22, 0.20, 0.22, 1)
    br.offset = 0.5
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    g = nt.nodes.new("ShaderNodeGroup")
    g.node_tree = FOG
    nt.links.new(br.outputs["Color"], g.inputs[0])
    nt.links.new(g.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.9
    return m


# ======================================================================  meshes / objects
MESH = {}


def build_meshes():
    def mk(name, fn):
        me = bpy.data.meshes.new(name)
        bm = bmesh.new()
        fn(bm)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat("default", (0.8, 0.8, 0.8)))
        MESH[name] = me
    mk("cube", lambda bm: bmesh.ops.create_cube(bm, size=1.0))
    mk("cyl", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=0.5, radius2=0.5, depth=1.0))
    mk("oct", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.5, radius2=0.5, depth=1.0))
    mk("prism", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=3, radius1=0.5, radius2=0.5, depth=1.0))
    mk("sphere", lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=0.5))
    # a 1x1 plane in XZ facing -Y, with UVs (for face decals / screens)
    me = bpy.data.meshes.new("decal")
    me.from_pydata([(-0.5, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, 0.5)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new()
    for i, co in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]):
        uv.data[i].uv = co
    me.materials.append(mat("default", (0.8, 0.8, 0.8)))
    MESH["decal"] = me


COLL = {}


def obj(name, mesh="cube", loc=(0, 0, 0), size=(1, 1, 1), rot=(0, 0, 0), m=None, parent=None, coll="SHOT"):
    o = bpy.data.objects.new(name, MESH[mesh] if mesh else None)
    COLL[coll].objects.link(o)
    o.location, o.scale, o.rotation_euler = loc, size, rot
    if parent:
        o.parent = parent
    if m is not None and mesh:
        o.material_slots[0].link = "OBJECT"
        o.material_slots[0].material = m
    return o


def empty(name, loc=(0, 0, 0), parent=None, coll="SHOT", rot=(0, 0, 0)):
    o = obj(name, None, loc, rot=rot, parent=parent, coll=coll)
    o.empty_display_size = 0.3
    return o


def text(name, body, loc, size, m, rot=(R(90), 0, 0), extrude=0.04, parent=None, coll="SHOT", align="CENTER"):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.align_x, cu.align_y = align, "CENTER"
    try:
        cu.font = bpy.data.fonts.load(os.path.join(HERE, "fonts", "Fredoka-Bold.woff"), check_existing=True)
    except Exception:  # noqa: BLE001
        pass
    o = bpy.data.objects.new(name, cu)
    COLL[coll].objects.link(o)
    o.location, o.rotation_euler = loc, rot
    o.data.materials.append(m)
    if parent:
        o.parent = parent
    return o


# ======================================================================  keyframes
def interp(kind):
    bpy.context.preferences.edit.keyframe_new_interpolation_type = kind


def key(o, path, f, value=None):
    if value is not None:
        setattr(o, path, value)
    o.keyframe_insert(path, frame=f)


def key_idx(o, path, idx, f, value):
    getattr(o, path)[idx] = value
    o.keyframe_insert(path, index=idx, frame=f)


# ======================================================================  characters
SKIN = (0.95, 0.74, 0.58)
SHADOW = (0.06, 0.03, 0.10)


def face_png(kind):
    return os.path.join(PLAN["tex_dir"], f"face_{kind}.png")


def character(name, shirt=(0.9, 0.3, 0.3), pants=(0.2, 0.25, 0.45), hair=(0.3, 0.18, 0.1), face="happy",
              loc=(0, 0, 0), facing=0.0, scale=1.0, shadow=False, hood=None, hat=None, vest=False,
              cast=True, coll="SHOT"):
    """Blocky character, feet at the root, facing -Y before `facing` (degrees about Z)."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale, scale * (0.3 if shadow else 1.0), scale)
    sm = mat("shadow", SHADOW, alpha=0.82, rough=1.0, fog=False) if shadow else None
    M = (lambda c: sm) if shadow else (lambda c: mat("c", c))
    parts = []

    def P(*a, **k):
        o = obj(*a, coll=coll, **k)
        parts.append(o)
        return o
    P(name + "_body", "cube", (0, 0, 1.48), (0.9, 0.5, 0.98), m=M(shirt), parent=root)
    if vest:
        P(name + "_vest", "cube", (0, 0, 1.46), (0.94, 0.56, 0.86), m=mat("vest", (1.0, 0.45, 0.05)), parent=root)
        P(name + "_stripe", "cube", (0, 0, 1.4), (0.96, 0.58, 0.12), m=mat("stripe", (1.0, 0.95, 0.3), emit=0.6), parent=root)
    if hood:
        P(name + "_hoodback", "cube", (0, 0.32, 2.2), (0.86, 0.28, 0.75), m=mat("c", hood), parent=root)
    legs, arms = [], []
    for side in (-1, 1):
        lp = empty(name + f"_leg{side}", (0.23 * side, 0, 0.99), parent=root, coll=coll)
        P(name + f"_legm{side}", "cube", (0, 0, -0.5), (0.42, 0.46, 1.0), m=M(pants), parent=lp)
        P(name + f"_shoe{side}", "cube", (0, -0.06, -0.94), (0.44, 0.58, 0.14), m=M((0.15, 0.12, 0.12)), parent=lp)
        legs.append(lp)
        ap = empty(name + f"_arm{side}", (0.62 * side, 0, 1.9), parent=root, coll=coll)
        P(name + f"_armm{side}", "cube", (0, 0, -0.42), (0.32, 0.42, 0.9), m=M(shirt), parent=ap)
        P(name + f"_hand{side}", "cube", (0, 0, -0.92), (0.3, 0.38, 0.2), m=M(SKIN), parent=ap)
        arms.append(ap)
    hp = empty(name + "_neck", (0, 0, 1.97), parent=root, coll=coll)
    P(name + "_head", "cube", (0, 0, 0.44), (0.86, 0.86, 0.86), m=M(SKIN), parent=hp)
    if not shadow:
        P(name + "_hair", "cube", (0, 0.06, 0.86), (0.92, 0.8, 0.2), m=mat("c", hair), parent=hp)
        P(name + "_hairb", "cube", (0, 0.4, 0.58), (0.92, 0.14, 0.62), m=mat("c", hair), parent=hp)
        P(name + "_face", "decal", (0, -0.435, 0.42), (0.8, 1, 0.8), m=mat("face_" + face, (1, 1, 1), image=face_png(face)),
          parent=hp)
    else:
        em = mat("eye", (1, 1, 1), emit=6.0, fog=False)
        for side in (-1, 1):
            P(name + f"_eye{side}", "cube", (0.18 * side, -0.46, 0.5), (0.14, 0.06, 0.2), m=em, parent=hp)
    if hat == "baker":
        P(name + "_hatb", "cyl", (0, 0, 0.98), (0.62, 0.62, 0.3), m=mat("hat", (0.97, 0.97, 0.95), fog=False), parent=hp)
        P(name + "_hatt", "sphere", (0, 0, 1.22), (0.85, 0.85, 0.5), m=mat("hat", (0.97, 0.97, 0.95), fog=False), parent=hp)
    if not cast or shadow:
        for o in parts:
            o.visible_shadow = False
    return dict(root=root, arms=arms, legs=legs, head=hp, parts=parts)


def walk(ch, f0, f1, p0, p1, period=16, swing=0.55, start_phase=0):
    """Walk from p0 to p1 between frames f0 and f1 (linear), swinging arms/legs."""
    interp("LINEAR")
    key(ch["root"], "location", f0, Vector(p0))
    key(ch["root"], "location", f1, Vector(p1))
    swing_limbs(ch, f0, f1, period, swing, start_phase)


def swing_limbs(ch, f0, f1, period=16, swing=0.55, start_phase=0):
    interp("LINEAR")
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period + start_phase) * swing
        key_idx(ch["legs"][0], "rotation_euler", 0, f, a)
        key_idx(ch["legs"][1], "rotation_euler", 0, f, -a)
        key_idx(ch["arms"][0], "rotation_euler", 0, f, -a * 0.9)
        key_idx(ch["arms"][1], "rotation_euler", 0, f, a * 0.9)
    for limb in ch["legs"] + ch["arms"]:
        key_idx(limb, "rotation_euler", 0, int(f1) + 2, 0.0)


def bounce(ch, f0, f1, period=10, h=0.35):
    interp("BEZIER")
    z0 = ch["root"].location.z
    for f in range(int(f0), int(f1), period):
        key_idx(ch["root"], "location", 2, f, z0)
        key_idx(ch["root"], "location", 2, f + period // 2, z0 + h)
        key_idx(ch["arms"][0], "rotation_euler", 1, f, 0.0)
        key_idx(ch["arms"][0], "rotation_euler", 1, f + period // 2, 2.4)
        key_idx(ch["arms"][1], "rotation_euler", 1, f, 0.0)
        key_idx(ch["arms"][1], "rotation_euler", 1, f + period // 2, -2.4)
    key_idx(ch["root"], "location", 2, int(f1), z0)
    key_idx(ch["arms"][0], "rotation_euler", 1, int(f1), 0.0)
    key_idx(ch["arms"][1], "rotation_euler", 1, int(f1), 0.0)


def wave(ch, f0, f1, side=1, period=12):
    """Raise one arm and wave it."""
    interp("BEZIER")
    arm = ch["arms"][0 if side < 0 else 1]
    key_idx(arm, "rotation_euler", 1, f0, 0.0)
    for f in range(int(f0) + 6, int(f1), period):
        key_idx(arm, "rotation_euler", 1, f, -2.5 * side)
        key_idx(arm, "rotation_euler", 1, f + period // 2, -2.0 * side)


def dog(name, loc, facing=0.0, scale=1.0, shadow=False, coll="SHOT"):
    """Blocky dog facing +Y before rotation."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale * (0.35 if shadow else 1), scale, scale)
    if shadow:
        body, dark = mat("shadow", SHADOW, alpha=0.82, rough=1.0, fog=False), None
        dark = body
    else:
        body, dark = mat("dog", (0.85, 0.6, 0.32)), mat("dogd", (0.55, 0.34, 0.18))
    parts = [obj(name + "_b", "cube", (0, 0, 0.75), (0.6, 1.2, 0.55), m=body, parent=root, coll=coll),
             obj(name + "_h", "cube", (0, 0.72, 1.15), (0.56, 0.52, 0.52), m=body, parent=root, coll=coll),
             obj(name + "_sn", "cube", (0, 1.04, 1.05), (0.32, 0.22, 0.24), m=dark, parent=root, coll=coll),
             obj(name + "_t", "cube", (0, -0.7, 1.05), (0.12, 0.12, 0.42), m=dark, parent=root, coll=coll,
                 rot=(R(-30), 0, 0))]
    for side in (-1, 1):
        parts.append(obj(name + f"_e{side}", "cube", (0.22 * side, 0.68, 1.44), (0.14, 0.2, 0.22), m=dark, parent=root,
                         coll=coll))
    legs = []
    for i, (lx, ly) in enumerate(((-0.2, 0.42), (0.2, 0.42), (-0.2, -0.42), (0.2, -0.42))):
        lp = empty(name + f"_l{i}", (lx, ly, 0.55), parent=root, coll=coll)
        parts.append(obj(name + f"_lm{i}", "cube", (0, 0, -0.27), (0.18, 0.18, 0.55), m=dark, parent=lp, coll=coll))
        legs.append(lp)
    if shadow:
        em = mat("eye", (1, 1, 1), emit=6.0, fog=False)
        for side in (-1, 1):
            parts.append(obj(name + f"_ey{side}", "cube", (0.29, 0.84, 1.24 + 0.0), (0.04, 0.1, 0.12), m=em,
                             parent=root, coll=coll))
            parts[-1].location.x = 0.29 * side
    else:
        for side in (-1, 1):
            obj(name + f"_ey{side}", "cube", (0.29 * side, 0.84, 1.24), (0.04, 0.1, 0.12), m=mat("blk", (0.05, 0.05, 0.05)),
                parent=root, coll=coll)
    for o in parts:
        if shadow:
            o.visible_shadow = False
    return dict(root=root, legs=legs)


def dog_walk(dg, f0, f1, p0, p1, period=10):
    interp("LINEAR")
    key(dg["root"], "location", f0, Vector(p0))
    key(dg["root"], "location", f1, Vector(p1))
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period) * 0.6
        for i, lp in enumerate(dg["legs"]):
            key_idx(lp, "rotation_euler", 0, f, a if i in (0, 3) else -a)


# ======================================================================  the town (static)
LAMPS = []


def build_town():
    T = "TOWN"
    obj("ground", "cube", (0, 20, -0.5), (300, 300, 1), m=mat("grass", (0.36, 0.62, 0.28)), coll=T)
    st = obj("street", "cube", (0, 20, 0.04), (8, 150, 0.1), m=cobble_mat(), coll=T)
    for sx in (-1, 1):
        obj(f"walk{sx}", "cube", (5.0 * sx, 20, 0.1), (2.2, 150, 0.2), m=mat("walk", (0.78, 0.74, 0.68)), coll=T)
        obj(f"curb{sx}", "cube", (3.95 * sx, 20, 0.12), (0.12, 150, 0.24), m=mat("curb", (0.6, 0.58, 0.56)), coll=T)
    rng = random.Random(7)
    wall_cols = [(0.95, 0.78, 0.55), (0.62, 0.8, 0.92), (0.95, 0.62, 0.55), (0.75, 0.88, 0.62), (0.98, 0.9, 0.6),
                 (0.8, 0.7, 0.9)]
    roof_cols = [(0.7, 0.25, 0.22), (0.3, 0.35, 0.55), (0.45, 0.3, 0.25), (0.25, 0.45, 0.35)]
    for sx in (-1, 1):
        for i, y in enumerate(range(-40, 90, 11)):
            if sx == -1 and 8 <= y <= 20:
                continue                    # bakery here
            if sx == 1 and 20 <= y <= 32:
                continue                    # bank here
            house(f"h{sx}_{i}", 10.5 * sx, y, rng.choice(wall_cols), rng.choice(roof_cols), sx, rng)
    bakery()
    bank()
    clock_tower()
    for sx in (-1, 1):
        for y in range(-30, 70, 10):
            lamp_post(4.4 * sx, y + (5 if sx > 0 else 0))
        for y in range(-36, 70, 22):
            tree(7.0 * sx, y + 3 * sx, rng)
    mail_truck((2.3, 42, 0))
    # crosswalk
    for k in range(7):
        obj(f"zebra{k}", "cube", (-3 + k * 1.0, 30, 0.1), (0.55, 2.6, 0.02), m=mat("zebra", (0.95, 0.95, 0.92)), coll=T)


def house(name, x, y, wall, roof, sx, rng):
    T = "TOWN"
    w, d, h = 6.0, 8.5, rng.choice([4.4, 5.2, 6.0])
    obj(name, "cube", (x + sx * 1.2, y, h / 2), (d * 0.75, w + 1.6, h), m=mat("wall", wall), coll=T)
    obj(name + "_roof", "prism", (x + sx * 1.2, y, h + 1.0), (d * 0.86, 2.4, w + 2.2), rot=(R(90), 0, 0),
        m=mat("roof", roof), coll=T)
    fx = x + sx * 1.2 - sx * d * 0.375 - sx * 0.02
    obj(name + "_door", "cube", (fx, y - 1.4, 1.1), (0.12, 1.2, 2.2), m=mat("door", (0.45, 0.28, 0.18)), coll=T)
    for wy in (y + 1.0, y + 2.9):
        for wz in (1.6, 3.4) if h > 4.5 else (1.6,):
            obj(name + f"_wf{wy}{wz}", "cube", (fx, wy, wz), (0.14, 1.3, 1.1), m=mat("frame", (0.97, 0.97, 0.95)), coll=T)
            obj(name + f"_wg{wy}{wz}", "cube", (fx - 0.04 * sx, wy, wz), (0.12, 1.05, 0.85),
                m=mat("glass", (0.55, 0.75, 0.95), rough=0.2), coll=T)


def bakery():
    T = "TOWN"
    x0, x1, y0, y1, h = -14.5, -7.0, 9.0, 19.0, 5.0
    wall = mat("bakwall", (0.98, 0.72, 0.76))
    inner = mat("bakin", (0.98, 0.88, 0.75))
    obj("bk_back", "cube", (x0, (y0 + y1) / 2, h / 2), (0.3, y1 - y0, h), m=inner, coll=T)
    obj("bk_s1", "cube", ((x0 + x1) / 2, y0, h / 2), (x1 - x0, 0.3, h), m=wall, coll=T)
    obj("bk_s2", "cube", ((x0 + x1) / 2, y1, h / 2), (x1 - x0, 0.3, h), m=wall, coll=T)
    obj("bk_roof", "cube", ((x0 + x1) / 2, (y0 + y1) / 2, h + 0.2), (x1 - x0 + 0.6, y1 - y0 + 0.6, 0.4),
        m=mat("bkroof", (0.55, 0.3, 0.25)), coll=T)
    obj("bk_floor", "cube", ((x0 + x1) / 2, (y0 + y1) / 2, 0.06), (x1 - x0, y1 - y0, 0.1),
        m=mat("bkfloor", (0.75, 0.55, 0.4)), coll=T)
    # inner side walls slightly warmer
    obj("bk_s1i", "cube", ((x0 + x1) / 2, y0 + 0.17, h / 2), (x1 - x0 - 0.4, 0.04, h - 0.1), m=inner, coll=T)
    obj("bk_s2i", "cube", ((x0 + x1) / 2, y1 - 0.17, h / 2), (x1 - x0 - 0.4, 0.04, h - 0.1), m=inner, coll=T)
    # front wall (facing +X) with a big window (y 10.5..14.5, z 1..3) and a door (y 16..17.4)
    fx = x1
    pieces = [((10.5 - y0), y0, 0, h), ((y1 - 17.4), 17.4, 0, h), ((16 - 14.5), 14.5, 0, h),
              ((14.5 - 10.5), 10.5, 0, 1.0), ((14.5 - 10.5), 10.5, 3.0, h), ((17.4 - 16), 16, 2.5, h)]
    for i, (wy, ys, zs, ze) in enumerate(pieces):
        obj(f"bk_f{i}", "cube", (fx, ys + wy / 2, (zs + ze) / 2), (0.3, wy, ze - zs), m=wall, coll=T)
    obj("bk_door", "cube", (fx - 0.05, 16.7, 1.25), (0.12, 1.4, 2.5), m=mat("bkdoor", (0.5, 0.25, 0.3)), coll=T)
    for k, (a, b) in enumerate(((10.5, 10.62), (14.38, 14.5))):
        obj(f"bk_wfr{k}", "cube", (fx + 0.05, (a + b) / 2, 2.0), (0.34, b - a, 2.0), m=mat("frame", (0.97, 0.97, 0.95)),
            coll=T)
    obj("bk_sill", "cube", (fx + 0.2, 12.5, 0.95), (0.5, 4.3, 0.12), m=mat("frame", (0.97, 0.97, 0.95)), coll=T)
    # striped awning
    for k in range(10):
        c = (0.9, 0.2, 0.25) if k % 2 == 0 else (0.98, 0.97, 0.94)
        obj(f"bk_aw{k}", "cube", (fx + 0.75, y0 + 0.5 + k * 1.0, 3.55), (1.7, 1.0, 0.1), rot=(0, R(-22), 0),
            m=mat("aw", c), coll=T)
    text("bk_sign", "BAKERY", (fx + 0.2, 14.0, 4.45), 0.85, mat("sign", (0.55, 0.25, 0.2)), rot=(R(90), 0, R(90)),
         extrude=0.08, coll=T)
    # interior: counter, shelves of bread
    obj("bk_counter", "cube", (-10.9, 13.5, 0.55), (0.9, 5.0, 1.1), m=mat("counter", (0.62, 0.4, 0.28)), coll=T)
    obj("bk_ctop", "cube", (-10.9, 13.5, 1.13), (1.1, 5.2, 0.1), m=mat("ctop", (0.95, 0.92, 0.86)), coll=T)
    for z in (1.6, 2.6, 3.6):
        obj(f"bk_sh{z}", "cube", (-14.0, 14, z), (0.7, 8.0, 0.08), m=mat("shelf", (0.55, 0.35, 0.22)), coll=T)
        for k in range(9):
            col = random.Random(int(z * 10) + k).choice([(0.85, 0.55, 0.25), (0.75, 0.45, 0.2), (0.95, 0.7, 0.35)])
            obj(f"bk_br{z}{k}", "sphere", (-14.0, 10.6 + k * 0.85, z + 0.2), (0.5, 0.7, 0.32), m=mat("bread", col),
                coll=T)
    L = bpy.data.lights.new("bk_light", "POINT")
    L.energy, L.color, L.shadow_soft_size = 220, (1.0, 0.85, 0.65), 1.0
    lo = bpy.data.objects.new("bk_light", L)
    COLL["TOWN"].objects.link(lo)
    lo.location = (-10.0, 14.0, 4.3)


def bank():
    T = "TOWN"
    x = 11.0
    obj("bank", "cube", (x + 1.5, 26, 3.5), (6.0, 11.0, 7.0), m=mat("bank", (0.82, 0.84, 0.88)), coll=T)
    obj("bank_top", "cube", (x + 1.3, 26, 7.2), (6.6, 11.8, 0.6), m=mat("bankt", (0.62, 0.64, 0.7)), coll=T)
    fx = x - 1.5
    for k, y in enumerate((21.5, 23.5, 28.5, 30.5)):
        obj(f"bank_col{k}", "cube", (fx - 0.35, y, 3.0), (0.5, 0.5, 6.0), m=mat("col", (0.95, 0.95, 0.96)), coll=T)
    obj("bank_win", "cube", (fx - 0.02, 26, 1.9), (0.1, 2.4, 1.6), m=mat("teller", (1.0, 0.85, 0.5), emit=1.5), coll=T)
    obj("bank_winf", "cube", (fx - 0.05, 26, 1.9), (0.08, 2.7, 1.9), m=mat("frame2", (0.4, 0.3, 0.25)), coll=T)
    obj("bank_ledge", "cube", (fx - 0.3, 26, 1.1), (0.6, 2.7, 0.12), m=mat("frame2", (0.4, 0.3, 0.25)), coll=T)
    text("bank_sign", "BANK", (fx - 0.1, 26, 5.6), 1.2, mat("banks", (0.2, 0.45, 0.3)), rot=(R(90), 0, R(-90)),
         extrude=0.08, coll=T)


def clock_tower():
    T = "TOWN"
    y = 64
    obj("tower", "cube", (0, y, 8), (4.0, 4.0, 16), m=mat("tower", (0.85, 0.72, 0.55)), coll=T)
    obj("tower_top", "prism", (0, y, 17.2), (4.6, 2.6, 4.6), rot=(R(90), 0, 0), m=mat("roof", (0.5, 0.25, 0.25)), coll=T)
    obj("clock_rim", "cyl", (0, y - 2.02, 12.5), (3.2, 3.2, 0.12), rot=(R(90), 0, 0), m=mat("rim", (0.3, 0.25, 0.2)),
        coll=T)
    obj("clock_face", "cyl", (0, y - 2.1, 12.5), (2.9, 2.9, 0.1), rot=(R(90), 0, 0),
        m=mat("clockf", (0.98, 0.96, 0.88), emit=0.25), coll=T)
    blk = mat("blk", (0.05, 0.05, 0.05))
    for k in range(12):
        a = R(k * 30)
        obj(f"tick{k}", "cube", (1.2 * math.sin(a), y - 2.18, 12.5 + 1.2 * math.cos(a)), (0.12, 0.04, 0.3),
            rot=(0, -a, 0), m=blk, coll=T)
    obj("hand_min", "cube", (0, y - 2.22, 12.5 + 0.55), (0.12, 0.04, 1.1), m=blk, coll=T)   # 12
    obj("hand_hr", "cube", (0, y - 2.24, 12.5 - 0.38), (0.16, 0.04, 0.76), m=blk, coll=T)   # 6


def lamp_post(x, y):
    T = "TOWN"
    obj(f"lp_{x}_{y}", "cyl", (x, y, 2.2), (0.18, 0.18, 4.4), m=mat("iron", (0.15, 0.17, 0.2)), coll=T)
    obj(f"lpb_{x}_{y}", "cube", (x, y, 4.45), (0.5, 0.5, 0.15), m=mat("iron", (0.15, 0.17, 0.2)), coll=T)
    head = obj(f"lph_{x}_{y}", "cube", (x, y, 4.85), (0.55, 0.55, 0.7), m=mat("lamp", (1.0, 0.85, 0.55), emit=0.0),
               coll=T)
    head.visible_shadow = False
    obj(f"lpt_{x}_{y}", "prism", (x, y, 5.3), (0.8, 0.5, 0.8), rot=(R(90), 0, 0), m=mat("iron", (0.15, 0.17, 0.2)),
        coll=T)
    L = bpy.data.lights.new(f"ll_{x}_{y}", "POINT")
    L.color, L.shadow_soft_size = (1.0, 0.78, 0.45), 0.3
    lo = bpy.data.objects.new(f"ll_{x}_{y}", L)
    COLL["TOWN"].objects.link(lo)
    lo.location = (x, y, 4.75)
    LAMPS.append(lo)


def tree(x, y, rng):
    T = "TOWN"
    obj(f"tr_{x}_{y}", "cube", (x, y, 1.3), (0.5, 0.5, 2.6), m=mat("trunk", (0.45, 0.3, 0.18)), coll=T)
    greens = [(0.25, 0.6, 0.25), (0.32, 0.7, 0.3), (0.2, 0.5, 0.22)]
    for k, (dx, dy, dz, s) in enumerate(((0, 0, 3.4, 2.0), (0.8, 0.3, 2.9, 1.3), (-0.8, -0.2, 3.0, 1.4),
                                        (0.2, -0.8, 3.1, 1.2), (-0.1, 0.7, 4.3, 1.3), (0.4, 0.0, 4.0, 1.1))):
        obj(f"lf_{x}_{y}_{k}", "cube", (x + dx, y + dy, dz), (s, s, s), rot=(0, 0, rng.uniform(0, 1)),
            m=mat("leaf", rng.choice(greens)), coll=T)


def mail_truck(p):
    T = "TOWN"
    x, y, _ = p
    obj("mt_body", "cube", (x, y - 0.4, 1.55), (2.2, 3.2, 2.2), m=mat("mtw", (0.96, 0.96, 0.98)), coll=T)
    obj("mt_cab", "cube", (x, y + 1.9, 1.25), (2.1, 1.6, 1.7), m=mat("mtb", (0.25, 0.45, 0.85)), coll=T)
    obj("mt_glass", "cube", (x, y + 2.71, 1.6), (1.8, 0.04, 0.6), m=mat("glass", (0.55, 0.75, 0.95), rough=0.2), coll=T)
    for sx in (-1, 1):
        obj(f"mt_st{sx}", "cube", (x + 1.11 * sx, y - 0.4, 1.3), (0.02, 3.2, 0.25), m=mat("mtr", (0.85, 0.2, 0.2)), coll=T)
        for wy in (y - 1.2, y + 1.9):
            obj(f"mt_wh{sx}{wy}", "cyl", (x + 1.0 * sx, wy, 0.42), (0.8, 0.8, 0.3), rot=(0, R(90), 0),
                m=mat("tire", (0.08, 0.08, 0.08)), coll=T)
    text("mt_txt", "MAIL", (x - 1.13, y - 0.4, 1.85), 0.6, mat("mtb", (0.25, 0.45, 0.85)), rot=(R(90), 0, R(-90)),
         extrude=0.02, coll=T)


# ======================================================================  lighting presets
SUN = None


def lighting(preset):
    w = bpy.context.scene.world
    bg = w.node_tree.nodes["Background"]
    lamp_m = [m for k, m in MATS.items() if k[0] == "lamp"]
    if preset in ("day", "morning"):
        SUN.data.energy = 2.3 if preset == "day" else 2.1
        SUN.data.color = (1.0, 0.94, 0.84) if preset == "day" else (1.0, 0.9, 0.85)
        SUN.rotation_euler = (R(48), 0, R(62))
        sky = (0.56, 0.74, 0.95) if preset == "day" else (0.7, 0.78, 0.95)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 0.62
        set_fog(tuple(c * 0.85 for c in sky))
        lamp_on = 0.0
    elif preset == "sunset":
        SUN.data.energy, SUN.data.color = 2.4, (1.0, 0.55, 0.28)
        SUN.rotation_euler = (R(76), 0, R(180 - 20))
        sky = (0.98, 0.58, 0.42)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 0.6
        set_fog(sky)
        lamp_on = 0.4
    else:  # night
        SUN.data.energy, SUN.data.color = 0.35, (0.45, 0.55, 1.0)
        SUN.rotation_euler = (R(40), 0, R(30))
        sky = (0.03, 0.05, 0.14)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 1.0
        set_fog((0.05, 0.08, 0.2))
        lamp_on = 1.0
    for m in lamp_m:
        m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 9.0 * lamp_on
    for lo in LAMPS:
        lo.data.energy = 260 * lamp_on
        lo.hide_render = lamp_on == 0


# ======================================================================  camera
CAM = TGT = None


def cam_move(keys, lens=26):
    """keys: [(frame, cam_pos, target_pos), ...] with smooth (eased) interpolation."""
    CAM.animation_data_clear()
    TGT.animation_data_clear()
    CAM.data.lens = lens
    interp("BEZIER")
    for f, cp, tp in keys:
        key(CAM, "location", f, Vector(cp))
        key(TGT, "location", f, Vector(tp))


def orbit(f0, f1, center, radius, a0, a1, z0, z1, tz=None, steps=6):
    keys = []
    for i in range(steps + 1):
        k = i / steps
        a = R(a0 + (a1 - a0) * k)
        keys.append((f0 + (f1 - f0) * k, (center[0] + radius * math.cos(a), center[1] + radius * math.sin(a),
                                           z0 + (z1 - z0) * k), (center[0], center[1], tz if tz is not None else center[2])))
    CAM.animation_data_clear()
    TGT.animation_data_clear()
    interp("LINEAR")
    for f, cp, tp in keys:
        key(CAM, "location", f, Vector(cp))
        key(TGT, "location", f, Vector(tp))


# ======================================================================  shots
MAIN = dict(shirt=(0.12, 0.62, 0.6), pants=(0.2, 0.22, 0.42), hair=(0.32, 0.2, 0.12), hood=(0.08, 0.5, 0.48))
PALS = [dict(shirt=(0.92, 0.3, 0.3), hair=(0.15, 0.1, 0.08)), dict(shirt=(0.98, 0.8, 0.2), hair=(0.55, 0.32, 0.12)),
        dict(shirt=(0.6, 0.4, 0.9), hair=(0.1, 0.08, 0.1)), dict(shirt=(1.0, 0.55, 0.2), hair=(0.9, 0.75, 0.4)),
        dict(shirt=(0.95, 0.5, 0.75), hair=(0.25, 0.15, 0.1)), dict(shirt=(0.3, 0.6, 0.95), hair=(0.4, 0.25, 0.15))]


def shot_street(n, cue):
    lighting("day")
    for i, (x, y0, d) in enumerate(((-5.0, -2, 1), (5.2, 14, -1), (-1.6, 6, 1), (1.8, 22, -1), (-4.8, 18, 1),
                                    (4.9, 2, 1))):
        ch = character(f"p{i}", **PALS[i], loc=(x, y0, 0.2 if abs(x) > 4 else 0.1), facing=180 if d > 0 else 0)
        walk(ch, 1, n, (x, y0, ch["root"].location.z), (x, y0 + d * n / 30 * 1.3, ch["root"].location.z),
             start_phase=i)
    cam_move([(1, (0, -16, 6.0), (0, 8, 1.6)), (n, (0, -3, 3.6), (0, 20, 1.4))], lens=24)


def shot_birthday(n, cue):
    lighting("day")
    kx, ky = 2.0, 0.0
    kid = character("kid", **MAIN, face="happy", loc=(kx, ky, 0.1), cast=False)
    obj("table", "cube", (kx - 1.8, ky, 0.5), (1.6, 1.3, 1.0), m=mat("cloth", (0.95, 0.5, 0.6)))
    obj("cake1", "cyl", (kx - 1.8, ky, 1.25), (1.1, 1.1, 0.5), m=mat("cake", (0.98, 0.9, 0.8)))
    obj("cake2", "cyl", (kx - 1.8, ky, 1.65), (0.8, 0.8, 0.3), m=mat("cakep", (0.98, 0.6, 0.75)))
    for k, ch_ in enumerate("12"):
        t = text(f"cnd{k}", ch_, (kx - 2.05 + k * 0.5, ky - 0.2, 2.15), 0.75, mat("candle", (0.95, 0.35, 0.55)),
                 rot=(R(90), 0, 0), extrude=0.08)
        fl = obj(f"flame{k}", "sphere", (kx - 2.05 + k * 0.5, ky - 0.2, 2.68), (0.14, 0.14, 0.24),
                 m=mat("flame", (1.0, 0.7, 0.2), emit=12, fog=False))
        fl.visible_shadow = False
    for k, c in enumerate([(0.9, 0.3, 0.4), (0.3, 0.6, 0.95), (0.98, 0.8, 0.2)]):          # balloons
        obj(f"bal{k}", "sphere", (kx - 3.0 + k * 0.5, ky + 0.6, 3.6 + k * 0.3), (0.6, 0.6, 0.75), m=mat("bal", c, rough=0.3))
        obj(f"str{k}", "cube", (kx - 3.0 + k * 0.5, ky + 0.6, 2.4 + k * 0.15), (0.02, 0.02, 2.2), m=mat("blk", (0.05,) * 3))
    sh = character("kid_sh", shadow=True, loc=(kx, ky + 0.05, 0.06))
    sh["root"].rotation_euler = (R(-90), 0, 0)          # lying flat behind the kid, head away from camera
    p0, p1 = cue["peel"], cue["standing"]
    interp("BEZIER")
    key(sh["root"], "rotation_euler", 1, (R(-90), 0, 0))
    key(sh["root"], "location", 1, Vector((kx, ky + 0.05, 0.06)))
    key(sh["root"], "rotation_euler", p0, (R(-90), 0, 0))
    key(sh["root"], "location", p0, Vector((kx, ky + 0.05, 0.06)))
    key(sh["root"], "rotation_euler", p1, (0, 0, 0))
    key(sh["root"], "location", p1, Vector((kx + 1.6, ky + 0.2, 0.1)))
    wave(sh, p1 + 2, n, side=1)
    wave(kid, p1 + 12, n, side=-1, period=14)
    orbit(1, n, (kx - 0.1, ky, 1.6), 9.5, -108, -76, 3.6, 2.9, tz=1.6)


def shot_bakery(n, cue):
    lighting("day")
    sh = character("baker_sh", shadow=True, hat="baker", loc=(-11.9, 13.5, 0.1), facing=90)
    sh["root"].scale = (1.0, 0.3, 1.0)
    dough = obj("dough", "sphere", (-10.9, 13.5, 1.32), (0.9, 0.7, 0.3), m=mat("dough", (0.98, 0.92, 0.78)))
    interp("BEZIER")
    for f in range(1, n + 1, 8):
        k = (f // 8) % 2
        for side, arm in enumerate(sh["arms"]):
            key_idx(arm, "rotation_euler", 0, f, -1.25 if (k + side) % 2 == 0 else -0.95)
        key(dough, "scale", f, Vector((0.9 + 0.25 * k, 0.75 + 0.15 * k, 0.32 - 0.1 * k)))
    for f in range(1, n + 1, 24):                       # a little happy head bob
        key_idx(sh["head"], "rotation_euler", 1, f, 0.12)
        key_idx(sh["head"], "rotation_euler", 1, f + 12, -0.12)
    cam_move([(1, (-7.5, 16.8, 3.1), (-11.6, 13.5, 2.0)), (n, (-7.9, 15.2, 2.7), (-11.6, 13.5, 2.0))], lens=20)


def shot_crossing(n, cue):
    lighting("day")
    g = character("guard_sh", shadow=True, vest=True, loc=(0.6, 27.6, 0.1), facing=-20)
    g["root"].scale = (1, 0.3, 1)
    arm = g["arms"][1]
    th = 2.6                                            # right arm raised up and out
    arm.rotation_euler = (0, -th, 0)
    up = Vector((math.sin(th), 0, math.cos(th)))         # world "up" in the arm's local frame
    hand = Vector((0, 0, -0.95))
    pole = obj("stop_pole", "cube", hand + up * 0.75, (0.09, 0.09, 1.5), rot=(0, th, 0),
               m=mat("iron", (0.15, 0.17, 0.2)), parent=arm)
    sign = obj("stop", "oct", hand + up * 1.75, (1.15, 1.15, 0.08), rot=(R(90), th, 0),
               m=mat("stopr", (0.9, 0.12, 0.12), emit=0.25), parent=arm)
    st = text("stop_txt", "STOP", hand + up * 1.75 + Vector((0, -0.06, 0)), 0.36, mat("white", (1, 1, 1), emit=0.4),
              rot=(R(90), th, 0), extrude=0.01, parent=arm)
    for o in (pole, sign, st):
        o.visible_shadow = False
    for i in range(3):
        kid = character(f"ck{i}", **PALS[i + 1], loc=(-5, 29.4 + (i % 2) * 0.9, 0.2), facing=-90, scale=0.72)
        f0 = 1 + i * 14
        walk(kid, f0, f0 + int(n * 0.85), (-5.2 - i * 1.4, 29.6 + (i % 2) * 0.9, 0.1),
             (4.6 - i * 1.4, 29.6 + (i % 2) * 0.9, 0.1), period=12)
    cam_move([(1, (6.5, 19.0, 3.4), (0.4, 28.6, 1.6)), (n, (3.6, 20.5, 2.8), (0.4, 28.8, 1.7))], lens=24)


def shot_dog(n, cue):
    lighting("day")
    d = dog("dog", (-0.2, 33, 0.1))
    s = dog("dog_sh", (-1.4, 32.6, 0.1), scale=0.75, shadow=True)
    dog_walk(d, 1, n, (-0.2, 33.5, 0.1), (-0.2, 33.5 + n / 30 * 1.6, 0.1))
    dog_walk(s, 1, n, (-1.3, 33.0, 0.1), (-1.3, 33.0 + n / 30 * 1.6, 0.1))
    for k in range(2):
        env = obj(f"letter{k}", "cube", (0, 1.32, 0.98 + k * 0.1), (1.6, 0.55, 0.4), rot=(R(-8 + 16 * k), 0, 0),
                  m=mat("paper", (0.98, 0.97, 0.92), emit=0.3, fog=False), parent=s["root"])
        env.visible_shadow = False
    y = 33 + n / 30 * 0.8
    cam_move([(1, (-6.0, 29.5, 2.4), (-0.6, 34.5, 1.0)), (n, (-5.6, 33.5 + n / 30 * 1.2, 2.2), (-0.6, y + 2.5, 1.0))],
             lens=24)


def shot_bank(n, cue):
    lighting("day")
    sh = [character(f"bq{i}", shadow=True, loc=(8.6, 26 - i * 1.6, 0.2), facing=-90) for i in range(3)]
    fam = [character(f"fa{i}", **PALS[i + 2], loc=(3.2 + (i % 2) * 0.9, 23.0 - (i // 2) * 1.2, 0.1), facing=-60 + i * 10,
                     scale=1.0 if i < 2 else 0.72) for i in range(3)]
    pay = cue["paycheck"]
    env = obj("pay_env", "cube", (0, -0.3, -1.0), (0.08, 0.6, 0.42), m=mat("paper", (0.98, 0.97, 0.92), fog=False),
              parent=sh[0]["arms"][1])
    env.scale = (0, 0, 0)
    interp("CONSTANT")
    key(env, "scale", 1, Vector((0, 0, 0)))
    key(env, "scale", max(2, pay - 16), Vector((0.08, 0.6, 0.42)))
    interp("BEZIER")
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, max(2, pay - 22), 0.0)
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, max(3, pay - 14), -1.2)
    # turn and walk to the family, hand it over
    t0 = max(4, pay - 8)
    key_idx(sh[0]["root"], "rotation_euler", 2, t0, R(-90))
    key_idx(sh[0]["root"], "rotation_euler", 2, t0 + 8, R(110))
    walk(sh[0], t0 + 8, t0 + 50, (8.6, 26, 0.2), (4.6, 23.6, 0.1))
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, t0 + 52, -1.3)
    for i, f in enumerate(fam[:3]):
        bounce(f, t0 + 50 + i * 3, n, period=12)
    walk(sh[1], t0 + 14, t0 + 40, (8.6, 24.4, 0.2), (8.6, 26, 0.2))
    walk(sh[2], t0 + 22, t0 + 48, (8.6, 22.8, 0.2), (8.6, 24.4, 0.2))
    cam_move([(1, (-2.2, 12.5, 4.4), (5.8, 24.2, 1.6)), (n, (-1.0, 14.6, 3.8), (5.8, 24.0, 1.5))], lens=24)


def shot_sunset(n, cue):
    lighting("sunset")
    people = []
    for i, x in enumerate((-1.8, 0.0, 1.8)):
        p = character(f"sp{i}", **PALS[i], loc=(x, 44, 0.1), cast=False)
        people.append(p)
        s = character(f"ss{i}", shadow=True, loc=(x, 55 + i * 1.5, 0.1))
        arrive = int(n * 0.55) + i * 6
        walk(s, 1, arrive, (x, 55 + i * 1.8, 0.1), (x, 44.4, 0.1), period=14, start_phase=i)
        interp("BEZIER")
        key(s["root"], "rotation_euler", arrive + 2, (0, 0, 0))
        key(s["root"], "rotation_euler", arrive + 22, (R(90), 0, 0))       # lie back down toward the camera
        key(s["root"], "location", arrive + 2, Vector((x, 44.4, 0.1)))
        key(s["root"], "location", arrive + 22, Vector((x, 44.0, 0.06)))
    cam_move([(1, (-2.6, 33.0, 2.4), (0, 50, 3.5)), (n, (-1.6, 36.0, 3.4), (0, 56, 6.5))], lens=24)


def shot_night(n, cue):
    lighting("night")
    me = character("me", **MAIN, face="confused", loc=(-2.6, 15.2, 0.1), cast=False)
    me["head"].rotation_euler = (R(22), 0, 0)
    me["arms"][0].rotation_euler = (0, R(-14), 0)
    me["arms"][1].rotation_euler = (0, R(14), 0)
    obj("hydrant", "cyl", (-1.0, 14.0, 0.55), (0.45, 0.45, 1.1), m=mat("hyd", (0.9, 0.2, 0.2)))
    obj("hydrant_t", "sphere", (-1.0, 14.0, 1.12), (0.45, 0.45, 0.35), m=mat("hyd", (0.9, 0.2, 0.2)))
    obj("bench", "cube", (-3.9, 13.0, 0.6), (0.7, 2.0, 0.12), m=mat("bench", (0.5, 0.32, 0.2)))
    obj("bench_b", "cube", (-4.2, 13.0, 1.0), (0.1, 2.0, 0.6), m=mat("bench", (0.5, 0.32, 0.2)))
    cam_move([(1, (-2.0, 7.2, 3.4), (-2.6, 15.2, 0.9)), (n, (-2.4, 10.6, 2.5), (-2.6, 15.2, 1.0))], lens=26)


def shot_morning(n, cue):
    lighting("morning")
    cut = cue["cut"]
    # phone on a bedside table (somewhere off-street)
    ph = (40, 0, 0)
    obj("bed_tab", "cube", (ph[0], ph[1], 0.5), (3.0, 2.0, 1.0), m=mat("tab", (0.7, 0.5, 0.35)))
    obj("bed_wall", "cube", (ph[0], ph[1] + 1.6, 2), (8, 0.2, 5), m=mat("bwall", (0.75, 0.85, 0.95)))
    phone = empty("phone", (ph[0], ph[1], 1.06))
    obj("ph_body", "cube", (0, 0, 0), (0.7, 1.35, 0.08), m=mat("phb", (0.08, 0.08, 0.1)), parent=phone)
    obj("ph_scr", "decal", (0, 0, 0.045), (0.62, 1, 1.24), rot=(R(-90), 0, 0),
        m=mat("phs", (1, 1, 1), emit=1.6, fog=False, image=os.path.join(PLAN["tex_dir"], "phone.png")), parent=phone)
    interp("LINEAR")
    for f in range(1, cut + 1, 2):
        on = (f // 12) % 3 != 2
        key(phone, "location", f, Vector((ph[0] + (0.025 if (on and f % 4 == 1) else -0.025 if on else 0), ph[1],
                                          1.06)))
        key_idx(phone, "rotation_euler", 2, f, (R(3) if (on and f % 4 == 1) else R(-3) if on else 0))
    # inside the bakery window: my shadow in my real hoodie, waving
    sh = character("hood_sh", shadow=True, hood=MAIN["hood"], shirt=MAIN["shirt"], loc=(-8.6, 12.5, 0.1), facing=90)
    sh["root"].scale = (1, 0.3, 1)
    for o in sh["parts"]:
        if o.name.endswith(("_body", "_armm-1", "_armm1")):
            o.material_slots[0].material = mat("hoodie", MAIN["shirt"], fog=False)
        if o.name.endswith("_hoodback"):
            o.material_slots[0].material = mat("hoodie2", MAIN["hood"], fog=False)
    wave(sh, cut, n, side=1, period=10)
    CAM.animation_data_clear()
    TGT.animation_data_clear()
    CAM.data.lens = 30
    interp("BEZIER")
    key(CAM, "location", 1, Vector((ph[0] + 0.2, ph[1] - 2.2, 2.6)))
    key(TGT, "location", 1, Vector((ph[0], ph[1], 1.0)))
    key(CAM, "location", cut - 1, Vector((ph[0] + 0.05, ph[1] - 1.3, 2.2)))
    key(TGT, "location", cut - 1, Vector((ph[0], ph[1] + 0.05, 1.0)))
    key(CAM, "location", cut, Vector((-1.5, 10.0, 2.0)))
    key(TGT, "location", cut, Vector((-8.6, 12.4, 1.9)))
    key(CAM, "location", n, Vector((-3.6, 11.4, 2.0)))
    key(TGT, "location", n, Vector((-8.6, 12.5, 1.9)))


def shot_town(n, cue):
    lighting("day")
    for i in range(4):
        ch = character(f"tp{i}", **PALS[i], loc=(-5 + (i % 2) * 10, 6 + i * 6, 0.2), facing=180 if i % 2 else 0)
        y0 = 6 + i * 6
        walk(ch, 1, n, (ch["root"].location.x, y0, 0.2), (ch["root"].location.x, y0 + (1 if i % 2 else -1) * n / 30 * 1.3, 0.2))
    orbit(1, n, (0, 22, 2), 30, -120, -95, 16, 14, tz=2)


SHOTS = dict(street=shot_street, birthday=shot_birthday, bakery=shot_bakery, crossing=shot_crossing, dog=shot_dog,
             bank=shot_bank, sunset=shot_sunset, night=shot_night, morning=shot_morning, town=shot_town)


# ======================================================================  main
def clear_shot():
    for o in list(COLL["SHOT"].objects):
        bpy.data.objects.remove(o, do_unlink=True)


def setup():
    global FOG, SUN, CAM, TGT
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    for name in ("TOWN", "SHOT"):
        c = bpy.data.collections.new(name)
        sc.collection.children.link(c)
        COLL[name] = c
    FOG = fog_group()
    build_meshes()
    w = bpy.data.worlds.new("World")
    sc.world = w
    try:
        w.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    sd = bpy.data.lights.new("sun", "SUN")
    sd.angle = R(4)
    SUN = bpy.data.objects.new("sun", sd)
    sc.collection.objects.link(SUN)
    cd = bpy.data.cameras.new("cam")
    cd.sensor_fit = "VERTICAL"
    CAM = bpy.data.objects.new("cam", cd)
    sc.collection.objects.link(CAM)
    TGT = bpy.data.objects.new("tgt", None)
    sc.collection.objects.link(TGT)
    tc = CAM.constraints.new("TRACK_TO")
    tc.target, tc.track_axis, tc.up_axis = TGT, "TRACK_NEGATIVE_Z", "UP_Y"
    sc.camera = CAM
    build_town()
    r = sc.render
    r.engine = "BLENDER_EEVEE"
    r.fps = 30
    r.image_settings.file_format = "PNG"
    ee = sc.eevee
    ee.taa_render_samples = PLAN.get("samples", 8)
    ee.use_shadows = True
    ee.shadow_ray_count, ee.shadow_step_count = 1, 4
    try:
        ee.shadow_resolution_scale = 0.75
    except Exception:  # noqa: BLE001
        pass
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"


def main():
    global PLAN
    PLAN = json.load(open(sys.argv[1]))
    test = "--test" in sys.argv
    only = None
    if "--only" in sys.argv:
        only = {int(x) for x in sys.argv[sys.argv.index("--only") + 1].split(",")}
    setup()
    sc = bpy.context.scene
    W, H = (540, 960) if test else PLAN["render_size"]
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.resolution_percentage = 100
    for s in PLAN["scenes"]:
        if only and s["id"] not in only:
            continue
        clear_shot()
        n = s["frames"]
        SHOTS[s["shot"]](n, s["cues"])
        out = os.path.join(PLAN["frames_dir"], f"s{s['id']:02d}")
        os.makedirs(out, exist_ok=True)
        if test:
            f = s.get("preview_frame", int(n * 0.6))
            sc.frame_set(f)
            sc.render.filepath = os.path.join(PLAN["test_dir"], f"scene_{s['id']:02d}_{s['shot']}.png")
            bpy.ops.render.render(write_still=True)
        else:
            sc.frame_start, sc.frame_end = 1, n
            sc.render.filepath = os.path.join(out, "f_")
            sc.render.use_overwrite = False
            bpy.ops.render.render(animation=True)
        print(f"SCENE_DONE {s['id']}", flush=True)


PLAN = {}
if __name__ == "__main__":
    main()
