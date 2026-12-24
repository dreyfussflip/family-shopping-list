#!/usr/bin/env python3
"""Reads a photo of a recipe page and returns its ingredients.

  shopping_recipe.py photo.jpg   -> JSON {title, serves, items:[{n, unit, size, name, on}]}
Text recognition is macOS Vision on this machine: nothing is sent anywhere, no key or cost.
Called by shopping_app.py for the family shopping list. English and Afrikaans.
"""
import json, re, sys

FR = {"½": .5, "¼": .25, "¾": .75, "⅓": 1/3, "⅔": 2/3, "⅛": .125, "⅜": .375, "⅝": .625, "⅞": .875, "⅕": .2}
FC = "".join(FR)
NUM = rf"(?:\d+\s*[{FC}]|[{FC}]|\d+\s+\d/\d+|\d/\d+|\d+[.,]\d+|\d+)"
UNITS = [("kg", r"kg|kgs|kilograms?|kilo"), ("g", r"g|gr|grams?|gram"), ("ml", r"ml|mls|millilit(?:re|er)s?"),
         ("l", r"l|lit(?:re|er)s?"), ("cup", r"cups?|koppies?|kop"), ("tbsp", r"tbsps?|tbs|tablespoons?|eetlepels?|eetl"),
         ("tsp", r"tsps?|teaspoons?|teelepels?|teel"), ("oz", r"oz|ounces?"), ("lb", r"lbs?|pounds?"),
         ("clove", r"cloves?|huisies?"), ("tin", r"tins?|cans?|blikkies?|blikke?"), ("packet", r"packets?|pkts?|packs?|pakkies?|pakke?|sachets?"),
         ("bunch", r"bunch(?:es)?|bossies?|bos"), ("pinch", r"pinch(?:es)?|knippies?|knypie"), ("slice", r"slices?|snye?|snytjies?"),
         ("sprig", r"sprigs?|takkies?"), ("stick", r"sticks?|stokkies?"), ("handful", r"handfuls?|handvol"), ("knob", r"knobs?|klontjies?"),
         ("punnet", r"punnets?"), ("bottle", r"bottles?|bottels?"), ("jar", r"jars?|fles(?:se)?"), ("cm", r"cm"), ("dash", r"dash(?:es)?|skeutjie|splash")]
UNIT_RE = [(k, re.compile(rf"^(?:{p})\b\.?", re.I)) for k, p in UNITS]
ONE = {"T": "tbsp", "t": "tsp", "e": "tbsp", "k": "cup", "c": "cup"}
VERB = (r"pre-?heat|heat|mix|add|place|bake|cook|stir|pour|combine|in a|in the|put|serve|cut|meanwhile|remove|make|sift|beat|fry|roast|simmer|"
        r"bring|boil|cover|drain|whisk|fold|spread|sprinkle|season|allow|leave|rub|line|grease|blend|melt|transfer|using|to make|once|when|then|slice the|"
        r"voorverhit|verhit|meng|voeg|bak|kook|sny|klop|smelt|roer|gooi|plaas|sit|sif|braai die|bedien|laat|smeer|skep|vou|strooi|geur")
VERB_RE = re.compile(rf"^(?:{VERB})\b", re.I)
NOTFOOD = re.compile(r"^(?:min|mins|minutes?|minute|hours?|hrs?|uur|ure|°|º|degrees|grade|servings?|people|portions?|porsies|mense|kcal|kj|cal|x\s*\d+\s*cm|days?|dae|"
                     r"[-–]\s*\d+\s*(?:min|hour|uur))", re.I)
PREP = (r"finely|roughly|freshly|coarsely|thinly|lightly|very|chopped|sliced|diced|minced|peeled|crushed|melted|softened|sifted|beaten|grated|shredded|ground(?= black)|"
        r"boiling|warm|lukewarm|cold|hot|ripe|heaped|level|rounded|good quality|good-quality|of|a|an|the|"
        r"fyn|grof|gekapte|gerasperde|gesmelte|gesnyde|gekneusde|geklitste|gesifte|vars gemaalde|varsgemaalde|warm|koue|kookwater(?=\s\w)|afgestryk|opgehoopte|van")
PREP_RE = re.compile(rf"^(?:{PREP})\s+(?=\S)", re.I)
TAIL_RE = re.compile(r"\s+(?:to taste|to serve|for|plus|cut into|cut in|at room|or to|or more|or less|optional|na smaak|vir|opsioneel|in blokkies|in skywe|"
                     r"(?:finely |roughly |thinly |freshly |lightly |fyn |grof )?(?:chopped|sliced|diced|grated|crushed|peeled|melted|softened|beaten|halved|quartered|"
                     r"gekap|gesny|gerasper|gesmelt|geklits|gekneus|geskil))\b.*$", re.I)
SIZE_RE = re.compile(r"^((?:extra|ekstra)[- ](?:large|groot)|large|medium|small|big|groot|klein|mediumgroot)\s+", re.I)
CONT = re.compile(r"^(?:chopped|sliced|peeled|finely|roughly|thinly|freshly|cut|diced|grated|drained|crushed|to |for |plus |and |or |en |of |in |vir |with |halved|seeded|"
                  r"deseeded|quartered|rinsed|optional|gekap|gesny|fyn |geskil|gerasper|\()", re.I)
HEAD = re.compile(r"^(?:(?:for|vir) (?:the|die)\b.*|ingredients?.*|bestanddele.*|you(?:'ll| will) need.*|(?:the )?(?:sauce|topping|dressing|marinade|filling|base|dough|"
                  r"crust|icing|garnish|syrup|pastry|sous|vulsel|deeg|stroop|bolaag|kors|versiersel|marinade))\s*:?$|:$", re.I)
LOOSE = re.compile(r"\b(?:salt|pepper|sout|peper|oil|olie|to taste|na smaak|to serve|garnish|parsley|coriander|pietersielie|butter|botter|cream|room|lemon|suurlemoen|rice|rys)\b", re.I)
CUPBOARD = re.compile(r"^(?:(?:sea |fine |table |coarse )?salt|sout|(?:black |white |ground )*pepper|(?:swart|wit)?peper|water|kookwater|yswater|ice|(?:\w+ )?oil|(?:\w+)?olie|cooking spray)$", re.I)


def fix(t):
    t = t.replace("⁄", "/").replace("×", "x").replace("✕", "x").replace("l/2", "1/2").replace("I/2", "1/2").replace("’", "'").replace("–", "-").replace("—", "-")
    t = re.sub(r"^\s*[•·∙●○▪■□*✓\-~>]+\s*", "", t)
    t = re.sub(r"^[VY%]\s?2(?=\s*[a-z])", "½", t)
    t = re.sub(r"^[Il](?=\s+(?:x\s|\d|[a-z]))", "1", t)
    t = re.sub(r"^[Il]\s?iter\b", "1 liter", t)
    return re.sub(r"\s+", " ", t).strip()


def num(s):
    s = s.strip().replace(",", ".")
    m = re.fullmatch(rf"(\d+)?\s*([{FC}])", s)
    if m:
        return int(m.group(1) or 0) + FR[m.group(2)]
    m = re.fullmatch(r"(?:(\d+)\s+)?(\d)/(\d+)", s)
    if m:
        return int(m.group(1) or 0) + int(m.group(2)) / max(1, int(m.group(3)))
    return float(s)


def unit(s):
    for k, r in UNIT_RE:
        m = r.match(s)
        if m:
            return k, s[m.end():].strip()
    m = re.match(r"^([TtekcC])\s+(?=[a-zA-Z(])", s)
    return (ONE[m.group(1) if m.group(1) != "C" else "c"], s[m.end():].strip()) if m else ("", s)


def name(s):
    s = re.sub(r"\([^)]*\)?", " ", s).strip(" .,;:-")
    s = re.split(r"\s*[,;]\s*|\s+-\s+", s)[0]
    while PREP_RE.match(s):
        s = PREP_RE.sub("", s, 1)
    s = TAIL_RE.sub("", s).strip(" .,;:-")
    return re.sub(r"\s+", " ", s)[:80]


def amount(t):
    """(n, unit, size, rest) when the line starts with an amount, else None."""
    m = re.match(rf"^({NUM})(?:\s*(?:-|to|tot)\s*({NUM}))?\s*", t)
    if not m:
        m = re.match(r"^(?:a|an|one|een|'n|half an?|½ an?)\s+", t, re.I)
        if not m:
            return None
        n, rest = (.5 if "half" in m.group(0).lower() else 1), t[m.end():]
        if not unit(rest)[0]:
            return None
    else:
        n, rest = num(m.group(2) or m.group(1)), t[m.end():]
    if NOTFOOD.match(rest):
        return None
    m = re.match(rf"^(?:x\s*)?\(?({NUM})\s*(kg|g|ml|l|litre|gram)\b\)?\s*", rest, re.I)       # 2 x 400 g tins
    if m:
        u, r = unit(rest[m.end():])
        if u in ("", "tin", "packet", "bottle", "jar", "punnet"):
            return n, u or "", f"x {m.group(1)} {m.group(2).lower()}", r
    u, r = unit(rest)
    r = re.sub(r"^(?:/\s*[\w½¼¾⅓⅔./ ]*?(?:ml|g|kg|cups?|oz|lb|tbsp|tsp)\b\.?|\([^)]*\))\s*", "", r, flags=re.I)
    size = ""
    m = SIZE_RE.match(r)
    if m and not u:
        size, r = m.group(1).lower(), r[m.end():]
        u, r = unit(r)                                        # 1 small bunch coriander
    return n, u, size, r


def item(t):
    """One ingredient line -> list of items (salt and pepper is two)."""
    m = re.match(rf"^(?:(?:finely |grated |fresh )*(?:juice|zest|rind|sap|skil)(?:\s*(?:and|en|&)\s*\w+)*)\s+(?:of|van)\s+({NUM}|a|an|'n)\s+(.*)", t, re.I)
    if m:
        g = m.group(1)
        t = ("1" if not re.match(NUM, g) else g) + " " + m.group(2)
    if re.match(r"^(?:\w+ )?(?:salt|sout)\s+(?:and|en|&)\s", t, re.I):
        sa = re.search(r"\b(?:sout|peper)\b", t, re.I)
        return [dict(n=None, unit="", size="", name=x, on=False) for x in (("Sout", "Peper") if sa else ("Salt", "Pepper"))]
    a = amount(t)
    n, u, size, rest = a if a else (None, "", "", t)
    nm = name(rest)
    if not re.search(r"[A-Za-zÀ-ÿ]{2}", nm):
        return []
    if u == "cm":                       # 2 cm piece of ginger
        nm = re.sub(r"^(?:piece|stuk|knob|length)\s+(?:of\s+)?", "", nm)
        n, u, size = 1, "", ""
    if u == "tin":
        if re.search(r"tomato|peach|pineapple|corn|peas|beans|fruit|mushroom|cherr|pear|apricot|tuna|salmon", nm, re.I):
            nm = "tinned " + nm
            u = ""
    return [dict(n=n, unit=u, size=size, name=nm[0].upper() + nm[1:], on=not CUPBOARD.match(nm))]


def is_q(t):
    if re.match(r"^\d+\s*[.)]\s", t) or re.fullmatch(r"\d+", t):
        return False
    a = amount(t)
    if not a:
        return False
    rest = a[3]
    if not re.search(r"[A-Za-zÀ-ÿ]{2}", rest) or (not a[1] and VERB_RE.match(rest)):
        return False
    return len(rest.split()) <= 12


def merge_rows(L):
    """Join an amounts column to the names column beside it."""
    used, out = set(), []
    for i, a in enumerate(L):
        if i in used:
            continue
        m = amount(a["t"] + " x_")
        only = m and re.fullmatch(r"(?:\([^)]*\)|/.*|\s)*x_", m[3])
        if only:
            best = None
            for j, b in enumerate(L):
                if j != i and j not in used and b["x"] > a["x"] + a["w"] * .8 and abs((b["y"] + b["h"]/2) - (a["y"] + a["h"]/2)) < .6 * max(a["h"], b["h"]):
                    if best is None or b["x"] < L[best]["x"]:
                        best = j
            if best is not None and L[best]["x"] - (a["x"] + a["w"]) < 14 * a["h"]:
                b = L[best]
                used.add(best)
                a = dict(a, t=a["t"] + " " + b["t"], w=b["x"] + b["w"] - a["x"])
        out.append((i, a))
    return [a for i, a in out if i not in used]


def parse(L):
    L = [dict(l, t=fix(l["t"])) for l in L if l["t"].strip()]
    if not L:
        return {"title": "", "serves": None, "items": []}
    med = sorted(l["h"] for l in L)[len(L) // 2]
    whole, serves = " \n".join(l["t"] for l in L), None
    m = re.search(r"\b(?:serves|servings?|feeds|makes|yields|bedien|genoeg vir|lewer|porsies)\b\D{0,14}(\d{1,3})", whole, re.I) or \
        re.search(r"\b(\d{1,2})(?:\s*-\s*\d{1,2})?\s+(?:servings|people|portions|porsies|mense)\b", whole, re.I)
    if m and 0 < int(m.group(1)) <= 60:
        serves = int(m.group(1)) if int(m.group(1)) > 1 else None
    title, big = "", [l for l in L if l["h"] > 1.35 * med and re.search(r"[A-Za-z]{3}", l["t"]) and not HEAD.match(l["t"]) and not is_q(l["t"])]
    if big:
        top = max(big, key=lambda l: l["h"])
        near = sorted((l for l in big if l["h"] > .75 * top["h"] and abs(l["y"] - top["y"]) < 2.6 * top["h"]), key=lambda l: l["y"])
        title = " ".join(l["t"] for l in near)[:60]
        if title.isupper():
            title = title.capitalize()
    L = merge_rows(L)
    cols = []                                                     # columns share a left edge
    for l in sorted(L, key=lambda l: l["y"]):
        c = next((c for c in cols if abs(c[-1]["x"] - l["x"]) < 1.8 * med and 0 <= l["y"] - c[-1]["y"] < 4.5 * med), None)
        if c is None:
            cols.append([l])
        else:
            c.append(l)
    items, single = [], []
    for c in sorted(cols, key=lambda c: (round(c[0]["x"] / (12 * med)), c[0]["y"])):
        q = [i for i, l in enumerate(c) if is_q(l["t"])]
        runs = []
        for i in q:
            if runs and i - runs[-1][-1] <= 3:
                runs[-1].append(i)
            else:
                runs.append([i])
        for r in runs:
            a, b = r[0], r[-1]
            if len(r) < 2 or len(r) / (b - a + 1) < .4:
                if len(r) == 1 and len(c) <= 2:
                    single.append(c[a]["t"])
                continue
            txt = []
            for i in range(a, min(len(c), b + 5)):
                t = c[i]["t"]
                if i > b and (VERB_RE.match(t) or re.match(r"^\d+\s*[.)]", t) or len(t.split()) > 7 or
                              c[i]["y"] - c[i-1]["y"] > 2.6 * med or not (LOOSE.search(t) or CONT.match(t))):
                    break
                am = amount(t)
                cont = txt and ((not am and (CONT.match(t) or txt[-1].endswith((",", " and", " or", "-", " en", " of", " into", " in", " with", " cut", " finely", " met")) or txt[-1].count("(") > txt[-1].count(")")))
                                or (am and am[1] == "cm" and re.match(r"(?:pieces|cubes|slices|chunks|blokkies|stukke)", am[3], re.I)))
                if cont:
                    txt[-1] += " " + t
                elif HEAD.search(t) or (t.isupper() and not am and len(t) > 3):
                    continue
                else:
                    txt.append(t)
            for t in txt:
                items += item(t)
    if not items:
        for t in single:
            items += item(t)
    out = []
    for it in items:
        if not any(o["name"] == it["name"] and it["n"] is None for o in out):
            out.append(it)
    return {"title": title, "serves": serves, "items": out[:80]}


LEAD = re.compile(rf"^({NUM})\s*(.*)$")


def second_look(img, lines, read):
    """Small fractions are easily misread on a full page (a half as 1). The start of every
    line that begins with an amount is enlarged, all on one sheet, and read again; only the
    number is taken from the second reading, and only if the words after it agree."""
    import os, tempfile
    from PIL import Image
    todo = [l for l in lines if (m := LEAD.match(fix(l["t"]))) and not VERB_RE.match(m.group(2)) and not re.match(r"^[.)]", m.group(2))][:60]
    if not todo:
        return
    row, sheet = 150, Image.new("RGB", (1500, 150 * len(todo) + 40), "white")
    for i, l in enumerate(todo):
        h = min(l["h"], 1.6 * sorted(x["h"] for x in todo)[len(todo) // 2])
        mid, x0 = l["y"] + l["h"] / 2, max(0, l["x"] - .5 * h)
        c = img.crop((int(x0), max(0, int(mid - .85 * h)), min(img.width, int(x0 + min(l["w"] + h, 15 * h))), min(img.height, int(mid + .85 * h))))
        k = min(130 / c.height, 1440 / c.width)
        sheet.paste(c.resize((int(c.width * k), int(c.height * k)), 3), (30, 20 + row * i + 5))
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        sheet.save(tmp)
        for t, b in read(tmp):
            i = int(((1 - b.origin.y - b.size.height / 2) * sheet.height - 20) // row)
            if not 0 <= i < len(todo) or b.origin.x * sheet.width > 200:
                continue
            old, new = LEAD.match(fix(todo[i]["t"])), LEAD.match(fix(t))
            a, z = (re.sub(r"[^a-z]", "", x.group(2).lower())[:3] if x else "" for x in (old, new))
            if new and a and a == z and new.group(1) != old.group(1):
                todo[i]["t"] = new.group(1) + " " + old.group(2)
    finally:
        os.remove(tmp)


def ocr(path):
    import Vision
    from Foundation import NSURL
    from PIL import Image
    img = Image.open(path).convert("RGB")
    W, H = img.size

    def read(p):
        rq = Vision.VNRecognizeTextRequest.alloc().init()
        rq.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        rq.setRecognitionLanguages_(["en-US"])
        rq.setUsesLanguageCorrection_(False)        # correction turns Afrikaans words into English ones
        ok, err = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(p), None).performRequests_error_([rq], None)
        if not ok:
            raise RuntimeError(str(err))
        return [(str(o.topCandidates_(1)[0].string()), o.boundingBox()) for o in rq.results() or []]

    out = [{"t": t, "x": b.origin.x * W, "y": (1 - b.origin.y - b.size.height) * H, "w": b.size.width * W, "h": b.size.height * H} for t, b in read(path)]
    second_look(img, out, read)
    return out


if __name__ == "__main__":
    lines = ocr(sys.argv[1])
    if "--lines" in sys.argv:
        for l in lines:
            print(round(l["x"]), round(l["y"]), round(l["h"]), l["t"], file=sys.stderr)
    print(json.dumps(parse(lines), ensure_ascii=False))
