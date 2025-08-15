"""Run inside the loopback WSL network. Only generated local fixtures are accepted."""

import glob
import json
import tarfile
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

BASE = "http://127.0.0.1:18080/fhir"


def fetch(path, resource=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(resource).encode() if resource else None,
        method=("PUT" if path else "POST") if resource else "GET",
        headers={"Content-Type": "application/fhir+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=150) as r:
            return json.load(r)
    except HTTPError as e:
        raise RuntimeError(e.read()[:500]) from None


def patient():
    source = json.loads(Path("data/synthetic/case-001/history.json").read_bytes())["entry"][0][
        "resource"
    ]
    with tarfile.open(".local/abdm.tgz") as package:
        profile = json.load(package.extractfile("package/StructureDefinition-Patient.json"))
    source["meta"] = {"profile": [profile["url"]]}
    source["text"] = {
        "status": "generated",
        "div": '<div xmlns="http://www.w3.org/1999/xhtml">Synthetic Patient 001, MRN case-001-p</div>',
    }
    source["identifier"] = [
        {
            "type": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/v2-0203",
                        "code": "MR",
                        "display": "Medical record number",
                    }
                ]
            },
            "system": "urn:uuid:14c35bfc-8c50-47c1-a42c-4a2a479a49d0",
            "value": source["id"],
        }
    ]
    # Check cardinalities of required fields on the populated Patient branches.
    for entry in profile["snapshot"]["element"]:
        if not entry.get("min") or "." not in entry["path"]:
            continue
        parts = entry["path"].split(".")[1:]
        nodes = [source]
        for k in parts[:-1]:
            nodes = (
                [
                    item
                    for n in nodes
                    for item in (n[k] if isinstance(n[k], list) else [n[k]])
                    if item
                ]
                if nodes and all(k in n for n in nodes)
                else []
            )
        for n in nodes:
            if not n.get(parts[-1]):
                raise ValueError(entry["path"])
    path = "/Patient/" + source["id"]
    fetch(path, source)
    saved = fetch(path)
    Path(".local/recheck.json").write_text(json.dumps(saved), encoding="utf8")
    assert (
        saved["meta"]["profile"] == source["meta"]["profile"]
        and saved["identifier"] == source["identifier"]
    )
    print("Patient profile and MRN persisted")


def synthea():
    files = glob.glob("data/synthea/output/fhir/*.json")
    for kind in ("hospitalInformation", "practitionerInformation"):
        file = next(f for f in files if kind in f)
        entries = json.loads(Path(file).read_bytes())["entry"]
        for item in entries:
            r = item["resource"]
            if r["resourceType"] in ("Organization", "Practitioner"):
                fetch("/" + r["resourceType"] + "/" + r["id"], r)
    path = min((Path(f) for f in files if "Information" not in f), key=lambda f: f.stat().st_size)
    bundle = json.loads(path.read_bytes())
    patient_id = bundle["entry"][0]["resource"]["id"]
    marker = Path(".local/synthea-import-" + patient_id)
    if not marker.exists():
        result = fetch("", bundle)
        assert len(result["entry"]) == len(bundle["entry"])
        marker.write_text(result["entry"][0]["response"]["location"])
    print(
        "Validated Synthea", len(bundle["entry"]), fetch("/" + marker.read_text())["resourceType"]
    )


if __name__ == "__main__":
    patient()
    synthea()
