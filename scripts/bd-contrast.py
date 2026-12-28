"""Check all bd truecolor text against the reference terminal and panel backgrounds."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def luminance(rgb):
    def linear(value):
        c = int(value) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return sum(w * linear(c) for w, c in zip((0.2126, 0.7152, 0.0722), rgb.split(';'), strict=True))


def contrast(fg, bg):
    low, high = sorted((luminance(fg), luminance(bg)))
    return (high + 0.05) / (low + 0.05)


# A combined ink/fill sequence is one style, not two interchangeable colors.
rgb = r'[34]8;2;\d+;\d+;\d+'
colors = set()
for folder in ('pkg/coding-agent', 'pkg/tui'):
    for path in (ROOT / folder).rglob('*.blood'):
        # Mermaid chooses its own ink for user-specified fills.
        if path.name in ('theme.blood', 'diagram_colors.blood') or path.name.endswith('_tests.blood'):
            continue
        colors.update(re.findall(rf'{rgb}(?:;{rgb})?', path.read_text()))

palette = dict(re.findall(r'"([34]8;2;[\d;]+)" => "([34]8;2;[\d;]+)"',
                          (ROOT / 'pkg/coding-agent/modes/interactive/theme.blood').read_text()))
assert colors == palette.keys(), colors.symmetric_difference(palette)
divider = '38;2;82;82;82'  # Decorative, never used for text.
frame = '38;2;220;31;58'
for mode, backgrounds in [('dark', ['10;10;10', '21;23;30']), ('light', ['255;255;255'])]:
    pairs = []
    text = []
    for dark, light in palette.items():
        style = dark if mode == 'dark' else light
        if dark == divider:
            continue
        if dark == frame:
            assert all(contrast(style[5:], bg) >= 3 for bg in backgrounds)
        elif style.startswith('48;'):
            backgrounds.append(style[5:])
        elif ';48;2;' in style:
            pairs.append(style[5:].split(';48;2;'))
        else:
            text.append(style[5:])
    pairs.extend((fg, bg) for fg in text for bg in backgrounds)
    worst = min((contrast(fg, bg), fg, bg) for fg, bg in pairs)
    print(f'{mode}: minimum {worst[0]:.2f}:1 ({worst[1]} on {worst[2]})')
    assert worst[0] >= 4.5, worst
