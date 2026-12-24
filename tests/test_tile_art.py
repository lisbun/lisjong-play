"""牌画像の合成をpixel単位で検証する。"""

import struct
import unittest
import zlib

from lisjong_play.tile_art import (
    Raster,
    RasterError,
    compose_fade,
    compose_felt,
    compose_panel,
    compose_standing_tile,
    compose_tile,
    encode_png,
    halve,
    hex_color,
    raster_from_ppm,
    resize,
    rotate,
    standing_size,
    tile_metrics,
)


def solid(width: int, height: int, color=(255, 255, 255), alpha: int = 255) -> Raster:
    count = width * height
    return Raster(
        width, height, *(bytes((value,)) * count for value in (*color, alpha))
    )


def gray(width: int, height: int, values) -> Raster:
    plane = bytes(values)
    return Raster(width, height, plane, plane, plane, bytes([255]) * len(plane))


def decode_png(data: bytes) -> tuple[int, int, list[tuple[int, ...]]]:
    """testに必要な、8bit RGBA・filter 0だけの復号。"""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    position, width, height, body = 8, 0, 0, b""
    while position < len(data):
        (length,) = struct.unpack(">I", data[position : position + 4])
        kind = data[position + 4 : position + 8]
        payload = data[position + 8 : position + 8 + length]
        (checksum,) = struct.unpack(
            ">I", data[position + 8 + length : position + 12 + length]
        )
        assert checksum == zlib.crc32(kind + payload)
        if kind == b"IHDR":
            width, height, depth, color = struct.unpack(">IIBB", payload[:10])
            assert (depth, color) == (8, 6)
        elif kind == b"IDAT":
            body += payload
        position += 12 + length
    raw = zlib.decompress(body)
    pixels = []
    for y in range(height):
        row = raw[y * (width * 4 + 1) : (y + 1) * (width * 4 + 1)]
        assert row[0] == 0
        pixels += [tuple(row[1 + x * 4 : 5 + x * 4]) for x in range(width)]
    return width, height, pixels


class RasterTest(unittest.TestCase):
    def test_plane_sizes_must_match(self) -> None:
        with self.assertRaises(RasterError):
            Raster(2, 2, b"123", b"1234", b"1234", b"1234")
        with self.assertRaises(RasterError):
            Raster(0, 1, b"", b"", b"", b"")

    def test_reads_binary_ppm(self) -> None:
        image = raster_from_ppm(b"P6\n2 1\n255\n\x01\x02\x03\x04\x05\x06")
        self.assertEqual((1, 2, 3, 255), image.pixel(0, 0))
        self.assertEqual((4, 5, 6, 255), image.pixel(1, 0))

    def test_malformed_ppm_fails_closed(self) -> None:
        for data in (
            b"P5\n1 1\n255\n\x00",
            b"P6\n2 2\n255\n\x00",
            b"P6\n1 1\n65535\n" + b"\x00" * 6,
        ):
            with self.subTest(data=data), self.assertRaises(RasterError):
                raster_from_ppm(data)

    def test_halving_and_resizing_average_the_source(self) -> None:
        source = gray(4, 2, [0, 100, 200, 200, 100, 200, 200, 200])
        self.assertEqual((100, 200), tuple(halve(source).red))
        self.assertEqual((100, 200), tuple(resize(source, 2, 1).red))

    def test_a_flat_color_survives_any_resize(self) -> None:
        source = solid(30, 41, (12, 200, 77))
        for size in ((7, 9), (29, 40), (13, 41)):
            with self.subTest(size=size):
                self.assertEqual(
                    {(12, 200, 77, 255)},
                    {
                        resize(source, *size).pixel(x, y)
                        for x in range(size[0])
                        for y in range(size[1])
                    },
                )

    def test_a_quarter_turn_is_counterclockwise_and_four_turns_are_identity(
        self,
    ) -> None:
        source = gray(2, 3, range(6))
        turned = rotate(source, 1)
        self.assertEqual((3, 2), (turned.width, turned.height))
        # 右上の画素は、反時計回りで左上へ移る。
        self.assertEqual(source.pixel(1, 0), turned.pixel(0, 0))
        self.assertEqual(source, rotate(rotate(source, 1), 3))
        self.assertEqual(rotate(source, 2), rotate(turned, 1))

    def test_png_round_trips_every_pixel(self) -> None:
        source = Raster(
            2, 2, b"\x01\x02\x03\x04", b"\x05" * 4, b"\x06" * 4, b"\x00\x7f\x80\xff"
        )
        width, height, pixels = decode_png(encode_png(source))
        self.assertEqual((2, 2), (width, height))
        self.assertEqual(
            [source.pixel(x, y) for y in range(2) for x in range(2)], pixels
        )


class TileCompositionTest(unittest.TestCase):
    face = solid(30, 40, (10, 10, 10))

    def test_the_image_covers_the_face_and_its_depth_in_every_direction(self) -> None:
        metrics = tile_metrics(30)
        for turns in range(4):
            with self.subTest(turns=turns):
                image = compose_tile(self.face, 30, quarter_turns=turns)
                across, down = metrics.footprint(turns)
                self.assertEqual(
                    (across, down + metrics.depth), (image.width, image.height)
                )

    def test_corners_are_transparent_and_the_center_is_opaque(self) -> None:
        image = compose_tile(self.face, 30)
        self.assertEqual(0, image.pixel(0, 0)[3])
        self.assertEqual(255, image.pixel(15, 20)[3])

    def test_states_are_visibly_different_on_the_same_tile(self) -> None:
        blank = solid(30, 40)
        normal = compose_tile(blank, 30).pixel(15, 6)
        gray_tile = compose_tile(blank, 30, variant="tsumogiri").pixel(15, 6)
        called = compose_tile(blank, 30, variant="called").pixel(15, 6)
        highlight = compose_tile(blank, 30, variant="highlight").pixel(15, 6)

        self.assertLess(sum(gray_tile[:3]), sum(normal[:3]) - 100)
        self.assertLess(called[3], 128)
        self.assertLess(highlight[2], normal[2] - 60)

    def test_a_face_down_tile_does_not_need_a_face(self) -> None:
        back = compose_tile(None, 30)
        self.assertNotEqual(
            back.pixel(15, 20)[:3], compose_tile(solid(30, 40), 30).pixel(15, 20)[:3]
        )

    def test_standing_tiles_match_their_declared_size(self) -> None:
        for turns in range(4):
            with self.subTest(turns=turns):
                image = compose_standing_tile(28, quarter_turns=turns)
                self.assertEqual(standing_size(28, turns), (image.width, image.height))

    def test_too_narrow_tiles_are_rejected(self) -> None:
        for width in (0, 3, 20.5):
            with self.subTest(width=width), self.assertRaises(RasterError):
                tile_metrics(width)  # type: ignore[arg-type]


class SurfaceTest(unittest.TestCase):
    def test_a_panel_blends_from_top_to_bottom_with_round_corners(self) -> None:
        panel = compose_panel(20, 20, radius=6, top=(200, 0, 0), bottom=(0, 0, 200))
        self.assertEqual(0, panel.pixel(0, 0)[3])
        self.assertGreater(panel.pixel(10, 1)[0], panel.pixel(10, 18)[0])

    def test_panel_opacity_scales_the_whole_panel(self) -> None:
        panel = compose_panel(
            10, 10, radius=0, top=(1, 2, 3), bottom=(1, 2, 3), opacity=0.5
        )
        self.assertAlmostEqual(128, panel.pixel(5, 5)[3], delta=1)

    def test_a_fade_changes_only_along_its_direction(self) -> None:
        fade = compose_fade(4, 3, (0, 0, 0), (0, 100), vertical=True)
        self.assertEqual([0, 50, 100], [fade.pixel(0, y)[3] for y in range(3)])
        self.assertEqual(fade.pixel(0, 1), fade.pixel(3, 1))

    def test_the_felt_is_reproducible(self) -> None:
        self.assertEqual(compose_felt(16, (30, 90, 70)), compose_felt(16, (30, 90, 70)))

    def test_hex_colors(self) -> None:
        self.assertEqual((255, 128, 0), hex_color("#ff8000"))
        for value in ("ff8000", "#ff80", "#gg0000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                hex_color(value)


if __name__ == "__main__":
    unittest.main()
