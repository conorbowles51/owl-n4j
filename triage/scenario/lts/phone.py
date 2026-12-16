"""An unencrypted iTunes-style backup of an iPhone: Manifest.db, plists and the hashed files."""
import datetime as dt
import hashlib
import plistlib
import sqlite3

from .clock import apple
from .marker import MARK, apply

UDID = "00008110-001A2C3E4F50201E"
BACKUP = f"Users/Danny/AppData/Roaming/Apple Computer/MobileSync/Backup/{UDID}"
WA = "AppDomainGroup-group.net.whatsapp.WhatsApp.shared"
OWN = "+13045550142"


def database(script, rows=(), then=()):
    """A SQLite file as bytes. rows: (table, {column: value}). then: statements run at the end."""
    db = sqlite3.connect(":memory:")
    db.executescript("PRAGMA page_size=4096; PRAGMA secure_delete=OFF;" + script
                     + f"CREATE TABLE IF NOT EXISTS set_note(note TEXT); INSERT INTO set_note VALUES('{MARK}');")
    for table, row in rows:
        cols = ", ".join(row)
        db.execute(f"INSERT INTO {table}({cols}) VALUES({', '.join('?' * len(row))})", tuple(row.values()))
    for sql in then:
        db.execute(sql)
    db.commit()
    data = db.serialize()
    db.close()
    return bytes(data)


def plist(obj):
    return plistlib.dumps({**obj, "Set Note": MARK}, fmt=plistlib.FMT_BINARY)


class Backup:
    def __init__(self, made):
        self.made, self.files = made, []

    def add(self, domain, rel, data, when, cls="noise", item=None):
        """Returns the path the file has on the laptop, where its name is a hash."""
        data = apply(rel.rsplit("/", 1)[-1], data)
        fid = hashlib.sha1(f"{domain}-{rel}".encode()).hexdigest()
        self.files.append((fid, domain, rel, data, when, cls, item))
        return f"{BACKUP}/{fid[:2]}/{fid}"

    def write(self, stage):
        rows, seen = [], set()
        for fid, domain, rel, data, when, *_ in sorted(self.files):
            parts = rel.split("/")
            for i in range(len(parts)):                        # folders have their own rows
                d = "/".join(parts[:i])
                if (domain, d) not in seen:
                    seen.add((domain, d))
                    rows.append(("Files", {"fileID": hashlib.sha1(f"{domain}-{d}".encode()).hexdigest(), "domain": domain,
                                           "relativePath": d, "flags": 2, "file": self._meta(d, 0, when, 0o40755)}))
            rows.append(("Files", {"fileID": fid, "domain": domain, "relativePath": rel, "flags": 1,
                                   "file": self._meta(rel, len(data), when, 0o100644)}))
        manifest = database("CREATE TABLE Files (fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB);"
                            "CREATE INDEX FilesDomainIdx ON Files(domain); CREATE INDEX FilesRelativePathIdx ON Files(relativePath);"
                            "CREATE INDEX FilesFlagsIdx ON Files(flags);"
                            "CREATE TABLE Properties (key TEXT PRIMARY KEY, value BLOB);", rows)
        t = self.made
        naive = t.replace(tzinfo=None)
        device = {"Device Name": "Danny's iPhone", "Display Name": "Danny's iPhone", "Product Type": "iPhone14,5",
                  "Product Version": "17.5.1", "Serial Number": "LTS2025SYN", "Phone Number": "+1 (304) 555-0142",
                  "Unique Identifier": UDID, "Target Identifier": UDID, "Target Type": "Device", "Build Version": "21F90",
                  "Last Backup Date": naive, "GUID": "4C5453594E544845544943323032350A", "Installed Applications": ["net.whatsapp.WhatsApp"]}
        base = [("Manifest.db", manifest),
                ("Info.plist", plistlib.dumps({**device, "Set Note": MARK})),
                ("Status.plist", plist({"IsFullBackup": True, "Version": "3.3", "BackupState": "new", "Date": naive,
                                        "SnapshotState": "finished", "UUID": "4C545359-4E54-4845-5449-433230323530"})),
                ("Manifest.plist", plist({"IsEncrypted": False, "Version": "10.0", "Date": naive, "SystemDomainsVersion": "24.0",
                                          "WasPasscodeSet": True, "Lockdown": {"DeviceName": "Danny's iPhone", "ProductType": "iPhone14,5",
                                                                               "ProductVersion": "17.5.1", "UniqueDeviceID": UDID},
                                          "Applications": {"net.whatsapp.WhatsApp": {"CFBundleVersion": "24.11.80"}}}))]
        for name, data in base:
            stage.add("laptop", f"{BACKUP}/{name}", data, t, cls="noise")
        for fid, _, _, data, when, cls, item in self.files:
            stage.add("laptop", f"{BACKUP}/{fid[:2]}/{fid}", data, t, when, cls=cls, item=item)

    @staticmethod
    def _meta(rel, size, when, mode):
        u, s = plistlib.UID, int(when.timestamp())
        return plistlib.dumps({
            "$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": u(1)},
            "$objects": ["$null",
                         {"$class": u(3), "RelativePath": u(2), "Size": size, "Birth": s, "LastModified": s, "LastStatusChange": s,
                          "Mode": mode, "GroupID": 501, "UserID": 501, "InodeNumber": 100000 + size % 89999, "ProtectionClass": 3, "Flags": 0},
                         rel, {"$classname": "MBFile", "$classes": ["MBFile", "NSObject"]}]}, fmt=plistlib.FMT_BINARY)


def guid(*key):
    h = hashlib.md5(repr(key).encode()).hexdigest().upper()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


SMS = """
CREATE TABLE message (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT UNIQUE NOT NULL, text TEXT, handle_id INTEGER DEFAULT 0,
 subject TEXT, attributedBody BLOB, service TEXT, account TEXT, date INTEGER, date_read INTEGER DEFAULT 0, date_delivered INTEGER DEFAULT 0,
 is_delivered INTEGER DEFAULT 0, is_from_me INTEGER DEFAULT 0, is_read INTEGER DEFAULT 0, is_sent INTEGER DEFAULT 0,
 cache_has_attachments INTEGER DEFAULT 0, item_type INTEGER DEFAULT 0, associated_message_guid TEXT, associated_message_type INTEGER DEFAULT 0,
 balloon_bundle_id TEXT, payload_data BLOB, message_summary_info BLOB, destination_caller_id TEXT, thread_originator_guid TEXT,
 date_retracted INTEGER DEFAULT 0, date_edited INTEGER DEFAULT 0);
CREATE TABLE handle (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL, country TEXT, service TEXT NOT NULL, uncanonicalized_id TEXT);
CREATE TABLE chat (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT UNIQUE NOT NULL, style INTEGER, state INTEGER, account_id TEXT,
 chat_identifier TEXT, service_name TEXT, room_name TEXT, account_login TEXT, display_name TEXT, group_id TEXT);
CREATE TABLE attachment (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT UNIQUE NOT NULL, created_date INTEGER DEFAULT 0, filename TEXT,
 uti TEXT, mime_type TEXT, transfer_name TEXT, total_bytes INTEGER DEFAULT 0);
CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER, message_date INTEGER DEFAULT 0, PRIMARY KEY (chat_id, message_id));
CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER, UNIQUE(chat_id, handle_id));
CREATE TABLE message_attachment_join (message_id INTEGER, attachment_id INTEGER, UNIQUE(message_id, attachment_id));
CREATE TABLE chat_recoverable_message_join (chat_id INTEGER, message_id INTEGER, delete_date INTEGER, ck_sync_state INTEGER DEFAULT 0,
 PRIMARY KEY (chat_id, message_id));
"""


def sms_db(threads):
    """threads: [{"number", "messages": [(when, me, text, deleted_at or None)]}]. A deleted message sits where iOS 16
    and later put it: out of the conversation, in the table behind "Recently Deleted"."""
    rows, flat = [], []
    for i, th in enumerate(threads, 1):
        rows.append(("handle", {"ROWID": i, "id": th["number"], "country": "us", "service": "SMS"}))
        rows.append(("chat", {"ROWID": i, "guid": f"SMS;-;{th['number']}", "style": 45, "state": 3, "chat_identifier": th["number"],
                              "service_name": "SMS", "account_login": f"P:{OWN}"}))
        rows.append(("chat_handle_join", {"chat_id": i, "handle_id": i}))
        flat += [(m[0], i, m) for m in th["messages"]]
    for n, (when, i, (_, me, text, gone)) in enumerate(sorted(flat, key=lambda x: (x[0], x[1])), 1):
        ns = apple(when) * 10 ** 9
        rows.append(("message", {"ROWID": n, "guid": guid(n, when, text), "text": text, "handle_id": i, "service": "SMS", "account": f"P:{OWN}",
                                 "date": ns, "date_read": 0 if me else ns + 60 * 10 ** 9, "date_delivered": ns if me else 0, "is_delivered": 1,
                                 "is_from_me": int(me), "is_read": int(not me), "is_sent": int(me), "destination_caller_id": OWN}))
        if gone:
            rows.append(("chat_recoverable_message_join", {"chat_id": i, "message_id": n, "delete_date": apple(gone) * 10 ** 9}))
        else:
            rows.append(("chat_message_join", {"chat_id": i, "message_id": n, "message_date": ns}))
    return database(SMS, rows)


CALLS = """
CREATE TABLE ZCALLRECORD (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZANSWERED INTEGER, ZCALL_CATEGORY INTEGER, ZCALLTYPE INTEGER,
 ZDISCONNECTED_CAUSE INTEGER, ZFACE_TIME_DATA BLOB, ZHANDLE_TYPE INTEGER, ZNUMBER_AVAILABILITY INTEGER, ZORIGINATED INTEGER, ZREAD INTEGER,
 ZDATE TIMESTAMP, ZDURATION FLOAT, ZADDRESS VARCHAR, ZISO_COUNTRY_CODE VARCHAR, ZLOCATION VARCHAR, ZNAME VARCHAR,
 ZSERVICE_PROVIDER VARCHAR, ZUNIQUE_ID VARCHAR, ZJUNKCONFIDENCE INTEGER, ZVERIFICATIONSTATUS INTEGER, ZWASEMERGENCYCALL INTEGER);
"""


def calls_db(calls):
    """calls: (when, number, name, outgoing, answered, seconds)."""
    return database(CALLS, [("ZCALLRECORD", {
        "Z_PK": n, "Z_ENT": 2, "Z_OPT": 1, "ZANSWERED": int(ans), "ZCALL_CATEGORY": 1, "ZCALLTYPE": 1, "ZORIGINATED": int(out), "ZREAD": 1,
        "ZDATE": apple(when), "ZDURATION": float(sec), "ZADDRESS": num, "ZISO_COUNTRY_CODE": "us", "ZLOCATION": "", "ZNAME": name,
        "ZSERVICE_PROVIDER": "com.apple.Telephony", "ZUNIQUE_ID": guid(n, when, num)})
        for n, (when, num, name, out, ans, sec) in enumerate(sorted(calls), 1)])


CONTACTS = """
CREATE TABLE ABPerson (ROWID INTEGER PRIMARY KEY, First TEXT, Last TEXT, Middle TEXT, Organization TEXT, Note TEXT, Birthday TEXT,
 CreationDate INTEGER, ModificationDate INTEGER, StoreID INTEGER DEFAULT 0, Department TEXT, JobTitle TEXT, Nickname TEXT,
 Prefix TEXT, Suffix TEXT, DisplayName TEXT, FirstPhonetic TEXT, MiddlePhonetic TEXT, LastPhonetic TEXT);
CREATE TABLE ABMultiValue (UID INTEGER PRIMARY KEY, record_id INTEGER, property INTEGER, identifier INTEGER, label INTEGER, value TEXT, guid TEXT);
CREATE TABLE ABMultiValueLabel (value TEXT); CREATE TABLE ABMultiValueEntry (parent_id INTEGER, key INTEGER, value TEXT);
CREATE TABLE ABMultiValueEntryKey (value TEXT); CREATE TABLE ABStore (ROWID INTEGER PRIMARY KEY, Name TEXT, MeIdentifier INTEGER, AccountID INTEGER, Type INTEGER);
CREATE TABLE ABGroup (ROWID INTEGER PRIMARY KEY, Name TEXT); CREATE TABLE ABGroupMembers (UID INTEGER PRIMARY KEY, group_id INTEGER, member_type INTEGER, member_id INTEGER);
INSERT INTO ABMultiValueLabel VALUES('_$!<Mobile>!$_'); INSERT INTO ABStore(ROWID, Name) VALUES(0,'Local');
"""


CONTACT_IMAGES = """
CREATE TABLE ABThumbnailImage (ROWID INTEGER PRIMARY KEY, record_id INTEGER, format INTEGER, derived_from_format INTEGER, data BLOB);
CREATE TABLE ABFullSizeImage (ROWID INTEGER PRIMARY KEY, record_id INTEGER, crop_x INTEGER, crop_y INTEGER, crop_width INTEGER, data BLOB);
"""


def contacts_db(people, when):
    rows = []
    for n, (first, last, org, number) in enumerate(people, 1):
        rows.append(("ABPerson", {"ROWID": n, "First": first, "Last": last, "Organization": org, "CreationDate": apple(when), "ModificationDate": apple(when)}))
        rows.append(("ABMultiValue", {"UID": n, "record_id": n, "property": 3, "identifier": 0, "label": 1, "value": number, "guid": guid(n, number)}))
    return database(CONTACTS, rows)


WHATSAPP = """
CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZARCHIVED INTEGER, ZHIDDEN INTEGER, ZMESSAGECOUNTER INTEGER,
 ZREMOVED INTEGER, ZSESSIONTYPE INTEGER, ZUNREADCOUNT INTEGER, ZGROUPINFO INTEGER, ZLASTMESSAGE INTEGER, ZLASTMESSAGEDATE TIMESTAMP,
 ZCONTACTJID VARCHAR, ZPARTNERNAME VARCHAR, ZLASTMESSAGETEXT VARCHAR, ZCONTACTIDENTIFIER VARCHAR);
CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZDATAITEMVERSION INTEGER, ZDOCID INTEGER, ZFLAGS INTEGER,
 ZGROUPEVENTTYPE INTEGER, ZISFROMME INTEGER, ZMESSAGEERRORSTATUS INTEGER, ZMESSAGESTATUS INTEGER, ZMESSAGETYPE INTEGER, ZSORT INTEGER,
 ZSTARRED INTEGER, ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER, ZMEDIAITEM INTEGER, ZMESSAGEINFO INTEGER, ZPARENTMESSAGE INTEGER,
 ZMESSAGEDATE TIMESTAMP, ZSENTDATE TIMESTAMP, ZFROMJID VARCHAR, ZMEDIASECTIONID VARCHAR, ZPHASH VARCHAR, ZPUSHNAME VARCHAR,
 ZSTANZAID VARCHAR, ZTEXT VARCHAR, ZTOJID VARCHAR);
CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZFILESIZE INTEGER, ZMEDIAORIGIN INTEGER, ZMOVIEDURATION INTEGER,
 ZMESSAGE INTEGER, ZASPECTRATIO FLOAT, ZLATITUDE FLOAT, ZLONGITUDE FLOAT, ZMEDIAURLDATE TIMESTAMP, ZAUTHORNAME VARCHAR, ZMEDIALOCALPATH VARCHAR,
 ZMEDIAURL VARCHAR, ZTHUMBNAILLOCALPATH VARCHAR, ZTITLE VARCHAR, ZVCARDNAME VARCHAR, ZVCARDSTRING VARCHAR, ZXMPPTHUMBPATH VARCHAR, ZMETADATA BLOB);
CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZCONTACTABID INTEGER, ZISACTIVE INTEGER, ZISADMIN INTEGER,
 ZCHATSESSION INTEGER, ZCONTACTIDENTIFIER VARCHAR, ZCONTACTNAME VARCHAR, ZFIRSTNAME VARCHAR, ZMEMBERJID VARCHAR);
CREATE TABLE ZWAGROUPINFO (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZCHATSESSION INTEGER, ZCREATIONDATE TIMESTAMP, ZCREATORJID VARCHAR, ZOWNERJID VARCHAR);
CREATE TABLE ZWAMESSAGEINFO (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZMESSAGE INTEGER, ZRECEIPTINFO BLOB);
CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZJID VARCHAR, ZPUSHNAME VARCHAR);
"""


def jid(number):
    return number.lstrip("+") + "@s.whatsapp.net"


def whatsapp(chats, backup):
    """chats: [{"name", "group": bool, "members": {name: number}, "messages": [(when, sender, text, media or None)]}]
    media: {"ext", "data", "seconds", "cls", "item"}. Sender "Danny" is the phone's owner.
    Returns the database and {item: path of its media file on the laptop}."""
    rows, flat, member_pk, paths = [], [], {}, {}
    for c, chat in enumerate(chats, 1):
        last = max(m[0] for m in chat["messages"])
        own = f"1304555{c:04d}-{apple(last)}@g.us" if chat["group"] else jid(next(iter(chat["members"].values())))
        rows.append(("ZWACHATSESSION", {"Z_PK": c, "Z_ENT": 4, "Z_OPT": 1, "ZARCHIVED": 0, "ZHIDDEN": 0, "ZREMOVED": 0, "ZMESSAGECOUNTER": len(chat["messages"]),
                                        "ZSESSIONTYPE": int(chat["group"]), "ZUNREADCOUNT": 0, "ZLASTMESSAGEDATE": apple(last), "ZCONTACTJID": own, "ZPARTNERNAME": chat["name"]}))
        if chat["group"]:
            rows.append(("ZWAGROUPINFO", {"Z_PK": c, "ZCHATSESSION": c, "ZCREATIONDATE": apple(min(m[0] for m in chat["messages"])), "ZCREATORJID": jid(OWN)}))
            for name, number in chat["members"].items():
                member_pk[c, name] = len(member_pk) + 1
                rows.append(("ZWAGROUPMEMBER", {"Z_PK": member_pk[c, name], "ZISACTIVE": 1, "ZCHATSESSION": c, "ZCONTACTNAME": name,
                                                "ZFIRSTNAME": name.split()[0], "ZMEMBERJID": jid(number)}))
        flat += [(m[0], c, own, chat, m) for m in chat["messages"]]
    for n, (when, c, own, chat, (_, sender, text, media)) in enumerate(sorted(flat, key=lambda x: (x[0], x[1])), 1):
        me, kind, item_pk = sender == "Danny", 0, None
        if media:
            kind = {"jpg": 1, "png": 1, "mp4": 2, "opus": 3, "pdf": 8}[media["ext"]]
            name = guid("media", n, when).lower()
            local_path = f"Media/{own}/{name[0]}/{name[1]}/{name}.{media['ext']}"
            path = backup.add(WA, f"Message/{local_path}", media["data"], when, media.get("cls", "noise"), media.get("item"))
            if media.get("item"):
                paths[media["item"]] = path
            item_pk = n
            rows.append(("ZWAMEDIAITEM", {"Z_PK": n, "ZFILESIZE": len(media["data"]), "ZMOVIEDURATION": media.get("seconds", 0), "ZMESSAGE": n,
                                          "ZMEDIAURLDATE": apple(when), "ZMEDIALOCALPATH": local_path, "ZTITLE": text}))
        rows.append(("ZWAMESSAGE", {"Z_PK": n, "Z_ENT": 9, "Z_OPT": 1, "ZGROUPEVENTTYPE": 0, "ZISFROMME": int(me), "ZMESSAGESTATUS": 8 if me else 0,
                                    "ZMESSAGETYPE": kind, "ZSORT": n, "ZSTARRED": 0, "ZCHATSESSION": c,
                                    "ZGROUPMEMBER": member_pk.get((c, sender)), "ZMEDIAITEM": item_pk, "ZMESSAGEDATE": apple(when), "ZSENTDATE": apple(when),
                                    "ZFROMJID": None if me else own, "ZTOJID": own if me else None, "ZPUSHNAME": None if me else sender,
                                    "ZSTANZAID": guid("wa", n, when).replace("-", "")[:20], "ZTEXT": None if media else text}))
    return database(WHATSAPP, rows), paths
