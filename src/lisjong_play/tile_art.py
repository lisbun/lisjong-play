"""牌・パネル画像を合成する、Tk非依存のpixel処理。

vendored牌画像(600x800)は絵柄だけで、牌の地・厚み・角丸を持たない。Tkの
`PhotoImage`は間引き縮小しかできず回転もできないため、表示sizeと向きごとの
牌画像をここで合成する。標準libraryだけを使い、外部の画像libraryへ依存しない。

ここが扱うのは画像だけで、牌の意味・合法性・局面は知らない。
"""

import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from math import floor, sqrt, sumprod
from typing import Literal

Color = tuple[int, int, int]
TileVariant = Literal["normal", "tsumogiri", "called", "disabled", "highlight"]

TILE_ASPECT = 1.36
_DEPTH_RATIO = 0.15
_FACE_WIDTH_RATIO = 0.82
_STANDING_RATIO = 0.62

IVORY: Color = (253, 250, 241)
IVORY_SIDE: Color = (214, 205, 184)
BACK: Color = (222, 146, 46)
BACK_SIDE: Color = (170, 101, 24)
_OUTLINE: Color = (58, 47, 32)
_OUTLINE_ALPHA = 150

# 牌面へ乗算する色。ツモ切りは灰色、選べない牌は暗く、強調は黄色へ寄せる。
_VARIANT_TINT: dict[str, Color] = {
    "normal": (255, 255, 255),
    "tsumogiri": (186, 188, 194),
    "called": (255, 255, 255),
    "disabled": (138, 138, 144),
    "highlight": (255, 232, 140),
}
# 鳴かれて河から離れた牌は、半透明で「ここに捨てた」ことだけを残す。
_CALLED_ALPHA = 0.38

_BYTE_VALUES = bytes(range(256))


class RasterError(ValueError):
    """画像データが想定した形式・大きさではない場合。"""


@dataclass(frozen=True)
class Raster:
    """channelごとのplaneで持つRGBA画像。"""

    width: int
    height: int
    red: bytes
    green: bytes
    blue: bytes
    alpha: bytes

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise RasterError("raster size must be positive")
        expected = self.width * self.height
        if any(len(plane) != expected for plane in self.planes):
            raise RasterError("raster plane does not match its size")

    @property
    def planes(self) -> tuple[bytes, bytes, bytes, bytes]:
        return (self.red, self.green, self.blue, self.alpha)

    def pixel(self, x: int, y: int) -> tuple[int, int, int, int]:
        index = y * self.width + x
        return (
            self.red[index],
            self.green[index],
            self.blue[index],
            self.alpha[index],
        )


@dataclass(frozen=True)
class TileMetrics:
    """牌幅から決まる、牌面と厚みのpixel size。"""

    width: int
    height: int
    depth: int

    def footprint(self, quarter_turns: int) -> tuple[int, int]:
        """牌面(上面)が占める大きさ。厚みは含まない。"""
        if quarter_turns % 2:
            return (self.height, self.width)
        return (self.width, self.height)


def tile_metrics(width: int) -> TileMetrics:
    """牌幅(px)から、layoutと画像合成が共有する寸法を求める。"""
    if type(width) is not int or width < 4:
        raise RasterError("tile width must be an int of at least 4")
    return TileMetrics(
        width=width,
        height=round(width * TILE_ASPECT),
        depth=max(2, round(width * _DEPTH_RATIO)),
    )


def standing_size(width: int, quarter_turns: int) -> tuple[int, int]:
    """真上から見た、立てて伏せてある牌1枚の大きさ。"""
    depth = max(4, round(width * _STANDING_RATIO))
    return (depth, width) if quarter_turns % 2 else (width, depth)


def raster_from_ppm(data: bytes) -> Raster:
    """Tkが書き出すbinary PPM(P6)を読む。"""
    fields: list[bytes] = []
    position = 0
    while len(fields) < 4:
        while position < len(data) and data[position : position + 1].isspace():
            position += 1
        start = position
        while position < len(data) and not data[position : position + 1].isspace():
            position += 1
        if start == position:
            raise RasterError("truncated PPM header")
        fields.append(data[start:position])
    if fields[0] != b"P6" or fields[3] != b"255":
        raise RasterError("unsupported PPM format")
    width, height = int(fields[1]), int(fields[2])
    pixels = data[position + 1 :]
    if len(pixels) != width * height * 3:
        raise RasterError("PPM payload does not match its header")
    return Raster(
        width,
        height,
        pixels[0::3],
        pixels[1::3],
        pixels[2::3],
        b"\xff" * (width * height),
    )


def _average_bytes(first: bytes, second: bytes) -> bytes:
    """同じ長さの2列を、整数1個に詰めたまま要素ごとに平均する。"""
    a = int.from_bytes(first)
    b = int.from_bytes(second)
    mask = int.from_bytes(b"\x7f" * len(first))
    return ((a | b) - (((a ^ b) >> 1) & mask)).to_bytes(len(first))


def halve(raster: Raster) -> Raster:
    """縦横を半分にする。間引きではなく2x2平均なので細い線が欠けない。"""
    width, height = raster.width, raster.height
    if width % 2 or height % 2:
        raise RasterError("halving requires an even size")

    def reduce(plane: bytes) -> bytes:
        narrow = _average_bytes(plane[0::2], plane[1::2])
        half = width // 2
        rows = [narrow[index : index + half] for index in range(0, len(narrow), half)]
        return _average_bytes(b"".join(rows[0::2]), b"".join(rows[1::2]))

    return Raster(width // 2, height // 2, *(reduce(plane) for plane in raster.planes))


@cache
def _area_weights(source: int, target: int) -> tuple[tuple[int, int, tuple], ...]:
    """各出力位置が覆う入力範囲`[start, stop)`と、合計1の重み。"""
    scale = source / target
    spans = []
    for index in range(target):
        low, high = index * scale, (index + 1) * scale
        start = floor(low)
        stop = min(source, max(start + 1, -floor(-high)))
        raw = [
            min(high, position + 1) - max(low, position)
            for position in range(start, stop)
        ]
        total = sum(raw)
        spans.append((start, stop, tuple(value / total for value in raw)))
    return tuple(spans)


def resize(raster: Raster, width: int, height: int) -> Raster:
    """面積平均で任意sizeへ縮小する。"""
    if width <= 0 or height <= 0:
        raise RasterError("target size must be positive")
    if (width, height) == (raster.width, raster.height):
        return raster
    columns = _area_weights(raster.width, width)
    lines = _area_weights(raster.height, height)
    stride = raster.width

    def reduce(plane: bytes) -> bytes:
        output = bytearray()
        for start, stop, weights in lines:
            rows = [plane[y * stride : (y + 1) * stride] for y in range(start, stop)]
            line = [sumprod(weights, column) for column in zip(*rows, strict=True)]
            output += bytes(
                round(sumprod(part, line[left:right])) for left, right, part in columns
            )
        return bytes(output)

    first = raster.alpha[0]
    if raster.alpha.count(first) == len(raster.alpha):
        alpha = bytes((first,)) * (width * height)
    else:
        alpha = reduce(raster.alpha)
    return Raster(
        width,
        height,
        reduce(raster.red),
        reduce(raster.green),
        reduce(raster.blue),
        alpha,
    )


def rotate(raster: Raster, quarter_turns: int) -> Raster:
    """反時計回りに90度単位で回す。"""
    turns = quarter_turns % 4
    if turns == 0:
        return raster
    width = raster.width
    if turns == 2:
        return Raster(width, raster.height, *(p[::-1] for p in raster.planes))

    def turn(plane: bytes) -> bytes:
        columns = [plane[x::width] for x in range(width)]
        if turns == 1:
            return b"".join(reversed(columns))
        return b"".join(column[::-1] for column in columns)

    return Raster(raster.height, width, *(turn(plane) for plane in raster.planes))


@cache
def _scale_table(factor: int) -> bytes:
    """0..255を`factor / 255`倍する変換表。"""
    return bytes(value * factor // 255 for value in _BYTE_VALUES)


def _row_inset(height: int, radius: float, y: int) -> float:
    """角丸矩形のy行目で、左右の端から内側へ引っ込む長さ。"""
    distance = min(y, height - 1 - y) + 0.5
    if distance >= radius:
        return 0.0
    return radius - sqrt(max(0.0, radius * radius - (radius - distance) ** 2))


class _Surface:
    """行単位で塗り重ねる、書き換え可能なRGBA面。"""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        size = width * height
        self._planes = [bytearray(size) for _ in range(4)]

    def fill_span(
        self, y: int, left: float, right: float, color: Color, alpha: int = 255
    ) -> None:
        """`[left, right)`を塗る。端数は被覆率として隣と混ぜる。"""
        first, last = floor(left), -floor(-right)
        inner_start, inner_stop = -floor(-left), floor(right)
        base = y * self.width
        if inner_stop > inner_start:
            count = inner_stop - inner_start
            if alpha == 255:
                for plane, value in zip(self._planes, (*color, 255), strict=True):
                    plane[base + inner_start : base + inner_stop] = (
                        bytes((value,)) * count
                    )
            else:
                for x in range(inner_start, inner_stop):
                    self._blend(base + x, color, alpha)
        if first < inner_start:
            self._blend(base + first, color, round(alpha * (inner_start - left)))
        if inner_stop < last and inner_stop >= inner_start:
            self._blend(base + inner_stop, color, round(alpha * (right - inner_stop)))

    def _blend(self, index: int, color: Color, alpha: int) -> None:
        red, green, blue, opacity = self._planes
        below = opacity[index]
        result = alpha + below * (255 - alpha) // 255
        if result == 0:
            return
        for plane, value in zip((red, green, blue), color, strict=True):
            mixed = value * alpha * 255 + plane[index] * below * (255 - alpha)
            plane[index] = min(255, mixed // (result * 255))
        opacity[index] = result

    def multiply(self, image: Raster, left: int, top: int) -> None:
        """白地に描かれた絵柄を、下地の色を残したまま乗せる。"""
        for row in range(image.height):
            start = (top + row) * self.width + left
            source = row * image.width
            for plane, values in zip(
                self._planes, (image.red, image.green, image.blue), strict=False
            ):
                below = plane[start : start + image.width]
                above = values[source : source + image.width]
                if above.count(255) == image.width:
                    continue
                plane[start : start + image.width] = bytes(
                    a * b // 255 for a, b in zip(below, above, strict=True)
                )

    def finish(self, *, opacity: float = 1.0) -> Raster:
        red, green, blue, alpha = (bytes(plane) for plane in self._planes)
        if opacity < 1.0:
            alpha = alpha.translate(_scale_table(round(255 * opacity)))
        return Raster(self.width, self.height, red, green, blue, alpha)


def _tinted(color: Color, tint: Color, level: float = 1.0) -> Color:
    red, green, blue = (
        max(0, min(255, round(value * shade / 255 * level)))
        for value, shade in zip(color, tint, strict=True)
    )
    return (red, green, blue)


def _tile_body(
    width: int, height: int, depth: int, radius: float, surface: Color, tint: Color
) -> _Surface:
    """牌の地。上面と、画面手前側に見える厚み(側面 + 背の色)を描く。"""
    canvas = _Surface(width, height + depth)
    total = height + depth
    back_from = height + depth * 0.5
    side = _tinted(IVORY_SIDE if surface is IVORY else BACK_SIDE, tint)
    back = _tinted(BACK if surface is IVORY else IVORY_SIDE, tint, 0.92)
    for y in range(total):
        inset = _row_inset(total, radius, y)
        canvas.fill_span(y, inset, width - inset, _OUTLINE, _OUTLINE_ALPHA)
    for y in range(1, total - 1):
        inset = _row_inset(total - 2, radius, y - 1)
        color = back if y >= back_from else side
        canvas.fill_span(y, 1 + inset, width - 1 - inset, color)
    for y in range(1, height):
        inset = _row_inset(height - 1, radius, y - 1)
        # 上端を最も明るくし、手前へわずかに落として面の丸みを出す。
        color = _tinted(surface, tint, 1.0 - 0.05 * y / height)
        canvas.fill_span(y, 1 + inset, width - 1 - inset, color)
    return canvas


def compose_tile(
    face: Raster | None,
    width: int,
    *,
    quarter_turns: int = 0,
    variant: TileVariant = "normal",
) -> Raster:
    """絵柄を牌の地へ乗せた1枚。`face=None`は裏向きの牌。

    `face`は白地へ合成済みの絵柄を正立で渡す。厚みは牌の向きによらず画面の
    手前側に付くため、横向きの牌も卓に置かれて見える。
    """
    try:
        tint = _VARIANT_TINT[variant]
    except KeyError:
        raise RasterError(f"unknown tile variant: {variant!r}") from None
    metrics = tile_metrics(width)
    across, down = metrics.footprint(quarter_turns)
    canvas = _tile_body(
        across,
        down,
        metrics.depth,
        max(2.0, width * 0.12),
        BACK if face is None else IVORY,
        tint,
    )
    if face is not None:
        drawn_width = max(1, round(width * _FACE_WIDTH_RATIO))
        drawn_height = max(1, round(drawn_width * face.height / face.width))
        drawn_height = min(drawn_height, metrics.height - 2)
        drawing = rotate(resize(face, drawn_width, drawn_height), quarter_turns)
        canvas.multiply(
            drawing, (across - drawing.width) // 2, (down - drawing.height + 1) // 2
        )
    return canvas.finish(opacity=_CALLED_ALPHA if variant == "called" else 1.0)


def compose_standing_tile(width: int, *, quarter_turns: int = 0) -> Raster:
    """真上から見た、立てて伏せてある牌。背を卓の中央側へ向ける。

    `quarter_turns`は牌の持ち主の向き(0=手前, 1=右, 2=対面, 3=左)。
    """
    across, down = standing_size(width, 0)
    canvas = _Surface(across, down)
    radius = max(1.5, width * 0.1)
    for y in range(down):
        inset = _row_inset(down, radius, y)
        canvas.fill_span(y, inset, across - inset, _OUTLINE, _OUTLINE_ALPHA)
    for y in range(1, down - 1):
        inset = _row_inset(down - 2, radius, y - 1)
        color = BACK if y < down * 0.55 else IVORY_SIDE
        canvas.fill_span(y, 1 + inset, across - 1 - inset, color)
    return rotate(canvas.finish(), quarter_turns)


def compose_panel(
    width: int,
    height: int,
    *,
    radius: float,
    top: Color,
    bottom: Color,
    border: Color | None = None,
    opacity: float = 1.0,
) -> Raster:
    """縦gradientと角丸を持つパネル。ボタンや情報欄の背景に使う。"""
    if width < 2 or height < 2:
        raise RasterError("panel size must be at least 2x2")
    canvas = _Surface(width, height)
    radius = min(radius, width / 2, height / 2)
    if border is not None:
        for y in range(height):
            inset = _row_inset(height, radius, y)
            canvas.fill_span(y, inset, width - inset, border)
    margin = 0 if border is None else 1
    inner_height = height - 2 * margin
    for y in range(inner_height):
        ratio = y / max(1, inner_height - 1)
        red, green, blue = (
            round(a + (b - a) * ratio) for a, b in zip(top, bottom, strict=True)
        )
        inset = _row_inset(inner_height, max(0.0, radius - margin), y)
        canvas.fill_span(
            y + margin, margin + inset, width - margin - inset, (red, green, blue)
        )
    return canvas.finish(opacity=opacity)


def compose_fade(
    width: int, height: int, color: Color, alphas: tuple[int, int], *, vertical: bool
) -> Raster:
    """一方向へ透明度が変わる帯。卓の縁の陰影に使う。"""
    start, stop = alphas
    size = height if vertical else width
    ramp = bytes(
        round(start + (stop - start) * index / max(1, size - 1))
        for index in range(size)
    )
    alpha = (
        b"".join(bytes((value,)) * width for value in ramp)
        if vertical
        else ramp * height
    )
    count = width * height
    red, green, blue = (bytes((value,)) * count for value in color)
    return Raster(width, height, red, green, blue, alpha)


def compose_felt(size: int, color: Color, *, grain: int = 5) -> Raster:
    """継ぎ目なく並べられる、卓のフェルト地。

    乱数ではなく固定の漸化式で粒を作るため、毎回同じ画像になる。
    """
    state = 0x2545F491
    noise = bytearray()
    for _ in range(size * size):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        noise.append((state >> 16) % (2 * grain + 1))

    def channel(value: int) -> bytes:
        table = bytes(max(0, min(255, value + index - grain)) for index in _BYTE_VALUES)
        return bytes(noise).translate(table)

    red, green, blue = (channel(value) for value in color)
    return Raster(size, size, red, green, blue, b"\xff" * (size * size))


def encode_png(raster: Raster) -> bytes:
    """Tkの`PhotoImage(data=...)`が読めるRGBA PNGへ符号化する。"""
    count = raster.width * raster.height
    pixels = bytearray(count * 4)
    for channel, plane in enumerate(raster.planes):
        pixels[channel::4] = plane
    stride = raster.width * 4
    rows = b"".join(
        b"\x00" + pixels[start : start + stride]
        for start in range(0, len(pixels), stride)
    )
    header = struct.pack(">IIBBBBB", raster.width, raster.height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        _png_chunk(kind, payload)
        for kind, payload in (
            (b"IHDR", header),
            (b"IDAT", zlib.compress(rows, 1)),
            (b"IEND", b""),
        )
    )


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = zlib.crc32(kind + payload)
    return (
        struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)
    )


def hex_color(value: str) -> Color:
    """`#rrggbb`をRGBへ変換する。"""
    if len(value) != 7 or value[0] != "#":
        raise RasterError(f"color must be #rrggbb: {value!r}")
    red, green, blue = (int(value[index : index + 2], 16) for index in (1, 3, 5))
    return (red, green, blue)


__all__: Sequence[str] = [
    "Color",
    "Raster",
    "RasterError",
    "TileMetrics",
    "TileVariant",
    "compose_fade",
    "compose_felt",
    "compose_panel",
    "compose_standing_tile",
    "compose_tile",
    "encode_png",
    "halve",
    "hex_color",
    "raster_from_ppm",
    "resize",
    "rotate",
    "standing_size",
    "tile_metrics",
]
