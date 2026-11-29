"""Fetch every input into raw/ (skips files that already exist). Run: uv run python download.py [key …]"""

from __future__ import annotations

import json
import sys
import time

import requests

from common import RAW
import sources as S

UA = {"User-Agent": "bcciv-pipeline/0.1 (open-data map)"}


def fetch(url: str, dest, headers=None, tries=3):
    for k in range(tries):
        try:
            with requests.get(url, headers={**UA, **(headers or {})}, stream=True, timeout=600) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(dest.suffix + ".part")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                tmp.rename(dest)
                return
        except Exception as e:
            print(f"    retry {k + 1}: {e}")
            time.sleep(3 * (k + 1))
    raise RuntimeError(f"failed: {url}")


def fetch_wfs_paged(url: str, dest, pages: int):
    feats = []
    for p in range(pages):
        sep = "&sortBy=OBJECTID&count=10000&startIndex=" + str(p * 10000)
        r = requests.get(url + sep, headers=UA, timeout=600)
        r.raise_for_status()
        got = r.json()["features"]
        feats += got
        print(f"    page {p}: {len(got)}")
        if len(got) < 10000:
            break
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))


def fetch_wfs_parts(url: str, dest, parts):
    """One request per CQL filter (each must stay under the server's 10,000-feature cap)."""
    from urllib.parse import quote
    feats = {}
    for cql in parts:
        for k in range(3):
            try:
                r = requests.get(url + "&CQL_FILTER=" + quote(cql), headers=UA, timeout=600)
                r.raise_for_status()
                break
            except Exception as e:
                print(f"    retry {k + 1}: {e}")
                time.sleep(5 * (k + 1))
        else:
            raise RuntimeError(f"failed: {cql}")
        got = r.json()["features"]
        print(f"    {len(got):>6}  {cql}")
        if len(got) >= 10000:
            raise RuntimeError(f"part hit the 10,000 cap, split it further: {cql}")
        for f in got:
            feats[f["id"]] = f
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": list(feats.values())}))


def main(keys):
    for key, spec in S.FILES.items():
        if keys and key not in keys:
            continue
        dest = RAW / spec["file"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size > 0:
            continue
        print(f"download {key} → {dest.relative_to(RAW)}")
        t = time.time()
        if spec.get("overpass"):
            for k in range(4):  # Overpass is busy at times (429 / 502 / 504)
                r = requests.post(spec["url"], data={"data": spec["overpass"]}, headers=UA, timeout=600)
                if r.ok:
                    break
                print(f"    retry {k + 1}: HTTP {r.status_code}")
                time.sleep(20 * (k + 1))
            r.raise_for_status()
            dest.write_bytes(r.content)
        elif spec.get("parts"):
            fetch_wfs_parts(spec["url"], dest, spec["parts"])
        elif spec.get("pages"):
            fetch_wfs_paged(spec["url"], dest, spec["pages"])
        elif spec.get("sdmx"):
            fetch(spec["url"], dest, headers={"Accept": "application/vnd.sdmx.data+csv;version=1.0.0"})
        else:
            fetch(spec["url"], dest)
        print(f"    {dest.stat().st_size / 1e6:.1f} MB in {time.time() - t:.0f}s")
    merge_etopo()


def merge_etopo():
    """Mosaic the 15″ tiles into one BC GeoTIFF."""
    out = S.path("etopo")
    if out.exists():
        return
    import rasterio
    from rasterio.merge import merge
    tiles = [RAW / v["file"] for k, v in S.FILES.items() if k.startswith("etopo_")]
    srcs = [rasterio.open(t) for t in tiles if t.exists()]
    if not srcs:
        return
    print("merging ETOPO tiles")
    arr, tr = merge(srcs, bounds=(-141.5, 46.0, -112.0, 61.5))
    prof = srcs[0].profile | {"height": arr.shape[1], "width": arr.shape[2], "transform": tr, "compress": "deflate", "tiled": True, "BIGTIFF": "IF_SAFER"}
    with rasterio.open(out, "w", **prof) as dst:
        dst.write(arr)
    for s in srcs:
        s.close()


if __name__ == "__main__":
    main(sys.argv[1:])
