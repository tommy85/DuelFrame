"""Public dialog controls shared by the reader and the UI audit."""
from .il2cpp import OwnedRef


# These controllers may supply a decision prompt. Order matters while
# a panel is being replaced. A notice still needs exclusive visibility.
PROMPT_PANELS = (
    "confirmDialog", "selectDialog", "okDialog", "infoDialog",
    "pullDownDialog", "diceDialog", "coinDialog",
)
ACKNOWLEDGEMENTS = {"Ok": "okDialog", "Info": "infoDialog"}
PANEL_TYPES = {
    "confirmDialog": "DuelConfirmDialog",
    "selectDialog": "DuelSelectDialog",
    "okDialog": "DuelOkDialog",
    "infoDialog": "DuelInfoDialog",
    "pullDownDialog": "DuelPullDownDialog",
    "diceDialog": "DuelDiceDialog",
    "coinDialog": "DuelCoinDialog",
    "ritualDialog": "DuelRitualDialog",
    "choiceFirstPlayer": "ChoiceFirstPlayerDialog",
    "messageDialogNoResponse": "MessageDialog",
    "messageDialogNoOperation": "MessageDialog",
}


def blocked(worker, source):
    """Only the requested acknowledgement may occupy the screen."""
    if source not in ACKNOWLEDGEMENTS.values() or not isinstance(worker, OwnedRef):
        return True
    unavailable = object()
    for key in PANEL_TYPES:
        if key == source:
            continue
        # A true null is absent. A failed read is not evidence of absence.
        panel = worker.try_get(key, unavailable)
        if panel is not None and (not isinstance(panel, OwnedRef) or panel.try_get("isShowing") is not False):
            return True
    return False
