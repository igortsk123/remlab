
---
Rebuild task (these lines override the rules above wherever they differ)
- You get two pictures of one sheet. Picture 1: the whole sheet. Picture 2: an enlarged crop of it around the one apartment to trace; picture 2 is {W} x {H} pixels. Trace that apartment only. No earlier plan is given: build the plan from scratch.
- All lengths are PIXELS of picture 2 (x right, y down, origin = the top-left corner of picture 2), not metres: write "units": "px". Wall coordinates and thickness, opening offset and width, room polygons, furniture center and size are all in these pixels. Do not move the origin to the apartment's corner. Room "area" stays in m2 as printed. Add a top-level number "px_per_m": your estimate of pixels of picture 2 per metre, from the printed dimensions or room areas.
- Work in this order. (1) List the rooms of this apartment. (2) For every pair of neighbouring rooms decide where their common boundary runs, and find the entrance door of the apartment. (3) Build ONE wall graph: a wall shared by two rooms is one wall entity, not two; walls that meet share exactly equal endpoint coordinates; where a wall ends on the side of another wall, split the other wall at that node. (4) Make every room polygon a closed contour through the graph nodes.
- Give the entrance door the id "d_entrance".
