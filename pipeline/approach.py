#!/usr/bin/env python3
"""
Each peak's approach score: its peak score from the paths (jut.py's
"path"), but only from where someone walking up it passes: the popular
routes up it, from a car park, a bus stop, a station or a ferry, the most
direct of them. So, how impressively a peak rises above a walker on their
way up it.

    approach.py <area> <heights.npy> <graph.npz> <driving.npz> <ways.npz> <parks.tsv> <stops.tsv> <jut dir>

The routes up, for each peak jut.py scored from the paths (its jut.tsv):

  - They start on a way walked enough (<ways.npz>, pipeline/walked.py:
    ROUTE_SHARE or more of it at ROUTE_HEAT or more, the walked lines'
    fourth colour, a clear blue, not the dark thin ones few have walked,
    with no stretch below that longer than BREAK; and a way no longer
    than BREAK between two of those, a bit the heat or the map missed)
    within SUMMIT_NEAR of the summit as mapped. A peak with none has no
    approach score.
  - And go down along such ways, as far as the first car park or stop
    they come to, met within ACCESS of it along any way (as walked.py's
    round walks: the ways by a car park need no line along them): a car
    park the app shows (within WALK_M of a path a walk would use,
    pipeline/parking.py), a bus stop, a ferry terminal, or a station
    with a road within STATION_ROAD (not a mountain railway's halt); one
    at least CLIMB_LEAST below the summit, or CLIMB_SHARE of the peak's
    height for a low hill (not a car park on the top; but a town park's
    below it). Each peak's routes end at the first that is low enough for
    it, whatever its neighbours'. A way not walked enough breaks a route:
    one that reaches no car park or stop is none.
  - The most direct first, the more walked a little ahead: a way counts as
    its length times 1 + PREFER for the least walked, less the more
    walked it is, 1 for the busiest (by its heat: what half of it has at
    least, on a scale of octaves), and the route to each car park or stop
    is the one that counts least. Then others, in ALT_ROUNDS rounds, the
    ways of the routes found counting 1 + PENALTY times as much (so
    Snowdon's Miners' Track is found beside the Pyg Track, from the same
    car park), each with NEW_LEAST of its own (or OWN_SHARE of a short
    one), further than FOOT from its end (or FOOT_SHARE of a short one).
  - Kept of them (choose()), the main ways up, MOST_ROUTES at most: the
    best, the one that counts least; then the direct ones, then the
    longer ways round, each the most walked first; but a second from a
    place (a village's car parks and stops: within PLACE of each other)
    waits while a more walked one from elsewhere may be kept. Each:
      - no more than DIRECT times as long as the shortest found (a route
        that much longer than another is not the way up, and no point of
        it counts); but up a small hill, whose shortest is under SHORT
        (8 km there and back), a popular one (POPULAR, by what of it is
        its own) up to SHORT_DIRECT times, and one as walked as the
        busiest (BUSY) up to BUSY_DIRECT times: from the far side, a
        longer walk but no great one (Pendle Hill's from the Nick of
        Pendle);
      - another way up, not a variant of one: OWN_SHARE of it further
        than OWN_APART from those kept (short of FOOT from its end, or
        FOOT_SHARE of a short one);
      - from a place with one kept, at most PLACE_MOST from there: a
        direct one, counting no more than ALT times as much as that, or
        ALT_POPULAR if popular (Great Gable's from Wasdale Head by Sty
        Head, beside Gavel Neese), OWN_PLACE of it its own (Snowdon's
        Miners' Track beside the Pyg);
      - as walked as the best (SIMILAR of its heat) or popular (POPULAR),
        by what of it is its own.
  - None longer than ROUTE_MOST.

The score is jut.py's, from every cell of the height grid the routes kept
cross (as jut.py's "path" is from every cell a way crosses): never more
than the peak's "path" score. It is ranked as jut.py ranks its scores.

Writes, in <jut dir>, beside jut.py's files and as they are (Hiking.java
reads every shapefile there into its "jut" layer), each of "kind"
approach:

    approach-summits.shp  each peak's approach score, at its summit, as
                          jut.py's summits.shp
    approach-lines.shp    a line from the summit to its base, the point of
                          a route it rises most above; as lines.shp
    approach-bases.shp    that point; as bases.shp
    approach-routes.shp   each peak's routes kept, each way once: lines with
                          "kind", "route", 1, and "peak", the peak's OSM id
                          (which approach-summits.shp has too), for the app
                          to show a peak's when its score is tapped
    approach.tsv          every score, with its routes
"""
import csv
import math
import os
import sys
import time
from multiprocessing import get_context

import numpy as np
import pyproj
import shapefile
import shapely
from shapely.ops import substring

sys.path.insert(0, os.path.dirname(__file__))
import jut  # noqa: E402
from grid import Grid  # noqa: E402
from progress import left  # noqa: E402

KIND = "approach"
ROUTE_HEAT = 64  # the least heat a route's ways are walked at: the walked lines' fourth colour, a clear blue, not the
#                  dark thin ones below it that few have walked (styles.py WALKED_HEATS)
ROUTE_SHARE = 0.5  # of a way at least this much at ROUTE_HEAT or more
BREAK = 100.0  # metres: and no stretch of it below that longer than this (walked.py's BRIDGE: the dips it fills); a
#                way no longer than this between two walked enough counts too (a bit the heat missed, or the map)
SUMMIT_NEAR = 30.0  # metres: a route starts on a way this near the summit as mapped
ACCESS = 300.0  # metres: a route reaches a car park or stop this near it along any way (walked.py's)
PARK_SNAP = 250.0  # metres: a car park or stop further than this from every way is none a walk starts from (walked.py's)
WALK_M = 500  # metres: the car parks the app shows are this near a path a walk would use (walked.py's, styles.py's)
STATION_ROAD = 300.0  # metres: a station counts with a road this near it (a mountain railway's halts have none)
CLIMB_LEAST = 50.0  # metres: a car park or stop counts for a peak whose summit is at least this far above it
CLIMB_SHARE = 0.25  # or this much of its height (jut.py's, above where it rises most from), for a low hill: a town park's
ROUTE_MOST = 20_000.0  # metres: the longest route up looked for
PREFER = 0.2  # the least walked way counts 1 + this times its length: busier ways first, but not far round
DIRECT = 1.4  # a route more than this many times as long as the shortest found is not on the way up
SHORT = 4000.0  # metres: but where the shortest is under this (8 km there and back: a small hill, whose other
SHORT_DIRECT = 2.2  # sides are a longer walk, but no great one), one up to this many times as long is, if popular
BUSY_DIRECT = 3.0  # and one up to this many times, if as walked as the busiest (BUSY): Pendle's from the Nick of Pendle
ALT_ROUNDS = 3  # rounds of looking for other routes
PENALTY = 1.0  # in each, the ways of the routes found count 1 + this times as much
ALT = 1.15  # another route from a place with one already counts no more than this times as much
ALT_POPULAR = 1.4  # or this, if popular (POPULAR): Great Gable's from Wasdale Head by Sty Head, as by Gavel Neese
PLACE = 400.0  # metres: car parks and stops this near each other are one place (a village's; not a town's, end to end)
NEW_LEAST = 300.0  # metres: another route found has at least this much of its own, not on the routes found already,
FOOT = 1000.0  # metres: further than this from its end (not just another car park or bus stop in the same village)
OWN_SHARE = 0.4  # and one kept, at least this much of its length its own, not on those kept already, further than
#                  FOOT from its end, or FOOT_SHARE of it for a short one: another way up, not a variant of one
FOOT_SHARE = 0.25
OWN_APART = 50.0  # metres: what of a route is its own is further than this from those kept (not a way mapped twice
#                   beside another, or a path beside a track)
OWN_STEP = 20.0  # metres: a route is measured at points this far apart along it, for that
MOST_ROUTES = 4  # routes kept, at most: the main ways up
PLACE_MOST = 2  # and from one place (a village's car parks and stops: PLACE), at most (Snowdon's Pyg and Miners')
OWN_PLACE = 0.5  # the second, a direct one (DIRECT), with this much of it its own: another way up, as the Miners' is
POPULAR = 128  # a route this walked or more is kept (walked.py's: the lines with a lighter middle)
BUSY = 181  # and this walked, among the busiest (walked.py's: the lines with a white middle)
SIMILAR = 0.5  # and one walked this much of the best's heat or more
CANDIDATES = 40  # in a round, the routes looked at, the least counting first
LIMITS = (4000.0, 8000.0, 16000.0)  # the search's reach, metres as they count, before ROUTE_MOST's: the first that finds one
CELL_M = 10_000.0  # metres: the peaks are worked through this much of the area at a time
CLOSED = 1e15  # what a way counts as out of a car park or stop a route ends at: more than any search reaches

# Read by the workers, set before they start (they share them, forked).
U = V = LENGTH = GEOM = LAT = LON = NODE_E = NODE_N = None
R_EDGE = R_COST = R_LEN = R_LEVEL = R_E = R_N = R_BOX = None  # the ways walked enough: each's number, ..., where
CATCH = ACC_D = ACC_PARENT = ACC_EDGE = None  # each node's car park or stop within ACCESS, how far, the way to it
TH_ELEV = TH_KIND = TH_E = TH_N = PEAK_CLIMB = None
PEAKS = None  # (lon, lat, e, n) arrays
HEIGHTS = None


# --- The ways ----------------------------------------------------------------------

def walked_enough(ways_path):
    """From ways.npz: the ways walked enough for a route, by number, and each one's heat (what half of it has at
    least): ROUTE_SHARE of it at ROUTE_HEAT or more, with no stretch below that longer than BREAK; and the ways no
    longer than BREAK between two of those, at ROUTE_HEAT (a footbridge, a stile, a way the map splits short, a bit
    the heat missed). Needs the walking graph read (U, V, LENGTH)."""
    w = np.load(ways_path)
    heats = list(w["heats"])
    j = heats.index(ROUTE_HEAT)
    edge = w["edge"].astype(np.int64)
    points = np.maximum(w["points"], 1)
    at, gap = w["at"], w["gap"]
    ok = (at[:, j] >= ROUTE_SHARE * points) & (gap[:, j] <= BREAK)
    half = at >= 0.5 * points[:, None]
    # The last heat half of it has, a column each; at least ROUTE_HEAT, as it is walked enough.
    level = np.where(half.any(axis=1), np.array(heats)[np.maximum(half.shape[1] - 1 - np.argmax(half[:, ::-1], axis=1), 0)], 0)
    good, level = edge[ok], np.maximum(level[ok], ROUTE_HEAT).astype(np.int32)
    touch = np.zeros(int(max(U.max(), V.max())) + 1 if len(U) else 0, bool)
    touch[U[good]] = True
    touch[V[good]] = True
    short = np.flatnonzero((LENGTH <= BREAK) & touch[U] & touch[V])
    short = np.setdiff1d(short, good)
    order = np.argsort(np.r_[good, short], kind="stable")
    return np.r_[good, short][order], np.r_[level, np.full(len(short), ROUTE_HEAT, np.int32)][order]


def factor(level):
    """What a way's length is multiplied by for how walked it is: 1 + PREFER for ROUTE_HEAT, 1 for 255."""
    lo, hi = math.log2(ROUTE_HEAT), math.log2(255)
    q = np.clip((np.log2(np.maximum(level, 1)) - lo) / (hi - lo), 0, 1)
    return 1 + PREFER * (1 - q)


def pair_keys(a, b, n):
    return np.minimum(a, b).astype(np.int64) * n + np.maximum(a, b)


def shortest_pairs(a, b, weight, n):
    """Of ways joining the same two nodes, the lightest: their indices (loops left out)."""
    key = pair_keys(a, b, n)
    order = np.lexsort((weight, key))
    first = np.r_[True, key[order][1:] != key[order][:-1]]
    keep = order[first]
    return keep[a[keep] != b[keep]]


# --- Car parks and stops -------------------------------------------------------------

def read_trailheads(parks_path, stops_path, driving_path):
    """
    The car parks and stops a walk might start from: (lon, lat, kind)
    arrays, kind "car park", "bus", "rail" or "ferry". Stations only with a
    road within STATION_ROAD (the driving graph's points).
    """
    lon, lat, kind = [], [], []
    with open(parks_path) as f:
        for row in f:
            _, x, y, _, path_m = row.rstrip("\n").split("\t")[:5]
            if int(path_m) <= WALK_M:
                lon.append(float(x))
                lat.append(float(y))
                kind.append("car park")
    rail = []
    if os.path.exists(stops_path):
        with open(stops_path) as f:
            for row in f:
                k, x, y = row.rstrip("\n").split("\t")[:3]
                if k == "rail":
                    rail.append((float(x), float(y)))
                else:
                    lon.append(float(x))
                    lat.append(float(y))
                    kind.append(k)
    else:
        print(f"    no {stops_path}: car parks only", flush=True)
    if rail:
        from scipy.spatial import cKDTree
        rx, ry = np.array(rail).T
        e, n = jut.local(rx, ry)
        # Only the roads' points near a station: in cells of a hundredth of a degree (1.1 km north, more than
        # 0.5 km east here) by one, or a cell next to one.
        with np.load(driving_path) as d:
            dlon, dlat = d["lon"], d["lat"]
        cell = lambda x, y: (np.asarray(x) // 100_000).astype(np.int64) * 100_000 + (np.asarray(y) // 100_000)
        near = cell(np.round(rx * 1e7), np.round(ry * 1e7))
        wanted = np.unique(np.concatenate([near + di * 100_000 + dj for di in (-1, 0, 1) for dj in (-1, 0, 1)]))
        pick = np.flatnonzero(np.isin(cell(dlon, dlat), wanted))
        de, dn = jut.local(dlon[pick] / 1e7, dlat[pick] / 1e7)
        del dlon, dlat
        d_road = cKDTree(np.column_stack([de, dn])).query(np.column_stack([e, n]))[0] if len(pick) \
            else np.full(len(rx), np.inf)
        ok = d_road <= STATION_ROAD
        print(f"    {int(ok.sum())} of {len(rail)} stations with a road by them", flush=True)
        lon += list(rx[ok])
        lat += list(ry[ok])
        kind += ["rail"] * int(ok.sum())
    return np.array(lon), np.array(lat), np.array(kind, dtype=object)


def same_place(a, b):
    """Whether car parks or stops [a] and [b] are of one place: within PLACE of each other."""
    return float(np.hypot(TH_E[a] - TH_E[b], TH_N[a] - TH_N[b])) <= PLACE


def catchments(n, th_e, th_n):
    """
    Each node's car park or stop within ACCESS along the ways (the nearest,
    its snap from its own node included), -1 for none; how far; and the way
    on to it: the next node (-1 at its own) and the way there (-1 likewise).
    And which car parks or stops are on the ways at all (within PARK_SNAP).
    """
    from scipy.spatial import cKDTree
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    t = time.time()
    snap_d, snap = cKDTree(np.column_stack([NODE_E, NODE_N])).query(np.column_stack([th_e, th_n]),
                                                                       distance_upper_bound=PARK_SNAP)
    ok = np.isfinite(snap_d)
    p = len(th_e)
    keep = shortest_pairs(U, V, LENGTH, n)
    which = np.flatnonzero(ok)
    virtual = n + which
    rows = np.r_[U[keep], V[keep], virtual]
    cols = np.r_[V[keep], U[keep], snap[ok]]
    data = np.r_[LENGTH[keep], LENGTH[keep], np.maximum(snap_d[ok], 0.01)].astype(np.float64)
    graph = csr_matrix((data, (rows, cols)), shape=(n + p, n + p))
    print(f"    the ways' graph, {len(keep)} ways ({time.time() - t:.0f}s)", flush=True)
    dist, pred, source = dijkstra(graph, directed=True, indices=virtual, min_only=True, return_predecessors=True,
                                  limit=ACCESS)
    dist, pred, source = dist[:n], pred[:n], source[:n]
    catch = np.where(np.isfinite(dist) & (source >= 0), source - n, -1).astype(np.int32)
    parent = np.where((pred >= 0) & (pred < n), pred, -1).astype(np.int32)
    edge = np.full(n, -1, np.int64)
    has = np.flatnonzero(parent >= 0)
    key = pair_keys(U[keep], V[keep], n)
    order = np.argsort(key)
    sorted_key, sorted_edge = key[order], keep[order]
    at = np.searchsorted(sorted_key, pair_keys(has, parent[has], n))
    edge[has] = sorted_edge[np.minimum(at, len(sorted_key) - 1)]
    print(f"    {int((catch >= 0).sum())} nodes within {ACCESS:.0f} m of a car park or stop ({time.time() - t:.0f}s)",
          flush=True)
    return catch, np.where(catch >= 0, dist, np.inf).astype(np.float32), parent, edge, ok


# --- A peak's routes ---------------------------------------------------------------

def line_of(edge):
    """A way's points, longitude and latitude."""
    a, b = GEOM[edge], GEOM[edge + 1]
    return np.column_stack([LON[a:b] / 1e7, LAT[a:b] / 1e7])


def attach(peak, local_edges):
    """
    The ways walked enough within SUMMIT_NEAR of peak [peak]'s summit, of
    [local_edges] (indices into R_EDGE): each (its place in [local_edges],
    fraction along it of its nearest point, metres from it).
    """
    lon, lat, e, n = (PEAKS[k][peak] for k in range(4))
    pad = 0.0007 * 1e7  # degrees × 1e7: more than SUMMIT_NEAR, at any latitude here
    box = R_BOX[local_edges]
    near = np.flatnonzero((box[:, 0] <= lon * 1e7 + pad) & (box[:, 2] >= lon * 1e7 - pad)
                          & (box[:, 1] <= lat * 1e7 + pad) & (box[:, 3] >= lat * 1e7 - pad))
    out = []
    for i in near:
        xy = line_of(int(R_EDGE[local_edges[i]]))
        if len(xy) < 2:
            continue
        x, y = jut.local(xy[:, 0], xy[:, 1])
        line = shapely.linestrings(np.column_stack([x, y]))
        point = shapely.points(e, n)
        d = float(shapely.distance(line, point))
        if d <= SUMMIT_NEAR:
            out.append((int(i), float(shapely.line_locate_point(line, point, normalized=True)), d))
    return out


class Cell:
    """The ways walked enough round some peaks, as a graph to search from each one's summit: a node of a car park or
    stop good for all of them (low enough) goes no further (a route ends at the first)."""

    def __init__(self, peaks):
        e, n = PEAKS[2][peaks], PEAKS[3][peaks]
        x0, x1 = e.min() - ROUTE_MOST, e.max() + ROUTE_MOST
        y0, y1 = n.min() - ROUTE_MOST, n.max() + ROUTE_MOST
        self.sel = np.flatnonzero((R_E >= x0) & (R_E <= x1) & (R_N >= y0) & (R_N <= y1))
        sel = self.sel
        a_g, b_g = U[R_EDGE[sel]], V[R_EDGE[sel]]
        self.nodes, inverse = np.unique(np.r_[a_g, b_g], return_inverse=True)
        a, b = inverse[:len(sel)], inverse[len(sel):]
        m = len(self.nodes)
        self.m = m
        catch = CATCH[self.nodes]
        lowest = min(self.zp(k) - PEAK_CLIMB[k] for k in peaks)
        terminal = (catch >= 0) & (TH_ELEV[np.maximum(catch, 0)] <= lowest)
        # Each peak's summit, a node of its own, n + its place, joined to the ways near it.
        self.peaks = list(peaks)
        self.attached = {k: attach(k, sel) for k in peaks}
        rows, cols, cost, length, edge = [a, b], [b, a], [R_COST[sel], R_COST[sel]], [R_LEN[sel], R_LEN[sel]], \
            [np.arange(len(sel)), np.arange(len(sel))]
        # The summit's ways: -2 - the attachment's place in self.joins.
        self.joins = []
        for place, k in enumerate(self.peaks):
            for g, f, d in self.attached[k]:
                w = R_EDGE[sel[g]]
                for end, part in ((a[g], f), (b[g], 1 - f)):
                    rows.append(np.array([m + place]))
                    cols.append(np.array([end]))
                    cost.append(np.array([part * R_COST[sel[g]] + d]))
                    length.append(np.array([part * R_LEN[sel[g]] + d]))
                    edge.append(np.array([-2 - len(self.joins)]))
                    self.joins.append((int(w), f, 0 if end == a[g] else 1, part * R_LEN[sel[g]] + d))
        rows, cols = np.concatenate(rows), np.concatenate(cols)
        cost, length, edge = np.concatenate(cost), np.concatenate(length), np.concatenate(edge)
        # Out of a node only where it is not the end of every route through it.
        out = (rows >= m) | ~terminal[np.minimum(rows, m - 1)]
        rows, cols, cost, length, edge = rows[out], cols[out], cost[out], length[out], edge[out]
        size = m + len(self.peaks)
        key = rows.astype(np.int64) * size + cols
        order = np.lexsort((cost, key))
        first = np.r_[True, key[order][1:] != key[order][:-1]] if len(order) else np.zeros(0, bool)
        order = order[first]
        self.key = key[order]
        self.cols = cols[order].astype(np.int32)
        self.cost = cost[order].astype(np.float64)
        self.length = length[order].astype(np.float64)
        self.edge = edge[order]
        self.indptr = np.r_[0, np.cumsum(np.bincount(rows[order], minlength=size))].astype(np.int32)
        self.size = size
        # How high the car park or stop each entry leaves from is (none: infinite), for those a peak's routes end at.
        start = rows[order]
        self.leaves = np.full(len(start), np.inf)
        inner = start < m
        self.leaves[inner] = np.where(catch[start[inner]] >= 0, TH_ELEV[np.maximum(catch[start[inner]], 0)], np.inf)
        self.local_global = R_EDGE[sel]  # a local way's number in the graph

    @staticmethod
    def zp(k):
        e, n = PEAKS[2][k], PEAKS[3][k]
        r, c = int(n // jut.CELL), int(e // jut.CELL)
        s = jut.SUMMIT
        if not (s <= r < jut.ROWS - s and s <= c < jut.COLS - s):
            return -np.inf
        return float(HEIGHTS[r - s:r + s + 1, c - s:c + s + 1].max()) * jut.GRID.scale

    def search(self, data, source, limit):
        from scipy.sparse import csr_matrix
        from scipy.sparse.csgraph import dijkstra
        graph = csr_matrix((data, self.cols, self.indptr), shape=(self.size, self.size))
        return dijkstra(graph, directed=True, indices=source, return_predecessors=True, limit=limit)

    def tree(self, dist, pred, top):
        """
        The routes the search found, each to the first car park or stop on
        its way down (at [top] or lower): (node, metres along
        the ways, as they count, its tree's parents and the way to each).
        """
        reached = np.flatnonzero(np.isfinite(dist))
        r = len(reached)
        pos = np.full(self.size, -1, np.int64)
        pos[reached] = np.arange(r)
        up = pred[reached]
        root = up < 0
        parent = np.where(root, np.arange(r), pos[np.maximum(up, 0)])
        # The way from each one's parent: its place in the graph's entries.
        way = np.zeros(r, np.int64)
        way[~root] = np.searchsorted(self.key, up[~root].astype(np.int64) * self.size + reached[~root])
        metres = np.where(root, 0.0, self.length[way])
        counts = np.where(root, 0.0, self.cost[way])
        node = np.where(reached < self.m, reached, 0)
        catch = np.where(reached < self.m, CATCH[self.nodes[node]], -1)
        valid = (catch >= 0) & (TH_ELEV[np.maximum(catch, 0)] <= top)
        # Up the tree, by doubling: how long, how much it counts, and whether one is past a car park or stop already.
        past = np.where(root, False, valid[parent])
        jump = parent.copy()
        while not root[jump].all():
            metres, counts, past = metres + metres[jump], counts + counts[jump], past | past[jump]
            jump = jump[jump]
        ends = np.flatnonzero(valid & ~past & ~root)
        return reached, parent, way, metres, counts, catch, ends

    def path(self, parent, way, at):
        """The graph entries from the summit down to [at] (a place in the tree), top first."""
        out = []
        while parent[at] != at:
            out.append(int(way[at]))
            at = parent[at]
        return out[::-1]

    def routes(self, place):
        """Peak self.peaks[place]'s routes up, as kept (see the module's notes), with their score, or None."""
        k = self.peaks[place]
        if not self.attached[k]:
            return None
        zp = self.zp(k)
        if not np.isfinite(zp) or zp <= 0:
            return None
        source = self.m + place
        top = zp - PEAK_CLIMB[k]  # the highest a car park or stop may be
        # Its routes end at the first one low enough for it, as if those of the cell's other peaks did not matter.
        base = np.where(self.leaves <= top, CLOSED, self.cost)
        data = base
        found, union = [], {}
        shortest = np.inf
        limit = None
        for round_ in range(1 + ALT_ROUNDS):
            if round_ == 0:
                for limit in LIMITS + ((1 + PREFER) * ROUTE_MOST,):
                    dist, pred = self.search(data, source, limit)
                    reached, parent, way, metres, counts, catch, ends = self.tree(dist, pred, top)
                    if len(ends):
                        break
                if not len(ends):
                    return None
                g = self.nodes[reached[ends]]
                least = float((counts[ends] + ACC_D[g]).min())
                ratio = direct(float((metres[ends] + ACC_D[g]).min()))
                wanted = min((1 + PREFER) * ratio * least, (1 + PREFER) * ROUTE_MOST)
                if wanted > limit:
                    limit = wanted
                    dist, pred = self.search(data, source, limit)
                    reached, parent, way, metres, counts, catch, ends = self.tree(dist, pred, top)
                limit = wanted
            else:
                on = np.zeros(len(self.local_global), bool)
                on[np.searchsorted(self.local_global, np.fromiter(union, np.int64, len(union)))] = True
                pen = (self.edge >= 0) & on[np.maximum(self.edge, 0)]
                data = np.where(pen, base * (1 + PENALTY), base)
                dist, pred = self.search(data, source, limit * (1 + PENALTY))
                reached, parent, way, metres, counts, catch, ends = self.tree(dist, pred, top)
            g = self.nodes[reached[ends]]
            total = metres[ends] + ACC_D[g]
            good = np.flatnonzero(total <= ROUTE_MOST)
            if not len(good):
                break
            shortest = min(shortest, float(total[good].min()))
            order = good[np.argsort((counts[ends] + ACC_D[g])[good], kind="stable")][:CANDIDATES]
            new = 0
            for j in order:
                if total[j] > direct(shortest) * shortest:
                    continue
                entries = self.path(parent, way, ends[j])
                route = self.route(entries, int(g[j]), int(catch[ends[j]]), float(total[j]))
                # As it counts unpenalised: the search's own, in the rounds after the first, are penalised.
                route["cost"] = route["tree_cost"] + float(ACC_D[g[j]])
                # Its own, short of its foot (FOOT, or FOOT_SHARE of a short one), as choose() measures it.
                length = route["length"]
                if found and own(route, union, length - min(FOOT, FOOT_SHARE * length)) < min(NEW_LEAST, OWN_SHARE * length):
                    continue
                # How walked it is: what of it is its own, not on those found before.
                route["heat"] = heat_of(route["levels"], set(union))
                here = [r["cost"] for r in found if same_place(r["th"], route["th"])]
                if here and route["cost"] > alt(route["heat"]) * min(here):
                    continue
                found.append(route)
                for e, length in route["ways"].items():
                    union[e] = max(union.get(e, 0.0), length)
                new += 1
            if not new:
                break
        return choose(found) if found else None

    def route(self, entries, end, th, total):
        """A route from its graph entries (top first) down to node [end], then on to car park or stop [th]."""
        ways, levels, joins, cost = {}, [], [], 0.0
        down = []  # (way, metres from the summit to its top, its metres), top first
        top = 0.0
        for i in entries:
            cost += self.cost[i]
            e = int(self.edge[i])
            if e <= -2:
                w, f, side, metres = self.joins[-2 - e]
                joins.append((w, f, side))
                ways[w] = ways.get(w, 0.0) + metres
                down.append((w, top, metres))
                top += metres
                continue
            g = int(self.local_global[e])
            metres = float(R_LEN[self.sel[e]])
            ways[g] = metres
            levels.append((g, metres, int(R_LEVEL[self.sel[e]])))
            down.append((g, top, metres))
            top += metres
        access = []
        node = end
        while ACC_PARENT[node] >= 0:
            access.append(int(ACC_EDGE[node]))
            node = int(ACC_PARENT[node])
        for w in access:
            ways[w] = max(ways.get(w, 0.0), float(LENGTH[w]))
        return {"ways": ways, "levels": levels, "joins": joins, "access": access, "th": th, "length": total,
                "tree_cost": cost, "down": down}


def choose(found, reasons=None):
    """
    Of the routes found (the first the best, the one that counts least),
    those kept, the main ways up, MOST_ROUTES at most: the best, then one
    after another the first of the rest that may be (allowed() says), in
    order: the direct ones (within DIRECT of the shortest) first, then up a
    small hill the longer ways round, the longest last (SHORT_DIRECT,
    BUSY_DIRECT); of each, the most walked first (by the heat of what of
    each is not on the best), then the least counting. But a second from a
    place waits while a more walked one from elsewhere may be kept, those
    from elsewhere as walked as it first (Pike of Blisco's from Great
    Langdale, before a second from Wrynose).
    [reasons], if given, gets why each not kept is not, by its id() (for
    tuning).
    """
    shortest = min(route["length"] for route in found)
    best = found[0]
    best["heat"] = heat_of(best["levels"], set())
    kept, union, lines = [best], dict(best["ways"]), [route_lines_m(best)]
    reasons = {} if reasons is None else reasons

    def reach(r):
        """0 for a direct route, 1 for a longer way round, 2 for the longest (up a small hill)."""
        return (r["length"] > DIRECT * shortest) + (r["length"] > SHORT_DIRECT * shortest)

    walked = {id(r): heat_of(r["levels"], set(best["ways"])) for r in found[1:]}
    rest = sorted(found[1:], key=lambda r: (reach(r), -walked[id(r)], r["cost"]))

    def allowed(route):
        """(its heat, whether a second from its place) if [route] may be kept beside those kept; else why not."""
        length = route["length"]
        if length > direct(shortest) * shortest:
            return f"{length / shortest:.2f} times the shortest"
        # Another way up: OWN_SHARE of it further than OWN_APART from those kept, short of its foot.
        mine = apart(route, lines, length - min(FOOT, FOOT_SHARE * length))
        if mine < OWN_SHARE * length:
            return f"{mine / length:.2f} its own"
        heat = heat_of(route["levels"], set(union))
        here = [r["cost"] for r in kept if same_place(r["th"], route["th"])]
        if here:
            # A second from a place: as direct as the one from there (ALT, ALT_POPULAR), within DIRECT, and more its own.
            if len(here) >= PLACE_MOST:
                return "PLACE_MOST from its place"
            if route["cost"] > alt(heat) * min(here):
                return f"{route['cost'] / min(here):.2f} times as much as from its place"
            if reach(route):
                return "a second from its place, a long way round"
            if mine < OWN_PLACE * length:
                return f"a second from its place, {mine / length:.2f} its own"
        # As walked as the best (SIMILAR) or popular; a long way round, popular, the longest busy.
        if heat < POPULAR and heat < SIMILAR * best["heat"]:
            return f"heat {heat}"
        if heat < (0, POPULAR, BUSY)[reach(route)]:
            return f"a long way round, heat {heat}"
        return heat, bool(here)

    while rest and len(kept) < MOST_ROUTES:
        pick = None
        while rest:
            verdict = allowed(rest[0])
            if isinstance(verdict, str):
                reasons[id(rest.pop(0))] = verdict
                continue
            pick = 0, verdict
            break
        if pick is None:
            break
        if pick[1][1]:
            # A second from its place, while a more walked one from elsewhere may be kept: the first from elsewhere as
            # walked as it, in order, first.
            least = walked[id(rest[0])]
            elsewhere = []
            for j in range(1, len(rest)):
                if walked[id(rest[j])] >= least:
                    other = allowed(rest[j])
                    if not isinstance(other, str) and not other[1]:
                        elsewhere.append((j, other))
                        if walked[id(rest[j])] > least:
                            pick = elsewhere[0]
                            break
        route = rest.pop(pick[0])
        route["heat"] = pick[1][0]
        kept.append(route)
        for e, length in route["ways"].items():
            union[e] = max(union.get(e, 0.0), length)
        lines.append(route_lines_m(route))
    for route in rest:
        reasons[id(route)] = "MOST_ROUTES"
    return kept


def route_lines_m(route):
    """A route's lines (route_lines()), in metres (jut.local()), as one geometry: an empty one for a route with
    nothing to draw (none should be: route_lines() draws a summit's way whole where the route walks all of it)."""
    parts = [np.column_stack(jut.local(xy[:, 0], xy[:, 1])) for xy in route_lines(route) if len(xy) >= 2]
    if not parts:
        return shapely.from_wkt("MULTILINESTRING EMPTY")
    return shapely.multilinestrings([shapely.linestrings(xy) for xy in parts])


def apart(route, lines, above):
    """How much of a route's first [above] metres from the summit is further than OWN_APART from all [lines] (the
    routes kept, route_lines_m()), measured every OWN_STEP along it."""
    kept = shapely.union_all(lines) if len(lines) > 1 else lines[0]
    shapely.prepare(kept)
    joins = {w: (f, side) for w, f, side in route["joins"]}
    points, weights = [], []
    for w, top, metres in route["down"]:
        if top >= above:
            break
        if metres <= 0:
            continue
        xy = line_of(w)
        line = shapely.linestrings(np.column_stack(jut.local(xy[:, 0], xy[:, 1])))
        if w in joins:
            # A summit's way: from where the route joins it.
            f, side = joins.pop(w)
            line = substring(line, f, 1.0 if side else 0.0, normalized=True)
        if line.is_empty or line.length <= 0:
            continue
        span = min(metres, above - top)
        steps = max(1, int(math.ceil(span / OWN_STEP)))
        along = (np.arange(steps) + 0.5) / steps * span * min(1.0, line.length / metres)
        points.append(np.asarray(shapely.line_interpolate_point(line, along), object))
        weights.append(np.full(steps, span / steps))
    if not points:
        return 0.0
    points, weights = np.concatenate(points), np.concatenate(weights)
    far = ~shapely.dwithin(points, kept, OWN_APART)
    return float(weights[far].sum())


def own(route, union, above):
    """How much of a route is on none of the ways in [union], of its first [above] metres from the summit."""
    out = 0.0
    for w, top, metres in route["down"]:
        if top >= above:
            break
        if w not in union:
            out += min(metres, above - top)
    return out


def direct(shortest):
    """How many times as long as the shortest route found (metres) another may be, at most: BUSY_DIRECT where that
    is under SHORT (popular ones alone beyond DIRECT, the busiest beyond SHORT_DIRECT: choose()), else DIRECT."""
    return BUSY_DIRECT if shortest < SHORT else DIRECT


def alt(heat):
    """How many times as much as the best from its place another route from there may count: ALT, or ALT_POPULAR
    for a popular one (by its [heat])."""
    return ALT_POPULAR if heat >= POPULAR else ALT


def heat_of(levels, leave_out):
    """The heat half of a route's ways have at least, by length, those in [leave_out] left out (all, if that is all)."""
    rows = [(length, level) for g, length, level in levels if g not in leave_out] or [(l, h) for _, l, h in levels]
    if not rows:
        return 0
    rows.sort(key=lambda row: -row[1])
    half, run = sum(length for length, _ in rows) / 2, 0.0
    for length, level in rows:
        run += length
        if run >= half:
            return level
    return rows[-1][1]


# --- The score ---------------------------------------------------------------------

def cells_of(lines):
    """The height grid's cells lines (each an array of longitude, latitude) cross: rows and columns, each once."""
    rows, cols = [], []
    for xy in lines:
        if len(xy) < 2:
            continue
        e, n = jut.local(xy[:, 0], xy[:, 1])
        de, dn = np.diff(e), np.diff(n)
        steps = np.ceil(np.hypot(de, dn) / (jut.CELL / 2)).astype(np.int64) + 1
        seg = np.repeat(np.arange(len(de)), steps)
        f = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps)) / np.repeat(np.maximum(steps - 1, 1), steps)
        cols.append(((e[seg] + f * de[seg]) // jut.CELL).astype(np.int64))
        rows.append(((n[seg] + f * dn[seg]) // jut.CELL).astype(np.int64))
    if not rows:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    rows, cols = np.concatenate(rows), np.concatenate(cols)
    key = np.unique(rows * jut.COLS + cols)
    return key // jut.COLS, key % jut.COLS


def walked_whole(route):
    """The summit's ways a route walks all of, as well as from where it joins them: on from a car park or stop along
    the whole way (Cnoc Torla's summit is at the very end of its way, joined there with none of it; its route is the
    rest of that way, to a bus stop). Drawn whole, not from the join. Known by the metres the route has of the way:
    a way walked whole has all of its length (route() puts in LENGTH for it)."""
    return {w for w, _, _ in route["joins"] if route["ways"].get(w, 0.0) >= 0.999 * float(LENGTH[w])}


def route_lines(route):
    """A route's lines: its ways, the summit's only from where it is joined, unless the route walks all of it."""
    lines = []
    whole = walked_whole(route)
    for w, f, side in route["joins"]:
        if w in whole:
            continue
        xy = line_of(w)
        part = substring(shapely.linestrings(xy), f, 1.0 if side else 0.0, normalized=True)
        if not part.is_empty and part.geom_type == "LineString":
            lines.append(np.asarray(part.coords))
    joined = {w for w, _, _ in route["joins"]} - whole
    for w in route["ways"]:
        if w not in joined:
            lines.append(line_of(w))
    return lines


def score(peak, routes):
    """jut.py's score for the summit of [peak] from the cells the [routes] cross: as jut.search() has it, or None."""
    e, n = PEAKS[2][peak], PEAKS[3][peak]
    zp = Cell.zp(peak)
    r, c = int(n // jut.CELL), int(e // jut.CELL)
    w = jut.REACH // jut.CELL
    r0, c0 = max(r - w, 0), max(c - w, 0)
    r1, c1 = min(r + w + 1, jut.ROWS), min(c + w + 1, jut.COLS)
    z = np.asarray(HEIGHTS[r0:r1, c0:c1], dtype=np.float32) * jut.GRID.scale
    rr, cc = cells_of([xy for route in routes for xy in route_lines(route)])
    inside = (rr >= r0) & (rr < r1) & (cc >= c0) & (cc < c1)
    rr, cc = rr[inside] - r0, cc[inside] - c0
    if not len(rr):
        return None
    found = jut.search(z, r0, c0, rr, cc, z[rr, cc].astype(np.float64), e, n, zp)
    return found if found is not None and found[0] >= 0.5 else None


def work(peaks):
    """Some peaks near each other: each one's (peak, score, routes), routes as their ways and summit joins only."""
    cell = Cell(np.asarray(peaks))
    out = []
    for place, k in enumerate(cell.peaks):
        try:
            routes = cell.routes(place)
        except Exception as e:
            # One peak's routes not worked out: that peak goes without an approach score, and the rest carry on,
            # rather than the whole area's build stopping hours in.
            print(f"    the peak at {PEAKS[1][k]:.5f}, {PEAKS[0][k]:.5f}: no approach score, its routes could not be "
                  f"worked out ({type(e).__name__}: {e}); the rest carry on", flush=True)
            continue
        if not routes:
            continue
        found = score(k, routes)
        if found is None:
            continue
        out.append((int(k), found, [{key: route[key] for key in ("ways", "joins", "th", "length", "heat")}
                                    for route in routes]))
    return out


# --- Inputs and outputs ----------------------------------------------------------

def read_peaks(jut_dir):
    """jut.py's peaks scored from the paths, from its jut.tsv: one dict each."""
    with open(os.path.join(jut_dir, "jut.tsv")) as f:
        return [row for row in csv.DictReader(f, delimiter="\t") if row["kind"] == "path"]


def write(out, peaks, results, rank, close, kinds):
    """The shapefiles and approach.tsv: results, (peak, score, routes) each; rank and close, each one's."""
    summits = shapefile.Writer(os.path.join(out, "approach-summits"), shapeType=shapefile.POINT)
    lines = shapefile.Writer(os.path.join(out, "approach-lines"), shapeType=shapefile.POLYLINE)
    ends = shapefile.Writer(os.path.join(out, "approach-bases"), shapeType=shapefile.POINT)
    paths = shapefile.Writer(os.path.join(out, "approach-routes"), shapeType=shapefile.POLYLINE)
    for w in (summits, lines, ends, paths):
        w.field("kind", "C", size=8)
    summits.field("score", "N", size=6)
    summits.field("rank", "N", size=1)
    summits.field("close", "N", size=1)
    summits.field("name", "C", size=254)
    summits.field("ele", "N", size=5)
    summits.field("county", "C", size=100)
    summits.field("country", "C", size=20)
    summits.field("peak", "N", size=18)
    for w in (lines, ends):
        w.field("peak_score", "N", size=6)
    paths.field("route", "N", size=1)
    paths.field("peak", "N", size=18)
    rows = []
    count = 0
    for (k, found, routes), r, c in zip(results, rank, close):
        p = peaks[k]
        lon, lat = float(p["lon"]), float(p["lat"])
        s, j, steep, angle, h, d, qe, qn, zp = found
        blon, blat = (float(v) for v in jut.wgs(qe, qn))
        ele = p["ele"] if p["ele"] != "" else p["summit_m"]
        summits.point(round(lon, 7), round(lat, 7))
        summits.record(KIND, round(s), int(r), int(c), p["name"], int(float(ele)), p["county"], p["country"],
                       int(p["osm_id"]))
        lines.line([[[round(lon, 7), round(lat, 7)], [round(blon, 7), round(blat, 7)]]])
        lines.record(KIND, round(s))
        ends.point(round(blon, 7), round(blat, 7))
        ends.record(KIND, round(s))
        # Its routes, for the app to show when its score is tapped: each way once, joined up where they meet end
        # to end; a summit's way from where it is joined, unless a route walks all of it (walked_whole()).
        every, stubs = set(), []
        for route in routes:
            joined = {w for w, _, _ in route["joins"]} - walked_whole(route)
            every.update(w for w in route["ways"] if w not in joined)
            stubs += route["joins"]
        pieces = [shapely.linestrings(line_of(w)) for w in sorted(every)]
        for w, f, side in stubs:
            if w not in every:
                pieces.append(substring(shapely.linestrings(line_of(w)), f, 1.0 if side else 0.0, normalized=True))
        pieces = [piece for piece in pieces if not piece.is_empty and piece.length > 0]
        merged = shapely.get_parts(shapely.line_merge(shapely.multilinestrings(pieces))) if pieces else []
        for line in merged:
            paths.line([[[round(x, 7), round(y, 7)] for x, y in line.coords]])
            paths.record(KIND, 1, int(p["osm_id"]))
        count += len(merged)
        described = "; ".join(f"{kinds[route['th']]} {route['length'] / 1000:.1f} km, heat {route['heat']}"
                              for route in sorted(routes, key=lambda route: route["length"]))
        rows.append((KIND, p["name"], p["osm_id"], p["county"], p["country"], int(r), int(c), round(s), p["score"],
                     len(routes), described, round(j), round(steep, 1), round(angle, 1), round(h), round(d), round(zp),
                     p["ele"], round(lat, 6), round(lon, 6), round(blat, 6), round(blon, 6)))
    for w in (summits, lines, ends, paths):
        w.close()
    prj = pyproj.CRS.from_epsg(4326).to_wkt(pyproj.enums.WktVersion.WKT1_ESRI)
    for stem in ("approach-summits", "approach-lines", "approach-bases", "approach-routes"):
        with open(os.path.join(out, stem + ".prj"), "w") as f:
            f.write(prj)
        with open(os.path.join(out, stem + ".cpg"), "w") as f:
            f.write("UTF-8")
    rows.sort(key=lambda row: -row[7])
    with open(os.path.join(out, "approach.tsv"), "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(("kind", "name", "osm_id", "county", "country", "rank", "close", "score", "path_score", "routes",
                    "the routes", "jut", "steepness", "angle", "height_m", "distance_m", "summit_m", "ele", "lat", "lon",
                    "base_lat", "base_lon"))
        w.writerows(rows)
    return rows, count


def use_ways(ways_path, t):
    """Reads the ways walked enough for a route (walked_enough()) into the module's globals, with each one's cost,
    where it is and its box."""
    global R_EDGE, R_COST, R_LEN, R_LEVEL, R_E, R_N, R_BOX
    if not os.path.exists(ways_path):
        print(f"    no {ways_path} (no Strava tiles here): no approach scores")
        R_EDGE = np.zeros(0, np.int64)
        levels = np.zeros(0, np.int32)
    else:
        R_EDGE, levels = walked_enough(ways_path)
    R_LEVEL = levels
    R_LEN = LENGTH[R_EDGE]
    R_COST = R_LEN * factor(levels)
    R_E, R_N = NODE_E[U[R_EDGE]], NODE_N[U[R_EDGE]]
    starts, stops_ = GEOM[R_EDGE], GEOM[R_EDGE + 1]
    if len(R_EDGE):
        idx = np.repeat(starts - np.r_[0, np.cumsum(stops_ - starts)[:-1]], stops_ - starts) + np.arange((stops_ - starts).sum())
        first = np.r_[0, np.cumsum(stops_ - starts)[:-1]]
        lo, la = LON[idx], LAT[idx]
        R_BOX = np.column_stack([np.minimum.reduceat(lo, first), np.minimum.reduceat(la, first),
                                 np.maximum.reduceat(lo, first), np.maximum.reduceat(la, first)])
        del idx, lo, la
    else:
        R_BOX = np.zeros((0, 4), np.int32)
    print(f"    {len(R_EDGE)} ways walked enough for a route ({time.time() - t:.0f}s)", flush=True)


def load(heights_path, walking_path, driving_path, ways_path, parks_path, stops_path, out, t):
    """Reads what the workers share into the module's globals: the peaks (jut.tsv's rows, returned), the walking
    graph, the ways walked enough, the car parks and stops and the ways within ACCESS of them."""
    global U, V, LENGTH, GEOM, LAT, LON, NODE_E, NODE_N
    global CATCH, ACC_D, ACC_PARENT, ACC_EDGE, TH_ELEV, TH_KIND, TH_E, TH_N, PEAKS, PEAK_CLIMB, HEIGHTS
    jut.use(Grid.of(heights_path))
    HEIGHTS = np.load(heights_path, mmap_mode="r")
    for stem in ("approach-summits", "approach-lines", "approach-bases", "approach-routes"):
        for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qix"):
            if os.path.exists(os.path.join(out, stem + ext)):
                os.remove(os.path.join(out, stem + ext))
    peaks = read_peaks(out)
    lon = np.array([float(p["lon"]) for p in peaks])
    lat = np.array([float(p["lat"]) for p in peaks])
    e, n = jut.local(lon, lat)
    PEAKS = (lon, lat, np.asarray(e, float), np.asarray(n, float))
    height = np.array([float(p["height_m"]) if p.get("height_m") else np.inf for p in peaks])
    PEAK_CLIMB = np.minimum(CLIMB_LEAST, CLIMB_SHARE * height)
    print(f"    {len(peaks)} peaks with a score from the paths (jut.tsv)", flush=True)

    with np.load(walking_path) as g:
        U, V, LENGTH = g["u"].astype(np.int64), g["v"].astype(np.int64), np.maximum(g["length"].astype(np.float64), 0.01)
        GEOM, LAT, LON = g["geom"], g["lat"], g["lon"]
        node_lon, node_lat = g["node_lon"] / 1e7, g["node_lat"] / 1e7
    nodes = len(node_lon)
    NODE_E, NODE_N = (np.asarray(v, np.float64) for v in jut.local(node_lon, node_lat))
    del node_lon, node_lat
    print(f"    the walking graph: {len(U)} ways, {nodes} nodes ({time.time() - t:.0f}s)", flush=True)

    use_ways(ways_path, t)

    th_lon, th_lat, TH_KIND = read_trailheads(parks_path, stops_path, driving_path)
    th_e, th_n = (np.asarray(v, np.float64) for v in jut.local(th_lon, th_lat))
    TH_E, TH_N = th_e, th_n
    r = np.clip((th_n // jut.CELL).astype(np.int64), 0, jut.ROWS - 1)
    c = np.clip((th_e // jut.CELL).astype(np.int64), 0, jut.COLS - 1)
    TH_ELEV = np.asarray(HEIGHTS[r, c], np.float64) * jut.GRID.scale if len(r) else np.zeros(0)
    print(f"    {len(th_lon)} car parks and stops: " + ", ".join(
        f"{int((TH_KIND == k).sum())} {k}" for k in ("car park", "bus", "rail", "ferry")), flush=True)
    if len(th_e):
        CATCH, ACC_D, ACC_PARENT, ACC_EDGE, _ = catchments(nodes, th_e, th_n)
    else:
        CATCH, ACC_D = np.full(nodes, -1, np.int32), np.full(nodes, np.inf, np.float32)
        ACC_PARENT, ACC_EDGE = np.full(nodes, -1, np.int32), np.full(nodes, -1, np.int64)
    return peaks


def main():
    area, heights_path, walking_path, driving_path, ways_path, parks_path, stops_path, out = sys.argv[1:9]
    t = time.time()
    peaks = load(heights_path, walking_path, driving_path, ways_path, parks_path, stops_path, out, t)

    # The peaks with a way walked enough by the summit, a part of the area at a time.
    groups = {}
    for k in range(len(peaks)):
        groups.setdefault((int(PEAKS[2][k] // CELL_M), int(PEAKS[3][k] // CELL_M)), []).append(k)
    # None without ways walked enough (no Strava tiles here) or anywhere a route could end.
    jobs = list(groups.values()) if len(R_EDGE) and (CATCH >= 0).any() else []
    results = []
    began = time.time()
    workers = max(1, (os.cpu_count() or 2) - 2)
    print(f"    the routes up {len(peaks)} peaks, {len(jobs)} parts of the area, {workers} at a time", flush=True)
    with get_context("fork").Pool(workers) as pool:
        for done, found in enumerate(pool.imap_unordered(work, jobs, chunksize=1) if jobs else [], 1):
            results += found
            if done % 50 == 0 or done == len(jobs):
                print(f"    {done}/{len(jobs)} parts, {len(results)} approach scores so far, {left(began, done, len(jobs))}",
                      flush=True)

    # Ranked as jut.py ranks: by county, as jut.tsv names them.
    results.sort(key=lambda result: result[0])
    names = {}
    county = np.array([names.setdefault((peaks[k]["country"], peaks[k]["county"]), len(names))
                       if peaks[k]["county"] else -1 for k, _, _ in results], dtype=np.int64)
    where = np.column_stack([PEAKS[2][[k for k, _, _ in results]], PEAKS[3][[k for k, _, _ in results]]]) \
        if results else np.zeros((0, 2))
    scores = np.array([found[0] for _, found, _ in results])
    rank, close = jut.ranks(where, scores, county) if results else ([], [])
    rows, count = write(out, peaks, results, rank, close, TH_KIND)
    higher = sum(1 for row in rows if row[7] > int(row[8]))
    print(f"approach: {len(rows)} approach scores (of {len(peaks)} peaks scored from the paths), {count} route lines"
          + (f"; {higher} above their path score (should be none)" if higher else "")
          + ("; highest: " + ", ".join(f"{row[1]} {row[7]}" for row in rows[:5]) if rows
             else " (none here: no Strava tiles, or no car park or stop a popular way up reaches; expected for some areas)"))
    print(f"approach: done in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
