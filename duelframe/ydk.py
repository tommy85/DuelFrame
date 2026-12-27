"""The agent-ladder turn directive is independent of deck identity."""


def turn_of(text):
    """Use the first #turn line, following agent-ladder's turn_of and validation."""
    for line in text.replace("：", ":").splitlines():
        name, _, value = line.partition(":")
        if name.strip(" \t\ufeff").lower() == "#turn":
            turn = value.strip().lower()
            if turn not in ("first", "second"):
                raise ValueError("#turn: 后面要写 first（先攻）或 second（后攻）")
            return turn
    return "first"
