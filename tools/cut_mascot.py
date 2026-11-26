"""Cut the four Fino poses out of the 2x2 mascot sheet as die-cut stickers.

    pip install pillow
    python tools/cut_mascot.py "Maskottchen/Fino im Restaurant-Abenteuer.png"

Writes docs/assets/fino/{menu,essen,kochen,servieren}.webp (+ favicon PNGs).
The white background is removed by flood-filling from the image border, so white
fur *inside* the outlines stays white. A white sticker border is then added
around the silhouette, which also hides any anti-aliasing fringe.
"""
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "assets" / "fino"
POSES = ["menu", "essen", "kochen", "servieren"]  # sheet order: TL, TR, BL, BR
BORDER = 9          # sticker border in px (at sheet resolution)
MAX_W = 420         # output width (≈2x the largest CSS size)


def cutout(tile: Image.Image) -> Image.Image:
    rgb = tile.convert("RGB")
    # 255 where the pixel is near-white (candidate background)
    gray = rgb.convert("L")
    sat = ImageChops.subtract(
        ImageChops.lighter(ImageChops.lighter(*rgb.split()[:2]), rgb.split()[2]),
        ImageChops.darker(ImageChops.darker(*rgb.split()[:2]), rgb.split()[2]),
    )
    near_white = Image.eval(gray, lambda v: 255 if v > 232 else 0)
    low_sat = Image.eval(sat, lambda v: 255 if v < 24 else 0)
    cand = ImageChops.multiply(near_white, low_sat)

    # flood-fill background from every border pixel that is near-white
    mark = cand.copy()
    w, h = mark.size
    px = mark.load()
    for x in range(w):
        for y in (0, h - 1):
            if px[x, y] == 255:
                ImageDraw.floodfill(mark, (x, y), 128)
    for y in range(h):
        for x in (0, w - 1):
            if px[x, y] == 255:
                ImageDraw.floodfill(mark, (x, y), 128)
    alpha = Image.eval(mark, lambda v: 0 if v == 128 else 255)
    # close pin-holes and drop specks
    alpha = alpha.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))

    # sticker border: dilate, round off, threshold
    border = alpha.filter(ImageFilter.MaxFilter(2 * BORDER + 1)).filter(ImageFilter.GaussianBlur(3))
    border = Image.eval(border, lambda v: 255 if v > 110 else int(v * 2.3))

    sticker = Image.new("RGBA", tile.size, (255, 255, 255, 0))
    sticker.putalpha(border)
    art = rgb.convert("RGBA")
    art.putalpha(alpha)
    sticker.alpha_composite(art)
    return sticker.crop(border.getbbox())


def main(sheet_path: str) -> None:
    sheet = Image.open(sheet_path)
    W, H = sheet.size
    OUT.mkdir(parents=True, exist_ok=True)
    tiles = [(0, 0), (W // 2, 0), (0, H // 2), (W // 2, H // 2)]
    for name, (x, y) in zip(POSES, tiles):
        s = cutout(sheet.crop((x, y, x + W // 2, y + H // 2)))
        if s.width > MAX_W:
            s = s.resize((MAX_W, round(s.height * MAX_W / s.width)), Image.LANCZOS)
        s.save(OUT / f"{name}.webp", quality=88, method=6)
        print(f"{name}.webp {s.size}")

    # favicon / touch icon: Fino's head from the "essen" pose, on the brand ink colour
    essen = cutout(sheet.crop(tiles[1] + (tiles[1][0] + W // 2, tiles[1][1] + H // 2)))
    hw = essen.width
    head = essen.crop((int(hw * 0.15), 0, int(hw * 0.83), int(essen.height * 0.60)))
    for size, fname in ((180, "apple-touch-icon.png"), (64, "favicon.png")):
        bg = Image.new("RGBA", (size, size), (241, 241, 238, 255))
        h2 = head.copy()
        h2.thumbnail((int(size * 0.92), int(size * 0.92)), Image.LANCZOS)
        bg.alpha_composite(h2, ((size - h2.width) // 2, (size - h2.height) // 2))
        bg.save(OUT / fname)
        print(fname)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "Maskottchen" / "Fino im Restaurant-Abenteuer.png"))
