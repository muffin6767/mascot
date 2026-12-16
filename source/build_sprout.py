"""Builds Sprout (mascot option 1) in Blender and exports a web-ready .glb.
With --bloop it builds Bloop instead: the same rig on a rounder bean, with no leaf and no feet.

Run:  blender --background --factory-startup --python build_sprout.py -- [--render] [--bloop | --pom | --pom-burgundy]

Every part the web player animates is its own named object with its pivot at the
point it should rotate or scale around:
  Sprout (root, ground) > Body (ground pivot, squash) > Leaf, HandL, HandR,
  Eyes (blink pivot) > EyeL/EyeR, EyesHappy, EyesClosed, Mouth, Glasses, Zzz
"""
import bpy, bmesh, math, os, sys
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
RENDER = "--render" in sys.argv
CHAR = ("bloop" if "--bloop" in sys.argv else "pom_burgundy" if "--pom-burgundy" in sys.argv
        else "pom" if "--pom" in sys.argv else "sprout")
BLOOP = CHAR == "bloop"     # Bloop: burgundy fur, bigger sparklier eyes, plum brows (Sprout keeps his look)
POM = CHAR.startswith("pom")   # Pom: a shaggy pom-pom with a simple kawaii face, no brows, tiny hidden hands
                               # (pom: raspberry, pom_burgundy: burgundy)
ROUND = BLOOP or POM        # round body, no leaf, no feet

# Body ellipsoid (Blender units, Z up, face looks toward -Y)
BC = Vector((0, 0, 0.70))      # body centre
RX, RY, RZ = 0.66, 0.60, 0.74  # radii (RZ is the upper half; lower half is flatter)
RZ_LOW = 0.56
TAPER = 0.12                   # how much the head narrows toward the top (egg shape)
if CHAR == "bloop":            # a rounder, squatter bean
    RX, RY, RZ, TAPER = 0.71, 0.63, 0.66, 0.03
if POM:                       # a near-round ball
    RX, RY, RZ, TAPER = 0.7, 0.68, 0.68, 0.0


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def srgb(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


def mat(name, color, rough=0.7, sheen=0.0, sheen_tint="#FFFFFF", coat=0.0, emit=None, metallic=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metallic
    if sheen:
        b.inputs["Sheen Weight"].default_value = sheen
        b.inputs["Sheen Tint"].default_value = srgb(sheen_tint)
        b.inputs["Sheen Roughness"].default_value = 0.35
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = 0.08
    if emit:
        b.inputs["Emission Color"].default_value = srgb(emit)
        b.inputs["Emission Strength"].default_value = 1.0
    return m


def link(obj, parent=None):
    bpy.context.scene.collection.objects.link(obj)
    if parent:
        obj.parent = parent
    return obj


def empty(name, loc, parent=None):
    o = bpy.data.objects.new(name, None)
    o.empty_display_size = 0.1
    o.location = loc
    return link(o, parent)


def ellipsoid(name, center, radii, material, parent, segs=22, rings=11, rot=(0, 0, 0), pivot=None):
    """UV sphere scaled to radii, mesh baked so scale stays 1; origin at pivot (world)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=1.0)
    R = Matrix.Rotation(rot[2], 4, 'Z') @ Matrix.Rotation(rot[1], 4, 'Y') @ Matrix.Rotation(rot[0], 4, 'X')
    S = Matrix.Diagonal((radii[0], radii[1], radii[2], 1))
    piv = Vector(pivot) if pivot else Vector(center)
    bm.transform(Matrix.Translation(Vector(center) - piv) @ R @ S)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(material)
    o = bpy.data.objects.new(name, me)
    link(o)
    o.location = piv
    reparent(o, parent)
    return o


def world_loc(o):
    """World position of an object whose ancestors are translate-only empties."""
    v = Vector(o.location)
    p = o.parent
    while p:
        v += Vector(p.location)
        p = p.parent
    return v


def local_part(name, loc, radii, material, parent, half=0, segs=24, rings=14):
    """Ellipsoid in the parent's local space. half=1 keeps the top half, -1 the bottom (eyelids)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=1.0)
    if half:
        kill = [v for v in bm.verts if v.co.z * half < -1e-4]
        bmesh.ops.delete(bm, geom=kill, context='VERTS')
    bm.transform(Matrix.Diagonal((radii[0], radii[1], radii[2], 1)))
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(material)
    o = bpy.data.objects.new(name, me)
    link(o)
    o.parent = parent
    o.location = loc
    return o


def reparent(o, parent):
    """Parent o under a translate-only empty, keeping its world position."""
    if parent:
        w = world_loc(o)
        o.parent = parent
        o.location = w - world_loc(parent)


def smoothstep_(a, b, x):
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def surface_y(x, z):
    """Front (-Y) surface of the body at (x, z)."""
    dz = (z - BC.z) / (RZ if z >= BC.z else RZ_LOW)
    rx = RX * (1 - TAPER * max(0.0, dz))
    v = 1 - (x / rx) ** 2 - dz ** 2
    return -RY * math.sqrt(max(v, 0.0))


def on_face(x, z, inset=0.0):
    y = surface_y(x, z)
    return Vector((x, y + inset, z))


def face_rot(x, z):
    """Rotation that lays a flat decal on the body surface at (x, z)."""
    y = surface_y(x, z)
    dz = (z - BC.z) / (RZ if z >= BC.z else RZ_LOW)
    n = Vector((x / RX ** 2, y / RY ** 2, dz / RZ)).normalized()
    yaw = math.atan2(n.x, -n.y)
    pitch = math.atan2(n.z, math.hypot(n.x, n.y))
    return (pitch, 0.0, yaw)


def arc_mesh(name, center, radius, start, end, thick, material, parent, rot=(0, 0, 0)):
    """A rounded tube along an arc in the XZ plane (for happy / closed eyes)."""
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = thick
    cu.bevel_resolution = 3
    cu.use_fill_caps = True
    sp = cu.splines.new('POLY')
    n = 14
    sp.points.add(n - 1)
    for i in range(n):
        a = start + (end - start) * i / (n - 1)
        sp.points[i].co = (radius * math.cos(a), 0, radius * math.sin(a), 1)
    o = bpy.data.objects.new(name, cu)
    link(o)
    o.location = center
    o.rotation_euler = rot
    o.data.materials.append(material)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(deps))
    mo = bpy.data.objects.new(name, me)
    link(mo)
    mo.matrix_world = o.matrix_world
    bpy.data.objects.remove(o)
    for p in me.polygons:
        p.use_smooth = True
    reparent(mo, parent)
    return mo


def tube(name, pts, thick, material, parent, pivot):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = thick
    cu.bevel_resolution = 3
    cu.use_fill_caps = True
    sp = cu.splines.new('BEZIER')
    sp.bezier_points.add(len(pts) - 1)
    for bp, p in zip(sp.bezier_points, pts):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = 'AUTO'
    o = bpy.data.objects.new(name + "_c", cu)
    link(o)
    o.data.materials.append(material)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(deps))
    bpy.data.objects.remove(o)
    me.transform(Matrix.Translation(-Vector(pivot)))
    for p in me.polygons:
        p.use_smooth = True
    mo = bpy.data.objects.new(name, me)
    link(mo)
    mo.location = pivot
    reparent(mo, parent)
    return mo


def body_mesh(material, parent):
    me = bpy.data.meshes.new("BodyMesh")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=24, radius=1.0)
    for v in bm.verts:
        x, y, z = v.co
        if z >= 0:
            s = 1 - TAPER * z
            v.co = Vector((x * RX * s, y * RY * s, z * RZ))
        else:
            v.co = Vector((x * RX, y * RY, z * RZ_LOW))
        v.co.z = max(v.co.z, -0.52)
        v.co += BC
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(material)
    o = bpy.data.objects.new("BodyMesh", me)
    link(o)
    reparent(o, parent)
    return o


def build():
    reset()
    sc = bpy.context.scene

    M = {
        "plush": mat("Plush", "#8A1347", rough=0.8, sheen=0.4, sheen_tint="#E2609A") if BLOOP      # burgundy
        else mat("Plush", "#8A1347", rough=0.8, sheen=0.4, sheen_tint="#E2609A") if CHAR == "pom_burgundy"
        else mat("Plush", "#B8134F", rough=0.8, sheen=0.4, sheen_tint="#FF7FAE") if POM             # raspberry
        else mat("Plush", "#EA8EB0", rough=0.8, sheen=0.4, sheen_tint="#FFD3E2"),
        "belly": mat("Belly", "#F6C1D3", rough=0.85, sheen=0.4, sheen_tint="#FFFFFF"),
        "berry": mat("Berry", "#97144D", rough=0.6, sheen=0.6, sheen_tint="#E2609A"),
        "leaf": mat("Leaf", "#A81D5D", rough=0.45, coat=0.3),
        "eye": mat("Eye", "#1A0A10", rough=0.08, coat=1.0),
        "eyeglow": mat("EyeGlow", "#C4407A", rough=0.12, coat=1.0, emit="#E0508E"),
        "white": mat("Shine", "#FFFFFF", rough=0.3, emit="#FFFFFF"),
        "cheek": mat("Cheek", "#F57AA6", rough=0.9),
        "mouth": mat("MouthDark", "#4A0A24", rough=0.6),
        "tongue": mat("Tongue", "#FF86B0", rough=0.6),
        "frame": mat("Frames", "#F7A8C8" if ROUND else "#7A1043", rough=0.35, coat=0.6),     # Bloop: blush frames on burgundy
        "brow": mat("Brow", "#3A0618" if BLOOP else "#6E0E38", rough=0.6),     # Bloop: deep plum on burgundy fur
        "line": mat("Line", "#FFDCE9", rough=0.5),     # light face lines that read on burgundy fur
        "lid": mat("Lid", "#E37FA6", rough=0.7, sheen=0.4, sheen_tint="#FFD3E2"),
        "paper": mat("Paper", "#FFF8F0", rough=0.8),
        "ink": mat("Ink", "#97144D", rough=0.8),
        "amber": mat("Amber", "#FFC56B", rough=0.6),
        "teal": mat("Teal", "#5FCBBE", rough=0.6),
        "blushf": mat("BlushFolder", "#F6B6CC", rough=0.6),
        "box": mat("Box", "#8E1550", rough=0.5, coat=0.4),
        "boxin": mat("BoxInside", "#5E0B30", rough=0.8),
        "bulb": mat("Bulb", "#FFE7A6", rough=0.1, emit="#FFD27A"),
        "metal": mat("BulbBase", "#C9B8C2", rough=0.3, metallic=1.0),
        "drop": mat("Drop", "#8FD8F0", rough=0.05, coat=1.0),
        "heart": mat("Heart", "#E2508E", rough=0.35, coat=0.6),
        "wave": mat("Wave", "#E2609A", rough=0.5, emit="#F07AAA"),
        "spark": mat("Spark", "#FFD27A", rough=0.3, emit="#FFC54D"),
        "mask": mat("Mask", "#8E1D4E", rough=0.38, sheen=0.6, sheen_tint="#FFC2D8", coat=0.3),
        "lash": mat("Lash", "#FFD9E6", rough=0.5),
    }
    bub = bpy.data.materials.new("Bubble")
    bub.use_nodes = True
    bb = bub.node_tree.nodes["Principled BSDF"]
    bb.inputs["Base Color"].default_value = srgb("#FFE6F0")
    bb.inputs["Roughness"].default_value = 0.02
    bb.inputs["Transmission Weight"].default_value = 0.8
    bb.inputs["IOR"].default_value = 1.25
    bb.inputs["Coat Weight"].default_value = 1.0
    M["bubble"] = bub
    M["eyeglow"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 0.35

    root = empty("Sprout", (0, 0, 0))
    body = empty("Body", (0, 0, 0), root)

    body_mesh(M["plush"], body)
    ellipsoid("Belly", (0, -0.42, 0.44), (0.28, 0.16, 0.2), M["belly"], body, rot=(0.3, 0, 0))

    # feet (Bloop has none: he sits straight on the ground)
    for s in (-1, 1) if CHAR == "sprout" else ():
        ellipsoid(f"Foot{'L' if s < 0 else 'R'}", (0.22 * s, -0.18, 0.12), (0.16, 0.2, 0.09), M["berry"], body)

    # hands (pivot at the shoulder so they swing)
    for s, nm in ((-1, "HandL"), (1, "HandR")):
        sx = 0.62 * s
        if POM:   # tiny nubs tucked into the long fur; they only show when they move
            ellipsoid(nm, (sx - 0.01 * s, -0.14, 0.52), (0.1, 0.095, 0.13), M["plush"], body, rot=(0, 0.35 * s, 0), pivot=(sx, -0.12, 0.67))
        else:
            ellipsoid(nm, (sx + 0.06 * s, -0.16, 0.55), (0.135, 0.125, 0.175), M["plush"], body, rot=(0, 0.35 * s, 0), pivot=(sx, -0.12, 0.67))

    # leaf sprout (pivot at the stem base on top of the head)
    top = BC.z + RZ * 0.98
    leaf = empty("Leaf", (0, 0, top - 0.02), body)
    if ROUND:   # no leaf: Leaf stays as an empty pivot so the shared animations still run
        pass
    else:
        tube("Stem", [(0, 0, top - 0.04), (-0.02, 0, top + 0.12), (0.05, 0, top + 0.24)], 0.028, M["berry"], leaf, (0, 0, top - 0.02))
        ellipsoid("LeafR", (0.2, 0, top + 0.3), (0.22, 0.03, 0.085), M["leaf"], leaf, rot=(0, -0.45, 0))
        ellipsoid("LeafL", (-0.1, 0, top + 0.24), (0.15, 0.028, 0.065), M["leaf"], leaf, rot=(0, 0.55, 0))

    # eyes: each eye is a pivot (oriented to the face) holding a glossy bead and two shines.
    # The pivot scales to blink, squint and go wide, and tilts for worried looks.
    # Eyes is the parent for look offsets.
    # Bloop: big, low-set, wide-apart eyes read as the cutest
    EZ, EX, ER = (0.78, 0.226, 0.104) if BLOOP else (0.79, 0.2, 0.078) if POM else (0.80, 0.215, 0.088)
    eyes = empty("Eyes", (0, surface_y(0, EZ), EZ), body)
    for s, side in ((-1, "L"), (1, "R")):
        x = EX * s
        p = on_face(x, EZ, 0.014)
        piv = empty("EyePivot" + side, (0, 0, 0), None)
        piv.parent = eyes
        piv.location = p - world_loc(eyes)
        piv.rotation_euler = face_rot(x, EZ)
        if BLOOP:
            local_part("Eye" + side, (0, 0, 0), (ER, ER * 0.55, ER * 1.16), M["eye"], piv, segs=32, rings=16)
            # a soft berry glow in the lower half of each eye, like light shining up through it
            local_part("Eye" + side + "Glow", (0, -0.43 * ER, -0.44 * ER), (0.64 * ER, 0.14 * ER, 0.38 * ER), M["eyeglow"], piv, segs=24, rings=12)
            # a big main sparkle, a smaller one opposite, and a tiny twinkle
            local_part("Eye" + side + "Shine", (-0.3 * ER, -0.52 * ER, 0.38 * ER), (0.36 * ER, 0.15 * ER, 0.34 * ER), M["white"], piv)
            local_part("Eye" + side + "Shine2", (0.38 * ER, -0.5 * ER, -0.34 * ER), (0.16 * ER, 0.08 * ER, 0.16 * ER), M["white"], piv)
            local_part("Eye" + side + "Shine3", (0.12 * ER, -0.55 * ER, 0.62 * ER), (0.08 * ER, 0.05 * ER, 0.08 * ER), M["white"], piv)
        else:
            local_part("Eye" + side, (0, 0, 0), (ER, ER * 0.55, ER * 1.1), M["eye"], piv)
            local_part("Eye" + side + "Shine", (-0.32 * ER, -0.5 * ER, 0.38 * ER), (0.3 * ER, 0.14 * ER, 0.28 * ER), M["white"], piv)
            local_part("Eye" + side + "Shine2", (0.36 * ER, -0.5 * ER, -0.36 * ER), (0.13 * ER, 0.07 * ER, 0.13 * ER), M["white"], piv)

    # eyebrows: little burgundy arcs above each eye, pivot at their centre
    for s, side in ((-1, "L"), (1, "R")):
        x, z = EX * s, EZ + (0.175 if BLOOP else 0.155)
        b = arc_mesh("Brow" + side + "Mesh", (0, 0, 0), 0.09, math.radians(52), math.radians(128), 0.021, M["brow"], None)
        b.location = (0, 0, -0.075 * math.sin(math.radians(90)) + 0.0)
        brow = empty("Brow" + side, on_face(x, z, -0.006), body)
        brow.rotation_euler = face_rot(x, z)
        b.parent = brow
        b.location = (0, 0, -0.082)

    if POM:
        for n in ("BrowL", "BrowR"):
            for o in [bpy.data.objects[n]] + list(bpy.data.objects[n].children_recursive):
                o.hide_render = True

    # happy (^ ^) and closed (u u) eyes, hidden by the player until needed
    happy = empty("EyesHappy", (0, surface_y(0, EZ), EZ), body)
    closed = empty("EyesClosed", (0, surface_y(0, EZ), EZ), body)
    for s in (-1, 1):
        x = EX * s
        c = on_face(x, EZ - 0.03, -0.01)
        yaw = face_rot(x, EZ)[2]
        arc_mesh("Happy" + ("L" if s < 0 else "R"), c, 0.075 if BLOOP else 0.07 if POM else 0.065, math.radians(20), math.radians(160), 0.021 if BLOOP else 0.023 if POM else 0.016, M["eye"], happy, rot=(0, 0, yaw))
        c2 = on_face(x, EZ + 0.03, -0.01)
        arc_mesh("Closed" + ("L" if s < 0 else "R"), c2, 0.075 if BLOOP else 0.07 if POM else 0.065, math.radians(200), math.radians(340), 0.02 if BLOOP else 0.021 if POM else 0.015, M["eye"], closed, rot=(0, 0, yaw))

    # cheeks
    if POM:
        M["cheek"].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = srgb("#FFB3CB")
    for s in (-1, 1):
        x, z = (0.34 * s, 0.67) if POM else (0.37 * s, 0.68)
        ellipsoid("Cheek" + ("L" if s < 0 else "R"), on_face(x, z, 0.01), (0.105, 0.012, 0.065) if POM else (0.085, 0.012, 0.05),
                  M["cheek"], body, rot=face_rot(x, z))

    # mouth: pivot at the top edge so a Z-scale opens it downward
    MZ = 0.66
    mp = on_face(0, MZ, 0.004)
    mouth = empty("Mouth", (0, mp.y, MZ), body)
    hole = local_part("MouthHole", (0, 0.0, 0), (0.1, 0.022, 0.085), M["mouth"], mouth, half=-1, segs=32, rings=16)
    hole.rotation_euler = (0.18, 0, 0)
    local_part("Tongue", (0, -0.01, -0.058), (0.055, 0.014, 0.024), M["tongue"], mouth)

    # glasses (shown when thinking)
    g = empty("Glasses", (0, surface_y(0, EZ) - 0.05, EZ), body)
    for s in (-1, 1):
        x = EX * s
        p = on_face(x, EZ, -0.045)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.14 if BLOOP else 0.12, minor_radius=0.014, major_segments=40, minor_segments=8,
                                         location=p, rotation=(math.pi / 2, 0, face_rot(x, EZ)[2]))
        t = bpy.context.active_object
        t.name = "Lens" + ("L" if s < 0 else "R")
        for f in t.data.polygons:
            f.use_smooth = True
        t.data.materials.append(M["frame"])
        reparent(t, g)
    bx = 0.085 if BLOOP else 0.09
    tube("Bridge", [on_face(-bx, EZ + 0.01, -0.05), on_face(0, EZ + 0.04, -0.06), on_face(bx, EZ + 0.01, -0.05)], 0.012, M["frame"], g, world_loc(g))

    # Zzz (shown when sleeping)
    zz = empty("Zzz", (0.55, -0.1, 1.45), root)
    for i, (dx, dz, sz) in enumerate(((0, 0, 0.16), (0.16, 0.16, 0.11))):
        bpy.ops.object.text_add(location=(0.55 + dx, -0.1, 1.45 + dz), rotation=(math.pi / 2, 0, 0))
        t = bpy.context.active_object
        t.data.body = "z"
        t.data.size = sz
        t.data.extrude = 0.012
        t.data.align_x = 'CENTER'
        t.data.materials.append(M["berry"])
        bpy.ops.object.convert(target='MESH')
        t = bpy.context.active_object
        t.name = f"Z{i}"
        reparent(t, zz)

    # closed smile line (shown when the mouth is shut)
    # an O mouth (oh / ooh / yawn) and a frown (uh-oh), hidden until a state uses them
    mo_ = empty("MouthO", on_face(0, MZ - 0.035, 0.004), body)
    local_part("MouthOHole", (0, 0.004, 0), (0.06, 0.02, 0.072), M["mouth"], mo_, segs=32, rings=16).rotation_euler = (0.18, 0, 0)
    local_part("MouthOTongue", (0, -0.008, -0.04), (0.034, 0.012, 0.022), M["tongue"], mo_)
    mo_.scale = (1e-4,) * 3
    fr_ = empty("Frown", on_face(0, MZ - 0.06, -0.004), body)
    fa = arc_mesh("FrownMesh", (0, 0, 0), 0.058, math.radians(30), math.radians(150), 0.016, M["mouth"], None)
    fa.parent = fr_; fa.location = (0, 0, 0); fa.rotation_euler = face_rot(0, MZ - 0.06)
    fr_.scale = (1e-4,) * 3
    sm = arc_mesh("SmileMesh", (0, 0, 0), 0.06, math.radians(208), math.radians(332), 0.012 if BLOOP else 0.0095, M["mouth"], None)
    smile = empty("Smile", on_face(0, MZ + 0.012, -0.004), body)
    sm.parent = smile
    sm.location = (0, 0, 0.03)

    # > < eyes for 'oops'
    xe = empty("EyesX", (0, surface_y(0, EZ), EZ), body)
    for s_, side in ((-1, "L"), (1, "R")):
        x = EX * s_
        tip = -0.035 * s_   # > on the left eye, < on the right: both point to the middle
        tube("X" + side, [on_face(x - tip, EZ + 0.055, -0.012), on_face(x + tip, EZ, -0.02), on_face(x - tip, EZ - 0.055, -0.012)],
             0.019 if ROUND else 0.016, M["eye"], xe, world_loc(xe))
    xe.scale = (1e-4,) * 3

    props(M, root, body, MZ)
    if ROUND:   # without feet the body would float; set it down on the ground (props stay put)
        body.location.z -= 0.16
    bpy.ops.object.select_all(action='DESELECT')
    return root


def box_part(name, size, loc, material, parent, rot=(0, 0, 0), bevel=0.0):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.transform(Matrix.Diagonal((size[0], size[1], size[2], 1)))
    if bevel:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, segments=3, affect='EDGES')
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = bool(bevel)
    me.materials.append(material)
    o = bpy.data.objects.new(name, me)
    link(o)
    o.parent = parent
    o.location = loc
    o.rotation_euler = rot
    return o


def star_mesh(name, size, material, parent):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '2D'; cu.fill_mode = 'BOTH'; cu.extrude = size * 0.15; cu.bevel_depth = size * 0.06; cu.bevel_resolution = 2
    sp = cu.splines.new('POLY')
    n = 8
    sp.points.add(n - 1)
    for i in range(n):
        a = math.pi / 2 + 2 * math.pi * i / n
        r = size if i % 2 == 0 else size * 0.32
        sp.points[i].co = (r * math.cos(a), r * math.sin(a), 0, 1)
    sp.use_cyclic_u = True
    o = bpy.data.objects.new(name + "_c", cu); link(o); o.data.materials.append(material)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(o)
    h = bpy.data.objects.new(name, me); link(h); h.parent = parent; h.rotation_euler = (math.pi / 2, 0, 0)
    return h


def heart_mesh(name, size, material, parent):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '2D'
    cu.fill_mode = 'BOTH'
    cu.extrude = size * 0.12
    cu.bevel_depth = size * 0.1
    cu.bevel_resolution = 3
    sp = cu.splines.new('POLY')
    n = 48
    sp.points.add(n - 1)
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        sp.points[i].co = (x * size / 17, y * size / 17, 0, 1)
    sp.use_cyclic_u = True
    o = bpy.data.objects.new(name + "_c", cu)
    link(o)
    o.data.materials.append(material)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(o)
    for p in me.polygons:
        p.use_smooth = True
    h = bpy.data.objects.new(name, me)
    link(h)
    h.parent = parent
    h.rotation_euler = (math.pi / 2, 0, 0)
    return h


def props(M, root, body, MZ):
    """Extra pieces the states use. All start hidden (scale ~0); the animation pops them in."""
    tiny = (1e-4,) * 3
    # filing drawer for 'thinking', standing on the floor right in front of Sprout
    fb = empty("FileBox", (0.0, -0.76, 0.0), root)
    if POM:
        # a filing drawer anyone recognises: a front panel with a pull handle and a label, and upright
        # manila folders with tabs at different spots, paper peeking between them. The player widens it
        # 1.45x in X while thinking, so X sizes here are divided by that.
        k = 1 / 1.45
        dr_m = mat("Drawer", "#F7CFDD", rough=0.45, coat=0.3)
        front_m = mat("DrawerFront", "#EDA6C2", rough=0.4, coat=0.4)
        manila = mat("Manila", "#F4D08C", rough=0.7)
        manila2 = mat("Manila2", "#EBC173", rough=0.7)
        # an open drawer: a floor and walls tall enough that the folders stand inside, not on top of a block
        H = 0.38
        box_part("BoxBody", (0.6 * k, 0.34, 0.05), (0, 0, 0.025), dr_m, fb, bevel=0.012)
        box_part("BoxBack", (0.6 * k, 0.03, H), (0, 0.155, H / 2), dr_m, fb, bevel=0.012)
        for sx_ in (-1, 1):
            box_part("BoxSide" + ("L" if sx_ < 0 else "R"), (0.03 * k, 0.34, H), (sx_ * 0.285 * k, 0, H / 2), dr_m, fb, bevel=0.012)
        box_part("BoxFront", (0.66 * k, 0.04, H + 0.02), (0, -0.185, (H + 0.02) / 2), front_m, fb, bevel=0.025)
        box_part("BoxHandle", (0.2 * k, 0.04, 0.045), (0, -0.215, 0.25), M["berry"], fb, bevel=0.019)
        box_part("BoxLabel", (0.16 * k, 0.012, 0.06), (0, -0.208, 0.13), M["paper"], fb, bevel=0.004)
        tabs = (-0.17, 0.0, 0.15, -0.08, 0.11)
        for i, (dy, col, tx) in enumerate(zip((-0.1, -0.045, 0.01, 0.065, 0.12),
                                             (manila, M["blushf"], manila2, manila, M["blushf"]), tabs)):
            # each folder hangs from a hinge at its base so he can flip it forward
            piv = empty(f"FolderPiv{i}", (0, dy, 0.05), fb)          # standing on the drawer floor
            box_part(f"Folder{i}", (0.54 * k, 0.012, 0.31), (0, 0, 0.155), col, piv, bevel=0.004)
            box_part(f"FolderTab{i}", (0.15 * k, 0.012, 0.08), (tx * k, 0, 0.33), col, piv, bevel=0.008)
            if i in (0, 2, 3):
                box_part(f"Sheet{i}", (0.46 * k, 0.006, 0.29), (0.02 * k, 0.022, 0.155), M["paper"], piv, bevel=0.002)
    else:
        box_part("BoxBody", (0.46, 0.34, 0.3), (0, 0, 0.15), M["box"], fb, bevel=0.03)
        box_part("BoxHole", (0.4, 0.28, 0.02), (0, 0, 0.3), M["boxin"], fb)
        box_part("BoxLabel", (0.16, 0.01, 0.07), (0, -0.172, 0.17), M["paper"], fb, bevel=0.005)
        for i, (dx, col, tilt) in enumerate(((-0.13, "amber", -0.12), (-0.04, "teal", 0.05), (0.05, "blushf", -0.05), (0.14, "paper", 0.14))):
            box_part(f"Folder{i}", (0.035, 0.26, 0.2), (dx, 0, 0.34), M[col], fb, rot=(0, tilt, 0), bevel=0.006)
    fb.scale = tiny
    # papers that fly out of the drawer
    for i in range(1, 4):
        pp = empty(f"Paper{i}", (0.98, -0.05, 0.4), root)
        box_part(f"Paper{i}Sheet", (0.16, 0.006, 0.2), (0, 0, 0), M["paper"], pp, bevel=0.002)
        for k in range(3):
            box_part(f"Paper{i}Line{k}", (0.1 - 0.02 * (k == 2), 0.008, 0.012), (-0.01 * (k == 2), -0.004, 0.05 - 0.04 * k), M["ink"], pp)
        pp.scale = tiny
    # light bulb for the 'found it' moment
    bulb = empty("Bulb", (0.0, -0.1, 2.42), root)
    local_part("BulbGlass", (0, 0, 0.05), (0.1, 0.1, 0.11), M["bulb"], bulb)
    me = bpy.data.meshes.new("BulbBaseMesh")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=0.045, radius2=0.045, depth=0.07)
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(M["metal"])
    bo = bpy.data.objects.new("BulbBase", me); link(bo); bo.parent = bulb; bo.location = (0, 0, -0.07)
    bulb.scale = tiny
    # sweat drop for 'oops' (rides on the body)
    drop = empty("Drop", (0.42, -0.4, 1.32), body)
    me = bpy.data.meshes.new("DropMesh")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=1.0)
    for v in bm.verts:
        z = v.co.z
        k = 1 - max(0.0, z) * 0.92
        v.co = Vector((v.co.x * 0.05 * k, v.co.y * 0.04 * k, z * 0.075 + max(0.0, z) * 0.03))
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(M["drop"])
    do = bpy.data.objects.new("DropMesh", me); link(do); do.parent = drop
    drop.scale = tiny
    # hearts for 'happy'
    for i in range(1, 4):
        hz = empty(f"Heart{i}", (0, -0.2, 1.4), root)
        heart_mesh(f"Heart{i}Mesh", 0.13, M["heart"], hz)
        hz.scale = tiny
    # nose bubble for 'sleeping'
    nb = empty("Bubble", on_face(0.09, MZ + 0.02, -0.05), body)
    local_part("BubbleMesh", (0, 0, 0), (0.095, 0.095, 0.095), M["bubble"], nb, segs=32, rings=16)
    nb.scale = tiny
    # sound waves for 'listening': arcs around the left of the head, pivot at the head centre
    for i, r in enumerate((0.9, 1.0, 1.1), 1):
        w = empty(f"Wave{i}", (0, -0.05, 1.0), root)
        a = arc_mesh(f"Wave{i}Mesh", (0, 0, 0), r, math.radians(150), math.radians(210), 0.018, M["wave"], None)
        a.parent = w
        w.scale = tiny
    # speech bubble with three dots for 'talking'
    sp = empty("Speech", (0.82, -0.3, 1.62), root)
    local_part("SpeechBody", (0, 0, 0), (0.27, 0.05, 0.19), M["paper"], sp, segs=32, rings=16)
    me = bpy.data.meshes.new("SpeechTailMesh")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.07, radius2=0.0, depth=0.16)
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(M["paper"])
    tl = bpy.data.objects.new("SpeechTail", me); link(tl); tl.parent = sp
    tl.location = (-0.18, 0, -0.15); tl.rotation_euler = (0, math.radians(-140), 0)
    for k in range(3):
        d = empty(f"Dot{k + 1}", (0.82 + (k - 1) * 0.11, -0.36, 1.62), root)
        local_part(f"Dot{k + 1}Mesh", (0, 0, 0), (0.035, 0.02, 0.035), M["ink"], d)
        d.parent = sp
        d.location = ((k - 1) * 0.11, -0.055, 0)
    sp.scale = tiny
    # sparkles for 'happy' and the wake entrance
    for i in range(1, 5):
        st = empty(f"Spark{i}", (0, -0.3, 1.5), root)
        star_mesh(f"Spark{i}Mesh", 0.09, M["spark"], st)
        st.scale = tiny
    # sleep mask for 'sleeping': a soft satin band hugging the head, wide over the eyes, thin strap
    # behind. Built in body space around the vertical axis so scaling X/Y slides it up onto the
    # (narrower) forehead and it still hugs. Pivot at the eye line.
    EZ, EXE = 0.80, 0.215
    def ell(z):
        dz = (z - BC.z) / (RZ if z >= BC.z else RZ_LOW)
        k = math.sqrt(max(1 - dz * dz, 0.0))
        return RX * (1 - TAPER * max(0.0, dz)) * k, RY * k
    def mask_pt(ph, z, off):
        ax, ay = ell(z)
        x, y = ax * math.sin(ph), -ay * math.cos(ph)
        n = Vector((x / ax ** 2, y / ay ** 2, 0)).normalized()
        return Vector((x, y, z - EZ)) + n * off
    phe = math.asin(EXE / ell(EZ)[0])
    def edges(ph):
        a = abs(ph)
        w = 1 - smoothstep_(math.radians(42), math.radians(66), a)
        lobe = math.exp(-((a - phe) / math.radians(16)) ** 2)
        top_m = EZ + 0.095 + 0.025 * lobe
        bot_m = EZ - 0.10 - 0.025 * lobe + 0.045 * math.exp(-(ph / math.radians(9)) ** 2)
        return EZ + 0.045 + (top_m - EZ - 0.045) * w, EZ + 0.005 + (bot_m - EZ - 0.005) * w
    NU, NV, OFF, TH = 128, 9, 0.065, 0.03
    me = bpy.data.meshes.new("MaskMesh")
    bm = bmesh.new()
    grid = []
    for layer, off in ((0, OFF), (1, OFF + TH)):
        rows = []
        for j in range(NV):
            row = []
            for i in range(NU):
                ph = -math.pi + 2 * math.pi * i / NU
                t_, b_ = edges(ph)
                z = b_ + (t_ - b_) * j / (NV - 1)
                row.append(bm.verts.new(mask_pt(ph, z, off)))
            rows.append(row)
        grid.append(rows)
    for layer in (0, 1):
        R = grid[layer]
        for j in range(NV - 1):
            for i in range(NU):
                q = [R[j][i], R[j][(i + 1) % NU], R[j + 1][(i + 1) % NU], R[j + 1][i]]
                bm.faces.new(q if layer else q[::-1])
    for j in (0, NV - 1):   # close the top and bottom rims
        for i in range(NU):
            a, b = grid[0][j], grid[1][j]
            q = [a[i], a[(i + 1) % NU], b[(i + 1) % NU], b[i]]
            bm.faces.new(q[::-1] if j else q)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(M["mask"])
    mk = empty("Mask", (0, 0, EZ), body)
    mo = bpy.data.objects.new("MaskBand", me); link(mo); mo.parent = mk
    sub = mo.modifiers.new("s", 'SUBSURF'); sub.levels = sub.render_levels = 1
    # little closed eyes stitched on the mask
    for s_ in (-1, 1):
        pts = [mask_pt(s_ * phe + s_ * d, EZ + dzz, OFF + TH + 0.004) for d, dzz in
               ((-math.radians(9), 0.012), (0, -0.018), (math.radians(9), 0.012))]
        W = Vector((0, 0, EZ))
        tube("MaskEye" + ("L" if s_ < 0 else "R"), [q + W for q in pts], 0.011, M["lash"], mk, W)
        for d in (-0.6, 0.0, 0.6):
            ph = s_ * phe + d * math.radians(8)
            a = mask_pt(ph, EZ - 0.012 + 0.012 * abs(d) * 0.9 - 0.006, OFF + TH + 0.004)
            b = mask_pt(ph + d * math.radians(3), EZ - 0.045 + 0.012 * abs(d), OFF + TH + 0.004)
            tube(f"MaskLash{s_}{d}", [a + W, (a + b) / 2 + W, b + W], 0.007, M["lash"], mk, W)
    mk.scale = tiny

    # --- thinking options (Pom-sized, standing on the floor in front) -------------------------------
    lap_m = mat("LaptopShell", "#EDBDD1", rough=0.35, coat=0.4)
    keys_m = mat("LaptopKeys", "#5C1233", rough=0.6)
    scr_m = mat("LaptopScreen", "#FFE6F0", rough=0.2, emit="#FFE6F0")
    scr_m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 2.2
    lap = empty("Laptop", (0.0, -1.0, 0.0), root)
    box_part("LapBase", (0.62, 0.4, 0.035), (0, 0, 0.02), lap_m, lap, bevel=0.012)
    box_part("LapKeys", (0.52, 0.22, 0.01), (0, -0.04, 0.04), keys_m, lap, bevel=0.003)
    box_part("LapPad", (0.16, 0.08, 0.008), (0, -0.155, 0.04), keys_m, lap, bevel=0.003)
    lid = empty("LapLid", (0.0, -0.8, 0.035), lap)                       # hinge on the edge nearest Pom
    lid.location = (0.0, 0.2, 0.035)
    lid.rotation_euler = (math.radians(-14), 0, 0)                         # opened toward him
    box_part("LapLidShell", (0.62, 0.025, 0.28), (0, 0, 0.14), lap_m, lid, bevel=0.012)
    box_part("LapScreen", (0.56, 0.006, 0.23), (0, 0.016, 0.145), scr_m, lid, bevel=0.002)
    lt = bpy.data.lights.new("ScreenGlow", 'AREA'); lt.energy = 0.0; lt.size = 0.5; lt.color = (1.0, 0.86, 0.92)
    lo = bpy.data.objects.new("ScreenGlow", lt); link(lo); lo.parent = lid; lo.location = (0, 0.08, 0.15)
    lo.rotation_euler = (math.radians(-90), 0, 0)                          # facing Pom
    lap.scale = tiny
    # thought cloud with three dots, up and to the right of the head
    cloud_m = mat("Cloud", "#FFFFFF", rough=0.65, sheen=0.5, sheen_tint="#FFD6E6")
    cl = empty("ThinkCloud", (0.62, -0.45, 1.55), root)
    for i, (dx, dz, r) in enumerate(((-0.15, -0.02, 0.12), (0.0, 0.05, 0.15), (0.16, -0.01, 0.12), (0.02, -0.07, 0.12))):
        local_part(f"CloudPuff{i}", (dx, 0, dz), (r, r * 0.75, r), cloud_m, cl, segs=24, rings=12)
    for i, (dx, dz, r) in enumerate(((-0.3, -0.24, 0.045), (-0.4, -0.36, 0.028))):
        local_part(f"CloudTrail{i}", (dx, 0, dz), (r, r * 0.75, r), cloud_m, cl, segs=16, rings=8)
    for k in range(3):
        local_part(f"CloudDot{k}", ((k - 1) * 0.085, -0.12, -0.005), (0.026, 0.015, 0.026), M["ink"], cl)
    cl.scale = tiny
    # a little notepad and a pencil
    pad = empty("Notepad", (-0.22, -0.9, 0.18), root)
    pad.rotation_euler = (math.radians(-35), math.radians(8), math.radians(12))
    box_part("PadBack", (0.24, 0.016, 0.3), (0, 0, 0), M["box"], pad, bevel=0.006)
    box_part("PadPage", (0.21, 0.01, 0.25), (0, -0.012, -0.012), M["paper"], pad, bevel=0.003)
    for k in range(4):
        box_part(f"PadLine{k}", (0.15 - 0.04 * (k == 3), 0.006, 0.01), (-0.02 * (k == 3), -0.019, 0.07 - 0.045 * k), M["ink"], pad)
    pad.scale = tiny
    pen_m = mat("Pencil", "#F7B84B", rough=0.5)
    pen = empty("Pencil", (0.1, -0.98, 0.22), root)
    pen.rotation_euler = (math.radians(-20), math.radians(-35), 0)
    me = bpy.data.meshes.new("PencilBody")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.018, radius2=0.018, depth=0.24)
    bm.to_mesh(me); bm.free()
    me.materials.append(pen_m)
    pb = bpy.data.objects.new("PencilBody", me); link(pb); pb.parent = pen
    me = bpy.data.meshes.new("PencilTip")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.018, radius2=0.0, depth=0.05)
    bm.to_mesh(me); bm.free()
    me.materials.append(M["ink"])
    pt = bpy.data.objects.new("PencilTip", me); link(pt); pt.parent = pen; pt.location = (0, 0, -0.145); pt.rotation_euler = (math.pi, 0, 0)
    local_part("PencilEraser", (0, 0, 0.135), (0.02, 0.02, 0.025), M["cheek"], pen)
    pen.scale = tiny


def export(path):
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.export_scene.gltf(
        filepath=path, export_format='GLB', use_selection=False, export_apply=True,
        export_yup=True, export_texcoords=False, export_normals=True,
        export_materials='EXPORT', export_cameras=False, export_lights=False, export_animations=False,
    )


def preview(path):
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.resolution_x = sc.render.resolution_y = 640
    sc.render.film_transparent = False
    sc.view_settings.view_transform = 'Standard'
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = srgb("#FBEFF3")
    w.node_tree.nodes["Background"].inputs[1].default_value = 1.0
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    link(cam)
    cam.location = (0.0, -4.2, 1.0)
    cam.rotation_euler = (math.radians(88), 0, 0)
    cam.data.lens = 50
    sc.camera = cam
    for name, loc, energy, size in (("Key", (-2.5, -3, 3.5), 260, 3), ("Fill", (3, -2, 1.5), 90, 3), ("Rim", (0, 3, 3), 300, 2)):
        L = bpy.data.objects.new(name, bpy.data.lights.new(name, 'AREA'))
        L.data.energy = energy
        L.data.size = size
        link(L)
        L.location = loc
        L.rotation_euler = (Vector((0, 0, 0.7)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    for nm in ("EyesHappy", "EyesClosed", "Glasses", "Zzz"):
        o = bpy.data.objects[nm]
        for c in [o] + list(o.children_recursive):
            c.hide_render = True
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    build()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, CHAR + ".blend"))
    if CHAR != "sprout":
        print("SPROUT_DONE", CHAR)
        sys.exit(0)
    export(os.path.join(HERE, "sprout.glb"))
    if RENDER:
        preview(os.path.join(HERE, "sprout_preview.png"))
    print("SPROUT_DONE", os.path.getsize(os.path.join(HERE, "sprout.glb")))
