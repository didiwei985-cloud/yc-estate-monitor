import re
import unicodedata

ROOM_NUMBER = re.compile(r"(?:(?P<unit>[0-9]{1,3})\s*单元\s*[-‐‑–—]\s*)?(?P<door>[0-9]{3,4})")
UNIT_NUMBER = re.compile(r"([0-9]{1,3})(?:\s*单元)?")


def room_position(number, unit=None, floors=None):
    """Read the unit and floor encoded in a public door number, keeping source text separate."""
    room = ROOM_NUMBER.fullmatch(unicodedata.normalize("NFKC", number or "").strip())
    unit_text = unicodedata.normalize("NFKC", unit or "").strip()
    unit_match = UNIT_NUMBER.fullmatch(unit_text)
    if unit_match:
        unit_text = str(int(unit_match[1]))
    if not unit_text and room and room["unit"]:
        unit_text = str(int(room["unit"]))
    floor = int(room["door"][:-2]) if room else 0
    return unit_text or None, floor if 0 < floor <= (floors or 99) else None


def with_room_position(room, floors=None):
    unit, floor = room_position(room.get("number"), room.get("unit"), floors)
    if room.get("graph_position") or room.get("floor") is not None:
        return {**room, "unit": unit}
    return {**room, "unit": unit, "floor": floor, "floor_basis": "number" if floor is not None else None}
