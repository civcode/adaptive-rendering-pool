"""Generate docs/assets/arp-banner.svg: the animated README banner.

Text is converted to outlines with fontTools and the Inter font (SIL Open Font
License), so the banner looks the same on every system. Animation uses SVG SMIL
and CSS only (no scripts), which GitHub plays in README images; with
prefers-reduced-motion the moving parts are hidden and a static diagram remains.

    python3 docs/assets/make_banner.py [--font-dir /usr/share/fonts/opentype/inter]
"""
import argparse
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
CORAL, LIME, TEAL, CYAN = '#FB826D', '#A3E635', '#5EEAD4', '#72DDE5'
AXIS, OFFSET, BOX_H = 191, 39, 58     # GPU blocks sit symmetrically about the core -> output line
AMD_Y, NV_Y = AXIS - OFFSET, AXIS + OFFSET  # block centres


class Fonts:
    def __init__(self, folder):
        self.faces = {w: TTFont(Path(folder)/f'Inter-{w}.otf') for w in ('Regular', 'Medium', 'Bold')}

    def text(self, s, x, y, size, weight='Regular', spacing=0., anchor='start', fill='#fff', extra=''):
        font = self.faces[weight]
        glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
        scale = size / font['head'].unitsPerEm
        names = [cmap[ord(c)] for c in s]
        widths = [glyphs[n].width * scale for n in names]
        total = sum(widths) + spacing * (len(s) - 1)
        cursor = x - (total / 2 if anchor == 'middle' else total if anchor == 'end' else 0)
        pen = SVGPathPen(glyphs)
        for name, width in zip(names, widths):
            glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, cursor, y)))
            cursor += width + spacing
        return f'<path d="{pen.getCommands()}" fill="{fill}"{extra}/>'


def packets(path, color, count, dur, size=7, rx=2, shape='rect'):
    """`count` packets travelling along `path`, evenly staggered, fading in and out."""
    out = []
    for i in range(count):
        begin = f'-{dur * i / count:.3f}s'
        body = (f'<rect x="{-size/2}" y="{-size/2+.5}" width="{size}" height="{size-1}" rx="{rx}" fill="{color}">'
                if shape == 'rect' else f'<circle r="{size/2}" fill="{color}">')
        close = '</rect>' if shape == 'rect' else '</circle>'
        out.append(f'''{body}
  <animateMotion dur="{dur}s" begin="{begin}" repeatCount="indefinite" path="{path}"/>
  <animate attributeName="opacity" dur="{dur}s" begin="{begin}" repeatCount="indefinite"
           values="0;1;1;0" keyTimes="0;.12;.85;1"/>{close}''')
    return '\n'.join(out)


def slots(x0, y, color, states):
    """Worker slots: 'on' blinks while rendering; 'adaptive' is added, measured and retired."""
    out = []
    for i, state in enumerate(states):
        x = x0 + 28 * i
        delay = f'{-.37 * i:.2f}s'
        if state == 'on':
            out.append(f'<rect x="{x}" y="{y}" width="22" height="19" rx="3" stroke="{color}" fill="{color}" '
                       f'fill-opacity=".18"/><circle cx="{x+11}" cy="{y+9.5}" r="3" fill="{color}" '
                       f'class="blink" style="animation-delay:{delay}"/>')
        else:
            out.append(f'<rect x="{x}" y="{y}" width="22" height="19" rx="3" stroke="{color}" stroke-opacity=".2" '
                       f'fill="{color}" fill-opacity=".02"/>'
                       f'<g class="adaptive"><rect x="{x}" y="{y}" width="22" height="19" rx="3" stroke="{color}" '
                       f'fill="{color}" fill-opacity=".18"/><circle cx="{x+11}" cy="{y+9.5}" r="3" fill="{color}"/></g>')
    return ''.join(out)


def gauge(x, y, color, values, dur):
    """A small load gauge whose level moves (VRAM / utilization)."""
    tops = ';'.join(str(y + 19 - v) for v in values)
    heights = ';'.join(str(v) for v in values)
    return (f'<rect x="{x}" y="{y}" width="15" height="19" rx="2" fill="#233347"/>'
            f'<rect x="{x}" y="{y + 5}" width="15" height="14" rx="2" fill="{color}" opacity=".7">'
            f'<animate attributeName="y" dur="{dur}s" repeatCount="indefinite" values="{tops}"/>'
            f'<animate attributeName="height" dur="{dur}s" repeatCount="indefinite" values="{heights}"/></rect>')


def build(fonts):
    t = fonts.text
    queue = 'M133 191H222'
    to_amd, to_nv = f'M290 191H325V{AMD_Y}H364', f'M290 191H325V{NV_Y}H364'
    from_amd, from_nv = f'M503 {AMD_Y}H536V191H571', f'M503 {NV_Y}H536V191H571'
    amd_top, nv_top = AMD_Y - BOX_H // 2, NV_Y - BOX_H // 2
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 366" width="720" height="366" role="img" aria-labelledby="title desc">
<title id="title">ARP — Adaptive Rendering Pool</title>
<desc id="desc">Frames flow from a queue into ARP's adaptive core, which distributes them to worker slots on AMD HIP and NVIDIA OptiX GPUs, adds or retires workers from resource feedback, and outputs validated frames.</desc>
<defs>
<radialGradient id="bg"><stop offset="0%" stop-color="#172D40"/><stop offset="100%" stop-color="#080D16"/></radialGradient>
<pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0V24" fill="none" stroke="#7186A0" stroke-opacity=".09"/></pattern>
<linearGradient id="frame" x1="0%" y1="0%" x2="100%" y2="100%"><stop stop-color="#193B50"/><stop offset="1" stop-color="#0E1A2E"/></linearGradient>
<marker id="arrow" viewBox="0 0 8 8" refX="4" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M0 0L8 4L0 8Z" fill="#6597B8"/></marker>
</defs>
<style>
.blink {{ animation: blink 1.8s ease-in-out infinite; }}
@keyframes blink {{ 0%,100% {{ opacity: .45 }} 50% {{ opacity: 1 }} }}
.halo {{ animation: halo 3s ease-in-out infinite; transform-origin: 256px 191px; }}
@keyframes halo {{ 0%,100% {{ opacity: .16; transform: scale(1) }} 50% {{ opacity: .42; transform: scale(1.06) }} }}
.adaptive {{ animation: adaptive 12s ease-in-out infinite; }}
@keyframes adaptive {{ 0%,30% {{ opacity: 0 }} 36%,78% {{ opacity: 1 }} 84%,100% {{ opacity: 0 }} }}
.check {{ animation: check 3s ease-in-out infinite; transform-origin: 673px 218px; }}
@keyframes check {{ 0%,100% {{ transform: scale(1) }} 50% {{ transform: scale(1.12) }} }}
.feedback {{ animation: flow 1.2s linear infinite; }}
@keyframes flow {{ to {{ stroke-dashoffset: -18 }} }}
@media (prefers-reduced-motion: reduce) {{
  .motion {{ display: none }}
  .blink, .halo, .check, .feedback {{ animation: none }}
  .adaptive {{ animation: none; opacity: 0 }}
}}
</style>
<rect width="720" height="366" fill="url(#bg)"/>
<rect width="720" height="366" fill="url(#grid)"/>
{t('ARP', 360, 72, 46, 'Bold', 10, 'middle', '#F1F5F9')}
{t('ADAPTIVE RENDERING POOL', 360, 98, 13, 'Regular', 3, 'middle', '#B2C4D8')}

<!-- frame queue -->
<rect x="32" y="191" width="66" height="45" rx="4" fill="#111E2D" stroke="#57718A"/>
<rect x="42" y="182" width="66" height="45" rx="4" fill="#111E2D" stroke="#57718A"/>
<rect x="52" y="173" width="66" height="45" rx="4" fill="#111E2D" stroke="#57718A"/>
<rect x="62" y="164" width="66" height="45" rx="4" fill="url(#frame)" stroke="#82B5D9"/>
<path d="M69 199L87 178 98 190 109 173 121 199Z" fill="#528AA5"/><circle cx="77" cy="176" r="4" fill="#FFC680"/>
{t('FRAME QUEUE', 82, 258, 10, 'Regular', 1.5, 'middle', '#9EACC0')}

<!-- channels: neutral up to the core's split, vendor colours after it -->
<path d="M133 191H222M290 191H325V{AMD_Y}H364M290 191H325V{NV_Y}H364" fill="none" stroke="#253F52" stroke-width="9" stroke-linecap="round"/>
<path d="M133 191H222M290 191H325" fill="none" stroke="{TEAL}" stroke-width="1.5"/>
<path d="M325 191V{AMD_Y}H364" fill="none" stroke="{CORAL}" stroke-width="1.5"/>
<path d="M325 191V{NV_Y}H364" fill="none" stroke="{LIME}" stroke-width="1.5"/>
<g class="motion">
{packets(queue, CYAN, 3, 2.4, size=9)}
{packets(to_amd, CORAL, 2, 1.6, size=6, shape='circle')}
{packets(to_nv, LIME, 3, 1.6, size=6, shape='circle')}
</g>

<!-- adaptive core -->
<path class="halo" d="M256 143L299 167V215L256 239 213 215V167Z" fill="#1C5367" opacity=".16"/>
<path d="M256 150L292 170V212L256 232 220 212V170Z" stroke="#69DAED" stroke-width="2" fill="#122638"/>
<path d="M256 167L278 179V203L256 215 234 203V179Z" fill="#193D4B" stroke="#2DD4BF"/>
{t('ARP', 256, 197, 16, 'Bold', 0, 'middle', '#D1FAFF')}
{t('ADAPTIVE CORE', 256, 258, 10, 'Regular', 1.5, 'middle', '#8FDCE5')}

<!-- GPUs with worker slots -->
<rect x="364" y="{amd_top}" width="139" height="{BOX_H}" rx="6" fill="#121E2C" stroke="{CORAL}" stroke-opacity=".8"/>
{t('AMD / HIP', 376, amd_top + 17, 10, 'Bold', .8, 'start', CORAL)}
{slots(376, amd_top + 27, CORAL, ('on', 'on', 'adaptive'))}
{gauge(476, amd_top + 27, CORAL, (12, 14, 16, 13, 12), 5)}
<rect x="364" y="{nv_top}" width="139" height="{BOX_H}" rx="6" fill="#121E2C" stroke="{LIME}" stroke-opacity=".8"/>
{t('NVIDIA / OPTIX', 376, nv_top + 17, 10, 'Bold', .8, 'start', LIME)}
{slots(376, nv_top + 27, LIME, ('on', 'on', 'on'))}
{gauge(476, nv_top + 27, LIME, (14, 15, 13, 15, 14), 4)}

<!-- output -->
<path d="M503 {AMD_Y}H536V191H571M503 {NV_Y}H536V191" fill="none" stroke="{TEAL}" stroke-width="1.7"/>
<circle cx="550" cy="191" r="4" fill="{TEAL}"/>
<g class="motion">
{packets(from_amd, TEAL, 2, 1.8, size=5, shape='circle')}
{packets(from_nv, TEAL, 2, 1.8, size=5, shape='circle')}
</g>
<rect x="575" y="164" width="109" height="63" rx="5" fill="#102738" stroke="{TEAL}"/>
<path d="M581 217L610 185 625 202 648 174 678 217Z" fill="#38758C"/>
<path d="M581 217L610 202 629 212 656 194 678 217Z" fill="#68B4B7"/>
<circle cx="602" cy="180" r="6" fill="#FFC680"/>
<g class="check"><circle cx="673" cy="218" r="12" fill="#0C312E" stroke="{TEAL}"/>
<path d="M668 218L672 222 679 213" fill="none" stroke="{TEAL}" stroke-width="2" stroke-linecap="round"/></g>
{t('VALIDATED FRAMES', 629, 258, 10, 'Regular', 1, 'middle', '#9EDED5')}

<!-- resource feedback: measured on the GPUs, back into the core -->
<path class="feedback" d="M435 {nv_top + BOX_H + 9}V291H256V272" fill="none" stroke="#6597B8" stroke-dasharray="4 5" marker-end="url(#arrow)"/>
{t('RESOURCE FEEDBACK', 347, 307, 9, 'Regular', 2, 'middle', '#829EB4')}

{t('OBSERVE. ADAPT. RENDER.', 360, 340, 16, 'Regular', 3, 'middle', '#E0EAF3')}
</svg>
'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--font-dir', default='/usr/share/fonts/opentype/inter')
    p.add_argument('--out', default=str(HERE/'arp-banner.svg'))
    a = p.parse_args()
    Path(a.out).write_text(build(Fonts(a.font_dir)))
    print(a.out)


if __name__ == '__main__':
    main()
