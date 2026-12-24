# Family Shopping List

A small, self-hosted shopping list for one household. Everyone adds what they need from their own phone, and whoever shops sees one tidy list, sorted by aisle.

It is one Python file, one web page and a JSON file. There is no framework, no database, no account and no build step, so it is easy to change.

| | |
|---|---|
| ![The list, sorted by aisle](docs/list.png) | ![Checking a scanned recipe](docs/recipe.png) |

## What it does

- **Shared list.** Each item shows who requested it and when, with a quantity and a priority.
- **Sorted by aisle.** Meat with meat, cheese with cheese. It knows several hundred products in English and Afrikaans, and remembers when you move something.
- **Requested → In the basket → Purchased.** Anything can be put back.
- **A tab per person**, with extra lists for a braai or a party. Only the owner can remove things from their list.
- **Barcode scanning** on the phone. Names come from Open Food Facts, and unknown products are named once and remembered.
- **Recipe scanning.** Photograph a recipe page, choose how many people you are cooking for, and add the ingredients. Amounts are combined with what is already on the list. *(Needs a Mac as the server.)*
- **Takeaways.** Everyone adds their own order. Past orders become a food journal, and you can keep photos of menus.
- **PIN and Face ID** per person.
- **Works without signal.** Changes wait on the phone and are sent later.

## Try it

You need Python 3.10 or newer. It is developed on 3.14.

```sh
git clone https://github.com/dreyfussflip/family-shopping-list.git
cd family-shopping-list
python3 -m venv venv && . venv/bin/activate
pip install -r requirements.txt
python3 shopping_app.py
```

Open http://127.0.0.1:8101/ in a browser on the same computer.

## Make it yours

The first run creates `shopping_config.json`. Change it and restart.

| Setting | What it is |
|---|---|
| `people` | Names and colours for your family |
| `shop` | The link next to each item. `{item}` becomes the product name. Use `null` for no link. The example is Checkers Sixty60 in South Africa |
| `host`, `port` | Where the app listens. Keep `127.0.0.1` when a proxy or tunnel runs on the same computer |
| `prefix` | The path the app is published under, for example `/shop-long-random-text` |

To change the aisles, their order or the words they match, edit the `AISLES` list in `shopping_www/index.html`. Open phones reload by themselves within about a minute.

## Use it on your phones

The camera, Face ID, home screen app and offline use all need **HTTPS**. Any reverse proxy or tunnel will do. The proxy must remove `prefix` before passing requests on. For example, with Tailscale Funnel:

```sh
tailscale funnel --bg --https=443 --set-path /shop-long-random-text http://127.0.0.1:8101
```

Then open the address on each phone, choose Share, Add to Home Screen, and pick your name.

There are examples for starting it automatically in [`examples/`](examples).

## Please read this about security

This is made for a family that trusts each other, not for the open internet.

- **Anyone who has the address can see the list.** PINs protect names and removing things, not viewing. Use a long random `prefix`, or keep the app on a private network.
- A name without a PIN can be claimed by whoever sets one first.
- Forgotten PIN: `python3 shopping_app.py --reset-pin NAME`
- Your data, PIN hashes and photos stay in this folder, and `.gitignore` keeps them out of git.
- Barcode numbers are looked up at Open Food Facts. Recipe photos are read on your own Mac and are not kept.

## Good to know

- Recipe reading uses the text recognition built into macOS. On Linux or Windows the button is hidden and everything else works. To add another reader, replace `ocr()` in `shopping_recipe.py`.
- It handles printed recipes in English and Afrikaans. Check small fractions, and do not expect much from handwriting.
- The link next to each item only opens a search. It does not fill a shop's basket.

## Licence

MIT, see [LICENSE](LICENSE). The barcode reader `shopping_www/zbar.js` is [zbar-wasm](https://github.com/undecaf/zbar-wasm) 0.11.0, unmodified, under LGPL-2.1 or later. See [THIRD_PARTY.md](THIRD_PARTY.md).
