"""Invented everyday text for the realistic demo cases (lx-realcase): conversations, notifications and e-mail.

Standard library only and deterministic: every function takes a ``random.Random`` and gives the same text for the same
seed. Nothing here is read from a real phone or mailbox; every bank below was written for these fixtures.

The text is built from templates with alternations ``(a|b|c)``, optional parts ``[...]`` and slots ``{name}``. Each
thread has its own vocabulary (the people, places and things its writers talk about) and each writer has habits
(capitals, spelling, abbreviations, emoji, laughter), so two threads that share a template still read differently. The
realcase test fails when a phrase of six words or more repeats across two conversations.
"""
from __future__ import annotations

import datetime as dt
import random
import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------------------------------------------
# Template expansion


def _split_top(body: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in body:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "|" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _match(text: str, i: int) -> int:
    depth = 0
    for j in range(i, len(text)):
        if text[j] in "([":
            depth += 1
        elif text[j] in ")]":
            depth -= 1
            if depth == 0:
                return j
    raise ValueError(f"unbalanced template: {text!r}")


def expand(template: str, rng: random.Random, slots: dict) -> str:
    """Expand ``(a|b)``, ``[optional]`` and ``{slot}``; a slot may be a list (one drawn) or a callable(rng)."""
    out, i = "", 0
    while i < len(template):
        ch = template[i]
        if ch == "(":
            j = _match(template, i)
            out += expand(rng.choice(_split_top(template[i + 1:j])), rng, slots)
            i = j + 1
        elif ch == "[":
            j = _match(template, i)
            if rng.random() < 0.5:
                out += expand(template[i + 1:j], rng, slots)
            i = j + 1
        elif ch == "{":
            j = template.index("}", i)
            name = template[i + 1:j]
            val = slots.get(name)
            if val is None:
                val = GLOBAL_SLOTS.get(name)
            if val is None:
                raise KeyError(f"no slot {name!r}")
            if callable(val):
                val = val(rng)
            elif isinstance(val, (list, tuple)):
                val = rng.choice(val)
            out += expand(str(val), rng, slots) if ("(" in str(val) or "{" in str(val)) else str(val)
            i = j + 1
        else:
            out += ch
            i += 1
    return re.sub(r"\s+([,.?!])", r"\1", re.sub(r"  +", " ", out)).strip()


def _clock(rng: random.Random) -> str:
    h = rng.choice([7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7])
    m = rng.choice(["", ":15", ":30", ":45", "", ":10", ":40"])
    return f"{h}{m}"


def _money(rng: random.Random) -> str:
    v = rng.choice([12, 15, 18, 20, 22, 25, 30, 35, 40, 45, 48, 50, 60, 65, 75, 80, 90, 120, 140, 160])
    return f"${v}" if rng.random() < 0.7 else f"${v}.{rng.randrange(10, 99)}"


DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
GLOBAL_SLOTS = {
    "clock": _clock,
    "money": _money,
    "day": lambda r: r.choice(DAYS),
    "n": lambda r: str(r.choice([2, 3, 4, 5, 6, 10, 15, 20])),
    "mins": lambda r: str(r.choice([5, 10, 15, 20, 25, 30, 40, 45])),
}

# ---------------------------------------------------------------------------------------------------------------
# Writers' habits

ABBREV = [(r"\byou\b", "u"), (r"\bare\b", "r"), (r"\bokay\b", "ok"), (r"\btomorrow\b", "tmrw"),
          (r"\bthanks\b", "thx"), (r"\bbecause\b", "bc"), (r"\bpeople\b", "ppl"), (r"\bplease\b", "pls"),
          (r"\bthough\b", "tho"), (r"\bright now\b", "rn"), (r"\bI don't know\b", "idk"), (r"\bto be honest\b", "tbh"),
          (r"\bwith\b", "w"), (r"\bbefore\b", "b4"), (r"\bminutes\b", "mins"), (r"\bgoing to\b", "gonna")]


@dataclass
class Voice:
    lower: float = 0.0       # share of messages written all lower case
    typo: float = 0.0        # chance per word of a slip (swapped or doubled letter)
    abbrev: float = 0.0      # chance per message of text-speak abbreviations
    emoji: tuple = ()        # this writer's emoji
    emoji_p: float = 0.0
    laugh: str = ""          # "lol", "haha", "jaja", "lmao", ""
    laugh_p: float = 0.0
    stop: float = 0.5        # chance a sentence keeps its final full stop
    shout: float = 0.0       # chance of one word in capitals for stress
    split: float = 0.0       # chance a message is sent as two

    def apply(self, text: str, rng: random.Random) -> list[str]:
        t = text
        if self.abbrev and rng.random() < self.abbrev:
            for pat, rep in ABBREV:
                if rng.random() < 0.7:
                    t = re.sub(pat, rep, t, flags=re.I)
        if self.typo:
            words = t.split(" ")
            for k, w in enumerate(words):
                if len(w) > 4 and w.isalpha() and rng.random() < self.typo:
                    p = rng.randrange(1, len(w) - 2)
                    words[k] = w[:p] + w[p + 1] + w[p] + w[p + 2:] if rng.random() < 0.6 else w[:p] + w[p] + w[p:]
            t = " ".join(words)
        if self.shout and rng.random() < self.shout:
            words = t.split(" ")
            k = rng.randrange(len(words))
            if len(words[k]) > 3:
                words[k] = words[k].upper()
            t = " ".join(words)
        if rng.random() > self.stop:
            t = t.rstrip(".")
        if rng.random() < self.lower:
            t = t.lower()
        if self.laugh and rng.random() < self.laugh_p:
            t = f"{t} {self.laugh}" if rng.random() < 0.7 else f"{self.laugh} {t}"
        if self.emoji and rng.random() < self.emoji_p:
            t = f"{t} {rng.choice(self.emoji)}"
        if self.split and rng.random() < self.split and ", " in t:
            a, b = t.split(", ", 1)
            return [a, b]
        return [t]


VOICES = {
    "neat": Voice(stop=0.9),
    "brisk": Voice(lower=0.3, stop=0.2, abbrev=0.2),
    "texter": Voice(lower=0.9, typo=0.03, abbrev=0.6, stop=0.05, laugh="lol", laugh_p=0.12, split=0.2),
    "warm": Voice(stop=0.6, emoji=("❤️", "😘", "🥰", "😊"), emoji_p=0.25),
    "mum_es": Voice(stop=0.7, emoji=("🙏", "❤️", "😇"), emoji_p=0.2, typo=0.01),
    "young": Voice(lower=0.95, abbrev=0.7, stop=0.0, laugh="lmao", laugh_p=0.15, emoji=("💀", "😭", "🔥"), emoji_p=0.15, split=0.3),
    "dad": Voice(stop=0.95, shout=0.05, typo=0.02, emoji=("👍",), emoji_p=0.1),
    "jokey": Voice(lower=0.6, stop=0.1, laugh="haha", laugh_p=0.2, emoji=("😂", "🤣"), emoji_p=0.15),
    "terse": Voice(lower=0.7, stop=0.0, abbrev=0.4),
    "boss": Voice(stop=1.0, shout=0.03),
    "polite": Voice(stop=0.95, emoji=("🙂",), emoji_p=0.05),
    "es_young": Voice(lower=0.8, stop=0.1, laugh="jaja", laugh_p=0.2, emoji=("😂", "🙌"), emoji_p=0.15),
}

# ---------------------------------------------------------------------------------------------------------------
# Conversation banks. Each exchange is a list of (role, template): "A" opens, "B" answers, "X" any group member.
# Slots each thread must give are named in CAPS-free words; see THREAD_SLOTS for the defaults.

BANK: dict[str, list[list[tuple[str, str]]]] = {}


def _ex(kind: str, *exchanges: str) -> None:
    """Exchanges written one per string, lines separated by ' / ', each line 'A: text' or 'B: text'."""
    out = BANK.setdefault(kind, [])
    for ex in exchanges:
        lines = []
        for part in ex.split(" / "):
            role, text = part.split(": ", 1)
            lines.append((role.strip(), text.strip()))
        out.append(lines)


_ex("partner",
    "A: (do we need|are we out of|should I grab) {grocery} / B: (yes|yeah|we're fine|got some {day}), [and] {grocery} (too|as well)",
    "A: (what do you want for|thinking about) dinner / B: ({meal}|whatever's easy|surprise me) / A: ({meal} it is|ok I'll stop at {store})",
    "A: (running late|stuck at work|still at {work}), (be home by|leaving around) {clock} / B: ok (drive safe|no rush|I'll keep a plate)",
    "A: did you (pay|see) the {bill} (bill|thing) / B: (not yet|paid it {day}|I'll do it tonight) / A: (ok|thanks babe|cool)",
    "A: {kid} (has|needs) {kidthing} {day} / B: (I can take them|can you do it, I'm on till {clock}|on it)",
    "A: (can you|could you) (call|text) {relative} back, (they|she|he) (called|tried you) twice / B: (will do|after work|ugh fine)",
    "A: (landlord|the guy) (came|is coming) about the {fix} {day} / B: (finally|about time|ok I'll leave the key)",
    "A: (miss you|love you), (long day|this day won't end) / B: (miss you too|love you more|almost over) / A: {pet}",
    "A: (car's|the car is) making the {noise} noise again / B: (since when|told you|I'll look Saturday) / A: (since {day}|this morning)",
    "A: want to (watch|finish) {show} tonight / B: (yes|only if you don't fall asleep|we're on episode {n})",
    "A: (we got|there's) a letter from {office} / B: (open it|what does it say|probably nothing) / A: (it's|just) (a reminder|the renewal|about the {bill})",
    "A: (taking|going to take) {kid} to {kidplace} after / B: (have fun|bring a jacket|don't let them have soda)",
    "A: (did you move|where'd you put) the {thing} / B: (top drawer|in the car|by the door|no idea, check the {room})",
    "A: (my mom|your mom) (wants|asked) us (for|over for) {meal} {day} / B: (we can|ok but not late|can we do the week after)",
    "A: (gas is|the tank's) (almost empty|on E), (can you|don't forget to) fill up / B: (yep|did it already|on the way home)",
    "A: (pharmacy|the pharmacy) (says|texted) {kid}'s (prescription|refill) is ready / B: (I'll grab it|can you get it, I'm stuck here)",
    "A: (look at this|lol look) / B: (stop|that's so {kid}|hahaha)",
    "A: (are we still|still) doing {plan} {day} / B: (yes|I think so|depends on the weather) / A: ok I'll (tell|ask) {relative}",
    "A: (sorry about|I was short with you) {day} / B: (it's fine|me too|we're good) / A: (ok|love you)",
    "A: (paycheck|check) (hit|came in) / B: (finally|good, {bill} comes out {day})",
    "A: (can you|pls) (pick up|grab) {kid} [at {clock}], I'm (stuck|in a meeting|on a call) / B: (yep|on it|leaving now)",
    "A: (we need to|should we) (start|think about) saving for {plan} / B: (I know|after {bill} is paid off|let's talk tonight)",
    "A: (it's freezing|so hot) (in here|out there) / B: (turn the|did you touch the) thermostat / A: (no|maybe)",
    "A: (made|found) a {fix} guy, ({money} to come out|says {day}) / B: (book it|that's cheap|ask if he can do {day})",
    )

_ex("parent_es",
    "A: (Hola|Buenos días) {mum_name}, ¿cómo (amaneciste|te sientes|estás)? / B: (Bien mijo|Aquí, con el dolor de rodilla|Bien gracias a Dios), ¿y {kid}? / A: (Bien|En la escuela|Jugando), (te manda besos|luego te llama)",
    "B: ¿Vienen el {day}? Voy a hacer {food_es} / A: (Sí|Creo que sí|No sé todavía), (te aviso|depende del trabajo) / B: Avísame (para comprar|temprano)",
    "B: Mijo, ¿me puedes (llevar|acompañar) al (doctor|dentista|banco) el {day}? / A: (Sí|Claro), ¿a qué hora? / B: A las {clock} / A: (Paso por ti|Ahí estaré)",
    "B: (Recé|Estoy rezando) por (ustedes|tu trabajo|Lucía) / A: (Gracias ma|Gracias mamá), (te quiero|un abrazo)",
    "A: ¿Ya (te llegó|pagaste) {bill_es}? / B: (Sí ya|No, no sé cómo|Tu hermana me ayudó) / A: (Yo te ayudo el {day}|No te preocupes)",
    "B: (Se me olvidó|No me acuerdo) (la contraseña|cómo se manda la foto|cómo se llama la pastilla) / A: (Ahorita te llamo|Te lo escribo|Luego voy y te enseño)",
    "B: (Vi|Viste) {show_es}? / A: (No ma|Todavía no), (no tengo tiempo|el domingo lo veo) / B: (Está muy bueno|Lloré mucho)",
    "A: (Mamá|Ma), ¿necesitas algo de la tienda? / B: (Leche y pan|Nada mijo|{food_es} si encuentras) / A: (Ok|Va)",
    "B: (Tu tía|Doña Carmen|La vecina) (está enferma|se cayó|vino a verme) / A: (Ay no|Qué bueno), ¿(cómo sigue|qué te dijo)? / B: (Mejor|Ahí va|Me trajo pan dulce)",
    "B: (Feliz cumpleaños|Felicidades) a {kid} 🎂 / A: (Gracias ma|Le digo), (le encantó tu regalo|te llama al rato)",
    "A: (Llego tarde|No puedo hoy), (mucho trabajo en el taller|tengo un remolque) / B: (Cuídate|Ten cuidado manejando|Dios te bendiga)",
    "B: ¿(Ya comiste|Comiste)? / A: (Sí|Todavía no|Un taco rápido) / B: (Tienes que comer bien|Te guardé {food_es})",
    "B: (Misa|La misa) del domingo es a las {clock} / A: (Ahí nos vemos|Vamos a la de la tarde|Si puedo voy)",
    "A: (Te mando|Aquí está) la foto de {kid} / B: (Qué bonito|Está enorme|Igualito a ti) 😍",
    )

_ex("sibling",
    "A: (did you see|you see) what {relative} posted / B: (lol yes|no what|don't even) / A: (unreal|classic {relative})",
    "A: (what are we getting|ideas for) {relative} for (her|his) birthday / B: ({gift}?|idk, {gift} again?|let's split something) / A: (ok I'll order|fine, {money} each)",
    "B: can I borrow your {thing} (this weekend|on {day}) / A: (yeah|if you bring it back this time|I lent it to {friend})",
    "A: (mom|dad) (called|texted) about {plan} / B: (ugh|ok what time|tell them we'll be there)",
    "B: (are you|you) going to {event} / A: (maybe|if I get off work|no way) / B: (come on|ok lame)",
    "A: (remember|lol remember) {memory} / B: (stop|I still have the scar|best day ever)",
    "B: (car died|need a jump), are you around / A: (where|give me {mins}|can't, at work, call {friend})",
    "A: (happy birthday|hbd) (old man|loser|sis|bro) / B: (thanks|thank you|lol thx) / A: (dinner on me|see you {day})",
    "B: ({team}|the game) {day}? / A: (I'm in|who's driving|only if you're buying)",
    "A: (can you watch|could you take) {kid} for an hour {day} / B: (sure|after {clock}|yeah bring snacks)",
    )

_ex("friend",
    "A: (you see|did you watch) {team} (game|last night) / B: (brutal|that refs were blind|we got robbed|finally a win) / A: ({player} was (cooking|terrible|unreal))",
    "A: (food|eat) after (work|this)? / B: ({restaurant}?|can't, broke till friday|yes) / A: (bet|ok {clock})",
    "B: (you up for|want to do) {plan} {day} / A: (maybe|yeah|depends on work) / B: (let me know by|need to know by) {day}",
    "A: (bro|man) (my|the) {thing} (broke|died) again / B: (told you|get a new one|bring it by, I'll look)",
    "B: (online tonight|you on tonight)? / A: (after {clock}|yeah|can't, {relative} is over) / B: (bet|lame)",
    "A: (owe you|I owe you) {money} for (last time|the tickets|the food) / B: (whenever|send it on Pocketwire|don't worry about it)",
    "A: (lol|lmao) (look at this guy|this is you) / B: (stop|delete this|that's actually me)",
    "B: (moving|helping {friend} move) {day}, (you in|can you help)? / A: (what time|if there's pizza|can't, working)",
    "A: (happy birthday|hbd) (man|brother|bro) / B: (appreciate it|thanks man|🙏)",
    "B: (did you get|you get) (your|the) {thing} (fixed|back) / A: (not yet|yeah {money}|still waiting on parts)",
    )

_ex("work_dock",
    "X: (who's got|anyone covering) {shift} {day}? / X: (I can|not me, I'm off|ask {coworker}) / X: ({coworker} said yes|covered)",
    "X: (trailer|truck) {trailer} (is|showed up) (late|early|at door {door}) / X: (on it|who's unloading|tell the yard)",
    "X: (forklift|reach truck|pallet jack) {unit} (is down|won't charge|has a flat) / X: (tagged it|maintenance knows|use {unit} for now)",
    "X: (reminder|heads up) (cycle count|inventory|safety meeting) {day} at {clock} / X: (ok|copy|👍)",
    "X: (who left|someone left) (the|a) {thing} (in the break room|on the dock|at door {door}) / X: (not me|lol|that's {coworker}'s)",
    "X: (OT|overtime) (sign up|sheet) is up for {day} / X: (put me down|how many hours|pass)",
    "X: (pizza|donuts|food) in the break room (from {coworker}|for the inventory crew) / X: (🙏|legend|save me one)",
    "X: (scanner|RF gun) {unit} (keeps|is) (freezing|dropping wifi) / X: (restart it|IT ticket in|grab one from the cage)",
    "X: (count is off|short) on (PO|load) {po} / X: (how many|which SKU|recount before you write it up) / X: ({n} cartons)",
    "X: ({coworker}|anyone) (got a|have a) (charger|lighter|pen) / X: (locker|desk drawer|nope)",
    "X: (snow|storm|ice) (tonight|tomorrow), (check|watch) the (text line|schedule) / X: (we closed last time?|copy)",
    "X: (good job|nice work) (tonight|today) (everyone|team), (dock's|we're) (clean|caught up) / X: (💪|finally|thanks boss)",
    )

_ex("league",
    "X: (game|practice) {day} at {clock} at {field} / X: ({kid} will be there|we're out, birthday party|can someone give {kid} a ride)",
    "X: (snack|team snack) (schedule|list) for {day}: {snackfam} / X: (got it|can we swap with {snackfam}|oranges again lol)",
    "X: (fees|league fees) ({money}) due by {day} / X: (paid|sent|can I pay cash at the game)",
    "X: (great|tough) game today (everyone|team)! / X: ({kid} scored!|so proud|next time)",
    "X: (rain|weather) (check|update): (game is on|game is cancelled|we'll know by {clock}) / X: (thanks coach|ok)",
    "X: (pictures|photos) from (today|the tournament) / X: (love these|who took these|so cute)",
    "X: (anyone|who) found a {kidthing} (after|at) (practice|the game)? / X: (we have it|check lost and found|not us)",
    "X: (trash talk|lol) {team} (is|are) (done|cooked|frauds) / X: (wait till sunday|says you|screenshot this)",
    "X: (trade|waiver) (offer|claim) for {player} / X: (no chance|counter|what do you need)",
    )

_ex("church",
    "X: (rehearsal|practice) moved to {day} at {clock} / X: (thank you|I'll be late|noted)",
    "X: (please pray for|prayers for) {relative}'s (surgery|recovery|family) / X: (praying|🙏|God bless)",
    "X: (potluck|supper) {day}: (sign up|list) for {dish} / X: (I'll bring {dish}|put me down for drinks|we'll bring chairs)",
    "X: (does anyone|who) need a ride {day}? / X: (I could use one|I can drive two|we're fine)",
    "X: (bulletin|announcement): {churchnote} / X: (thanks|good to know|amen)",
    "X: (great|beautiful) (service|singing) today / X: (thank you all|the new hymn was lovely|🙏)",
    "X: (food bank|clothing drive) {day}, (need|looking for) {n} volunteers / X: (count me in|I can do the morning|can't this time)",
    )

_ex("customer",
    "B: (hi|hello) (is this|this is) {shopname}? my {car} is {carproblem} / A: (bring it in|can you come by) {day} (morning|after {clock}) / B: (ok|great thanks|how much roughly)",
    "A: your {car} is ready, (total|it came to) {money2} / B: (thanks|great|can I pick up after {clock}) / A: (we close at 6|sure)",
    "B: (any update|how's it looking) on the {car}? / A: (waiting on|ordered) the {part}, (should be|maybe) {day} / B: (ok thanks|ugh ok)",
    "A: (quote for|estimate for) the {part}: {money2} (parts and labor|installed) / B: (go ahead|let me think|that's more than I thought)",
    "B: (do you|y'all) (do|have) {service}? / A: (yes|we do), ({money2}|depends on the car) / B: (ok I'll come by|can I book {day})",
    "B: (left|dropped) the keys in the (box|night drop) / A: (got them|thanks), we'll (call|text) you",
    "A: (reminder|just a reminder): your {car} is due for {service} / B: (thanks|I'll call to book|already did it)",
    "B: (it's making|still making) that {noise} noise / A: (bring it back|come by {day}), (no charge to look|we'll check it)",
    )

_ex("supplier",
    "B: (order|PO) {po} (shipped|is on the truck), ({n} boxes|ETA {day}) / A: (thanks|got it|any backorders)",
    "A: (need|can you get me) {part} for a {car} / B: (in stock|2 days|have aftermarket) {money2} / A: (send it|aftermarket is fine|I'll wait)",
    "B: (invoice|statement) {po} (attached|is due) {day} / A: (paying today|got it|send me the copy)",
    "B: (driver|truck) (running late|there in {mins}) / A: (ok|we're open till 6|leave it by bay 1)",
    "A: (wrong|damaged) {part} on (the last order|PO {po}) / B: (sorry|I'll send a return label|swap it next delivery)",
    )

_ex("salon",
    "X: can someone (take|cover) my {clock} {day}? / X: (I can|what service|I'm booked solid) / X: (thank you|lifesaver)",
    "X: (we're out of|low on) {product} / X: (ordered|I'll grab some|tell {coworker})",
    "X: (walk-in|new client) asking for {service2} at {clock} / X: (send her to me|I'm free|she can wait 20)",
    "X: (schedule|next week's schedule) is up / X: (why am I on {day}|thanks|can I swap {day})",
    "X: (look at|loved) (this|her) {service2} / X: (obsessed|who did that|so clean)",
    "X: (staff meeting|training) {day} at {clock} / X: (paid?|ugh|I'll be there)",
    )

_ex("guard",
    "X: post {post} (needs|need) coverage {day} {shift2} / X: (I can|not me|try {coworker}) / X: (covered|thanks)",
    "X: (reminder|heads up): (sign|fill out) the (logbook|DAR) every (hour|round) / X: (copy|👍|ok)",
    "X: (gate|camera|radio) at {post} (is|still) (acting up|down|beeping) / X: (call it in|wrote it up|told the client)",
    "X: (pay|paychecks|direct deposit) (is|are) (late|in) {day} / X: (again?|thanks|finally)",
    "X: (uniform|jacket) (order|sizes) due {day} / X: (medium|large|need a new badge too)",
    "X: (who has|anyone have) {post} {day}? (need|want) a swap / X: (what for|I'll take it|nope)",
    )

_ex("kid",
    "B: (hey|mom|ma) (can I|could I) (borrow|have) {money} for (gas|books|lunch) / A: (for what|ok sending|this is the last time) / B: (thank you|love you|🙏)",
    "A: (are you|you) coming for (dinner|Sunday dinner) / B: (yeah|maybe|can't, working) / A: (ok|bring {friend} if you want)",
    "A: (did you|you) (eat|call your aunt|go to class) / B: (yes|yeah|not yet) / A: (ok|good|do it now)",
    "B: (car|my car) (is|is making) (weird|that sound) again / A: (take it to|call) {mechanic} / B: (ok|he's expensive)",
    "A: (proud of you|so proud of you) / B: (lol why|thanks mom|❤️)",
    "A: (happy birthday baby|happy birthday) / B: (thank you|thanks ma|love you)",
    )

_ex("household",
    "B: (hi|hello) {name}, (your|the) {fix} (repair|visit) is (scheduled|confirmed) for {day} between {clock} and {clock} / A: (thank you|great|can it be later)",
    "B: (rent|the rent) (reminder|is due) on the 1st / A: (sent|will do|can I pay on the 3rd)",
    "B: (we will|maintenance will) (shut off|turn off) (water|power) {day} from {clock} / A: (ok|thanks for the notice)",
    "A: (the|my) {fix} is (leaking|broken|not working) again / B: (I'll send someone|we'll come {day}|sorry about that)",
    )

# ---------------------------------------------------------------------------------------------------------------
# Default slot vocabulary, overridden per thread

THREAD_SLOTS = {
    "grocery": ["milk", "eggs", "bread", "coffee", "rice", "tortillas", "chicken", "paper towels", "dish soap",
                "bananas", "cereal", "diapers", "dog food", "onions", "cheese", "butter", "yogurt"],
    "meal": ["tacos", "spaghetti", "chicken and rice", "leftovers", "pizza", "soup", "burgers", "enchiladas", "stir fry"],
    "store": ["the store", "the market", "the corner store"],
    "work": ["work", "the shop", "the job"],
    "bill": ["electric", "water", "phone", "internet", "car insurance", "credit card", "gas"],
    "kid": ["the kids"],
    "kidthing": ["a dentist appointment", "practice", "a field trip form", "picture day", "a project due"],
    "kidplace": ["the park", "the library", "practice"],
    "relative": ["your sister", "my mom", "your brother", "grandma"],
    "fix": ["sink", "dryer", "heater", "garage door", "AC", "toilet", "dishwasher"],
    "pet": ["the dog says hi", "the cat knocked over the plant again", ""],
    "noise": ["clicking", "grinding", "squeaking", "rattling", "humming"],
    "show": ["that cooking show", "the baking one", "the detective show", "the new season"],
    "office": ["the county", "the insurance", "the bank", "the school"],
    "thing": ["charger", "spare key", "umbrella", "tape measure", "ladder", "cooler", "drill"],
    "room": ["garage", "closet", "truck", "kitchen"],
    "plan": ["the beach trip", "the cookout", "Thanksgiving", "the long weekend", "the wedding"],
    "gift": ["a gift card", "a candle set", "a sweater", "flowers"],
    "friend": ["Marcus", "Jen", "Tony"],
    "event": ["the reunion", "the wedding", "the fair"],
    "memory": ["the camping trip when it rained", "when the dog ate the cake", "that summer at the lake"],
    "team": ["the Harbor Owls", "the Ridge Foxes"],
    "player": ["the new kid", "the quarterback", "number 12"],
    "restaurant": ["the diner", "the wing place", "the taco truck"],
    "shift": ["second shift", "the early shift", "nights", "Saturday"],
    "coworker": ["Ray", "Dana", "Luis"],
    "trailer": ["4471", "2210", "8834"],
    "door": ["2", "3", "5", "6"],
    "unit": ["3", "7", "11"],
    "po": ["44817", "45120", "45233"],
    "field": ["the middle school field", "field 3", "the rec center"],
    "snackfam": ["the Lins", "the Okonkwos", "the Bauers"],
    "dish": ["mac and cheese", "a salad", "rolls", "dessert"],
    "churchnote": ["the youth trip deposit is due", "the parking lot is being repaved", "new choir robes arrived"],
    "shopname": ["the shop"],
    "car": ["Civic", "truck", "minivan", "F-150", "Camry", "Altima"],
    "carproblem": ["making a grinding noise when I brake", "not starting", "pulling to the left", "overheating",
                   "shaking at highway speed", "showing a check engine light"],
    "money2": lambda r: f"${r.randrange(60, 900)}.{r.randrange(0, 99):02d}",
    "part": ["brake pads", "rotors", "alternator", "starter", "water pump", "battery", "tires", "serpentine belt",
             "radiator hose", "O2 sensor"],
    "service": ["an oil change", "tire rotation", "an alignment", "a state inspection", "brakes"],
    "product": ["foils", "developer", "gloves", "shampoo", "toner"],
    "service2": ["balayage", "a fade", "box braids", "a silk press", "a trim", "lashes"],
    "post": ["1", "2", "the gate house", "east gate"],
    "shift2": ["nights", "days", "the 6 to 2", "overnight"],
    "mechanic": ["the shop on Calder Mill"],
    "name": ["there"],
    "mum_name": ["ma", "mamá"],
    "food_es": ["pozole", "tamales", "arroz con pollo", "mole", "sopa de fideo", "enchiladas verdes"],
    "bill_es": ["la cuenta de la luz", "el recibo del agua", "la carta del seguro"],
    "show_es": ["la novela", "el programa de cocina", "la misa en la tele"],
}


# Habitual phrasing: each thread picks one variant of each phrase once, so two threads that share a template still say it
# their own way. A variant of None keeps the phrase as written.
DIALECT = [
    ("is ready", ["is ready", "is all set", "is done", "is good to go", "is finished"]),
    ("it came to", ["it came to", "total is", "comes out to", "you're at"]),
    ("left the keys in", ["left the keys in", "keys are in", "put the key in", "dropped my keys in"]),
    ("the night drop", ["the night drop", "the drop slot", "the key box", "the mail slot"]),
    ("parts and labor", ["parts and labor", "all in", "out the door", "with labor"]),
    ("just a reminder", ["just a reminder", "friendly reminder", "heads up", "reminder from us"]),
    ("is due for", ["is due for", "needs", "is coming up on", "is about ready for"]),
    ("asking for", ["asking for", "wants", "looking for", "here for"]),
    ("are you around", ["are you around", "you home", "you free", "anyone around"]),
    ("I owe you", ["I owe you", "still owe you", "gotta pay you back", "owe ya"]),
    ("for the food", ["for the food", "for dinner", "for the wings", "for lunch"]),
    ("could I borrow", ["could I borrow", "can I get", "any way I can borrow", "can you spot me"]),
    ("bring it back", ["bring it back", "return it", "give it back", "don't lose it"]),
    ("called about", ["called about", "asked about", "brought up", "keeps asking about"]),
    ("the game", ["the game", "the match", "last night's game", "that game"]),
    ("that sound", ["that sound", "the noise", "the weird noise", "that rattle"]),
    ("this is", ["this is", "it's", "hey it's", "hi, this is"]),
    ("depends on", ["depends on", "it depends on", "varies by", "comes down to"]),
    ("did you see", ["did you see", "you see", "saw", "peep"]),
    ("can you", ["can you", "could you", "can u", "would you"]),
    ("on my way", ["leaving now", "heading out", "omw shortly", "out the door"]),
    ("what time", ["what time", "when", "what hour", "how early"]),
    ("I'll be there", ["I'll be there", "count me in", "see you there", "we'll come"]),
    ("thank you", ["thank you", "thanks so much", "appreciate it", "thx"]),
]


def dialect(rng: random.Random):
    choice = [(a, rng.choice(v)) for a, v in DIALECT]

    def apply(text: str) -> str:
        for a, b in choice:
            if b != a:
                text = re.sub(re.escape(a), b, text, flags=re.I)
        return text
    return apply


# ---------------------------------------------------------------------------------------------------------------
# A thread and its generation


@dataclass
class Thread:
    """One conversation: ``members`` are person keys (not the owner); ``kind`` names the bank; ``voices`` maps "A"
    (the owner), and each member key, to a voice name. ``rate`` is exchanges per week; ``hours`` the usual window."""
    key: str
    app: str
    members: list[str]
    kind: str
    rate: float
    start: dt.date
    end: dt.date
    voices: dict
    slots: dict = field(default_factory=dict)
    hours: tuple = (8, 22)
    name: str | None = None
    owner_opens: float = 0.5
    seed: int = 0


def make_lines(th: Thread, rng: random.Random, to_utc, blocked) -> list[tuple]:
    """The thread's lines as ``(utc time, sender, text, "Intact", None)``; ``to_utc`` maps a local datetime to the
    naive UTC instant; ``blocked(utc)`` says a time is not allowed (a phone off, a planted night)."""
    slots = dict(THREAD_SLOTS)
    slots.update(th.slots)
    bank = BANK[th.kind]
    days = (th.end - th.start).days + 1
    n = max(1, int(round(days / 7 * th.rate)))
    lines = []
    say = dialect(random.Random(rng.random()))
    for _ in range(n):
        day = th.start + dt.timedelta(days=rng.randrange(days))
        h0, h1 = th.hours
        t = dt.datetime.combine(day, dt.time(rng.randrange(h0, max(h0 + 1, h1)), rng.randrange(60), rng.randrange(60)))
        ex = rng.choice(bank)
        owner_is_a = rng.random() < th.owner_opens
        for role, tmpl in ex:
            if role == "A":
                who = "owner" if owner_is_a else rng.choice(th.members)
            elif role == "B":
                who = rng.choice(th.members) if owner_is_a else "owner"
            else:  # any member of a group, the owner included
                who = rng.choice(["owner"] + th.members)
            voice = VOICES[th.voices.get("A" if who == "owner" else who, th.voices.get("*", "neat"))]
            text = _fresh(lambda: "\n".join(voice.apply(say(expand(tmpl, rng, slots)), rng)), th.key, rng)
            if not text:
                continue
            for part in text.split("\n"):
                utc = to_utc(t)
                if not blocked(utc):
                    lines.append((utc, who, part, "Intact", None))
                t += dt.timedelta(seconds=rng.randrange(8, 90))
            # an answer comes in seconds, minutes, or the next morning
            r = rng.random()
            t += dt.timedelta(minutes=rng.randrange(0, 4)) if r < 0.6 else (
                dt.timedelta(minutes=rng.randrange(5, 90)) if r < 0.93 else dt.timedelta(hours=rng.randrange(8, 14)))
    lines.sort(key=lambda x: x[0])
    return lines


# Six-word runs already said in another conversation of the case being built: a line that would repeat one is drawn
# again, then given a filler word, so no phrase of six words or more is shared by two conversations. Reset per build.
REGISTRY: dict[str, str] = {}
FILLERS = ["like", "honestly", "tho", "anyway", "ok so", "also", "btw", "well", "um", "so"]


def reset_registry() -> None:
    REGISTRY.clear()


def _fresh(make, owner: str, rng: random.Random) -> str:
    text = ""
    for attempt in range(12):
        text = make() if attempt < 6 or not text else _fill(text, rng)
        if not any(REGISTRY.get(g, owner) != owner for g in six_grams(text)):
            break
    else:
        return ""
    for g in six_grams(text):
        REGISTRY.setdefault(g, owner)
    return text


def _fill(text: str, rng: random.Random) -> str:
    words = text.split(" ")
    if len(words) < 4:
        return text
    k = rng.randrange(1, len(words) - 1)
    return " ".join(words[:k] + [rng.choice(FILLERS)] + words[k:])


def six_grams(text: str) -> set[str]:
    words = re.findall(r"[a-záéíóúñü']+", text.lower())
    return {" ".join(words[i:i + 6]) for i in range(len(words) - 5)}


# ---------------------------------------------------------------------------------------------------------------
# Notifications and one-off texts


def otp(rng: random.Random, service: str) -> str:
    code = f"{rng.randrange(100000, 999999)}"
    return expand(f"({service}:|) (Your|Use) (verification|security|login) code (is|:) {code}. "
                  f"(It expires in {{mins}} minutes.|Do not share it with anyone.|Don't share this code.)", rng, {})


def delivery(rng: random.Random, store: str) -> str:
    return expand(f"(Your|Good news! Your) {store} (order|package) (is out for delivery|was delivered|has shipped|"
                  f"will arrive {{day}})(.| - track at {store.lower().replace(' ', '')}.example.com)", rng, {})


def appointment(rng: random.Random, office: str) -> str:
    return expand(f"(Reminder|Hi): (you have|your) (an appointment|a visit) (at|with) {office} (on|this) {{day}} "
                  f"at {{clock}}. (Reply C to confirm.|Reply Y to confirm or call to reschedule.|See you then!)", rng, {})


def spam(rng: random.Random) -> str:
    return expand(rng.choice([
        "(USPS|Parcel notice|Delivery update): your package (could not be delivered|is on hold). "
        "(Confirm your address|Update details) at parcel-help.example.net",
        "(Congrats|Congratulations)! You('ve| have) been (selected|chosen) for a {money} (gift card|reward). Claim at rewards.example.org",
        "(Final notice|URGENT): your car warranty (is about to expire|has expired). (Reply YES|Call now) to renew",
        "(Hi|Hello), is this (Jordan|Sam|Chris)? (Sorry wrong number|Are we still on for the viewing)",
        "(Your|Account alert: your) (toll|E-toll) account (has an unpaid balance|is past due). Pay at tolls-pay.example.com",
        "(Low rates|Pre-approved)! (Get|Borrow) up to $5,000 (today|in 24 hours). Reply STOP to opt out",
    ]), rng, {})
