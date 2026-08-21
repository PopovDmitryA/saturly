"""Рендер карточек «Поделиться» и OG-превью.

Pillow вместо headless-браузера: карточка — это цифры, подписи и бренд;
рисовать её кодом на порядок дешевле по памяти и стабильнее, чем держать
Chromium ради скриншотов (у сервера 8 ГБ и он уже занят делом).

Каждый репост такой картинки — мини-реклама: кинул ссылку в чат, мессенджер
сам развернул карточку с цифрами и адресом сайта. «Постер с нулём действий».
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS_DIR = Path(__file__).resolve().parent / "fonts"

# Палитра — та же «предрассветная суббота», что в CSS.
INK = (10, 14, 23)
SURFACE = (19, 26, 41)
LINE = (44, 52, 70)
FG = (238, 242, 249)
MUTED = (139, 147, 167)
FAINT = (95, 103, 121)
DAWN_1 = (255, 154, 90)
DAWN_2 = (255, 94, 122)
DAWN_3 = (123, 92, 255)
GOLD = (255, 201, 77)

OG_SIZE = (1200, 630)
STORY_SIZE = (1080, 1920)


def _font(family: str, size: int, weight: str = "Regular") -> ImageFont.FreeTypeFont:
    path = FONTS_DIR / ("Sora-Bold.ttf" if family == "sora" else "Inter-Var.ttf")
    font = ImageFont.truetype(str(path), size)
    try:
        font.set_variation_by_name(weight)
    except OSError:
        pass
    return font


def _dawn_glow(img: Image.Image) -> None:
    """Фирменное рассветное свечение по верхним углам."""
    w, h = img.size
    glow = Image.new("RGB", (w // 4, h // 4), INK)
    g = ImageDraw.Draw(glow)
    gw, gh = glow.size
    g.ellipse([-gw * 0.35, -gh * 0.5, gw * 0.45, gh * 0.35], fill=(66, 40, 34))
    g.ellipse([gw * 0.6, -gh * 0.45, gw * 1.35, gh * 0.3], fill=(38, 32, 74))
    glow = glow.filter(ImageFilter.GaussianBlur(28)).resize((w, h))
    img.paste(Image.blend(img, glow, 0.9), (0, 0))


def _gradient_text(draw, xy, text, font):
    """Заголовок с горизонтальным градиентом рассвета."""
    x, y = xy
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    mask = Image.new("L", (tw + 8, bbox[3] - bbox[1] + 12), 0)
    ImageDraw.Draw(mask).text((-bbox[0] + 4, -bbox[1] + 6), text, font=font, fill=255)
    grad = Image.new("RGB", mask.size)
    for px in range(mask.size[0]):
        t = px / mask.size[0]
        if t < 0.55:
            k = t / 0.55
            color = tuple(int(DAWN_1[i] + (DAWN_2[i] - DAWN_1[i]) * k) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            color = tuple(int(DAWN_2[i] + (DAWN_3[i] - DAWN_2[i]) * k) for i in range(3))
        ImageDraw.Draw(grad).line([(px, 0), (px, mask.size[1])], fill=color)
    draw._image.paste(grad, (int(x - 4), int(y - 6)), mask)


def _barcode_mark(draw, x, y, height=34):
    """Логотип-штрихкод. Ширины полос повторяют фавиконку."""
    bars = [(0, 5), (9, 3), (16, 7), (27, 3), (34, 5), (43, 8)]
    for off, w in bars:
        t = (x + off) % 100 / 100
        color = DAWN_1 if t < 0.4 else DAWN_2
        draw.rounded_rectangle([x + off, y, x + off + w, y + height], radius=2, fill=color)


def _brand(draw, x, y, *, with_domain=True, scale=1.0):
    _barcode_mark(draw, x, y + 2, height=int(30 * scale))
    draw.text((x + 62 * scale, y - 4 * scale), "saturly", font=_font("sora", int(34 * scale), "ExtraBold"), fill=FG)
    if with_domain:
        bbox = draw.textbbox((x + 62 * scale, y), "saturly", font=_font("sora", int(34 * scale), "ExtraBold"))
        draw.text((bbox[2] + 14 * scale, y + 4 * scale), ".run", font=_font("inter", int(26 * scale), "Medium"), fill=MUTED)


def _tile(draw, box, value, label, *, accent=False, value_size=54, label_size=19):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, radius=16, fill=SURFACE, outline=LINE, width=1)
    vfont = _font("sora", value_size, "ExtraBold")
    if accent:
        _gradient_text(draw, (x0 + 26, y0 + 24), str(value), vfont)
    else:
        draw.text((x0 + 26, y0 + 24), str(value), font=vfont, fill=FG)
    draw.text(
        (x0 + 26, y0 + 24 + value_size + 16),
        label.upper(),
        font=_font("inter", label_size, "SemiBold"),
        fill=MUTED,
    )


def _fit_text(draw, text, font_family, weight, max_width, start_size, min_size=28):
    """Подбор кегля под ширину: длинные названия не должны вылезать за карточку."""
    size = start_size
    while size > min_size:
        font = _font(font_family, size, weight)
        bbox = draw.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return font
        size -= 4
    return _font(font_family, min_size, weight)


def _base_canvas(size) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", size, INK)
    _dawn_glow(img)
    return img, ImageDraw.Draw(img)


# --- OG 1200x630 -------------------------------------------------------------


def og_event(data: dict) -> Image.Image:
    """Превью ссылки на страницу площадки."""
    img, draw = _base_canvas(OG_SIZE)
    _brand(draw, 64, 56)

    name = data.get("name", "")
    font = _fit_text(draw, name, "sora", "ExtraBold", 1070, 76)
    draw.text((64, 150), name, font=font, fill=FG)

    sub = " · ".join(x for x in (data.get("location"), data.get("country")) if x)
    if sub:
        draw.text((64, 248), sub, font=_font("inter", 30, "Medium"), fill=MUTED)

    tiles = data.get("tiles", [])[:4]
    tile_w, gap = 258, 16
    y0 = 330
    for i, (value, label) in enumerate(tiles):
        x0 = 64 + i * (tile_w + gap)
        _tile(draw, (x0, y0, x0 + tile_w, y0 + 170), value, label, accent=(i == 0))

    footer = data.get("footer", "Deep stats for your Saturday 5k")
    draw.text((64, 556), footer, font=_font("inter", 24, "Regular"), fill=FAINT)
    return img


def og_athlete(data: dict) -> Image.Image:
    """Превью ссылки на профиль бегуна."""
    img, draw = _base_canvas(OG_SIZE)
    _brand(draw, 64, 56)

    name = data.get("name", "")
    font = _fit_text(draw, name, "sora", "ExtraBold", 1070, 72)
    draw.text((64, 150), name, font=font, fill=FG)

    sub = " · ".join(x for x in (data.get("category"), data.get("since")) if x)
    if sub:
        draw.text((64, 244), sub, font=_font("inter", 30, "Medium"), fill=MUTED)

    tiles = data.get("tiles", [])[:4]
    tile_w, gap = 258, 16
    y0 = 330
    for i, (value, label) in enumerate(tiles):
        x0 = 64 + i * (tile_w + gap)
        _tile(draw, (x0, y0, x0 + tile_w, y0 + 170), value, label, accent=(i == 0))

    draw.text((64, 556), "saturly.run — deep stats for your Saturday 5k", font=_font("inter", 24, "Regular"), fill=FAINT)
    return img


def og_default() -> Image.Image:
    """Общее превью для страниц без своих цифр."""
    img, draw = _base_canvas(OG_SIZE)
    _brand(draw, 64, 72, scale=1.35)
    title_font = _font("sora", 64, "ExtraBold")
    draw.text((64, 220), "Your Saturday 5k,", font=title_font, fill=FG)
    _gradient_text(draw, (64, 306), "in numbers you'll love", title_font)
    draw.text(
        (64, 430),
        "Events, records, rankings, achievements and maps —\nevery Saturday since 2004.",
        font=_font("inter", 30, "Regular"),
        fill=MUTED,
    )
    return img


# --- Стори 1080x1920 ---------------------------------------------------------

# Безопасные поля сторис: сверху UI мессенджера, снизу кнопки.
STORY_TOP = 200
STORY_BOTTOM = 240


def story_athlete(data: dict) -> Image.Image:
    """Личная карточка 9:16 — сводка профиля для сторис."""
    img, draw = _base_canvas(STORY_SIZE)

    _brand(draw, 84, STORY_TOP, scale=1.2)

    name = data.get("name", "")
    font = _fit_text(draw, name, "sora", "ExtraBold", 912, 88, min_size=48)
    draw.text((84, STORY_TOP + 110), name, font=font, fill=FG)

    sub = data.get("subtitle")
    if sub:
        draw.text((84, STORY_TOP + 220), sub, font=_font("inter", 36, "Medium"), fill=MUTED)

    # Плитки 2xN
    tiles = data.get("tiles", [])[:8]
    tile_w, tile_h, gap = 444, 220, 24
    y0 = STORY_TOP + 330
    for i, (value, label) in enumerate(tiles):
        col, row = i % 2, i // 2
        x0 = 84 + col * (tile_w + gap)
        y = y0 + row * (tile_h + gap)
        _tile(draw, (x0, y, x0 + tile_w, y + tile_h), value, label, accent=(i == 0), value_size=64, label_size=24)

    highlight = data.get("highlight")
    if highlight:
        hy = y0 + ((len(tiles) + 1) // 2) * (tile_h + gap) + 20
        draw.rounded_rectangle([84, hy, 996, hy + 130], radius=16, fill=(32, 27, 46), outline=DAWN_3, width=2)
        draw.text((116, hy + 24), highlight[0], font=_font("sora", 40, "Bold"), fill=GOLD)
        draw.text((116, hy + 80), highlight[1], font=_font("inter", 26, "Regular"), fill=MUTED)

    draw.text(
        (84, STORY_SIZE[1] - STORY_BOTTOM),
        "saturly.run",
        font=_font("sora", 36, "Bold"),
        fill=MUTED,
    )
    return img


def story_milestone(data: dict) -> Image.Image:
    """Карточка вехи 9:16: «CLUB 250», «NEW COUNTRY» — самый шарабельный сюжет.

    Плашка-акцент сверху, крупный заголовок, детали, бренд. Формат один на все
    виды вех — отличаются только текст плашки и заголовок.
    """
    img, draw = _base_canvas(STORY_SIZE)

    _brand(draw, 84, STORY_TOP, scale=1.2)

    badge = (data.get("badge") or "MILESTONE").upper()
    bfont = _font("sora", 40, "Bold")
    bw = draw.textbbox((0, 0), badge, font=bfont)[2] + 72
    by = STORY_TOP + 140
    draw.rounded_rectangle([84, by, 84 + bw, by + 92], radius=999, fill=(58, 34, 44), outline=DAWN_2, width=2)
    draw.text((84 + 36, by + 22), badge, font=bfont, fill=DAWN_1)

    title = data.get("title", "")
    tfont = _fit_text(draw, title, "sora", "ExtraBold", 912, 96, min_size=52)
    draw.text((84, by + 170), title, font=tfont, fill=FG)

    detail = data.get("detail")
    if detail:
        dfont = _fit_text(draw, detail, "inter", "Medium", 912, 40, min_size=28)
        draw.text((84, by + 300), detail, font=dfont, fill=MUTED)

    when = data.get("when")
    if when:
        draw.text((84, by + 370), when, font=_font("inter", 32, "Regular"), fill=FAINT)

    # Контекст истории: номер финиша, локаций, стран — чтобы веха имела масштаб.
    tiles = data.get("tiles", [])[:4]
    tile_w, tile_h, gap = 444, 210, 24
    y0 = by + 480
    for i, (value, label) in enumerate(tiles):
        col, row = i % 2, i // 2
        x0 = 84 + col * (tile_w + gap)
        y = y0 + row * (tile_h + gap)
        _tile(draw, (x0, y, x0 + tile_w, y + tile_h), value, label, accent=(i == 0), value_size=60, label_size=24)

    name = data.get("name")
    if name:
        draw.text((84, STORY_SIZE[1] - STORY_BOTTOM - 64), name, font=_font("sora", 40, "Bold"), fill=FG)
    draw.text((84, STORY_SIZE[1] - STORY_BOTTOM), "saturly.run", font=_font("sora", 36, "Bold"), fill=MUTED)
    return img
