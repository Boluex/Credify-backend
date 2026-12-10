"""Read the supplied Word requirements without installing an Office library."""

import argparse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("document", choices=["brief", "prompt"])
args = parser.parse_args()
filename = {
    "brief": "Credify_Backend_Project_Brief.docx",
    "prompt": "Credify_Codex_Backend_Implementation_Prompt.docx",
}[args.document]
source = Path(__file__).resolve().parents[1] / filename
with zipfile.ZipFile(source) as archive:
    root = ET.fromstring(archive.read("word/document.xml"))
namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
for paragraph in root.findall(".//w:p", namespace):
    text = "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace))
    if text.strip():
        print(text)
