"""Turn simple SVG elements into pencil lines, without the parts that are hidden."""
import math
import re

from PIL import Image, ImageDraw


MAX_POINTS = 4000
_ELEMENT = re.compile(r"\b(path|ellipse|circle|rect|line|polyline|polygon)\s+([^<>]*)")
_ATTRIBUTE = re.compile(r"([\w-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_NUMBER = re.compile(r"[\s,]*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_FLAG = re.compile(r"[\s,]*([01])")
_COUNTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_CURVE_STEP = 3  # canvas units between two points of a curve
_MASK_SCALE = 10


def _curve(points) -> list[tuple[float, float]]:
    """Points on a Bezier curve, without its start."""
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    steps = min(16, max(2, math.ceil(length / _CURVE_STEP)))
    result = []
    for step in range(1, steps + 1):
        t, level = step / steps, points
        while len(level) > 1:
            level = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(level, level[1:])]
        result.append(level[0])
    return result


def _ellipse(cx, cy, rx, ry, start=0.0, sweep=2 * math.pi, turn=0.0) -> list[tuple[float, float]]:
    steps = min(48, max(16, math.ceil(max(rx, ry) * abs(sweep) / _CURVE_STEP)))
    result = []
    for step in range(steps + 1):
        angle = start + sweep * step / steps
        x, y = rx * math.cos(angle), ry * math.sin(angle)
        result.append((cx + x * math.cos(turn) - y * math.sin(turn), cy + x * math.sin(turn) + y * math.cos(turn)))
    return result


def _arc(start, rx, ry, turn, large, sweep, end) -> list[tuple[float, float]]:
    """The arc of a path, as described in the SVG standard (appendix B.2.4)."""
    rx, ry, turn = abs(rx), abs(ry), math.radians(turn)
    if start == end or not rx or not ry:
        return [end]
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x = dx * math.cos(turn) + dy * math.sin(turn)
    y = -dx * math.sin(turn) + dy * math.cos(turn)
    size = (x / rx) ** 2 + (y / ry) ** 2
    if size > 1:
        rx, ry, size = rx * math.sqrt(size), ry * math.sqrt(size), 1
    factor = math.sqrt(max(0, 1 / size - 1)) * (-1 if large == sweep else 1)
    cx, cy = factor * rx * y / ry, -factor * ry * x / rx
    first = math.atan2((y - cy) / ry, (x - cx) / rx)
    angle = (math.atan2((-y - cy) / ry, (-x - cx) / rx) - first) % (2 * math.pi)
    if not sweep:
        angle -= 2 * math.pi
    middle = (
        cx * math.cos(turn) - cy * math.sin(turn) + (start[0] + end[0]) / 2,
        cx * math.sin(turn) + cy * math.cos(turn) + (start[1] + end[1]) / 2,
    )
    return _ellipse(*middle, rx, ry, first, angle, turn)[1:-1] + [end]


def _path(text: str) -> list[tuple[list, bool]]:
    """Return every part of a path as (points, closed)."""
    parts, points, at, command = [], [], 0, None
    here = start = control = (0.0, 0.0)
    previous = ""

    def number(pattern=_NUMBER):
        nonlocal at
        match = pattern.match(text, at)
        if not match:
            raise ValueError(f"The path could not be read near '{text[at:at + 20]}'.")
        at = match.end()
        return float(match[1])

    while text[at:].strip(" ,\t\r\n"):
        letter = re.match(r"[\s,]*([A-Za-z])", text[at:])
        if letter:
            command, at = letter[1], at + letter.end()
        elif command in (None, "Z", "z"):
            raise ValueError("A path must start with M.")
        kind = command.upper()
        if kind not in _COUNTS or (not points and not parts and kind != "M"):
            raise ValueError(f"The path command {command} cannot be used here.")
        if kind == "Z":
            if len(points) > 1:
                parts.append((points + [start], True))
            here, points, previous = start, [start], "Z"
            continue

        base = here if command.islower() else (0.0, 0.0)
        if kind == "A":
            rx, ry, turn = number(), number(), number()
            large, sweep = number(_FLAG), number(_FLAG)
            end = (base[0] + number(), base[1] + number())
            points += _arc(here, rx, ry, turn, large, sweep, end)
        elif kind in "HV":
            value = number()
            end = (base[0] + value, here[1]) if kind == "H" else (here[0], base[1] + value)
            points.append(end)
        else:
            given = [(base[0] + number(), base[1] + number()) for _ in range(_COUNTS[kind] // 2)]
            end = given[-1]
            if kind == "M":
                if len(points) > 1:
                    parts.append((points, False))
                points, start = [end], end
                command = "l" if command == "m" else "L"
            elif kind == "L":
                points.append(end)
            else:
                if kind in "ST":
                    # The first control point mirrors the last one of the curve before
                    mirrored = previous in ("CS" if kind == "S" else "QT") and previous
                    given.insert(0, (2 * here[0] - control[0], 2 * here[1] - control[1]) if mirrored else here)
                control = given[-2]
                points += _curve([here, *given])
        here, previous = end, kind
    if len(points) > 1:
        parts.append((points, False))
    return parts


def _element(name: str, attributes: dict[str, str]) -> list[tuple[list, bool]]:
    def value(key, default=0.0):
        match = _NUMBER.match(attributes.get(key, ""))
        return float(match[1]) if match else default

    if name == "path":
        return _path(attributes.get("d", ""))
    if name in ("circle", "ellipse"):
        rx, ry = (value("r"),) * 2 if name == "circle" else (value("rx"), value("ry"))
        return [(_ellipse(value("cx"), value("cy"), rx, ry), True)] if rx > 0 and ry > 0 else []
    if name == "rect":
        x, y, width, height = map(value, ("x", "y", "width", "height"))
        box = [(x, y), (x + width, y), (x + width, y + height), (x, y + height), (x, y)]
        return [(box, True)] if width > 0 and height > 0 else []
    if name == "line":
        return [([(value("x1"), value("y1")), (value("x2"), value("y2"))], False)]
    numbers = [float(n) for n in _NUMBER.findall(attributes.get("points", ""))]
    points = list(zip(numbers[::2], numbers[1::2]))
    if len(points) < 2:
        return []
    return [(points + points[:1], True)] if name == "polygon" else [(points, False)]


def _visible(points, covered) -> list[list[tuple[float, float]]]:
    """Cut a line where it is covered or leaves the canvas."""
    runs, run = [], []
    for index, (a, b) in enumerate(zip(points, points[1:])):
        steps = max(1, math.ceil(math.dist(a, b) * 2))
        for step in range(0 if index == 0 else 1, steps + 1):
            x, y = a[0] + (b[0] - a[0]) * step / steps, a[1] + (b[1] - a[1]) * step / steps
            if 0 <= x <= 100 and 0 <= y <= 100 and not covered.getpixel((round(x * _MASK_SCALE), round(y * _MASK_SCALE))):
                run.append(((x, y), step in (0, steps)))
            elif run:
                runs.append(run)
                run = []
    if run:
        runs.append(run)
    # Points in the middle of a straight line are not needed
    return [
        [point for i, (point, corner) in enumerate(run) if corner or i in (0, len(run) - 1)]
        for run in runs if len(run) > 1
    ]


def outlines(svg: str) -> list[list[tuple[float, float]]]:
    """
    Return the visible lines on a canvas from 0 to 100. A closed shape hides what comes
    before it, an open line hides nothing.
    """
    if "transform" in svg:
        raise ValueError("Do not use transform. Write the final positions.")
    elements = []
    for name, text in _ELEMENT.findall(svg):
        parts = _element(name, {key: a or b for key, a, b in _ATTRIBUTE.findall(text)})
        # An element that cannot be read must not disappear silently
        if not any(point != points[0] for points, _ in parts for point in points):
            raise ValueError(
                f"This element could not be read: {name} {text.strip()[:60]}. "
                'Write every element like <circle cx="50" cy="50" r="20"/>.'
            )
        if any(abs(value) > 1000 for points, _ in parts for point in points for value in point):
            raise ValueError("Every position must be between 0 and 100.")
        elements.append(parts)
    if not elements:
        raise ValueError('No shape was found. Write every element like <circle cx="50" cy="50" r="20"/>.')
    if sum(len(points) for parts in elements for points, _ in parts) > MAX_POINTS:
        raise ValueError("The drawing has too many details. Use fewer elements.")

    # From front to back, so that every line knows what lies over it
    size = 100 * _MASK_SCALE + 1
    covered, lines = Image.new("1", (size, size)), []
    pen = ImageDraw.Draw(covered)
    for parts in reversed(elements):
        lines = [run for points, _ in parts for run in _visible(points, covered)] + lines
        for points, closed in parts:
            if closed:
                pen.polygon([(x * _MASK_SCALE, y * _MASK_SCALE) for x, y in points], fill=1)
    if not lines:
        raise ValueError("Every position must be between 0 and 100.")
    return lines
