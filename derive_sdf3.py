#!/usr/bin/env python3
"""Problem inputs derived from SDF3's FSM-SADF testbench, at run time.

SDF3 (GNU GPL version 3) is not part of this repository: its models are read
from the SDF3 checkout that SafeSADF pins (`$SAFESADF/third_party/sdf3/src`)
and the inputs derived from them are written to `build/` (not tracked).
Only this script is part of the repository.

`mp3decoder` (SDF3 7486f5b, `src/sdf3/fsmsadf/testbench/analysis/
mp3decoder.xml`; five scenarios). Its execution times are those shipped with
SDF3 (processor type `arm7`); the publication behind them is not traced, so
they are reported as "as shipped with SDF3". SafeSADF takes times from a
WCET table, keyed by an actor's type in each scenario graph, so the derived
file gives every actor the type `<actor>_<scenario>`, and the table holds
the time of each actor in each scenario (`FsmSadfFile` reads them with the
file's own rules). The XML namespace declarations are dropped (SafeSADF's
checker reads plain SDF3 tags); everything else of the file is kept.

The protected actor is the one with the largest execution time among the
actors without a self-loop (a self-loop on a protected owner is the open
deviation O4 of the tool's findings). The keys of its duplex standby
(detector, standby, takeover) take the ratios of the library's reference
times to the protected function (SafeSADF/data/library/WCETs.xml: 2, 3 and
25 to 10), rounded: illustrative.

`fsmsadf-susan` (same folder; two scenarios, `microblaze` times) is derived in
the same way by the journal experiments (`journal_problems.sdf3_model`).

    python3 derive_sdf3.py        # writes build/c6/mp3decoder/
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import paths

TESTBENCH = paths.SAFESADF / "third_party" / "sdf3" / "src" / "sdf3" / "fsmsadf" / "testbench"
MP3 = TESTBENCH / "analysis" / "mp3decoder.xml"
OUT = paths.ROOT / "build" / "c6" / "mp3decoder"
RATIOS = {"detector": (2, 10), "standby": (3, 10), "takeover": (25, 10)}   # library times


def _strip(tag: str) -> str:
    return tag.split("}", 1)[-1]


def derive(source: Path = MP3, name: str = "mp3decoder", out: Path = OUT,
           processor: str = "arm7") -> dict:
    """Write the derived file and WCET table of a testbench model; return
    what was derived. `processor` is the processor type of the file's times."""
    from safesadf.model.fsmsadf_input import read_fsmsadf
    if not source.exists():
        raise SystemExit(f"{source} not found: build SDF3 with SafeSADF/tools/build_sdf3.sh")
    f = read_fsmsadf(source)
    times: dict[str, dict[str, int]] = {}            # actor -> scenario graph -> time
    for s in f.scenarios:
        for a in s.actors:
            times.setdefault(a.name, {})[s.graph] = a.exec_time

    tree = ET.parse(source)
    root = tree.getroot()
    # without XML namespaces: SafeSADF's model reader ignores SDF3's default
    # namespace (uri:sdf3), its independent checker refuses it
    for el in root.iter():
        el.tag = _strip(el.tag)
        for k in [k for k in el.attrib if k.startswith("{")]:
            del el.attrib[k]
    self_loop: set[str] = set()
    for g in root.iter():
        if _strip(g.tag) != "scenariograph":
            continue
        for el in g:
            if _strip(el.tag) == "actor":
                el.set("type", f"{el.get('name')}_{g.get('name').split('-')[-1]}")
            elif _strip(el.tag) == "channel" and el.get("srcActor") == el.get("dstActor"):
                self_loop.add(el.get("srcActor"))
    graph_of = {s.graph: s.graph.split("-")[-1] for s in f.scenarios}
    candidates = [a for a in sorted(times) if a not in self_loop]
    protected = max(candidates, key=lambda a: (max(times[a].values()), a))

    out.mkdir(parents=True, exist_ok=True)
    tree.write(out / f"{name}.xml", xml_declaration=True, encoding="UTF-8")
    rows = []
    for a in sorted(times):
        for g, t in sorted(times[a].items()):
            key = f"{a}_{graph_of[g]}"
            rows.append((key, t))
            if a == protected:
                for kind, (num, den) in RATIOS.items():
                    rows.append((f"{kind}_{key}", round(t * num / den)))
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f"<!-- Derived by derive_sdf3.py from SDF3's {source.name}: execution times as",
             f"     shipped with SDF3 ({processor}), per actor and scenario; the keys of the duplex",
             f"     standby of {protected} take the ratios of SafeSADF's library times",
             "     (illustrative). Not part of the repository. -->",
             "<WCET_table>"]
    for key, t in rows:
        lines.append(f'  <mapping task_type="{key}"><wcet processor="default" mode="default" '
                     f'wcet="{t}"/></mapping>')
    lines.append("</WCET_table>")
    (out / "WCETs.xml").write_text("\n".join(lines) + "\n")
    return {"file": out / f"{name}.xml", "wcet": out / "WCETs.xml", "protected": protected,
            "scenarios": [s.name for s in f.scenarios], "actors": len(times),
            "self_loops": sorted(self_loop)}


if __name__ == "__main__":
    d = derive()
    print(f"mp3decoder: {d['actors']} actors, scenarios {d['scenarios']}, "
          f"protected {d['protected']} -> {d['file'].parent.relative_to(paths.ROOT)}")
    sys.exit(0)
