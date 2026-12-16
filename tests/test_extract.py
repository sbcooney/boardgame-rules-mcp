import pytest

from bgrules.extract import (
    Line, Section, _add_side_titles, _demote_long_headings, _is_full_width, _merge_inline, build_sections, join_lines,
    normalize_heading,
)
from bgrules.store import expand_terms, query_terms


def line(text, page=1, heading=False, column=0, top=0.0):
    return Line(text=text, page=page, column=column, bbox=(0.0, top, 100.0, top + 10), is_heading=heading)


def test_normalize_small_caps_headings():
    assert normalize_heading("lonGest road") == "Longest Road"
    assert normalize_heading("Build (BuildinG)") == "Build (Building)"
    assert normalize_heading("set-up, variable") == "Set-Up, Variable"
    assert normalize_heading("endinG the Game") == "Ending the Game"
    assert normalize_heading("Now it’s the next player’s turn.") == "Now It’s the Next Player’s Turn."


def test_join_lines_keeps_real_hyphens_and_drops_icon_space():
    # Joined only when the rulebook spells the whole word elsewhere.
    assert join_lines(["The robber begins in the desert .", "It is mov-", "ed only by a 7."], frozenset({"moved"})) == (
        "The robber begins in the desert. It is moved only by a 7."
    )
    assert join_lines(["an award-", "winning rules system"]) == "an award-winning rules system"
    # A spaced dash is punctuation, never a hyphen.
    assert join_lines(["normal in nature -", "such as damage"]) == "normal in nature - such as damage"
    # A capitalised next line is a real hyphenated term, not a line-break hyphen.
    assert join_lines(["a trade/build-", "Phase"]) == "a trade/build- Phase"


def test_sections_merge_wrapped_headings_and_switch_parts():
    lines = [
        line("intro text"),
        line("game", heading=True),
        line("components", heading=True),
        line("19 hexes"),
        line("build (buildinG)", page=6, heading=True),
        line("You may build.", page=6),
    ]
    parts = [{"name": "Game Rules"}, {"name": "Almanac", "first_heading": "Build (Building)"}]
    secs = build_sections(lines, parts)
    assert [s.path for s in secs] == [
        ["Game Rules", "Introduction"],
        ["Game Rules", "Game Components"],
        ["Almanac", "Build (Building)"],
    ]
    assert secs[2].page_start == 6


def test_page_titles_head_sections_and_repeat_as_running_headers():
    def title(text, page):
        ln = line(text, page=page, heading=True)
        ln.is_part = True
        return ln

    lines = [
        title("BIRD POWERS", 6),
        line("food-gaining powers", page=6, heading=True),
        line("Gain 1 food.", page=6),
        title("BIRD POWERS", 8),  # running header: same title atop a later page
        line("More food powers.", page=8),
        line("egg-laying powers", page=8, heading=True),
        line("Lay 1 egg.", page=8),
    ]
    secs = build_sections(lines)
    assert [s.path for s in secs] == [["Bird Powers", "Food-Gaining Powers"], ["Bird Powers", "Egg-Laying Powers"]]
    assert secs[0].text == "Gain 1 food. More food powers."


def test_passages_split_on_sentence_and_fold_short_tail():
    sec = Section(heading="Long", page_start=1)
    sec.lines = [line("x" * 400 + "."), line("y" * 400 + "."), line("z" * 50 + ".")]
    passages = sec.passages(target_chars=700)
    assert len(passages) == 1  # 50-char tail folded in, no fragment

    sec.lines.append(line("w" * 700 + ".", page=2))
    passages = sec.passages(target_chars=700)
    assert [p.page for p in passages] == [1, 1]


def test_spans_are_per_column():
    sec = Section(heading="Robber", page_start=11)
    sec.lines = [line("a", page=11, column=0, top=400), line("b", page=11, column=1, top=50)]
    assert len(sec.spans) == 2


def _raw_line(words: list[tuple[float, float]]) -> dict:
    """A pdfplumber-style line from (x0, x1) character extents."""
    chars = [{"x0": a, "x1": b} for a, b in words]
    return {"x0": chars[0]["x0"], "x1": chars[-1]["x1"], "chars": chars}


def test_full_width_line_vs_two_column_lines_at_same_height():
    mid = 297
    # Continuous text across the middle: word gaps of ~3pt.
    across = _raw_line([(40 + i * 10, 47 + i * 10) for i in range(50)])
    assert _is_full_width(across, mid)
    # Left column ends at 289, right column starts at 313: a 24pt gutter.
    two_cols = _raw_line([(40, 120), (280, 289), (313, 330), (500, 550)])
    assert not _is_full_width(two_cols, mid)
    # A line entirely in one column is never full width.
    assert not _is_full_width(_raw_line([(40, 120), (200, 280)]), mid)


def test_query_terms_turn_ordinals_into_numbers():
    assert query_terms("What does the 10th spot do in the 2nd age?") == ["10", "spot", "2", "age"]


def test_query_terms_drop_stopwords():
    assert query_terms("Can I build a settlement next to a city?") == ["build", "settlement", "next", "city"]


def test_expand_terms_adds_rulebook_words_including_plurals():
    groups = expand_terms("catan", ["thief", "ports", "settlement"])
    assert groups == [["thief", "robber"], ["ports", "harbor"], ["settlement"]]
    assert expand_terms("unknown-game", ["thief"]) == [["thief"]]



def _box_line(words: list[tuple[str, float]], top: float, size: float = 10.0) -> dict:
    """A box line as _box_lines builds it, from (word, x0) pairs at 5pt per letter."""
    runs = [[{"text": ch, "x0": x + 5 * i, "x1": x + 5 * (i + 1), "top": top, "bottom": top + size, "size": size}
             for i, ch in enumerate(w)] for w, x in words]
    chars = [c for r in runs for c in r]
    return {"text": " ".join(w for w, _ in words), "chars": chars, "runs": runs,
            "x0": chars[0]["x0"], "x1": chars[-1]["x1"], "top": top, "bottom": top + size}


def test_inline_boxes_merge_split_off_words_back_into_their_line():
    # "Separate the Wild Location [icon] and Wild Industry [icon] cards and place":
    # pdfminer puts "and" and "cards and place" in their own boxes over the paragraph's.
    paragraph = [_box_line([("Separate", 0), ("Wild", 50), ("Location", 75)], top=0),
                 _box_line([("Wild", 0), ("Industry", 25)], top=11),
                 _box_line([("them", 0), ("face", 25), ("up.", 50)], top=22)]
    after_icon = [_box_line([("and", 125)], top=0)]  # past an icon at the line's end
    cards = [_box_line([("cards", 75), ("and", 105), ("place", 125)], top=11)]
    callout = [_box_line([("C", 40)], top=22)]  # a diagram label: stays out
    sidebar = [_box_line([("Note", 400)], top=0)]  # another column: stays out
    boxes = _merge_inline([paragraph, after_icon, cards, callout, sidebar])
    assert [ln["text"] for ln in boxes[0]] == ["Separate Wild Location and", "Wild Industry cards and place", "them face up."]
    assert [b[0]["text"] for b in boxes[1:]] == ["C", "Note"]


def test_side_titles_start_a_part_on_their_page():
    by_page = {
        3: [line("6 sea frame pieces", page=3)],
        4: [line("Assemble the Frame", page=4, heading=True), line("Match the numbers.", page=4)],
    }
    _add_side_titles(by_page, {3: "Components", 4: "Fixed Setup", 9: "Not Extracted"})
    sections = build_sections([ln for p in sorted(by_page) for ln in by_page[p]])
    assert [s.path for s in sections] == [["Components"], ["Fixed Setup", "Assemble the Frame"]]
    assert sections[0].text == "6 sea frame pieces"  # the title isn't part of the quoted text


def test_heading_lines_that_dont_read_as_titles_become_text():
    intro = "The game board features a Mayan calendar represented by a 26-tooth gear connected to five smaller gears".split()
    lines = [
        line("Course of the Game", heading=True, top=0),
        line(" ".join(intro[:9]), heading=True, top=100), line(" ".join(intro[9:]), heading=True, top=112),  # an intro set large
        line("in the same phase.", heading=True, top=200),  # bold words that wrapped onto their own line
        line("can", heading=True, top=300),
        line("the solo Game", heading=True, top=400),  # small caps extract as mixed case
        line("Players take turns.", top=412),
    ]
    _demote_long_headings(lines, max_words=12)
    assert [ln.text for ln in lines if ln.is_heading] == ["Course of the Game", "the solo Game"]


@pytest.mark.parametrize("layout", ["columns", "boxes"])
def test_text_cut_off_by_the_crop_box_is_not_extracted(tmp_path, layout):
    # e.g. A Feast for Odin: the printed page ends 21 pt inside the PDF page
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[
        ("Each player takes a turn in order.", "R", 10),
        ("Emigration and", "R", 10, 72, 12),  # below the crop box's bottom edge
        ("OR", "R", 10, 596, 500),  # past its right edge
    ]], crop_inset=30)
    hints = {"layout": layout, "body_size": [9, 11]} if layout == "boxes" else {"body_size": [9, 11]}
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Each player takes a turn in order."]


def test_without_a_crop_box_text_on_the_page_edge_is_kept(tmp_path):
    # Only a crop box inside the page changes what's kept: a Villainous guide's
    # page 5 has letters straddling its left edge that were always indexed.
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[("Each player takes a turn.", "R", 10), ("his", "R", 10, -4, 500)]])
    assert [ln.text for ln in extract_lines(str(pdf), {"layout": "boxes"})] == ["Each player takes a turn.", "his"]


@pytest.mark.parametrize("layout", ["columns", "boxes"])
def test_crop_box_on_a_page_that_doesnt_start_at_zero(tmp_path, layout):
    # pdfminer measures from the media box's corner, pdfplumber doesn't
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[
        ("Each player takes a turn in order.", "R", 10, 172, 800),
        ("Inside near left edge.", "R", 10, 140, 500),
        ("Emigration and", "R", 10, 172, 112),  # below the crop box
    ]], mediabox=[100, 100, 712, 892], cropbox=[130, 130, 682, 862])
    texts = [ln.text for ln in extract_lines(str(pdf), {"layout": layout})]
    assert texts == ["Each player takes a turn in order.", "Inside near left edge."]


@pytest.mark.parametrize("layout", ["columns", "boxes"])
def test_only_edges_the_crop_box_cuts_are_checked(tmp_path, layout):
    # Cut at the top only, with the other edges a fraction of a point off the page's:
    # text straddling the left edge is read as with no crop box at all.
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    lines = [("Each player takes a turn.", "R", 10, 72, 700), ("his", "R", 10, -4, 500)]
    plain = make_pdf(tmp_path / "plain.pdf", [lines])
    cut = make_pdf(tmp_path / "cut.pdf", [[*lines, ("Emigration and", "R", 10, 72, 780)]],
                   cropbox=[0, -0.4, 612.4, 760])
    expected = [ln.text for ln in extract_lines(str(plain), {"layout": layout})]
    assert [ln.text for ln in extract_lines(str(cut), {"layout": layout})] == expected


@pytest.mark.parametrize("layout", ["columns", "boxes"])
def test_a_font_with_an_impossible_descent_keeps_its_lines_in_place(tmp_path, layout):
    # Meadow's Cambria declares a descent of -2.46 em, which put every glyph's box
    # below its own line: a bold heading then merged with the text line above it,
    # and highlights sat two lines low.
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[
        ("Players take their turns in order.", "M", 11, 72, 700),
        ("Player Turn", "B", 13, 72, 676),
        ("During your turn, place a token.", "M", 11, 72, 655),
    ]])
    hints = {"layout": layout, "heading_fonts": [{"name": "Bold", "min_size": 12.5}], "body_size": [10, 12]}
    lines = extract_lines(str(pdf), hints)
    assert [(ln.text, ln.is_heading) for ln in lines] == [
        ("Players take their turns in order.", False), ("Player Turn", True), ("During your turn, place a token.", False)]
    baseline = 792 - 700
    top, bottom = lines[0].bbox[1], lines[0].bbox[3]
    assert top < baseline < bottom and bottom - baseline < 11 / 2


def test_a_space_starting_under_a_letter_is_dropped():
    # Meadow: The Adventure Book prints "•  play" with the second space at the p's position.
    from bgrules.extract import _char_key, _stray_spaces

    chars = [{"text": t, "x0": x, "top": 10.0} for t, x in [("•", 1.0), (" ", 6.0), (" ", 9.0), ("p", 9.0), ("l", 15.0)]]
    assert _stray_spaces(chars) == {_char_key(chars[2])}


def test_a_part_title_on_two_lines_is_one_part():
    from bgrules.extract import Line, build_sections

    def line(text, top, part=False):
        return Line(text=text, page=4, column=0, bbox=(100.0, top, 200.0, top + 20), is_heading=part, is_part=part)

    sections = build_sections([line("Hike 1.", 55, True), line("Beginning", 79, True), line("It's time for a hike.", 130),
                               line("Components", 300, True), line("Adventure book.", 330)])
    assert [s.heading for s in sections] == ["Hike 1. Beginning", "Components"]  # a part further down stays its own


def test_a_two_line_part_title_repeated_on_a_later_page_is_a_running_header():
    from bgrules.extract import Line, build_sections

    def line(text, page, top, part=False):
        return Line(text=text, page=page, column=0, bbox=(100.0, top, 200.0, top + 20), is_heading=part, is_part=part)

    lines = [line("Hike 1.", 4, 55, True), line("Beginning", 4, 79, True), line("Weather rules.", 4, 130),
             line("Hike 1.", 5, 55, True), line("Beginning", 5, 79, True), line("More weather rules.", 5, 130)]
    sections = build_sections(lines)
    assert [s.heading for s in sections] == ["Hike 1. Beginning"]
    assert len(sections[0].heading_lines) == 2 and "More weather rules." in sections[0].text


def test_row_breaks_read_stacked_two_column_blocks_in_order(tmp_path):
    # Century: Spice Road p. 1: setup steps in two columns, then turn rules in two columns
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[
        ("Setup step one.", "R", 10, 72, 700), ("Setup step two.", "R", 10, 350, 700),
        ("Turn rules.", "R", 10, 72, 400), ("Play rules.", "R", 10, 350, 400),
    ]])
    hints = {"columns": 2, "body_size": [9, 11]}
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Setup step one.", "Turn rules.", "Setup step two.", "Play rules."]
    hints["row_breaks"] = {1: [250]}  # between the blocks (from the top of the page)
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Setup step one.", "Setup step two.", "Turn rules.", "Play rules."]
    assert [ln.column for ln in extract_lines(str(pdf), hints)] == [0, 1, 0, 1]
    hints["row_breaks"] = {"1": [250]}  # a quoted page number works too
    assert [ln.text for ln in extract_lines(str(pdf), hints)][1] == "Setup step two."
    hints["row_breaks"] = {1: [89]}  # through the top lines
    with pytest.raises(ValueError, match="cuts through the line"):
        extract_lines(str(pdf), hints)


def test_full_width_lines_cross_any_gutter_of_a_three_panel_leaflet():
    # Patchwork: three panels with gutters at 1/3 and 2/3. A line inside the middle
    # panel crosses the page's midline, but no gutter, so it's a column line.
    gutters = (200, 400)
    middle = _raw_line([(220 + i * 10, 227 + i * 10) for i in range(17)])
    assert not _is_full_width(middle, *gutters)
    assert _is_full_width(_raw_line([(150 + i * 10, 157 + i * 10) for i in range(12)]), *gutters)
    two_panels = _raw_line([(150, 189), (215, 300)])  # a 26pt gutter at 200
    assert not _is_full_width(two_panels, *gutters)


def test_a_space_inside_a_ligature_is_dropped():
    # Patchwork prints "time" with a "ti" ligature carrying a space inside its width: "ti me".
    from bgrules.extract import _char_key, _stray_spaces

    def char(t, x0, x1):
        return {"text": t, "x0": x0, "x1": x1, "top": 10.0, "fontname": "Calibri", "size": 10.0}

    lig = [char("ti", 926.1, 932.22), char(" ", 929.16, 931.64), char("m", 932.22, 941.01)]
    assert _stray_spaces(lig) == {_char_key(lig[1])}
    fi = [char("ﬁ", 10.0, 16.0), char(" ", 12.0, 14.5), char("r", 16.0, 19.0)]
    assert _stray_spaces(fi) == {_char_key(fi[1])}
    # A word space overlapping an ordinary letter's box stays (Frosthaven: "characters and").
    plain = [char("s", 10.0, 16.0), char(" ", 12.0, 14.5), char("a", 16.0, 19.0)]
    assert _stray_spaces(plain) == set()
    # A zero-width word space at a ligature's right edge stays ("off the").
    edge = [char("ff", 10.0, 16.0), char(" ", 16.0, 16.0), char("t", 18.5, 21.5)]
    assert _stray_spaces(edge) == set()
    # Only letters make a ligature: not an ellipsis or an unmapped glyph.
    assert _stray_spaces([char("…", 10.0, 16.0), char(" ", 12.0, 14.5)]) == set()
    assert _stray_spaces([char("(cid:12)", 10.0, 16.0), char(" ", 12.0, 14.5)]) == set()
    # Matched by vertical overlap, not equal rounded tops (fonts with other ascents).
    tall = [{**char("ti", 10.0, 16.0), "top": 10.6, "bottom": 21.0}, {**char(" ", 12.0, 14.5), "top": 10.4, "bottom": 20.0}]
    assert _stray_spaces(tall) == {_char_key(tall[1])}
    # A ligature in smaller print just below isn't on the space's line (Frosthaven p. 60).
    below = [{**char("ff", 10.0, 16.0), "top": 16.0, "bottom": 23.5}, {**char(" ", 12.0, 14.5), "top": 10.0, "bottom": 20.2}]
    assert _stray_spaces(below) == set()
    # Nor is one in smaller print laid over the line (Frosthaven p. 60, "target value").
    over = [{**char("fi", 10.0, 16.0), "top": 12.0, "bottom": 19.5, "size": 7.5}, {**char(" ", 12.0, 14.5), "top": 10.0, "bottom": 20.2}]
    assert _stray_spaces(over) == set()


def test_column_edges_split_a_page_where_given(tmp_path):
    # Patchwork p. 1: setup callouts side by side, at unequal widths
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[
        ("Left one.", "R", 10, 72, 700), ("Right one.", "R", 10, 250, 700),
        ("Left two.", "R", 10, 72, 688), ("Right two.", "R", 10, 250, 688),
    ]])
    hints = {"body_size": [9, 11]}
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Left one. Right one.", "Left two. Right two."]
    hints["column_edges"] = {1: [230]}
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Left one.", "Left two.", "Right one.", "Right two."]
    hints["column_edges"] = {"1": [230]}  # a quoted page number works too
    assert [ln.column for ln in extract_lines(str(pdf), hints)] == [0, 0, 1, 1]
    # A line across a given gutter would be read whole, across every column: refused.
    wide = make_pdf(tmp_path / "wide.pdf", [[("A line that runs right across the gutter.", "R", 10, 72, 700)]])
    with pytest.raises(ValueError, match="crosses a gutter"):
        extract_lines(str(wide), {"column_edges": {1: [150]}})
    # So is one crossing by only a few points, which would be cut in two.
    with pytest.raises(ValueError, match="crosses a gutter"):
        extract_lines(str(pdf), {"body_size": [9, 11], "column_edges": {1: [80]}})


def test_column_hints_on_pages_read_another_way_are_refused(tmp_path):
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[("Rules text.", "R", 10, 72, 700)]])
    with pytest.raises(ValueError, match="skip_regions: page 1"):
        extract_lines(str(pdf), {"layout": "boxes", "skip_regions": {1: [[0, 0, 10, 10]]}})
    with pytest.raises(ValueError, match="column_edges: page 1"):
        extract_lines(str(pdf), {"layout": "rows", "column_edges": {1: [300]}})


def test_skip_regions_leave_out_text_in_an_area(tmp_path):
    # Patchwork p. 2: an example caption beside the rules, credits, a story intro
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[("Rules text.", "R", 10, 72, 700), ("Caption.", "R", 10, 250, 700)]])
    hints = {"body_size": [9, 11], "skip_regions": {1: [[240, 80, 400, 100]]}}  # from the top of the page
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Rules text."]


def test_line_break_hyphens_join_split_words_but_keep_compounds():
    lines = [line("Setup", heading=True), line("New players place face-down"),
             line("tiles. They are ex-"), line("perienced and use face-"), line("down cards.")]
    [plain] = build_sections(lines)
    assert "are ex-perienced" in plain.text  # by default the hyphen is kept
    [joined] = build_sections(lines, line_break_hyphens=True)
    assert "are experienced and use face-down cards." in joined.text  # "face-down" also appears within a line


def test_box_regions_read_a_free_form_area_as_text_boxes(tmp_path):
    # Dead of Winter p. 4: card diagrams in two columns above, a grid of
    # component labels below whose rows don't line up with any columns
    from bgrules.extract import BOX_REGION_COLUMNS, extract_lines
    from test_own_rulebook import make_pdf

    grid = [("Top left.", "R", 10, 72, 700), ("Top right.", "R", 10, 350, 700),
            ("Food Tokens: add", "R", 10, 72, 500), ("Noise Tokens: made", "R", 10, 250, 500),
            ("to the supply.", "R", 10, 72, 488), ("at a location.", "R", 10, 250, 488)]
    pdf = make_pdf(tmp_path / "rules.pdf", [grid])
    hints = {"columns": 2, "body_size": [9, 11]}
    # Read in columns, the grid's side-by-side labels run together
    assert "Food Tokens: add Noise Tokens: made" in [ln.text for ln in extract_lines(str(pdf), hints)]
    hints["box_regions"] = {1: [[0, 250, 612, 792]]}  # from the top of the page
    lines = extract_lines(str(pdf), hints)
    assert [ln.text for ln in lines] == ["Top left.", "Top right.", "Food Tokens: add", "to the supply.",
                                         "Noise Tokens: made", "at a location."]
    assert [ln.column for ln in lines][:2] == [0, 1]
    assert all(ln.column >= BOX_REGION_COLUMNS for ln in lines[2:])  # each box keeps its own highlight
    assert lines[2].column != lines[4].column
    # The same area on a page whose media box doesn't start at zero
    shifted = make_pdf(tmp_path / "shifted.pdf", [grid], mediabox=[0, -100, 612, 692])
    one_column = {"body_size": [9, 11], "box_regions": {1: [[0, 250, 612, 400]]}}  # offset like the media box
    boxed = [ln.text for ln in extract_lines(str(shifted), one_column) if ln.column >= BOX_REGION_COLUMNS]
    assert boxed[:2] == ["Food Tokens: add", "to the supply."]
    with pytest.raises(ValueError, match="box_regions: page 1"):
        extract_lines(str(pdf), {"layout": "boxes", "box_regions": {1: [[0, 0, 10, 10]]}})


def test_a_title_at_the_top_of_a_box_region_heads_its_text(tmp_path):
    # Dead of Winter: The Long Night p. 4: "Action Dice:" sits beside the
    # ADDITIONAL COMPONENTS title, so the grid's area takes in the title too
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[("First Player Token: goes first.", "R", 10, 72, 490),
                                             ("identifies the first player.", "R", 10, 72, 478),
                                             ("COMPONENTS", "B", 20, 200, 495), ("Action Dice: rolled.", "R", 10, 420, 505),
                                             ("TOKENS", "B", 20, 72, 380), ("Food Tokens: eaten.", "R", 10, 72, 360)]])
    hints = {"body_size": [9, 11], "heading_fonts": [{"name": "Helvetica-Bold", "min_size": 19}],
             "box_regions": {1: [[0, 250, 612, 792]]}}
    texts = [ln.text for ln in extract_lines(str(pdf), hints)]
    # pdfminer reads the label below the title first; the title still heads them
    assert texts[0] == "COMPONENTS"
    assert texts.index("First Player Token: goes first.") < texts.index("TOKENS")
    # a title further down the area keeps its place, heading the text after it
    assert texts[-2:] == ["TOKENS", "Food Tokens: eaten."]


def test_box_regions_keep_to_the_crop_box_and_skip_regions(tmp_path):
    from bgrules.extract import HintError, extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "rules.pdf", [[("Food Tokens: add", "R", 10, 72, 500),
                                             ("Noise Tokens: made", "R", 10, 250, 500),
                                             ("Trimmed off.", "R", 10, 72, 10)]], crop_inset=21)
    hints = {"body_size": [9, 11], "box_regions": {1: [[0, 250, 612, 792]]}}  # runs past the crop box
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Food Tokens: add", "Noise Tokens: made"]
    hints["skip_regions"] = {1: [[240, 280, 400, 300]]}  # a skip_region inside the box_region still skips
    assert [ln.text for ln in extract_lines(str(pdf), hints)] == ["Food Tokens: add"]
    with pytest.raises(HintError, match="overlap"):
        extract_lines(str(pdf), {"box_regions": {1: [[0, 250, 300, 792], [250, 250, 612, 792]]}})


def test_a_heading_rule_with_a_pattern_marks_only_matching_lines(tmp_path):
    # Dead of Winter's FAQ: "1.2.0 Loretta Clay" is set in the body font
    from bgrules.extract import extract_lines
    from test_own_rulebook import make_pdf

    pdf = make_pdf(tmp_path / "faq.pdf", [[("1.2.0 Loretta Clay", "R", 12), ("Her ability should read 4+.", "R", 12),
                                           ("1.3.0 Edward White", "R", 12), ("2 dice.", "R", 12)]])
    hints = {"heading_fonts": [{"name": "Helvetica", "pattern": r"\d+\.\d+\.0 ", "min_size": 11.5}]}
    lines = extract_lines(str(pdf), hints)
    assert [ln.text for ln in lines if ln.is_heading] == ["1.2.0 Loretta Clay", "1.3.0 Edward White"]
    assert [ln.text for ln in lines if not ln.is_heading] == ["Her ability should read 4+.", "2 dice."]
    # A heading size outside the body sizes keeps its matching lines too
    big = make_pdf(tmp_path / "big.pdf", [[("1.2.0 Loretta Clay", "B", 14), ("Her ability should read 4+.", "R", 12)]])
    kept = extract_lines(str(big), {"body_size": [11.5, 12.5], "heading_fonts": [
        {"name": "Helvetica-Bold", "pattern": r"\d+\.\d+\.0 ", "min_size": 13.5}]})
    assert [(ln.text, ln.is_heading) for ln in kept] == [("1.2.0 Loretta Clay", True), ("Her ability should read 4+.", False)]
    hints["heading_fonts"][0]["part"] = True
    assert [ln.is_part for ln in extract_lines(str(pdf), hints)] == [True, False, True, False]
