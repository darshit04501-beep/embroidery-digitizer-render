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


def _grid():
    """A body with a thin slanted grid on top (a building's window grid): fill rows crossing the
    0.8 mm bars leave very short stitches."""
    from shapely import affinity
    from shapely.ops import unary_union
    posts = [box(12 + i * 4, 5, 12.8 + i * 4, 31) for i in range(5)]
    bars = [affinity.rotate(box(10, 10 + j * 7, 32, 10.8 + j * 7), -10, origin=(10, 10 + j * 7)) for j in range(3)]
    return unary_union([box(10, 30, 30, 45), *posts, *bars])


def test_thread_break_on_thin_parts_of_a_fill_suggests_satin_for_them():
    navy = [ColorLayer(0, (10, 20, 80), "navy")]
    d = Design(40, 50, navy, [DesignObject(0, _grid())])

    def issue(p, design=d):
        found = [i for i in review_plan(plan_stitches(design, p), design, p)["issues"] if i["code"] == "thread_break"]
        return found[0] if found else None

    # measured, not guessed: with the thin parts as satin the shape's spots really go
    spots = sum(1 for r in plan_stitches(d, StitchParams()).risks if r["type"] in ("short", "stack"))
    assert spots >= 3
    assert not [r for r in plan_stitches(d, StitchParams(thin_satin=True)).risks if r["type"] in ("short", "stack")]
    fix = issue(StitchParams())
    assert fix["change"] == {"thin_satin": True} and fix["fix"] == "Sew thin parts as satin"
    assert f"from {spots} to 0" in fix["detail"]
    # fill chosen by hand for the shape: its style is respected (no thin parts as satin)
    by_hand = Design(40, 50, navy, [DesignObject(0, _grid(), stitch_type="fill")])
    assert "thin_satin" not in (issue(StitchParams(), by_hand) or {}).get("change", {})
    # smart stitch reduction off: that stays the first fix
    assert issue(StitchParams(optimize=False))["change"] == {"optimize": True}


def test_thin_parts_trial_only_for_shapes_it_changes():
    from embroidery_app.ai.builtin import _thin_satin_trial
    navy = [ColorLayer(0, (10, 20, 80), "navy")]
    plain = Design(40, 50, navy, [DesignObject(0, box(5, 5, 35, 45))])  # nothing thin: it changes nothing
    spot = [{"type": "short", "x": 20.0, "y": 25.0, "count": 1}]
    assert _thin_satin_trial(_plan_with(plain, StitchParams(), risks=spot), plain, StitchParams()) is None
    grid = Design(40, 50, navy, [DesignObject(0, _grid())])
    plan = plan_stitches(grid, StitchParams())
    now, after = _thin_satin_trial(plan, grid, StitchParams())
    assert now >= 3 and after == 0
    assert _thin_satin_trial(plan, grid, StitchParams(thin_satin=True)) is None  # already on
    assert _thin_satin_trial(plan, grid, StitchParams()) == (now, after)  # cached, same answer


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


def test_thread_break_and_dense_spot_fixes_stop_at_the_standard_gap():
    d = _design(DesignObject(0, box(5, 5, 40, 30)))
    short = [{"type": "short", "x": 20.0, "y": 15.0, "count": 1}]
    dense = [{"type": "dense", "x": 20.0, "y": 15.0, "count": 1}]

    def thread_break(p, risks):
        return next(i for i in review_plan(_plan_with(d, p, risks=risks), d, p)["issues"] if i["code"] == "thread_break")

    # closer than standard: one step lighter, never past the standard
    assert thread_break(StitchParams(satin_spacing_mm=0.3), short)["change"] == {"satin_spacing_mm": 0.35}
    assert thread_break(StitchParams(satin_spacing_mm=0.38), short)["change"] == {"satin_spacing_mm": 0.4}
    # at the standard: still reported (Show me), but no setting change that would open gaps
    at = thread_break(StitchParams(), short)
    assert "change" not in at and "standard" in at["detail"]
    # fine 60 wt thread: its own gap (0.35) is the standard, so this fix and "Fine thread with standard
    # spacing" (which asks for 0.35) never pull against each other
    fine = review_plan(_plan_with(d, StitchParams(thread_weight=60, satin_spacing_mm=0.35), risks=short), d,
                       StitchParams(thread_weight=60, satin_spacing_mm=0.35))
    assert not any(i.get("change", {}).get("satin_spacing_mm") for i in fine["issues"])
    # dense spots: a thinner fill only up to the fabric's standard
    assert thread_break(StitchParams(fill_spacing_mm=0.3), dense)["change"] == {"fill_spacing_mm": 0.35}
    assert "change" not in thread_break(StitchParams(), dense)
    assert "change" not in thread_break(StitchParams(fabric="cap", fill_spacing_mm=0.38), dense)


def test_thin_coverage_is_judged_by_the_gap_not_by_stitches_per_cm2():
    from embroidery_app import presets
    # a detailed design has many stitches per cm² whatever the gap: the gap itself decides
    d = _design(DesignObject(0, box(5, 5, 40, 30)), DesignObject(0, box(45, 5, 48, 30)))

    def coverage(p, stitches=3000):
        found = [i for i in review_plan(_plan_with(d, p, stitches), d, p)["issues"] if i["code"] == "coverage_thin"]
        return found[0] if found else None

    assert coverage(StitchParams()) is None and coverage(StitchParams(fill_spacing_mm=0.45)) is None
    # just past the standard (the Lightweight preset's 0.5): noted, low (Check my stitches only)
    light = StitchParams.from_dict(next(b for b in presets.BUILTINS if b.id == "lightweight").sections["stitch"])
    noted = coverage(light)
    assert noted["severity"] == "low" and noted["change"] == {"fill_spacing_mm": 0.45}
    # clearly past it: a Check; satin too, one step each, never closer than the standard
    gaps = coverage(StitchParams(fill_spacing_mm=0.6, satin_spacing_mm=0.55))
    assert gaps["severity"] == "medium"
    assert gaps["change"] == {"fill_spacing_mm": 0.55, "satin_spacing_mm": 0.5}
    assert gaps["fix"] == "Denser fill (0.55 mm gap) · Denser satin (0.5 mm gap)"
    assert coverage(StitchParams(fill_spacing_mm=0.5, fabric="denim")) is None  # denim's standard is 0.45
    # fine 60 wt thread: its own satin standard (0.35)
    assert coverage(StitchParams(thread_weight=60, satin_spacing_mm=0.45))["change"] == {"satin_spacing_mm": 0.4}
