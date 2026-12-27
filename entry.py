"""Threadline. A deterministic railway designer for anonymous population grids.

First find a short network on all the peaks. Allow extra junctions where
several routes can share a trunk. Bring local lines within walking distance
of more residents, then tighten the geometry without moving the peaks.

Both thresholds and workloads are estimated from the supplied arrays. The
search uses fixed step counts and seeded draws. No network data is bundled.
"""

import json
import math
import os
import sys


# Set thread limits before importing any numerical libraries.
for limit in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMBA_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
):
    os.environ[limit] = "1"

import numpy as np  # noqa: E402
from numba import njit  # noqa: E402
from scipy.spatial.distance import cdist  # noqa: E402


@njit
def measure(mat, weight, work, scratch):
    """Weighted mean stretch between peaks and total bridge length in the core.

    A depth-first search identifies the bridges and checks connectivity.
    All-pairs distances are cheap here because service lines come later.
    """
    n = len(mat)
    num, low, parent, cursor, stack = scratch
    stack[0] = 0
    top, time = 0, 1
    bridges = 0.0
    for i in range(n):
        cursor[i] = 0
        num[i] = 0
        parent[i] = -1
    num[0] = low[0] = 1
    while top >= 0:
        u = stack[top]
        v = cursor[u]
        while v < n and (mat[u, v] == 0.0 or v == parent[u]):
            v += 1
        if v == n:
            top -= 1
            p = parent[u]
            if p >= 0:
                if low[u] > num[p]:
                    bridges += mat[p, u]
                low[p] = min(low[p], low[u])
        else:
            cursor[u] = v + 1
            if num[v]:
                low[u] = min(low[u], num[v])
            else:
                top += 1
                time += 1
                stack[top] = v
                parent[v] = u
                num[v] = low[v] = time
    if time < n:
        return 1.0e6, 1.0e6
    for i in range(n):
        for j in range(n):
            work[i, j] = mat[i, j] if mat[i, j] else 1.0e6
        work[i, i] = 0.0
    for k in range(n):
        for i in range(n):
            via = work[i, k]
            if via == 1.0e6:
                continue
            for j in range(n):
                work[i, j] = min(work[i, j], via + work[k, j])
    detour = 0.0
    for i in range(len(weight)):
        for j in range(i):
            detour += weight[i, j] * work[i, j]
    return detour, bridges


@njit
def edge_cells(xy, pop):
    # Cache footprints for the first search. Leave a little room for sampling
    # along the link. The cap applies only to this fast proposal heuristic.
    n = len(xy)
    X = np.empty((n, n, 400), np.int32)
    count = np.zeros((n, n), np.int32)
    for u in range(n):
        for v in range(u):
            x, y = xy[u]
            dx, dy = xy[v, 0] - x, xy[v, 1] - y
            norm = dx * dx + dy * dy
            k = 0
            for i in range(len(pop)):
                a, b = pop[i, 0] - x, pop[i, 1] - y
                t = min(1.0, max(0.0, (dx * a + dy * b) / norm))
                q, r = a - t * dx, b - t * dy
                if q * q + r * r <= 0.999**2 and k < X.shape[2]:
                    X[u, v, k] = X[v, u, k] = i
                    k += 1
            count[v, u] = count[u, v] = k
    return X, count


@njit
def fitness(L, cover, det, cut, alpha, D, C):
    return (
        L
        - alpha * cover
        + max(0.0, det - D) * 535
        + det * 14
        + max(0.0, cut - C * L) * 2.15
        + cut * 0.04
    )


@njit
def initial_tour(ds, nb, origin):
    """Seed the core with a nearest-neighbour tour, improved by 2-opt."""
    n = len(ds)
    order = np.empty(n, np.int32)
    order[0] = origin
    available = np.ones(n, np.bool_)
    available[origin] = False
    for j in range(1, n):
        u = order[j - 1]
        for v in nb[u]:
            if available[v]:
                order[j] = v
                available[v] = False
                break
    for _ in range(12):
        changed = False
        for i in range(n):
            for j in range(i + 2, n):
                a, b, c, d = order[i], order[i + 1], order[j], order[(j + 1) % n]
                diff = ds[a, c] + ds[b, d] - ds[a, b] - ds[c, d]
                if diff < -1.0e-7:
                    order[i + 1 : j + 1] = order[i + 1 : j + 1][::-1].copy()
                    changed = True
        if not changed:
            break
    return order


@njit
def toggle(i, j, add, ds, mat, cover, pts, num, votes, degree):
    mat[i, j] = mat[j, i] = ds[i, j] if add > 0 else 0.0
    degree[i] += add
    degree[j] += add
    gain = 0.0
    for k in range(num[i, j]):
        h = pts[i, j, k]
        cover[h] += add
        if cover[h] == (add - 1) // 2 + 1:
            gain += votes[h] * add
    return gain


@njit
def anneal(ds, weight, pts, num, votes, nb, D, C, alpha, iters, seed):
    """Add, delete and rewire direct links with a cooling acceptance rule.

    A small reference count per cell lets us score a proposed union of
    catchments by changing only the affected lines.
    """
    n = len(ds)
    np.random.seed(seed)
    work = np.empty_like(ds)
    scratch = np.empty((5, n), np.int32)
    mat = np.zeros_like(ds)
    degree = np.zeros(n, np.int32)
    edges = np.empty((n * n, 2), np.int32)
    count = np.zeros(len(votes), np.int32)
    order = initial_tour(ds, nb, np.random.randint(n))
    L, pop = 0.0, 0.0
    for i in range(n):
        u, v = order[i], order[(i + 1) % n]
        edges[i, 0], edges[i, 1] = u, v
        L += ds[u, v]
        pop += toggle(u, v, 1, ds, mat, count, pts, num, votes, degree)
    k = n
    det, cut = measure(mat, weight, work, scratch)
    current = fitness(L, pop, det, cut, alpha, D, C)
    best, score = mat.copy(), current
    pairs = np.empty((4, 3), np.int32)
    for t in range(iters):
        f = t / iters
        temp = 0.04 + 2.95 * (1 - f) ** 2.75
        rd = np.random.random()
        m, p = np.random.randint(k), np.random.randint(k)
        a, b = edges[m]
        if np.random.randint(2):
            a, b = b, a
        c, d = edges[p]
        if np.random.randint(2):
            c, d = d, c
        if rd < 0.19:
            drop, put = 0, 1
            a = np.random.randint(n)
            c = nb[a, int(np.random.random() ** 1.6 * min(n - 1, 10))]
        elif rd < 0.4:
            drop, put = 1, 0
        elif rd < 0.8:
            drop, put = 1, 1
            c = nb[b if rd < 0.625 else a, int(np.random.random() ** 1.5 * min(n - 1, 8))]
        else:
            drop, put = 2, 2
            if min(ds[a, c] + ds[b, d], ds[a, d] + ds[b, c]) > 1.6 * (ds[a, b] + ds[c, d]) + 2:
                continue
            if a == d or b == c:
                continue
        if drop and (degree[b] < 2 and put != 2 or degree[a] < 2 and not put):
            continue
        if put and (a == c or mat[a, c]):
            continue
        if put == 2 and (b == d or mat[b, d]):
            continue
        if drop == 2 and p < m:
            m, p = p, m
        if drop:
            pairs[0, 0], pairs[0, 1], pairs[0, 2] = a, b, -1
        if drop == 2:
            pairs[1, 0], pairs[1, 1], pairs[1, 2] = c, d, -1
        if put:
            pairs[drop, 0], pairs[drop, 1], pairs[drop, 2] = a, c, 1
        if put == 2:
            pairs[3, 0], pairs[3, 1], pairs[3, 2] = b, d, 1
        nl, gain = L, pop
        for j in range(drop + put):
            u, v, add = pairs[j]
            nl += ds[u, v] * add
            gain += toggle(u, v, add, ds, mat, count, pts, num, votes, degree)
        avg, br = measure(mat, weight, work, scratch)
        val = fitness(nl, gain, avg, br, alpha, D, C)
        if val <= current or np.random.random() < math.exp((current - val) / temp):
            if drop == 2:
                edges[m, 0], edges[m, 1] = a, c
                edges[p, 0], edges[p, 1] = b, d
            elif drop == 0:
                edges[k, 0], edges[k, 1] = a, c
                k += 1
            elif put == 0:
                k -= 1
                edges[m] = edges[k]
            else:
                edges[m, 0], edges[m, 1] = a, c
            L, pop, current = nl, gain, val
            if val < score:
                score = val
                best[:, :] = mat
        else:
            for j in range(drop + put):
                u, v, add = pairs[j]
                toggle(u, v, -add, ds, mat, count, pts, num, votes, degree)
    return best, score


def prepare(city):
    peaks = np.asarray(city["peaks"], float)
    pop = np.asarray(city["people"], float)
    pop = pop[np.argsort(-pop[:, 1], kind="stable")]
    ds = cdist(peaks, peaks)
    nb = np.argsort(ds, kind="stable")[:, 1:].copy()
    votes = pop[:, 2].copy()
    votes /= votes.sum()
    pts, num = edge_cells(peaks, pop)
    # Earlier peaks are usually denser. Give those trips slightly more weight,
    # retaining a positive penalty on every pair, even in outlying districts.
    rank = np.linspace(1.0, 0.6, len(peaks))
    weight = np.outer(rank, rank)
    weight = weight / max(1.0e-12, np.tril(weight, -1).sum())
    weight = np.divide(weight, ds, out=np.zeros_like(ds), where=ds > 0)
    return peaks, pop, (ds, weight, pts, num, votes, nb)


@njit
def dist2(px, py, x, y, a, b):
    dx, dy = a - x, b - y
    ex, ey = px - x, py - y
    t = min(1.0, max(0.0, (ex * dx + ey * dy) / max(1.0e-15, dx * dx + dy * dy)))
    ex -= t * dx
    ey -= t * dy
    return ex * ex + ey * ey


RADIUS = 0.9986


def contacts(pop):
    """Candidate branch tips at the meeting of two walking disks."""
    from scipy.spatial import cKDTree

    pts = pop[:, :2]
    ij = cKDTree(pts).query_pairs(2 * RADIUS, output_type="ndarray")
    idx = np.lexsort((ij[:, 1], ij[:, 0]))
    lo, hi = ij[idx].T
    distinct = np.any(pts[lo] != pts[hi], axis=1)
    lo, hi = lo[distinct], hi[distinct]
    vec = pts[hi] - pts[lo]
    half = pts[lo] + vec * 0.5
    dirn = vec[:, ::-1] * np.array([-1.0, 1.0])
    dy = dirn * np.sqrt(np.maximum(RADIUS**2 / np.sum(vec**2, axis=1) - 0.25, 0.0))[:, None]
    locs = np.stack([half + dy, half - dy], axis=1).reshape(-1, 2)
    ptr = np.r_[0, 2 * np.cumsum(np.bincount(lo, minlength=len(pop)))]
    return ptr, np.repeat(hi, 2).astype(np.int32), locs


@njit
def expand(peaks, links, demand, det, pop, votes, target, det_target, pairs, detcost=1.0, max_extra=3.6):
    """Expand coverage by a local bend or a short branch, whichever serves
    more people per extra kilometre. A route used by many shortest paths
    is expensive to bend. Branches can start part way along a segment.
    """
    n = len(peaks)
    coords = np.empty((len(votes) * 2 + n + 1000, 2), np.float64)
    coords[:n, :] = peaks
    N = n
    seg = np.empty((len(coords) + len(links) + 20, 2), np.int32)
    use = np.zeros(len(seg), np.float64)
    counts = np.zeros(len(pop), np.int32)
    M = len(links)
    R = RADIUS
    R2 = R * R
    for j in range(M):
        use[j] = demand[j]
        i, k = links[j]
        seg[j, 0], seg[j, 1] = i, k
        x, y = coords[i]
        a, b = coords[k]
        for h in range(len(pop)):
            if dist2(pop[h, 0], pop[h, 1], x, y, a, b) <= R2 + 1.0e-11:
                counts[h] += 1
    pstart, pn, txys = pairs
    rows = -pop[:, 1].copy()
    scratch = np.empty(len(pop), np.int32)
    radius2 = np.empty(len(pop), np.float64)
    proj = np.empty(len(pop), np.float64)
    before = np.empty(len(pop), np.bool_)
    # Each segment keeps its most promising expansion. Adding track far
    # away does not change the cells a local deviation can serve.
    fresh = np.zeros(len(seg), np.bool_)
    # Each row stores the attachment, new tip, added population and track,
    # the travel penalty and whether this move bends an existing link.
    menu = np.zeros((len(seg), 8))
    touched = np.empty(len(pop), np.int32)
    maxd = 1.0 + max_extra
    total = 0.0
    for k in range(len(votes)):
        if counts[k] > 0:
            total += votes[k]
    threshold = np.max(votes) * 0.002
    slack = max(0.004, det_target - det)
    for _ in range(min(1600, len(pop))):
        if total >= target:
            break
        winner = -1
        detprice = (45.0 + 120.0 * (1.0 - min(1.0, max(0.0, (det_target - det) / slack)))) * detcost
        for i in range(M):
            if fresh[i] and (menu[i, 6] == 0 or menu[i, 6] <= det_target - det):
                continue
            best = 0.0
            fresh[i] = True
            menu[i, 4] = 0.0
            menu[i, 6] = 0.0
            u, v = seg[i, 0], seg[i, 1]
            x, y = coords[u]
            a, b = coords[v]
            dx = a - x
            dy = b - y
            L2 = dx * dx + dy * dy
            if L2 < 1.0e-10:
                continue
            L = math.sqrt(L2)
            # Find the entire patch touched by a local deviation.
            lo = min(x, a) - maxd
            hi = max(x, a) + maxd
            lo2 = min(y, b) - maxd
            hi2 = max(y, b) + maxd
            nlocal = 0
            yfirst = np.searchsorted(rows, -hi2)
            ylast = np.searchsorted(rows, -lo2, side="right")
            for k in range(yfirst, ylast):
                xx = pop[k, 0]
                yy = pop[k, 1]
                if xx < lo or xx > hi or yy < lo2 or yy > hi2:
                    continue
                ex = xx - x
                ey = yy - y
                z = min(1.0, max(0.0, (ex * dx + ey * dy) / L2))
                ex -= z * dx
                ey -= z * dy
                d2 = ex * ex + ey * ey
                if d2 <= maxd * maxd:
                    before[nlocal] = d2 <= R2 + 1.0e-11
                    if counts[k] > int(before[nlocal]):
                        continue
                    scratch[nlocal] = k
                    radius2[nlocal] = d2
                    proj[nlocal] = z
                    nlocal += 1
            for k in range(nlocal):
                h = scratch[k]
                if counts[h] or votes[h] < threshold:
                    continue
                d = math.sqrt(radius2[k])
                if d <= R or d > maxd:
                    continue
                tx, ty = pop[h, 0], pop[h, 1]
                for ptr in range(pstart[h] - 1, pstart[h + 1]):
                    if ptr == pstart[h] - 1:
                        z = proj[k]
                        q, r = x + z * dx, y + z * dy
                        bx, by = tx + (q - tx) * R / d, ty + (r - ty) * R / d
                        extra = d - R
                    else:
                        g = pn[ptr]
                        if counts[g]:
                            continue
                        bx, by = txys[ptr]
                        z = min(1.0, max(0.0, ((bx - x) * dx + (by - y) * dy) / L2))
                        q, r = x + z * dx, y + z * dy
                        extra = math.hypot(bx - q, by - r)
                        if extra > max_extra:
                            continue
                        # Reject backward contacts that can slide closer to
                        # the network while still keeping both cells served.
                        if (bx - q) * (bx - tx) + (by - r) * (by - ty) > 0.0 or (bx - q) * (
                            bx - pop[g, 0]
                        ) + (by - r) * (by - pop[g, 1]) > 0.0:
                            continue
                    plus = 0.0
                    for slot in range(nlocal):
                        if before[slot]:
                            continue
                        idx = scratch[slot]
                        if dist2(pop[idx, 0], pop[idx, 1], q, r, bx, by) <= R2 + 1.0e-11:
                            plus += votes[idx]
                    score = min(plus, target - total + 1.0e-9) / max(0.00001, extra)
                    if score > best:
                        best = score
                        menu[i, 0], menu[i, 1], menu[i, 2], menu[i, 3] = q, r, bx, by
                        menu[i, 4], menu[i, 5], menu[i, 6], menu[i, 7] = plus, extra, 0.0, 0.0
                    if z <= 0.001 or z >= 0.999:
                        continue
                    grow = math.hypot(x - bx, y - by) + math.hypot(a - bx, b - by) - L
                    cost = use[i] * grow
                    if cost > det_target - det or grow > 1.2:
                        continue
                    diff = 0.0
                    for slot in range(nlocal):
                        idx = scratch[slot]
                        hx = pop[idx, 0]
                        hy = pop[idx, 1]
                        hit = (
                            dist2(hx, hy, x, y, bx, by) <= R2 + 1.0e-11
                            or dist2(hx, hy, bx, by, a, b) <= R2 + 1.0e-11
                        )
                        diff += votes[idx] * (int(hit) - int(before[slot]))
                    rel = min(diff, target - total + 1.0e-9) / max(0.00001, grow + detprice * cost)
                    if rel > best:
                        best = rel
                        menu[i, 0], menu[i, 1], menu[i, 2], menu[i, 3] = q, r, bx, by
                        menu[i, 4], menu[i, 5], menu[i, 6], menu[i, 7] = diff, grow, cost, 1.0
        best = 0.0
        for i in range(M):
            score = min(menu[i, 4], target - total + 1.0e-9) / max(
                1.0e-5, menu[i, 5] + detprice * menu[i, 6]
            )
            if score > best:
                best = score
                winner = i
        if winner < 0:
            break
        i = winner
        fresh[i] = False
        qx, qy, px, py = menu[i, 0], menu[i, 1], menu[i, 2], menu[i, 3]
        winnerDD = menu[i, 6]
        remove = menu[i, 7] > 0.0
        u, v = seg[i, 0], seg[i, 1]
        x, y = coords[u]
        a, b = coords[v]
        if remove:
            qx = px
            qy = py
        start = -1
        if (qx - x) ** 2 + (qy - y) ** 2 < 1.0e-12:
            start = u
        elif (qx - a) ** 2 + (qy - b) ** 2 < 1.0e-12:
            start = v
        else:
            coords[N, 0] = qx
            coords[N, 1] = qy
            seg[i, 1] = N
            seg[M, 0] = N
            seg[M, 1] = v
            use[M] = use[i]
            M += 1
            start = N
            N += 1
        if not remove:
            coords[N, 0] = px
            coords[N, 1] = py
            seg[M, 0] = start
            seg[M, 1] = N
            use[M] = 0.0
            M += 1
            N += 1
        nchanged = 0
        for h in range(len(pop)):
            xx = pop[h, 0]
            yy = pop[h, 1]
            old = counts[h]
            if start >= n and start != u and start != v:
                counts[h] -= int(dist2(xx, yy, x, y, a, b) <= R2 + 1.0e-11)
                counts[h] += int(dist2(xx, yy, x, y, qx, qy) <= R2 + 1.0e-11)
                counts[h] += int(dist2(xx, yy, qx, qy, a, b) <= R2 + 1.0e-11)
            if not remove:
                counts[h] += int(dist2(xx, yy, qx, qy, px, py) <= R2 + 1.0e-11)
            total += votes[h] * (int(counts[h] > 0) - int(old > 0))
            if counts[h] != old and min(old, counts[h]) <= 1:
                touched[nchanged] = h
                nchanged += 1
        for j in range(M):
            if not fresh[j]:
                continue
            u, v = seg[j]
            x, y = coords[u]
            a, b = coords[v]
            for it in range(nchanged):
                h = touched[it]
                if dist2(pop[h, 0], pop[h, 1], x, y, a, b) <= maxd * maxd:
                    fresh[j] = False
                    break
        det += winnerDD
    return coords[:N], seg[:M], total, det


@njit
def dist(xy, i, j):
    dx, dy = xy[i, 0] - xy[j, 0], xy[i, 1] - xy[j, 1]
    return math.sqrt(dx * dx + dy * dy)


@njit
def erase(links, ne, k):
    ne -= 1
    links[k, 0], links[k, 1] = links[ne, 0], links[ne, 1]
    return ne


@njit
def repair(links, n, ne, nterm, deg):
    """Rebuild vertex degrees and reject proposals that isolate a peak."""
    for i in range(n):
        deg[i] = 0
    for i in range(ne):
        a, b = links[i, 0], links[i, 1]
        if a == b:
            return 0, 0
        deg[a] += 1
        deg[b] += 1
    for i in range(nterm):
        if not deg[i]:
            return 0, 0
    return n, ne


@njit
def contract_one(xy, links, n, ne, idx):
    # Replace a vertex with its chord when it connects just two other vertices.
    count = 0
    one = two = other = -1
    for j in range(ne):
        u, v = links[j, 0], links[j, 1]
        if u == idx or v == idx:
            there = u + v - idx
            if count == 0:
                one = j
                other = there
            elif count == 1:
                two = j
            else:
                return n, ne
            count += 1
    if count == 2:
        there = links[two, 0] + links[two, 1] - idx
        links[one, 0], links[one, 1] = there, other
        ne = erase(links, ne, two)
    elif count == 1:
        ne = erase(links, ne, one)
    n -= 1
    xy[idx, 0], xy[idx, 1] = xy[n, 0], xy[n, 1]
    for j in range(ne):
        if links[j, 0] == n:
            links[j, 0] = idx
        if links[j, 1] == n:
            links[j, 1] = idx
    return n, ne


@njit
def bary(xy, a, b, c):
    # Near the shortest three-way meeting point, avoiding numerically coincident links
    u = (xy[a, 0] + xy[b, 0] + xy[c, 0]) / 3
    v = (xy[a, 1] + xy[b, 1] + xy[c, 1]) / 3
    for _ in range(14):
        X = 0.0
        Y = 0.0
        sumw = 0.0
        for j in (np.int64(a), np.int64(b), np.int64(c)):
            x, y = xy[j, 0], xy[j, 1]
            q = 1.0 / math.sqrt((x - u) * (x - u) + (y - v) * (y - v) + 0.0001)
            X += q * x
            Y += q * y
            sumw += q
        u, v = X / sumw, Y / sumw
    return u, v


@njit
def optpt(xy, links, n, ne, k):
    u, v = xy[k]
    for _ in range(6):
        total = X = Y = 0.0
        for i in range(ne):
            a, b = links[i, 0], links[i, 1]
            if a != k and b != k:
                continue
            j = a + b - k
            x, y = xy[j, 0], xy[j, 1]
            q = 1.0 / math.sqrt((x - u) * (x - u) + (y - v) * (y - v) + 0.0001)
            X += q * x
            Y += q * y
            total += q
        if total > 0:
            u, v = X / total, Y / total
    return u, v


@njit
def replacement(xy, links, ne, u, v, m):
    # pick an edge close to v among random alternatives
    k = -1
    best = 1000.0
    for _ in range(20):
        j = np.random.randint(ne)
        if j == m:
            continue
        a, b = links[j, 0], links[j, 1]
        if a == v or b == v:
            continue
        score = dist2(xy[v, 0], xy[v, 1], xy[a, 0], xy[a, 1], xy[b, 0], xy[b, 1])
        if u == a or u == b:
            score *= 0.68
        if score < best:
            best = score
            k = j
    return k


@njit
def propose(xy, links, N, E, nterm, deg, temperature):
    r = np.random.random()
    m = np.random.randint(E)
    u, v = links[m, 0], links[m, 1]
    if np.random.randint(2):
        u, v = v, u
    if r < 0.24:  # re-attach endpoint to another edge, sometimes making a new cross-link
        add = r < 0.043
        if add:
            v = np.random.randint(N)
        elif deg[u] == 1:
            return 0, 0
        if N == len(xy):
            return 0, 0
        j = replacement(xy, links, E, u, v, m)
        if j < 0:
            return 0, 0
        i, k = links[j, 0], links[j, 1]
        # junction near the geometric median
        x, y = bary(xy, i, k, v)
        xy[N, 0], xy[N, 1] = x, y
        if min(dist(xy, N, i), dist(xy, N, k), dist(xy, N, v)) < 0.055:
            return 0, 0
        links[j, 1] = N
        links[E, 0], links[E, 1] = N, k
        E += 1
        if add:
            links[E, 0], links[E, 1] = v, N
            E += 1
        else:
            links[m, 0], links[m, 1] = v, N
        N += 1
    elif r < 0.44:  # endpoint transfer or add a link
        add = r < 0.29
        if add:
            v = np.random.randint(N)
        elif deg[u] == 1:
            return 0, 0
        a = u if np.random.random() < 0.5 and not add else v
        z = -1
        near = 999.0
        for _ in range(21):
            q = np.random.randint(N)
            if q == u or q == v:
                continue
            d = dist(xy, a, q)
            if d < near:
                near = d
                z = q
        if z < 0:
            return 0, 0
        if add:
            links[E, 0], links[E, 1] = v, z
            E += 1
        else:
            links[m, 0], links[m, 1] = v, z
    elif r < 0.56:
        if min(deg[u], deg[v]) <= 1:
            return 0, 0
        E = erase(links, E, m)
    elif r < 0.65:  # short nonterminal edge contraction
        if N == nterm:
            return 0, 0
        u = np.random.randint(nterm, N)
        best = 999.0
        v = -1
        for j in range(E):
            x, y = links[j, 0], links[j, 1]
            if x == u or y == u:
                dd = dist(xy, x, y) * (0.6 + np.random.random())
                if dd < best:
                    v = x + y - u
                    best = dd
        if v < 0:
            return 0, 0
        j = 0
        while j < E:
            a, b = links[j, 0], links[j, 1]
            if a == u or b == u:
                h = a + b - u
                if h == v:
                    E = erase(links, E, j)
                    continue
                links[j, 0], links[j, 1] = v, h
            j += 1
    elif r < 0.88:
        if N == nterm:
            return 0, 0
        k = np.random.randint(nterm, N)
        if r < 0.79:
            x, y = optpt(xy, links, N, E, k)
        else:
            x, y = xy[k, 0], xy[k, 1]
        spread = 0.0 if r < 0.74 else (0.025 + min(temperature, 1.2)) * 0.65
        x += np.random.randn() * spread
        y += np.random.randn() * spread
        xy[k, 0] = min(30.0, max(-30.0, x))
        xy[k, 1] = min(30.0, max(-30.0, y))
        return N, E
    else:
        j = replacement(xy, links, E, u, v, m)
        if j < 0:
            return 0, 0
        a, b = links[j, 0], links[j, 1]
        if np.random.randint(2):
            a, b = b, a
        if a == u or b == v or a == v or b == u:
            return 0, 0
        links[m, 0], links[m, 1] = a, u
        links[j, 0], links[j, 1] = b, v
    for idx in range(N - 1, nterm - 1, -1):
        N, E = contract_one(xy, links, N, E, idx)
    return N, E


def price_map(people, votes):
    # Two km buckets keep each proposal local.
    ij = np.floor((people[:, :2] + 34.0) / 2).astype(np.int32)
    key = ij[:, 0] * 34 + ij[:, 1]
    order = np.argsort(key, kind="stable")
    ptr = np.r_[0, np.cumsum(np.bincount(key, minlength=34 * 34))]
    return np.column_stack((people[:, :2], votes))[order].copy(), ptr


@njit
def stamp(data, counts, xy, i, j, way):
    """Add or remove a link. Give partial credit to near-miss cells that a
    later bend could bring into the catchment at low cost.
    """
    X, off = data
    x, y = xy[i]
    a, b = xy[j]
    lo = int((min(x, a) + 32.0) / 2)
    hi = int((max(x, a) + 36.0) / 2)
    bottom = int((min(y, b) + 32.0) / 2)
    top = int((max(y, b) + 36.0) / 2)
    incr = 0.0
    for u in range(lo, hi + 1):
        for k in range(off[34 * u + bottom], off[34 * u + top + 1]):
            d = dist2(X[k, 0], X[k, 1], x, y, a, b)
            if d > 2.8224:
                continue
            incl = 1 if way > 0 else 0
            coeff = 0.0
            if d < 1.0:
                counts[k, 0] += way
                if counts[k, 0] == incl:
                    coeff += 0.34
            if d < 1.6384:
                counts[k, 1] += way
                if counts[k, 1] == incl:
                    coeff += 0.39
            counts[k, 2] += way
            if counts[k, 2] == incl:
                coeff += 0.27
            incr += coeff * X[k, 2]
    return incr * way


@njit
def overlap(grid, counts, xy, links, E, way, after, nn, mat):
    gain = 0.0
    for e in range(E):
        a, b = links[e, 0], links[e, 1]
        if (
            a < nn
            and b < nn
            and mat[a, b]
            and after[a, 0] == xy[a, 0]
            and after[a, 1] == xy[a, 1]
            and after[b, 0] == xy[b, 0]
            and after[b, 1] == xy[b, 1]
        ):
            continue
        gain += stamp(grid, counts, xy, a, b, way)
    return gain


@njit
def effective_length(xy, mat, links, N, E):
    length = 0.0
    mat[:N, :N] = 0.0
    for j in range(E):
        a, b = links[j, 0], links[j, 1]
        d = dist(xy, a, b)
        if mat[a, b] or d < 0.035:
            return 0.0
        mat[a, b] = mat[b, a] = d
        length += d
    return length


@njit
def junctions(peaks, seedmat, weight, grid, D, C, benefit, iters, seed, heat=1.45):
    """Search beyond the peak graph, adding and moving Steiner junctions.

    A branch may change its attachment to a vertex or to the middle of
    another line. Redundant junctions turn back into straight chords.
    """
    nterm = len(weight)
    n = len(peaks)
    cap = nterm + 40
    mat = np.empty((cap, cap), np.float64)
    work = np.empty_like(mat)
    scratch = np.empty((5, cap), np.int32)
    deg = np.zeros(cap, np.int32)
    coord = np.zeros((cap, 2), np.float64)
    coord[:n] = peaks
    links = np.zeros((cap * 4 + 12, 2), np.int32)
    m = 0
    for i in range(n):
        for j in range(i):
            if seedmat[i, j]:
                links[m, 0], links[m, 1] = i, j
                m += 1
    repair(links, n, m, nterm, deg)
    length = effective_length(coord, mat, links, n, m)
    count = np.zeros((len(grid[0]), 3), np.int32)
    credit = overlap(grid, count, coord, links, m, 1, coord, 0, mat)
    current_mat = mat.copy()
    det, cut = measure(mat[:n, :n], weight, work, scratch)
    cur = fitness(length, credit, det, cut, benefit, D, C)
    best = cur
    best_nodes = coord[:n].copy()
    best_graph = mat[:n, :n].copy()
    co = np.empty_like(coord)
    ed = np.empty_like(links)
    degree = deg.copy()
    np.random.seed(seed)
    for it in range(iters):
        temp = 0.006 + heat * (1.0 - it / iters) ** 3.6
        co[:n, :] = coord[:n, :]
        ed[:m, :] = links[:m, :]
        nn, mm = propose(co, ed, n, m, nterm, deg, temp)
        if nn < nterm or mm >= cap * 4:
            continue
        if repair(ed, nn, mm, nterm, degree)[0] == 0:
            continue
        length = effective_length(co, mat, ed, nn, mm)
        if not length:
            continue
        det, cut = measure(mat[:nn, :nn], weight, work, scratch)
        if det > 1000.0:
            continue
        saved = overlap(grid, count, coord, links, m, -1, co, nn, mat)
        value = credit + saved + overlap(grid, count, co, ed, mm, 1, coord, n, current_mat)
        test = fitness(length, value, det, cut, benefit, D, C) + (nn - nterm) * 0.006
        if test <= cur or np.random.random() < math.exp((cur - test) / temp):
            n, m = nn, mm
            coord, co = co, coord
            links, ed = ed, links
            deg, degree = degree, deg
            cur = test
            credit = value
            current_mat[:n, :n] = mat[:n, :n]
            if cur < best:
                best = cur
                best_nodes = coord[:n].copy()
                best_graph = mat[:n, :n].copy()
        else:
            overlap(grid, count, co, ed, mm, -1, coord, n, current_mat)
            overlap(grid, count, coord, links, m, 1, co, nn, mat)
    return best_nodes, best_graph


@njit
def nearest_cell(xy, edges, pop):
    n = len(pop)
    dist2 = np.full(n, 1.0e9)
    ids = np.zeros(n, np.int32)
    ratio = np.zeros(n)
    for j in range(len(edges)):
        u, v = edges[j, 0], edges[j, 1]
        x, y = xy[u]
        a, b = xy[v]
        vx, vy = a - x, b - y
        L = max(vx * vx + vy * vy, 1.0e-14)
        x0, x1 = min(x, a) - 1.0, max(x, a) + 1.0
        y0, y1 = min(y, b) - 1.0, max(y, b) + 1.0
        for i in range(n):
            xx, yy = pop[i, 0], pop[i, 1]
            if x0 <= xx <= x1 and y0 <= yy <= y1:
                dx, dy = xx - x, yy - y
                t = min(1.0, max(0.0, (dx * vx + dy * vy) / L))
                d = (dx - t * vx) ** 2 + (dy - t * vy) ** 2
                if d < dist2[i]:
                    dist2[i] = d
                    ids[i] = j
                    ratio[i] = t
    return dist2, ids, ratio


def use_edges(xy, links, weight):
    """Charge each link by its influence on the current shortest trips."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    n = len(xy)
    T = len(weight)
    costs = np.maximum(1.0e-8, np.linalg.norm(xy[links[:, 0]] - xy[links[:, 1]], axis=1))
    graph = csr_matrix((costs, links.T), shape=(n, n))
    dd, via = dijkstra(graph, directed=False, indices=np.arange(T), return_predecessors=True)
    load = np.zeros((n, n))
    for i in range(T):
        for j in range(i):
            u = j
            while u != i:
                v = via[i, u]
                load[u, v] += weight[i, j]
                u = v
    return (load + load.T)[tuple(links.T)], np.sum(np.tril(weight, -1) * dd[:, :T])


def row_norm(v):
    return np.sqrt(v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1])


def stretch(xy, links, weight, pop, served, price, rounds, steps):
    """Shortest connected drawing under a fixed assignment of each cell to a train line.
    Refresh cell projections between convex subproblems. Split variables for edge lengths
    and catchment discs, leaving sparse least squares on free nodes.
    """
    from scipy.sparse import coo_matrix, eye
    from scipy.sparse.linalg import splu

    n = len(xy)
    E = len(links)
    T = len(weight)
    if T == n:
        return xy.copy()
    cost, _ = use_edges(xy, links, weight)
    mass = 1 + cost * price
    active = np.flatnonzero(served)
    sites = pop[active, :2].copy()
    beta = 2.5
    reg = 0.015
    y = xy.copy()
    rho = 24.0
    for s in range(rounds):
        _, hits, at = nearest_cell(y, links, sites)
        col = np.concatenate((links, links[hits])).ravel()
        vals = np.vstack((np.tile([1.0, -1.0], (E, 1)), beta * np.c_[1 - at, at])).ravel()
        nr = E + len(sites)
        row = np.repeat(np.arange(nr), 2)
        allm = coo_matrix((vals, (row, col)), shape=(nr, n)).tocsr()
        M = allm[:, T:]
        MT = M.T.tocsr()
        fix = allm[:, :T] @ y[:T]
        fix[E:] -= sites * beta
        R = beta * (0.9974 if s < rounds - 1 else 0.99845)
        lu = splu((MT @ M + reg * eye(n - T)).tocsc(), permc_spec="MMD_AT_PLUS_A")
        dual = np.zeros((nr, 2))
        z = M @ y[T:] + fix
        w = mass / rho
        warm = y[T:] * reg
        for step in range(steps):
            p = lu.solve(MT @ (z - fix - dual) + warm)
            u = M @ p + fix
            temp = dual + 1.6 * u - 0.6 * z
            norms = row_norm(temp).clip(1.0e-14, None)
            prop = norms
            prop[:E] = np.maximum(0, 1 - w / prop[:E])
            prop[E:] = np.minimum(1, R / prop[E:])
            z = temp * prop[:, None]
            dual = temp - z
            if step % 20 == 19 and np.max(np.abs(z - u)) < 1.0e-5:
                break
        y[T:] = np.clip(p, -30.0, 30.0)
    return y


def thresholds(peaks, pop):
    from scipy.spatial import cKDTree

    # The unknown railway has to be estimated. A dense urban core suggests
    # extensive coverage. Large cities with dense peripheral peaks get tighter
    # detour and outage budgets than smaller, more dispersed settlements.
    cells = cKDTree(pop[:, :2])
    masses = pop[:, 2]
    total = float(masses.sum())
    graph = cells.sparse_distance_matrix(cells, 2.0, output_type="coo_matrix")
    graph.data[:] = 1.0
    density = graph @ masses / (np.pi * 4)
    metro = np.clip(np.log(total / 2_800_000) / np.log(6 / 2.8), 0.0, 1.0)
    centre = np.average(pop[:, :2], axis=0, weights=masses)
    core = masses[np.linalg.norm(pop[:, :2] - centre, axis=1) <= 10].sum() / total
    dense = masses[density >= 3300].sum() / total
    target = float(np.clip(dense + 0.01 + 0.125 * (core - 0.48), 0.55, 0.744))
    local = np.array([masses[group].sum() / (np.pi * 4) for group in cells.query_ball_point(peaks, 2.0)])
    floor = float(np.percentile(local, 40))
    detour = float(1.504 - 0.10 * metro - 0.055 * np.clip((floor - 3000) / 6000, 0.0, 1.0))
    cutoff = float(0.024 + 0.27 / (1.0 + (floor / 2175.0) ** 5))
    # A compact centre can have an extensive network even when its outer
    # peaks are sparse. Let higher coverage demand more redundancy too.
    cutoff = min(cutoff, 0.75 * (1.0 - target))
    # Price a small increase in access by the marginal cell in the
    # population ranking. Keep the result finite on diffuse inputs.
    vals = np.sort(masses / total)[::-1]
    at = int(np.searchsorted(np.cumsum(vals), target))
    budget = float(np.clip(0.072 / vals[at], 65, 390))
    return target, detour, cutoff, budget


def divide(xy, links, step):
    new = xy.tolist()
    lines = []
    for a, b in links:
        n = max(1, int(np.linalg.norm(xy[b] - xy[a]) / step + 0.48))
        u = a
        for f in range(1, n):
            v = len(new)
            new.append(xy[a] + (xy[b] - xy[a]) * (f / n))
            lines.append([u, v])
            u = v
        lines.append([u, b])
    return np.array(new, float), np.array(lines, np.int32)


@njit
def cell_effect(X, ptr, counts, x, y, a, b, mode, ids, stamp, tag, last, reach):
    x0, x1 = min(x, a) - reach, max(x, a) + reach
    y0, y1 = min(y, b) - reach, max(y, b) + reach
    lo = max(0, int((x0 + 34) / 2))
    hi = min(33, int((x1 + 34) / 2))
    down = max(0, int((y0 + 34) / 2))
    up = min(33, int((y1 + 34) / 2))
    gain = 0.0
    for u in range(lo, hi + 1):
        for k in range(ptr[34 * u + down], ptr[34 * u + up + 1]):
            if X[k, 0] < x0 or X[k, 0] > x1 or X[k, 1] < y0 or X[k, 1] > y1:
                continue
            d = dist2(X[k, 0], X[k, 1], x, y, a, b)
            if d <= 0.99865**2:
                counts[k] += mode
                if counts[k] == (1 if mode == 1 else 0):
                    gain += X[k, 2] * mode
            if mode < 0 and d <= reach**2 and stamp[k] != tag:
                stamp[k] = tag
                ids[last] = k
                last += 1
    return gain, last


@njit
def event_set(X, x, y, ux, uy, dmin, dmax, xx, yy, R2, roots, n):
    # Slide one endpoint along a trial line. A household enters or leaves at
    # a circle intersection or a tangent ray from the fixed endpoint.
    cx, cy = X[0] - xx, X[1] - yy
    c2 = cx * cx + cy * cy
    if c2 <= R2:
        return n
    vx = x - xx
    vy = y - yy
    side = ux * (X[1] - y) - uy * (X[0] - x)
    q = R2 - side * side
    if q >= 0:
        half = math.sqrt(q)
        centre = (X[0] - x) * ux + (X[1] - y) * uy
        if dmin < centre - half < dmax:
            roots[n] = centre - half + 1.0e-8
            n += 1
        if dmin < centre + half < dmax:
            roots[n] = centre + half - 1.0e-8
            n += 1
    raw = math.sqrt(R2 / (c2 - R2))
    for sg in (-1.0, 1.0):
        dx = cx + sg * cy * raw
        dy = cy - sg * cx * raw
        div = dx * uy - dy * ux
        if abs(div) < 1.0e-11:
            continue
        t = (dy * vx - dx * vy) / div
        if t <= dmin or t >= dmax:
            continue
        px, py = vx + t * ux, vy + t * uy
        if px * cx + py * cy < c2 - R2 - 1.0e-7:
            continue
        # approach the tangent from the side facing the centre
        inside = (dx * cy - dy * cx) / div
        roots[n] = t + (1.0e-8 if inside > 0 else -1.0e-8)
        n += 1
    return n


@njit
def line_mov(
    xy,
    u,
    k,
    nei,
    uses,
    X,
    ids,
    last,
    counts,
    x,
    y,
    dx,
    dy,
    bound,
    roots,
    det,
    D,
    covered,
    target,
    little,
    much,
    temp,
):
    lower = -bound
    upper = bound
    if abs(dx) > 1.0e-8:
        a = (-30.0 - x) / dx
        b = (30.0 - x) / dx
        lower = max(lower, min(a, b))
        upper = min(upper, max(a, b))
    if abs(dy) > 1.0e-8:
        a = (-30.0 - y) / dy
        b = (30.0 - y) / dy
        lower = max(lower, min(a, b))
        upper = min(upper, max(a, b))
    # Bisect the directional derivative of weighted path length.
    lo = lower
    hi = upper
    for _ in range(13):
        at = (lo + hi) / 2
        grad = 0.0
        for t in range(k):
            a = nei[u, t]
            px = x - xy[a, 0] + at * dx
            py = y - xy[a, 1] + at * dy
            grad += (
                (px * dx + py * dy) * (1.0 + 20 * uses[u, t]) / math.sqrt(px * px + py * py + 1.0e-12)
            )
        if grad > 0:
            hi = at
        else:
            lo = at
    roots[0] = 0.0
    roots[1] = (lo + hi) * 0.5
    n = 2
    R2 = 0.99865**2
    active = 0
    for j in range(last):
        h = ids[j]
        if counts[h] > 0:
            continue
        ids[active] = h
        active += 1
        for t in range(k):
            a = nei[u, t]
            n = event_set(X[h], x, y, dx, dy, lower, upper, xy[a, 0], xy[a, 1], R2, roots, n)
    chosen = 0
    best = 1.0e50
    newlen = newD = newpop = 0.0
    for idx in range(n):
        t = roots[idx]
        bx = x + t * dx
        by = y + t * dy
        L = 0.0
        Dextra = 0.0
        for j in range(k):
            a = nei[u, j]
            d = math.hypot(bx - xy[a, 0], by - xy[a, 1])
            L += d
            Dextra += uses[u, j] * d
        score = 0.0
        for j in range(active):
            h = ids[j]
            px = X[h, 0]
            py = X[h, 1]
            for slot in range(k):
                a = nei[u, slot]
                if dist2(px, py, bx, by, xy[a, 0], xy[a, 1]) <= R2:
                    score += X[h, 2]
                    break
        s = covered + score - target
        f = (
            L
            + 20 * Dextra
            + 460 * max(0.0, det + Dextra - D)
            - little * s
            + (much - little) * max(0.0, -s)
        )
        if temp > 0:
            f += temp * math.log(max(1.0e-12, np.random.random()))
        if f < best:
            chosen = idx
            best = f
            newlen = L
            newD = Dextra
            newpop = score
    t = roots[chosen]
    return x + t * dx, y + t * dy, newlen, newD, newpop


@njit
def shape(xy, links, demand, nterm, data, target, D, budget, nstep, seed):
    """Polish a drawing with one-vertex line searches at service boundaries."""
    if nterm >= len(xy):
        return xy.copy(), 0.0, 0.0
    X, ptr = data
    np.random.seed(seed)
    degree = np.zeros(len(xy), np.int32)
    for a, b in links:
        degree[a] += 1
        degree[b] += 1
    nei = np.empty((len(xy), np.max(degree)), np.int32)
    uses = np.empty_like(nei, np.float64)
    degree[:] = 0
    counts = np.zeros(len(X), np.int32)
    ids = np.empty(len(X), np.int32)
    stamp = np.zeros(len(X), np.int32)
    roots = np.empty(4 * len(X) * nei.shape[1] + 4)
    length = det = pop = 0.0
    for j in range(len(links)):
        u, v = links[j, 0], links[j, 1]
        nei[u, degree[u]] = v
        uses[u, degree[u]] = demand[j]
        nei[v, degree[v]] = u
        uses[v, degree[v]] = demand[j]
        degree[u] += 1
        degree[v] += 1
        distUV = dist(xy, u, v)
        length += distUV
        det += distUV * demand[j]
        gain, _ = cell_effect(
            X, ptr, counts, xy[u, 0], xy[u, 1], xy[v, 0], xy[v, 1], 1, ids, stamp, 0, 0, 1.0
        )
        pop += gain
    best = length + 450.0 * max(0.0, det - D) + 18 * det + 1.0e5 * max(0.0, target - pop)
    best_pop = pop
    best_det = det
    saved = xy.copy()
    for step in range(1, nstep + 1):
        u = np.random.randint(nterm, len(xy))
        k = degree[u]
        x, y = xy[u, 0], xy[u, 1]
        f = step / nstep
        temp = 0.035 * (1.0 - f) ** 2.5
        radius = 0.14 + 1.22 * np.random.random() ** 2
        tag = step
        last = 0
        for i in range(k):
            v = nei[u, i]
            gain, last = cell_effect(
                X, ptr, counts, x, y, xy[v, 0], xy[v, 1], -1, ids, stamp, tag, last, 1.0 + radius
            )
            pop += gain
            d = dist(xy, u, v)
            length -= d
            det -= d * uses[u, i]
        theta = np.random.random() * np.pi
        dx, dy = math.cos(theta), math.sin(theta)
        if np.random.random() < 0.32:
            a = nei[u, np.random.randint(k)]
            r = dist(xy, u, a)
            if r > 1.0e-5:
                dx, dy = (xy[a, 0] - x) / r, (xy[a, 1] - y) / r
                if np.random.random() < 0.35:
                    dx, dy = dy, -dx
        little = budget * 0.87 * (1 - f)
        much = budget * (2.4 + 2 * f)
        xx, yy, added, cost, q = line_mov(
            xy,
            u,
            k,
            nei,
            uses,
            X,
            ids,
            last,
            counts,
            x,
            y,
            dx,
            dy,
            radius,
            roots,
            det,
            D,
            pop,
            target,
            little,
            much,
            temp,
        )
        xy[u, 0] = xx
        xy[u, 1] = yy
        for i in range(k):
            v = nei[u, i]
            gain, _ = cell_effect(X, ptr, counts, xx, yy, xy[v, 0], xy[v, 1], 1, ids, stamp, 0, 0, 1.0)
            pop += gain
        length += added
        det += cost
        score = length + 450.0 * max(0.0, det - D) + 18 * det + 1.0e5 * max(0.0, target - pop)
        if score < best:
            best = score
            best_det = det
            best_pop = pop
            saved[:] = xy
    return saved, best_pop, best_det


def trim(xy, links, T):
    """Retain genuine junctions and terminals. Collapse tiny segments and empty straight knots."""
    import networkx as nx

    graph = nx.Graph()
    graph.add_edges_from((int(a), int(b)) for a, b in links)
    for _ in range(4):
        changed = False
        for i in sorted(graph):
            if i < T or i not in graph:
                continue
            near = sorted(graph[i])
            dest = None
            if not near:
                graph.remove_node(i)
                continue
            if len(near) == 2:
                x, y = xy[i]
                a, b = xy[near[0]]
                c, d = xy[near[1]]
                if dist2(x, y, a, b, c, d) < 1.0e-8:
                    dest = near[0]
            if dest is None:
                for v in near:
                    if math.dist(xy[i], xy[v]) < 0.00012:
                        dest = v
                        break
            if dest is not None:
                graph.remove_node(i)
                graph.add_edges_from((dest, v) for v in near if v != dest)
                changed = True
        if not changed:
            break
    ids = sorted(graph)
    index = {u: i for i, u in enumerate(ids)}
    edges = np.array([(index[u], index[v]) for u, v in graph.edges], np.int32)
    return xy[ids].copy(), edges


def bridges(xy, links, T):
    """Protect every terminal. A dead-end branch serving only local residents is harmless."""
    import networkx as nx

    g = nx.Graph()
    g.add_edges_from((int(a), int(b)) for a, b in links)
    leaves = [v for v in g if v >= T and g.degree(v) < 2]
    while leaves:
        p = leaves.pop()
        if p not in g or g.degree(p) > 1:
            continue
        more = list(g[p])
        g.remove_node(p)
        leaves.extend(u for u in more if u >= T and g.degree(u) == 1)
    return sum(math.dist(xy[a], xy[b]) for a, b in nx.bridges(g))


def plan(city):
    """Use common criteria to choose a fully routed and refined network."""
    peaks, pop, args = prepare(city)
    T = len(peaks)
    if T <= 3:
        return {
            "nodes": peaks.tolist(),
            "links": [[i, j] for i in range(T) for j in range(i)],
            "peaks": list(range(T)),
        }
    _, weight, _, _, votes, _ = args
    grid = price_map(pop, votes)
    options = contacts(pop)
    target, D, C, budget = thresholds(peaks, pop)
    costs = []

    def save(xy, links):
        length = row_norm(xy[links[:, 0]] - xy[links[:, 1]]).sum()
        _, stretch_mean = use_edges(xy, links, weight)
        covered = votes[nearest_cell(xy, links, pop)[0] <= 0.9987**2].sum()
        risk = bridges(xy, links, T)
        merit = (
            length
            + 340 * max(0.0, stretch_mean - D - 0.031)
            + 2700 * max(0.0, target - covered - 0.00025)
            + 0.65 * max(0.0, risk - (C * 1.11 + 0.004) * length)
        )
        costs.append((merit, xy, links))
        return merit

    def build(state, margin, penalty):
        xy, mat = state
        edges = np.stack(np.nonzero(np.tril(mat, -1)), axis=1).astype(np.int32)
        loads, det = use_edges(xy, edges, weight)
        coords, links, _, _ = expand(
            xy, edges, loads, det, pop, votes, target, D + margin, options, penalty
        )
        mask = nearest_cell(coords, links, pop)[0] < 0.9991**2
        fit = stretch(coords, links, weight, pop, mask, 64, 7, 140)
        return save(fit, links), state

    # Different prices on access, core directness and single-link failures give
    # different starting points. The same portfolio is used for each input.
    first = [
        (0.70, 0.012, 0.99, 1.00),
        (0.95, 0.024, 0.94, 0.85),
        (0.55, 0.016, 0.90, 0.70),
        (0.38, 0.026, 1.0, 1.32),
        (0.83, 0.008, 1.02, 1.48),
        (0.75, 0.023, 0.98, 0.97),
        (0.58, 0.005, 1.07, 1.14),
        (0.76, 0.013, 0.99, 1.24),
    ]
    # A diffuse population takes more service-line insertions. Bound the number
    # of restarts by a city-independent workload estimate, never by wall time.
    need = np.searchsorted(np.cumsum(np.sort(votes)[::-1]), target)
    count = 2 if need > 2600 else 4 if need > 1900 else len(first)
    shortlist = []
    for j, (cost, reserve, cut, prize) in enumerate(first[:count]):
        seed = 61735 + 34181 * j
        d, c = D - reserve, C * cut
        base, _ = anneal(*args, d, c, budget * cost, 215000, seed)
        state = junctions(
            peaks, base, weight, grid, d, c, budget * prize, 155000, seed + 912, 1.45 if j % 2 else 1.50
        )
        shortlist.append(build(state, 0.015, (0.34, 0.71, 1.05)[j % 3]))
    shortlist.sort(key=lambda item: item[0])

    # Restart at lower temperatures from the two shortest expanded plans.
    restarts = [
        (0, 0.003, 1.04, 1.45, 0.32, 101235),
        (0, 0.016, 1.01, 0.69, 0.55, 110420),
        (1, 0.003, 1.02, 0.84, 0.60, 128790),
        (0, 0.013, 1.11, 0.97, 0.20, 147160),
        (1, 0.008, 1.03, 1.20, 0.19, 161297),
        (0, -0.003, 1.05, 0.80, 0.29, 182409),
    ]
    for start, gap, cut, reward, heat, seed in restarts[: max(0, count - 2)]:
        xy, mat = shortlist[start][1]
        state = junctions(xy, mat, weight, grid, D - gap, C * cut, budget * reward, 93000, seed, heat)
        build(state, 0.012, 0.42 + heat)

    for _, xy, links in sorted(costs, key=lambda t: t[0])[: min(count, 5)]:
        q, seg = divide(xy, links, 1.15)
        loads, D0 = use_edges(q, seg, weight)
        for scale, seed, pressure in [(0.82, 143626, 30), (1.07, 144564, 78)]:
            sol, _, _ = shape(
                q.copy(), seg, loads, T, grid, target, max(D + 0.009, D0), budget * scale, 335000, seed
            )
            held = nearest_cell(sol, seg, pop)[0] <= 0.99875**2
            fit = stretch(sol, seg, weight, pop, held, pressure, 5, 120)
            save(fit, seg)
    # Once near-collinear knots have gone, make one more pass. The extra
    # freedom to shift longer sections can unstick a row of adjacent bends.
    _, best, links = min(costs, key=lambda t: t[0])
    xy, links = trim(best, links, T)
    q, seg = divide(xy, links, 1.6)
    loads, D0 = use_edges(q, seg, weight)
    sol, _, _ = shape(q, seg, loads, T, grid, target, max(D + 0.006, D0), budget * 0.93, 325000, 307822)
    held = nearest_cell(sol, seg, pop)[0] <= 0.99875**2
    save(stretch(sol, seg, weight, pop, held, 55, 7, 145), seg)
    _, best, links = min(costs, key=lambda t: t[0])
    xy, links = trim(best, links, T)
    return {"nodes": xy.tolist(), "links": links.tolist(), "peaks": list(range(T))}


if __name__ == "__main__":
    with open(sys.argv[1]) as src:
        result = plan(json.load(src))
    with open(sys.argv[2], "w") as dst:
        json.dump(result, dst, allow_nan=False, separators=(",", ":"))
