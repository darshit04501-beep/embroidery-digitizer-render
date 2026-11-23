"""Built-in stitch check: fabric-aware rules, guide lines, applique stops, sewing order."""

from shapely.geometry import Point, box

from embroidery_app.ai.builtin import review_plan
from embroidery_app.models import ColorLayer, Design, DesignObject, StitchParams
from embroidery_app.stitch import plan_stitches


def _review(design, **params):
    p = StitchParams(**params)
    return review_plan(plan_stitches(design, p), design, p)


def _titles(r):
    return {i["title"] for i in r["issues"]}


def _design(*objs, h=40):
    return Design(60, h, [ColorLayer(0, (200, 20, 20), "red")], list(objs))


def test_pile_fabric_without_knockdown_gets_one_suggested():
    r = _review(_design(DesignObject(0, box(5, 5, 8, 30))), fabric="towel")
    assert "No knockdown on pile fabric" in _titles(r) and r["changes"]["knockdown"] is True
    assert "No knockdown on pile fabric" not in _titles(_review(_design(DesignObject(0, box(5, 5, 8, 30))), fabric="towel", knockdown=True))


def test_stretchy_fabric_with_low_compensation():
    r = _review(_design(DesignObject(0, box(5, 5, 40, 30))), fabric="knit", pull_compensation_mm=0.1)
    assert "Low shrink compensation for this fabric" in _titles(r) and r["changes"]["pull_compensation_mm"] == 0.35
    assert "Low shrink compensation for this fabric" not in _titles(_review(_design(DesignObject(0, box(5, 5, 40, 30))), fabric="knit", pull_compensation_mm=0.35))
    assert "Low shrink compensation for this fabric" not in _titles(_review(_design(DesignObject(0, box(5, 5, 40, 30))), pull_compensation_mm=0.1))


def test_caps_too_tall_and_wide_satin():
    tall = _design(DesignObject(0, box(5, 2, 40, 68)), h=70)
    r = _review(tall, fabric="cap", satin_max_width_mm=10.0)
    assert {"Design too tall for a cap", "Wide satin on a cap"} <= _titles(r)
    assert r["changes"]["satin_max_width_mm"] == 7.0


def test_guided_style_without_a_line_is_flagged():
    r = _review(_design(DesignObject(0, box(5, 5, 40, 30), stitch_type="florentine_fill")))
    assert "Guide line missing" in _titles(r)
    with_line = DesignObject(0, box(5, 5, 40, 30), stitch_type="florentine_fill", guide=((5, 15), (40, 20)))
    assert "Guide line missing" not in _titles(_review(_design(with_line)))


def test_applique_stops_are_explained():
    r = _review(_design(DesignObject(0, box(5, 5, 40, 30), stitch_type="applique")))
    assert "The machine stops for applique" in _titles(r)


def _plan_with(design, p, stitches=None, risks=None):
    plan = plan_stitches(design, p)
    if stitches is not None:  # a detailed design: many stitches for its area
        base = plan.stats
        plan.stats = lambda: {**base(), "stitches": stitches}
    if risks is not None:
        plan.risks = risks
    return plan


def test_dense_check_never_makes_the_fill_more_open_than_the_fabric_standard():
    d = _design(DesignObject(0, box(5, 5, 40, 30)))
    many = 3000  # ~340 stitches per cm² on 875 mm²
    by = lambda p: {i["code"]: i for i in review_plan(_plan_with(d, p, many), d, p)["issues"]}
    # at the standard gap the stitch count comes from detail, not from the fill: nothing to thin out
    assert "density_high" not in by(StitchParams())
    # closer than standard: one step at a time, and never past the standard
    assert by(StitchParams(fill_spacing_mm=0.3))["density_high"]["change"] == {"fill_spacing_mm": 0.35}
    assert by(StitchParams(fill_spacing_mm=0.38))["density_high"]["change"] == {"fill_spacing_mm": 0.4}
    # the fabric's own standard counts (caps: 0.38 mm)
    assert "density_high" not in by(StitchParams(fabric="cap", fill_spacing_mm=0.38))
    assert by(StitchParams(fabric="cap", fill_spacing_mm=0.33))["density_high"]["change"] == {"fill_spacing_mm": 0.38}


def _ladder():
    """A wide body with thin bars growing out of it (a building's window bars)."""
    from shapely import affinity
    from shapely.ops import unary_union
    bars = [affinity.rotate(box(2, 8 + i * 6, 10.5, 9.2 + i * 6), -15, origin=(10, 8 + i * 6)) for i in range(6)]
    return unary_union([box(10, 5, 20, 45), box(2, 5, 3.2, 45), *bars]), bars


def test_thread_break_on_thin_parts_of_a_fill_suggests_satin_for_them():
    shape, bars = _ladder()
    d = Design(30, 50, [ColorLayer(0, (10, 20, 80), "navy")], [DesignObject(0, shape)])
    mid = bars[2].centroid  # middle of the third bar
    assert shape.contains(mid) and not box(10, 5, 20, 45).contains(mid)
    on_bar = [{"type": "short", "x": mid.x, "y": mid.y, "count": 1}]
    in_body = [{"type": "short", "x": 15.0, "y": 25.0, "count": 1}]

    def issue(p, risks, design=d):
        return next(i for i in review_plan(_plan_with(design, p, risks=risks), design, p)["issues"]
                    if i["code"] == "thread_break")

    fix = issue(StitchParams(), on_bar)
    assert fix["change"] == {"thin_satin": True} and fix["fix"] == "Sew thin parts as satin"
    # not where the spots are: the earlier suggestion
    assert issue(StitchParams(), in_body)["change"] == {"satin_spacing_mm": 0.45}
    # already on: nothing to switch on
    assert "thin_satin" not in issue(StitchParams(thin_satin=True), on_bar).get("change", {})
    # fill chosen by hand for the shape: its style is respected
    by_hand = Design(30, 50, [ColorLayer(0, (10, 20, 80), "navy")], [DesignObject(0, shape, stitch_type="fill")])
    assert issue(StitchParams(), on_bar, by_hand)["change"] == {"satin_spacing_mm": 0.45}
    # smart stitch reduction off: that stays the first fix
    assert issue(StitchParams(optimize=False), on_bar)["change"] == {"optimize": True}


def test_only_the_built_in_review_may_switch_thin_parts_to_satin():
    from embroidery_app.ai.builtin import REVIEW_LIMITS, clamp_change
    assert clamp_change("thin_satin", True) is None  # AI answers: not a setting they may change
    assert clamp_change("thin_satin", True, REVIEW_LIMITS) is True
    assert clamp_change("thin_satin", "yes", REVIEW_LIMITS) is None


def test_thin_parts_as_satin_is_off_by_default_and_changes_only_shapes_with_thin_parts():
    from embroidery_app.stitch.planner import classify, thin_parts
    shape, bars = _ladder()
    layer = [ColorLayer(0, (10, 20, 80), "navy")]
    d = Design(30, 50, layer, [DesignObject(0, shape)])
    assert not StitchParams().thin_satin
    off, on = plan_stitches(d, StitchParams()), plan_stitches(d, StitchParams(thin_satin=True))
    assert {k for *_, k in off.ops} >= {"fill"} and "satin" not in {k for *_, k in off.ops}
    # on: every bar is sewn as satin along its length, the body stays a fill
    items = classify(d.objects[0], "auto", StitchParams(thin_satin=True))
    fills = [it for it in items if it.method == "fill"]
    others = [it for it in items if it.method != "fill"]
    assert fills and others and max(it.geom.area for it in fills) > 300
    assert all(any(it.geom.buffer(0.3).contains(b.centroid) for it in others) for b in bars)
    assert all(not it.geom.contains(Point(15, 25)) for it in others)  # the body is not satin
    assert "satin" in {k for *_, k in on.ops}
    # nothing thin: identical stitches with the option on
    plain = Design(30, 50, layer, [DesignObject(0, box(5, 5, 25, 45)), DesignObject(0, box(27, 5, 29, 45))])
    assert plan_stitches(plain, StitchParams()).ops == plan_stitches(plain, StitchParams(thin_satin=True)).ops
    assert thin_parts(box(5, 5, 25, 45)) == [] and thin_parts(box(27, 5, 28, 45)) == []  # thin all over: no body
    # a style chosen by hand is kept
    by_hand = Design(30, 50, layer, [DesignObject(0, shape, stitch_type="fill")])
    assert plan_stitches(by_hand, StitchParams()).ops == plan_stitches(by_hand, StitchParams(thin_satin=True)).ops


def test_thin_parts_as_satin_is_a_preset_setting():
    from embroidery_app import presets
    sec, dropped = presets.clean({"stitch": {"thin_satin": True}})
    assert not dropped and sec["stitch"] == {"thin_satin": True}


def test_sewing_order_off_with_many_cuts():
    dots = [DesignObject(0, Point(5 + 5 * (i % 10), 5 + 5 * (i // 10)).buffer(1.0)) for i in range(40)]
    r = _review(_design(*dots, h=40), optimize_order=False)
    assert "Smart sewing order is off" in _titles(r) and r["changes"]["optimize_order"] is True
