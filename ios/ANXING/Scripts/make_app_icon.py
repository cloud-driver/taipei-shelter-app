"""產生安行圖示概念、正式圖示、登入標誌與 iOS 遮罩預覽。"""

import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
SCALE = 4
BLUE = (20, 90, 134)
GREEN = (30, 111, 80)
WHITE = (255, 255, 255)
PREVIEW_SIZES = (SIZE, 180, 60)
PREVIEW_BACKGROUNDS = ((240, 244, 247), (22, 28, 35))

Point = tuple[float, float]
Color = tuple[int, int, int]

PARK_VARIANTS: dict[str, tuple[Color, Color]] = {
    'Light': (GREEN, WHITE),
    'Dark': ((12, 35, 28), (76, 194, 146)),
    'Tinted': ((0, 0, 0), WHITE),
}


def circle(draw: ImageDraw.ImageDraw, center: Point, radius: float, color: Color) -> None:
    x, y = center
    draw.ellipse(
        tuple(round(value * SCALE) for value in (x - radius, y - radius, x + radius, y + radius)),
        fill=color,
    )


def stroke(draw: ImageDraw.ImageDraw, points: list[Point], width: int, color: Color) -> None:
    draw.line(
        [(round(x * SCALE), round(y * SCALE)) for x, y in points],
        fill=color,
        width=width * SCALE,
        joint='curve',
    )
    circle(draw, points[0], width / 2, color)
    circle(draw, points[-1], width / 2, color)


def cubic(start: Point, first: Point, second: Point, end: Point) -> list[Point]:
    """Sample a cubic Bézier segment in icon coordinates."""
    controls = (start, first, second, end)
    points = []
    for step in range(49):
        t = step / 48
        u = 1 - t
        weights = (u**3, 3 * u * u * t, 3 * u * t * t, t**3)
        x = sum(weight * x for weight, (x, _) in zip(weights, controls, strict=True))
        y = sum(weight * y for weight, (_, y) in zip(weights, controls, strict=True))
        points.append((x, y))
    return points


def park(draw: ImageDraw.ImageDraw) -> None:
    # The trail turns toward a tree marking the open-space destination.
    route = cubic((270, 756), (270, 639), (357, 600), (475, 600))
    route += cubic((475, 600), (548, 600), (628, 585), (671, 546))[1:]
    stroke(draw, route, 96, WHITE)
    stroke(draw, [(682, 354), (682, 442)], 58, WHITE)
    circle(draw, (682, 315), 95, WHITE)
    circle(draw, (615, 355), 64, WHITE)
    circle(draw, (749, 355), 64, WHITE)


def park_mark(draw: ImageDraw.ImageDraw, color: Color) -> None:
    # 步道從近處的寬入口平滑轉彎，朝樹的方向逐漸收窄。
    path = cubic((517, 514), (565, 583), (302, 653), (386, 807))
    path += cubic((620, 807), (478, 672), (623, 600), (573, 514))
    draw.polygon([(round(x * SCALE), round(y * SCALE)) for x, y in path], fill=color)
    stroke(draw, [(545, 353), (545, 453)], 58, color)
    circle(draw, (545, 312), 103, color)
    circle(draw, (462, 347), 72, color)
    circle(draw, (628, 347), 72, color)


def shelter(draw: ImageDraw.ImageDraw) -> None:
    # The shelter roof frames a trail that tapers as it approaches the entrance.
    stroke(draw, [(267, 585), (267, 443), (512, 254), (757, 443), (757, 585)], 78, WHITE)
    far_tip = (484, 482)
    near_left = (511, 783)
    near_right = (688, 783)
    path = cubic(far_tip, (434, 538), (427, 626), near_left)
    path += cubic(near_right, (592, 671), (490, 572), (510, 482))
    draw.polygon([(round(x * SCALE), round(y * SCALE)) for x, y in path], fill=WHITE)


def an_mark(draw: ImageDraw.ImageDraw) -> None:
    # A canopy and intersecting green strokes suggest the structure of 安.
    circle(draw, (512, 228), 40, BLUE)
    stroke(draw, [(270, 423), (270, 343), (754, 343), (754, 423)], 76, BLUE)
    stroke(draw, [(307, 546), (717, 546)], 75, GREEN)
    stroke(draw, [(495, 472), (415, 602), (679, 749)], 78, GREEN)
    stroke(draw, cubic((636, 550), (625, 643), (521, 720), (342, 755)), 78, GREEN)


DESIGNS = {1: (GREEN, park), 2: (BLUE, shelter), 3: (WHITE, an_mark)}


def render_icon(concept: int) -> Image.Image:
    background, draw_design = DESIGNS[concept]
    image = Image.new('RGB', (SIZE * SCALE, SIZE * SCALE), background)
    draw_design(ImageDraw.Draw(image))
    return image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def render_park_icon(variant: str, size: int = SIZE) -> Image.Image:
    background, color = PARK_VARIANTS[variant]
    image = Image.new('RGB', (SIZE * SCALE, SIZE * SCALE), background)
    park_mark(ImageDraw.Draw(image), color)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def preview_mask(size: int) -> Image.Image:
    """Approximate the iOS icon silhouette with a fifth-order superellipse."""
    edge = size * SCALE
    radius = (edge - 1) / 2
    outline = []
    for step in range(360):
        angle = math.radians(step)
        x, y = math.cos(angle), math.sin(angle)
        outline.append(
            (
                round(radius * (1 + math.copysign(abs(x) ** 0.4, x))),
                round(radius * (1 + math.copysign(abs(y) ** 0.4, y))),
            )
        )
    mask = Image.new('L', (edge, edge))
    ImageDraw.Draw(mask).polygon(outline, fill=255)
    return mask.resize((size, size), Image.Resampling.LANCZOS)


def render_preview(icons: list[Image.Image]) -> Image.Image:
    # 每列都是同一個圖示，以三種實際像素尺寸比較淺色與深色背景上的效果。
    margin = 48
    gap = 28
    panel_width = 2 * margin + sum(PREVIEW_SIZES) + gap * (len(PREVIEW_SIZES) - 1)
    height = margin + len(icons) * (SIZE + margin)
    preview = Image.new('RGB', (len(PREVIEW_BACKGROUNDS) * panel_width, height))
    for column, background in enumerate(PREVIEW_BACKGROUNDS):
        left = column * panel_width
        preview.paste(background, (left, 0, left + panel_width, height))

    masks = [preview_mask(size) for size in PREVIEW_SIZES]
    for row, icon in enumerate(icons):
        x = margin
        for size, mask in zip(PREVIEW_SIZES, masks, strict=True):
            reduced = icon if size == SIZE else icon.resize((size, size), Image.Resampling.LANCZOS)
            y = margin + row * (SIZE + margin) + (SIZE - size) // 2
            for column in range(len(PREVIEW_BACKGROUNDS)):
                preview.paste(reduced, (column * panel_width + x, y), mask)
            x += size + gap
    return preview


def write_final_assets(assets: Path) -> Image.Image:
    app_icons = assets / 'AppIcon.appiconset'
    login_logos = assets / 'AppLogo.imageset'
    app_icons.mkdir(parents=True, exist_ok=True)
    login_logos.mkdir(parents=True, exist_ok=True)

    icons = []
    for variant in PARK_VARIANTS:
        icon = render_park_icon(variant)
        icon.save(app_icons / f'AppIcon-{variant}.png')
        icons.append(icon)
    for variant in ('Light', 'Dark'):
        render_park_icon(variant, size=256).save(login_logos / f'AppLogo-{variant}.png')
    return render_preview(icons)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--concept', type=int, choices=DESIGNS, help='render one 1024×1024 icon')
    mode.add_argument('--preview', action='store_true', help='compare all icons on light and dark')
    mode.add_argument('--final', type=Path, metavar='ASSETS', help='輸出正式圖示與登入標誌 PNG')
    parser.add_argument('--out', type=Path, required=True, help='output PNG path')
    args = parser.parse_args()

    if args.final is not None:
        image = write_final_assets(args.final)
    elif args.preview:
        image = render_preview([render_icon(concept) for concept in DESIGNS])
    else:
        image = render_icon(args.concept)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.out, format='PNG')


if __name__ == '__main__':
    main()
