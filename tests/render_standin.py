#!/usr/bin/python3
# Calibration stand-in for the render task (tests/test_render.py): an independent
# classic pipeline (near clip, screen-space edge functions, perspective-correct
# interpolation) with float32 rounding at stage boundaries, unlike the reference
# in bytebench/render.py. MODE selects a planted bug; "correct" has none.
import math, struct, sys
MODE = "correct"
NEAR = 0.1
_f = struct.Struct("f")


def f32(x):
    return _f.unpack(_f.pack(x))[0]


def v32(v):
    return (f32(v[0]), f32(v[1]), f32(v[2]))


def sub(a, b): return (a[0]-b[0], a[1]-b[1], a[2]-b[2])
def dot(a, b): return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
def cross(a, b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def unit(a):
    n = math.sqrt(dot(a, a))
    return v32((a[0]/n, a[1]/n, a[2]/n)) if n else (0.0, 0.0, 0.0)


def main():
    text = sys.stdin.buffer.read().decode()
    lights, fog, shine, verts, faces = [], None, None, [], []
    for raw in text.split("\n"):
        if MODE == "nocomment":
            line = raw.split() if not raw.lstrip().startswith("#") else []
        elif MODE == "spaces":
            line = [t for t in raw.split("#", 1)[0].split(" ") if t]
        else:
            line = raw.split("#", 1)[0].split()
        if not line:
            continue
        k, a = line[0], line[1:]
        if k == "size": W, H = int(a[0]), int(a[1])
        elif k == "camera": cam = [f32(float(x)) for x in a]
        elif k == "ambient": amb = f32(float(a[0]))
        elif k == "light": lights.append(([float(x) for x in a[:3]], f32(float(a[3]))))
        elif k == "fog": fog = (f32(float(a[0])), f32(float(a[1])))
        elif k == "shine": shine = (f32(float(a[0])), int(a[1]))
        elif k == "v": verts.append(tuple(float(x) for x in a))
        elif k in ("f", "s"): faces.append((k == "s", tuple(int(x) - 1 for x in a)))
    eye, tgt, fov = tuple(cam[:3]), tuple(cam[3:6]), cam[6]
    fw = unit(sub(tgt, eye)); rt = unit(cross(fw, (0, 1, 0))); up = v32(cross(rt, fw))
    if MODE == "hfov":
        focal = f32((W / 2) / math.tan(math.radians(fov) / 2))
    else:
        focal = f32((H / 2) / math.tan(math.radians(fov) / 2))
    rot = lambda v: v32((dot(v, rt), dot(v, up), dot(v, fw)))
    V = [rot(sub(p, eye)) for p in verts]
    if MODE == "flatall":
        faces = [(False, f) for _, f in faces]
    vn = [[0.0, 0.0, 0.0] for _ in V]
    for s, (a, b, c) in faces:
        if s:
            n = cross(sub(V[b], V[a]), sub(V[c], V[a]))
            if MODE == "unweighted":
                n = unit(n)
            for i in (a, b, c):
                vn[i][0] += n[0]; vn[i][1] += n[1]; vn[i][2] += n[2]
    vn = [unit(n) for n in vn]
    L = [(unit(rot(d)), k) for d, k in lights]
    if MODE == "nospec": shine = None
    if MODE == "nofog": fog = None

    def light(n, p):
        b = amb
        e = unit((-p[0], -p[1], -p[2])) if shine else None
        for d, k in L:
            l = dot(n, d)
            if l > 0 or MODE == "specnogate":
                if l > 0: b += k * l
                if shine:
                    h = unit((d[0]+e[0], d[1]+e[1], d[2]+e[2]))
                    s = dot(n, h)
                    if s > 0: b += k * shine[0] * s ** shine[1]
        return f32(b)

    zb = [math.inf] * (W * H)
    pix = bytearray(W * H)
    hw, hh = W / 2, H / 2
    for s, (ia, ib, ic) in faces:
        A, B, C = V[ia], V[ib], V[ic]
        gn = cross(sub(B, A), sub(C, A))
        behind = dot(gn, A) > 0 and MODE != "onesided"
        fn = unit(gn)
        if behind: fn = (-fn[0], -fn[1], -fn[2])
        nrm = []
        for i in (ia, ib, ic):
            n = vn[i] if s else fn
            if s and behind: n = (-n[0], -n[1], -n[2])
            nrm.append(n)
        # clip against the near plane, carrying barycentric weights of A, B, C
        poly = [(A, (1, 0, 0)), (B, (0, 1, 0)), (C, (0, 0, 1))]
        if MODE == "noclip":
            if min(A[2], B[2], C[2]) < NEAR: continue
            out = poly
        else:
            out = []
            for k in range(3):
                (p, wp), (q, wq) = poly[k], poly[(k + 1) % 3]
                if p[2] >= NEAR: out.append((p, wp))
                if (p[2] >= NEAR) != (q[2] >= NEAR):
                    t = (NEAR - p[2]) / (q[2] - p[2])
                    out.append(((p[0]+t*(q[0]-p[0]), p[1]+t*(q[1]-p[1]), NEAR),
                                tuple(wp[j]+t*(wq[j]-wp[j]) for j in range(3))))
        if len(out) < 3: continue
        scr = [(f32(hw + focal * p[0] / p[2]), f32(hh - focal * p[1] / p[2]), f32(1 / p[2]), w)
               for p, w in out]
        if MODE == "gouraud":
            vb = []
            for p, w in out:
                n = unit(tuple(w[0]*nrm[0][j]+w[1]*nrm[1][j]+w[2]*nrm[2][j] for j in range(3)))
                vb.append(light(n, p))
        for k in range(1, len(scr) - 1):
            tri = (scr[0], scr[k], scr[k + 1])
            (x0, y0, q0, w0), (x1, y1, q1, w1), (x2, y2, q2, w2) = tri
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if area == 0: continue
            minx = max(0, int(math.floor(min(x0, x1, x2))))
            maxx = min(W - 1, int(math.ceil(max(x0, x1, x2))))
            miny = max(0, int(math.floor(min(y0, y1, y2))))
            maxy = min(H - 1, int(math.ceil(max(y0, y1, y2))))
            for py in range(miny, maxy + 1):
                cy = py + 0.5
                for px in range(minx, maxx + 1):
                    cx = px + 0.5
                    e0 = (x2 - x1) * (cy - y1) - (y2 - y1) * (cx - x1)
                    e1 = (x0 - x2) * (cy - y2) - (y0 - y2) * (cx - x2)
                    e2 = (x1 - x0) * (cy - y0) - (y1 - y0) * (cx - x0)
                    if area > 0:
                        if e0 < 0 or e1 < 0 or e2 < 0: continue
                    elif e0 > 0 or e1 > 0 or e2 > 0: continue
                    l0, l1, l2 = e0 / area, e1 / area, e2 / area
                    q = l0 * q0 + l1 * q1 + l2 * q2
                    z = f32(1 / q)
                    i = py * W + px
                    if z >= zb[i]: continue
                    zb[i] = z
                    a0, a1, a2 = l0 * q0 * z, l1 * q1 * z, l2 * q2 * z
                    if MODE == "gouraud":
                        b = a0 * vb[0] + a1 * vb[k] + a2 * vb[k + 1]
                    else:
                        wt = [a0 * w0[j] + a1 * w1[j] + a2 * w2[j] for j in range(3)]
                        n = unit(tuple(wt[0]*nrm[0][j]+wt[1]*nrm[1][j]+wt[2]*nrm[2][j]
                                       for j in range(3)))
                        p = ((cx - hw) / focal * z, -(cy - hh) / focal * z, z)
                        b = light(n, p)
                    v = 255 * min(1.0, b)
                    if fog:
                        v *= min(1.0, max(0.0, (fog[1] - z) / (fog[1] - fog[0])))
                    pix[i] = max(1, int(v + 0.5))
    sys.stdout.buffer.write(f"P5\n{W} {H}\n255\n".encode() + bytes(pix))


main()
