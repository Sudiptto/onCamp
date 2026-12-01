"""Draw simple synthetic flyers for the flyer tests, so no binary fixtures are committed."""

import io

import zxingcpp
from PIL import Image, ImageDraw, ImageFont


def qr_image(text: str, scale: int = 8) -> Image.Image:
    code = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=scale)
    view = memoryview(code)
    return Image.frombytes("L", (view.shape[1], view.shape[0]), view.tobytes()).convert("RGB")


def make_flyer(lines: list[str], qr_text: str | None = None, size=(1080, 1350)) -> Image.Image:
    """A dark poster with big white text lines and an optional QR code in the corner."""
    image = Image.new("RGB", size, "#2b1d5c")
    draw = ImageDraw.Draw(image)
    y = 90
    for index, line in enumerate(lines):
        font = ImageFont.load_default(size=96 if index == 0 else 58)
        draw.text((70, y), line, font=font, fill="white")
        y += 140 if index == 0 else 95
    if qr_text:
        code = qr_image(qr_text)
        image.paste(code, (size[0] - code.width - 60, size[1] - code.height - 60))
    return image


def make_photo(size=(800, 800)) -> Image.Image:
    """Not a flyer: a flat gradient with no text."""
    image = Image.new("RGB", size)
    image.putdata([(x % 256, (x * 3) % 256, 120) for x in range(size[0] * size[1])])
    return image


def to_bytes(image: Image.Image, fmt: str = "JPEG") -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


# The flyer from issue #39, roughly: everything on the image, nothing in the caption.
SIP_N_CHAT_LINES = [
    "SIP N' CHAT",
    "Thursday, December 3",
    "4:00 PM - 6:00 PM",
    "Hunter West 714",
    "Free boba + snacks!",
]
