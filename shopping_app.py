#!/usr/bin/env python3
"""Family shopping list: one small self-hosted web app, no framework and no database.

  page    shopping_www/index.html   (read on every request, so edits show at once)
  data    shopping_data.json        (atomic writes, daily copy in shopping_backups/)
  config  shopping_config.json      (made from config.example.json on the first run)
  PINs    shopping_auth.json        (hashed; Face ID keys; forgotten PIN: shopping_app.py --reset-pin NAME)
  recipes shopping_recipe.py        (reads a recipe photo on this Mac; photos are not kept)
  photos  shopping_photos/          (menu photos; removed ones go to removed/)

Item stages: requested (on the list) -> in the basket ("bought") -> purchased ("ordered").
The phones send small operations (add/edit/tick/order/del/clear), each with its own id, so
anything queued without signal can be sent again safely.
"""
import hashlib, hmac, json, os, re, secrets, shutil, ssl, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.dirname(os.path.abspath(__file__))
WWW = f"{HOME}/shopping_www"
DATA = f"{HOME}/shopping_data.json"
BACKUPS = f"{HOME}/shopping_backups"
PHOTOS = f"{HOME}/shopping_photos"
if not os.path.exists(f"{HOME}/shopping_config.json"):
    shutil.copy(f"{HOME}/config.example.json", f"{HOME}/shopping_config.json")
CFG = json.load(open(f"{HOME}/shopping_config.json"))
CFG["prefix"] = CFG.get("prefix", "").rstrip("/")
CAN_READ_RECIPES = sys.platform == "darwin"     # recipe photos are read by macOS Vision
PEOPLE = [p["name"] for p in CFG["people"]]
LOCK = threading.Lock()
READING = threading.Lock()
STATIC = {"/icon-180.png": "image/png", "/icon-512.png": "image/png", "/zbar.js": "text/javascript"}


def load():
    try:
        with open(DATA) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"items": {}, "hist": {}, "done": []}


STATE = load()
for _k in ("lists", "meals", "menus", "codes", "aisles"):
    STATE.setdefault(_k, {})
REV = [int(time.time() * 1000)]


def save():
    os.makedirs(BACKUPS, exist_ok=True)
    day = f"{BACKUPS}/shopping-{time.strftime('%F')}.json"
    if os.path.exists(DATA) and not os.path.exists(day):
        shutil.copy(DATA, day)
        for old in sorted(f for f in os.listdir(BACKUPS) if f.startswith("shopping-"))[:-14]:
            os.remove(f"{BACKUPS}/{old}")
    tmp = DATA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(STATE, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, DATA)


def text(v, n):
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def prio(v):
    return v if v in (1, 2, 3) else 2


def list_ok(l):
    return l == "home" or l in STATE["lists"] or (l.startswith("p:") and l[2:] in PEOPLE)


AUTH = f"{HOME}/shopping_auth.json"
CHAL, TRIES = {}, {}                       # open Face ID challenges; wrong PIN counts


def auth_load():
    try:
        return json.load(open(AUTH))
    except FileNotFoundError:
        return {}


def auth_save(a):
    fd = os.open(AUTH + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(a, f, indent=1)
    os.replace(AUTH + ".tmp", AUTH)


def sha(s):
    return hashlib.sha256(str(s or "").encode()).hexdigest()


def pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200000).hex()


def signed_in(a, who, t):
    """True when this person has no PIN yet, or the phone holds one of their sign-ins."""
    return who not in a or sha(t) in a[who]["tokens"]


def new_token(p):
    t = secrets.token_urlsafe(32)
    p["tokens"] = (p["tokens"] + [sha(t)])[-12:]
    return t


def auth(d):
    """PIN and Face ID sign-in for the phones. Called with LOCK held."""
    import shopping_webauthn as W
    a, who, do, now = auth_load(), d.get("who"), d.get("do"), time.time()
    for k in [k for k, v in CHAL.items() if v[1] < now]:
        del CHAL[k]
    if do == "challenge":
        k = secrets.token_hex(8)
        if len(CHAL) < 500:
            CHAL[k] = (secrets.token_bytes(32), now + 600)
        return {"id": k, "challenge": W.b64u_enc(CHAL[k][0])} if k in CHAL else {"error": "Please try again."}
    if who not in PEOPLE:
        return {"error": "Unknown name."}
    if do == "set":
        pin = str(d.get("pin") or "")
        if not re.fullmatch(r"\d{4,6}", pin):
            return {"error": "Use 4 to 6 digits."}
        if not signed_in(a, who, d.get("t")):
            return {"error": f"{who} already has a PIN."}
        salt = secrets.token_hex(16)
        a[who] = {"salt": salt, "hash": pin_hash(pin, salt), "tokens": [], "face": a.get(who, {}).get("face", [])}
        t = new_token(a[who])               # a changed PIN signs the person's other phones out
        auth_save(a)
        return {"t": t}
    if who not in a:
        return {"error": f"{who} has no PIN yet."}
    p = a[who]
    if do == "pin":
        n, until = TRIES.get(who, (0, 0))
        if until > now:
            return {"error": f"Too many wrong tries. Wait {int((until - now) // 60) + 1} min."}
        if not hmac.compare_digest(pin_hash(str(d.get("pin") or ""), p["salt"]), p["hash"]):
            n += 1
            TRIES[who] = (0, now + 300) if n >= 5 else (n, 0)
            return {"error": "That PIN is not right."}
        TRIES.pop(who, None)
        t = new_token(p)
        auth_save(a)
        return {"t": t}
    ch = CHAL.pop(str(d.get("cid")), (None, 0))[0]
    if ch is None:
        return {"error": "That took too long. Please try again."}
    try:
        if do == "face-add" and signed_in(a, who, d.get("t")):
            c = W.verify_registration(d["clientDataJSON"], d["attestationObject"], ch)
            p["face"] = ([x for x in p["face"] if x["id"] != c["id"]] + [c])[-8:]
            auth_save(a)
            return {"id": c["id"]}
        if do == "face":
            c = next((x for x in p["face"] if x["id"] == d.get("id")), None)
            if not c:
                return {"error": "Face ID is not set up here any more.", "reset": True}
            c["count"] = W.verify_assertion(c, d["clientDataJSON"], d["authenticatorData"], d["signature"], ch)
            t = new_token(p)
            auth_save(a)
            return {"t": t}
    except Exception as e:
        print("face id", repr(e)[:200], flush=True)
    return {"error": "Face ID did not work."}


def remover(it):
    """Who may remove an item: the owner of a personal list, or on Home whoever requested it."""
    l = it.get("list") or "home"
    if l == "home":
        return it["by"]
    return l[2:] if l.startswith("p:") else STATE["lists"].get(l, {}).get("owner", it["by"])


def drop_photo(pid):
    os.makedirs(f"{PHOTOS}/removed", exist_ok=True)
    if re.fullmatch(r"[0-9a-f]{24}", pid) and os.path.exists(f"{PHOTOS}/{pid}.jpg"):
        os.replace(f"{PHOTOS}/{pid}.jpg", f"{PHOTOS}/removed/{pid}.jpg")


def apply_more(o, kind, iid, by, now):
    """Lists, takeaway orders (which become the journal once ordered) and menus."""
    lists, meals, menus = STATE["lists"], STATE["meals"], STATE["menus"]
    name = text(o.get("name"), 60)
    if kind == "newlist":
        if name and iid and iid not in lists and o.get("owner") in PEOPLE and len(lists) < 200:
            lists[iid] = {"name": name, "owner": o["owner"], "at": now}
    elif kind == "aisle":      # the family moved a product to another aisle; remembered by name
        key = text(o.get("name"), 80).lower()
        if key and re.fullmatch(r"[a-z]{2,12}", str(o.get("aisle"))) and len(STATE["aisles"]) < 2000:
            STATE["aisles"][key] = o["aisle"]
    elif kind == "dellist":
        if lists.get(iid, {}).get("owner") == by and lists.pop(iid, None):
            for i in [i for i, it in STATE["items"].items() if it.get("list") == iid]:
                del STATE["items"][i]
    elif kind == "meal":
        if name and iid and iid not in meals:
            meals[iid] = {"place": name, "by": by, "at": now, "ordered": None, "lines": {}}
    elif kind == "menu":
        if name and iid and iid not in menus and len(menus) < 200:
            menus[iid] = {"name": name, "by": by, "at": now, "photos": []}
    elif kind == "delmenu":
        for p in (menus.pop(iid, None) or {}).get("photos", []):
            drop_photo(p)
    elif kind == "delphoto" and iid in menus and o.get("pid") in menus[iid]["photos"]:
        menus[iid]["photos"].remove(o["pid"])
        drop_photo(o["pid"])
    elif iid in meals:
        m = meals[iid]
        lid = text(o.get("lid"), 40)
        if kind == "line":
            what, who = text(o.get("text"), 200), text(o.get("who"), 30)
            if what and who and lid and len(m["lines"]) < 60:
                m["lines"][lid] = {"who": who, "text": what}
        elif kind == "delline":
            m["lines"].pop(lid, None)
        elif kind == "mealordered":
            m["ordered"] = {"by": by, "at": stamp(o, now)} if o.get("on") else None
        elif kind == "delmeal":
            del meals[iid]


def stamp(o, now):
    """When the phone did it, if that is believable (it may have been offline), else now."""
    at = o.get("at")
    return at if isinstance(at, int) and now - 7 * 86400 < at <= now else now


def apply(o):
    items = STATE["items"]
    kind, iid, by = o.get("op"), text(o.get("id"), 40), o.get("by")
    if by not in PEOPLE:
        return
    now = int(time.time())
    if kind == "add":
        name = text(o.get("name"), 80)
        if not name or not iid or iid in items or len(items) >= 500:
            return
        at = stamp(o, now)
        lst = text(o.get("list"), 40) or "home"
        code = text(o.get("code"), 14)
        code = code if re.fullmatch(r"\d{8,14}", code) else ""
        if not list_ok(lst):
            return
        items[iid] = {"name": name, "qty": text(o.get("qty"), 40), "note": text(o.get("note"), 60), "prio": prio(o.get("prio")),
                      "by": o["as"] if o.get("as") in PEOPLE else by, "at": at, "ordered": None, "bought": None, "list": lst, "code": code}
        if code:
            STATE["codes"][code] = name
        h = STATE["hist"].setdefault(name.lower(), {"name": name, "n": 0})
        h["n"] += 1
        h["name"] = name
        if len(STATE["hist"]) > 600:
            for k, _ in sorted(STATE["hist"].items(), key=lambda kv: kv[1]["n"])[:100]:
                del STATE["hist"][k]
    elif kind == "clear":
        for i in o.get("ids") or []:
            if i in items and (items[i]["bought"] or items[i].get("ordered")):
                del items[i]
    elif iid in items:
        it = items[iid]
        if kind == "edit":
            it["name"] = text(o.get("name"), 80) or it["name"]
            it["qty"] = text(o.get("qty"), 40)
            if o.get("note"):
                it["note"] = text(o["note"], 60)
            it["prio"] = prio(o.get("prio"))
            if it.get("code"):
                STATE["codes"][it["code"]] = it["name"]
        elif kind == "tick":
            it["bought"] = {"by": by, "at": stamp(o, now)} if o.get("on") else None
        elif kind == "order":
            it["ordered"] = {"by": by, "at": stamp(o, now)} if o.get("on") else None
        elif kind == "del":
            if remover(it) == by:
                del items[iid]
    else:
        apply_more(o, kind, iid, by, now)


def barcode(code):
    """Name for a barcode: what the family called it before, else Open Food Facts."""
    with LOCK:
        if code in STATE["codes"]:
            return STATE["codes"][code]
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    try:
        rq = urllib.request.Request(f"https://world.openfoodfacts.org/api/v2/product/{code}.json"
                                    "?fields=product_name,brands,quantity", headers={"User-Agent": "FamilyShoppingList/1.0 (self-hosted)"})
        with urllib.request.urlopen(rq, timeout=7, context=ctx) as r:
            p = json.load(r).get("product") or {}
    except Exception:
        return ""
    name, brand = text(p.get("product_name"), 60), text((p.get("brands") or "").split(",")[0], 25)
    if not name:
        return ""
    if brand and brand.lower() not in name.lower() and len(brand) < 20:
        name = f"{brand} {name}"
    return text(f"{name} {p.get('quantity') or ''}", 80)


def view():
    top = sorted(STATE["hist"].values(), key=lambda h: -h["n"])[:150]
    return {"v": REV[0], "pins": sorted(auth_load()), "hist": [h["name"] for h in top], **{k: STATE[k] for k in ("items", "lists", "meals", "menus", "aisles")}}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120

    def log_message(self, *a):
        pass

    def out(self, code, body=b"", ctype="text/plain", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra or (("Cache-Control", "no-store"),):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def js(self, obj, code=200):
        self.out(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def do_GET(self):
        p = self.path.split("?")[0]
        base = CFG["prefix"] + "/"
        if p in ("", "/"):
            html = open(f"{WWW}/index.html", encoding="utf-8").read()
            html = html.replace("__BASE__", base).replace("__PEOPLE__", json.dumps(CFG["people"])).replace("__SHOP__", json.dumps(CFG.get("shop")))
            if not CAN_READ_RECIPES:
                html = html.replace('id="recipe"', 'id="recipe" hidden')
            b = html.encode()
            tag = '"%s"' % hashlib.sha1(b).hexdigest()[:16]
            self.out(200, b, "text/html; charset=utf-8", (("ETag", tag), ("Cache-Control", "no-cache")))
        elif p == "/api/list":
            q = urllib.parse.parse_qs(self.path.partition("?")[2])
            with LOCK:
                b = {"v": REV[0], "same": True, "pins": sorted(auth_load())} if q.get("v") == [str(REV[0])] else json.loads(json.dumps(view()))
            self.js(b)
        elif re.fullmatch(r"/api/barcode/\d{8,14}", p):
            self.js({"name": barcode(p.rsplit("/", 1)[1])})
        elif re.fullmatch(r"/photo/[0-9a-f]{24}\.jpg", p) and os.path.exists(PHOTOS + p[6:]):
            self.out(200, open(PHOTOS + p[6:], "rb").read(), "image/jpeg", (("Cache-Control", "private, max-age=31536000, immutable"),))
        elif p == "/sw.js":
            self.out(200, open(f"{WWW}/sw.js", "rb").read(), "text/javascript")
        elif p == "/manifest.json":
            self.js({"name": "Family Shopping", "short_name": "Shopping", "start_url": base, "scope": base,
                     "display": "standalone", "background_color": "#f4f6f1", "theme_color": "#f4f6f1",
                     "icons": [{"src": base + "icon-512.png", "sizes": "512x512", "type": "image/png"}]})
        elif p in STATIC:
            self.out(200, open(WWW + p, "rb").read(), STATIC[p], (("Cache-Control", "max-age=86400"),))
        else:
            self.out(404, b"not found")

    do_HEAD = do_GET

    def photo(self, n):
        mid = self.path.split("?")[0].rsplit("/", 1)[1]
        data = self.rfile.read(n)
        with LOCK:
            m = STATE["menus"].get(mid)
            if not m or not data.startswith(b"\xff\xd8\xff") or len(m["photos"]) >= 40:
                return self.out(400, b"bad photo")
            pid = secrets.token_hex(12)
            os.makedirs(PHOTOS, exist_ok=True)
            with open(f"{PHOTOS}/{pid}.jpg", "wb") as f:
                f.write(data)
            m["photos"].append(pid)
            REV[0] += 1
            save()
        self.js({"pid": pid})

    def recipe(self, n):
        data = self.rfile.read(n)
        if not data.startswith(b"\xff\xd8\xff"):
            return self.out(400, b"bad photo")
        fd, tmp = tempfile.mkstemp(suffix=".jpg")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            with READING:
                r = subprocess.run([sys.executable, f"{HOME}/shopping_recipe.py", tmp], capture_output=True, text=True, timeout=75)
            self.js(json.loads(r.stdout))
        except Exception as e:
            print("recipe failed", repr(e)[:300], flush=True)
            self.js({"error": True}, 500)
        finally:
            os.remove(tmp)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if self.path.split("?")[0] == "/api/recipe" and 0 < n <= 8000000 and self.headers.get("Content-Type") == "image/jpeg":
            return self.recipe(n)
        if self.path.startswith("/api/photo/") and 0 < n <= 8000000 and self.headers.get("Content-Type") == "image/jpeg":
            return self.photo(n)
        if self.path.split("?")[0] == "/api/auth" and 0 < n < 20000 and "application/json" in (self.headers.get("Content-Type") or ""):
            try:
                d = json.loads(self.rfile.read(n))
                assert isinstance(d, dict)
            except Exception:
                return self.out(400, b"bad request")
            with LOCK:
                r = auth(d)
            return self.js(r)
        if self.path.split("?")[0] != "/api/ops" or n > 200000 or \
                "application/json" not in (self.headers.get("Content-Type") or ""):
            self.close_connection = True
            return self.out(400, b"bad request")
        try:
            ops = json.loads(self.rfile.read(n))["ops"]
            assert isinstance(ops, list) and all(isinstance(o, dict) for o in ops)
        except Exception:
            return self.out(400, b"bad request")
        with LOCK:
            a, denied = auth_load(), []
            for o in ops[:500]:
                oid = text(o.get("oid"), 40)
                if not oid or oid in STATE["done"]:
                    continue
                if not signed_in(a, o.get("by"), o.get("t")):
                    denied.append(oid)
                    continue
                apply(o)
                STATE["done"].append(oid)
            STATE["done"] = STATE["done"][-3000:]
            REV[0] += 1
            save()
            v = json.loads(json.dumps(view()))
        if denied:
            v["denied"] = denied
        self.js(v)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--reset-pin":
        _a = auth_load()
        print("PIN and Face ID removed" if _a.pop(sys.argv[2], None) else "no PIN set", "for", sys.argv[2])
        auth_save(_a)
        sys.exit()
    where = (CFG.get("host", "127.0.0.1"), int(CFG.get("port", 8101)))
    print(f"Family shopping list on http://{where[0]}:{where[1]}/", flush=True)
    ThreadingHTTPServer(where, H).serve_forever()
