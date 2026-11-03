"""Render the app icons from the same geometry as static/video_downloader_logo.svg.

Writes static/icon.ico, static/apple-touch-icon.png and static/android-chrome-*.png.
Shapes are drawn once at high resolution and downscaled, so small sizes stay crisp.
"""
import os

try:  # Optional dependency: Pillow
    from PIL import Image, ImageDraw  # type: ignore
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore

MASTER = 1024
BG = (0x2A, 0x24, 0x1F, 255)
AMBER = (0xF0, 0xA0, 0x30, 255)
CREAM = (0xFF, 0xF3, 0xE0, 255)
STROKE = 9  # in 100-unit SVG space

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')


def _render_master():
    k = MASTER / 100
    img = Image.new('RGBA', (MASTER, MASTER), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def p(x, y):
        return (x * k, y * k)

    def dot(x, y, color):
        r = STROKE / 2 * k
        cx, cy = p(x, y)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)

    def line(a, b, color):
        draw.line([p(*a), p(*b)], fill=color, width=round(STROKE * k))

    def arc(cx, cy, r, start, end, color):
        outer = r + STROKE / 2
        draw.arc([p(cx - outer, cy - outer), p(cx + outer, cy + outer)],
                 start, end, fill=color, width=round(STROKE * k))

    draw.rounded_rectangle([0, 0, MASTER - 1, MASTER - 1], radius=23 * k, fill=BG)

    # Down-pointing play triangle with rounded corners
    tri = [(38, 26), (62, 26), (50, 44)]
    draw.polygon([p(*v) for v in tri], fill=AMBER)
    for a, b in zip(tri, tri[1:] + tri[:1]):
        line(a, b, AMBER)
    for v in tri:
        dot(*v, AMBER)

    # Tray the video drops into
    line((28, 52), (28, 61), CREAM)
    arc(39, 61, 11, 90, 180, CREAM)
    line((39, 72), (61, 72), CREAM)
    arc(61, 61, 11, 0, 90, CREAM)
    line((72, 61), (72, 52), CREAM)
    dot(28, 52, CREAM)
    dot(72, 52, CREAM)
    return img


def create_video_downloader_icon():
    if Image is None or ImageDraw is None:
        raise ImportError("Pillow 未安装，执行: pip install Pillow")
    master = _render_master()

    def sized(size):
        return master.resize((size, size), Image.LANCZOS)

    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    sized(256).save(os.path.join(STATIC_DIR, 'icon.ico'), format='ICO',
                    sizes=[(s, s) for s in ico_sizes])
    sized(180).save(os.path.join(STATIC_DIR, 'apple-touch-icon.png'))
    sized(192).save(os.path.join(STATIC_DIR, 'android-chrome-192x192.png'))
    sized(512).save(os.path.join(STATIC_DIR, 'android-chrome-512x512.png'))
    print(f"Wrote icon.ico ({ico_sizes}), apple-touch-icon.png and android-chrome PNGs to {STATIC_DIR}")


if __name__ == "__main__":
    try:
        create_video_downloader_icon()
        print("Icon created successfully!")
    except ImportError:
        print("PIL (Pillow) is required. Install with: pip install Pillow")
    except Exception as e:
        print(f"Error creating icon: {e}")
