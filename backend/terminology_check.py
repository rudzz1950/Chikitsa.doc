"""Query public codes only, never a record, name or clinical note."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from medai.u1_data.terminology import INGREDIENT_REGISTRY, LOINC_REGISTRY


def fetch(item):
    kind, key, entry = item
    if kind == "lab":
        code = entry.loinc_code
        url = "https://clinicaltables.nlm.nih.gov/api/loinc_items/v3/search?terms=" + code
    else:
        code = entry.rxcui
        url = f"https://rxnav.nlm.nih.gov/REST/rxcui/{code}/properties.json"
    try:
        response = httpx.get(url, timeout=15, follow_redirects=True)
        response.raise_for_status()
        r = response.json()
        label = r[3][r[1].index(code)][0] if kind == "lab" else r["properties"]["name"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        label = None
    return {"key": key, "code": code, "upstream": label, "source": url}


if __name__ == "__main__":
    items = [("lab", k, v) for k, v in LOINC_REGISTRY.items()] + [
        ("drug", k, v) for k, v in INGREDIENT_REGISTRY.items()
    ]
    with ThreadPoolExecutor(3) as pool:
        result = list(pool.map(fetch, items))
    units = sorted({v.ucum_code for v in LOINC_REGISTRY.values()})
    js = """const u=require('./.local/units/node_modules/@lhncbc/ucum-lhc').UcumLhcUtils.getInstance();
    console.log(JSON.stringify(Object.fromEntries(JSON.parse(process.argv[1]).map(s=>[s,u.validateUnitString(s).status]))))"""
    status = json.loads(subprocess.check_output(["node", "-e", js, json.dumps(units)]))
    report = {"labels": result, "machine_units": status}
    Path("data/reference/terminology-audit.json").write_text(json.dumps(report, indent=2))
    print([(x["key"], x["upstream"]) for x in result], status)
