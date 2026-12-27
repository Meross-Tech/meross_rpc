"""MS700 display setting frames."""
import asyncio
import hashlib
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from .ms700_symbols import draw_symbol
from .protocol import build_tlv, crc16_ccitt_false

WRITE_UUID = "99e7be30-0002-4c6b-98a2-70fcb3471a72"
NOTIFY_UUID = "99e7be30-0003-4c6b-98a2-70fcb3471a72"


def frame(sequence, command, payload, mode):
    body = bytes((0x10, sequence)) + build_tlv(command, payload)
    body += build_tlv(1, bytes((mode,)))
    return bytes.fromhex("55aaf0") + len(body).to_bytes(2, "big") + body + crc16_ccitt_false(body).to_bytes(2, "big") + bytes.fromhex("aa55")


async def settings(client, notifications, sequence, changes=None):
    command = 0xF6 if changes is not None else 0x02
    payload = bytes.fromhex("f6") if changes is None else bytes(value for pair in changes.items() for value in pair)
    request = frame(sequence, command, payload, 6)
    await client.write_gatt_char(WRITE_UUID, request, response=True)
    async with asyncio.timeout(8):
        while True:
            reply = await notifications.get()
            if reply[:3] != bytes.fromhex("55aaf0") or reply[6:8] != bytes((sequence, 0xF6)):
                continue
            if len(reply) < 18 or reply[-2:] != bytes.fromhex("aa55"):
                raise ValueError("Unvollständige F6-Antwort")
            length = int.from_bytes(reply[8:10], "big")
            if length % 2 or len(reply) != length + 18 or crc16_ccitt_false(reply[5:-4]) != int.from_bytes(reply[-4:-2], "big"):
                raise ValueError("Ungültige F6-Antwort")
            return dict(zip(reply[10:10 + length:2], reply[11:10 + length:2]))

async def button_reply(client, notifications, sequence, command, payload):
    packet = frame(sequence, command, payload, 6)
    chunk_size = max(20, min(182, client.mtu_size - 3))
    for offset in range(0, len(packet), chunk_size):
        await client.write_gatt_char(WRITE_UUID, packet[offset:offset + chunk_size], response=True)
    async with asyncio.timeout(8):
        while True:
            reply = await notifications.get()
            if reply[6:8] != bytes((sequence, command)):
                continue
            if (len(reply) < 18 or reply[:3] != bytes.fromhex("55aaf0")
                    or reply[-2:] != bytes.fromhex("aa55")
                    or crc16_ccitt_false(reply[5:-4]) != int.from_bytes(reply[-4:-2], "big")):
                raise ValueError("Ungültige Antwort zur Tastenkonfiguration")
            length = int.from_bytes(reply[8:10], "big")
            if len(reply) != length + 18 or reply[-8:-4] != bytes.fromhex("03000100"):
                raise ValueError("Der MS700 hat die Tastenkonfiguration nicht bestätigt")
            return reply[10:10 + length]


async def read_button(client, notifications, sequence, page, button):
    payload = bytes((page, button, 1))
    records = await button_reply(client, notifications, sequence, 0xF4, payload)
    if len(records) != 37 or records[:3] != payload:
        raise ValueError("Unerwartete Antwort für die gewählte Taste")
    return records


async def configure_button(client, notifications, page, button, text=None, icon=None, symbol=None, saved_symbol=None):
    before = await read_button(client, notifications, 10, page, button)
    label = before[3:-1]
    if text is not None:
        encoded = text.encode("utf-8")
        if len(encoded) > 32 or bytes(1) in encoded:
            raise ValueError("Der Text darf höchstens 32 UTF-8-Bytes und kein Nullzeichen enthalten")
        label = encoded.ljust(33, bytes(1))
    desired = before[:3] + label + bytes((before[-1] if icon is None else icon,))
    after = before
    if desired != before:
        await button_reply(client, notifications, 13, 0xF5, desired)
        after = await read_button(client, notifications, 14, page, button)
        if after != desired:
            raise ValueError("Die gespeicherte Tastenkonfiguration entspricht nicht der Änderung")
    selected = symbol or ({1: "punkt", 2: "haken"}.get(icon) if icon is not None else saved_symbol)
    selected = selected or {1: "punkt", 2: "haken"}.get(after[-1])
    upload = text is not None or icon is not None or symbol is not None
    if upload:
        if selected is None:
            raise ValueError("Bitte ein Symbol aus der Bibliothek auswählen")
        label = after[3:-1].split(bytes(1), 1)[0].decode("utf-8", errors="replace")
        await upload_bitmap(client, notifications, page, button, render_button(label, selected))
    return {"symbol": selected, "bild_uebertragen": upload, "seite": page, "taste": button,
            "text": after[3:-1].split(bytes(1), 1)[0].decode("utf-8", errors="replace"),
            "symbolnummer": after[-1], "geaendert": after != before}

def render_button(label, symbol):
    image = Image.new("1", (128, 64), 0)
    draw = ImageDraw.Draw(image)
    draw_symbol(draw, symbol)
    font = ImageFont.load_default(size=13)
    lines = []
    remaining = label.strip()
    while remaining and len(lines) < 3:
        cut = len(remaining)
        while cut > 1 and draw.textlength(remaining[:cut], font=font) > 80:
            cut -= 1
        if cut < len(remaining) and " " in remaining[:cut]:
            cut = remaining.rfind(" ", 0, cut)
        lines.append(remaining[:cut].strip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        tail = lines[-1]
        while tail and draw.textlength(tail + "...", font=font) > 80:
            tail = tail[:-1]
        lines[-1] = tail + "..."
    for index, line in enumerate(lines):
        draw.text((45, 32 + (index - (len(lines) - 1) / 2) * 15), line,
                  font=font, fill=1, anchor="lm")
    output = BytesIO()
    image.save(output, format="BMP")
    header = bytes.fromhex("424d3e040000000000003e0000002800000080000000400000000100010000000000000000000000000000000000020000000000000000000000ffffff00")
    return header + output.getvalue()[62:]


async def upload_bitmap(client, notifications, page, button, bitmap):
    name = f"buttonImage_{page}_{button}_1.bmp".encode("ascii")
    block_size = 480
    metadata = (bytes((1,)) + name.ljust(32, bytes(1)) + len(bitmap).to_bytes(4, "big")
                + block_size.to_bytes(2, "big") + hashlib.sha256(bitmap).digest())
    if await button_reply(client, notifications, 21, 0x63, metadata) != bytes.fromhex("0200"):
        raise ValueError("Der MS700 hat den Bitmap-Upload abgelehnt")
    blocks = [bitmap[offset:offset + block_size] for offset in range(0, len(bitmap), block_size)]
    for index, block in enumerate(blocks):
        block_number = index.to_bytes(2, "big")
        payload = bytes((3,)) + len(blocks).to_bytes(2, "big") + block_number + block
        reply = await button_reply(client, notifications, 22 + index, 0x63, payload)
        # Firmware has returned both byte orders for the acknowledged index.
        expected = (bytes.fromhex("0400") + block_number,
                    bytes.fromhex("0400") + block_number[::-1])
        if reply not in expected:
            raise ValueError(
                f"Bitmap-Block {index + 1}/{len(blocks)}: Geräteantwort "
                f"{reply.hex(' ') or 'leer'}, erwartet Blockindex {index} "
                f"(BLE-MTU {client.mtu_size})"
            )


async def refresh_buttons(client, notifications, saved_symbols):
    """Read three button records per page in a single GATT session."""
    values = {}
    for page in (1, 2, 3):
        selectors = b"".join(bytes((page, button, 1)) for button in (1, 2, 3))
        records = await button_reply(client, notifications, 40 + page, 0xF4, selectors)
        if len(records) != 111:
            raise ValueError(f"Unerwartete Tastenkonfiguration für Seite {page}")
        for offset in range(0, len(records), 37):
            record = records[offset:offset + 37]
            button = offset // 37 + 1
            if record[:3] != bytes((page, button, 1)):
                raise ValueError(f"Unerwartete Tastenreihenfolge auf Seite {page}")
            slot = f"{page}.{button}"
            values[f"text.{slot}"] = record[3:-1].split(bytes(1), 1)[0].decode("utf-8", errors="replace")
            values[f"symbol.{slot}"] = saved_symbols.get(slot) or {1: "punkt", 2: "haken"}.get(record[-1])
    return values
