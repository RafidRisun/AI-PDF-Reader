"""Measure local Docling extraction against a numbered-caption inventory."""
import argparse
import importlib.metadata
import json
import re
import time
from collections import Counter
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
from docling.document_converter import DocumentConverter, PdfFormatOption
from pypdf import PdfReader


CAPTION = re.compile(r"^\s*(Table|Figure)\s*([A-Z0-9]+\.\d+\.\d+)\.", re.I | re.M)


def pages_of(item):
    return [entry.page_no for entry in item.prov]


def caption_inventory(pdf):
    return [
        {"kind": kind.lower(), "label": f"{kind.title()} {number}", "page": page_number}
        for page_number, page in enumerate(PdfReader(pdf).pages, start=1)
        for kind, number in CAPTION.findall(page.extract_text())
    ]


def measure(pdf, output, enrich_formulas, page_range):
    output.mkdir(parents=True, exist_ok=True)
    inventory = caption_inventory(pdf)
    if page_range:
        first, last = page_range
        inventory = [item for item in inventory if first <= item["page"] <= last]

    options = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=True,
        do_formula_enrichment=enrich_formulas,
        generate_picture_images=True,
        images_scale=2.0,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=4),
    )
    options.table_structure_options.mode = TableFormerMode.ACCURATE
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    started = time.perf_counter()
    result = converter.convert(pdf, **({"page_range": page_range} if page_range else {}))
    doc = result.document

    tables = [
        {
            "pages": pages_of(table),
            "caption": table.caption_text(doc),
            "shape": [table.data.num_rows, table.data.num_cols],
            "cells": [[cell.text for cell in row] for row in table.data.grid],
        }
        for table in doc.tables
    ]

    pictures = []
    for number, picture in enumerate(doc.pictures, start=1):
        image = picture.get_image(doc)
        filename = None
        if image is not None:
            filename = f"picture-{number:02}.png"
            image.save(output / filename)
        pictures.append(
            {
                "pages": pages_of(picture),
                "caption": picture.caption_text(doc),
                "bounds": [entry.bbox.model_dump(mode="json") for entry in picture.prov],
                "crop": filename,
                "pixels": list(image.size) if image is not None else None,
            }
        )

    formulas = [
        {"pages": pages_of(item), "text": item.text, "original": item.orig}
        for item in doc.texts
        if item.label.value == "formula"
    ]
    for expected in inventory:
        items = tables if expected["kind"] == "table" else pictures
        label_pattern = re.compile(re.escape(expected["label"]) + r"(?!\d)", re.I)
        expected["linked_candidates"] = [
            index for index, item in enumerate(items, start=1)
            if expected["page"] in item["pages"] and label_pattern.search(item["caption"])
        ]
        expected["page_candidates"] = [
            index for index, item in enumerate(items, start=1)
            if expected["page"] in item["pages"]
        ]

    report = {
        "docling_version": importlib.metadata.version("docling"),
        "status": result.status.value,
        "pages_processed": sorted(doc.pages),
        "formula_enrichment": enrich_formulas,
        "seconds": round(time.perf_counter() - started, 2),
        "inventory": inventory,
        "tables": tables,
        "pictures": pictures,
        "formulas": formulas,
    }
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (output / "docling.md").write_text(doc.export_to_markdown(), encoding="utf-8")
    print(f"{result.status.value}: {len(doc.pages)} pages, {len(tables)} tables, "
          f"{len(pictures)} pictures, {len(formulas)} formula items in {report['seconds']} s")
    print("Numbered caption inventory:", dict(Counter(item["kind"] for item in inventory)))
    print("Direct caption links:", dict(Counter(item["kind"] for item in inventory if item["linked_candidates"])))
    print(output / "report.json")
    if result.status.value != "success":
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--enrich-formulas", action="store_true")
    parser.add_argument("--pages", nargs=2, type=int, metavar=("FIRST", "LAST"))
    args = parser.parse_args()
    measure(args.pdf, args.output, args.enrich_formulas, tuple(args.pages) if args.pages else None)


if __name__ == "__main__":
    main()
