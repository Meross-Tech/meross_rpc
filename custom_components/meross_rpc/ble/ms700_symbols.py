"""Monochrome line icons for the MS700 screen."""

from PIL import Image

from .ms700_symbol_masks import MASKS

LEGACY_SYMBOLS = (
    "punkt", "haken", "licht", "glocke", "haus", "mond", "sonne",
    "herz", "musik", "tuer", "fenster", "steckdose", "ventilator",
    "hoch", "runter", "stopp",
)

SYMBOLS = (*MASKS, *LEGACY_SYMBOLS)


def draw_symbol(draw, symbol):
    """Draw a symbol in the left-hand portion of the bitmap."""
    if symbol in MASKS:
        mask = Image.frombytes("1", (36, 38), bytes.fromhex(MASKS[symbol]))
        draw.bitmap((5, 12), mask, fill=1)
    elif symbol == "punkt":
        draw.ellipse((6, 14, 40, 48), outline=1, width=2)
        draw.ellipse((20, 28, 26, 34), fill=1)
    elif symbol == "haken":
        draw.ellipse((6, 14, 40, 48), outline=1, width=2)
        draw.line([(13, 30), (21, 38), (33, 23)], fill=1, width=3)
    elif symbol == "licht":
        draw.arc((12, 16, 34, 37), 135, 405, fill=1, width=2)
        draw.line([(15, 33), (19, 39), (19, 44), (27, 44), (27, 39), (31, 33)], fill=1, width=2)
        draw.line((21, 47, 25, 47), fill=1, width=2)
    elif symbol == "glocke":
        draw.arc((13, 17, 33, 39), 180, 360, fill=1, width=2)
        draw.line([(13, 27), (12, 35), (8, 41), (38, 41), (34, 35), (33, 27)], fill=1, width=2)
        draw.arc((19, 39, 27, 48), 0, 180, fill=1, width=2)
    elif symbol == "haus":
        draw.line([(6, 30), (23, 16), (40, 30)], fill=1, width=3)
        draw.line([(11, 28), (11, 46), (35, 46), (35, 28)], fill=1, width=2)
        draw.rectangle((20, 36, 26, 46), outline=1, width=2)
    elif symbol == "mond":
        draw.ellipse((10, 15, 38, 47), fill=1)
        draw.ellipse((21, 11, 43, 38), fill=0)
    elif symbol == "sonne":
        draw.ellipse((15, 23, 31, 39), outline=1, width=2)
        for start, end in [((23, 14),(23, 20)), ((23, 42),(23, 48)),
                           ((6, 31),(12, 31)), ((34, 31),(40, 31)),
                           ((11, 19),(15, 23)), ((31, 39),(35, 43)),
                           ((11, 43),(15, 39)), ((31, 23),(35, 19))]:
            draw.line((start, end), fill=1, width=2)
    elif symbol == "herz":
        draw.ellipse((9, 20, 25, 35), fill=1)
        draw.ellipse((21, 20, 37, 35), fill=1)
        draw.polygon([(9, 28), (37, 28), (23, 46)], fill=1)
    elif symbol == "musik":
        draw.line([(18, 39), (18, 21), (33, 17), (33, 34)], fill=1, width=3)
        draw.ellipse((10, 35, 19, 43), fill=1)
        draw.ellipse((25, 30, 34, 38), fill=1)
    elif symbol == "tuer":
        draw.rectangle((12, 16, 34, 47), outline=1, width=2)
        draw.line([(15, 18), (30, 22), (30, 42), (15, 46), (15, 18)], fill=1, width=2)
        draw.point((26, 32), fill=1)
    elif symbol == "fenster":
        draw.rectangle((8, 17, 38, 45), outline=1, width=2)
        draw.line((23, 18, 23, 44), fill=1, width=2)
        draw.line((9, 31, 37, 31), fill=1, width=2)
    elif symbol == "steckdose":
        draw.ellipse((7, 15, 39, 47), outline=1, width=2)
        draw.ellipse((15, 28, 19, 32), fill=1)
        draw.ellipse((27, 28, 31, 32), fill=1)
    elif symbol == "ventilator":
        draw.ellipse((7, 15, 39, 47), outline=1, width=2)
        draw.ellipse((21, 29, 25, 33), fill=1)
        draw.ellipse((20, 19, 28, 29), fill=1)
        draw.ellipse((12, 30, 22, 38), fill=1)
        draw.ellipse((24, 32, 34, 40), fill=1)
    elif symbol == "hoch":
        draw.line([(10, 34), (23, 20), (36, 34)], fill=1, width=3)
        draw.line((23, 21, 23, 44), fill=1, width=3)
    elif symbol == "runter":
        draw.line([(10, 30), (23, 44), (36, 30)], fill=1, width=3)
        draw.line((23, 20, 23, 43), fill=1, width=3)
    elif symbol == "stopp":
        draw.rectangle((12, 20, 34, 42), fill=1)
