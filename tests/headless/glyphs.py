"""Compare demo label pixels to native Cairo at the requested device scale."""

from io import BytesIO
import cairo
from PIL import Image, ImageChops


def check_mute_glyphs(image, actor, monitor, scale, output):
    reference = cairo.ImageSurface(
        cairo.FORMAT_ARGB32, round(200 * scale), round(80 * scale)
    )
    reference.set_device_scale(scale, scale)
    cr = cairo.Context(reference)
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgb(0.12, 0.38, 0.28)
    cr.rectangle(16, 16, 168, 48)
    cr.fill()
    cr.set_source_rgb(1, 1, 1)
    cr.select_font_face("sans-serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(20)
    extents = cr.text_extents("Mute")
    cr.move_to(
        100 - extents.width / 2 - extents.x_bearing,
        40 - extents.height / 2 - extents.y_bearing,
    )
    cr.show_text("Mute")
    reference.write_to_png(str(output))
    buffer = BytesIO()
    reference.write_to_png(buffer)
    native = Image.open(buffer).convert("RGB")
    x, y = (
        round((actor["x"] - monitor["x"]) * scale),
        round((actor["y"] - monitor["y"]) * scale),
    )
    actual = image.crop((x, y, x + native.width, y + native.height)).convert("RGB")
    box = tuple(round(v * scale) for v in (68, 24, 132, 56))
    diff = ImageChops.difference(actual.crop(box), native.crop(box))
    assert diff.getbbox() is None, ("native glyph mismatch", scale, diff.getbbox())
    background = native.getpixel((round(20 * scale), round(20 * scale)))
    glyph_pixels = sum(
        pixel not in (background, (255, 255, 255))
        for pixel in native.crop(box).getdata()
    )
    return {"scale": scale, "glyph_pixels": glyph_pixels, "max_channel_error": 0}
