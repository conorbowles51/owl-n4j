"""The demo case at the size and texture of a real case (lx-realcase): "Demo: State v. Mateo Ruiz (synthetic)".

Builds on ``demo_case.py``: every planted record, file name and carrier string of the old demo stays, and around it
come the ordinary lives of the six phone owners from January 2023, twenty months of bank records on eight accounts,
the State's Bates-numbered production, Brightwater's mailbox, full interview transcripts, business records and media.
Everything is invented and deterministic for a seed: ``python3 fixture_builder.py demo-real OUT``.

What realistic means, and the numbers, are in ``headless/realcase/SPEC.md`` on the server and in ``docs/demo-case.md``.
"""
from __future__ import annotations

import datetime as dt
import io
import random
import zlib
from dataclasses import replace
from pathlib import Path

try:
    from . import demo_case as dc
    from . import fixture_builder as fb
    from . import realcase_text as rt
except ImportError:  # pragma: no cover
    import demo_case as dc
    import fixture_builder as fb
    import realcase_text as rt

START = dt.date(2023, 1, 1)
EASTERN = dc.EASTERN
P = fb.Person

# Area codes for the people of ordinary life. 410 and 443 are left to the planted people, so no noise number can ever
# equal a planted one; every number is in the fictional 555-0100 to 555-0199 range.
AREAS = [240, 301, 202, 703, 571, 667, 302, 215, 267, 610, 484, 717, 724, 814, 412, 856, 609, 732, 908, 973, 201, 551,
         212, 646, 718, 917, 347, 516, 631, 914, 845, 518, 315, 585, 716, 607]


def noise_number(i: int) -> str:
    return f"+1{AREAS[(i // 100) % len(AREAS)]}5550{100 + i % 100:03d}"


class People:
    """The people of ordinary life, made as each phone needs them; each has a number no planted person has."""

    def __init__(self):
        self.all: list[fb.Person] = []
        self.n = 0

    def add(self, key: str, name: str, email_host: str = "example.com") -> fb.Person:
        num = noise_number(self.n)
        self.n += 1
        handle = "".join(ch for ch in name.lower().replace(" ", ".") if ch.isalnum() or ch == ".") or f"p{self.n}"
        p = P(key, name, [num], {"WhatsApp": num, "Telegram": f"@{handle.replace('.', '_')}{self.n}"},
              f"{handle}{self.n}@{email_host}")
        self.all.append(p)
        return p


def L(d: dt.datetime) -> dt.datetime:
    """A Baltimore wall-clock time as the naive UTC instant the reports carry."""
    return d.replace(tzinfo=EASTERN).astimezone(dt.timezone.utc).replace(tzinfo=None)


def _night_blocks(extra=()):
    """No ordinary record falls on a theft night's evening and early morning (17:00 to 08:00), so nothing invented
    stands next to a planted alibi or gap; ``extra`` adds (start, end) UTC windows."""
    out = []
    for _, day in dc.NIGHTS:
        out.append((L(dt.datetime.combine(day, dt.time(17))), L(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(8)))))
    return out + list(extra)


def _blocked(windows, gaps=()):
    allw = list(windows) + list(gaps)
    return lambda t: any(a <= t < b for a, b in allw)


# ---------------------------------------------------------------------------------------------------------------
# Photos, made small: a scene of shapes, never text, so no picture reads as a document


def scene_jpeg(seed: str, size=(640, 480)) -> bytes | None:
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:  # pragma: no cover
        return None
    r = random.Random(seed)
    w, h = size
    sky = tuple(r.randrange(90, 230) for _ in range(3))
    ground = tuple(r.randrange(30, 160) for _ in range(3))
    img = Image.new("RGB", size, sky)
    d = ImageDraw.Draw(img)
    horizon = r.randrange(h // 3, 2 * h // 3)
    d.rectangle([0, horizon, w, h], fill=ground)
    for _ in range(r.randrange(3, 9)):
        x, y = r.randrange(w), r.randrange(h)
        s = r.randrange(20, 160)
        col = tuple(r.randrange(0, 255) for _ in range(3))
        (d.ellipse if r.random() < 0.5 else d.rectangle)([x, y, x + s, y + int(s * r.uniform(0.5, 1.6))], fill=col)
    img = img.filter(ImageFilter.GaussianBlur(r.uniform(0.6, 2.2)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=r.randrange(55, 80))
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------------------------
# One phone's ordinary life


class Life:
    """Adds an ordinary life to a demo phone's script: threads, calls, contacts, routine positions, notifications,
    installed apps, Wi-Fi networks and camera pictures."""

    def __init__(self, spec: fb.PhoneSpec, people: People, seed: int, blocks, start: dt.date = START):
        self.spec = spec
        self.start = start
        self.people = people
        self.rng = random.Random(seed)
        self.blocked = _blocked(blocks, spec.gaps)
        self.end = spec.extraction_date - dt.timedelta(days=2)
        self.script = spec.script or fb.Script()
        self.chats: list[fb.ScriptChat] = []
        self.calls: list[tuple] = []
        self.contacts: list[tuple] = []
        self.tracks: list[tuple] = []
        self.notes: list[tuple] = []
        self.records: list[tuple] = []
        self.files: list[fb.ScriptFile] = []
        self.saved: dict = {}

    def person(self, key: str, saved: str, contact=True) -> fb.Person:
        p = self.people.add(key, saved)
        self.saved[key] = saved
        if contact:
            self.contacts.append((saved, list(p.numbers), {}))
        return p

    def thread(self, th: rt.Thread, *, merge_into: fb.ScriptChat | None = None, calls_per_week: float = 0.0):
        lines = rt.make_lines(th, random.Random(th.seed or zlib.crc32(th.key.encode())), L, self.blocked)
        if merge_into is not None:
            merge_into.lines = sorted(list(merge_into.lines) + lines, key=lambda x: x[0])
        elif lines:
            self.chats.append(fb.ScriptChat(th.app, th.members, lines, name=th.name))
        if calls_per_week:
            self.call_series(th.members[0], th.start, th.end, calls_per_week, th.hours)
        return lines

    def call_series(self, key: str, start: dt.date, end: dt.date, per_week: float, hours=(8, 21)):
        days = (end - start).days + 1
        for _ in range(int(days / 7 * per_week)):
            day = start + dt.timedelta(days=self.rng.randrange(days))
            t = L(dt.datetime.combine(day, dt.time(self.rng.randrange(*hours), self.rng.randrange(60))))
            if self.blocked(t):
                continue
            r = self.rng.random()
            status = "Established" if r < 0.72 else ("Missed" if r < 0.92 else "Rejected")
            secs = int(self.rng.lognormvariate(4.6, 1.0)) if status == "Established" else 0
            self.calls.append((t, key, "Outgoing" if self.rng.random() < 0.5 else "Incoming", status, min(secs, 5400)))

    def routine(self, places: list[tuple], start: dt.date | None = None, until: dt.date | None = None):
        """``places``: (lat, lon, weekdays, hour, minute, accuracy, chance); one fix per matching day."""
        day = start or self.start
        while day <= min(self.end, until or self.end):
            for lat, lon, wdays, hh, mm, acc, chance in places:
                if day.weekday() in wdays and self.rng.random() < chance:
                    t = L(dt.datetime.combine(day, dt.time(hh, mm)) + dt.timedelta(minutes=self.rng.randrange(-25, 25)))
                    if not self.blocked(t):
                        self.tracks.append((t, lat + self.rng.uniform(-6e-5, 6e-5), lon + self.rng.uniform(-6e-5, 6e-5), acc))
            day += dt.timedelta(days=1)

    def notify(self, service: str, title: str, make, per_week: float, start: dt.date | None = None,
               end: dt.date | None = None, hours=(7, 22)):
        s, e = start or self.start, end or self.end
        days = (e - s).days + 1
        for _ in range(max(0, int(days / 7 * per_week))):
            day = s + dt.timedelta(days=self.rng.randrange(days))
            t = L(dt.datetime.combine(day, dt.time(self.rng.randrange(*hours), self.rng.randrange(60), self.rng.randrange(60))))
            if not self.blocked(t):
                self.notes.append((t, service, title, make(self.rng)))

    def one_offs(self, n: int, maker, app="Native Messages"):
        """Single texts from numbers nobody saved: spam, wrong numbers, codes."""
        for i in range(n):
            key = f"{self.spec.label.lower()}-unknown-{i}"
            p = self.people.add(key, "")
            day = self.start + dt.timedelta(days=self.rng.randrange(max(1, (self.end - self.start).days)))
            t = L(dt.datetime.combine(day, dt.time(self.rng.randrange(8, 21), self.rng.randrange(60))))
            if not self.blocked(t):
                self.chats.append(fb.ScriptChat(app, [p.key], [(t, p.key, maker(self.rng), "Intact", None)]))

    def apps(self, names: list[tuple]):
        for name, ident, version in names:
            when = L(dt.datetime.combine(self.start, dt.time(12)) - dt.timedelta(days=self.rng.randrange(30, 900)))
            self.records.append(("InstalledApplication", (("Name", "String", name), ("Identifier", "String", ident),
                                                          ("Version", "String", version), ("PurchaseDate", "TimeStamp", when),
                                                          ("Source", "String", "Installed Applications"))))

    def wifi(self, names: list[str]):
        for k, ssid in enumerate(names):
            t = L(dt.datetime.combine(self.end, dt.time(9)) - dt.timedelta(days=self.rng.randrange(0, 400)))
            self.records.append(("WirelessNetwork", (("Source", "String", "Wi-Fi"), ("SSId", "String", ssid),
                                                     ("SecurityMode", "String", "WPA2"), ("LastConnection", "TimeStamp", t),
                                                     ("BSSId", "String", ":".join(f"{self.rng.randrange(256):02x}" for _ in range(6))))))

    def camera(self, n: int, folder: str, stem: str, places: list[tuple], model: str):
        for i in range(n):
            day = self.start + dt.timedelta(days=self.rng.randrange(max(1, (self.end - self.start).days)))
            t = L(dt.datetime.combine(day, dt.time(self.rng.randrange(9, 20), self.rng.randrange(60))))
            if self.blocked(t):
                continue
            data = scene_jpeg(f"{self.spec.label}-{i}")
            if data is None:
                return
            lat, lon = self.rng.choice(places)
            name = f"{stem}{t:%Y%m%d}_{i:04d}.jpg"
            meta = (("EXIFCameraMaker", "Synthetic"), ("EXIFCameraModel", model),
                    ("ExifEnumGPSLatitude", f"{lat:.6f}"), ("ExifEnumGPSLongitude", f"{lon:.6f}"))
            self.files.append(fb.ScriptFile(f"{self.spec.label}-cam{i}", name, f"{folder}/{name}", data, t, meta=meta,
                                            position=(lat, lon) if self.rng.random() < 0.8 else None))

    def finish(self) -> fb.PhoneSpec:
        s = self.script
        script = fb.Script(chats=list(s.chats) + self.chats, calls=list(s.calls) + self.calls,
                           tracks=list(s.tracks) + self.tracks, notifications=list(s.notifications) + self.notes,
                           emails=list(s.emails), contacts=list(s.contacts) + self.contacts,
                           saved_names={**self.saved, **s.saved_names}, files=list(s.files) + self.files,
                           records=list(s.records) + self.records)
        return replace(self.spec, script=script, scale=0.0, random_chats=False, random_locations=False,
                       period_days=(self.spec.extraction_date - self.start).days)


def _chat(spec: fb.PhoneSpec, app: str, member: str) -> fb.ScriptChat:
    return next(c for c in spec.script.chats if c.app == app and c.members == [member])


def T(key, app, members, kind, rate, voices, *, start=START, end=None, slots=None, hours=(8, 22), name=None,
      opens=0.5, seed=0):
    return rt.Thread(key, app, members, kind, rate, start, end or dt.date(2024, 6, 12), voices, slots or {}, hours, name,
                     opens, seed)


def _mirror(lines, owner_key: str, other_key: str):
    """A conversation generated on one phone, as the other party's phone holds it."""
    swap = lambda w: other_key if w == "owner" else ("owner" if w == owner_key else w)
    return [(t, swap(w), text, d, f) for t, w, text, d, f in lines]


APPS_COMMON = [("Messages", "com.example.messages", "14.2"), ("Phone", "com.example.dialer", "11.0"),
               ("Camera", "com.example.camera", "9.1"), ("Skyvane Weather", "com.example.skyvane", "6.4.2"),
               ("Calculator", "com.example.calculator", "3.0"), ("Maps", "com.example.maps", "22.18"),
               ("Pocketwire", "com.example.pocketwire", "8.12.0"), ("WhatsApp", "com.whatsapp", "2.24.10"),
               ("Clock", "com.example.clock", "7.2"), ("Photos", "com.example.photos", "6.75")]


def mateo_life(people: People) -> fb.PhoneSpec:
    spec = dc.mateo_phone()
    life = Life(spec, people, 7101, _night_blocks([(L(dt.datetime(2024, 6, 8, 12)), L(dt.datetime(2024, 6, 8, 20)))]))
    end = life.end
    kids = ["Sofi", "Mateíto", "the kids", "Sofi and Mateíto"]
    fam = {"kid": kids, "relative": ["tu mamá", "Inés", "Tío Beto", "my mom"], "work": ["the shop"],
           "kidthing": ["soccer practice", "a dentist checkup", "a school concert", "picture day", "a science project"],
           "kidplace": ["the park on Calder Mill", "the library", "soccer"], "pet": ["", "Canela got into the trash again"]}
    life.thread(T("mateo-lucia", "WhatsApp", ["lucia"], "partner", 18, {"A": "dad", "lucia": "warm"}, end=end, slots=fam,
                  hours=(6, 23)), merge_into=_chat(spec, "WhatsApp", "lucia"), calls_per_week=3)
    life.thread(T("mateo-rosa", "WhatsApp", ["rosa"], "parent_es", 6, {"A": "dad", "rosa": "mum_es"}, end=end,
                  slots={"kid": ["Sofi", "Mateíto", "los niños"]}, opens=0.5), merge_into=_chat(spec, "WhatsApp", "rosa"),
                calls_per_week=1.5)
    ines = life.person("mateo-ines", "Inés 👩‍⚕️")
    life.thread(T("mateo-ines", "WhatsApp", [ines.key], "sibling", 2.5, {"A": "dad", ines.key: "jokey"}, end=end,
                  slots={"relative": ["mamá", "Tío Beto", "Lucía"], "kid": kids, "friend": ["Beto", "Ramón"],
                         "team": ["the Orioles", "the Harbor Owls"]}), calls_per_week=0.5)
    beto = life.person("mateo-beto", "Beto")
    life.thread(T("mateo-beto", "Native Messages", [beto.key], "friend", 1.5, {"A": "brisk", beto.key: "texter"},
                  end=end, slots={"team": ["the Harbor Owls", "Deportivo Larkfield"], "friend": ["Ramón", "Chuy"]}), calls_per_week=0.4)
    men = [life.person(f"mateo-church{i}", n) for i, n in enumerate(["Hector S.", "Don Arturo", "Pablo (church)", "Ray Lindqvist", "Fr. Tomas office"])]
    life.thread(T("mateo-church", "WhatsApp", [m.key for m in men], "church", 3, {"*": "polite", "A": "dad"}, end=end,
                  name="Hombres de la parroquia", slots={"relative": ["Doña Elena", "Pablo's dad", "the Herrera family"],
                                                      "dish": ["tamales", "rice", "agua de jamaica", "pan dulce"],
                                                      "churchnote": ["the parish festival needs grill volunteers",
                                                                     "confessions move to 4pm on Saturday",
                                                                     "the roof fund is at 70 percent"]}))
    parents = [life.person(f"mateo-soccer{i}", n) for i, n in enumerate(["Coach Danny", "Amber (Liam's mom)", "Kev Ostrowski", "Priti (Asha's mom)", "Marisol R."])]
    life.thread(T("mateo-soccer", "WhatsApp", [m.key for m in parents], "league", 2.5, {"*": "neat", "A": "dad"}, end=end,
                  name="U10 Kestrels parents", slots={"kid": ["Mateíto", "Liam", "Asha", "Noah"],
                                                      "snackfam": ["the Ruizes", "the Ostrowskis", "Asha's family"],
                                                      "field": ["Wexmoor Park field 2", "the rec center turf"],
                                                      "kidthing": ["shin guard", "water bottle", "jacket"]}))
    shop = {"shopname": ["Ruiz Auto & Tire", "the shop"]}
    for i in range(34):
        c = life.person(f"mateo-cust{i}", f"{rt.THREAD_SLOTS['car'][i % 6]} {['Rob', 'Tina', 'Mr Abara', 'Jess', 'Wally', 'Ana', 'Greg', 'Sheila', 'Omar', 'Vic', 'Dot', 'Lee'][i % 12]}")
        s = START + dt.timedelta(days=(i * 17) % 520)
        life.thread(T(f"mateo-cust{i}", "Native Messages", [c.key], "customer", 2.5, {"A": "brisk", c.key: ["neat", "texter", "polite", "terse"][i % 4]},
                      start=s, end=min(end, s + dt.timedelta(days=12)), slots=shop, hours=(8, 18), opens=0.5),
                    calls_per_week=1)
    ken = life.person("mateo-corbel", "Ken - Corbel parts")
    life.thread(T("mateo-corbel", "Native Messages", [ken.key], "supplier", 1.5, {"A": "brisk", ken.key: "neat"}, end=end,
                  hours=(7, 17), slots={"car": ["Silverado", "Accord", "Odyssey", "Corolla"]}), calls_per_week=1.5)
    landlord = life.person("mateo-hvac", "Brennick Heating")
    life.thread(T("mateo-hvac", "Native Messages", [landlord.key], "household", 0.15, {"A": "brisk", landlord.key: "neat"},
                  end=end, slots={"name": ["Mateo"]}, opens=0.2))
    for k, (saved, svc) in enumerate([("Larkfield CU", "Larkfield Tradesmen CU")]):
        life.notify("com.example.larkfield", saved, lambda r: rt.expand(
            "(Larkfield CU|Larkfield Tradesmen CU): (A debit of|Purchase of) {money} (posted|was made) on card ending 8830(.| at a merchant.)", r, {}), 4)
    life.notify("com.example.messages", "", lambda r: rt.otp(r, "Larkfield"), 0.6)
    life.notify("com.example.parcelbay", "Parcelbay", lambda r: rt.delivery(r, "Parcelbay"), 0.8)
    life.notify("com.example.messages", "", lambda r: rt.appointment(r, "Wexmoor Pediatric Dental"), 0.15)
    life.notify("com.example.skyvane", "Skyvane Weather", lambda r: rt.expand(
        "(Rain|Thunderstorms|Snow showers|Freezing fog) (expected|likely) (after {clock}|this evening|tomorrow morning)", r, {}), 1.2)
    life.one_offs(40, rt.spam)
    life.routine([(*dc.MATEO_HOME, range(7), 7, 10, 6, 0.6), (*dc.GARAGE, range(6), 10, 30, 8, 0.7),
                  (*dc.MATEO_HOME, range(7), 19, 40, 6, 0.5), (39.28851, -76.71902, [6], 10, 30, 15, 0.6),
                  (39.27322, -76.69511, [5], 9, 15, 12, 0.35), (39.29914, -76.70833, range(7), 17, 50, 20, 0.15)],
                 start=START)
    life.apps(APPS_COMMON + [("Larkfield CU", "com.example.larkfield", "5.3.1"), ("ShopTicket", "com.example.shopticket", "2.9"),
                             ("Parcelbay", "com.example.parcelbay", "18.4"), ("Kickline Soccer", "com.example.kickline", "4.1")])
    life.wifi(["RuizHome", "RuizAuto-Office", "Parroquia-Guest", "Wexmoor-Library", "Quillans-Guest"])
    life.camera(220, "/private/var/mobile/Media/DCIM/105APPLE", "IMG_", [dc.MATEO_HOME, dc.GARAGE, (39.28851, -76.71902)],
                "iPhone (Phone PH1)")
    return life.finish()


DOCK_CREW = ["Ray Batista", "Dana Kowalczyk", "Luis Ferreira", "Marcus Odell", "Tiff Ngata", "Big Sal", "Hollis (lead)"]
DOCK_SLOTS = {"coworker": ["Ray", "Dana", "Luis", "Tiff", "Sal", "Hollis"], "trailer": ["4417", "2290", "8813", "3306", "7741"],
              "po": ["448172", "451209", "452330", "460118"], "thing": ["hoodie", "lunch bag", "box cutter", "phone charger"]}


def dock_group(people: People):
    """Brightwater's B-shift dock chat: on Kell's phone until he is fired on 20 April 2024, on Okafor's throughout."""
    crew = [people.add(f"dock{i}", n) for i, n in enumerate(DOCK_CREW)]
    keys = [p.key for p in crew]
    blocked = _blocked(_night_blocks())
    before = rt.make_lines(T("dock-a", "WhatsApp", keys + ["dee"], "work_dock", 6, {"*": "terse", "A": "brisk", "dock6": "boss"},
                             end=dt.date(2024, 4, 19), slots=DOCK_SLOTS, hours=(6, 23), seed=811), random.Random(811), L, blocked)
    after = rt.make_lines(T("dock-b", "WhatsApp", keys, "work_dock", 6, {"*": "terse", "A": "brisk", "dock6": "boss"},
                            start=dt.date(2024, 4, 22), end=dt.date(2024, 6, 18), slots=DOCK_SLOTS, hours=(6, 23), seed=812),
                          random.Random(812), L, blocked)
    return crew, before, after


def kell_life(people: People, dock) -> tuple[fb.PhoneSpec, list]:
    spec = dc.kell_phone()
    life = Life(spec, people, 7102, _night_blocks())
    end = life.end
    crew, before, _ = dock
    for p in crew:
        life.saved[p.key] = p.name.split()[0]
        life.contacts.append((p.name.split()[0], list(p.numbers), {}))
    life.chats.append(fb.ScriptChat("WhatsApp", [p.key for p in crew] + ["dee"], before, name="B shift dock"))
    pair = rt.make_lines(T("kell-bri", "Native Messages", ["brianna"], "partner", 22, {"A": "texter", "brianna": "warm"},
                           end=end, slots={"kid": ["your nephew", "Kayla's kids"], "relative": ["your mom", "Kayla", "my brother"],
                                           "work": ["the warehouse", "work"], "pet": ["", "Biscuit chewed the remote"]},
                           hours=(7, 24), seed=7201), random.Random(7201), L, life.blocked)
    life.chats.append(fb.ScriptChat("Native Messages", ["brianna"], pair))
    life.call_series("brianna", START, end, 4, (8, 23))
    cody = life.person("kell-cody", "Cody")
    life.thread(T("kell-cody", "Native Messages", [cody.key], "sibling", 2, {"A": "texter", cody.key: "young"}, end=end,
                  slots={"relative": ["mom", "Uncle Ray", "Grandpa"], "friend": ["Jalen", "Tre"], "team": ["the Harbor Owls"],
                         "memory": ["the time the boat motor died", "Grandpa's truck in the ditch"]}), calls_per_week=0.6)
    mom = life.person("kell-mom", "Mom")
    life.thread(T("kell-mom", "Native Messages", [mom.key], "kid", 1.5, {"A": "texter", mom.key: "warm"}, end=end, opens=0.2,
                  slots={"friend": ["Bri"], "mechanic": ["the shop on Calder Mill"]}), calls_per_week=1)
    hoops = [life.person(f"kell-hoops{i}", n) for i, n in enumerate(["Jalen", "Tre", "Big Mike", "Shawn K", "Vic"])]
    life.thread(T("kell-hoops", "WhatsApp", [p.key for p in hoops], "friend", 2, {"*": "young", "A": "texter"}, end=end,
                  name="tues hoops", slots={"team": ["the Harbor Owls", "the Ridge Foxes"], "restaurant": ["the wing spot", "Tullimore's"],
                                            "plan": ["a run at the Y", "hoops tuesday", "the cookout"]}))
    jalen = hoops[0]
    life.thread(T("kell-jalen", "Telegram", [jalen.key], "friend", 1.5, {"A": "texter", jalen.key: "young"}, end=end,
                  hours=(18, 24), slots={"thing": ["controller", "headset", "PS"], "plan": ["ranked tonight", "the new season"]}))
    office = life.person("kell-larkmont", "Larkmont Apts office")
    life.thread(T("kell-larkmont", "Native Messages", [office.key], "household", 0.2, {"A": "terse", office.key: "neat"}, end=end,
                  slots={"name": ["Travis", "resident"]}, opens=0.2))
    life.notify("com.example.kestrelpoint", "Kestrel Point", lambda r: rt.expand(
        "(Kestrel Point Bank|Kestrel Point): (Card ending 4471 was used for|A purchase of) {money} (at a merchant|online)(.|. Not you? Call us.)", r, {}), 5)
    life.notify("com.example.kestrelpoint", "Kestrel Point", lambda r: rt.expand(
        "Kestrel Point Bank: your available balance is below (\\$100|\\$50|\\$200)(.|. Tap to view.)", r, {}).replace("\\", ""), 0.4)
    life.notify("com.example.pocketwire", "Pocketwire", lambda r: rt.expand(
        "(Jalen|Tre|Cody) (sent you|requested) {money} (for (wings|gas|tickets|the game)|)", r, {}), 0.6)
    life.notify("com.example.dashplate", "Dashplate", lambda r: rt.expand(
        "(Your order is on the way|Your food has arrived|Order confirmed): (Tullimore Pizza|Lantern Wok|Wingrove Wings)", r, {}), 1.5)
    life.notify("com.example.messages", "", lambda r: rt.otp(r, "Dashplate"), 0.5)
    life.one_offs(55, rt.spam)
    life.routine([(*dc.KELL_APT, range(7), 8, 0, 10, 0.5), (*dc.KELL_APT, range(7), 21, 30, 10, 0.4),
                  (39.27011, -76.66003, [1], 19, 0, 15, 0.6)], start=START)
    life.routine([(*dc.WAREHOUSE, range(5), 15, 30, 12, 0.6)], start=START, until=dt.date(2024, 4, 19))  # fired 20 April
    life.apps(APPS_COMMON + [("Kestrel Point Mobile", "com.example.kestrelpoint", "12.0.4"), ("Dashplate", "com.example.dashplate", "31.2"),
                             ("Benchyard", "com.example.benchyard", "7.7"), ("Telegram", "org.telegram.messenger", "10.9"),
                             ("Gridiron Fantasy", "com.example.gridiron", "3.3")])
    life.wifi(["Larkmont-3C", "BW-Dock-Guest", "Tullimore Free WiFi", "Bri's place"])
    life.camera(140, "/storage/emulated/0/DCIM/Camera", "IMG_", [dc.KELL_APT, (39.27011, -76.66003)], "Phone PH2")
    return life.finish(), pair


def burner_life(people: People) -> fb.PhoneSpec:
    """The prepaid phone stays sparse: the carrier's balance texts, a few wrong numbers and spam."""
    spec = dc.burner_phone()
    life = Life(spec, people, 7103, _night_blocks())
    life.end = spec.extraction_date - dt.timedelta(days=2)
    s = dt.date(2024, 2, 26)
    life.notify("com.example.messages", "TalkLite", lambda r: rt.expand(
        "TalkLite: (your balance is|balance:) ${n}.{n}0(.| - refill at talklite.example.com)", r, {}), 1.2, start=s, end=life.end)
    life.notify("com.example.messages", "TalkLite", lambda r: rt.expand(
        "TalkLite: your (30-day|monthly) plan renews {day}(.| - make sure you have \\$25 on the account.)", r, {}).replace("\\", ""),
                0.25, start=s, end=life.end)
    rng = random.Random(7193)
    for i in range(9):
        key = f"ph3-unknown-{i}"
        p = people.add(key, "")
        day = s + dt.timedelta(days=rng.randrange((life.end - s).days))
        t = L(dt.datetime.combine(day, dt.time(rng.randrange(10, 19), rng.randrange(60))))
        if not life.blocked(t):
            life.chats.append(fb.ScriptChat("Native Messages", [key], [(t, key, rt.spam(rng), "Intact", None)]))
    life.apps([("Messages", "com.example.messages", "9.0"), ("Phone", "com.example.dialer", "8.0"),
               ("TalkLite", "com.example.talklite", "1.4")])
    out = life.finish()
    return replace(out, period_days=(spec.extraction_date - s).days)


def okafor_life(people: People, voice, dock) -> fb.PhoneSpec:
    spec = dc.okafor_phone(voice)
    life = Life(spec, people, 7104, _night_blocks())
    end = life.end
    crew, before, after = dock
    for p in crew:
        life.saved[p.key] = p.name
        life.contacts.append((p.name, list(p.numbers), {}))
    mirrored = _mirror(before, "dee", "kell")
    life.chats.append(fb.ScriptChat("WhatsApp", [p.key for p in crew] + ["kell"], mirrored + _mirror(after, "dee", "kell"),
                                    name="B shift dock"))
    tasha = life.person("dee-tasha", "Tasha 💕")
    life.thread(T("dee-tasha", "WhatsApp", [tasha.key], "partner", 20, {"A": "terse", tasha.key: "warm"}, end=end, hours=(6, 24),
                  slots={"kid": ["Jayden", "the baby"], "kidthing": ["a checkup", "shots", "daycare pickup"],
                         "relative": ["your mom", "my mom", "Aunt Pat"], "work": ["the warehouse"],
                         "grocery": ["formula", "diapers", "wipes", "milk", "bread", "plantains"]}), calls_per_week=4)
    ma = life.person("dee-mom", "Mum")
    life.thread(T("dee-mom", "Native Messages", [ma.key], "kid", 1.2, {"A": "terse", ma.key: "dad"}, end=end, opens=0.2,
                  slots={"friend": ["Tasha"], "mechanic": ["Mateo's place on Brandt"]}), calls_per_week=1.5)
    ff = [life.person(f"dee-ff{i}", n) for i, n in enumerate(["Chuks", "Femi O", "Darnell", "Kev (work)", "Andre P", "Marcus T"])]
    life.thread(T("dee-ff", "WhatsApp", [p.key for p in ff], "league", 3, {"*": "jokey", "A": "terse"}, end=end,
                  name="Gridiron League 2023", slots={"team": ["Femi's squad", "Darnell's team", "the champ"],
                                                      "player": ["his running back", "my kicker", "the rookie WR"],
                                                      "kid": ["Jayden", "Femi Jr"]}))
    life.notify("com.example.larkfield", "Larkfield CU", lambda r: rt.expand(
        "Larkfield CU: (Debit card purchase|Purchase) of {money} (approved|posted)(.| on card ending 2093.)", r, {}), 4)
    life.notify("com.example.gridiron", "Gridiron Fantasy", lambda r: rt.expand(
        "(Your matchup is final|Waivers have processed|Trade offer received)(.|: check the app.)", r, {}), 1, start=dt.date(2023, 9, 1))
    life.notify("com.example.messages", "", lambda r: rt.appointment(r, "Calder Family Pediatrics"), 0.2)
    life.one_offs(35, rt.spam)
    life.routine([(*dc.OKAFOR_HOME, range(7), 9, 0, 10, 0.6), (*dc.WAREHOUSE, range(5), 16, 0, 12, 0.65),
                  (*dc.OKAFOR_HOME, range(7), 0, 40, 10, 0.3)], start=START)
    life.apps(APPS_COMMON + [("Larkfield CU", "com.example.larkfield", "5.3.1"), ("Gridiron Fantasy", "com.example.gridiron", "3.3"),
                             ("Telegram", "org.telegram.messenger", "10.9"), ("Babytrack", "com.example.babytrack", "2.0")])
    life.wifi(["Okafor-5G", "BW-Dock-Guest", "Calder Peds Guest"])
    life.camera(160, "/storage/emulated/0/DCIM/Camera", "IMG_", [dc.OKAFOR_HOME, (39.30110, -76.63302)], "Phone PH4")
    return life.finish()


def brianna_life(people: People, pair) -> tuple[fb.PhoneSpec, bool]:
    spec, made = dc.brianna_phone()
    life = Life(spec, people, 7105, _night_blocks())
    end = life.end
    life.chats.append(fb.ScriptChat("Native Messages", ["kell"], [l for l in _mirror(pair, "brianna", "kell") if l[0].date() < end]))
    life.call_series("kell", START, end, 3, (8, 23))
    kayla = life.person("bri-kayla", "Kayla 👯")
    life.thread(T("bri-kayla", "WhatsApp", [kayla.key], "sibling", 6, {"A": "young", kayla.key: "jokey"}, end=end,
                  slots={"relative": ["mom", "Aunt Rhonda", "Grandma Bev"], "kid": ["Mason", "Lily", "the kids"],
                         "friend": ["Nia", "Courtney"], "team": ["the Harbor Owls"]}), calls_per_week=1.5)
    mom = life.person("bri-mom", "Mom ❤️")
    life.thread(T("bri-mom", "Native Messages", [mom.key], "kid", 2, {"A": "young", mom.key: "warm"}, end=end, opens=0.3,
                  slots={"friend": ["Travis", "Kayla"], "mechanic": ["the shop on Calder Mill"]}), calls_per_week=1)
    salon = [life.person(f"bri-salon{i}", n) for i, n in enumerate(["Nia (salon)", "Courtney B", "Ms. Joyce", "Gabby", "Tam"])]
    life.thread(T("bri-salon", "WhatsApp", [p.key for p in salon], "salon", 5, {"*": "texter", "A": "young", "bri-salon2": "boss"},
                  end=end, name="Glossmere Studio staff", slots={"coworker": ["Nia", "Courtney", "Gabby", "Tam"]}, hours=(8, 21)))
    girls = [life.person(f"bri-girls{i}", n) for i, n in enumerate(["Jas", "Mo", "Kels"])]
    life.thread(T("bri-girls", "WhatsApp", [p.key for p in girls], "friend", 4, {"*": "young", "A": "young"}, end=end,
                  name="girls 💅", slots={"restaurant": ["the hibachi place", "brunch on Ferrow", "Taqueria Tessaly"],
                                          "plan": ["girls night", "Jas's birthday", "the beach weekend"], "team": ["the Harbor Owls"]}))
    for i in range(18):
        c = life.person(f"bri-client{i}", f"{['Tia', 'Renee', 'Ashley', 'Mel', 'Kim', 'Dee Dee'][i % 6]} {['hair', 'client', 'braids'][i % 3]}")
        s = START + dt.timedelta(days=(i * 29) % 520)
        life.thread(T(f"bri-client{i}", "Native Messages", [c.key], "salon", 1.5, {"A": "texter", c.key: "polite"}, start=s,
                      end=min(end, s + dt.timedelta(days=60)), hours=(9, 20)))
    life.notify("com.example.kestrelpoint", "Kestrel Point", lambda r: rt.expand(
        "Kestrel Point Bank: (a purchase of|card ending 0938 was used for) {money}(.| online.)", r, {}), 4)
    life.notify("com.example.parcelbay", "Parcelbay", lambda r: rt.delivery(r, "Parcelbay"), 2)
    life.notify("com.example.glowcart", "Glowcart", lambda r: rt.expand(
        "(Flash sale|Back in stock|Your cart misses you): (lashes|serums|the set you saved)( - 20% off today|)", r, {}), 1.5)
    life.notify("com.example.messages", "", lambda r: rt.otp(r, "Glowcart"), 0.5)
    life.one_offs(45, rt.spam)
    brihome = (39.28644, -76.60581)
    salon_at = (39.29490, -76.61432)
    life.routine([(*brihome, range(7), 8, 30, 10, 0.6), (*salon_at, [1, 2, 3, 4, 5], 13, 0, 12, 0.7),
                  (*dc.KELL_APT, [4, 5, 6], 22, 0, 10, 0.3)], start=START)
    life.apps(APPS_COMMON + [("Kestrel Point Mobile", "com.example.kestrelpoint", "12.0.4"), ("Glowcart", "com.example.glowcart", "4.4"),
                             ("Parcelbay", "com.example.parcelbay", "18.4"), ("Chairbook", "com.example.chairbook", "2.2")])
    life.wifi(["ColeHome", "Glossmere", "Larkmont-3C"])
    life.camera(420, "/storage/emulated/0/DCIM/Camera", "IMG_", [brihome, salon_at, dc.KELL_APT], "Phone PH5")
    return life.finish(), made


def marsh_life(people: People) -> fb.PhoneSpec:
    spec = dc.marsh_phone()
    life = Life(spec, people, 7106, _night_blocks())
    end = life.end
    life.thread(T("lena-joan", "Native Messages", ["joan"], "sibling", 6, {"A": "dad", "joan": "warm"}, end=end,
                  slots={"relative": ["Andre", "Mama", "Aunt Bernice"], "kid": ["Andre", "the girls"], "friend": ["Pastor Reid", "Wanda"],
                         "event": ["the choir anniversary", "the family reunion"], "thing": ["roaster", "folding table", "big cooler"]}),
                merge_into=_chat(spec, "Native Messages", "joan"), calls_per_week=3)
    andre = life.person("lena-andre", "Andre (my baby)")
    life.thread(T("lena-andre", "Native Messages", [andre.key], "kid", 3, {"A": "dad", andre.key: "young"}, end=end, opens=0.5,
                  slots={"friend": ["Keisha", "his roommate"], "mechanic": ["the shop on Calder Mill"]}), calls_per_week=1.5)
    guards = [life.person(f"lena-guard{i}", n) for i, n in enumerate(["Sgt. Mabry (Vantor)", "Otis", "Renata", "Clyde N", "Dispatch Vantor"])]
    life.thread(T("lena-guards", "WhatsApp", [p.key for p in guards], "guard", 4, {"*": "terse", "A": "dad", "lena-guard0": "boss"},
                  end=end, name="Vantor Security - Fenwick sites", slots={"coworker": ["Otis", "Renata", "Clyde"]}, hours=(5, 24)))
    choir = [life.person(f"lena-choir{i}", n) for i, n in enumerate(["Sis. Albertine", "Bro. Harlan", "Wanda (alto)", "Pastor Reid", "Min. Cheryl"])]
    life.thread(T("lena-choir", "WhatsApp", [p.key for p in choir], "church", 3, {"*": "polite", "A": "dad"}, end=end,
                  name="Hallowmere Chapel Choir", slots={"relative": ["Sis. Albertine", "Bro. Harlan's wife", "the Gaines family"],
                                                    "dish": ["greens", "cornbread", "potato salad", "peach cobbler"]}))
    # Joan's rent splits arrive on Pocketwire, the app Kell's $500 came through
    for m in range(20):
        y, mo = 2023 + (m // 12), m % 12 + 1
        d = dt.date(y, mo, 1) - dt.timedelta(days=2)
        if d > end:
            break
        t = L(dt.datetime.combine(d, dt.time(18, 5 + m)))
        amount = 412.50 if y == 2023 else 437.50
        life.notes.append((t, "com.example.pocketwire", "Pocketwire", f"You sent ${amount:,.2f} to Joan Marsh: rent half 🏠"))
        if m % 3 == 1:
            life.notes.append((t + dt.timedelta(days=9), "com.example.pocketwire", "Pocketwire",
                               f"Joan Marsh sent you ${60 + m * 3:.2f}: lights bill"))
    life.notify("com.example.messages", "", lambda r: rt.appointment(r, "Fenwick Family Clinic"), 0.2)
    life.notify("com.example.messages", "Corder Pharmacy", lambda r: rt.expand(
        "Corder Pharmacy: (your prescription is ready for pickup|a refill is due)(.| Reply STOP to end.)", r, {}), 0.6)
    life.notify("com.example.oldferrow", "Old Ferrow", lambda r: rt.expand(
        "Old Ferrow Savings: (deposit of|purchase of) {money} (posted|was made)(.| to checking ending 7719.)", r, {}), 3)
    life.one_offs(30, rt.spam)
    life.routine([(*dc.MARSH_HOME, range(7), 15, 0, 10, 0.6), (*dc.WAREHOUSE, [0, 1, 2, 3, 4], 22, 30, 12, 0.5),
                  (39.23411, -76.61702, [6], 10, 45, 15, 0.7)], start=START)
    life.apps(APPS_COMMON + [("Old Ferrow Mobile", "com.example.oldferrow", "4.0"), ("Vantor Time", "com.example.vantortime", "1.9"),
                             ("Versewell", "com.example.versewell", "3.1")])
    life.wifi(["MarshHome", "Hallowmere Guest", "Vantor-Gatehouse"])
    life.camera(110, "/storage/emulated/0/DCIM/Camera", "IMG_", [dc.MARSH_HOME, (39.23411, -76.61702)], "Phone PH6")
    return life.finish()


# Every new person, business, product and place name the realistic build adds to the demo's own (demo_case.INVENTED_NAMES,
# INVENTED_PLACES), checked against live cases and the map before use (realcase-name-check.json). Officers appear only as
# rank, initial and surname, and first-name-only contacts identify no one; neither is listed.
REALCASE_NAMES = [
    "Andre Marsh", "Annika Sorell", "Bernadette Oyelowo", "Cody Kell", "Corinne Waddell", "Dana Kowalczyk", "Femi Osho",
    "Glen Ashworth", "Hollis Varnum", "Ines Ruiz", "Ivo Pecanac", "Jalen Webb", "Jerome Tibbins", "Kayla Cole",
    "Kev Ostrowski", "Kip Lundergan", "Luis Ferreira", "Marcus Odell", "Mirela Dobos", "Nia Oyelaran", "Otis Brannigan",
    "Owen Castellane", "Priya Halloway", "Ray Batista", "Ray Lindqvist", "Sal Petrakis", "Stella Fairweather", "Tasha Bellamy",
    "Tiff Ngata", "Wanda Pell", "Wendell Aske", "Morrow-Lisle",
    "Ardent Fasteners", "Brennick Heating", "Brisco Fuel Stop", "Brisknet", "Briskwash Laundry", "Calder Family Pediatrics",
    "Calder Mill Properties", "Carvell Freight", "Chairbook", "Cloudnook", "Corder Pharmacy", "Dashplate", "Deportivo Larkfield",
    "Diaperdoor", "Fenmore Logistics", "Fennick Burger", "Fenwick Cold Storage", "Fenwick Family Clinic", "Ferrowtel",
    "Glossmere Studio", "Glowcart", "Gridiron Fantasy", "Hallowmere Chapel", "Halvering Fresh", "Haskett Forklift",
    "Haskett Plumbing Supply", "Haverlock Auto", "Hessely Gardens", "Hollins Estate Auctions", "Kickline Soccer", "Kinetrack",
    "Lantern Wok", "Marrowby Express", "Ollery Coffee", "Optiguard", "Pagewell", "Parcelbay", "Pawn Row Wholesale", "Paystride",
    "Pebblefield Daycare", "Pellbrook Market", "Pennock Row Rentals", "Pennywick Dollar", "Quarrow LTL", "Quenby Foods",
    "Quickpay Tolls", "Ridgeway Haulage", "Ridgeway Pallet", "Shipquill", "ShopTicket", "Skyvane Weather", "Sparrowgate Deli",
    "Streamloft", "TalkLite", "Tarnwick Gas", "Taqueria Tessaly", "Tessaly Plaza", "Tindle Kidswear", "Tullimore Pizza",
    "Tunesmith Music", "Vantor Security", "Vendline", "Versewell", "Wexmoor Park", "Wexmoor Pediatric Dental", "Wingrove Wings",
    "Prendle",
]


def realcase_case(voice: bytes | None = None) -> tuple[fb.CaseSpec, dict, People]:
    rt.reset_registry()
    people = People()
    dock = dock_group(people)
    ph1 = mateo_life(people)
    ph2, pair = kell_life(people, dock)
    ph3 = burner_life(people)
    ph4 = okafor_life(people, voice, dock)
    ph5, photos = brianna_life(people, pair)
    ph6 = marsh_life(people)
    case = fb.CaseSpec(dc.CASE_TITLE, list(dc.PEOPLE) + people.all, [ph1, ph2, ph3, ph4, ph5, ph6], ledger=False, seed=60)
    return case, {"photos_made": photos}, people


def build_phones(out: Path, voice: bytes | None) -> dict:
    case, made, people = realcase_case(voice)
    manifest = fb.build_case(case, out / "phones")
    manifest.update(made)
    manifest["noise_people"] = len(people.all)
    return manifest


def build_realcase(out: Path, *, voice: bool = True) -> dict:
    """The whole case: phones, statements, the State's production, interviews, the mailbox, business records, media."""
    try:
        from . import realcase_bank as rb
        from . import realcase_docs as rd
    except ImportError:  # pragma: no cover
        import realcase_bank as rb
        import realcase_docs as rd
    import json
    out = Path(out)
    note = dc._voice_note() if voice else None
    manifest = build_phones(out, note)
    manifest["voice_note_made"] = note is not None
    manifest["ledgers"] = rb.write_statements(out)
    manifest["documents"] = dc.documents(out)  # the planted documents first, then their full-length versions
    manifest["production"] = rd.production(out)
    manifest["interviews"] = rd.interviews(out)
    manifest["mailbox"] = rd.mailbox(out)
    manifest["business"] = rd.business(out)
    manifest["media"] = rd.media(out)
    manifest["banner"] = dc.BANNER
    (out / "demo-manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False, default=str))
    return manifest
