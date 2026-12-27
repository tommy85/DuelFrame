"""Smoke-test the regular Agent Ladder callback in a private test room."""


def choose(state):
    """Choose the first legal row. Replace this with your policy."""
    if not state.n:
        raise ValueError("empty action list")
    return 0
