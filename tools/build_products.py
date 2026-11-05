"""
Rebuilds assets/data/products.json and assets/products/<code>.jpg from a POS
"Item Listing" export (.xlsx) that has Item Code / Image / Description /
Price1 / Price2 / Barcode columns and one embedded photo per item row.

Run whenever the shop exports a fresh item listing:

    py tools/build_products.py "Item Listing-image-barcode.xlsx"

openpyxl's high-level `worksheet._images` list mislabels which embedded photo
belongs to which image object on this file (every entry reports the same
`.path`), so this script reads the drawing XML itself: each photo is anchored
to the same 0-based row as its item's data row, and the anchor's r:embed id
resolves to a media file via drawing1.xml.rels.
"""

import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import openpyxl
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_DIR = ROOT / "assets" / "products"
DATA_PATH = ROOT / "assets" / "data" / "products.json"

MAX_DIMENSION = 360
JPEG_QUALITY = 75

ITEM_CODE_RE = re.compile(r"^[A-Z]{2,4}\d{5,7}$")

NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def load_row_to_media(zf: zipfile.ZipFile) -> dict[int, bytes]:
    """Map each item row (0-based) to the raw bytes of its embedded photo."""
    drawing_xml = zf.read("xl/drawings/drawing1.xml")
    rels_xml = zf.read("xl/drawings/_rels/drawing1.xml.rels")

    rels_root = ET.fromstring(rels_xml)
    rid_to_target = {
        rel.get("Id"): rel.get("Target")
        for rel in rels_root
    }

    row_to_bytes: dict[int, bytes] = {}
    root = ET.fromstring(drawing_xml)
    for anchor in root.findall("xdr:oneCellAnchor", NS):
        pic = anchor.find("xdr:pic", NS)
        if pic is None:
            continue
        row = int(anchor.find("xdr:from/xdr:row", NS).text)
        blip = pic.find(".//a:blip", {**NS, "a": "http://schemas.openxmlformats.org/drawingml/2006/main"})
        rid = blip.get(f"{{{NS['r']}}}embed")
        target = rid_to_target[rid]
        media_path = "xl/" + target.replace("../", "")
        row_to_bytes[row] = zf.read(media_path)

    return row_to_bytes


def read_items(ws) -> list[dict]:
    """Group sheet rows into one block per item code and read its fields.

    POS exports vary: an item may sit on one row or two (code+barcode on the
    first, description+prices on the second), and the data columns sit a
    column or two off their header cell. So each cell is assigned to whichever
    header column it is nearest to, restricted to fields that fit its type.
    """
    rows = list(enumerate(ws.iter_rows(values_only=True), start=1))

    cols: dict[str, int] = {}
    for _, vals in rows:
        if vals and vals[0] == "Item Code":
            cols = {v.strip(): i for i, v in enumerate(vals) if isinstance(v, str)}
            break
    if not cols:
        raise SystemExit("Header row ('Item Code' ...) not found in the sheet.")

    text_fields = [n for n in ("Description", "Barcode", "Type") if n in cols]
    num_fields = [n for n in ("Price1", "Price2", "Barcode") if n in cols]

    blocks: list[dict] = []
    current = None
    for row_no, vals in rows:
        first = vals[0] if vals else None
        if first not in (None, ""):
            code = str(first).strip()
            if ITEM_CODE_RE.match(code):
                current = {"itemCode": code, "row": row_no, "cells": []}
                blocks.append(current)
            else:
                current = None
        if current is None:
            continue
        for i, v in enumerate(vals):
            if i > 0 and v not in (None, ""):
                current["cells"].append((i, v))

    items = []
    for n, b in enumerate(blocks):
        rec = {"description": None, "price1": None, "price2": None, "barcode": None}
        for i, v in b["cells"]:
            if isinstance(v, str):
                field = min(text_fields, key=lambda f: abs(cols[f] - i))
                v = v.strip()
            else:
                field = min(num_fields, key=lambda f: abs(cols[f] - i))
            if field == "Description":
                rec["description"] = v
            elif field == "Barcode":
                rec["barcode"] = str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
            elif field in ("Price1", "Price2"):
                rec[field.lower()] = float(v)
        if rec["description"] is None:
            continue
        end_row = blocks[n + 1]["row"] if n + 1 < len(blocks) else float("inf")
        items.append({"itemCode": b["itemCode"], **rec, "row": b["row"], "end_row": end_row})
    return items


def save_photo(item_code: str, raw_bytes: bytes) -> str | None:
    try:
        img = Image.open(__import__("io").BytesIO(raw_bytes))
        img = img.convert("RGB")
    except Exception as exc:
        print(f"  ! could not decode image for {item_code}: {exc}")
        return None

    img.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.LANCZOS)
    out_path = PRODUCTS_DIR / f"{item_code}.jpg"
    img.save(out_path, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return f"assets/products/{item_code}.jpg"


def main(xlsx_path: str) -> None:
    PRODUCTS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(xlsx_path) as zf:
        row_to_media = load_row_to_media(zf)

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb.active

    products = []
    missing_image = 0
    with_barcode = 0

    anchors = sorted(row_to_media)
    for item in read_items(ws):
        # photo anchors are 0-based rows; the photo belongs to the block it falls in
        anchor = next((a for a in anchors if item["row"] <= a + 1 < item["end_row"]), None)
        raw_bytes = row_to_media.get(anchor)
        image_path = save_photo(item["itemCode"], raw_bytes) if raw_bytes else None
        if image_path is None:
            missing_image += 1
        if item["barcode"]:
            with_barcode += 1
        products.append({
            "itemCode": item["itemCode"], "description": item["description"],
            "price1": item["price1"], "price2": item["price2"],
            "barcode": item["barcode"], "image": image_path,
        })

    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(products, f, ensure_ascii=False, separators=(",", ":"))

    print(f"Items:            {len(products)}")
    print(f"With barcode:     {with_barcode}")
    print(f"Missing photo:    {missing_image}")
    print(f"Wrote:            {DATA_PATH.relative_to(ROOT)}")
    print(f"Photos folder:    {PRODUCTS_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: py tools/build_products.py <Item Listing xlsx>")
        sys.exit(1)
    main(sys.argv[1])
