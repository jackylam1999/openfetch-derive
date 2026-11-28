"""Rhino file for a deck trial box (card SD2): python3 decks3dm.py OUT.3dm DECKDIR lines.geojson SOURCE [com.geojson]

Layers: decks as open meshes (top surface only), their outlines at deck height, the official bridge lines flat at RL 0,
City of Melbourne surveyed bridge footprints (min to max AHD) when given. Region grid metres, AHD. Rhino 6 format.
"""
import json, sys, os
import numpy as np
import rhino3dm as r3
from shapely.geometry import shape
from scipy.spatial import cKDTree


def layer(m, name, rgb, parent=None):
    L = r3.Layer(); L.Name = name; L.Color = (*rgb, 255)
    if parent is not None: L.ParentLayerId = m.Layers.FindIndex(parent).Id
    return m.Layers.Add(L)


def attrs(li, name=None, **ut):
    a = r3.ObjectAttributes(); a.LayerIndex = li
    if name: a.Name = name
    for k, v in ut.items(): a.SetUserString(k, str(v))
    return a


def ring_curve(coords, zf):
    pts = [r3.Point3d(x, y, zf(x, y)) for x, y in coords]
    return r3.PolylineCurve(pts)


def main():
    out, ddir, lines_path, source = sys.argv[1:5]; com = sys.argv[5] if len(sys.argv) > 5 else None
    m = r3.File3dm(); m.Settings.ModelUnitSystem = r3.UnitSystem.Meters
    top = layer(m, 'Bridges and flyovers', (60, 60, 60))
    Ld = layer(m, f'Bridge decks, top surface ({source})', (200, 120, 40), top)
    Lo = layer(m, 'Bridge deck outlines', (140, 80, 20), top)
    Ll = layer(m, 'Bridge lines (official)', (90, 90, 200), top)
    deck = json.load(open(os.path.join(ddir, 'decks.geojson')))
    for f in deck['features']:
        p = f['properties']; d = np.load(os.path.join(ddir, p['mesh']))
        v, q = d['v'], d['q']
        me = r3.Mesh(); me.Vertices.UseDoublePrecisionVertices = True   # built near 0,0 then moved: millimetres at MGA coordinates
        O = (float(np.floor(v[:, 0].min() / 1000) * 1000), float(np.floor(v[:, 1].min() / 1000) * 1000))
        for x, y, z in v: me.Vertices.Add(float(x) - O[0], float(y) - O[1], float(z))
        for a, b, c, e in q: me.Faces.AddFace(int(a), int(b), int(c), int(e))
        me.Normals.ComputeNormals(); me.Compact(); me.Translate(r3.Vector3d(O[0], O[1], 0))
        lab = f"{p['name']}  RL {p['z_min']:.1f} to {p['z_max']:.1f}"
        ut = dict(deck=p["deck"], bridge=p["name"], z_min=p['z_min'], z_max=p['z_max'], z_median=p['z_median'], area_m2=p['area_m2'], source=source)
        m.Objects.AddMesh(me, attrs(Ld, lab, **ut))
        kd = cKDTree(v[:, :2]); zf = lambda x, y: float(v[kd.query([x, y])[1], 2])
        g = shape(f['geometry'])
        for poly in getattr(g, 'geoms', [g]):
            for ring in [poly.exterior, *poly.interiors]:
                m.Objects.AddCurve(ring_curve(ring.coords, zf), attrs(Lo, lab))
    for f in json.load(open(lines_path))['features']:
        if not f['geometry']: continue
        p = f['properties']; g = shape(f['geometry'])
        nm = p.get('structure_name') or p.get('ezi_road_name_label') or ' '.join(filter(None, [p.get('roadnamebase'), p.get('roadnametype')])) or 'unnamed'
        for ln in getattr(g, 'geoms', [g]):
            m.Objects.AddCurve(ring_curve([c[:2] for c in ln.coords], lambda x, y: 0.0), attrs(Ll, nm, relevance=p.get('relevance', '')))
    if com:
        Lc = layer(m, 'City of Melbourne bridges, surveyed (check)', (40, 160, 90), top)
        for f in json.load(open(com))['features']:
            p = f['properties']; g = shape(f['geometry'])
            lo, hi = float(p['footprint_min_elevation']), float(p['footprint_max_elevation'])
            for poly in getattr(g, 'geoms', [g]):
                c = r3.PolylineCurve([r3.Point3d(x, y, lo) for x, y in poly.exterior.coords])
                ex = r3.Extrusion.Create(c, hi - lo, True) if hi > lo else None
                if ex is not None and ex.GetBoundingBox().Max.Z < hi - 0.01: ex = r3.Extrusion.Create(c, lo - hi, True)   # curve faced down: extrude the other way
                m.Objects.AddExtrusion(ex, attrs(Lc, f"surveyed RL {lo:.1f} to {hi:.1f}")) if ex else m.Objects.AddCurve(c, attrs(Lc, f'surveyed RL {lo:.1f}'))
    m.Write(out, 6)
    print(out, os.path.getsize(out), 'bytes')


if __name__ == '__main__':
    main()
