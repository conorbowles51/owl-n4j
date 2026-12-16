"""The ordinary bulk around the story: photos, chats, mail, papers, music, browser cache and system files."""
import datetime as dt
import hashlib
import io

from PIL import Image, ImageEnhance

from . import docs, media as md
from .clock import et
from .marker import MARK
from .stage import USER
from .story import CAMERA, DANNY, IPHONE, NUM

# photos, cache images, chat days, mails, papers, songs, short videos, voice notes, system files, size factor
SCALES = {"tiny": dict(photos=14, cache=10, chats=6, mails=8, papers=6, songs=2, videos=0, voices=0, system=160, browse=4, calls=8),
          "cpu": dict(photos=230, cache=70, chats=62, mails=80, papers=44, songs=13, videos=4, voices=6, system=3600, browse=16, calls=40),
          "gpu": dict(photos=6000, cache=2500, chats=900, mails=1500, papers=900, songs=120, videos=60, voices=150, system=60000, browse=300, calls=900)}

PEOPLE = {"Mum": "+13045550103", "Oxwold Dental": "+13045550145", "Brightwater Power": "73355", "Parcel Desk": "72727", "Gil Pendrasco": "+13045550186", "Tess Oldreave": "+13045550171"}

TALK = [
    ("Did you put the bins out?", "Yes, both."), ("Can you pick up milk on the way?", "Sure. Anything else?"), ("Running ten minutes late", "No rush, I'm parked outside."),
    ("What's the wifi password again?", "It's on the fridge."), ("Dentist rang, can you do Thursday at 10?", "Thursday is fine."), ("Is the heating still broken?", "Man is coming at 4."),
    ("Happy birthday!!", "Thank you 😊"), ("Did you see the game?", "Only the second half. Awful."), ("Cat was sick on the rug", "Again? I'll clean it when I'm back."),
    ("Lunch tomorrow?", "Can't, working. Friday?"), ("I found your blue hat", "I've been looking for that since March"), ("Do we need onions?", "We have about forty onions."),
    ("The train is stuck outside the tunnel", "Want me to start dinner?"), ("What size shoes is he?", "A nine I think. Ask Nell."), ("How was the interview?", "Good I think. They'll call next week."),
    ("Any plans for the long weekend?", "Walking if it's dry, sofa if it isn't."), ("Can I borrow the ladder?", "It's in the garage, help yourself."), ("The new bakery is open", "Get two of the seeded ones"),
    ("Your parcel is at mine", "Great, I'll come by after six."), ("I think I left the oven on", "You didn't. I checked."), ("Is it supposed to rain?", "All day according to the radio."),
    ("The car passed its test", "Finally some luck."), ("What was that film called?", "The one with the lighthouse? No idea."), ("Mum wants to know about Sunday", "Tell her yes, and I'll bring pudding.")]
TOPICS = [("Your parcel is on its way", "Parcel Desk <track@parceldesk.example>", "Parcel {n} will arrive on {d}. Leave a note if you will be out."),
          ("Your power bill is ready", "Brightwater Power <bills@brightwater.example>", "Your bill for this month is ${a}. It is due on {d}."),
          ("This week's recipes", "Larder Letter <hello@larderletter.example>", "Three dinners under half an hour: lentil soup, baked fish and a tomato pie. Serves four."),
          ("Appointment reminder", "Oxwold Dental <desk@oxwolddental.example>", "You have an appointment on {d}. Call us if you cannot come."),
          ("Your order {n}", "Alder Street Grocery <orders@aldergrocery.example>", "Thanks for your order of ${a}. Collect it from the desk after 10 am on {d}."),
          ("New jobs near Dunmarrow", "Jobline <alerts@jobline.example>", "Warehouse assistant, part time. Delivery driver, full time. Kitchen porter, evenings."),
          ("Re: Sunday lunch", "Nell Vostrick <nell.vostrick@postbox.example>", "One o'clock is fine. I'll bring the potatoes. Mum says no more crumble."),
          ("Your library books are due", "Dunmarrow Library <noreply@dunmarrowlibrary.example>", "Two books are due on {d}. You can renew them online."),
          ("Application received", "Thistlemere Garden Centre <jobs@thistlemere.example>", "Thank you for applying for the post of stock assistant. We will write to you by {d}."),
          ("Walking group: route for the weekend", "Gil Pendrasco <gil.pendrasco@postbox.example>", "Six miles, flat, with a cafe at the end. Meet at the station at nine. Bring a coat.")]
WORDS = ("garden shelf kettle window river market train winter letter engine paper basket corner village morning orchard bicycle ladder blanket kitchen harbour lantern timber pebble meadow candle "
         "bucket saddle ribbon hammer pocket mirror cotton barrel copper ginger walnut thistle puddle saucer").split()
USED = {"9889a8", "340680", "801bda", "a1cbb6", "437b67", "c07c33", "02998c", "47abb2", "7fa661", "0093f4", "82f180", "b0412a", "ac34f2", "580dc5", "a3af7d", "01c06c", "96eccd", "30033e"}


def day(r, start, end):
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    d = a + dt.timedelta(days=r.randrange((b - a).days + 1))
    return dt.date(2025, 5, 27) if d in (dt.date(2025, 6, 14), dt.date(2025, 6, 15)) else d      # the story has those days to itself


def at(r, date, lo=7, hi=22):
    return et(f"{date} {r.randrange(lo, hi):02d}:{r.randrange(60):02d}:{r.randrange(60):02d}")


def variant(im, r):
    """Another picture from the same photo, for the large set."""
    w, h = im.size
    f = r.uniform(.45, .8)
    x, y = r.uniform(0, 1 - f), r.uniform(0, 1 - f)
    im = im.crop((int(w * x), int(h * y), int(w * (x + f)), int(h * (y + f))))
    im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if r.random() < .5 else im
    return ImageEnhance.Color(ImageEnhance.Brightness(im).enhance(r.uniform(.7, 1.25))).enhance(r.uniform(.6, 1.4))


def build(st, key, m, s):
    n = SCALES[st.scale]
    photos(st, m, n, s)
    cache(st, m, n)
    music(st, m, n)
    videos(st, m, n)
    papers(st, m, n)
    mails(st, key, n, s)
    browsing(st, key, n, s)
    system(st, n)
    return phone_noise(st, m, n)


def photos(st, m, n, s):
    r = st.rng("photos")
    pool = [p["sha256"] for p in m.photos if p["sha256"][:6] not in USED]
    r.shuffle(pool)
    counter = {}
    for i in range(n["photos"]):
        im = Image.open(io.BytesIO(m.photo(pool[i % len(pool)]))).convert("RGB")
        if i >= len(pool):
            im = variant(im, r)
        im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        date = day(r, "2019-03-01", "2025-06-27")
        t = at(r, date, 8, 20)
        gps = None if r.random() < .3 else (round(38.64 + r.uniform(-1.5, .25), 4), round(-79.92 + r.uniform(-1.5, .2), 4))
        dev = IPHONE if date.year >= 2022 else ("Pomelo", "Pomelo P9") if r.random() < .7 else CAMERA
        data = m.jpeg(im, t, gps, dev, quality=80)
        counter[date.year] = counter.get(date.year, 0) + 1
        number = (date.year - 2018) * 1000 + counter[date.year]
        place, name = r.random(), f"IMG_{number:04d}.JPG"
        copied = max(t + dt.timedelta(days=r.randrange(1, 60)), et("2024-02-05 10:00") + dt.timedelta(minutes=i))
        if place < .62:
            st.add("laptop", f"{USER}/Pictures/{date.year}/{date:%m}/{name}", data, min(copied, et("2025-06-28 12:00")), t)
            if r.random() < .12:                                        # ordinary copies
                st.add("laptop", f"{USER}/Pictures/To print/{name[:-4]} copy.JPG", data, et("2025-06-28 13:00"), t)
        elif place < .85:
            st.add("usb", f"DCIM/{100 + number % 3}APPLE/{name}", data, et("2025-07-05 10:30") + dt.timedelta(seconds=2 * (i % 600)), t)
            if r.random() < .15:
                st.add("laptop", f"{USER}/Pictures/{date.year}/{date:%m}/{name}", data, min(copied, et("2025-06-28 12:00")), t)
        else:
            s["backup"].add("CameraRollDomain", f"Media/DCIM/{100 + number % 4}APPLE/{name}", data, t)


def cache(st, m, n):
    """Pictures the browser kept: small, plain, named by the cache."""
    r = st.rng("cache")
    for i in range(n["cache"]):
        w, h = r.choice([(16, 16), (32, 32), (120, 60), (300, 250), (320, 180), (640, 360)])
        a, b = [tuple(r.randrange(40, 230) for _ in range(3)) for _ in range(2)]
        im = Image.linear_gradient("L").resize((w, h))
        im = Image.composite(Image.new("RGB", (w, h), a), Image.new("RGB", (w, h), b), im.rotate(90 * r.randrange(4)).resize((w, h)))
        for _ in range(r.randrange(1, 5)):
            x, y = r.randrange(w), r.randrange(h)
            im.paste(tuple(r.randrange(256) for _ in range(3)), (x, y, min(w, x + w // 3 + 1), min(h, y + h // 4 + 1)))
        out = io.BytesIO()
        im.save(out, "PNG" if r.random() < .5 else "JPEG")
        t = at(r, day(r, "2025-03-01", "2025-06-28"))
        st.add("laptop", f"{USER}/AppData/Local/Google/Chrome/User Data/Default/Cache/Cache_Data/f_{i + 0x1a0:06x}", out.getvalue(), t)


def music(st, m, n):
    r = st.rng("music")
    for i in range(n["songs"]):
        artist, title = r.choice(["The Copper Lanterns", "Mossgate", "Pebble Street Band"]), " ".join(r.sample(WORDS, 2)).title()
        t = at(r, day(r, "2020-01-10", "2024-01-20"))
        data = m.encode(m.tune(r.randrange(10 ** 6), r.randrange(18, 40)), "mp3", tags={"title": title, "artist": artist, "album": "Songs for a Wet Sunday", "track": str(i + 1)})
        st.add("laptop", f"{USER}/Music/{artist}/{i + 1:02d} {title}.mp3", data, max(t, et("2024-02-06 09:00")), t)


def videos(st, m, n):
    r = st.rng("videos")
    pool = [p["sha256"] for p in m.photos if p["topic"] in ("lake", "beach", "river", "dog", "bird", "snow") and p["sha256"][:6] not in USED]
    for i in range(n["videos"]):
        t, secs, ref = at(r, day(r, "2022-04-01", "2025-06-25"), 9, 18), r.randrange(8, 16), r.choice(pool)
        sound = m.ambience(secs * 22050, "crowd", i) * .05
        data = m.video(["pan", ref, secs], md.pan_frames(m.photo(ref), secs, 12), (960, 540), 12, sound, t)
        st.add("usb" if i % 2 else "laptop", f"Videos/IMG_{7000 + i}.MP4" if i % 2 else f"{USER}/Videos/IMG_{7000 + i}.MP4", data, et("2025-07-05 11:00") if i % 2 else et("2025-06-20 12:00"), t)


def papers(st, m, n):
    r = st.rng("papers")
    folder = f"{USER}/Documents"
    for i in range(n["papers"]):
        date = day(r, "2021-01-05", "2025-06-27")
        t, kind = at(r, date), i % 11
        created = max(t, et("2024-02-06 09:30"))
        a = f"{r.uniform(20, 260):.2f}"
        if kind == 0:
            f = f"{folder}/Bills/Brightwater {date:%Y-%m} {i}.pdf", docs.pdf("Brightwater Power: your bill", [f"D. Vostrick, 9 Alder Street, Dunmarrow\nBill date {date:%d %B %Y}", [["Item", "Amount"], ["Power used", f"${a}"], ["Fixed charge", "$11.20"]]], t, "Brightwater Power")
        elif kind == 1:
            f = f"{folder}/Letters/Letter {i}.docx", docs.docx("Application for stock assistant", [f"{date:%d %B %Y}", "I am writing to apply for the post. I have four years of stockroom work behind me and a forklift licence.", "I can start at once. Two people will speak for me."], t)
        elif kind == 2:
            rows = [["Item", "Planned", "Spent"]] + [[w.title(), r.randrange(10, 300), r.randrange(10, 300)] for w in r.sample(WORDS, 9)]
            f = f"{folder}/Budget/Budget {date:%Y-%m} {i}.xlsx", docs.xlsx({"Budget": rows}, t)
        elif kind == 3:
            f = f"{folder}/Recipes/{r.choice(WORDS).title()} soup {i}.txt", (f"Soup for {r.randrange(2, 9)}\n\nChop {', '.join(r.sample(['onions', 'carrots', 'leeks', 'celery', 'potatoes', 'garlic'], 4))}. Fry gently. Add stock. Cook for {r.randrange(20, 50)} minutes.\n").encode()
        elif kind == 4:
            f = f"{USER}/Downloads/ticket_{date:%Y%m%d}_{i}.pdf", docs.pdf("Quorndale Picture House: your tickets", [f"{date:%A %d %B %Y}, 7:40 pm, screen {r.randrange(1, 5)}", f"Two seats, row {r.choice('ABCDEFG')}. Total ${a[:2]}.00"], t)
        elif kind == 5:
            f = f"{folder}/Notes/{date:%Y-%m-%d} {i}.txt", ("To do\r\n" + "\r\n".join(f"- {v} the {w}" for v, w in zip(r.sample(["mend", "paint", "clean", "move", "sell", "find"], 4), r.sample(WORDS, 4))) + "\r\n").encode()
        elif kind == 6:
            f = f"{folder}/Car/Service {date:%Y} {i}.pdf", docs.pdf("Service record", [f"{date:%d %B %Y}. Oil and filters changed. Front tyres at {r.randrange(3, 7)} mm.", f"Total ${a}"], t)
        elif kind == 7:
            page = m.page(f"<div style='padding:120px;background:#fff;height:100%;font:30px/1.7 roboto'><h1>Oxwold Dental</h1><p>{date:%d %B %Y}</p><p>Check-up and clean for D. Vostrick.</p><p>Paid ${a}. Next visit in six months.</p></div>", 1240, 1754)
            f = f"{folder}/Scans/Scan_{date:%Y%m%d}_{i:04d}.pdf", m.scan_pdf([page], t, i)
        elif kind == 8:
            rows = "date,weight_kg,miles\r\n" + "".join(f"{date + dt.timedelta(days=k)},{80 + r.uniform(-2, 2):.1f},{r.uniform(0, 6):.1f}\r\n" for k in range(20))
            f = f"{folder}/Running/log {date:%Y-%m} {i}.csv", rows.encode()
        elif kind == 9:
            f = f"{folder}/Course/Forklift notes {i}.docx", docs.docx(f"Forklift course, day {r.randrange(1, 6)}", ["Check the forks, the chains and the horn before each shift.", "Load low, look behind, drive slowly.", f"Page {r.randrange(10, 80)} for the exam."], t)
        else:
            f = f"{folder}/Garden/{r.choice(WORDS).title()} bed plan {i}.docx", docs.docx("Vegetable bed plan", [[["Row", "Plant"], *[[k + 1, p] for k, p in enumerate(r.sample(["beans", "peas", "kale", "beets", "chard", "leeks"], 4))]]], t)
        st.add("laptop", f[0], f[1], created, t)
    t = et("2025-01-20 21:10")
    st.add("laptop", f"{USER}/Documents/private.zip", docs.archive([("tax return 2024.txt", b"Synthetic tax figures. Income 31200. Refund 412.\n", t), ("passwords.txt", b"made-up list, nothing real\n", t)], password="lts-2025-horse"), t, cls="trap")


def mails(st, key, n, s):
    r = st.rng("mails")
    for i in range(n["mails"]):
        subject, sender, text = TOPICS[i % len(TOPICS)] if i < len(TOPICS) else r.choice(TOPICS)
        date = day(r, "2024-08-01", "2025-06-28")
        fill = dict(n=r.randrange(10 ** 5, 10 ** 6), a=f"{r.uniform(9, 180):.2f}", d=f"{date + dt.timedelta(days=5):%d %B}")
        box = "Promotions" if "letter" in sender.lower() or "Jobline" in sender else "Inbox"
        mail = {"from": sender, "to": DANNY, "subject": subject.format(**fill), "when": at(r, date), "text": text.format(**fill)}
        if r.random() < .12:
            mail = {**mail, "from": DANNY, "to": sender, "subject": "Re: " + mail["subject"], "text": "Thanks, that is fine.\n\nDanny"}
            box = "Sent"
        s["mail"].append((box, mail, None))
    root = f"{USER}/AppData/Roaming/Thunderbird/Profiles/k3x9d2ab.default-release/Mail/Local Folders"
    for box in sorted({b for b, _, _ in s["mail"]}):
        group = [(m, item) for b, m, item in s["mail"] if b == box]
        st.add("laptop", f"{root}/{box}", docs.mbox([m for m, _ in group]), et("2024-02-06 10:00"), et("2025-06-29 18:10"), cls="planted")
        for mail, item in group:
            if item:
                key.at(item, "laptop", f"{root}/{box}", kind="mail", quote=own_line(mail, [m for m, _ in group]))


def own_line(mail, mails):
    """The first line of a mail that no other mail in the box holds. Two receipts can share a subject."""
    others = [m["text"] for m in mails if m is not mail]
    return next(l for l in mail["text"].split("\n") if len(l) > 20 and not any(l in t for t in others))


def browsing(st, key, n, s):
    r = st.rng("browsing")
    sites = [("https://weather.example/dunmarrow", "Weather for Dunmarrow"), ("https://jobline.example/search?town=dunmarrow", "Jobs near Dunmarrow"), ("https://larderletter.example/soups", "Twenty soups"),
             ("https://search.example/q?garden+shelf+ideas", "garden shelf ideas - Search"), ("https://news.example/local", "Local news"), ("https://aldergrocery.example/basket", "Your basket"),
             ("https://swapyard.example/bicycles", "Used bicycles"), ("https://postbox.example/inbox", "Inbox"), ("https://matchday-stream.example/fixtures", "Fixtures"), ("https://dunmarrowlibrary.example/account", "My loans")]
    days = sorted({day(r, "2025-03-05", "2025-06-27") for _ in range(n["browse"])})
    for d in days:
        for url, title in r.sample(sites, r.randrange(3, 7)):
            s["visits"].append((at(r, d, 8, 23), url, title, r.randrange(5, 400)))
    path = f"{USER}/AppData/Local/Google/Chrome/User Data/Default/History"
    down = [(et("2025-06-18 20:02"), f"C:\\{USER}\\Downloads\\Keyholder rota June v3.docx".replace("/", "\\"), 37000, "https://postbox.example/att/8812", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]
    st.add("laptop", path, docs.history(s["visits"], down), et("2024-02-06 10:10"), et("2025-06-28 22:40"), cls="planted")


def phone_noise(st, m, n):
    """Ordinary texts, chats and calls: (sms, whatsapp, calls)."""
    r = st.rng("phone")
    sms, wa, calls, seen = [], [], [], set()
    people = ["Nell Vostrick", "Mum", "Theo Marlbank", "Gil Pendrasco", "Tess Oldreave", "Pia Lundmarsh"]
    while len(seen) < n["chats"]:
        kind, d = r.choice(["sms", "wa", "group", "notice"]), day(r, "2024-11-01", "2025-06-28")
        who = {"sms": r.choice(people), "wa": r.choice(["Nell Vostrick", "Ray Corrowby", "Joss Wennerby", "Pia Lundmarsh"]), "group": r.choice(["Thursday football", "Vostricks"]),
               "notice": r.choice(["Brightwater Power", "Parcel Desk", "Oxwold Dental"])}[kind]
        if (kind, who, d) in seen:
            continue
        seen.add((kind, who, d))
        t = at(r, d, 8, 20)
        if kind == "notice":
            sms.append((who, [(t, False, {"Brightwater Power": f"Your bill is ready: ${r.uniform(30, 120):.2f}.", "Parcel Desk": f"Parcel {r.randrange(10**5, 10**6)} arrives today between 1 and 3 pm.",
                                          "Oxwold Dental": "Reminder: your appointment is tomorrow at 10 am."}[who], None)]))
            continue
        other = {"Thursday football": ["Sam Thackerby", "Danny Okerblom", "Theo Marlbank"], "Vostricks": ["Nell Vostrick", "Mum"]}.get(who, [who])
        lines = []
        for q, a in r.sample(TALK, r.randrange(1, 5)):
            first = r.choice(other)
            swap = r.random() < .4
            lines += [(t, "Danny" if swap else first, q), (t + dt.timedelta(seconds=r.randrange(40, 900)), first if swap else "Danny", a)]
            t += dt.timedelta(seconds=r.randrange(1000, 4000))
        if kind == "sms":
            sms.append((who, [(x, w == "Danny", text, None) for x, w, text in lines]))
        else:
            wa += [(who, x, w, text, None, None, None) for x, w, text in lines]
    for i in range(n["voices"]):
        who, voice = r.choice([("Nell Vostrick", "nell"), ("Pia Lundmarsh", "nell"), ("Ray Corrowby", "ray")])
        q, _ = TALK[i % len(TALK)]
        text = f"Hi, it's me. {q} I am {r.choice(['at the shop', 'on the train', 'in the garden'])}, so just send me a message. {TALK[(i * 5 + 3) % len(TALK)][0]}"
        a = m.talk([(voice, text)])
        wa.append((who, at(r, day(r, "2025-01-05", "2025-06-27")), who, None, {"ext": "opus", "data": m.encode(a, "opus"), "seconds": round(len(a) / 22050)}, None, None))
    numbers = {**NUM, **PEOPLE}
    for _ in range(n["calls"]):
        who = r.choice(people)
        answered = r.random() < .8
        calls.append((at(r, day(r, "2025-04-01", "2025-06-28")), numbers[who], who, r.random() < .5, answered, r.randrange(15, 900) if answered else 0))
    return sms, wa, calls


# ---- system files --------------------------------------------------------------------------------------------

def pe(r, size, name):
    """A small file with a valid Windows program header and filler."""
    import struct
    dll = not name.endswith(".exe")
    head = b"MZ" + bytes(58) + struct.pack("<I", 128) + b"\x0e\x1f\xba\x0e\x00\xb4\x09\xcd\x21\xb8\x01\x4c\xcd\x21This program cannot be run in DOS mode.\r\r\n$" + bytes(7)
    head = head.ljust(128, b"\0")
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, 1, 1700000000 + r.randrange(10 ** 7), 0, 0, 240, 0x2022 if dll else 0x22)
    opt = struct.pack("<HBBIIIII", 0x20B, 14, 0, 512, 0, 0, 4096, 4096) + struct.pack("<QIIHHHHHHIIIIHHQQQQII", 0x140000000, 4096, 512, 10, 0, 10, 0, 10, 0, 0, 8192, 512, 0, 2, 0x160, 1 << 20, 4096, 1 << 20, 4096, 0, 16) + bytes(128)
    sect = b".text\0\0\0" + struct.pack("<IIIIIIHHI", 512, 4096, 512, 512, 0, 0, 0, 0, 0x60000020)
    return (head + coff + opt + sect).ljust(512, b"\0") + r.randbytes(size)


def system(st, n):
    r = st.rng("system")
    base = et("2024-02-05 08:00")
    stems = ["api", "crypt", "d3d", "dx", "font", "kernel", "media", "net", "ole", "print", "query", "ras", "shell", "task", "ui", "user", "vm", "win", "wlan", "xaml"]
    ends = ["base", "core", "ctl", "ext", "helper", "host", "mgr", "proxy", "res", "srv", "svc", "util"]
    spots = [("Windows/System32", .42), ("Windows/SysWOW64", .2), ("Windows/System32/drivers", .08), ("Windows/WinSxS/amd64_{h}", .1), ("Windows/Fonts", .02), ("Windows/Resources/Themes", .02),
             ("Program Files/Common Files/Shared", .04), ("Program Files/Lumen Office/program", .05), ("Program Files/Google/Chrome/Application/124.0.6367.91", .03), ("Program Files (x86)/Larkplayer", .04)]
    i = 0
    while i < n["system"]:
        spot = r.choices([s for s, _ in spots], [w for _, w in spots])[0]
        h = f"{r.getrandbits(64):016x}"
        name = f"{r.choice(stems)}{r.choice(ends)}{r.choice(['', '', '32', '64', str(r.randrange(2, 99))])}"
        kind = r.random()
        size = r.choice([900, 2600, 6000, 14000, 30000])
        if spot.endswith("Fonts"):
            name, data = name + ".ttf", b"\0\1\0\0\0\x0c\0\x80\0\3\0@" + r.randbytes(size)
        elif spot.endswith("drivers"):
            name += ".sys"
            data = pe(r, size, name)
        elif kind < .62:
            name += r.choices([".dll", ".exe", ".dll.mui"], [8, 2, 2])[0]
            data = pe(r, size, name)
        elif kind < .74:
            im = Image.new("RGBA", (r.choice([16, 24, 32, 48]),) * 2, tuple(r.randrange(256) for _ in range(3)) + (255,))
            out = io.BytesIO()
            im.paste((255, 255, 255, 255), (4, 4, 4 + r.randrange(2, 10), 4 + r.randrange(2, 10)))
            im.save(out, "PNG")
            name, data = f"{name}_{h[:4]}.png", out.getvalue()
        elif kind < .84:
            name, data = name + ".xml", f"<?xml version='1.0'?>\n<component name='{name}' version='10.0.{r.randrange(9999)}'><file hash='{h}'/></component>".encode()
        elif kind < .9:
            name, data = name + ".ini", f"[{name}]\r\nId={h}\r\nLevel={r.randrange(9)}\r\n".encode()
        else:
            name, data = name + r.choice([".dat", ".nls", ".cat", ".bin"]), b"\0\1\2\3" + r.randbytes(size)
        t = base + dt.timedelta(seconds=i // 8)
        known = r.random() < .985                                         # a few installed programs are in no hash list
        try:
            st.add("laptop", f"{spot.format(h=h)}/{name}", data, t, t - dt.timedelta(days=r.randrange(30, 900)), cls="system", known=known)
        except ValueError:
            continue                                                      # name already used in that folder
        i += 1
    st.add("laptop", "Windows/Web/Wallpaper/Windows/img0.jpg", jpeg_plain((20, 70, 140), (1920, 1080)), base, cls="system", known=True)
    st.add("laptop", f"{USER}/Desktop/desktop.ini", b"[.ShellClassInfo]\r\nLocalizedResourceName=@%SystemRoot%\\system32\\shell32.dll,-21769\r\n", base, cls="system", known=True)


def jpeg_plain(colour, size):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", quality=70)
    return out.getvalue()
