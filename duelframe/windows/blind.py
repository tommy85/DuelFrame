"""A live blind menu exposes ordinals, never card identities."""

BLIND = 138


def slots(panel, data, *, unselected=False):
    """Keep the same ordinal binding while a checked row awaits Decide.
    Only an untouched list may start a new policy decision.
    """
    if (not panel or not panel.a or not data or not data.a or data.try_get("listType") != BLIND
            or panel.try_get("m_ListType") not in (14,BLIND)
            or panel.try_get("m_Open") is not True or panel.try_get("m_IsWaitInput") is not True
            or panel.try_get("m_Closing") is not False or panel.try_get("m_Opening") is not False):
        return None
    count = data.try_get("itemMax")
    bounds = (data.try_get("selMin"), data.try_get("selMax"),
              panel.try_get("m_SelectMinNum"), panel.try_get("m_SelectMaxNum"))
    if (type(count) is not int or not 1 <= count <= 256
            or any(type(v) is not int for v in bounds) or bounds[:2] != bounds[2:]
            or not 0 <= bounds[0] <= min(count,bounds[1]) or bounds[1] < 1):
        return None
    ticks = panel.try_get("m_SelectedList")
    group = panel.try_get("m_GroupedDataList")
    selected = ticks and ticks.try_get("_size")
    size = group and group.try_get("_size")
    if (type(selected) is not int or selected not in (0,1)
            or selected and (unselected or panel.try_get("m_UseDecideButton") is not True)
            or type(size) is not int
            or size != count or not group.a):
        return None
    if selected:
        checked = ticks.as_list(selected)
        if len(checked) != 1 or type(checked[0]) is not int or not 0 <= checked[0] < count:
            return None
    rows = group.as_list(count)
    if len(rows) != count or not all(rows):
        return None
    order = tuple((row.try_get("dataindex"), row.try_get("listIndexForEngine")) for row in rows)
    if (any(type(x) is not int for pair in order for x in pair)
            or any(sorted(indices) != list(range(count)) for indices in zip(*order))):
        return None
    cancel = panel.try_get("m_Cancable")
    if not bounds[0] and type(cancel) is not bool:
        return None
    return panel.a, data.a, group.a, order, bounds[:2], cancel is True


def empty_button(reader, panel, cancel):
    """A zero-card answer needs either a real Close or an empty Decide."""
    if (not panel or panel.try_get("m_Cancable") is not cancel
            or not cancel and panel.try_get("m_UseDecideButton") is not True):
        return None
    keys = ("m_CloseButton",) if cancel else ("m_DecideButton","m_DecisionButton")
    active = {}
    for key in keys:
        button = panel.try_get(key)
        if (button and button.a and button.try_get("_interactable") is True
                and reader._btn_visible_on_screen(button)
                and reader._component_is_active(button,default_if_no_go=False)):
            active[button.a] = button
    if len(active) == 1:
        return next(iter(active.values()))


def ready(actor, prompt, count, bounds=(1,1)):
    """A cached list and a real interactive panel must agree at once."""
    if (not prompt or prompt.kind != "SELECT_LIST" or prompt.list_type != "BlindSelect"
            or type(count) is not int or count <= 0
            or any(type(n) is not int for n in (prompt.min_select,prompt.max_select,prompt.raw_data.get("total_items")))
            or (prompt.min_select,prompt.max_select) != bounds or len(prompt.options) != count
            or prompt.raw_data.get("total_items") != count or not prompt.raw_data.get("blind_source")):
        return False
    _,worker,hud,_ = actor._get_live_roots()
    ctx = actor._ctx()
    engine = ctx.get_class("YgomGame.Duel.Engine").try_get("s_instance")
    work,_ = actor.reader._get_engine_work(engine)
    panel = hud.try_get("cardSelectionList")
    data = work and work.try_get("currentListData")
    source = slots(panel,data,unselected=True)
    if (not source or worker.try_get("duelOver") is not False or source != prompt.raw_data["blind_source"]
            or source[4] != bounds or source[5] != prompt.cancelable or len(source[3]) != count
            or not actor.reader._is_csl_visible(panel)):
        return False
    for i, (option,pair) in enumerate(zip(prompt.options,source[3])):
        if (type(option.index) is not int or option.index != i or option.action_type != "select"
                or any(type(option.meta.get(key)) is not int for key in ("ui_idx","eng_idx"))
                or (option.meta.get("ui_idx"),option.meta.get("eng_idx")) != pair):
            return False
    buttons = actor._read_list_item_table(panel, actor._is_csl_vertical(panel))
    if (any(type(i) is not int for i in buttons) or set(buttons) != set(range(count))
            or any(not button for button in buttons.values()) or len({button.a for button in buttons.values()}) != count
            or any(not button.a or button.try_get("_interactable") is not True
                   or not actor.reader._btn_visible_on_screen(button)
                   or not actor.reader._component_is_active(button, default_if_no_go=False)
                   for button in buttons.values())):
        return False
    if not bounds[0]:
        button = empty_button(actor.reader,panel,source[5])
        if not button or any(b.a == button.a for b in buttons.values()):
            return False
    return ctx.validate_snapshot()
