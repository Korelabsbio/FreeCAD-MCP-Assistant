"""Ruote dentate a evolvente con la ruota di Part Design (0.11.0).

Usa PartDesign InvoluteGear (Mod/PartDesign/InvoluteGearFeature.py, incluso in FreeCAD):
nessun addon esterno. Comportamenti verificati su FreeCAD 1.1.3:
- il profilo e' un unico contorno chiuso, valido anche con spostamento di profilo;
  per la dentatura interna e' il contorno della cavita' dentata;
- AdditiveHelix con il profilo della ruota e asse Z da' una ruota elicoidale valida
  (volume = area del profilo x altezza); l'elica destra (LeftHanded=False) ruota il
  profilo in senso antiorario salendo; due eliche opposte da meta' altezza danno una
  ruota a spina di pesce valida, in un solido unico;
- ProfileShiftCoefficient negativo assottiglia i denti esterni; per la dentatura interna
  un coefficiente positivo allarga la cavita' (denti piu' sottili).

Ogni ruota sta in un Body proprio, centrata sull'origine del Body, con l'asse lungo Z:
posizione e fase si impostano con il Placement del Body (gear_pair).
"""
import math

import FreeCAD as App

import claudecad_ops as o

GEAR_PROXY = "_InvoluteGear"
PHASE_SAMPLES = 60
BISECT = 14
AREA_EPS = 1e-6


# ---------------------------------------------------------------- lettura delle ruote

def _is_gear_profile(x):
    return type(getattr(x, "Proxy", None)).__name__ == GEAR_PROXY


def _profiles(body):
    return sorted([x for x in body.Group if _is_gear_profile(x)],
                  key=lambda p: p.Placement.Base.z)


def gear_info(body):
    """Dati della ruota contenuta nel Body, o None."""
    profs = _profiles(body)
    if not profs:
        return None
    p = profs[0]
    z, m = int(p.NumberOfTeeth), float(p.Modules.Value)
    alpha = float(p.PressureAngle.Value)
    internal = not bool(p.ExternalGear)
    helix = [f for f in body.Group if "Helix" in f.TypeId and f.Profile and
             (f.Profile[0] if isinstance(f.Profile, tuple) else f.Profile) in profs]
    r = m * z / 2.0
    beta, hand = 0.0, None
    if helix:
        h0 = sorted(helix, key=lambda f: _prof_of(f).Placement.Base.z)[0]
        beta = math.degrees(math.atan2(2 * math.pi * r, h0.Pitch.Value))
        hand = "left" if h0.LeftHanded else "right"
    info = {"body": body.Name, "label": body.Label, "teeth": z, "module": m,
            "pressure_angle_deg": alpha, "internal": internal,
            "profile_shift": float(p.ProfileShiftCoefficient),
            "pitch_diameter_mm": o._r(m * z),
            "base_diameter_mm": o._r(m * z * math.cos(math.radians(alpha))),
            "helix_angle_deg": o._r(beta), "herringbone": len(helix) >= 2 and len(profs) >= 2,
            "hand": hand, "profile": p.Name}
    rr = [v.Point.Length for v in p.Shape.Vertexes]
    if internal:
        info["tip_diameter_mm"] = o._r(2 * min(rr))
        info["root_diameter_mm"] = o._r(2 * max(rr))
    else:
        info["tip_diameter_mm"] = o._r(2 * max(rr))
        info["root_diameter_mm"] = o._r(2 * min(rr))
    if not body.Shape.isNull() and body.Shape.Solids:
        bb = body.Shape.BoundBox
        info["thickness_mm"] = o._r(bb.ZLength)
        if internal:
            info["outer_diameter_mm"] = o._r(max(bb.XLength, bb.YLength))
    return info


def _prof_of(f):
    return f.Profile[0] if isinstance(f.Profile, tuple) else f.Profile


def _gear_body(name):
    """(oggetto che porta la ruota, dati). L'oggetto e' il Body o, in un assieme, il
    suo Link: posizione e solido sono quelli dell'oggetto."""
    h = o._obj(name)
    b = h
    if h.TypeId == "App::Link" and h.LinkedObject is not None:
        b = h.LinkedObject
    elif h.TypeId != "PartDesign::Body":
        b = h = o._body_of(h)
    info = gear_info(b)
    if info is None:
        raise ValueError(f"{name} non contiene una ruota dentata creata con add_gear")
    info["holder"] = h.Name
    return h, info


# ---------------------------------------------------------------- creazione

def _undercut_limit(alpha_deg, shift):
    return 2.0 * (1.0 - shift) / math.sin(math.radians(alpha_deg)) ** 2


def add_gear(teeth, module, thickness_mm, pressure_angle_deg=20.0, internal=False, rim_mm=5.0,
             bore_mm=None, hex_mm=None, profile_shift=0.0, helix_angle_deg=0.0,
             herringbone=False, left_handed=False, label=None, body=None):
    """Ruota dentata a evolvente (ISO, senza correzione salvo profile_shift) in un Body
    vuoto, centrata sull'origine del Body e con l'asse lungo Z, dalla faccia z=0 a
    z=thickness_mm.
    - internal=True: corona a dentatura interna con anello esterno spesso rim_mm oltre
      il cerchio di piede.
    - bore_mm: foro centrale tondo; hex_mm: foro esagonale (misura sui piatti).
    - profile_shift: coefficiente di spostamento di profilo x (FreeCAD
      ProfileShiftCoefficient). Esterne: negativo = denti piu' sottili (gioco);
      interne: positivo = denti piu' sottili.
    - helix_angle_deg > 0: denti elicoidali (left_handed per il verso); herringbone=True:
      spina di pesce, la prima meta' con il verso indicato e la seconda opposta."""
    import InvoluteGearFeature as IG
    z, m = int(teeth), float(module)
    if z < 6 or z > 400:
        raise ValueError("teeth: da 6 a 400")
    if m <= 0 or float(thickness_mm) <= 0:
        raise ValueError("module e thickness_mm devono essere positivi")
    alpha = float(pressure_angle_deg)
    if not 10 <= alpha <= 35:
        raise ValueError("pressure_angle_deg tra 10 e 35")
    beta = float(helix_angle_deg)
    if not 0 <= beta <= 45:
        raise ValueError("helix_angle_deg tra 0 e 45")
    if herringbone and beta == 0:
        raise ValueError("herringbone richiede helix_angle_deg > 0 (tipico 20-35)")
    if bore_mm and hex_mm:
        raise ValueError("indica bore_mm oppure hex_mm, non entrambi")
    if internal and (bore_mm or hex_mm):
        raise ValueError("la corona interna non ha foro centrale")
    h = float(thickness_mm)
    r = m * z / 2.0
    shift = float(profile_shift)
    warnings = []
    if not internal and z < _undercut_limit(alpha, shift):
        warnings.append(f"{z} denti con angolo di pressione {alpha} gradi e spostamento {shift}: "
                        f"sotto il limite di sottotaglio ({_undercut_limit(alpha, shift):.1f} denti), "
                        "il piede del dente risulta indebolito")
    hole = float(bore_mm or 0) or (float(hex_mm or 0) / math.cos(math.radians(30)))
    if not internal and hole:
        root = m * (z - 2.5 + 2 * shift)
        if hole >= root - 2 * m:
            raise ValueError(f"foro centrale troppo grande: diametro {o._r(hole)} mm, piede dei denti "
                             f"{o._r(root)} mm (servono almeno {o._r(2 * m)} mm di materiale per lato)")

    def op(doc):
        b = o._default_body(body)
        if not b.Shape.isNull() and b.Shape.Solids:
            raise ValueError(f"{b.Label} ha gia' un solido: ogni ruota va in un Body vuoto (create_body), "
                             "perche' la ruota e' centrata sull'origine del Body")
        xy = o._plane_ref(b, "XY_Plane")[0]
        zax = [x for x in b.Origin.OriginFeatures if x.Role == "Z_Axis"][0]

        def profile(name, zoff=0.0, rot=0.0):
            g = b.newObject("Part::Part2DObjectPython", name)
            IG._InvoluteGear(g)
            if App.GuiUp:
                try:
                    IG._ViewProviderInvoluteGear(g.ViewObject)
                except Exception:
                    pass
            g.NumberOfTeeth = z
            g.Modules = m
            g.PressureAngle = alpha
            g.ExternalGear = not internal
            g.ProfileShiftCoefficient = shift
            g.HighPrecision = True
            g.AttachmentSupport = [(xy, "")]
            g.MapMode = "FlatFace"
            g.AttachmentOffset = App.Placement(App.Vector(0, 0, zoff), App.Rotation(App.Vector(0, 0, 1), rot))
            g.Visibility = False
            return g

        def helix(prof, height, left, subtract, name):
            f = b.newObject("PartDesign::SubtractiveHelix" if subtract else "PartDesign::AdditiveHelix", name)
            f.Profile = prof
            f.ReferenceAxis = (zax, [""])
            f.Mode = "pitch-height-angle"
            f.Pitch = 2 * math.pi * r / math.tan(math.radians(beta))
            f.Height = height
            f.LeftHanded = bool(left)
            return f

        feats = []
        if internal:
            doc.recompute()
            p0 = profile("Profilo_corona")
            doc.recompute()
            r_root = max(v.Point.Length for v in p0.Shape.Vertexes)
            sk = b.newObject("Sketcher::SketchObject", "Sketch_anello")
            sk.AttachmentSupport = [(xy, "")]
            sk.MapMode = "FlatFace"
            import Part
            sk.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), r_root + float(rim_mm)))
            sk.Visibility = False
            pad = b.newObject("PartDesign::Pad", "Anello")
            pad.Profile = sk
            pad.Length = h
            feats.append(pad)
            subtract = True
        else:
            p0 = profile("Profilo_ruota")
            subtract = False
        if beta == 0:
            if internal:
                f = b.newObject("PartDesign::Pocket", "Dentatura")
                f.Profile = p0
                f.Type = "ThroughAll"
                o._set_if(f, "Midplane", True)
            else:
                f = b.newObject("PartDesign::Pad", "Dentatura")
                f.Profile = p0
                f.Length = h
            feats.append(f)
        elif not herringbone:
            feats.append(helix(p0, h, left_handed, subtract, "Dentatura"))
        else:
            half = h / 2.0
            twist = math.degrees(half * math.tan(math.radians(beta)) / r) * (-1 if left_handed else 1)
            feats.append(helix(p0, half, left_handed, subtract, "Dentatura_inferiore"))
            p1 = profile(p0.Name.replace("Profilo", "Profilo_meta"), half, twist)
            feats.append(helix(p1, half, not left_handed, subtract, "Dentatura_superiore"))
        if hole:
            import Part
            sk = b.newObject("Sketcher::SketchObject", "Sketch_foro")
            sk.AttachmentSupport = [(xy, "")]
            sk.MapMode = "FlatFace"
            if bore_mm:
                sk.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), float(bore_mm) / 2.0))
            else:
                rc = float(hex_mm) / 2.0 / math.cos(math.radians(30))
                pts = [App.Vector(rc * math.cos(math.radians(60 * i)), rc * math.sin(math.radians(60 * i)), 0)
                       for i in range(6)]
                for i in range(6):
                    sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 6]))
            sk.Visibility = False
            f = b.newObject("PartDesign::Pocket", "Foro")
            f.Profile = sk
            f.Type = "ThroughAll"
            o._set_if(f, "Midplane", True)
            feats.append(f)
        if label:
            b.Label = label
        doc.recompute()
        bad = [f.Label for f in feats if not f.isValid()]
        if bad:
            raise ValueError(f"ruota non valida ({', '.join(bad)}): controlla modulo, denti e spostamento di profilo")
        info = gear_info(b)
        res = {"ok": True, "body": b.Name, "gear": info,
               "features": [f.Name for f in feats],
               "volume_mm3": round(b.Shape.Volume, 3)}
        if warnings:
            res["warning"] = "; ".join(warnings)
        return res
    kind = "corona" if internal else "ruota"
    return o._transaction(f"{kind} z={z} m={m}", op)


# ---------------------------------------------------------------- ingranamento

def _local_section(body, info):
    """Faccia 2D della ruota nel sistema del suo Body (piano della faccia inferiore)."""
    return _section(body, info, App.Placement())


def _section(body, info, pl=None):
    """Faccia 2D della ruota sul piano z della faccia inferiore, in coordinate globali."""
    import Part
    p = o._obj(info["profile"])
    face = Part.Face(p.Shape.Wires[0])
    if info["internal"]:
        src = body.LinkedObject if body.TypeId == "App::Link" else body
        bb = src.Shape.BoundBox
        r_out = max(bb.XLength, bb.YLength) / 2.0
        disk = Part.Face(Part.Wire(Part.makeCircle(r_out, App.Vector(0, 0, p.Placement.Base.z))))
        face = disk.cut(face)
    return face.transformed((pl or body.Placement).toMatrix())


def _center(body):
    return body.Placement.Base


def _check_axes(b1, b2):
    for b in (b1, b2):
        ax = b.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        if abs(ax.z) < 1 - 1e-9 or ax.z < 0:
            raise ValueError(f"{b.Label}: l'asse della ruota deve restare lungo +Z (rotazioni solo attorno a Z)")
    if abs(b1.Placement.Base.z - b2.Placement.Base.z) > 1e-6:
        raise ValueError("le due ruote devono avere la faccia inferiore alla stessa quota")


def _check_compatible(i1, i2):
    if i1["internal"] and i2["internal"]:
        raise ValueError("due corone interne non possono ingranare")
    if abs(i1["module"] - i2["module"]) > 1e-9:
        raise ValueError(f"moduli diversi ({i1['module']} e {i2['module']}): due ruote ingranano solo con lo stesso modulo")
    if abs(i1["pressure_angle_deg"] - i2["pressure_angle_deg"]) > 1e-9:
        raise ValueError("angoli di pressione diversi")
    if abs(i1["helix_angle_deg"] - i2["helix_angle_deg"]) > 0.01 or i1["herringbone"] != i2["herringbone"]:
        raise ValueError("denti diversi: le due ruote devono avere lo stesso angolo d'elica "
                         "(e la spina di pesce su entrambe o su nessuna)")
    if i1["hand"]:
        internal = i1["internal"] or i2["internal"]
        same = i1["hand"] == i2["hand"]
        if internal and not same:
            raise ValueError("ruota e corona interna con elica: serve lo stesso verso d'elica (left_handed uguale)")
        if not internal and same:
            raise ValueError("due ruote esterne con elica: servono versi opposti (una con left_handed=true)")
    if i1["internal"] or i2["internal"]:
        zi = i1["teeth"] if i1["internal"] else i2["teeth"]
        ze = i2["teeth"] if i1["internal"] else i1["teeth"]
        if zi - ze < 8:
            raise ValueError(f"corona da {zi} denti e ruota da {ze}: la differenza deve essere almeno 8-10 "
                             "denti, altrimenti le punte interferiscono")


def _center_distance(i1, i2):
    m = i1["module"]
    if i1["internal"] or i2["internal"]:
        return m * abs(i1["teeth"] - i2["teeth"]) / 2.0
    return m * (i1["teeth"] + i2["teeth"]) / 2.0


def _overlap(f1, f2_local, c2, theta):
    pl = App.Placement(c2, App.Rotation(App.Vector(0, 0, 1), theta))
    f2 = f2_local.transformed(pl.toMatrix())
    try:
        return f1.common(f2).Area
    except Exception:
        return float("inf")


def _clip(face, center, radius):
    """Parte della faccia entro un disco: il contatto avviene solo li', e con le
    corone (decine di denti) il calcolo diventa molto piu' rapido."""
    import Part
    disk = Part.Face(Part.Wire(Part.makeCircle(radius, center)))
    return face.common(disk)


def _phase_window(b1, i1, b2, i2, c2, theta0=0.0):
    """Intervallo di rotazioni di b2 (gradi, attorno al suo centro) senza
    sovrapposizione con b1, nel periodo di un passo vicino a theta0."""
    period = 360.0 / i2["teeth"]
    m = i1["module"]
    f1 = _section(b1, i1)
    f2_local = _local_section(b2, i2)
    c1 = b1.Placement.Base
    z0 = f1.BoundBox.ZMin
    if i1["internal"]:  # corona fissa: conta solo la zona attorno alla ruota b2
        f1 = _clip(f1, App.Vector(c2.x, c2.y, z0), i2["tip_diameter_mm"] / 2 + 2 * m)
    if i2["internal"]:  # corona che ruota: zona attorno a b1 nel sistema della corona, con margine
        r_far = i2["root_diameter_mm"] / 2
        margin = r_far * math.radians(period) + 2 * m
        q = App.Placement(c2, App.Rotation(App.Vector(0, 0, 1), theta0)).inverse().multVec(
            App.Vector(c1.x, c1.y, z0))
        f2_local = _clip(f2_local, q, i1["tip_diameter_mm"] / 2 + margin)
    th = [theta0 - period / 2 + period * k / PHASE_SAMPLES for k in range(PHASE_SAMPLES + 1)]
    ov = [_overlap(f1, f2_local, c2, t) for t in th]
    free = [a <= AREA_EPS for a in ov]
    if all(free):
        return None, "nessun contatto: le ruote sono troppo distanti per ingranare"
    if not any(free):
        return None, (f"nessuna posizione senza compenetrazione (minimo {o._r(min(ov))} mm^2): "
                      "denti troppo spessi per l'interasse, aumenta il gioco (profile_shift)")
    # intervallo libero piu' lungo, anche a cavallo del bordo del periodo
    n = len(free) - 1
    best, cur = None, None
    for k in range(2 * n):
        if free[k % n]:
            cur = (cur[0], k) if cur else (k, k)
            if best is None or cur[1] - cur[0] > best[1] - best[0]:
                best = cur
        else:
            cur = None
    a, bnd = best
    step = period / PHASE_SAMPLES

    def t_of(k):
        return th[0] + k * step

    lo_in, lo_out = t_of(a), t_of(a - 1)
    hi_in, hi_out = t_of(bnd), t_of(bnd + 1)
    for _ in range(BISECT):
        mid = (lo_in + lo_out) / 2
        if _overlap(f1, f2_local, c2, mid) <= AREA_EPS:
            lo_in = mid
        else:
            lo_out = mid
        mid = (hi_in + hi_out) / 2
        if _overlap(f1, f2_local, c2, mid) <= AREA_EPS:
            hi_in = mid
        else:
            hi_out = mid
    return (lo_in, hi_in), None


def _norm(a, period):
    return (a + period / 2) % period - period / 2


def gear_pair(gear1, gear2, angle_deg=0.0, place=True):
    """Ingranamento di due ruote (Body creati con add_gear).
    place=True: sposta gear2 all'interasse corretto, nella direzione angle_deg dal centro
    di gear1 al centro di gear2 (per una corona che contiene gear1: dalla ruota al centro
    della corona), e ne sceglie la rotazione al centro del gioco; place=False: verifica le
    posizioni attuali. Riporta interasse, rapporto, gioco misurato (backlash) e
    distanza minima tra i fianchi, interferenze del solido."""
    b1, i1 = _gear_body(gear1)
    b2, i2 = _gear_body(gear2)
    if b1.Name == b2.Name:
        raise ValueError("servono due ruote diverse")
    _check_compatible(i1, i2)
    a = _center_distance(i1, i2)
    c1 = _center(b1)
    _check_axes(b1, b2) if not place else None
    if place and b2.TypeId == "App::Link":
        raise ValueError(f"{b2.Label} e' un pezzo di un assieme: la sua posizione la decidono i vincoli. "
                         "Usa place=false per la verifica e poi drive_joint per ruotarla (rotate_hint)")
    if place:
        if abs(b1.Placement.Rotation.multVec(App.Vector(0, 0, 1)).z - 1) > 1e-9:
            raise ValueError(f"{b1.Label}: l'asse della ruota deve essere lungo +Z")
        d = App.Vector(math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg)), 0)
        c2 = App.Vector(c1.x, c1.y, c1.z) + d * a
        theta0 = 0.0
    else:
        c2 = _center(b2)
        dist = math.hypot(c2.x - c1.x, c2.y - c1.y)
        if abs(dist - a) > 1e-3:
            return {"ok": False, "meshed": False, "gear1": b1.Label, "gear2": b2.Label,
                    "center_distance_mm": o._r(dist), "required_center_distance_mm": o._r(a),
                    "problem": "interasse diverso da quello richiesto: usa gear_pair con place=true"}
        theta0 = b2.Placement.Rotation.toEuler()[0]
    win, problem = _phase_window(b1, i1, b2, i2, c2, theta0)
    if win is None:
        raise ValueError(f"{b1.Label} e {b2.Label}: {problem}")
    period = 360.0 / i2["teeth"]
    mid = (win[0] + win[1]) / 2.0
    width = win[1] - win[0]
    r2 = i2["module"] * i2["teeth"] / 2.0
    ratio = i2["teeth"] / i1["teeth"]
    internal = i1["internal"] or i2["internal"]

    def report(doc):
        pl = App.Placement(c2, App.Rotation(App.Vector(0, 0, 1), mid))
        if place:
            b2.Placement = pl
            doc.recompute()
        theta = b2.Placement.Rotation.toEuler()[0]
        inside = win[0] - 1e-6 <= theta + round((mid - theta) / period) * period <= win[1] + 1e-6
        f1, f2 = _section(b1, i1), _section(b2, i2)
        clearance = f1.distToShape(f2)[0]
        inter = o._interference(b1, b2)
        res = {"ok": inside and not inter["interfere"], "meshed": inside, "gear1": b1.Label,
               "gear2": b2.Label, "center_distance_mm": o._r(a),
               "ratio": o._r(ratio), "speed_ratio": o._r((1 if internal else -1) * i1["teeth"] / i2["teeth"]),
               "backlash_deg": o._r(width), "backlash_mm": o._r(math.radians(width) * r2),
               "flank_clearance_mm": o._r(clearance), "interference": inter,
               "gear2_placement": o._placement_info(b2.Placement)}
        if not inside or width > 0:
            rot = o._r(_norm(mid - theta, period))
            res["rotate_gear2_by_deg"] = rot
            if b2.TypeId == "App::Link" and not inside:
                import claudecad_assembly as ca
                hint = ca.rotation_hint(b2, rot)
                if hint:
                    res["rotate_hint"] = hint
        if not inside:
            res["problem"] = ("rotazione di gear2 fuori dall'intervallo senza compenetrazione: "
                              f"ruotala nell'intervallo {o._r(_norm(win[0], period))}..{o._r(_norm(win[1], period))} "
                              "gradi o usa place=true")
        if inter["interfere"] and inside:
            res["problem"] = ("compenetrazione del solido anche se la sezione inferiore e' libera: "
                              "controlla verso e angolo d'elica")
        return res
    if place:
        return o._transaction(f"ingrana {b2.Label} con {b1.Label}", report)
    return report(o._doc())
