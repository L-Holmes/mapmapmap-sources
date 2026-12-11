#!/usr/bin/env python3
"""
How far each car park is from the nearest path a walk would use, for the
app to show only those a walk might start from: not the supermarket's, the
station's or the multi-storey in town.

    parking.py <area> <osm.pbf> <out.tsv> <parks.tsv> <sights.tsv> <land.npz> <stops.tsv>

A path a walk would use is a path, footway, bridleway, track, steps or
cycleway that walkers may use (as the walking graph has it, graph.py),
not a pavement or a crossing, and away from the town: unpaved (grass,
dirt, gravel and the like), a track or a bridleway, a right of way that
is a bridleway or a byway, graded for hill walking or faint; or, whatever
it is made of, outside built-up land (landuse residential, commercial,
retail, industrial and the like), in a park, a wood, a nature reserve,
a common or open country, or along a canal (its towpath). A paved path
between houses is not one.

Where each piece of a path is, is read off a 50 m grid of what the land
is, over the area's height grid's ground (pipeline/areas.py): built-up, green (which wins over built-up: a park among houses is a
park), and within 75 m of a canal (which wins over both). Paths are read
every 25 m, so a distance is good to that.

<out.tsv>: each car park (amenity=parking), as its OpenStreetMap type and
id ("n123", "w456", "r789"), and the metres from it (a node; for one
mapped as an area, the middle of its outline) to the nearest point of
such a path, rounded to 10, at most MOST. pipeline/hiking/Hiking.java puts
it on each car park as "path_m".

<parks.tsv>: each car park a walk might start from, for pipeline/walked.py:
its key, longitude, latitude, spaces (as Hiking.java has them: mapped, or
worked out from its area; blank for neither) and metres to such a path.
That is, a car park Hiking.java draws (not closed to the public, not a
garage) that is not for customers only.

<sights.tsv>: what a walk out and back goes to see, for pipeline/walked.py:
a kind, longitude and latitude a row. A summit (natural=peak or volcano,
named: a bump with no name is seldom what a walk is for), a waterfall, a
viewpoint, a cave's mouth, a rock arch or a castle, as its point (for one
mapped as an area, a point every SHORE metres round its outline); and a
lake, tarn or reservoir of at least LAKE m², a point every SHORE metres
round its shore (reached from anywhere along it).

<land.npz>: what pipeline/walked.py tells the town from by, to leave the
paths in it out of the lines off the roads (the map's grey, not its green):
- the land's outlines (holes after the outline they are in): "ring_kind"
  TOWN for built-up land (cover(): homes, shops, works, schools, railways
  and the like, as the map draws grey, but not a quarry) or OPEN for land
  the map draws over it, that keeps a path out of the town (a park, a
  wood, grass, fields, a cemetery, a common: as the map draws green, and
  farmland), HOLE added for a hole; "ring_start" where each ring's points
  start in "ring_lon" and "ring_lat" (degrees × 1e7), and one more, the
  end; "ring_box" each ring's west, south, east and north, likewise.
- the buildings (closed ways only: a building mapped as a relation, one in
  a thousand, is left out), as "bld_lon", "bld_lat" (the middle of the
  outline, degrees × 1e7) and "bld_m2", their area.
- the ways that are in the town whatever the land round them (street()):
  pavements, crossings, pedestrian streets, passages under buildings and
  the like, as "street_start", "street_lon", "street_lat" and
  "street_box", as the rings are.

<stops.tsv>: where a walk up a hill might start from by bus, train or
ferry, as a car park, for pipeline/approach.py: a kind ("bus", "rail" or
"ferry"), longitude and latitude a row. A bus stop (highway=bus_stop); a
railway station or halt that is in use and not a funicular's; a ferry
terminal. Mapped as points only, as nearly all are.
"""
import math
import os
import re
import sys
import time
from array import array

import numpy as np
import pyproj

sys.path.insert(0, os.path.dirname(__file__))
from areas import AREAS  # noqa: E402
from graph import factor  # noqa: E402

CELL = 50
EVERY = 25  # metres between the points a path is read at
MOST = 5000
TOWN, GREEN, CANAL = 1, 2, 3
# As Hiking.java has them: car parks the public may not use, garages, and what a space takes by the kind of car park.
CLOSED = {"private", "no", "residents", "staff", "employees", "permit", "delivery", "disabled", "emergency", "military",
          "agricultural", "forestry"}
GARAGES = {"garage_boxes", "garages", "garage", "carports", "sheds"}
STREET = {"street_side", "lane", "on_kerb", "half_on_kerb", "shoulder"}
COUNT = re.compile(r"\s*(?:~|c\.|ca\.|approx\.?)?\s*(\d+).*")
PATHS = {"path", "footway", "bridleway", "track", "steps", "cycleway"}
PAVEMENTS = {"sidewalk", "crossing", "traffic_island", "access_aisle"}
LAKE = 10_000  # m²: the least a lake is, for sights.tsv
SHORE = 50  # metres between the points of a lake's shore or a sight's outline, for sights.tsv
LAKES = {"lake", "reservoir", "lagoon", "oxbow", "pond", "loch", "tarn"}
UNPAVED = {"unpaved", "ground", "dirt", "earth", "grass", "gravel", "fine_gravel", "compacted", "mud", "sand",
           "woodchips", "pebblestone", "rock", "stone", "grass_paver", "shells", "clay", "soil"}
OFF_ROAD = {"public_bridleway", "restricted_byway", "byway_open_to_all_traffic", "public_byway", "byway"}
BUILT_UP = {"residential", "commercial", "retail", "industrial", "garages", "construction", "railway", "education",
            "institutional", "depot", "port"}
GREEN_LEISURE = {"park", "nature_reserve", "common"}
GREEN_LANDUSE = {"forest", "recreation_ground", "village_green", "meadow"}
GREEN_NATURAL = {"wood", "heath", "moor", "scrub", "grassland", "fell", "wetland", "beach", "sand", "bare_rock"}
# For land.npz (cover()): the town, as the map draws it grey (and schools, hospitals and the like, which it does not
# draw: they are the town too); and the land drawn over it that keeps a path out of the town, as the map draws it
# green, and farmland. A stadium is the town, a quarry neither, water neither (a towpath is as the land beside it).
OPEN, HOLE = 2, 4  # TOWN is 1, as for the car parks' grid
TOWN_LANDUSE = BUILT_UP | {"brownfield", "religious", "civic_admin", "fairground"}
TOWN_AMENITY = {"school", "university", "college", "hospital", "kindergarten", "prison", "bus_station"}
OPEN_LANDUSE = {"forest", "recreation_ground", "village_green", "meadow", "farmland", "farmyard", "grass", "allotments",
                "orchard", "vineyard", "cemetery", "plant_nursery", "greenfield", "conservation", "flowerbed"}
OPEN_LEISURE = {"park", "nature_reserve", "common", "golf_course", "pitch", "playground", "dog_park"}
OPEN_NATURAL = GREEN_NATURAL | {"scree", "shingle", "dune", "bog", "marsh"}
# Ways in the town whatever the land round them (street()).
STREET_HIGHWAY = {"pedestrian", "corridor", "platform", "elevator"}
STREET_COVERED = {"yes", "arcade", "colonnade"}


def walk_path(tags):
    """Whether a way is a path walkers may use; and if so, whether what it is says it is away from the town."""
    highway = tags.get("highway")
    if highway not in PATHS or tags.get("footway") in PAVEMENTS or factor(tags) is None:
        return None
    return (tags.get("surface") in UNPAVED or highway in ("track", "bridleway") or tags.get("designation") in OFF_ROAD
            or "sac_scale" in tags or "trail_visibility" in tags or tags.get("towpath") == "yes")


def count(value):
    """A count as mapped ("40", "~40", "c. 40", "1000+"), as Hiking.java's count() reads it; None if none."""
    m = COUNT.fullmatch(value or "")
    if not m or len(m.group(1)) > 6 or int(m.group(1)) == 0:
        return None
    return int(m.group(1))


def spaces(tags, area):
    """
    A car park a walk might start from: its spaces as Hiking.java works them
    out (mapped, else from its area in m², if it has one), 0 for not known;
    or None for one that is closed, a garage, or for customers only.
    """
    kind = tags.get("parking", "surface")
    if tags.get("access", "") in CLOSED or kind in GARAGES or tags.get("access") == "customers":
        return None
    n = count(tags.get("capacity"))
    if n is None and area:
        levels = count(tags.get("parking:levels") or tags.get("building:levels"))
        per = 14 if kind in STREET else (26 / levels if levels else 6) if kind == "multi-storey" \
            else (26 / levels if levels else 12) if kind == "underground" else 24
        n = max(1, round(area / per))
    return n or 0


def area_m2(ring):
    """A ring's area, lon/lat, in square metres, near enough for a car park."""
    k = np.cos(np.radians(ring[:, 1].mean()))
    x, y = ring[:, 0] * 111_320 * k, ring[:, 1] * 110_574
    return abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2


def land(tags):
    """What an area says of the land: TOWN, GREEN, or None."""
    if tags.get("leisure") in GREEN_LEISURE or tags.get("landuse") in GREEN_LANDUSE \
            or tags.get("natural") in GREEN_NATURAL:
        return GREEN
    if tags.get("landuse") in BUILT_UP:
        return TOWN
    return None


def cover(tags):
    """What an area says of the land, for land.npz: TOWN, OPEN (which wins over the town), or None."""
    landuse, leisure = tags.get("landuse"), tags.get("leisure")
    if landuse in OPEN_LANDUSE or leisure in OPEN_LEISURE or tags.get("natural") in OPEN_NATURAL \
            or tags.get("amenity") == "grave_yard":
        return OPEN
    if leisure == "garden":
        # A public garden; not the gardens of houses, which some map one by one, a street of them all "green".
        private = tags.get("access") in ("private", "no") or tags.get("garden:type") in ("residential", "private")
        return OPEN if "name" in tags and not private else None
    if landuse in TOWN_LANDUSE or tags.get("amenity") in TOWN_AMENITY:
        return TOWN
    return None


def street(tags):
    """Whether a way is in the town whatever the land round it: a pavement, a crossing, a pedestrian street, a
    passage under a building, a corridor, a platform."""
    return (tags.get("highway") in STREET_HIGHWAY or tags.get("footway") in PAVEMENTS or tags.get("path") in PAVEMENTS
            or tags.get("tunnel") == "building_passage" or tags.get("covered") in STREET_COVERED
            or tags.get("indoor") in ("yes", "corridor"))


class Shapes:
    """Rings or lines, as land.npz has them: points as degrees × 1e7, where each starts, each one's box and kind."""

    def __init__(self):
        self.lon, self.lat, self.start, self.kind = array("i"), array("i"), array("q", [0]), array("B")

    def add(self, refs, kind=0):
        """A ring or line of node references (x, y: degrees × 1e7); False if a node has no location."""
        n = len(self.lon)
        try:
            for r in refs:
                self.lon.append(r.x)
                self.lat.append(r.y)
        except osmium_error():
            del self.lon[n:], self.lat[n:]
            return False
        self.start.append(len(self.lon))
        self.kind.append(kind)
        return True

    def arrays(self, name):
        start = np.frombuffer(self.start, np.int64)
        lon, lat = np.frombuffer(self.lon, np.int32), np.frombuffer(self.lat, np.int32)
        box = np.zeros((len(start) - 1, 4), np.int32)
        if len(start) > 1 and len(lon):
            box[:, 0] = np.minimum.reduceat(lon, start[:-1])
            box[:, 1] = np.minimum.reduceat(lat, start[:-1])
            box[:, 2] = np.maximum.reduceat(lon, start[:-1])
            box[:, 3] = np.maximum.reduceat(lat, start[:-1])
        out = {f"{name}_start": start, f"{name}_lon": lon, f"{name}_lat": lat, f"{name}_box": box}
        if name == "ring":
            out["ring_kind"] = np.frombuffer(self.kind, np.uint8)
        return out


def osmium_error():
    """osmium's error for a node with no location (evaluated only when something is raised: osmium is imported late)."""
    import osmium
    return osmium.InvalidLocationError


def building(nodes):
    """A closed way's middle (degrees × 1e7) and area (m²), from its node references; None without locations."""
    try:
        xs = [n.x for n in nodes]
        ys = [n.y for n in nodes]
    except osmium_error():
        return None
    if len(xs) < 4:
        return None
    k = math.cos(math.radians(ys[0] / 1e7)) * 111_320 / 1e7
    twice = 0
    for i in range(len(xs) - 1):
        twice += (xs[i] - xs[0]) * (ys[i + 1] - ys[0]) - (xs[i + 1] - xs[0]) * (ys[i] - ys[0])
    m = len(xs) - 1
    return sum(xs[:m]) // m, sum(ys[:m]) // m, abs(twice) / 2 * k * 110_574 / 1e7


def sight(tags):
    """What a walk out and back might go to see, as sights.tsv has it: its kind, or None."""
    natural = tags.get("natural")
    if natural in ("peak", "volcano"):
        return "summit" if "name" in tags else None
    if natural == "waterfall" or tags.get("waterway") == "waterfall":
        return "waterfall"
    if tags.get("tourism") == "viewpoint":
        return "viewpoint"
    if natural == "cave_entrance":
        return "cave"
    if natural == "arch":
        return "arch"
    if tags.get("historic") == "castle":
        return "castle"
    return None


def stop(tags):
    """Where a walk might start from by bus, train or ferry, as stops.tsv has it: its kind, or None."""
    if tags.get("highway") == "bus_stop":
        return "bus"
    if tags.get("railway") in ("station", "halt") and tags.get("station") not in ("funicular", "subway", "miniature") \
            and tags.get("usage") != "tourism_miniature":
        return "rail"
    if tags.get("amenity") == "ferry_terminal":
        return "ferry"
    return None


def lake(tags):
    """Whether an area is still water a walk might go to: a lake, tarn or reservoir (of any size)."""
    if tags.get("landuse") == "reservoir":
        return True
    return tags.get("natural") == "water" and tags.get("water", "lake") in LAKES


def round_ring(ring):
    """Points every SHORE metres round a ring, lon/lat, its corners among them."""
    k = np.cos(np.radians(ring[:, 1].mean()))
    d = np.diff(ring, axis=0)
    steps = np.maximum(1, (np.hypot(d[:, 0] * 111_320 * k, d[:, 1] * 110_574) // SHORE).astype(np.int64))
    seg = np.repeat(np.arange(len(d)), steps)
    f = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps) + 1) / np.repeat(steps, steps)
    return np.concatenate([ring[:1], ring[seg] + f[:, None] * d[seg]])


def read(pbf):
    """
    One read of the OpenStreetMap data: the paths walkers may use, as
    (lon, lat arrays, away from the town by what it is); the canals' lines;
    built-up and green areas' outlines, with holes, as (kind, outer, holes);
    the car parks, as (key, lon, lat, spaces), spaces as spaces() has them;
    the sights, as (kind, lon, lat), as sights.tsv has them; land.npz's
    arrays; and the stops, (kind, lon, lat), as stops.tsv has them.
    """
    import osmium
    paths, canals, areas, parks, sights, stops = [], [], [], [], [], []
    rings, streets = Shapes(), Shapes()
    bld_lon, bld_lat, bld_m2 = array("i"), array("i"), array("f")
    t, seen = time.time(), 0
    keys = ("amenity", "landuse", "leisure", "natural", "tourism", "historic")
    fp = (osmium.FileProcessor(pbf)
          .with_areas(osmium.filter.KeyFilter(*keys))
          .with_filter(osmium.filter.KeyFilter("highway", "waterway", "building", "railway", *keys)))
    for o in fp:
        seen += 1
        if seen % 2_000_000 == 0:
            print(f"    read {seen // 1_000_000}M of the map's paths, land, buildings and car parks, {time.time() - t:.0f}s",
                  flush=True)
        tags = o.tags
        if o.is_node():
            if tags.get("amenity") == "parking":
                parks.append((f"n{o.id}", o.location.lon, o.location.lat, spaces(tags, None)))
            kind = sight(tags)
            if kind and o.location.valid():
                sights.append((kind, o.location.lon, o.location.lat))
            kind = stop(tags)
            if kind and o.location.valid():
                stops.append((kind, o.location.lon, o.location.lat))
            continue
        if o.is_way():
            if tags.get("building", "no") != "no" and o.is_closed():
                b = building(o.nodes)
                if b:
                    bld_lon.append(b[0])
                    bld_lat.append(b[1])
                    bld_m2.append(b[2])
            if tags.get("waterway") == "waterfall":
                try:
                    sights.append(("waterfall", o.nodes[0].lon, o.nodes[0].lat))
                except osmium.InvalidLocationError:
                    pass
            if "highway" in tags and street(tags):
                streets.add(o.nodes)
            away = walk_path(tags)
            canal = tags.get("waterway") == "canal"
            if away is None and not canal:
                continue
            try:
                xy = np.array([(n.lon, n.lat) for n in o.nodes])
            except osmium.InvalidLocationError:
                continue
            if len(xy) < 2:
                continue
            if canal:
                canals.append(xy)
            else:
                paths.append((xy, away))
            continue
        if not o.is_area():
            continue
        parking = tags.get("amenity") == "parking"
        kind = land(tags)
        land_as = cover(tags)
        seen_as = "lake" if lake(tags) else sight(tags)
        if not parking and kind is None and land_as is None and seen_as is None:
            continue
        for outer in o.outer_rings():
            if land_as is not None and rings.add(outer, land_as):
                for inner in o.inner_rings(outer):
                    rings.add(inner, land_as | HOLE)
            if not parking and kind is None and seen_as is None:
                continue
            try:
                ring = np.array([(n.lon, n.lat) for n in outer])
            except osmium.InvalidLocationError:
                continue
            if len(ring) >= 3 and seen_as and (seen_as != "lake" or area_m2(ring) >= LAKE):
                sights += [(seen_as, lon, lat) for lon, lat in round_ring(ring)]
            if kind is None and not parking:
                continue
            if parking:
                key = f"w{o.orig_id()}" if o.from_way() else f"r{o.orig_id()}"
                parks.append((key, *ring[:-1].mean(axis=0), spaces(tags, area_m2(ring))))
                break
            holes = []
            for inner in o.inner_rings(outer):
                try:
                    holes.append(np.array([(n.lon, n.lat) for n in inner]))
                except osmium.InvalidLocationError:
                    pass
            areas.append((kind, ring, holes))
    land_arrays = {**rings.arrays("ring"), **streets.arrays("street"), "bld_lon": np.frombuffer(bld_lon, np.int32),
                   "bld_lat": np.frombuffer(bld_lat, np.int32), "bld_m2": np.frombuffer(bld_m2, np.float32)}
    return paths, canals, areas, parks, sights, land_arrays, stops


def grid_of(areas, canals, to_local, rows, cols):
    """The land, as TOWN, GREEN or CANAL, in 50 m cells, row 0 the southmost, as the height grid is in its."""
    from PIL import Image, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
    image = Image.new("L", (cols, rows), 0)
    draw = ImageDraw.Draw(image)

    def cells(xy):
        e, n = to_local(xy[:, 0], xy[:, 1])
        return list(zip(e / CELL, n / CELL))

    # Built-up first, then green over it, then the canals over both.
    for kind in (TOWN, GREEN):
        for k, ring, holes in areas:
            if k != kind or len(ring) < 3:
                continue
            draw.polygon(cells(ring), fill=kind)
            for hole in holes:
                if len(hole) >= 3:
                    draw.polygon(cells(hole), fill=0)
    for xy in canals:
        draw.line(cells(xy), fill=CANAL, width=3)
    return np.asarray(image)


def walk_points(paths, grid, to_local):
    """Every path a walk would use, read every EVERY metres, as metres east and north on the grid."""
    rows, cols = grid.shape
    out = []
    for xy, away in paths:
        e, n = to_local(xy[:, 0], xy[:, 1])
        de, dn = np.diff(e), np.diff(n)
        steps = np.ceil(np.hypot(de, dn) / EVERY).astype(np.int64) + 1
        seg = np.repeat(np.arange(len(de)), steps)
        f = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps)) / np.repeat(np.maximum(steps - 1, 1), steps)
        pe, pn = e[seg] + f * de[seg], n[seg] + f * dn[seg]
        if not away:
            r = np.clip((pn // CELL).astype(np.int64), 0, rows - 1)
            c = np.clip((pe // CELL).astype(np.int64), 0, cols - 1)
            keep = grid[r, c] != TOWN
            pe, pn = pe[keep], pn[keep]
        if len(pe):
            out.append(np.column_stack([pe, pn]))
    return np.concatenate(out)


def main():
    from scipy.spatial import cKDTree
    area, pbf, out, parks_out, sights_out, land_out, stops_out = sys.argv[1:8]
    t = time.time()
    g = AREAS[area].grid(CELL)
    to_grid = pyproj.Transformer.from_crs("EPSG:4326", g.crs, always_xy=True).transform

    def to_local(lon, lat):
        x, y = to_grid(lon, lat)
        return np.asarray(x) - g.x0, np.asarray(y) - g.y0
    paths, canals, areas, parks, sights, land_arrays, stops = read(pbf)
    print(f"    {len(paths)} paths, {len(canals)} canals, {len(areas)} built-up and green areas, {len(parks)} car parks,"
          f" {len(sights)} points of sights, {len(stops)} bus stops, stations and ferry terminals read in"
          f" {time.time() - t:.0f}s", flush=True)
    with open(stops_out + ".part", "w") as f:
        for kind, lon, lat in stops:
            f.write(f"{kind}\t{lon:.7f}\t{lat:.7f}\n")
    os.replace(stops_out + ".part", stops_out)
    del stops
    with open(sights_out + ".part", "w") as f:
        for kind, lon, lat in sights:
            f.write(f"{kind}\t{lon:.7f}\t{lat:.7f}\n")
    os.replace(sights_out + ".part", sights_out)
    del sights
    with open(land_out + ".part", "wb") as f:
        np.savez(f, **land_arrays)
    os.replace(land_out + ".part", land_out)
    kinds = land_arrays["ring_kind"]
    print(f"    the town, for the walked lines: {int((kinds == TOWN).sum())} built-up areas, {int((kinds == OPEN).sum())}"
          f" parks, woods, fields and the like, {len(land_arrays['bld_m2'])} buildings,"
          f" {len(land_arrays['street_start']) - 1} pavements, pedestrian streets and passages", flush=True)
    del land_arrays
    grid = grid_of(areas, canals, to_local, g.rows, g.cols)
    del areas, canals
    points = walk_points(paths, grid, to_local)
    del grid, paths
    print(f"    {len(points) / 1e6:.0f}M points along paths a walk would use, in {time.time() - t:.0f}s", flush=True)
    e, n = to_local(np.array([p[1] for p in parks]), np.array([p[2] for p in parks]))
    d, _ = cKDTree(points).query(np.column_stack([e, n]), distance_upper_bound=MOST)
    metres = np.minimum(np.round(np.nan_to_num(d, posinf=MOST) / 10) * 10, MOST).astype(int)
    with open(out + ".part", "w") as f:
        for (key, _, _, _), m in zip(parks, metres):
            f.write(f"{key}\t{m}\n")
    os.replace(out + ".part", out)
    with open(parks_out + ".part", "w") as f:
        for (key, lon, lat, n), m in zip(parks, metres):
            if n is not None:
                f.write(f"{key}\t{lon:.7f}\t{lat:.7f}\t{n or ''}\t{m}\n")
    os.replace(parks_out + ".part", parks_out)
    near = int((metres <= 500).sum())
    print(f"parking: {len(parks)} car parks, {near} ({100 * near / max(len(parks), 1):.0f}%) within 500 m of a path"
          f" a walk would use, in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
