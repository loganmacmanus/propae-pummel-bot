"""Draws assets/icon.ico: a brown Propae popping out of a hole under a hammer."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "assets"


def draw(size: int = 256) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, s - 4, s - 4], radius=s // 5, fill=(29, 28, 38, 255),
                        outline=(240, 138, 60, 255), width=max(2, s // 28))
    u = s / 16
    # hole (cyan rimmed, like the machine)
    d.ellipse([2.5 * u, 10.6 * u, 13.5 * u, 14.2 * u], fill=(63, 182, 255, 255))
    d.ellipse([3.1 * u, 11.0 * u, 12.9 * u, 13.8 * u], fill=(10, 10, 16, 255))
    # Propae body
    d.rounded_rectangle([5.2 * u, 6.0 * u, 10.8 * u, 12.6 * u], radius=int(2.8 * u),
                        fill=(165, 121, 90, 255))
    # eyes
    for ex in (6.6, 9.0):
        d.ellipse([ex * u - 0.9 * u, 7.6 * u, ex * u + 0.9 * u, 9.4 * u], fill=(250, 246, 240, 255))
        d.ellipse([ex * u - 0.45 * u, 8.2 * u, ex * u + 0.45 * u, 9.2 * u], fill=(150, 60, 20, 255))
    # beak
    d.rounded_rectangle([7.3 * u, 9.2 * u, 8.5 * u, 12.9 * u], radius=int(0.6 * u),
                        fill=(240, 110, 30, 255))
    # hammer: handle + head, tilted
    d.line([(12.8 * u, 2.6 * u), (9.2 * u, 6.6 * u)], fill=(60, 60, 72, 255), width=int(0.9 * u))
    head = [(10.2 * u, 1.2 * u), (14.6 * u, 4.6 * u), (13.0 * u, 6.6 * u), (8.6 * u, 3.2 * u)]
    d.polygon(head, fill=(240, 138, 60, 255))
    d.line([head[0], head[3]], fill=(255, 200, 150, 255), width=max(1, int(0.35 * u)))
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    big = draw(256)
    big.save(OUT / "icon.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32),
                                      (16, 16)])
    big.save(OUT / "icon.png")
    print("wrote", OUT / "icon.ico")
