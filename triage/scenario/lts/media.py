"""Makes the pictures, sound and video of the set on this machine, the same bytes every time."""
import base64
import datetime as dt
import hashlib
import html
import io
import json
import math
import pathlib
import random
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, TiffImagePlugin

from .clock import iso, local
from .marker import MARK

VOICES = {"danny": "en_US-ryan-medium", "theo": "en_US-joe-medium", "ray": "en_US-kusal-medium",
          "nell": "en_US-amy-medium", "joan": "en_US-lessac-medium", "lucia": "es_MX-claude-high"}

RECIPE = "1"        # raise this when a change here alters what is drawn, spoken or encoded


class Media:
    def __init__(self, cache, photos):
        self.cache = pathlib.Path(cache)
        self.memo = self.cache / "made"
        self.memo.mkdir(parents=True, exist_ok=True)
        self.photos = photos
        self._pw = self._browser = None
        self._voices = {}

    def close(self):
        if self._browser:
            self._browser.close()
            self._pw.stop()

    def memoised(self, kind, spec, make):
        """Keep what was made, keyed by everything it was made from and by RECIPE."""
        key = hashlib.sha256((kind + json.dumps(spec, sort_keys=True, default=str) + RECIPE).encode()).hexdigest()
        path = self.memo / f"{kind}-{key[:32]}"
        if not path.exists():
            part = path.with_suffix(".part")
            part.write_bytes(make())
            part.rename(path)
        return path.read_bytes()

    # ---- pictures -------------------------------------------------------------------------------------------

    def photo(self, key):
        """The bytes of a CC0 photo. `key` is the start of its SHA-256."""
        sha = next(p["sha256"] for p in self.photos if p["sha256"].startswith(key))
        data = (self.cache / "photos" / f"{sha}.jpg").read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"photo {sha} in the cache has changed")
        return data

    def uri(self, key):
        return "data:image/jpeg;base64," + base64.b64encode(self.photo(key)).decode()

    def page(self, body, width, height, css="", clear=False):
        """An HTML page as PNG bytes, drawn by Chromium. clear: keep the empty background see-through."""
        def make():
            if not self._browser:
                from playwright.sync_api import sync_playwright
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch(args=["--disable-gpu", "--font-render-hinting=none"])
            fonts = "".join(
                f"@font-face{{font-family:{n};src:url(data:font/ttf;base64,"
                f"{base64.b64encode((self.cache / 'fonts' / (n + '.ttf')).read_bytes()).decode()})}}"
                for n in ("roboto", "caveat", "robotomono"))
            pg = self._browser.new_page(viewport={"width": width, "height": height})
            pg.set_default_timeout(900_000)                        # the server can be very busy
            pg.set_content(f"<style>{fonts}*{{box-sizing:border-box}}body{{margin:0;font-family:roboto;"
                           f"width:{width}px;height:{height}px;overflow:hidden;position:relative}}{css}</style>{body}")
            pg.evaluate("document.fonts.ready.then(()=>Promise.all([...document.images].map(i=>i.decode())))")
            data = pg.screenshot(timeout=900_000, omit_background=clear)
            pg.close()
            return data
        return self.memoised("page", [body if len(body) < 200000 else hashlib.sha256(body.encode()).hexdigest(),
                                      width, height, css, *([1] if clear else [])], make)

    @staticmethod
    def camera(png, seed=0, tilt=0.0, warm=1.0, blur=0.6, size=None):
        """Make a drawn scene look photographed: slight turn, blur, grain, darker corners."""
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if tilt:
            w, h = im.size
            im = im.rotate(tilt, Image.Resampling.BICUBIC, expand=False)
            m = int(abs(math.sin(math.radians(tilt))) * max(w, h)) + 2
            im = im.crop((m, m, w - m, h - m)).resize((w, h), Image.Resampling.LANCZOS)
        im = im.filter(ImageFilter.GaussianBlur(blur))
        a = np.asarray(im).astype(np.float32)
        h, w = a.shape[:2]
        y, x = np.mgrid[0:h, 0:w]
        r = ((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2
        a *= (1 - 0.16 * r)[..., None]
        a *= np.array([warm, 1.0, 2 - warm], dtype=np.float32)
        a += np.random.Generator(np.random.PCG64(seed)).normal(0, 4.0, (h, w, 1)).astype(np.float32)
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        return im.resize(size, Image.Resampling.LANCZOS) if size else im

    @staticmethod
    def jpeg(im, when=None, gps=None, device=None, quality=88, offset=True, edited=None):
        """JPEG bytes. `when` is the time the camera wrote, in UTC; it is printed in local time, as cameras do."""
        if isinstance(im, bytes):
            im = Image.open(io.BytesIO(im))
        im = im.convert("RGB")
        ex = Image.Exif()
        if device:
            ex[0x010F], ex[0x0110] = device
        if edited:                                             # (program, time it saved the picture)
            ex[0x0131] = edited[0]
        if when:
            s = local(when).strftime("%Y:%m:%d %H:%M:%S")
            ex[0x0132] = local(edited[1]).strftime("%Y:%m:%d %H:%M:%S") if edited else s
            sub = ex.get_ifd(0x8769)
            sub[0x9003] = sub[0x9004] = s
            if offset:
                z = local(when).strftime("%z")
                sub[0x9010] = sub[0x9011] = z[:3] + ":" + z[3:]
        if gps:
            def dms(v):
                v = abs(v)
                m = (v % 1) * 60
                R = TiffImagePlugin.IFDRational
                return (R(int(v), 1), R(int(m), 1), R(round((m % 1) * 6000), 100))
            g = ex.get_ifd(0x8825)
            g[1], g[2] = "N" if gps[0] >= 0 else "S", dms(gps[0])
            g[3], g[4] = "E" if gps[1] >= 0 else "W", dms(gps[1])
            if when:
                g[7] = tuple(TiffImagePlugin.IFDRational(v, 1) for v in (when.hour, when.minute, when.second))
                g[29] = when.strftime("%Y:%m:%d")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=quality, **({"exif": ex} if len(ex) or when or gps else {}))
        return out.getvalue()

    # ---- scenes ---------------------------------------------------------------------------------------------

    @staticmethod
    def wall_clock(when, left, top, size=150):
        t = local(when)
        marks = "".join(f"<line x1=50 y1=7 x2=50 y2=14 stroke=#222 stroke-width=2.5 transform='rotate({30*i} 50 50)'/>"
                        for i in range(12))
        nums = "".join(f"<text x={50+31*math.sin(math.radians(30*n)):.1f} y={54-31*math.cos(math.radians(30*n)):.1f} "
                       f"font-size=11 text-anchor=middle>{n}</text>" for n in range(1, 13))
        return (f"<svg viewBox='0 0 100 100' style='position:absolute;left:{left}px;top:{top}px;width:{size}px'>"
                f"<circle cx=50 cy=50 r=47 fill=#f6f2e6 stroke=#3a2a1c stroke-width=5 />{marks}{nums}"
                f"<line x1=50 y1=50 x2=50 y2=27 stroke=#111 stroke-width=4 transform='rotate({30*(t.hour%12)+t.minute/2} 50 50)'/>"
                f"<line x1=50 y1=50 x2=50 y2=13 stroke=#111 stroke-width=2.6 transform='rotate({6*t.minute} 50 50)'/></svg>")

    def person(self, shirt, hair, skin, cup=False):
        """A drawn person, waist up and standing, on a see-through background."""
        arm = (f"<path d='M232 250 Q300 300 262 208' stroke='{shirt}' stroke-width=42 fill=none stroke-linecap=round /><circle cx=262 cy=198 r=21 fill='{skin}'/>"
               "<path d='M246 150 h36 l-5 50 h-26z' fill=#e8eef2 stroke=#9aa />" if cup else f"<path d='M230 250 Q262 340 236 420' stroke='{shirt}' stroke-width=42 fill=none stroke-linecap=round /><circle cx=236 cy=432 r=21 fill='{skin}'/>")
        return self.page(f"""<svg viewBox='0 0 320 640' width=320 height=640><path d='M100 400 h120 v240 h-50 l-10 -170 l-10 170 h-50z' fill=#26324a />
            <rect x=84 y=205 width=152 height=220 rx=44 fill='{shirt}'/><path d='M90 250 Q58 340 84 420' stroke='{shirt}' stroke-width=42 fill=none stroke-linecap=round /><circle cx=84 cy=432 r=21 fill='{skin}'/>{arm}
            <rect x=142 y=170 width=36 height=50 fill='{skin}'/><ellipse cx=160 cy=122 rx=52 ry=64 fill='{skin}'/><path d='M106 118 Q100 48 160 48 Q220 48 214 118 Q196 82 160 84 Q124 82 106 118z' fill='{hair}'/>
            <circle cx=141 cy=122 r=5 fill=#222 /><circle cx=179 cy=122 r=5 fill=#222 /><path d='M140 150 Q160 166 180 150' stroke=#7a3b2e stroke-width=5 fill=none stroke-linecap=round /></svg>""", 320, 640, clear=True)

    @staticmethod
    def van(plate, width=700):
        """The back of a white van, with its number plate."""
        return (f"<svg viewBox='0 0 700 620' width={width}><ellipse cx=350 cy=590 rx=330 ry=26 fill=#0008 /><rect x=70 y=520 width=110 height=70 rx=14 fill=#181818 /><rect x=520 y=520 width=110 height=70 rx=14 fill=#181818 />"
                "<path d='M50 90 Q60 30 130 26 H570 Q640 30 650 90 V540 H50z' fill=#e9ebec stroke=#9aa0a4 stroke-width=5 /><path d='M350 28 V500' stroke=#9aa0a4 stroke-width=5 />"
                "<rect x=90 y=80 width=230 height=150 rx=12 fill=#26313a /><rect x=380 y=80 width=230 height=150 rx=12 fill=#26313a /><rect x=58 y=300 width=34 height=120 rx=6 fill=#b3201d /><rect x=608 y=300 width=34 height=120 rx=6 fill=#b3201d />"
                "<rect x=44 y=500 width=612 height=46 rx=10 fill=#3a3f43 /><rect x=165 y=366 width=370 height=120 rx=8 fill=#fdfdfb stroke=#222 stroke-width=5 />"
                f"<text x=350 y=455 font-family=roboto font-weight=700 font-size=80 text-anchor=middle fill=#111>{plate}</text></svg>")

    @staticmethod
    def banner(text, top=40):
        cols = ["#c62828", "#f9a825", "#2e7d32", "#1565c0", "#6a1b9a"]
        flags = "".join(f"<span style='display:inline-block;background:{cols[i%5]};color:#fff;width:74px;height:104px;"
                        f"margin:0 3px;font:700 56px/84px roboto;text-align:center;transform:translateY({int(22*math.sin(math.pi*i/max(1,len(text)-1)))}px);"
                        f"clip-path:polygon(0 0,100% 0,100% 78%,50% 100%,0 78%)'>{html.escape(c)}</span>"
                        if c != " " else "<span style='display:inline-block;width:40px'></span>" for i, c in enumerate(text))
        return f"<div style='position:absolute;top:{top}px;left:0;right:0;text-align:center;white-space:nowrap'>{flags}</div>"

    @staticmethod
    def tv(score, minute, left, top, width, live=True, picture=True):
        h = int(width * 9 / 16)
        dots = "".join(f"<circle cx={x} cy={y} r=1.3 fill='{c}'/>" for x, y, c in
                       [(30, 22, "#fff"), (44, 30, "#fff"), (58, 18, "#fff"), (63, 37, "#fff"), (36, 40, "#d22"),
                        (52, 25, "#d22"), (70, 28, "#d22"), (80, 20, "#d22"), (49, 36, "#fff"), (25, 33, "#d22")])
        pitch = (f"<svg viewBox='0 0 100 56' style='width:100%;height:100%;position:absolute'><rect width=100 height=56 fill=#2f8f3a />"
                 + "".join(f"<rect x={i*10} width=5 height=56 fill=#2a8334 />" for i in range(10))
                 + "<g fill=none stroke=#fff stroke-width=.5><rect x=3 y=6 width=94 height=46 /><line x1=50 y1=6 x2=50 y2=52 />"
                   "<circle cx=50 cy=29 r=7 /><rect x=3 y=17 width=13 height=24 /><rect x=84 y=17 width=13 height=24 /></g>"
                 + dots + "<circle cx=55 cy=27 r=.8 fill=#ff0 /></svg>") if picture else ""
        f = width / 100
        return (f"<div style='position:absolute;left:{left}px;top:{top}px;width:{width+16}px;height:{h+16}px;background:#0a0a0a;"
                f"border-radius:6px;padding:8px;box-shadow:0 0 60px rgba(150,220,160,.45)'><div style='position:relative;width:100%;height:100%;overflow:hidden;background:#2f8f3a'>{pitch}"
                f"<div style='position:absolute;left:{3*f}px;top:{2*f}px;background:#10204a;color:#fff;font:700 {4.6*f}px roboto;padding:{f*.8}px {f*1.6}px'>"
                f"{html.escape(score)} <span style='color:#ffd54f'>{minute}</span></div>"
                + (f"<div style='position:absolute;right:{3*f}px;top:{2*f}px;background:#d50000;color:#fff;font:700 {4.2*f}px roboto;padding:{f*.8}px {f*1.6}px'>LIVE</div>" if live else "")
                + "</div></div>")

    def lounge(self, when, banner=None, tv=None, bg="6ea0e9", extra=""):
        """A living room in the evening, with a wall clock, and a banner and television if given."""
        body = (f"<img src='{self.uri(bg)}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:brightness(.72) sepia(.25)'>"
                + (self.banner(banner) if banner else "") + (self.tv(*tv, 560, 330, 520) if tv else "")
                + self.wall_clock(when, 1310, 235, 170) + extra)
        return self.page(body, 1600, 1200)

    def over(self, bg, extra, size=(1600, 1200), filt="none"):
        return self.page(f"<img src='{self.uri(bg)}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:{filt}'>{extra}", *size)

    def paper(self, lines, title=None, width=560, height=900, font="robotomono", size=21, rows=None, foot=""):
        """A printed slip: till receipt, ticket."""
        def row(l):
            if isinstance(l, tuple):
                return f"<div style='display:flex;justify-content:space-between'><span>{html.escape(l[0])}</span><span>{html.escape(l[1])}</span></div>"
            return f"<div style='white-space:pre-wrap;min-height:1em;text-align:center'>{html.escape(l)}</div>"
        body = (f"<div style='padding:34px 30px;background:#fbfaf5;height:100%;color:#222;font:{size}px/1.5 {font}'>"
                + (f"<div style='text-align:center;font-weight:700;font-size:{size*1.4}px'>{html.escape(title)}</div>" if title else "")
                + "".join(map(row, lines)) + foot + "</div>")
        return self.page(body, width, height)

    def on_table(self, png, seed, bg="a5aa5b", tilt=3.0, scale=.82):
        """A slip of paper photographed lying on a table."""
        base = Image.open(io.BytesIO(self.photo(bg))).convert("RGB").resize((1200, 1600))
        base = ImageEnhance.Brightness(base.filter(ImageFilter.GaussianBlur(5))).enhance(.75)
        slip = Image.open(io.BytesIO(png)).convert("RGBA")
        f = min(1200 * scale / slip.width, 1600 * scale / slip.height)
        slip = slip.resize((int(slip.width * f), int(slip.height * f)), Image.Resampling.LANCZOS).rotate(tilt, Image.Resampling.BICUBIC, expand=True)
        base.paste(slip, ((1200 - slip.width) // 2, (1600 - slip.height) // 2), slip)
        out = io.BytesIO()
        base.save(out, "PNG")
        return self.camera(out.getvalue(), seed)

    def chat_screen(self, title, day, messages, status="21:14", me="Danny"):
        """A screenshot of a chat on a phone. messages: (sender, text, time[, forwarded])."""
        rows = ""
        for m in messages:
            mine = m[0] == me
            rows += (f"<div style='display:flex;justify-content:{'flex-end' if mine else 'flex-start'};margin:10px 18px'>"
                     f"<div style='max-width:76%;background:{'#d9fdd3' if mine else '#fff'};border-radius:16px;padding:12px 18px;box-shadow:0 1px 1px #0002'>"
                     + (f"<div style='font-size:20px;color:#777;font-style:italic'>&#8618; Forwarded</div>" if len(m) > 3 and m[3] else "")
                     + ("" if mine else f"<div style='color:#0b7285;font-weight:700;font-size:23px'>{html.escape(m[0])}</div>")
                     + f"<div style='font-size:29px;line-height:1.35'>{html.escape(m[1])}</div>"
                     f"<div style='font-size:19px;color:#888;text-align:right'>{m[2]}</div></div></div>")
        body = (f"<div style='background:#efe7dd;height:100%'><div style='background:#075e54;color:#fff;padding:14px 26px 22px'>"
                f"<div style='display:flex;justify-content:space-between;font-size:23px'><span>{status}</span><span>LTE 71%</span></div>"
                f"<div style='font-size:34px;font-weight:600;margin-top:16px'>&#8249; {html.escape(title)}</div></div>"
                f"<div style='text-align:center;margin:20px'><span style='background:#fff;border-radius:10px;padding:8px 16px;font-size:21px;color:#555'>{html.escape(day)}</span></div>{rows}</div>")
        return self.page(body, 750, 1334)

    def home_screen(self, when, place, temp, colour="#23395d"):
        t = local(when)
        icons = "".join(f"<div style='width:110px;height:110px;border-radius:26px;background:hsl({h},60%,52%)'></div>" for h in range(0, 360, 30))
        body = (f"<div style='height:100%;background:linear-gradient({colour},#0b1426);color:#fff;padding:20px 40px'>"
                f"<div style='display:flex;justify-content:space-between;font-size:26px'><b>{t:%H:%M}</b><span>LTE 38%</span></div>"
                f"<div style='text-align:center;margin:50px 0 40px'><div style='font-size:120px;font-weight:300'>{t:%H:%M}</div>"
                f"<div style='font-size:32px'>{t:%A}, {t.day} {t:%B}</div></div>"
                f"<div style='background:#fff3;border-radius:30px;padding:26px 32px;font-size:30px'><b>{html.escape(place)}</b><br>"
                f"<span style='font-size:70px;font-weight:300'>{temp}&deg;</span> Clear</div>"
                f"<div style='display:grid;grid-template-columns:repeat(4,110px);gap:44px;justify-content:center;margin-top:60px'>{icons}</div></div>")
        return self.page(body, 750, 1334)

    def note(self, lines, width=900, height=1100, title=None, size=46, colour="#1a3a8a"):
        """Handwriting on lined paper."""
        body = (f"<div style='height:100%;background:repeating-linear-gradient(#fdfcf4 0 58px,#b9cbe0 58px 60px);padding:62px 60px 0 110px;border-left:3px solid #e6a5a5;color:{colour};font:{size}px/60px caveat'>"
                + (f"<b>{html.escape(title)}</b><br>" if title else "") + "<br>".join(map(html.escape, lines)) + "</div>")
        return self.page(body, width, height)

    def letter(self, head, lines, sign=None, width=1240, height=1754):
        """A typed page at 150 dpi."""
        body = (f"<div style='height:100%;background:#fff;padding:120px 130px;font:25px/1.55 roboto;color:#1b1b1b'>"
                f"<div style='border-bottom:3px solid #444;padding-bottom:16px;margin-bottom:50px;white-space:pre-wrap'>{head}</div>"
                + "".join(f"<p style='margin:0 0 24px;white-space:pre-wrap'>{html.escape(l)}</p>" for l in lines)
                + (f"<div style='font:64px caveat;color:#16307a;margin-top:30px'>{html.escape(sign)}</div>" if sign else "") + "</div>")
        return self.page(body, width, height)

    @staticmethod
    def scan_pdf(pngs, when, seed=1, title="Scan"):
        """A scanned paper as PDF: pictures of the pages, no text layer."""
        ims = [Media.camera(p, seed + i, tilt=0.5, blur=0.7).convert("L") for i, p in enumerate(pngs)]
        out = io.BytesIO()
        t = local(when).timetuple()
        ims[0].save(out, "PDF", save_all=True, append_images=ims[1:], resolution=150.0, quality=72, title=title,
                    producer="ScanFlat 310", creationDate=t, modDate=t)
        return out.getvalue()

    # ---- sound ----------------------------------------------------------------------------------------------

    def say(self, who, text):
        """Speech as 22050 Hz mono samples. The model's random parts are switched off, so it repeats exactly."""
        def make():
            from piper import PiperVoice, SynthesisConfig
            import onnxruntime
            name = VOICES[who]
            if name not in self._voices:
                v = PiperVoice.load(self.cache / "voices" / f"{name}.onnx")
                o = onnxruntime.SessionOptions()
                o.intra_op_num_threads = o.inter_op_num_threads = 1
                v.session = onnxruntime.InferenceSession(str(self.cache / "voices" / f"{name}.onnx"), o, providers=["CPUExecutionProvider"])
                self._voices[name] = v
            return b"".join(c.audio_int16_bytes for c in self._voices[name].synthesize(
                text, SynthesisConfig(noise_scale=0.0, noise_w_scale=0.0, length_scale=1.05)))
        return np.frombuffer(self.memoised("say", [who, text], make), np.int16).astype(np.float32) / 32768

    def talk(self, turns, gap=0.45, lead=0.4, background=None, level=0.05, seed=0):
        """Several turns of speech, with background sound: 'party', 'car', 'phone' or None."""
        pieces = [np.zeros(int(lead * 22050), np.float32)]
        for who, text in turns:
            pieces += [self.say(who, text), np.zeros(int(gap * 22050), np.float32)]
        a = np.concatenate(pieces)
        return a + self.ambience(len(a), background, seed) * level if background else a

    @staticmethod
    def ambience(n, kind, seed):
        g = np.random.Generator(np.random.PCG64(seed))
        t = np.arange(n) / 22050
        white = g.normal(0, 1, n)
        def low(x, k):
            c = np.cumsum(np.concatenate([np.zeros(k), x]))
            return (c[k:] - c[:-k]) / k * math.sqrt(k)
        if kind == "car":
            out = low(white, 120) * .8 + .25 * np.sin(2 * np.pi * 58 * t)
        elif kind == "party":
            beat = np.maximum(0, np.sin(2 * np.pi * 2.0 * t)) ** 12 * np.sin(2 * np.pi * 62 * t) * 2.2
            tune = sum(np.sin(2 * np.pi * f * t) * (np.floor(t * 4) % 4 == i) for i, f in enumerate((220, 277, 330, 277))) * .5
            babble = low(white, 12) * (1 + .7 * np.sin(2 * np.pi * 3.1 * t) * np.sin(2 * np.pi * .7 * t))
            out = beat + tune + babble * .7
        elif kind == "crowd":
            out = low(white, 8) * (1 + .5 * np.sin(2 * np.pi * .23 * t))
        else:
            out = white * .3
        return out.astype(np.float32)

    @staticmethod
    def glass(seed, level=.5):
        """A dropped glass: a sharp crack and falling splinters, about a second and a half."""
        g, n = np.random.Generator(np.random.PCG64(seed)), int(1.5 * 22050)
        t, out = np.arange(n) / 22050, np.zeros(n)
        hits = [(0.0, 1.0)] + [(float(x), float(a)) for x, a in zip(np.sort(g.uniform(.03, .9, 26)), g.uniform(.1, .5, 26))]
        for start, amp in hits:
            u = np.clip(t - start, 0, None)
            on = t >= start
            for f in g.uniform(2600, 9800, 6):
                out += on * amp * np.sin(2 * np.pi * f * u) * np.exp(-u * g.uniform(18, 60)) / 6
            out += on * amp * g.normal(0, 1, n) * np.exp(-u * 70) * .6
        return (out / np.abs(out).max() * level).astype(np.float32)

    @staticmethod
    def tune(seed, seconds):
        """A short piece of music for the noise: plain chords and a bass line."""
        r = random.Random(seed)
        t = np.arange(int(seconds * 22050)) / 22050
        root, tempo = r.choice([196, 220, 247, 262]), r.choice([1.5, 2, 2.5])
        seq = [r.choice([1, 9 / 8, 5 / 4, 4 / 3, 3 / 2, 5 / 3]) for _ in range(8)]
        step = np.floor(t * tempo).astype(int) % 8
        f = root * np.array(seq)[step]
        ph = 2 * np.pi * np.cumsum(f) / 22050
        env = np.exp(-3 * ((t * tempo) % 1))
        return ((np.sin(ph) + .5 * np.sin(2 * ph) + .7 * np.sin(ph / 2)) * env * .25).astype(np.float32)

    def encode(self, samples, ext, when=None, tags=None, bitrate=None):
        """Encode to opus, m4a or mp3 with a fixed writer, so the bytes repeat."""
        args = {"opus": ["-c:a", "libopus", "-b:a", bitrate or "16k", "-ar", "16000", "-f", "ogg"],
                "m4a": ["-c:a", "aac", "-b:a", bitrate or "32k", "-ar", "22050", "-f", "ipod"],
                "mp3": ["-c:a", "libmp3lame", "-b:a", bitrate or "64k", "-f", "mp3"]}[ext]
        meta = {"comment": MARK, **(tags or {}), **({"creation_time": iso(when)} if when else {})}
        pcm = (np.clip(samples, -1, 1) * 32000).astype(np.int16).tobytes()
        def make():
            return ffmpeg(["-f", "s16le", "-ar", "22050", "-ac", "1", "-i", "-"], args, meta, ext, pcm)
        return self.memoised("snd", [hashlib.sha256(pcm).hexdigest(), args, meta], make)

    # ---- video ----------------------------------------------------------------------------------------------

    def video(self, spec, frames, size, fps, samples, when, tags=None, ext="mp4", crf=27):
        """H.264 and AAC from an iterator of PIL frames. `spec` names the content for the cache."""
        def make():
            meta = {"comment": MARK, "creation_time": iso(when), **(tags or {})}
            with tempfile.TemporaryDirectory() as tmp:
                wav = pathlib.Path(tmp) / "a.raw"
                wav.write_bytes((np.clip(samples, -1, 1) * 32000).astype(np.int16).tobytes())
                inp = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
                       "-f", "s16le", "-ar", "22050", "-ac", "1", "-i", str(wav)]
                out = ["-c:v", "libx264", "-threads", "1", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-b:a", "48k", "-shortest", "-movflags", "+faststart+use_metadata_tags", "-f", "mp4"]
                return ffmpeg(inp, out, meta, ext, (f.tobytes() for f in frames()))
        return self.memoised("vid", [spec, size, fps, iso(when), tags, hashlib.sha256(samples.tobytes()).hexdigest()], make)


def ffmpeg(inp, out, meta, ext, feed):
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / f"o.{ext}"
        cmd = ["ffmpeg", "-v", "error", "-y", *inp, "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
               "-flags:a", "+bitexact", *sum((["-metadata", f"{k}={v}"] for k, v in meta.items()), []), *out, str(path)]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for chunk in ([feed] if isinstance(feed, bytes) else feed):
                p.stdin.write(chunk)
            p.stdin.close()
        except BrokenPipeError:
            pass                       # ffmpeg stops reading at the shorter stream
        err = p.stderr.read()
        if p.wait():
            raise RuntimeError(err.decode()[-1500:])
        return path.read_bytes()


def font(cache, size, name="robotomono"):
    return ImageFont.truetype(str(pathlib.Path(cache) / "fonts" / f"{name}.ttf"), size)


def dashcam_frames(cache, start, seconds, fps, speeds, gps, signs, seed, size=(960, 540), van=None):
    """A night drive seen through a windscreen, with the camera's date, time, speed and place burned in.

    speeds: (second, mph) points joined by straight lines. signs: (second, text) road signs that pass.
    van: (PNG, first second) a parked van the car draws up behind and stops beside.
    """
    W, H = size
    r = random.Random(seed)
    hz = int(H * .46)
    small, big = font(cache, 22), font(cache, 34, "roboto")
    stars = [(r.randrange(W), r.randrange(hz - 60)) for _ in range(60)]
    hills = [hz - 18 - int(16 * math.sin(i / 90 + seed) + 10 * math.sin(i / 31)) for i in range(W)]
    trees = [(r.uniform(0, 60), r.choice((-1, 1)), r.uniform(1.4, 2.4), r.uniform(2.5, 5)) for _ in range(46)]
    parked = Image.open(io.BytesIO(van[0])).convert("RGBA") if van else None
    secs, mph = [s for s, _ in speeds], [v for _, v in speeds]

    def frames():
        dist = 0.0
        for k in range(int(seconds * fps)):
            t = k / fps
            v = float(np.interp(t, secs, mph))
            dist += v * .447 / fps
            im = Image.new("RGB", size, (7, 9, 18))
            d = ImageDraw.Draw(im)
            for s in stars:
                d.point(s, (150, 150, 160))
            d.polygon([(0, hz), *((i, hills[i]) for i in range(0, W, 8)), (W, hz)], fill=(12, 16, 22))
            d.rectangle((0, hz, W, H), fill=(15, 19, 15))
            cx = W / 2 + 26 * math.sin(t / 5 + seed)
            d.polygon([(cx - 5, hz), (cx + 5, hz), (W * 1.12, H), (-W * .12, H)], fill=(36, 36, 39))
            d.polygon([(cx - 3, hz + 8), (cx + 3, hz + 8), (W * .86, H), (W * .14, H)], fill=(66, 64, 58))
            def at(z, side):
                y = hz + (H - hz) * 2.2 / z
                return cx + (W / 2 - cx) * min(1, 2.2 / z) + side * W * .62 * 2.2 / z, y
            for i in range(14):
                z = 2.2 + ((i * 6 - dist) % 84)
                (x0, y0), (x1, y1) = at(z, 0), at(z + 2.4, 0)
                w0, w1 = 13 * 2.2 / z, 13 * 2.2 / (z + 2.4)
                d.polygon([(x0 - w0, y0), (x0 + w0, y0), (x1 + w1, y1), (x1 - w1, y1)], fill=(205, 185, 70))
            for z0, side, off, tall in sorted(trees, key=lambda q: -((q[0] - dist) % 60)):
                z = 2.4 + (z0 - dist) % 60
                x, y = at(z, side * off)
                h = tall * 190 / z
                c = max(14, int(80 - z * 1.6))
                d.polygon([(x - h * .22, y), (x + h * .22, y), (x, y - h)], fill=(c // 3, c // 2 + 6, c // 3))
            for s, text in signs:
                if s <= t < s + 5:
                    z = 2.6 + (s + 5 - t) * 4
                    x, y = at(z, 1.15)
                    f = min(1.35, 4.2 / z)
                    lines = text.split("|")
                    fb = font(cache, max(8, int(54 * f)), "roboto")
                    w = max(d.textlength(l, fb) for l in lines) + 30 * f
                    h = (64 * len(lines) + 20) * f
                    x = min(x, W - w - 8)
                    d.rectangle((x + w / 2 - 4 * f, y - 120 * f, x + w / 2 + 4 * f, y), fill=(120, 120, 120))
                    d.rounded_rectangle((x, y - 120 * f - h, x + w, y - 120 * f), 10 * f, fill=(16, 110, 58), outline=(235, 235, 235), width=max(1, int(4 * f)))
                    for j, l in enumerate(lines):
                        d.text((x + 15 * f, y - 120 * f - h + (8 + 64 * j) * f), l, (245, 245, 245), fb)
            if van and t >= van[1]:
                near = min(1.0, (t - van[1]) / (seconds - 3 - van[1]))          # still for the last three seconds
                w = int(40 + 330 * near ** 1.6)
                small_van = parked.resize((w, int(w * 620 / 700)), Image.Resampling.LANCZOS)
                shade = Image.new("RGBA", small_van.size, (8, 10, 20, int(150 - 110 * near)))
                small_van.paste(Image.alpha_composite(small_van, shade), (0, 0), small_van)
                base = hz + 14 + int((H * .86 - hz) * near ** 1.2)
                im.paste(small_van, (int(cx + W * .05 + W * .12 * near), base - small_van.height), small_van)
                d = ImageDraw.Draw(im)
            d.polygon([(0, H), (0, H - 34), (W * .3, H - 52), (W * .7, H - 52), (W, H - 34), (W, H)], fill=(9, 9, 10))
            a = np.asarray(im).astype(np.int16)
            a = a + np.random.Generator(np.random.PCG64(seed * 100003 + k)).integers(-5, 6, (H, W, 1))
            im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
            d = ImageDraw.Draw(im)
            now = local(start + dt.timedelta(seconds=t))
            lat, lon = (gps[0][j] + (gps[1][j] - gps[0][j]) * t / seconds for j in (0, 1))
            text = f"{now:%m/%d/%Y %I:%M:%S %p}   {v:3.0f} MPH   N{lat:.4f} W{abs(lon):.4f}"
            d.rectangle((0, H - 34, W, H), fill=(0, 0, 0))
            d.text((14, H - 31), text, (255, 255, 255), small)
            d.text((W - 190, H - 31), "ROADEYE D2", (255, 255, 255), small)
            yield im
    return frames


def pan_frames(photo, seconds, fps, size=(960, 540)):
    """A slow move across a still photo, for ordinary home video."""
    im = Image.open(io.BytesIO(photo)).convert("RGB")
    f = max(size[0] * 1.25 / im.width, size[1] * 1.25 / im.height)
    im = im.resize((int(im.width * f), int(im.height * f)), Image.Resampling.LANCZOS)
    def frames():
        n = int(seconds * fps)
        for k in range(n):
            x = (im.width - size[0]) * k / n
            y = (im.height - size[1]) * (.5 + .4 * math.sin(k / 23))
            yield im.crop((int(x), int(y), int(x) + size[0], int(y) + size[1]))
    return frames


def match_video_frames(cache, scenes, score, start_minute, seconds, fps, seed, size=(960, 720)):
    """A room filmed by hand, cut into scenes. Each scene: {"until": second, "room": PNG, "box": the TV picture in it or
    None, "people": [(PNG, left, top, height)]}. A football match moves on the television."""
    for sc in scenes:
        sc["im"] = Image.open(io.BytesIO(sc["room"])).convert("RGB")
        sc["cut"] = [(Image.open(io.BytesIO(p)).convert("RGBA").resize((h // 2, h), Image.Resampling.LANCZOS), x, y) for p, x, y, h in sc.get("people", [])]
    box = next(sc["box"] for sc in scenes if sc.get("box"))
    f = font(cache, max(12, int(box[2] * .05)), "roboto")
    r = random.Random(seed)
    men = [[r.uniform(.1, .9), r.uniform(.2, .9), r.uniform(0, 6), i % 2] for i in range(16)]
    def frames():
        for k in range(int(seconds * fps)):
            t = k / fps
            scene = next(sc for sc in scenes if t < sc["until"])
            im = scene["im"].copy()
            if scene.get("box"):
                match(im, t)
            for i, (who, x, y) in enumerate(scene["cut"]):
                im.paste(who, (int(x + 12 * math.sin(t * 1.1 + 2 * i)), int(y + 6 * math.sin(t * 2.3 + i))), who)
            dx, dy = 14 + 9 * math.sin(t * 1.1 + seed), 12 + 7 * math.sin(t * .8)
            c = im.crop((int(dx), int(dy), im.width - 28 + int(dx) - 14, im.height - 24 + int(dy) - 12))
            yield c.resize(size, Image.Resampling.BILINEAR)

    def match(im, t):
        d = ImageDraw.Draw(im)
        x, y, w, h = box
        for i in range(10):
            d.rectangle((x + w * i / 10, y, x + w * (i + 1) / 10, y + h), fill=(47, 143, 58) if i % 2 else (40, 128, 50))
        line = dict(outline=(240, 240, 240), width=2)
        d.rectangle((x + w * .04, y + h * .12, x + w * .96, y + h * .95), **line)
        d.line((x + w / 2, y + h * .12, x + w / 2, y + h * .95), fill=(240, 240, 240), width=2)
        d.ellipse((x + w * .43, y + h * .41, x + w * .57, y + h * .66), **line)
        for m in men:
            px, py = m[0] + .05 * math.sin(t * .9 + m[2]), m[1] + .05 * math.cos(t * .7 + m[2])
            q = w * .009
            d.ellipse((x + w * px - q, y + h * py - q * 1.6, x + w * px + q, y + h * py + q * 1.6), fill=(245, 245, 245) if m[3] else (205, 30, 30))
        bx, by = .5 + .33 * math.sin(t * .8), .52 + .25 * math.sin(t * 1.3)
        d.ellipse((x + w * bx - 3, y + h * by - 3, x + w * bx + 3, y + h * by + 3), fill=(255, 255, 120))
        s = int(start_minute[0] * 60 + start_minute[1] + t)
        label = f" {score}  {s//60:02d}:{s%60:02d} "
        tw = d.textlength(label, f)
        d.rectangle((x + 10, y + 8, x + 10 + tw, y + 14 + f.size * 1.2), fill=(16, 32, 74))
        d.text((x + 10, y + 9), label, (255, 255, 255), f)
        lw = d.textlength(" LIVE ", f)
        d.rectangle((x + w - 10 - lw, y + 8, x + w - 10, y + 14 + f.size * 1.2), fill=(213, 0, 0))
        d.text((x + w - 10 - lw, y + 9), " LIVE ", (255, 255, 255), f)
    return frames
