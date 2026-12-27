"""YGOPro's system texts (strings.conf) a frame can name, by their numbers in it: the k-th of SYSTEM is 16 + k, 1 an option shown
without a text, 255 a text that is none of them, which no valid frame has."""

FIRST, UNKNOWN = 16, 255
SYSTEM = (
    1, 30, 31, 80, 81, 90, 91, 92, 93, 94, 95, 96, 97, 98, 200, 203, 210, 218, 219, 220, 221, 222,
    1050, 1051, 1052, 1054, 1055, 1056, 1057, 1058, 1059, 1060, 1061, 1062, 1063, 1064, 1066, 1067, 1068, 1069, 1070,
    1071, 1072, 1073, 1074, 1075, 1076, 1080, 1081, 1150, 1151, 1152, 1153, 1154, 1155, 1156, 1157, 1158, 1159, 1160,
    1161, 1162, 1163, 1164, 1165, 1166, 1167, 1168, 1169, 1190, 1191, 1192, 1193, 1621, 1622,
    1213, 1214, 10, 66, 1104, 1623,
    2, 3, 4, 5, 6, 7, 11, 12, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 40, 41, 42, 43, 44, 60, 61, 62, 63, 64, 65, 67,
    70, 71, 72, 100, 101, 102, 103, 201, 202, 204, 205, 206, 207, 208, 209, 211, 212, 213, 214, 215, 216, 217, 223,
    224, 225, *range(500, 535), *range(549, 557), *range(560, 576),
)
NUMBERS = {text: FIRST + k for k, text in enumerate(SYSTEM)}
PLACED = 1160  # of a command: the card is placed in a Pendulum Zone, which is no effect of it
USES = 31, 94, 95, 96, 97, 218, 219, 220  # of "use this effect?": which use that activates nothing


def system(text):
    return NUMBERS.get(text, UNKNOWN)
