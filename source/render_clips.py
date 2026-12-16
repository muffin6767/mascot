"""Grows real fur on Sprout, animates every state and renders looping clips (Cycles, GPU).

Run after build_sprout.py:
  blender --background sprout.blend --python render_clips.py -- --still          # one test frame
  blender --background sprout.blend --python render_clips.py -- --states idle,happy
  blender --background sprout.blend --python render_clips.py                    # every state

Frames land in renders/<state>/####.png (RGBA). encode_clips.ps1 turns them into
transparent WebM (VP9 alpha) plus an MP4 fallback on the blush card colour.
"""
import bpy, bmesh, math, os, sys
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
CHAR = os.path.splitext(os.path.basename(bpy.data.filepath))[0]      # sprout, bloop or pom (same animations)
POM = CHAR.startswith("pom")          # pom (raspberry) and pom_burgundy
ROUND = CHAR == "bloop" or POM        # shorter characters with no leaf or feet, played quicker
RENDERS = os.path.join(HERE, "renders" if CHAR == "sprout" else "renders_" + CHAR)
STILLS = os.path.join(HERE, "stills" if CHAR == "sprout" else "stills_" + CHAR)
BROW = os.environ.get("BROW")     # try a brow colour for stills: a hex colour, or "none"
FURTRY = os.environ.get("FURTRY")  # try a look for stills: flat, tips, sun, rim, grad, gradrev, glow, face, both, or a patch
# burgundy Pom variants (same model, copied to these file names): a round light face, or a reversed gradient
LOOK = {"pom_burgundy_face": "disc", "pom_burgundy_e2": "gradrev"}.get(CHAR)
if FURTRY:
    STILLS += "_fur_" + FURTRY + os.environ.get("GTAG", "")
if BROW:
    STILLS += "_brow_" + BROW.lstrip("#")
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
STILL = "--still" in ARGS
ONLY = None
for a in ARGS:
    if a.startswith("--states"):
        ONLY = ARGS[ARGS.index(a) + 1].split(",") if a == "--states" else a.split("=", 1)[1].split(",")
FPS = 30
SIZE = 560


def srgb(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


# ---------------------------------------------------------------- fur
def fur_material(name, root, tip):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    hair = nt.nodes.new("ShaderNodeBsdfHairPrincipled")
    hair.parametrization = 'COLOR'
    hair.inputs["Roughness"].default_value = 0.42
    hair.inputs["Radial Roughness"].default_value = 0.7
    hair.inputs["Coat"].default_value = 0.15
    info = nt.nodes.new("ShaderNodeHairInfo")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = srgb(root)
    ramp.color_ramp.elements[1].color = srgb(tip)
    ramp.color_ramp.elements[1].position = 0.85
    nt.links.new(info.outputs["Intercept"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], hair.inputs["Color"])
    nt.links.new(hair.outputs[0], out.inputs["Surface"])
    return m


def sock(node, name, inputs=True, typ=None):
    for s in (node.inputs if inputs else node.outputs):
        if s.name == name and s.enabled and (typ is None or s.type == typ):
            return s
    raise KeyError(f"{node.bl_idname}.{name}")


def fur_group():
    ng = bpy.data.node_groups.new("Fur", 'GeometryNodeTree')
    I = ng.interface
    I.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    for nm, typ, dv in (("Density", 'NodeSocketFloat', 9000.0), ("Length", 'NodeSocketFloat', 0.065),
                        ("Radius", 'NodeSocketFloat', 0.0032), ("Droop", 'NodeSocketFloat', 0.022), ("Seed", 'NodeSocketInt', 0)):
        s = I.new_socket(nm, in_out='INPUT', socket_type=typ)
        s.default_value = dv
    I.new_socket("Material", in_out='INPUT', socket_type='NodeSocketMaterial')
    I.new_socket("Source", in_out='INPUT', socket_type='NodeSocketObject')
    I.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    mask = N.new("GeometryNodeInputNamedAttribute"); mask.data_type = 'FLOAT'; sock(mask, "Name").default_value = "fur"
    src = N.new("GeometryNodeObjectInfo"); src.transform_space = 'ORIGINAL'
    L.new(gi.outputs["Source"], sock(src, "Object"))
    dist = N.new("GeometryNodeDistributePointsOnFaces"); dist.distribute_method = 'RANDOM'
    L.new(sock(src, "Geometry", False), sock(dist, "Mesh"))
    dens = N.new("ShaderNodeMath"); dens.operation = 'MULTIPLY'
    L.new(gi.outputs["Density"], dens.inputs[0]); L.new(sock(mask, "Attribute", False), dens.inputs[1])
    L.new(dens.outputs[0], sock(dist, "Density"))
    L.new(gi.outputs["Seed"], sock(dist, "Seed"))

    line = N.new("GeometryNodeCurvePrimitiveLine")
    sock(line, "End").default_value = (0, 0, 1)
    res = N.new("GeometryNodeResampleCurve")
    sock(res, "Count").default_value = 5
    L.new(sock(line, "Curve", False), sock(res, "Curve"))

    rnd = N.new("FunctionNodeRandomValue"); rnd.data_type = 'FLOAT'
    sock(rnd, "Min", typ='VALUE').default_value = 0.55
    sock(rnd, "Max", typ='VALUE').default_value = 1.0
    m1 = N.new("ShaderNodeMath"); m1.operation = 'MULTIPLY'
    L.new(sock(rnd, "Value", False, 'VALUE'), m1.inputs[0]); L.new(gi.outputs["Length"], m1.inputs[1])
    # hair is shorter where the mask fades (around the eyes, mouth and cheeks)
    m2 = N.new("ShaderNodeMath"); m2.operation = 'MULTIPLY'
    L.new(m1.outputs[0], m2.inputs[0]); L.new(sock(mask, "Attribute", False), m2.inputs[1])

    inst = N.new("GeometryNodeInstanceOnPoints")
    L.new(sock(dist, "Points", False), sock(inst, "Points"))
    L.new(sock(res, "Curve", False), sock(inst, "Instance"))
    L.new(sock(dist, "Rotation", False), sock(inst, "Rotation"))
    L.new(m2.outputs[0], sock(inst, "Scale"))
    real = N.new("GeometryNodeRealizeInstances")
    L.new(sock(inst, "Instances", False), sock(real, "Geometry"))

    # droop with gravity and a little curl from noise, more toward the tips
    sp = N.new("GeometryNodeSplineParameter")
    f2 = N.new("ShaderNodeMath"); f2.operation = 'POWER'; f2.inputs[1].default_value = 2.0
    L.new(sock(sp, "Factor", False), f2.inputs[0])
    dr = N.new("ShaderNodeMath"); dr.operation = 'MULTIPLY'
    L.new(f2.outputs[0], dr.inputs[0]); L.new(gi.outputs["Droop"], dr.inputs[1])
    dvec = N.new("ShaderNodeCombineXYZ")
    neg = N.new("ShaderNodeMath"); neg.operation = 'MULTIPLY'; neg.inputs[1].default_value = -1.0
    L.new(dr.outputs[0], neg.inputs[0]); L.new(neg.outputs[0], dvec.inputs["Z"])
    pos = N.new("GeometryNodeInputPosition")
    noise = N.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 18.0
    L.new(pos.outputs[0], noise.inputs["Vector"])
    cen = N.new("ShaderNodeVectorMath"); cen.operation = 'SUBTRACT'; cen.inputs[1].default_value = (0.5, 0.5, 0.5)
    L.new(noise.outputs["Color"], cen.inputs[0])
    curl = N.new("ShaderNodeVectorMath"); curl.operation = 'SCALE'
    L.new(cen.outputs[0], curl.inputs[0])
    cf = N.new("ShaderNodeMath"); cf.operation = 'MULTIPLY'; cf.inputs[1].default_value = 0.05
    L.new(sock(sp, "Factor", False), cf.inputs[0]); L.new(cf.outputs[0], sock(curl, "Scale"))
    off = N.new("ShaderNodeVectorMath"); off.operation = 'ADD'
    L.new(dvec.outputs[0], off.inputs[0]); L.new(curl.outputs[0], off.inputs[1])
    setp = N.new("GeometryNodeSetPosition")
    L.new(sock(real, "Geometry", False), sock(setp, "Geometry")); L.new(off.outputs[0], sock(setp, "Offset"))

    # taper
    tp = N.new("ShaderNodeMath"); tp.operation = 'MULTIPLY_ADD'
    L.new(sock(sp, "Factor", False), tp.inputs[0]); tp.inputs[1].default_value = -0.85; tp.inputs[2].default_value = 1.0
    rr = N.new("ShaderNodeMath"); rr.operation = 'MULTIPLY'
    L.new(tp.outputs[0], rr.inputs[0]); L.new(gi.outputs["Radius"], rr.inputs[1])
    rad = N.new("GeometryNodeSetCurveRadius")
    L.new(sock(setp, "Geometry", False), sock(rad, "Curve")); L.new(rr.outputs[0], sock(rad, "Radius"))
    mat = N.new("GeometryNodeSetMaterial")
    L.new(sock(rad, "Curve", False), sock(mat, "Geometry")); L.new(gi.outputs["Material"], sock(mat, "Material"))

    L.new(sock(mat, "Geometry", False), go.inputs["Geometry"])
    return ng


def fur_mask(obj, features):
    """Vertex group 'fur': 0 on the eyes, mouth and cheeks, easing to 1 around them."""
    att = obj.data.attributes.new("fur", 'FLOAT', 'POINT')
    mw = obj.matrix_world
    for v in obj.data.vertices:
        p = mw @ v.co
        w = 1.0
        for f in features:
            c, r = f[0], f[1]
            floor = f[2] if len(f) > 2 else 0.0          # >0 keeps a short velvet fuzz instead of bare skin
            d = (p - Vector(c)).length
            t = max(0.0, min(1.0, (d - r) / 0.07))
            w = min(w, floor + (1 - floor) * t * t * (3 - 2 * t))
        att.data[v.index].value = w


def add_fur(obj, ng, material, density, length, seed, features=()):
    sub = obj.modifiers.new("Smooth", 'SUBSURF'); sub.levels = 1; sub.render_levels = 2
    fur_mask(obj, features)
    g = ng.copy(); g.name = "Fur_" + obj.name
    for item in g.interface.items_tree:
        if getattr(item, "in_out", "") == 'INPUT':
            v = {"Density": density, "Length": length, "Seed": seed, "Material": material, "Source": obj}.get(item.name)
            if v is not None:
                item.default_value = v
    fo = bpy.data.objects.new("Fur_" + obj.name, bpy.data.hair_curves.new("Fur_" + obj.name))
    bpy.context.scene.collection.objects.link(fo)
    fo.parent = obj
    fo.matrix_parent_inverse.identity()
    fo.location = (0, 0, 0); fo.rotation_euler = (0, 0, 0); fo.scale = (1, 1, 1)
    fo.data.materials.append(material)
    md = fo.modifiers.new("Fur", 'NODES'); md.node_group = g


def grow_fur():
    ng = fur_group()
    body_fur = (fur_material("FurBody", "#560A2C", "#A3285F") if CHAR == "bloop"     # Bloop: burgundy, lighter tips
                else fur_material("FurBody", "#560A2C", "#A3285F") if CHAR.startswith("pom_burgundy")
                else fur_material("FurBody", "#8E0A3E", "#F2508A") if POM    # Pom: raspberry
                else fur_material("FurBody", "#D2668F", "#FFD7E5"))
    belly_fur = fur_material("FurBelly", "#EBA2BD", "#FFF3F7")
    O = bpy.data.objects
    bpy.context.view_layer.update()
    eyes = O["Eyes"].matrix_world.translation
    feats = []
    for nm in ("EyeL", "EyeR"):
        bb = [O[nm].matrix_world @ Vector(c) for c in O[nm].bound_box]
        feats.append((sum(bb, Vector()) / 8, 0.15 if CHAR == "bloop" else 0.14 if POM else 0.125))
    for nm in ("BrowL", "BrowR") if not POM else ():     # Pom has no brows, so no bare patches for them
        feats.append((O[nm].matrix_world.translation.copy(), 0.085))
    feats.append(((0, eyes.y, eyes.z - 0.17), 0.12))
    if FURTRY == "velvet":   # a short velvety face panel
        feats.append(((0, eyes.y + 0.06, eyes.z - 0.07), 0.3, 0.3))
    for nm in ("CheekL", "CheekR"):
        bb = [O[nm].matrix_world @ Vector(c) for c in O[nm].bound_box]
        feats.append((sum(bb, Vector()) / 8, 0.06))
    if POM:   # long shaggy pom-pom fur, one colour all over
        add_fur(O["BodyMesh"], ng, body_fur, 7500, 0.12, 1, feats)
        add_fur(O["Belly"], ng, body_fur, 7500, 0.11, 2)
        add_fur(O["HandL"], ng, body_fur, 9000, 0.07, 3)
        add_fur(O["HandR"], ng, body_fur, 9000, 0.07, 4)
        return
    add_fur(O["BodyMesh"], ng, body_fur, 9000, 0.07, 1, feats)
    add_fur(O["Belly"], ng, belly_fur, 9000, 0.05, 2)
    add_fur(O["HandL"], ng, body_fur, 9000, 0.045, 3)
    add_fur(O["HandR"], ng, body_fur, 9000, 0.045, 4)


# ---------------------------------------------------------------- scene
def setup_render():
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == 'OPTIX'
    sc.cycles.device = 'GPU'
    sc.cycles.samples = 48
    sc.render.use_persistent_data = True                       # keep the scene on the GPU between frames
    sc.cycles.use_denoising = True
    sc.cycles.denoiser = 'OPTIX'
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.max_bounces = 6
    sc.render.resolution_x = sc.render.resolution_y = SIZE
    sc.render.film_transparent = True
    sc.render.fps = FPS
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'Standard'
    sc.view_settings.look = 'None'
    w = bpy.data.worlds.new("W"); sc.world = w; w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value = srgb("#FFF2F6"); bg.inputs[1].default_value = 0.7
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    sc.collection.objects.link(cam)
    cam.location = (0.0, -5.2, 1.2)
    cam.rotation_euler = (math.radians(89), 0, 0)
    cam.data.lens = 60
    sc.camera = cam
    for name, loc, energy, size, col in (("Key", (-2.6, -3.2, 3.6), 380, 3.5, "#FFFFFF"), ("Fill", (3.0, -2.6, 1.4), 140, 4, "#FFE9F0"),
                                         ("Rim", (1.4, 3.0, 3.0), 520, 2.5, "#FFF4F8"), ("RimL", (-2.2, 2.6, 2.0), 300, 2.5, "#FFE3EC")):
        L = bpy.data.objects.new(name, bpy.data.lights.new(name, 'AREA'))
        L.data.energy = energy; L.data.size = size; L.data.color = srgb(col)[:3]
        sc.collection.objects.link(L)
        L.location = loc
        L.rotation_euler = (Vector((0, 0, 0.9)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()


# ---------------------------------------------------------------- animation
# Every clip is a function of time returning a pose (a dict of channels).
# Loops return exactly to their base pose (their value at t=0) every half second, so the
# player can leave any state almost immediately; in/out clips are short (0.2-0.9 s) and
# blend between one shared NEUTRAL pose and each state's base:
#   A loop --(exit)--> A out --> B in --> B loop
# Props are (x, y, z, rot, scale) tuples or None; a prop missing on one side of a blend
# scales in from zero instead of popping.
import json, time

TAU = 2 * math.pi
HIDE = 1e-4


def clamp(v, a=0.0, b=1.0):
    return max(a, min(b, v))


def smooth(u):
    u = clamp(u)
    return u * u * u * (u * (6 * u - 15) + 10)


def back(u, s=1.7):
    u = clamp(u) - 1
    return 1 + (s + 1) * u ** 3 + s * u ** 2


def C(t, P):            # 0 at every multiple of P, with zero slope
    return 0.5 * (1 - math.cos(TAU * t / P))


def bump(t, a, b):      # smooth 0 -> 1 -> 0 pulse on [a, b]
    return 0.5 * (1 - math.cos(TAU * (t - a) / (b - a))) if a <= t <= b else 0.0


PROPS = ["p1", "p2", "p3", "h1", "h2", "h3", "s1", "s2", "s3", "s4", "w1", "w2", "w3"]


def NEUTRAL():
    P = dict(dy=0, bx=0, sx=1, sy=1, roll=0, pitch=0, yaw=0, leaf=0,
             hl=0, hr=0, hlx=0, hrx=0,
             lx=0, lz=0, es=1, esq=1, et=0, xe=0,
             bzL=0, bzR=0, btL=0, btR=0,
             mo=0.55 if POM else 0, mw=1.12 if POM else 1, sm=0 if POM else 1, ck=1,
             happy=0, closed=0,   # Pom rests with an open smile
             glasses=0, box=0, bulb=0, drop=0, dropz=0, bubble=0, zzz=0, zf=0,
             speech=0, d1=0, d2=0, d3=0, mask=0, maskz=0,
             hin=0, hfw=0, hdzL=0, hdzR=0, boxw=1, lap=0, cloud=0, pad=0, pen=0, penz=0,
             mround=0, fr=0, mxo=0, mrot=0, f0=0, f1=0, f2=0, f3=0, f4=0, hfL=0, hfR=0, fz0=0, fz1=0, fz2=0, fz3=0, fz4=0)
    for k in PROPS:
        P[k] = None
    return P


def blink(P, t, at, d=0.12):
    P["esq"] *= 1 - 0.92 * bump(t, at, at + d)


BOXK = 0.8 if ROUND else 1.0          # Bloop and Pom are shorter, so their drawer is smaller
POMBOX = -0.16 if CHAR.startswith("pom") else 0.0   # Pom's long fur needs the drawer a little further out
BOX = (0.0, -0.72 + POMBOX, 0.4 * BOXK)    # top of the drawer that sits in front of Sprout


def paper_flight(t, t0, side=1, dur=0.42):
    # a sheet flicked out of the drawer, arcing up over Sprout's shoulder and fading away
    f = (t - t0) / dur
    if f <= 0 or f >= 1:
        return None
    sc = smooth(f / 0.12) * (1 - smooth((f - 0.75) / 0.25))
    return (BOX[0] + side * (0.25 + 0.75 * f), BOX[1] - 0.1 * f, BOX[2] + 1.25 * f - 0.85 * f * f, side * (0.3 + TAU * 1.1 * f), sc)


def heart(t, t0, t1, x0, drift):
    if not (t0 < t < t1):
        return None
    f = (t - t0) / (t1 - t0)
    sc = back(f / 0.3) * (1 - smooth((f - 0.65) / 0.35))
    return (x0 + drift * f, -0.45, 1.2 + 0.5 * f, 0.3 * math.sin(TAU * f), sc)


SPARK_AT = [(-0.62, 1.55), (0.62, 1.45), (-0.45, 0.6), (0.55, 0.75)]


def spark(t, t0, t1, k):
    if not (t0 < t < t1):
        return None
    f = (t - t0) / (t1 - t0)
    x, z = SPARK_AT[k]
    return (x, -0.5, z, TAU * 0.5 * f, back(f / 0.4, 2.0) * (1 - smooth((f - 0.6) / 0.4)))


def wave(t, k):
    ph = (t * 2 + k / 3) % 1           # one wave every 1/6 s, periodic every 0.5 s
    return (0, -0.05, 1.0, 0, (1.15 - 0.35 * ph) * math.sin(math.pi * ph))


# ---- loops: every one returns to its base pose at each multiple of 0.5 s --------------
def calm_idle(t):
    # just breathing, with one blink. Breath crosses its rest pose at every 0.75 s exit.
    P = NEUTRAL()
    w = math.sin(TAU * t / 1.5)
    P.update(sy=1 + 0.018 * w, sx=1 - 0.01 * w, leaf=0.03 * w)
    blink(P, t, 1.95)
    return P


def friendly_talk(t):
    # warm chatter: a soft open grin the whole time, gentle syllables, a phrase tilted to one side with
    # an open-hand gesture and lifted brows, a ^ ^ eye-smile beat, the other side, then a little nod.
    # Every beat sits between two 0.75 s exits, so the pose is at rest on each exit.
    P = NEUTRAL()
    syl = talk_mouth(t)
    wA, wB, wC, wD = bump(t, 0.04, 0.71), bump(t, 0.79, 1.46), bump(t, 1.54, 2.21), bump(t, 2.29, 2.96)
    hb = smooth((wB - 0.35) / 0.3)                     # quick swap to ^ ^ eyes and back
    P.update(mo=0.42 + 0.55 * syl * (1 - 0.4 * wB) + 0.12 * wB, mw=1.15 + 0.1 * syl + 0.12 * wB, sm=0,
             sy=1 + 0.008 * syl + 0.012 * wB, roll=0.07 * wA - 0.07 * wC, yaw=0.05 * wA - 0.05 * wC,
             pitch=0.035 * wD, es=max(HIDE, 1.06 * (1 - hb)), happy=hb, esq=1 - 0.2 * wD,
             bzL=0.016 + 0.02 * (wA + wC) + 0.01 * wB, bzR=0.016 + 0.02 * (wA + wC) + 0.01 * wB,
             btL=-4 - 4 * (wA + wC), btR=-4 - 4 * (wA + wC),
             hl=0.7 * wA + 0.35 * wB, hlx=-0.25 * wA, hr=-0.7 * wC - 0.35 * wB, hrx=-0.25 * wC,
             leaf=0.06 * (wA - wC) + 0.1 * wB)
    blink(P, t, 0.45)
    return P


def sleep_base(t):
    # fully asleep: squished into a cozy loaf, head tipped over, hands tucked in, slow deep breaths,
    # and partway through a little content smile in its sleep. Breath crosses rest every 0.75 s,
    # so it can wake quickly.
    P = NEUTRAL()
    w = math.sin(TAU * t / 1.5)
    content = bump(t, 1.55, 2.2)
    P.update(sx=1.085 - 0.012 * w, sy=0.885 + 0.022 * w, roll=0.13, pitch=0.12, closed=1, es=HIDE,
             mo=(0.12 + 0.04 * w) * (1 - content), mw=0.45, sm=0.85 * content, zzz=1, zf=0.05 * w,
             leaf=-0.5 + 0.04 * w, hl=-0.3, hr=0.3, bzL=-0.01, bzR=-0.01, btL=4, btR=4)
    return P


def sleep_in(u):
    # a quick yawn and straight into sleep
    P = mix(NEUTRAL(), sleep_base(0), smooth((u - 0.25) / 0.75))
    y = bump(u, 0.0, 0.6)
    P["mo"] += 0.75 * y; P["mw"] += (0.8 - P["mw"]) * y; P["sm"] *= 1 - smooth(u / 0.15)
    P["sy"] += 0.04 * y; P["sx"] -= 0.02 * y
    P["hl"] += 1.2 * y; P["hr"] -= 1.2 * y
    P["esq"] *= 1 - 0.6 * y
    shut = smooth((u - 0.35) / 0.3)
    P["closed"] = shut
    P["es"] = max(HIDE, P["es"] * (1 - shut))
    P["zzz"] = smooth((u - 0.55) / 0.45)
    return P


def sleep_out(u):
    # eyes pop open, a little stretch, back to normal
    P = mix(sleep_base(0), NEUTRAL(), smooth(u / 0.8))
    P["closed"] = 1 - smooth((u - 0.05) / 0.2)
    P["es"] = max(HIDE, smooth((u - 0.1) / 0.2) * (1 + 0.15 * bump(u, 0.1, 0.8)))
    st = bump(u, 0.1, 0.9)
    P["sy"] += 0.05 * st; P["sx"] -= 0.025 * st
    P["hl"] += 1.3 * st; P["hr"] -= 1.3 * st
    P["zzz"] = 1 - smooth(u / 0.3)
    return P


def talk_mouth(t):
    AMP = [0.42, 0.28, 0.48, 0.22, 0.38, 0.46, 0.3, 0.2]
    k = int(t // 0.375) % 8
    return AMP[k] * math.sin(math.pi * (t % 0.375) / 0.375) ** 2


def L_idle(t):
    return calm_idle(t)


def keys(t, K):
    """Value at t from (time, value) keys, easing in and out of each key (cartoon poses)."""
    if t <= K[0][0]:
        return K[0][1]
    for (t0, v0), (t1, v1) in zip(K, K[1:]):
        if t <= t1:
            return v0 + (v1 - v0) * smooth((t - t0) / (t1 - t0))
    return K[-1][1]


def L_happy_pom(t):
    # Bursting with happiness (Pom). Beat 1: a crouch, a big stretchy launch with a full twirl, eyes
    # popping wide and sparkly at the top, a squashy landing. Beat 2: a little wiggle dance, two bouncy
    # hops swaying side to side with the arms waving. Rests on a happy squash at each 1 s exit.
    P = NEUTRAL()
    P.update(happy=1, es=HIDE, sm=0, ck=1.3, mw=1.4)
    if t < 1.0:
        u = t
        P["sy"] = keys(u, [(0, 0.95), (0.14, 0.8), (0.24, 1.2), (0.48, 1.04), (0.74, 1.08), (0.84, 0.82), (1.0, 0.95)])
        P["sx"] = keys(u, [(0, 1.04), (0.14, 1.14), (0.24, 0.9), (0.48, 0.98), (0.74, 0.96), (0.84, 1.14), (1.0, 1.04)])
        f = clamp((u - 0.22) / 0.58)
        P["dy"] = 0.55 * 4 * f * (1 - f)
        P["yaw"] = (TAU * smooth((u - 0.22) / 0.26)) % TAU            # a quick full twirl on the way up
        P["hl"] = keys(u, [(0, 0.8), (0.16, 0.15), (0.3, 2.5), (0.7, 2.3), (0.86, 1.0), (1.0, 0.8)])
        P["hr"] = -P["hl"]
        P["mo"] = keys(u, [(0, 1.0), (0.16, 0.55), (0.3, 1.2), (0.72, 1.12), (1.0, 1.0)])
        joy = bump(u, 0.46, 0.78)                                     # facing you again: eyes pop wide open
        hb = smooth((joy - 0.3) / 0.3)
        P["happy"] = 1 - hb
        P["es"] = max(HIDE, 1.38 * hb)
        P["ck"] += 0.18 * joy
    else:
        u = t - 1.0
        w = (u % 0.5) / 0.5
        P["sy"] = keys(w, [(0, 0.95), (0.15, 0.86), (0.3, 1.1), (0.6, 1.02), (0.85, 0.86), (1.0, 0.95)])
        P["sx"] = keys(w, [(0, 1.04), (0.15, 1.1), (0.3, 0.93), (0.6, 0.99), (0.85, 1.1), (1.0, 1.04)])
        f = clamp((w - 0.25) / 0.6)
        P["dy"] = 0.17 * 4 * f * (1 - f)
        P["roll"] = 0.2 * math.sin(TAU * u)
        P["yaw"] = 0.12 * math.sin(TAU * u)
        P["hl"] = 0.8 + 0.9 * math.sin(TAU * u * 2)
        P["hr"] = -0.8 + 0.9 * math.sin(TAU * u * 2)
        P["mo"] = 1.0 + 0.1 * math.sin(TAU * u * 2)
    return P


def L_listening(t):
    P = NEUTRAL()
    P.update(roll=-0.17, pitch=0.07 + 0.06 * C(t, 0.5), sx=0.985, sy=1.03, bx=-0.02, yaw=-0.14,
             leaf=0.45 + 0.12 * math.sin(TAU * t / 0.5), es=1.18, bzL=0.045, bzR=0.016, btL=-8,
             hl=1.3 + 0.12 * math.sin(TAU * t / 0.5), hlx=-0.35, mo=0.2, mw=0.6, sm=0)
    for k in range(3):
        P[f"w{k + 1}"] = wave(t, k)
    blink(P, t, 1.2)
    return P


def L_thinking(t):
    # glasses on, leaning over the drawer in front of it, both hands in the drawer digging in turn;
    # a sheet flips out over one shoulder, then the other. At rest on every 0.5 s exit.
    P = NEUTRAL()
    dig = math.sin(TAU * t / 0.5)
    P.update(glasses=1, box=1.1, boxw=1.45, pitch=0.16, dy=-0.02 + 0.01 * C(t, 0.25), sy=0.98,
             hin=0.26, hfw=0.42, hdzL=-0.1 - 0.05 * dig, hdzR=-0.1 + 0.05 * dig,
             hl=-0.35 + 0.15 * dig, hr=0.35 + 0.15 * dig, hlx=-0.5, hrx=-0.5,
             roll=0.03 * dig, es=1.04, esq=0.88, btL=9, btR=9, bzL=-0.006, bzR=-0.006,
             mo=0.12, mw=0.5, sm=0, leaf=-0.1 + 0.12 * math.sin(TAU * t / 0.5))
    k = int(t // 0.5)
    P["p1" if k % 2 == 0 else "p2"] = paper_flight(t % 0.5, 0.04, side=1 if k % 2 == 0 else -1)
    blink(P, t, 1.3)
    return P


def L_talking(t):
    P = friendly_talk(t)
    P["speech"] = 1
    for d in range(3):
        P[f"d{d + 1}"] = 0.022 * bump(t % 0.75, 0.05 + 0.18 * d, 0.35 + 0.18 * d)
    return P


def L_happy(t):
    P = NEUTRAL()
    u = (t % 0.5) / 0.5
    air = math.sin(math.pi * u)
    q = math.exp(-(min(u, 1 - u) / 0.1) ** 2)
    P.update(dy=0.2 * air, sx=1 + 0.08 * q, sy=1 - 0.1 * q + 0.035 * air, happy=1, es=HIDE, mo=0.85, mw=1.3, sm=0,
             hl=2.0 + 0.25 * math.sin(TAU * t / 0.5), hr=-2.0 - 0.25 * math.sin(TAU * t / 0.5), leaf=0.35 * math.sin(TAU * t / 0.5),
             bzL=0.026, bzR=0.026, btL=-6, btR=-6)
    return P


def L_oops(t):
    # sheepish, not scared: head tilted, a hand scratching its head, worried-but-smiling brows,
    # a sweat drop sitting on its temple
    P = NEUTRAL()
    scratch = math.sin(TAU * t / 0.375)
    P.update(roll=0.1 + 0.015 * math.sin(TAU * t / 1.5), sx=1.01, sy=0.99,
             hr=-2.35 + 0.08 * scratch, hrx=-0.5, hl=0.25,
             es=1.04, et=10, btL=-14, btR=-14, bzL=0.022, bzR=0.022, mo=0.2, mw=1.05, sm=0,
             leaf=-0.3 + 0.04 * math.sin(TAU * t / 1.5),
             drop=1, dropz=-0.015 * math.sin(math.pi * t / 0.75) ** 2)
    return P


def L_sleeping(t):
    return sleep_base(t)


LOOPS = {"idle": (L_idle, 3.0, [0, 0.75, 1.5, 2.25]), "listening": (L_listening, 2.0, [0, 0.5, 1.0, 1.5]),
         "thinking": (L_thinking, 3.0, [0, 0.5, 1.0, 1.5, 2.0, 2.5]), "talking": (L_talking, 3.0, [0, 0.75, 1.5, 2.25]),
         "happy": (L_happy, 1.0, [0, 0.5]), "oops": (L_oops, 3.0, [0, 0.75, 1.5, 2.25]),
         "sleeping": (L_sleeping, 3.0, [0, 0.75, 1.5, 2.25])}


# ---- transitions ----------------------------------------------------------------
def mix(A, B, k):
    P = {}
    for key, a in A.items():
        b = B[key]
        if key in PROPS:
            if a is None and b is None:
                P[key] = None
            elif a is None:
                P[key] = b[:4] + (b[4] * k,)
            elif b is None:
                P[key] = a[:4] + (a[4] * (1 - k),)
            else:
                P[key] = tuple(x + (y - x) * k for x, y in zip(a, b))
        else:
            P[key] = a + (b - a) * k
    return P


def into(state, u, ease=smooth):
    return mix(NEUTRAL(), LOOPS[state][0](0), ease(u))


def outof(state, u, ease=smooth):
    return mix(LOOPS[state][0](0), NEUTRAL(), ease(u))


def T_listening_in(u):
    P = into("listening", u)
    s = bump(u, 0.1, 0.8)
    P["es"] += 0.15 * s; P["bzL"] += 0.02 * s; P["bzR"] += 0.02 * s; P["leaf"] += 0.3 * bump(u, 0.2, 1.0)
    return P


def T_listening_out(u):
    return outof("listening", u)


def T_thinking_in(u):
    # the drawer pops up in front, a hand pops the glasses on, then both hands go in
    P = mix(NEUTRAL(), LOOPS["thinking"][0](0), smooth((u - 0.4) / 0.6))
    P["box"] = 1.1 * back(u / 0.4)
    P["glasses"] = back((u - 0.22) / 0.25)
    reach = bump(u, 0.0, 0.55)
    P["hr"] += -1.9 * reach; P["hrx"] += -0.2 * reach
    P["esq"] *= 1 - 0.85 * bump(u, 0.28, 0.42)
    up = bump(u, 0.0, 0.4)
    P["bzL"] += 0.025 * up; P["bzR"] += 0.025 * up
    return P


def T_thinking_out(u):
    # found it: both hands lift the sheet up out of the drawer to one side, eyes go wide, the bulb
    # pops on, a little hop, then the sheet, drawer and glasses tidy away
    P = mix(LOOPS["thinking"][0](0), NEUTRAL(), smooth((u - 0.5) / 0.5))
    f = smooth(u / 0.32)
    gone = 1 - smooth((u - 0.68) / 0.25)
    P["p3"] = (BOX[0] + 0.5 * f, BOX[1] - 0.06 * f, BOX[2] + 0.3 * f + 0.08 * math.sin(math.pi * f), -0.18 * f, 1.15 * gone * smooth(u / 0.06))
    lift = bump(u, 0.0, 0.7)
    P["hdzL"] += 0.12 * lift; P["hdzR"] += 0.14 * lift; P["hin"] -= 0.12 * lift
    P["yaw"] += 0.2 * bump(u, 0.15, 0.7)
    P["pitch"] -= 0.12 * bump(u, 0.1, 0.6)
    P["bulb"] = back((u - 0.2) / 0.18) * gone
    wow = bump(u, 0.15, 0.6)
    P["es"] += 0.25 * wow; P["esq"] += (1 - P["esq"]) * wow; P["bzL"] += 0.045 * wow; P["bzR"] += 0.045 * wow
    P["btL"] -= 10 * wow; P["btR"] -= 10 * wow
    P["mo"] += 0.75 * wow; P["mw"] += (0.95 - P["mw"]) * wow; P["sm"] *= 1 - wow
    P["dy"] += 0.08 * bump(u, 0.3, 0.6)
    P["box"] = 1.1 * (1 - smooth((u - 0.6) / 0.3))
    P["glasses"] = 1 - smooth((u - 0.62) / 0.25)
    return P


def T_talking_in(u):
    P = into("talking", u)
    P["speech"] = back(u, 2.0)
    P["bzL"] += 0.012 * bump(u, 0, 1); P["bzR"] += 0.012 * bump(u, 0, 1)
    return P


def T_talking_out(u):
    P = outof("talking", u)
    P["speech"] = 1 - smooth(u / 0.8)
    return P


def T_happy_in(u):
    P = into("happy", u)
    P["sy"] -= 0.06 * bump(u, 0.3, 1.0)
    if POM:   # a gasp of delight: a stretch up with wide eyes, then a clean swap to joyful ^ ^ eyes
        g = bump(u, 0.0, 0.7)
        P["sy"] += 0.14 * g; P["sx"] -= 0.08 * g; P["dy"] += 0.06 * g
        P["ck"] += 0.15 * g
        hb = smooth((u - 0.42) / 0.16)
        P["happy"] = hb
        P["es"] = max(HIDE, (1 + 0.3 * bump(u, 0.0, 0.5)) * (1 - hb))
    return P


def T_happy_out(u):
    P = outof("happy", u)
    P["sy"] += 0.05 * bump(u, 0.15, 0.7); P["sx"] -= 0.03 * bump(u, 0.15, 0.7)
    if POM:   # a clean swap back from ^ ^ to open eyes instead of a cross-fade
        hb = 1 - smooth((u - 0.3) / 0.16)
        P["happy"] = hb
        P["es"] = max(HIDE, 1 - hb)
    return P


def T_oops_in(u):
    P = into("oops", u)
    j = bump(u, 0.0, 0.55)                     # a small flinch, eyes pop a little, then sheepish
    P["dy"] += 0.05 * j; P["sy"] += 0.03 * j
    P["es"] += 0.15 * bump(u, 0.0, 0.6)
    P["drop"] = back((u - 0.35) / 0.5)
    return P


def T_oops_out(u):
    P = outof("oops", u)
    P["drop"] = 1 - smooth(u / 0.6)
    return P


def T_sleeping_in(u):
    return sleep_in(u)


def T_sleeping_out(u):
    return sleep_out(u)


def T_wake(u):
    P = NEUTRAL()
    curl = 1 - back((u - 0.12) / 0.25, 2.2)
    P["sx"] = P["sy"] = 1 - 0.7 * curl
    P["roll"] = 0.14 * math.sin(TAU * u * 6) * (1 - smooth((u - 0.08) / 0.06)) * (u < 0.14)
    P["closed"] = 1 - smooth((u - 0.2) / 0.1); P["es"] = max(HIDE, smooth((u - 0.22) / 0.1))
    P["leaf"] = -0.8 * curl + 0.35 * bump(u, 0.25, 0.6)
    wave_ = bump(u, 0.35, 0.95)
    P["hl"] = (2.1 + 0.5 * math.sin(TAU * u * 6)) * wave_
    P["mo"] = 0.7 * wave_; P["mw"] = 1 + 0.2 * wave_; P["sm"] = 1 - wave_
    P["bzL"] = P["bzR"] = 0.028 * wave_
    for k in range(4):
        a = 0.25 + 0.06 * k
        P[f"s{k + 1}"] = spark(u, a, a + 0.4, k)
    return P


# Bloop is quick and bouncy: his loops play faster than they were authored (happy a little less, so it
# stays a hop), and their exits move with them; each factor keeps exits on whole frames at 30 fps.
# Sprout plays them as authored.
if POM:   # Pom's own bursting happy, timed in real seconds
    LOOPS["happy"] = (L_happy_pom, 2.0, [0, 1.0])
SPEED = {"idle": 1.5, "listening": 1.5, "thinking": 1.5, "talking": 1.5, "happy": 1.0 if POM else 1.25, "oops": 1.5,
         "sleeping": 1.5}
TSPEED = 1.3     # in/out clips
if not ROUND:
    SPEED = {k: 1.0 for k in SPEED}
    TSPEED = 1.0


def faster(fn, k):
    return lambda t: fn(t * k)


LOOPS = {st: (faster(fn, SPEED[st]), T / SPEED[st], [round(e / SPEED[st], 4) for e in ex]) for st, (fn, T, ex) in LOOPS.items()}

CLIPS = {st: ("loop", fn, T) for st, (fn, T, ex) in LOOPS.items()}
for st, tin, tout in (("listening", 0.3, 0.25), ("talking", 0.25, 0.2), ("happy", 0.3, 0.3), ("oops", 0.35, 0.35),
                      ("thinking", 0.7, 0.9), ("sleeping", 0.6, 0.45)):
    CLIPS[st + "_in"] = ("one", globals()[f"T_{st}_in"], tin / TSPEED)
    CLIPS[st + "_out"] = ("one", globals()[f"T_{st}_out"], tout / TSPEED)
CLIPS["wake"] = ("one", T_wake, 1.4 / TSPEED)

# Pom feels everything bigger (Duolingo-style): in every state except calm idle, his own happy and the
# wake pop, squash, stretch, tilt and eye size go further from rest. Rest itself is untouched, so every
# clip still meets the next at the same pose.
EXAG = {"sx": 1.6, "sy": 1.6, "dy": 1.4, "roll": 1.5, "pitch": 1.35, "yaw": 1.3, "es": 1.4}


def exaggerated(fn):
    def g(t):
        P, N = fn(t), NEUTRAL()
        for k, f in EXAG.items():
            P[k] = N[k] + (P[k] - N[k]) * f
        return P
    return g


# ---- Pom pulls things out of the drawer while thinking -------------------------------------------------
# His hands sit on top of the drawer over the folders (low, so they never cover his eyes). Each beat one hand
# dips in and pulls up and out to its side as a sheet flies out of the drawer that way; hands alternate.
# Offsets put the hands over the drawer once his forward lean is applied.
TOP_HANDS = dict(hin=0.36, hfw=0.62, hdzL=0.035, hdzR=0.035, hl=0.0, hr=0.0, hlx=0.0, hrx=0.0, pitch=0.05)


def pom_dig(name, kind, fn, T):
    if name.split("_")[0] != "thinking":
        return fn

    def loop(t):
        P = fn(t)
        P.update(TOP_HANDS)
        beat = T / 6                                  # the thinking loop's own exits, so every exit is at rest
        k = int(t // beat) % 6
        w = (t % beat) / beat
        side, sg = ("L", -1) if k % 2 == 0 else ("R", 1)
        dip = bump(w, 0.0, 0.3)
        pull = bump(w, 0.2, 0.9)
        P["hdz" + side] += -0.03 * dip + 0.07 * pull   # a short tug up...
        P["hf" + side] = 0.04 * pull
        P["h" + side.lower()] = (0.5 if side == "L" else -0.5) * pull   # ...swinging out to his side, away from his face
        P["p1"] = paper_flight(w * beat, 0.3 * beat, side=sg, dur=0.62 * beat)       # the sheet he pulls out
        P["p2"] = None
        return P

    def one(u):
        P = fn(u)
        inn = name.endswith("_in")
        h = smooth((u - 0.35) / 0.65) if inn else 1 - smooth((u - 0.3) / 0.6)
        Nn = NEUTRAL()
        for key, v in TOP_HANDS.items():
            P[key] = Nn[key] + (v - Nn[key]) * h
        if inn:      # one hand pops the glasses on first
            r_ = bump(u, 0.0, 0.5); P["hr"] -= 1.9 * r_
        else:        # the found file comes up; hands part to the sides so the "aha!" face stays clear
            lift = bump(u, 0.0, 0.6); P["hin"] -= 0.2 * lift
        return P

    return loop if kind == "loop" else one


TALK_AMP = [1.0, 0.6, 0.9, 0.45, 0.8, 1.0, 0.55, 0.7]
TALK_REST = dict(mo=0.14, mw=1.05, sm=0)


def pom_talk(name, kind, fn, T):
    """Pom chats with big, clear open-close mouth movements instead of a half-open mumble."""
    if name.split("_")[0] != "talking":
        return fn

    def loop(t):
        P = fn(t)
        k = int(t // 0.25) % 8                     # four syllables a second, closing between each
        env = math.sin(math.pi * (t % 0.25) / 0.25) ** 2 * TALK_AMP[k]
        P.update(TALK_REST)
        P["mo"] = TALK_REST["mo"] + 1.05 * env
        P["mw"] = TALK_REST["mw"] + 0.3 * env
        return P

    def one(u):
        P = fn(u)
        Nn = NEUTRAL()
        e = smooth(u) if name.endswith("_in") else 1 - smooth(u)
        for key, v in TALK_REST.items():
            P[key] = Nn[key] + (v - Nn[key]) * e
        return P

    return loop if kind == "loop" else one


THINKTRY = os.environ.get("THINKTRY")   # try a thinking idea for stills: drawer, laptop, cloud or notepad


def TH_laptop(t):
    # peeking over a little laptop, glasses on, the screen lighting his face, tiny hands tapping fast
    P = NEUTRAL()
    tap = math.sin(TAU * t * 6)
    P.update(glasses=1, lap=1, pitch=0.12, es=1.05, esq=0.88, mo=0.2, mw=0.6, sm=0, ck=1.1,
             hin=0.32, hfw=0.3, hdzL=-0.12 + 0.035 * tap, hdzR=-0.12 - 0.035 * tap, hl=-0.4, hr=0.4, hlx=-0.3, hrx=-0.3)
    return P


def TH_cloud(t):
    # looking up and off to the side, a hand on his chin, a thought cloud with "..." floating above
    P = NEUTRAL()
    P.update(cloud=1, yaw=0.22, pitch=-0.12, roll=0.1, hr=-1.35, hrx=-0.9, es=0.98, esq=0.82, mo=0.16, mw=0.5, sm=0)
    return P


def TH_notepad(t):
    # glasses on, a notepad in one hand and a pencil scribbling in the other, tongue out in concentration
    P = NEUTRAL()
    P.update(glasses=1, pad=1, pen=1, penz=0.02 * math.sin(TAU * t * 5), pitch=0.15, roll=-0.06, es=1.0, esq=0.85,
             mo=0.35, mw=0.55, sm=0, hin=0.22, hfw=0.38, hdzL=-0.1, hdzR=-0.06, hl=-0.2, hr=0.3, hlx=-0.4, hrx=-0.5)
    return P


if THINKTRY in ("laptop", "cloud", "notepad"):
    CLIPS["thinking"] = ("loop", {"laptop": TH_laptop, "cloud": TH_cloud, "notepad": TH_notepad}[THINKTRY], 2.0)
if THINKTRY:
    STILLS += "_think_" + THINKTRY

if POM:   # Pom's happy has a gasp first, so it gets a little longer in and out
    CLIPS["happy_in"] = ("one", T_happy_in, 0.5)
    CLIPS["happy_out"] = ("one", T_happy_out, 0.36)
    for name, (kind, fn, T) in list(CLIPS.items()):
        fn = pom_talk(name, kind, pom_dig(name, kind, fn, T), T)
        if name.split("_")[0] not in ("idle", "happy", "wake"):
            fn = exaggerated(fn)
        CLIPS[name] = (kind, fn, T)


# ---- applying a pose to the rig ---------------------------------------------------
REST = {}
REST_PEN = Vector()
RIG = ["Body", "Leaf", "HandL", "HandR", "Eyes", "EyePivotL", "EyePivotR", "BrowL", "BrowR", "EyesX",
       "Mouth", "Smile", "EyesHappy", "EyesClosed", "Glasses", "FileBox", "Paper1", "Paper2", "Paper3", "Bulb", "Drop",
       "Heart1", "Heart2", "Heart3", "Bubble", "Zzz", "Wave1", "Wave2", "Wave3", "Speech", "Dot1", "Dot2", "Dot3",
       "Spark1", "Spark2", "Spark3", "Spark4", "Mask", "CheekL", "CheekR", "MouthO", "Frown"]


def apply(P):
    O = bpy.data.objects
    global REST_PEN
    if not REST:
        REST.update({n: (O[n].location.copy(), O[n].rotation_euler.copy(), O[n].scale.copy()) for n in RIG})
        REST_PEN = O["Pencil"].location.copy() if "Pencil" in O else Vector()
    L = lambda n: REST[n][0]
    R = lambda n: REST[n][1]
    S = lambda v: max(HIDE, v)
    B = O["Body"]
    B.location = L("Body") + Vector((P["bx"], 0, P["dy"]))
    B.scale = (P["sx"], P["sx"], P["sy"])
    B.rotation_euler = (P["pitch"], P["roll"], P["yaw"])
    O["Leaf"].rotation_euler = (0, P["leaf"], 0)
    O["HandL"].rotation_euler = (P["hlx"], P["hl"], 0)
    O["HandR"].rotation_euler = (P["hrx"], P["hr"], 0)
    # reaching: both hands slide in toward the middle and forward (mirrored), each can dip on its own
    O["HandL"].location = L("HandL") + Vector((P["hin"], -P["hfw"] - P["hfL"], P["hdzL"]))
    O["HandR"].location = L("HandR") + Vector((-P["hin"], -P["hfw"] - P["hfR"], P["hdzR"]))
    O["Eyes"].location = L("Eyes") + Vector((P["lx"], 0, P["lz"]))
    for side, sg in (("L", 1), ("R", -1)):
        ep = O["EyePivot" + side]
        ep.scale = (S(P["es"]), S(P["es"]), S(P["es"] * P["esq"]))
        r = R("EyePivot" + side)
        ep.rotation_euler = (r.x, r.y + math.radians(sg * P["et"]), r.z)
        br = O["Brow" + side]
        br.location = L("Brow" + side) + Vector((0, 0, P["bz" + side]))
        r = R("Brow" + side)
        br.rotation_euler = (r.x, r.y + math.radians(sg * P["bt" + side]), r.z)
    O["EyesX"].scale = (S(P["xe"]),) * 3
    for side in ("L", "R"):
        O["Cheek" + side].scale = (S(P["ck"]),) * 3
    if "FolderPiv0" in O:   # Pom's drawer: folders tip forward on their hinges as he flips through them
        for i, dy in enumerate((-0.1, -0.045, 0.01, 0.065, 0.12)):
            O[f"FolderPiv{i}"].rotation_euler = (P[f"f{i}"], 0, 0)
            O[f"FolderPiv{i}"].location = (0, dy, 0.05 + P[f"fz{i}"])     # lifted up to peek
    if "Laptop" in O:   # thinking options (props exist in newer builds)
        O["Laptop"].scale = (S(BOXK * P["lap"]),) * 3
        O["ScreenGlow"].data.energy = 30.0 * clamp(P["lap"])
        O["ThinkCloud"].scale = (S(P["cloud"]),) * 3
        O["Notepad"].scale = (S(P["pad"]),) * 3
        O["Pencil"].scale = (S(P["pen"]),) * 3
        O["Pencil"].location = REST_PEN + Vector((0, 0, P["penz"]))
    O["Mouth"].scale = (S(P["mw"] * (0.55 + 0.45 * clamp(P["mo"] * 3))), 1, S(P["mo"]))
    O["Smile"].scale = (S(P["sm"]),) * 3
    O["MouthO"].scale = (S(P["mround"]),) * 3
    O["Frown"].scale = (S(P["fr"]),) * 3
    for n in ("Mouth", "MouthO", "Smile", "Frown"):      # slide the mouth sideways and tilt it (a crooked "hmm")
        O[n].location = L(n) + Vector((P["mxo"], 0, 0))
        r = R(n)
        O[n].rotation_euler = (r.x, r.y + P["mrot"], r.z)
    O["EyesHappy"].scale = (S(P["happy"]),) * 3
    O["EyesClosed"].scale = (S(P["closed"]),) * 3
    g = P["glasses"]
    O["Glasses"].scale = (S(g),) * 3
    O["Glasses"].location = L("Glasses") + Vector((0, 0, (1 - clamp(g)) * 0.25))
    O["FileBox"].scale = (S(BOXK * P["box"] * P["boxw"]), S(BOXK * P["box"]), S(BOXK * P["box"]))
    O["FileBox"].location = L("FileBox") + Vector((0, POMBOX, 0))
    O["Bulb"].scale = (S(P["bulb"]),) * 3
    O["Bulb"].location = L("Bulb") + Vector((0, 0, -0.6 if POM else -0.32 if ROUND else 0.0))   # Bloop and Pom are shorter
    O["Drop"].scale = (S(P["drop"]),) * 3
    O["Drop"].location = L("Drop") + Vector((0, 0, P["dropz"]))
    O["Bubble"].scale = (S(P["bubble"]),) * 3
    O["Zzz"].scale = (S(P["zzz"]),) * 3
    O["Zzz"].location = L("Zzz") + Vector((0, 0, P["zf"]))
    O["Speech"].scale = (S(P["speech"]),) * 3
    for k in (1, 2, 3):
        O[f"Dot{k}"].location = L(f"Dot{k}") + Vector((0, 0, P[f"d{k}"]))
    k, up = P["mask"], P["maskz"]
    O["Mask"].scale = (S(k * (1 - 0.18 * up)), S(k * (1 - 0.18 * up)), S(k))
    O["Mask"].location = L("Mask") + Vector((0, 0, 0.3 * up))
    for key, obj in [(f"p{k}", f"Paper{k}") for k in (1, 2, 3)] + [(f"h{k}", f"Heart{k}") for k in (1, 2, 3)] + \
                    [(f"s{k}", f"Spark{k}") for k in (1, 2, 3, 4)]:
        o, v = O[obj], P[key]
        if v is None:
            o.scale = (HIDE,) * 3
        else:
            o.location = (v[0], v[1], v[2]); o.rotation_euler = (0.15 if key[0] == "p" else 0, v[3], 0.2 if key[0] == "p" else 0)
            o.scale = (S(v[4]),) * 3
    for k in (1, 2, 3):
        o, v = O[f"Wave{k}"], P[f"w{k}"]
        o.scale = (HIDE,) * 3 if v is None else (S(v[4]),) * 3


CURRENT = {"clip": "idle"}


def on_frame(scene, *_):
    kind, fn, T = CLIPS[CURRENT["clip"]]
    f = scene.frame_current - 1
    if kind == "loop":
        P = fn(f / FPS)
    else:
        n = round(T * FPS)
        P = fn((f + 1) / n)          # starts just after the previous clip's last pose, ends exactly on the next
    apply(P)


# face patch shapes in the body's own space: (centre x, centre z, radius x, radius z) per ellipse
PATCHES = {
    "disc": [(0.0, 0.72, 0.4, 0.27)],                                                 # one round face
    "cloud": [(-0.2, 0.79, 0.17, 0.16), (0.2, 0.79, 0.17, 0.16), (0.0, 0.66, 0.36, 0.15)],   # eye lobes + cheeks
    "muzzle": [(0.0, 0.655, 0.34, 0.125)],                                            # mouth and cheeks only
    "velvet": [(0.0, 0.72, 0.4, 0.27)],                                               # round, with short fur
}


def body_tint(nt, color_out, color_in, offset, kind):
    """Colour across the body (not along each hair): a lighter top and/or a brighter face, in the body's
    own space so it moves with him. offset turns the part's local coordinates into the body's."""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    add = nt.nodes.new("ShaderNodeVectorMath"); add.operation = 'ADD'; add.inputs[1].default_value = offset
    nt.links.new(tc.outputs["Object"], add.inputs[0])
    cur = color_out
    if kind in ("grad", "both", "gradrev"):
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        mr = nt.nodes.new("ShaderNodeMapRange")
        lo, hi = (1.4, 0.25) if kind == "gradrev" else (0.25, 1.4)       # gradrev: lighter at the bottom
        if kind == "gradrev":   # still-only tuning: where the rose starts (GRADTOP), how strong (GRADK), which rose
            lo = float(os.environ.get("GRADTOP", lo))
        mr.inputs["From Min"].default_value = lo; mr.inputs["From Max"].default_value = hi
        mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'
        mul.inputs[1].default_value = float(os.environ.get("GRADK", "0.65")) if kind == "gradrev" else 0.65
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        mix.inputs[7].default_value = srgb(os.environ.get("GRADCOL", "#E2588F") if kind == "gradrev" else "#E2588F")
        nt.links.new(add.outputs[0], sep.inputs[0]); nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], mul.inputs[0]); nt.links.new(mul.outputs[0], mix.inputs[0])
        nt.links.new(cur, mix.inputs[6]); cur = mix.outputs[2]
    if kind == "glow":   # lighter in the middle of his front, deepening evenly toward every edge
        dist = nt.nodes.new("ShaderNodeVectorMath"); dist.operation = 'DISTANCE'
        dist.inputs[1].default_value = (0.0, -0.75, 0.72)
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 0.2; mr.inputs["From Max"].default_value = 0.95
        mr.inputs["To Min"].default_value = 0.7; mr.inputs["To Max"].default_value = 0.0
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        mix.inputs[7].default_value = srgb("#E2588F")
        nt.links.new(add.outputs[0], dist.inputs[0]); nt.links.new(dist.outputs["Value"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], mix.inputs[0])
        nt.links.new(cur, mix.inputs[6]); cur = mix.outputs[2]
    if kind in PATCHES:   # a lighter face patch with a defined edge: a union of ellipses on the front
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(add.outputs[0], sep.inputs[0])
        field = None
        for cx, cz, rx, rz in PATCHES[kind]:
            parts = []
            for comp, c0, r0 in (("X", cx, rx), ("Z", cz, rz)):
                sub = nt.nodes.new("ShaderNodeMath"); sub.operation = 'SUBTRACT'; sub.inputs[1].default_value = c0
                div = nt.nodes.new("ShaderNodeMath"); div.operation = 'DIVIDE'; div.inputs[1].default_value = r0
                sq = nt.nodes.new("ShaderNodeMath"); sq.operation = 'POWER'; sq.inputs[1].default_value = 2.0
                nt.links.new(sep.outputs[comp], sub.inputs[0]); nt.links.new(sub.outputs[0], div.inputs[0])
                nt.links.new(div.outputs[0], sq.inputs[0]); parts.append(sq)
            e = nt.nodes.new("ShaderNodeMath"); e.operation = 'ADD'
            nt.links.new(parts[0].outputs[0], e.inputs[0]); nt.links.new(parts[1].outputs[0], e.inputs[1])
            inside = nt.nodes.new("ShaderNodeMapRange")      # 1 inside, 0 outside, with a short soft edge
            inside.inputs["From Min"].default_value = 0.82; inside.inputs["From Max"].default_value = 1.0
            inside.inputs["To Min"].default_value = 1.0; inside.inputs["To Max"].default_value = 0.0
            nt.links.new(e.outputs[0], inside.inputs["Value"])
            if field is None:
                field = inside.outputs["Result"]
            else:
                mx = nt.nodes.new("ShaderNodeMath"); mx.operation = 'MAXIMUM'
                nt.links.new(field, mx.inputs[0]); nt.links.new(inside.outputs["Result"], mx.inputs[1])
                field = mx.outputs[0]
        front = nt.nodes.new("ShaderNodeMapRange")           # only on his front, not through to the back
        front.inputs["From Min"].default_value = -0.15; front.inputs["From Max"].default_value = -0.3
        nt.links.new(sep.outputs["Y"], front.inputs["Value"])
        both = nt.nodes.new("ShaderNodeMath"); both.operation = 'MULTIPLY'
        nt.links.new(field, both.inputs[0]); nt.links.new(front.outputs["Result"], both.inputs[1])
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        mix.inputs[7].default_value = srgb("#F2849F" if kind != "velvet" else "#F590B0")
        nt.links.new(both.outputs[0], mix.inputs[0])
        nt.links.new(cur, mix.inputs[6]); cur = mix.outputs[2]
    if kind in ("face", "both"):
        dist = nt.nodes.new("ShaderNodeVectorMath"); dist.operation = 'DISTANCE'
        dist.inputs[1].default_value = (0.0, -0.62, 0.73)          # middle of the face
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 0.12; mr.inputs["From Max"].default_value = 0.55
        mr.inputs["To Min"].default_value = 0.8; mr.inputs["To Max"].default_value = 0.0
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        mix.inputs[7].default_value = srgb("#F07AA6")
        nt.links.new(add.outputs[0], dist.inputs[0]); nt.links.new(dist.outputs["Value"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], mix.inputs[0])
        nt.links.new(cur, mix.inputs[6]); cur = mix.outputs[2]
    nt.links.new(cur, color_in)


def try_fur(kind):
    """Still-only experiments: frosted tips, a sunlit top, a pink rim light (fur), or colour across the
    body: grad (lighter top), face (brighter face) and both."""
    if kind in ("grad", "face", "both", "gradrev", "glow") or kind in PATCHES:
        O = bpy.data.objects
        fur = bpy.data.materials["FurBody"]
        belly = fur.copy(); belly.name = "FurBodyBelly"
        for m, off in ((fur, (0, 0, 0)), (belly, tuple(O["Belly"].location))):
            nt = m.node_tree
            ramp = next(n for n in nt.nodes if n.type == 'VALTORGB')
            hair = next(n for n in nt.nodes if n.type == 'BSDF_HAIR_PRINCIPLED')
            body_tint(nt, ramp.outputs["Color"], hair.inputs["Color"], off, kind)
        for item in bpy.data.node_groups["Fur_Belly"].interface.items_tree:
            if getattr(item, "in_out", "") == 'INPUT' and item.name == "Material":
                item.default_value = belly
        sk = bpy.data.materials["Plush"].node_tree          # the skin showing around the face
        bsdf = sk.nodes["Principled BSDF"]
        rgb = sk.nodes.new("ShaderNodeRGB"); rgb.outputs[0].default_value = tuple(bsdf.inputs["Base Color"].default_value)
        body_tint(sk, rgb.outputs[0], bsdf.inputs["Base Color"], (0, 0, 0), kind)
        return
    m = bpy.data.materials["FurBody"]
    nt = m.node_tree
    ramp = next(n for n in nt.nodes if n.type == 'VALTORGB')
    hair = next(n for n in nt.nodes if n.type == 'BSDF_HAIR_PRINCIPLED')
    cr = ramp.color_ramp
    cr.elements[0].color = srgb("#5A0A2E")
    cr.elements[1].position = 1.0
    cr.elements[1].color = srgb("#F590BA")
    mid = cr.elements.new(0.5)
    mid.color = srgb("#9C1C56")
    if kind == "sun":
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = 0.35
        mr.inputs["From Max"].default_value = 1.25
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'; mix.blend_type = 'MIX'
        mix.inputs[7].default_value = srgb("#FF8DBF")
        mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = 0.55
        nt.links.new(geo.outputs["Position"], sep.inputs[0])
        nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], mul.inputs[0])
        nt.links.new(mul.outputs[0], mix.inputs[0])
        nt.links.new(ramp.outputs["Color"], mix.inputs[6])
        nt.links.new(mix.outputs[2], hair.inputs["Color"])
    if kind == "rim":
        L = bpy.data.objects.new("RimPink", bpy.data.lights.new("RimPink", 'AREA'))
        L.data.energy = 650; L.data.size = 2.5; L.data.color = (1.0, 0.55, 0.75)
        bpy.context.scene.collection.objects.link(L)
        L.location = (0.6, 3.2, 1.9)
        L.rotation_euler = (Vector((0, 0, 0.7)) - Vector(L.location)).to_track_quat('-Z', 'Y').to_euler()


def frames_of(name):
    return round(CLIPS[name][2] * FPS)


def main():
    if BROW and BROW != "none":
        h = BROW.lstrip("#")
        c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        bpy.data.materials["Brow"].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = \
            tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)
    if BROW == "none":
        for n in ("BrowL", "BrowR"):
            for o in [bpy.data.objects[n]] + list(bpy.data.objects[n].children_recursive):
                o.hide_render = True
    grow_fur()
    setup_render()
    if FURTRY and FURTRY != "flat":
        try_fur(FURTRY)
    elif LOOK:
        try_fur(LOOK)
    sc = bpy.context.scene
    bpy.app.handlers.frame_change_pre.clear()
    bpy.app.handlers.frame_change_pre.append(on_frame)
    if STILL:
        shots = [("idle", 1), ("talking", 22), ("happy", 5), ("oops", 10), ("sleeping", 20), ("thinking", 8)]  # noqa
        if POM:
            shots = [("happy", 1), ("happy", 9), ("happy", 18), ("listening", 8), ("oops", 10), ("sleeping", 20)]
        if FURTRY:
            shots = [("idle", 1), ("happy", 18)]
        if THINKTRY:
            shots = [("thinking", 8)]
        if os.environ.get("MOUTHTRY"):
            shots = [("thinking_in", 10), ("thinking", 3), ("thinking", 8), ("thinking", 13), ("thinking", 18), ("thinking_out", 8)]
        if BROW:
            shots = [("idle", 1), ("oops", 10)]
        os.makedirs(STILLS, exist_ok=True)
        for name, fr in shots:
            CURRENT["clip"] = name
            sc.frame_start, sc.frame_end = 1, frames_of(name)
            sc.frame_set(fr)
            sc.render.filepath = os.path.join(STILLS, f"{name}_{fr:03d}.png")
            bpy.ops.render.render(write_still=True)
        print("STILL_DONE")
        return
    names = ONLY or list(CLIPS)
    for name in names:
        CURRENT["clip"] = name
        sc.frame_start, sc.frame_end = 1, frames_of(name)
        out = os.path.join(RENDERS, name)
        os.makedirs(out, exist_ok=True)
        sc.render.filepath = os.path.join(out, "")
        bpy.ops.render.render(animation=True)
        print("CLIP_DONE", name, frames_of(name))
    manifest = {"fps": FPS, "version": int(time.time()), "states": {}}   # version busts browser caches
    for st, (fn, T, ex) in LOOPS.items():
        e = {"loop": st, "exits": ex, "duration": T}
        if st != "idle":
            e["in"], e["out"] = st + "_in", st + "_out"
        manifest["states"][st] = e
    manifest["wake"] = "wake"
    with open(os.path.join(RENDERS, "clips.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)


main()
