"""Puts the story on the two drives: every planted item, decoy and trap, and where the key can find each one."""
import datetime as dt
import io

from PIL import Image

from . import docs, media as md, phone
from .clock import et
from .items import DECOYS, PLANTED
from .stage import USER

IPHONE, CAMERA = ("Pomelo", "Pomelo P14"), ("Tamberline", "Z70 Compact")
EASTLITH, STATION = (38.9487, -79.5215), (38.9390, -79.5480)
SHOP, HOME = (38.6412, -79.9230), (38.6478, -79.9105)
NUM = {"Theo Marlbank": "+13045550117", "Nell Vostrick": "+13045550129", "Ray Corrowby": "+13045550163", "Colin Bexwith": "+13045550188",
       "Marek Tulvane": "+13045550175", "Joss Wennerby": "+13045550151", "Danny Okerblom": "+13045550134", "Lucía Ferrandell": "+13045550196",
       "Pia Lundmarsh": "+13045550108", "Sam Thackerby": "+13045550122"}
DANNY = "Danny Vostrick <danny.vostrick@postbox.example>"
PLATE = "KLT 4821"                 # the van Marek drives
GLASS = 8.4                        # second of the party video at which a glass breaks
LOUNGE = "9889a8"                  # the party lounge
TV = (690, 345, 440)               # where its television stands: left, top, width
TINY = {"P01", "P04", "P08", "P13", "P14", "P16", "P18", "P19", "P25", "P26", "P28", "P29", "P30", "P33", "P34", "P35", "P37", "P39", "P43",
        "D01", "D04", "D10", "D13", "D24", "D35", "D36", "D20"}


class Key:
    """Where each item is. An item can be found in more than one place (copies)."""

    def __init__(self, scale):
        self.places, self.scale, self.edited = {}, scale, None

    def want(self, item):
        return self.scale != "tiny" or item in TINY

    def at(self, item, drive, path, kind="file", deleted=False, member=None, day=None, quote=None, sha256=None):
        self.places.setdefault(item, []).append({k: v for k, v in dict(
            drive=drive, path=path, kind=kind, deleted=deleted, member=member, day=day, quote=quote, sha256=sha256).items()
            if v is not None})


def put(st, key, item, drive, path, data, created, modified=None, deleted=None):
    f = st.add(drive, path, data, created, modified, deleted, cls="planted" if item[0] == "P" else "decoy", item=item)
    key.at(item, drive, path, deleted=deleted is not None, sha256=f.sha256)
    return f


def build(st, key, m):
    """Returns what later parts add to: the phone backup, chats, texts, calls, mails and visits."""
    s = {"backup": phone.Backup(et("2025-06-29 18:40")), "sms": [], "wa": [], "calls": [], "mail": [], "visits": [], "downloads": []}
    photos(st, key, m, s)
    sound_and_video(st, key, m)
    chats(st, key, m, s)
    mails(key, s)
    papers(st, key, m)
    browsing(key, s)
    return s


def photos(st, key, m, s):
    pics, dcim = f"{USER}/Pictures/iPhone import", "DCIM/100APPLE"
    copied, usb = et("2025-06-29 18:20"), et("2025-07-05 11:10")

    def lounge(when, banner="HAPPY 40TH RAY", tv=None, seed=1, view="none"):
        """view: a zoom towards one part of the room, so no two pictures are taken from the same spot."""
        body = (f"<div style='position:absolute;inset:0;transform:{view.split('@')[0]};transform-origin:{view.split('@')[-1]}'>" +
                f"<img src='{m.uri(LOUNGE)}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:brightness(.9)'>"
                + (m.banner(banner, 24) if banner else "") + (m.tv(*tv, *TV) if tv else "") + m.wall_clock(when, 1300, 225, 180) + "</div>")
        return m.camera(m.page(body, 1600, 1200), seed, tilt=(seed % 5 - 2) * .6)

    def sign(text, sub, left, top, width, colour="#12355b"):
        return (f"<div style='position:absolute;left:{left}px;top:{top}px;width:{width}px;background:{colour};color:#fff;border:6px solid #e9e4d4;"
                f"text-align:center;padding:16px;font:700 {width//13}px roboto'>{text}<div style='font-size:{width//24}px;font-weight:400'>{sub}</div></div>")

    card = ("<div style='position:absolute;left:1010px;top:690px;width:430px;height:300px;background:#fffdf5;transform:rotate(-5deg);box-shadow:0 8px 24px #0008;"
            "font:92px/1.05 caveat;color:#7b1e3a;text-align:center;padding:46px 10px'>Ray 40!<br><span style='font-size:52px'>14 June 2025</span></div>")
    board = ("<div style='position:absolute;left:90px;top:730px;width:560px;height:330px;background:#1d2a26;border:16px solid #6b4a2b;color:#f2f2ea;"
             "font:76px/1.15 caveat;text-align:center;padding:40px 8px'>RAY is 40!<br>fire lit at midnight</div>")
    tag = lambda a, b, c: (f"<div style='position:absolute;left:980px;top:860px;width:480px;height:250px;background:{c};border-radius:30px;transform:rotate(7deg);"
                           f"box-shadow:0 8px 20px #0007;font:700 60px/1.25 roboto;color:#222;text-align:center;padding:48px 10px'>{a}<br>{b}</div>")
    # item, number, time, place, picture, where else it lies
    shots = [
        ("P01", 4812, "2025-06-14 21:12", EASTLITH, lambda: lounge(et("2025-06-14 21:12"), seed=1, view="scale(1.02)@50% 50%"), "both"),
        ("P02", 4821, "2025-06-14 22:48", EASTLITH, lambda: m.camera(m.over("340680", card), 2, .8), "usb"),
        ("P03", 4823, "2025-06-14 23:22", EASTLITH, lambda: lounge(et("2025-06-14 23:22"), tv=("KES 2-1 HBR", "61:10"), seed=3, view="scale(1.35)@78% 22%"), "both"),
        ("P34", 4702, "2025-05-24 17:35", SHOP, lambda: m.camera(m.over("437b67",
            "<div style='position:absolute;left:300px;top:250px;width:300px;height:165px;background:#d9d4c4;transform:rotate(9deg);font:700 66px/190px roboto;color:#333;text-align:center'>GATE 2</div>"
            + sign("QUILLHAVEN", "TOOL &amp; SUPPLY<br>REAR GATE, DELIVERIES", 30, 30, 1000)), 34, -.7), "laptop"),
        ("P42", 4655, "2025-05-10 09:26", HOME, lambda: m.camera(m.over("c07c33", tag("Q", "BACK DOOR", "#f4d35e"), filt="sepia(.35) brightness(.95)"), 42, 1.2), "laptop"),
        ("D01", 4871, "2025-06-22 18:03", STATION, lambda: m.on_table(m.paper(
            ["Mill Road, Eastlith", "", "06/22/2025   06:01 PM", "PUMP 2", ("UNLEADED 8.115 G", "$26.94"), ("COFFEE LG", "$2.49"), "", ("TOTAL", "$29.43"), "",
             "VISTACARD ****4417", "APPROVED 118830", "", "THANK YOU"], "LARKENBY FUEL STOP"), 11), "laptop"),
        ("D03", 4739, "2025-05-31 23:24", HOME, lambda: m.camera(m.over("7fa661", m.tv("DUN 0-0 OXB", "71:05", 520, 260, 430) + m.wall_clock(et("2025-05-31 23:22"), 1120, 120, 150),
                                                                   filt="brightness(.55)"), 3), "laptop"),
        ("D04", 4902, "2025-07-07 13:15", (38.9521, -79.5160), lambda: plain(m, "0093f4"), "laptop"),
        ("D05", 4903, "2025-07-07 13:40", (38.9540, -79.5122), lambda: plain(m, "82f180"), "laptop"),
        ("D06", 4907, "2025-07-07 14:22", (38.9533, -79.5140), lambda: plain(m, "b0412a"), "laptop"),
        ("D17", 2210, "2023-06-17 16:04", HOME, lambda: plain(m, "ac34f2"), "laptop"),
        ("D18", 3377, "2024-06-15 15:31", HOME, lambda: plain(m, "580dc5"), "laptop"),
        ("D19", 3980, "2024-11-05 20:12", HOME, lambda: plain(m, "a3af7d"), "laptop"),
        ("D27", 4480, "2025-03-18 11:05", (38.7011, -79.8820), lambda: m.camera(m.over("01c06c", sign("MERROWDANE", "FURNITURE DEPOT AND SUPPLY", 500, 300, 620, "#7a2e1d")), 27), "laptop"),
        ("D28", 4688, "2025-05-18 10:44", HOME, lambda: m.camera(m.over("96eccd", sign("HILLSIDE", "GARDEN PLOTS<br>CLOSE THE GATE", 560, 420, 460, "#2d5a35")), 28), "laptop"),
        ("D38", 4561, "2025-04-12 12:10", HOME, lambda: m.camera(m.over("30033e", tag("BIKE", "SHED", "#b7d7e8"), filt="sepia(.35)"), 38, -1), "laptop"),
    ]
    lounge_jpeg = None
    for item, n, when, gps, make, where in shots:
        if not key.want(item):
            continue
        t = et(when)
        data = m.jpeg(make(), t, gps, IPHONE)
        lounge_jpeg = data if item == "P03" else lounge_jpeg
        name = f"IMG_{n}.JPG"
        if where in ("laptop", "both"):
            put(st, key, item, "laptop", f"{pics}/{t:%Y-%m}/{name}", data, copied, t)
        if where in ("usb", "both"):
            put(st, key, item, "usb", f"{dcim}/{name}", data, usb, t)
    if key.want("P03"):                                       # an edited copy: brighter, cropped, its time taken moved two hours on
        im = Image.open(io.BytesIO(lounge_jpeg)).convert("RGB").crop((60, 40, 1540, 1150)).point(lambda v: min(255, int(v * 1.12)))
        saved = et("2025-06-28 16:05")
        path = f"{USER}/Pictures/Edited/IMG_4823 edited.JPG"
        st.add("laptop", path, m.jpeg(im, et("2025-06-15 01:22"), EASTLITH, IPHONE, quality=85, edited=("Snapframe Editor 4.2", saved)), saved, cls="trap")
        key.edited = {"drive": "laptop", "path": path, "copy_of": "P03",
                      "why": "Edited copy of P03: the Software tag names an editor, and its time taken (01:22) disagrees with P03 (23:22) and with the wall clock in the picture."}
    if key.want("P05"):
        t = et("2025-06-15 10:12")
        im = m.camera(m.over("801bda", board), 5, 1)
        put(st, key, "P05", "laptop", f"{USER}/Downloads/IMG-20250615-WA0003.jpg", m.jpeg(im.resize((1280, 960)), quality=80), t)
    if key.want("P06"):
        wrong = et("2025-06-14 22:47")
        put(st, key, "P06", "usb", "DCIM/101TZ70/P1010877.JPG",
            m.jpeg(lounge(et("2025-06-14 23:47"), seed=6, view="scale(1.9)@96% 10%"), wrong, None, CAMERA, offset=False), usb, wrong)
    if key.want("P43"):
        t = et("2025-05-31 20:41")
        im = m.camera(m.page(f"<img src='{m.uri('437b67')}' style='position:absolute;width:100%;height:100%;object-fit:cover;transform:scale(2.6);transform-origin:26% 88%;filter:brightness(.42) sepia(.2)'>"
                             + sign("QUILLHAVEN", "BACK DOOR, DELIVERIES: USE BELL", 90, 60, 700), 1600, 1200), 43)
        put(st, key, "P43", "usb", f"{dcim}/IMG_4741.JPG", m.jpeg(im, t, SHOP, IPHONE), usb, t, deleted=et("2025-07-05 11:42"))
    # pictures still on the phone
    if key.want("P08"):
        t = et("2025-06-15 00:23")
        slip = m.paper(["Mill Road, Eastlith", "", "06/15/2025   12:21 AM", "PUMP 4", ("UNLEADED 9.402 G", "$31.22"), ("WATER 2 PK", "$3.10"), "", ("TOTAL", "$34.32"), "",
                        "VISTACARD ****4417", "APPROVED 204417", "", "THANK YOU"], "LARKENBY FUEL STOP")
        on_phone(s, key, "P08", "Media/DCIM/104APPLE/IMG_4833.JPG", m.jpeg(m.on_table(slip, 8), t, STATION, IPHONE), t)
    if key.want("P20"):
        t = et("2025-06-14 23:41")
        on_phone(s, key, "P20", "Media/DCIM/104APPLE/IMG_4826.PNG", m.home_screen(t, "Eastlith", 61), t)
    if key.want("P41"):
        t = et("2025-06-19 18:22")
        page = m.page("<div style='padding:34px;background:#fff;height:100%'><div style='font-size:24px;color:#777'>18:22</div><h1 style='font-size:44px'>Swapyard</h1>"
                        "<div style='height:420px;background:#e8e3d8;border-radius:20px;font:700 60px/420px roboto;text-align:center;color:#9a8f7a'>photo 1 of 3</div>"
                      "<h2 style='font-size:40px;margin:26px 0 6px'>Cordless drill, 18 V, hardly used</h2><div style='font-size:52px;font-weight:700'>$85</div>"
                      "<p style='font-size:29px;line-height:1.5'>No box or papers. Two batteries. Cash, collect in Dunmarrow.</p><p style='font-size:27px;color:#555'>Listed by <b>Danny V.</b> on 19 June 2025</p></div>", 750, 1334)
        on_phone(s, key, "P41", "Media/DCIM/104APPLE/IMG_4862.PNG", page, t)
    if key.want("D37"):
        t = et("2025-06-07 22:10")
        page = m.page("<div style='background:#0e1b33;height:100%;color:#fff;padding:40px;text-align:center'><div style='font-size:26px;text-align:left'>22:10</div><h1>Scoreline</h1>"
                      "<p style='font-size:30px'>Saturday 7 June 2025, league</p><div style='font-size:60px;margin:60px 0'>Kestrels 0 - 1 Harbour</div><p style='font-size:30px'>Full time</p></div>", 750, 1334)
        on_phone(s, key, "D37", "Media/DCIM/104APPLE/IMG_4779.PNG", page, t)
    if key.want("P29"):
        iou = m.camera(m.note(["I, C. Bexwith, owe Joss W.", "$6,400.", "", "To be paid in full", "by Friday 20 June 2025.", "", "C. Bexwith", "3 June 2025"], title="IOU"), 29, 1.5, blur=.9)
        put(st, key, "P29", "laptop", "ProgramData/Intelsys/Codecs/wmvcdc32.dll", m.jpeg(iou, et("2025-06-13 19:02"), None, IPHONE), et("2025-06-29 19:05"))


def plain(m, ref):
    im = Image.open(io.BytesIO(m.photo(ref))).convert("RGB")
    im.thumbnail((1600, 1600))
    return im


def on_phone(s, key, item, rel, data, when):
    from .marker import apply
    from hashlib import sha256
    data = apply(rel, data)
    path = s["backup"].add("CameraRollDomain", rel, data, when, "planted" if item[0] == "P" else "decoy", item)
    key.at(item, "laptop", path, sha256=sha256(data).hexdigest())


def sound_and_video(st, key, m):
    usb = et("2025-07-05 11:20")
    if key.want("P07"):
        t = et("2025-06-14 23:37:20")
        lounge = f"<img src='{m.uri(LOUNGE)}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:brightness(.9)'>" + m.banner("HAPPY 40TH RAY", 24) + m.wall_clock(t, 1300, 225, 180)
        wide = m.page(lounge + m.tv("", "", *TV, live=False, picture=False), 1600, 1200)
        close = m.page(f"<div style='position:absolute;inset:0;transform:scale(1.55);transform-origin:98% 8%'>{lounge}</div>"
                       f"<img src='{m.uri('340680')}' style='position:absolute;left:60px;bottom:-40px;width:700px;border-radius:50%'>", 1600, 1200)
        danny, ray = m.person("#2e7d32", "#3b2417", "#e8b894"), m.person("#b3261e", "#8a8a86", "#d9a27c", cup=True)
        talk = m.talk([("ray", "Seventy six minutes gone, and it is still two one to the Kestrels."), ("joan", "Danny, sit down, you are blocking the match!"),
                       ("danny", "All right, all right. Happy birthday, Ray! Who wants more cake?"), ("ray", "Danny has eaten half of it already. Wait, what a save!")],
                      gap=1.6, background="party", level=.05, seed=7)
        smash = m.glass(7)
        talk[int(GLASS * 22050):int(GLASS * 22050) + len(smash)] += smash
        secs = len(talk) / 22050 + .5
        scenes = [{"until": secs * .52, "room": wide, "box": (TV[0] + 8, TV[1] + 8, TV[2], int(TV[2] * 9 / 16)), "people": [(danny, 250, 470, 760), (ray, 1150, 450, 780)]},
                  {"until": 1e9, "room": close, "box": None, "people": [(danny, 640, 420, 820), (ray, 1080, 390, 850)]}]
        frames = md.match_video_frames(m.cache, scenes, "KES 2-1 HBR", (76, 5), secs, 12, 7)
        data = m.video("P07 two people, two scenes", frames, (960, 720), 12, talk, t, {"com.apple.quicktime.make": IPHONE[0], "com.apple.quicktime.model": IPHONE[1]})
        put(st, key, "P07", "usb", "Videos/IMG_4824.MP4", data, usb)
    if key.want("D02"):
        t = et("2025-05-03 22:51")
        room = m.page(f"<img src='{m.uri('7fa661')}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:brightness(.5)'>" + m.banner("SAM IS 30", 24)
                      + m.tv("", "", 520, 300, 430, live=False, picture=False) + m.wall_clock(t, 1180, 130, 150), 1600, 1200)
        talk = m.talk([("theo", "Speech! Speech! Come on Sam, thirty years old."), ("lucia", "Feliz cumpleaños, Sam!"), ("theo", "Somebody turn the match down.")], gap=1.5, background="party", seed=22)
        frames = md.match_video_frames(m.cache, [{"until": 1e9, "room": room, "box": (528, 308, 430, 241)}], "OXB 1-1 DUN", (80, 12), len(talk) / 22050 + .5, 12, 22)
        put(st, key, "D02", "usb", "Videos/IMG_4611.MP4", m.video("D02", frames, (960, 720), 12, talk, t), usb)
    # item, start, speeds, places, signs, talk
    north, mid, south = (38.9440, -79.5360), (38.8012, -79.7011), (38.6601, -79.8990)
    clips = [
        ("P10", "2025-06-15 00:14:02", [(0, 24), (8, 31), (16, 28), (24, 12)], (north, STATION), [(5, "LARKENBY FUEL|1/2 MILE"), (14, "LEAVING|EASTLITH")],
         [("theo", "Right, Danny, quick stop for gas and then home."), ("danny", "I will get this one, you are driving."), ("theo", "Good party. Ray looked happy."), ("danny", "He did.")]),
        ("P11", "2025-06-15 00:38:05", [(0, 52), (12, 56), (24, 54)], (mid, (38.7962, -79.7060)), [(6, "DUNMARROW 24|EASTLITH 13")],
         [("danny", "What time is it?"), ("theo", "Twenty to one. Half an hour to go."), ("danny", "I left my jacket at Ray's.")]),
        ("P12", "2025-06-15 01:04:10", [(0, 38), (10, 25), (20, 10), (25, 0), (28, 0)], (south, HOME), [(4, "WELCOME TO|DUNMARROW")],
         [("theo", "There you go, Dunmarrow. Your road is next on the left."), ("danny", "Thanks for the lift, Theo."), ("theo", "Any time. Goodnight, Danny.")]),
        ("D07", "2025-06-20 23:50:30", [(0, 45), (20, 48)], (mid, (38.8051, -79.6970)), [(7, "EASTLITH 13|DUNMARROW 24")], [("theo", "Come on, find a radio station.")]),
        ("D08", "2025-06-07 00:30:12", [(0, 50), (20, 47)], (mid, (38.7971, -79.7050)), [(8, "DUNMARROW 23")], []),
        ("D09", "2025-06-14 08:05:44", [(0, 30), (20, 33)], (south, (38.6650, -79.8930)), [(5, "FARM SHOP|1 MILE")], [("theo", "Milk, bread, charcoal, and a card for Ray.")]),
    ]
    for n, (item, start, speeds, gps, signs, talk) in enumerate(clips):
        if not key.want(item):
            continue
        t, secs = et(start), speeds[-1][0]
        sound = m.talk(talk, gap=1.8, lead=1.5, background="car", level=.035, seed=n) if talk else m.ambience(secs * 22050, "car", n) * .05
        if len(sound) < secs * 22050:
            import numpy as np
            sound = np.concatenate([sound, m.ambience(secs * 22050 - len(sound), "car", n) * .035])
        van = (m.page(m.van(PLATE), 700, 620, clear=True), 12) if item == "P12" else None
        frames = md.dashcam_frames(m.cache, t, secs, 10, speeds, gps, signs, n + 3, van=van)
        data = m.video([item, start, speeds, gps, signs, *([PLATE, "v2"] if van else [])], frames, (960, 540), 10, sound[:secs * 22050], t, {"make": "ROADEYE", "model": "D2"})
        local = t - dt.timedelta(hours=4)
        put(st, key, item, "usb", f"DASHCAM/{local:%Y_%m_%d}/REC_{local:%Y%m%d_%H%M%S}.MP4", data, et("2025-07-05 11:30"), t + dt.timedelta(seconds=secs))
    rec = f"{USER}/Documents/Call recordings"
    calls = [
        ("P21", "2025-06-14 23:14:09", "Nell", "party", [("danny", "Hello? Hang on, let me go into the hall."), ("nell", "Danny, where are you? It is past eleven."),
            ("danny", "Still at Ray's, over in Eastlith. The match is on."), ("nell", "How are you getting home?"), ("danny", "Theo is driving me back, we will go around midnight."), ("nell", "All right. Text me when you are in.")]),
        ("P40", "2025-06-08 19:40:51", "Theo", "phone", [("theo", "Did Quillhaven ever pay you?"), ("danny", "No. They still owe me two weeks' pay."), ("theo", "Four months later? Write to them again."),
            ("danny", "I am done writing. I will get it back one way or another."), ("theo", "Do not do anything stupid.")]),
        ("D23", "2025-05-20 12:15:30", "Insurance", "phone", [("joan", "Good afternoon, you are through to renewals."), ("danny", "Hi, I want a quote to go on Theo Marlbank's car as a second driver."),
            ("joan", "That would be forty one dollars a month."), ("danny", "I will think about it, thanks.")]),
    ]
    for item, start, who, bg, talk in calls:
        if key.want(item):
            t = et(start)
            data = m.encode(m.talk(talk, background=bg, level=.03, seed=ord(item[2])), "m4a", t)
            local = t - dt.timedelta(hours=4)
            put(st, key, item, "laptop", f"{rec}/{who} {local:%Y-%m-%d %H-%M-%S}.m4a", data, et("2025-06-29 18:55"), t)


def voice(m, who, text, bg=None, seed=0, level=.04):
    a = m.talk([(who, text)], background=bg, seed=seed, level=level)
    return {"ext": "opus", "data": m.encode(a, "opus"), "seconds": round(len(a) / 22050)}


def chats(st, key, m, s):
    def thread(name, lines, item=None, quote=None, kind="sms", deleted=False):
        return name, lines, item, quote, kind, deleted

    def day(date, *lines):
        return [(et(f"{date} {t}"), who, text) for t, who, text in lines]

    sms = [
        ("P33", "Theo Marlbank", "One of these nights I will go back in there and take what they owe me.", day("2025-03-02",
            ("19:02", "Theo", "How is the job hunt?"), ("19:05", "Danny", "Slow. Quillhaven still won't give me a reference. Four years in that stockroom and they let me go over nothing."),
            ("19:06", "Danny", "One of these nights I will go back in there and take what they owe me."), ("19:11", "Theo", "Let it go, man."))),
        ("P35", "Theo Marlbank", "Do you know if the camera on their back gate still works?", day("2025-06-11", ("21:14", "Danny", "Do you know if the camera on their back gate still works?"))),
        ("P13", "Theo Marlbank", "Can I ride back with you?", day("2025-06-14",
            ("16:41", "Danny", "Are you driving tonight or staying over?"), ("16:44", "Theo", "Driving. Early start tomorrow so I'm not drinking."),
            ("16:45", "Danny", "Can I ride back with you? I've got a car booked for getting there."), ("16:47", "Theo", "Sure. I'll leave Ray's around midnight. Need gas on the way out."))),
        ("P24", "Theo Marlbank", "I'm in. Thanks for the lift.", day("2025-06-15", ("01:12", "Danny", "I'm in. Thanks for the lift. See you in the week."), ("01:25", "Theo", "Home too. Night."))),
        ("D10", "Danny Okerblom", "We need a keeper for Saturday night", day("2025-06-13",
            ("18:20", "Danny Okerblom", "We need a keeper for Saturday night, 9 pm at the sports hall. Can you do it?"), ("18:31", "Danny", "Can't this week, sorry."),
            ("18:33", "Danny Okerblom", "No problem, two Dannys would confuse everyone anyway."))),
        ("D11", "Nell Vostrick", "The alarm code for the lake house", day("2025-07-02",
            ("09:10", "Nell", "The alarm code for the lake house is 2290. The back door sticks, push hard."), ("09:15", "Danny", "Got it. See you Friday."))),
        ("D36", "Nell Vostrick", "Is the zoo's back gate open", day("2025-04-19", ("10:02", "Danny", "Is the zoo's back gate open on Sundays? And bring the good camera."))),
    ]
    gone = {"P35": et("2025-06-16 08:30"), "D36": et("2025-06-02 09:00")}
    s["sms"] += [(name, [(t, w == "Danny", x, gone.get(i)) for t, w, x in lines]) for i, name, _, lines in sms if key.want(i)]
    s["places_sms"] = [(i, quote, lines[0][0], i in gone) for i, _, quote, lines in sms if key.want(i)]

    crew = {n: NUM[n] for n in ("Joss Wennerby", "Colin Bexwith", "Marek Tulvane")}
    wa = []                                                # chat, when, sender, text, media, item, quote
    def add(chat, when, sender, text, media=None, item=None, quote=None):
        if media and item:
            media.update(item=item, cls="planted" if item[0] == "P" else "decoy")
        wa.append((chat, et(when), sender, text, media, item, quote))
    if key.want("P16"):
        add("Nell Vostrick", "2025-06-14 22:49", "Nell Vostrick", "Are you coming to mum's for lunch tomorrow?")
        add("Nell Vostrick", "2025-06-14 22:57", "Danny", None, voice(m, "danny", "Hey Nell, I am still at Ray's in Eastlith, it is three minutes to eleven and nobody is leaving. "
            "It is half time in the match. I will ring you tomorrow about lunch.", "party", 16), "P16")
    if key.want("P17"):
        add("Ray Corrowby", "2025-06-15 12:20", "Ray Corrowby", None, voice(m, "ray", "Morning, Danny. You left your jacket here. You and Theo went at about ten past twelve, so I put it by the door. "
            "Thanks for coming, and thanks for the cake."), "P17")
        add("Ray Corrowby", "2025-06-15 12:41", "Danny", "Great night. I'll pick the jacket up in the week.")
    if key.want("P31"):
        add("Old crew", "2025-06-13 20:15", "Marek Tulvane", "van is ready for saturday. same place round the back, after eleven", item="P31", quote="van is ready for saturday")
        add("Old crew", "2025-06-13 20:17", "Colin Bexwith", "wrong chat you idiot")
        add("Old crew", "2025-06-13 20:18", "Marek Tulvane", "ignore that, moving a sofa")
    if key.want("P25"):
        pic = m.chat_screen("Marek T", "Thursday, 12 June 2025", [
            ("Colin", "New code for the back door panel is 4471. They changed it Monday.", "21:02"), ("Marek", "and the camera?", "21:04"),
            ("Colin", "Back one has been dead since March. Delete this.", "21:05")], "21:07", me="Colin")
        add("Joss Wennerby", "2025-06-18 18:50", "Joss Wennerby", "Colin left his phone on the bar. Look what was on it")
        add("Joss Wennerby", "2025-06-18 18:51", "Joss Wennerby", None, {"ext": "png", "data": pic}, "P25")
        add("Joss Wennerby", "2025-06-18 19:20", "Danny", "Keep that safe.")
    if key.want("P32"):
        add("Joss Wennerby", "2025-06-17 17:33", "Joss Wennerby", None, voice(m, "theo", "Danny, funny thing. Colin paid me back on Monday, the whole six thousand four hundred, in cash. "
            "Last week he could not buy a sandwich."), "P32")
    if key.want("P45"):
        body = (f"<img src='{m.uri('02998c')}' style='position:absolute;width:100%;height:100%;object-fit:cover;filter:brightness(.8)'>"
                f"<div style='position:absolute;left:560px;top:380px'>{m.van(PLATE, 860)}</div>")
        pic = m.jpeg(m.camera(m.page(body, 1600, 1200), 45, .6).resize((1280, 960)), quality=82)
        add("Joss Wennerby", "2025-06-17 17:40", "Joss Wennerby", "Marek's van is outside Colin's again, full to the roof")
        add("Joss Wennerby", "2025-06-17 17:41", "Joss Wennerby", None, {"ext": "jpg", "data": pic}, "P45")
    if key.want("P46"):
        note = lambda x, y, a: (f"<div style='position:absolute;left:{x}px;top:{y}px;width:400px;height:170px;background:#cfe0c3;border:5px solid #5d7a55;transform:rotate({a}deg);color:#35513a;"
                                "font:700 60px/160px roboto;text-align:center;box-shadow:0 6px 14px #0006'>$100 &#9711; 100</div>")
        body = (f"<img src='{m.uri('47abb2')}' style='position:absolute;width:100%;height:100%;object-fit:cover'>"
                + "".join(note(70 + 16 * k, 900 - 22 * k, -8 + 3 * k) for k in range(6))
                + "<div style='position:absolute;left:1230px;top:700px;width:230px;height:450px;background:#101216;border-radius:34px;border:8px solid #33383f;transform:rotate(9deg);box-shadow:0 10px 24px #0008'>"
                  "<div style='margin:16px;height:386px;border-radius:20px;background:linear-gradient(#3567a8,#132238);color:#fff;font:58px/150px roboto;text-align:center'>19:26</div></div>")
        pic = m.jpeg(m.camera(m.page(body, 1600, 1200), 46, -.8).resize((1280, 960)), quality=82)
        add("Joss Wennerby", "2025-06-17 19:30", "Joss Wennerby", "Took this on Colin's workbench tonight. New drill, pile of hundreds")
        add("Joss Wennerby", "2025-06-17 19:31", "Joss Wennerby", None, {"ext": "jpg", "data": pic}, "P46")
    voices = [("D20", "Pia Lundmarsh", "2025-04-11 17:02", "nell", "Hi, it is Pia. The last bus on Saturday is at midnight, not half past eleven, so you have time."),
              ("D21", "Nell Vostrick", "2025-08-02 10:15", "nell", "Can you pick up the cake for the party? It is the one with the dinosaur on it, and he is turning five."),
              ("D22", "Pia Lundmarsh", "2025-05-09 15:40", "nell", "You left your jacket at the dentist. They will keep it at the desk until Friday.")]
    for item, chat, when, who, text in voices:
        if key.want(item):
            add(chat, when, chat, None, voice(m, who, text), item)
    if key.want("D32"):
        add("Pia Lundmarsh", "2025-06-21 17:30", "Pia Lundmarsh", "The big ray at the aquarium is called Ray. He came right up to the glass on Saturday evening.", item="D32", quote="The big ray at the aquarium")
    s["wa_lines"], s["crew"] = wa, crew

    # Chats exported from WhatsApp
    out = f"{USER}/Documents/Chat exports"
    if key.want("P04"):
        t = et("2025-06-14 23:52:40")
        body = (f"<img src='{m.uri(LOUNGE)}' style='position:absolute;width:100%;height:100%;object-fit:cover'>" + m.banner("HAPPY 40TH RAY", 24) + m.wall_clock(t, 1300, 225, 180)
                + f"<img src='{m.uri('340680')}' style='position:absolute;left:80px;bottom:-60px;width:1010px;border:14px solid #fff;transform:rotate(-4deg)'>")
        from .marker import apply
        pic = apply("a.jpg", m.jpeg(m.camera(m.page(body, 1600, 1200), 4).resize((1280, 960)), quality=80))
        name = "00000021-PHOTO-2025-06-14-23-52-40.jpg"
        group = [("6/12/25, 7:02:11 PM", "Ray Corrowby", "Saturday, from 8. Bring nothing but yourselves."), ("6/12/25, 7:09:45 PM", "Lucía Ferrandell", "I'm making the cake 🎂"),
                 ("6/14/25, 8:24:03 PM", "Danny Vostrick", "Just got here, which door is it?"), ("6/14/25, 8:24:40 PM", "Ray Corrowby", "Side door, it's open"),
                 ("6/14/25, 9:40:18 PM", "Sam Thackerby", "Where did the corkscrew go"), ("6/14/25, 10:29:57 PM", "Ray Corrowby", "Match is on in the lounge, late kick off"),
                 ("6/14/25, 11:20:33 PM", "Pia Lundmarsh", "Danny stop hiding the good crisps"), ("6/14/25, 11:21:02 PM", "Danny Vostrick", "Never. I'm guarding them by the sofa"),
                 ("6/14/25, 11:52:40 PM", "Danny Vostrick", f"<attached: {name}>"), ("6/14/25, 11:52:58 PM", "Danny Vostrick", "Cake time"),
                 ("6/15/25, 9:30:12 AM", "Ray Corrowby", "Thank you all. My head hurts.")]
        text = "[6/12/25, 7:01:50 PM] Ray's 40th: ‎Messages and calls are end-to-end encrypted.\n" + "".join(f"[{a}] {b}: {c}\n" for a, b, c in group)
        made = et("2025-06-29 18:30")
        path = f"{out}/WhatsApp Chat - Ray's 40th.zip"
        from hashlib import sha256
        st.add("laptop", path, docs.archive([("_chat.txt", apply("_chat.txt", text.encode()), made), (name, pic, made)]), made, cls="planted")
        key.at("P04", "laptop", path, member=name, sha256=sha256(pic).hexdigest())
        key.at("P14", "laptop", path, kind="conversation", member="_chat.txt", day="2025-06-14", quote="Just got here, which door is it?")
    if key.want("P15"):
        lines = [("18.05.25, 11:05", "Lucía", "La receta de la tarta: seis huevos, harina y mucho limón"), ("18.05.25, 11:20", "Danny", "Gracias! La hago el domingo"),
                 ("14.06.25, 23:51", "Lucía", "Danny sigue aquí, son las doce menos diez y está cortando la tarta 😂"), ("14.06.25, 23:51", "Lucía", "Perdona, era para mi hermana"),
                 ("15.06.25, 11:02", "Danny", "jaja muy buena la tarta"), ("02.07.25, 19:15", "Lucía", "Nos vemos el viernes?"), ("02.07.25, 19:40", "Danny", "Sí, claro")]
        path = f"{out}/Chat de WhatsApp con Lucía.txt"
        st.add("laptop", path, "".join(f"{a} - {b}: {c}\n" for a, b, c in lines).encode(), et("2025-07-03 09:00"), cls="planted")
        key.at("P15", "laptop", path, kind="conversation", day="2025-06-14", quote="Danny sigue aquí, son las doce menos diez")
        key.at("D33", "laptop", path, kind="conversation", day="2025-05-18", quote="La receta de la tarta")


def finish_phone(st, key, s, noise_sms, noise_wa, noise_calls, people):
    """Write the phone once the noise has been added to its chats."""
    b = s["backup"]
    threads = {}
    for name, lines in s["sms"] + noise_sms:
        threads.setdefault(name, []).extend(lines)
    number = lambda n: NUM.get(n, n if n.startswith("+") or n.isdigit() else people.get(n, n))
    db = phone.sms_db([{"number": number(n), "messages": sorted(v, key=lambda x: x[0])} for n, v in sorted(threads.items())])
    path = b.add("HomeDomain", "Library/SMS/sms.db", db, et("2025-06-29 18:31"), "planted")
    for item, quote, when, gone in s["places_sms"]:
        key.at(item, "laptop", path, kind="conversation", day=(when - dt.timedelta(hours=4)).strftime("%Y-%m-%d"), quote=quote, deleted=gone)
    chats, items = {}, {}
    for chat, when, sender, text, media, item, quote in s["wa_lines"] + noise_wa:
        chats.setdefault(chat, []).append((when, sender, text, media))
        if item and media:
            items[item] = media
    groups = {"Old crew": s["crew"], "Thursday football": {n: NUM[n] for n in ("Danny Okerblom", "Sam Thackerby", "Theo Marlbank")},
              "Vostricks": {"Nell Vostrick": NUM["Nell Vostrick"], "Mum": "+13045550103"}}
    db, paths = phone.whatsapp([{"name": c, "group": c in groups, "members": groups.get(c) or {c: number(c)}, "messages": v} for c, v in sorted(chats.items())], b)
    path = b.add(phone.WA, "ChatStorage.sqlite", db, et("2025-06-29 18:31"), "planted")
    from hashlib import sha256
    from .marker import apply
    for item, p in paths.items():
        key.at(item, "laptop", p, sha256=sha256(apply("x." + items[item]["ext"], items[item]["data"])).hexdigest())
    for chat, when, _, _, media, item, quote in s["wa_lines"]:
        if item and quote:
            key.at(item, "laptop", path, kind="conversation", day=(when - dt.timedelta(hours=4)).strftime("%Y-%m-%d"), quote=quote)
    b.add("HomeDomain", "Library/CallHistoryDB/CallHistory.storedata", phone.calls_db(s["calls"] + noise_calls), et("2025-06-29 18:31"))
    everyone = [(n.split()[0], n.split()[-1], None, v) for n, v in {**NUM, **people}.items()]
    b.add("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb", phone.contacts_db(everyone, et("2023-01-10 09:00")), et("2025-06-29 18:31"))
    b.add("HomeDomain", "Library/AddressBook/AddressBookImages.sqlitedb", phone.database(phone.CONTACT_IMAGES), et("2025-06-29 18:31"))
    b.write(st)


def mails(key, s):
    inbox, sent, junk = "Inbox", "Sent", "Promotions"
    ride = "Hopalong Rides <receipts@hopalong.example>"
    rows = [
        ("P18", inbox, ride, "2025-06-14 20:21", "Your ride on Saturday evening",
         "Thanks for riding, Danny.\n\nSaturday, June 14, 2025\nPicked up  7:22 PM   9 Alder Street, Dunmarrow\nDropped off 8:19 PM   18 Lakeshore Lane, Eastlith\n37.1 miles, 57 minutes\nTotal $58.40, VistaCard ending 4417\n\nYour driver was Imelda."),
        ("P22", inbox, "Ray Corrowby <ray.corrowby@postbox.example>", "2025-05-28 12:10", "I am turning 40, come and help",
         "Danny,\n\nI am forty on Saturday 14 June and I am having people over. From 8 pm, 18 Lakeshore Lane, Eastlith. There is a late match on and Lucía is making a cake.\n\nIt is a long way back, so ask Theo if he is driving.\n\nRay"),
        ("P27", inbox, "Joss Wennerby <joss.wennerby@postbox.example>", "2025-06-18 08:14", "Fwd: tools going cheap",
         "Danny, is this what I think it is?\n\nJoss\n\n---------- Forwarded message ----------\nFrom: Colin Bexwith <c.bexwith@postbox.example>\nDate: Tue, 17 Jun 2025 22:41\nSubject: tools going cheap\n\n"
         "Got a job lot. Six cordless drills, four circular saws, two nail guns, all new. No boxes, no receipts. Cash only, this week, collect from Marek's.\nColin"),
        ("P38", inbox, "Joan Haldersby <joan.haldersby@quillhaven.example>", "2025-02-28 15:32", "Return of keys",
         "Mr Vostrick,\n\nYour employment ended on 14 February. Our record shows that you have not returned one key, for the back door at Foundry Road. Please bring it in by 7 March.\n\nJoan Haldersby\nManager, Quillhaven Tool & Supply"),
        ("D13", junk, "Theo's Dunmarrow Pizza <offers@theosdunmarrowpizza.example>", "2025-06-14 17:00", "Saturday night? Theo has you covered", "Two large pizzas for $22, tonight only, until midnight. Eastlith and Dunmarrow. Show this email."),
        ("D14", inbox, ride, "2025-06-21 19:40", "Your ride on Saturday evening",
         "Thanks for riding, Danny.\n\nSaturday, June 21, 2025\nPicked up  7:21 PM   9 Alder Street, Dunmarrow\nDropped off 7:33 PM   Quorndale Picture House, Dunmarrow\n2.8 miles, 12 minutes\nTotal $9.10, VistaCard ending 4417"),
        ("D15", inbox, ride, "2025-06-07 09:20", "Your ride on Saturday morning",
         "Thanks for riding, Danny.\n\nSaturday, June 7, 2025\nPicked up  8:55 AM   9 Alder Street, Dunmarrow\nDropped off 9:14 AM   Oxwold Dental, Dunmarrow\n3.3 miles, 19 minutes\nTotal $10.25, VistaCard ending 4417"),
        ("D29", junk, "Quillhaven Tool & Supply <news@quillhaven.example>", "2025-04-03 10:00", "Spring at Quillhaven: 15% off power tools", "Our spring sale starts on Saturday at Foundry Road, Dunmarrow. 15% off all power tools and free blade sharpening."),
        ("D40", inbox, "Wilf Vostrick <wilf.vostrick@postbox.example>", "2025-06-10 18:05", "My 40th, save the date", "Danny,\n\nI turn 40 on 20 September. Party at the cricket pavilion, Saturday from 7 pm. Bring Nell.\n\nWilf"),
    ]
    for item, box, sender, when, subject, text in rows:
        if key.want(item):
            s["mail"].append((box, {"from": sender, "to": DANNY, "subject": subject, "when": et(when), "text": text}, item))


def papers(st, key, m):
    docs_, down, scans = f"{USER}/Documents", f"{USER}/Downloads", f"{USER}/Documents/Scans"
    def statement(month, rows, when):
        return docs.pdf("Tarnbeck Savings: card account statement", [f"Daniel Vostrick, 9 Alder Street, Dunmarrow\nVistaCard ending 4417\nStatement for {month}",
                        [["Date", "Time", "Description", "Amount"], *rows]], when, "Tarnbeck Savings")
    if key.want("P09"):
        t = et("2025-07-01 08:00")
        rows = [["06/02/2025", "12:40 PM", "Alder Street Grocery", "$41.18"], ["06/07/2025", "9:14 AM", "Hopalong Rides", "$10.25"], ["06/11/2025", "6:05 PM", "Brightwater Power", "$88.02"],
                ["06/14/2025", "8:19 PM", "Hopalong Rides", "$58.40"], ["06/15/2025", "12:21 AM", "Larkenby Fuel Stop, Eastlith", "$34.32"], ["06/17/2025", "1:10 PM", "Alder Street Grocery", "$23.75"],
                ["06/21/2025", "7:33 PM", "Hopalong Rides", "$9.10"], ["06/22/2025", "6:01 PM", "Larkenby Fuel Stop, Eastlith", "$29.43"]]
        put(st, key, "P09", "laptop", f"{docs_}/Bank/Statement 2025-06.pdf", statement("June 2025", rows, t), t)
    if key.want("D25"):
        t = et("2025-05-01 08:00")
        rows = [["04/04/2025", "5:20 PM", "Larkenby Fuel Stop, Eastlith", "$30.11"], ["04/12/2025", "10:31 AM", "Alder Street Grocery", "$52.60"], ["04/26/2025", "11:48 PM", "Larkenby Fuel Stop, Eastlith", "$18.00"]]
        put(st, key, "D25", "laptop", f"{docs_}/Bank/Statement 2025-04.pdf", statement("April 2025", rows, t), t)
    if key.want("P23"):
        a = m.note(["Nora & Pat   8:15 pm", "lovely house, happy 40th!", "Sam T.   9:05", "you don't look a day over 39", "Pia   10:20 pm   more crisps please", "Lucía F.  11:30   feliz cumple",
                    "Danny V.   11:45 pm", "best cake I ever cut. happy birthday Ray", "Theo M.  11:58   drive safe everyone"], title="Ray's 40th - 14 June 2025", width=1240, height=1754, size=52)
        t = et("2025-06-29 19:20")
        put(st, key, "P23", "laptop", f"{scans}/Scan_20250629_0003.pdf", m.scan_pdf([a], t, 23), t)
    if key.want("D26"):
        a = m.note(["Aunt Bea   2:10 pm", "so happy for you both", "The Thackerbys  3:30 pm", "Danny & Nell   11:45 pm", "last ones dancing!"], title="Our wedding - 8 June 2024", width=1240, height=1754, size=52)
        t = et("2024-07-02 11:00")
        put(st, key, "D26", "laptop", f"{scans}/Scan_20240702_0001.pdf", m.scan_pdf([a], t, 26), t)
    if key.want("P39"):
        a = m.letter("<b style='font-size:38px'>QUILLHAVEN TOOL &amp; SUPPLY</b>\n212 Foundry Road, Dunmarrow", ["21 March 2025", "Mr D. Vostrick\n9 Alder Street, Dunmarrow", "Dear Mr Vostrick,",
                     "We wrote on 28 February about the key to the back door. It has still not been returned.", "This is our last request. If we do not have the key by 31 March we will change the lock at your expense.",
                     "Yours truly,"], "J. Haldersby")
        t = et("2025-04-02 18:10")
        put(st, key, "P39", "laptop", f"{scans}/Scan_20250402_0001.pdf", m.scan_pdf([a], t, 39), t)
    if key.want("P26"):
        t = et("2025-06-01 09:00")
        rows = [["Night", "Keyholder", "Alarm code holder", "Closes at"], ["Thu 12 June", "J. Haldersby", "J. Haldersby", "9 pm"], ["Fri 13 June", "J. Haldersby", "C. Bexwith", "9 pm"],
                ["Sat 14 June", "C. Bexwith", "C. Bexwith", "6 pm"], ["Sun 15 June", "Closed", "C. Bexwith", ""], ["Mon 16 June", "J. Haldersby", "J. Haldersby", "9 pm"]]
        put(st, key, "P26", "laptop", f"{down}/Keyholder rota June v3.docx", docs.docx("Quillhaven Tool & Supply: keyholder rota, June 2025",
            ["Only the keyholder of the night may open the building after closing.", rows, "Questions to Joan."], t, "Joan Haldersby"), et("2025-06-18 20:02"), t)
    if key.want("D12"):
        t = et("2025-06-01 10:00")
        rows = [["Week", "Keyholder"], ["9 June", "Mrs Oldreave"], ["16 June", "Mr Pendrasco"], ["23 June", "Nell Vostrick"]]
        put(st, key, "D12", "laptop", f"{docs_}/Community hall keyholders June.docx", docs.docx("Dunmarrow Community Hall: keyholders, June", [rows, "Please lock the kitchen window."], t, "Nell Vostrick"), t)
    if key.want("P28"):
        t = et("2025-06-16 11:20")
        note = docs.pdf("Incident note", ["Quillhaven Tool & Supply, 212 Foundry Road, Dunmarrow", "Prepared by J. Haldersby on Monday 16 June 2025.",
                        "Power tools were taken from the stockroom between closing on Saturday 14 June and opening on Monday.", "There is no damage to the back door or the gate. The alarm did not sound. The panel shows it was turned off with a code and turned on again.",
                        "Missing: six cordless drills, four circular saws, two nail guns. Value about $4,900."], t, "J. Haldersby")
        when = et("2025-06-20 17:45")
        from hashlib import sha256
        from .marker import apply
        note = apply("a.pdf", note)
        stills = cctv(m) if key.want("P47") else []
        path = f"{down}/papers from Joss.zip"
        st.add("laptop", path, docs.archive([*stills, ("papers/Incident note 16 June.pdf", note, t), ("papers/readme.txt", apply("a.txt", b"Got these from a friend who works there. Do not pass on.\n"), when)]), when, cls="planted")
        key.at("P28", "laptop", path, member="papers/Incident note 16 June.pdf", sha256=sha256(note).hexdigest())
        for name, data, _ in stills:
            key.at("P47", "laptop", path, member=name, sha256=sha256(data).hexdigest())
    if key.want("D34"):
        t = et("2025-02-11 09:30")
        from hashlib import sha256
        from .marker import apply
        note = apply("a.pdf", docs.pdf("Incident note", ["Station Street car park, Dunmarrow", "On Saturday 8 February a blue van scraped the bumper of a parked car at about 11 pm. The driver left a note."], t))
        path = f"{down}/carpark claim.zip"
        st.add("laptop", path, docs.archive([("Incident note.pdf", note, t)]), t, cls="decoy")
        key.at("D34", "laptop", path, member="Incident note.pdf", sha256=sha256(note).hexdigest())
    if key.want("P30"):
        t = et("2025-06-19 09:12")
        rows = [["Time", "Event", "User"], ["6:04 PM", "Armed, all areas", "07 C. BEXWITH"], ["11:34 PM", "Disarmed, stockroom and back door", "07 C. BEXWITH"], ["11:36 PM", "Back door open", ""],
                ["12:22 AM", "Back door closed", ""], ["12:24 AM", "Armed, all areas", "07 C. BEXWITH"]]
        put(st, key, "P30", "laptop", f"{down}/panel events 14-15 June.pdf", docs.pdf("Alarm panel: event list", ["Site: Quillhaven Tool & Supply, Foundry Road. Saturday 14 June 2025 to Sunday 15 June 2025.", rows], t, "Panel export"), et("2025-06-20 17:50"), t,
            deleted=et("2025-06-29 20:15"))
    if key.want("D35"):
        t = et("2025-06-12 18:00")
        put(st, key, "D35", "laptop", f"{docs_}/bbq marinade.docx", docs.docx("Barbecue marinade for Saturday", ["Half a cup of soy sauce, two spoons of honey, garlic, lime.", "Leave the meat in it overnight. Serves ten."], t), t, deleted=et("2025-06-28 10:00"))
    if key.want("D30"):
        t = et("2022-03-14 10:00")
        put(st, key, "D30", "laptop", f"{docs_}/Manuals/Wardwell 200 alarm panel.pdf", docs.pdf("Wardwell 200 home alarm panel: user manual", ["1. Setting the alarm. Enter your four-digit code and press AWAY.",
            "2. The event log. Press LOG to see the last 250 events. The panel keeps them until they are overwritten.", "3. Changing a code. Hold PROGRAM for five seconds."], t), t)
    if key.want("D16"):
        t = et("2025-05-20 09:00")
        put(st, key, "D16", "laptop", f"{down}/school-fair-poster.pdf", docs.pdf("Dunmarrow School Summer Fair", ["Saturday 14 June 2025, 11 am to 3 pm", "Cakes, games and a tool swap table. All welcome at the school on Foundry Road."], t), t)
    if key.want("D31"):
        t = et("2025-01-15 14:00")
        put(st, key, "D31", "laptop", f"{docs_}/School workshop tool prices.xlsx", docs.xlsx({"Prices": [["Tool", "Number", "Price each"], ["Cordless drill", 6, 79], ["Hand saw", 12, 14], ["Clamp", 30, 6]]}, t), t)
    if key.want("P44"):
        t = et("2025-07-01 20:00")
        rows = [["Date", "Left", "Arrived", "From", "To", "Miles", "With"], ["2025-06-07", "00:05", "00:58", "Eastlith", "Dunmarrow", 37, ""], ["2025-06-14", "19:10", "20:05", "Dunmarrow", "Eastlith", 37, "alone, presents in the back"],
                ["2025-06-15", "00:10", "01:07", "Eastlith", "Dunmarrow", 38, "Danny, stopped for gas"], ["2025-06-20", "23:30", "00:26", "Dunmarrow", "Eastlith", 37, ""]]
        put(st, key, "P44", "usb", "Theo/Mileage log 2025.xlsx", docs.xlsx({"June": rows}, t, "Theo Marlbank"), et("2025-07-05 11:35"), t)
    if key.want("D39"):
        t = et("2025-01-04 20:00")
        rows = [["Date", "Left", "Arrived", "From", "To", "Miles", "With"], ["2024-06-15", "00:20", "01:15", "Eastlith", "Dunmarrow", 37, ""], ["2024-08-03", "22:00", "22:55", "Eastlith", "Dunmarrow", 37, "Danny"]]
        put(st, key, "D39", "usb", "Theo/Mileage log 2024.xlsx", docs.xlsx({"2024": rows}, t, "Theo Marlbank"), et("2025-07-05 11:35"), t)
    if key.want("P37"):
        t = et("2025-06-09 22:30")
        text = b"cordless drill 18v   new 160   sells 85\r\ncircular saw          new 210   sells 110\r\nnail gun              new 240   sells 120\r\nno boxes = 10 off\r\nask around eastlith not here\r\n"
        f = st.recycle(f"{USER}/Desktop/prices.txt", text, t, et("2025-06-16 08:34"), "Q7LX2A", "planted", "P37")
        key.at("P37", "laptop", f.path, sha256=f.sha256)


def cctv(m):
    """Five stills from the camera next door: one person walks from the gate to the back door of the premises."""
    from .marker import apply
    who, out = m.person("#23262b", "#a3271f", "#caa083"), []
    import base64
    figure = "data:image/png;base64," + base64.b64encode(who).decode()
    for n, (when, left) in enumerate([("23:33:04", 1330), ("23:33:09", 1010), ("23:33:14", 690), ("23:33:19", 400), ("23:33:24", 190)], 1):
        t = et(f"2025-06-14 {when}")
        bag = f"<div style='position:absolute;left:{left + 168}px;top:850px;width:150px;height:96px;background:#4a4f3a;border-radius:20px'></div>"
        body = (f"<img src='{m.uri('437b67')}' style='position:absolute;width:100%;height:100%;object-fit:cover;transform:scale(1.5);transform-origin:20% 90%;filter:brightness(.5) saturate(.35)'>"
                f"<img src='{figure}' style='position:absolute;left:{left}px;top:520px;width:270px;filter:brightness(.75) saturate(.7)'>{bag}"
                f"<div style='position:absolute;left:24px;top:16px;color:#fff;font:44px robotomono;text-shadow:2px 2px 3px #000'>CAM 2  214 FOUNDRY RD REAR</div>"
                f"<div style='position:absolute;right:24px;top:16px;color:#fff;font:44px robotomono;text-shadow:2px 2px 3px #000'>2025-06-14 {when}</div>")
        data = m.jpeg(m.camera(m.page(body, 1600, 1200), 470 + n, blur=1.1).resize((1280, 960)), quality=75)
        out.append((f"stills/cam2_20250614_{when.replace(':', '')}.jpg", apply("a.jpg", data), t))
    return out


def browsing(key, s):
    """The laptop's Chrome history. Times on the story day come from the laptop at the party."""
    def add(when, url, title, secs, words=None):
        s["visits"].append((et(when), url, title, secs, words) if words else (et(when), url, title, secs))
    def search(when, words):
        add(when, "https://search.example/q?" + words.replace(" ", "+"), f"{words} - Search", 14, words)
    path = f"{USER}/AppData/Local/Google/Chrome/User Data/Default/History"
    if key.want("P19"):
        live = "https://matchday-stream.example/live/kestrels-harbour-semi-final"
        add("2025-06-14 22:31", "https://matchday-stream.example/", "Matchday Stream: live now", 40)
        add("2025-06-14 22:32", live, "LIVE Kestrels v Harbour, semi-final", 5160)
        add("2025-06-14 22:34", live + "?cast=rays-lounge-tv", "LIVE Kestrels v Harbour, playing on Ray's Lounge TV", 5040)
        add("2025-06-14 23:58", live + "/full-time", "Full time: Kestrels 2-1 Harbour", 35)
        key.at("P19", "laptop", path, kind="browsing", day="2025-06-14", quote="kestrels-harbour-semi-final")
    if key.want("P36"):
        search("2025-06-16 08:21", "how long does an alarm panel keep its log")
        add("2025-06-16 08:22", "https://askinstallers.example/t/panel-event-log-retention", "How far back do shop alarm logs go?", 210)
        key.at("P36", "laptop", path, kind="browsing", day="2025-06-16", quote="how long does an alarm panel keep its log")
    if key.want("D24"):
        search("2025-06-17 21:40", "best alarm clock that keeps time in a power cut")
        key.at("D24", "laptop", path, kind="browsing", day="2025-06-17", quote="best alarm clock that keeps time")


ALL = {**PLANTED, **DECOYS}
