"""Time the calculation engine on a synthetic 10 km Box segment without rendering."""

import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from rail_tunnel_modeler.cli import _project


def main():
    examples = Path(__file__).resolve().parents[1] / "examples"
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        xml = """<LandXML>
          <Units><Metric linearUnit="meter"/></Units>
          <Alignments><Alignment name="Main" staStart="1000" length="10000">
            <CoordGeom><Line length="10000">
              <Start>450000 250000</Start><End>450000 260000</End>
            </Line></CoordGeom>
            <Profile><ProfAlign name="Design"><PVI>1000 0</PVI><PVI>11000 0</PVI></ProfAlign></Profile>
          </Alignment></Alignments>
        </LandXML>"""
        (folder / "main.xml").write_text(xml, encoding="utf-8")
        segment = dict(name="Main", alignment="Main", profile="Design", start_station=1000,
                       end_station=11000, datum="FL", section=str(examples / "box.json"))
        path = folder / "model.json"
        path.write_text(json.dumps(dict(landxml="main.xml", tunnels=[segment])), encoding="utf-8")
        cache = {}
        for label in ("rebuild", "reuse"):
            times = []
            for _ in range(3):
                if label == "rebuild":
                    cache.clear()
                start = perf_counter()
                result = _project(path, cache=cache)
                times.append(perf_counter() - start)
                assert len(result.tunnels[0].stations) == 5001
            print(f"{label} median {median(times):.3f} s")


if __name__ == "__main__":
    main()
