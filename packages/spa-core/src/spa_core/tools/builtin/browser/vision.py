"""A single bounded view of a difficult page, tied to the browser reader's IDs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import BrowserContext, Error
from spa_model import Image

from spa_core.integrations.browser.pictures import WHY, page_shows
from spa_core.integrations.browser.session import BrowserUnavailable
from spa_core.integrations.visual_marks import annotate
from spa_core.tools.base import ToolText

if TYPE_CHECKING:
    from spa_core.tools.builtin.browser.runner import BrowserRunner

# No injected overlays. The page cannot observe SPA's marks or receive image data.
# Refuse frames and private fields even when the accessibility reader was truncated.
_BOXES = """() => {
    const privateSel = 'iframe,frame,input[type=password],[autocomplete*="cc-"],'
        + '[autocomplete*=password],[autocomplete="one-time-code"]';
    const boxes = {};
    const walk = (root) => {
        if (root.querySelector(privateSel)) return false;
        for (const e of root.querySelectorAll('[data-spa-n]')) {
            const r = e.getBoundingClientRect();
            if (r.width && r.height && r.bottom > 0 && r.right > 0 &&
                r.left < innerWidth && r.top < innerHeight) {
                const id = e.getAttribute('data-spa-n');
                if (Object.hasOwn(boxes, id)) return false;
                boxes[id] = [Math.round(r.left), Math.round(r.top)];
            }
        }
        for (const e of root.querySelectorAll('*')) {
            if (e.shadowRoot && !walk(e.shadowRoot)) return false;
        }
        return true;
    };
    if (!walk(document)) return null;
    return {boxes, epoch: window.__spaEpoch, scrollX, scrollY,
            width: innerWidth, height: innerHeight};
}"""


def visual_read(b: BrowserRunner, text: str, refs: list[int] | None = None) -> str:
    view = b.current
    if (
        not view
        or not b.vision()
        or b.page_private({})
        or view.frame_urls
        or b.pays_page()
        or any(e.kind for e in view.all_elements)
    ):
        return text

    hidden = False

    def capture(_: BrowserContext) -> Image | None:
        nonlocal hidden
        page = b.session.page()
        if b.views.get(id(page)) is not view or page.url != view.url:
            return None
        if hidden := page_shows(b.veil, page):
            return None
        raw = page.evaluate(_BOXES)
        if not raw or raw.get("epoch") != view.epoch:
            return None
        boxes = raw["boxes"]
        elements = [e for e in view.elements if e.token in boxes and not e.off]
        if refs:
            preferred = set(refs)
            elements.sort(key=lambda e: e.n not in preferred)
        marks = [(e.n, *boxes[e.token]) for e in elements]
        # CSS pixels keep the numbers aligned regardless of monitor scale.
        width, height = min(1280, raw["width"]), min(960, raw["height"])
        if width <= 0 or height <= 0:
            return None
        pixels = page.screenshot(
            type="png",
            scale="css",
            clip={"x": 0, "y": 0, "width": width, "height": height},
            timeout=2500,
        )
        if page.url != view.url or page.evaluate(_BOXES) != raw or not b.vision():
            return None
        if hidden := page_shows(b.veil, page):  # it came while the picture was taken
            return None
        return annotate(Image("image/png", pixels), marks)

    try:
        image = b.session.call(capture, timeout=5)
    except (Error, TimeoutError, BrowserUnavailable, ValueError, KeyError, TypeError):
        return text
    if not image:
        return f"{text}\n{WHY}" if hidden else text
    return ToolText(text, (image,))
