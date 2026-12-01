"""Build web/data in usaciv's data contracts: world → people → extras (lenses, resources, sources)."""

import time

import cityview
import crime
import extras
import infra
import subdivisions
import wonders
import military
import trade
import people
import world

if __name__ == "__main__":
    for name, step in [("world", world.build), ("people", people.build), ("extras", extras.build), ("infra", infra.build), ("cityview", cityview.build), ("subdivisions", subdivisions.build), ("wonders", wonders.build), ("military", military.build), ("trade", trade.build), ("crime", crime.build)]:
        t = time.time()
        print(f"== {name}")
        step()
        print(f"   {time.time() - t:.0f}s")
