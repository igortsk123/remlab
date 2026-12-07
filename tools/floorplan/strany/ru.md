Russian floor plan conventions (mandatory)

Which apartment
- If no apartment is explicitly requested, select the one outlined in colour (often red), colour-filled or drawn bolder. If none is highlighted, select the closest match to the supplied apartment total area; record unresolved selection in meta.notes.
- Use the large apartment plan when a small floor overview accompanies it.

Doors and openings
- Establish this sheet's door symbols first; interpret other openings by analogy.
- Recognise doors without arcs: short cross-wall marks at the jambs, a perpendicular stroke through the opening, a frame within the wall thickness, a cross at a balcony opening, or a leaf line extending from a jamb. Treat a perpendicular stroke through a window band as a possible balcony door beside the window.
- On sheets using door arcs, classify an opening without any door sign as a passage. On sheets without arcs, classify an empty door-width gap as a door. Without door signs, classify an opening about 1.5 door widths or wider, an arch or an open niche as a passage.
- Treat two leaves, even unequal, in one opening as one wide door. Recognise sliding and folding leaves drawn along the wall as doors. Treat two successive doors in the same entrance opening as one entrance.
- Use printed door widths when available. Otherwise use 0.8 m for interior doors, 0.7 m for bathroom/WC doors, 0.9 m for the entrance and 0.7 m for balcony doors. Preserve drawn widths for double doors, doors clearly wider than 1.2 m and passages.
- Identify one apartment entrance, excluding balcony doors, and give it id "d_entrance". Expect its wall usually to have no windows.
- Check that every room has an entrance. Reinspect missing entrances for the symbols above; report unresolved rooms in meta.notes without inventing doors. Exclude dimension lines, extension lines, leaders and ticks from door symbols.

Windows
- Recognise three thin parallel lines, two lines inside a narrow rectangle, white or blue strips in dark walls, frames matching the wall colour, and dark gaps on inverted sheets as window symbols.
- Interpret a broad light band containing only frames or cross-strokes as a thick exterior wall with openings, not floor.
- Use equal widths for visually matching windows serving the same room category: living rooms/bedrooms, kitchens, or bathrooms/utility rooms. Exempt floor-length, panoramic and corner windows and balcony glazing; do not infer additional windows.
- Treat two or more adjacent windows along an oblique (non-90°) or curved exterior wall section as continuous glazing across that entire section. Represent it with adjoining window openings on the respective host wall segments.
- Treat stepped jambs or rebates as parts of one window.

Balcony and loggia
- Identify a small, usually narrow exterior space beyond the apartment's windows, connected through a wall containing a window and often a door, as a balcony or loggia even without a label. Make it a separate room only when a wall separates it from the interior.
- If a thinner wall lies outside the wall containing the windows, identify the space between them as "Балкон"; retain "Лоджия" when printed.
- Distinguish a recessed loggia from a projecting balcony using the drawing and building form; expect their outer walls often to be thinner than the building walls.
- Glaze the outer side unless an open railing is clearly drawn. For an open railing, use wall.height of 1.0.
- Read balcony/loggia pairs such as "4,1/1,2" as actual/reduced area; use the first number as room.area. Recognise reduction factors of 0.3 for balconies and 0.5 for loggias.

Walls
- Interpret thick lines or dark bands as load-bearing walls and thin double lines as partitions. Expect usually one or two main wall thicknesses, with thinner balcony walls; retain measured differences.
- Interpret two unfilled thin lines 0.5–0.7 m from a wall as a built-in wardrobe, not another wall.
- Use approximately 0.40 m exterior and 0.15 m interior thickness only as measurement checks.

Labels
- Read "1/5,5" as room number/area in m2. Match an external "8/0,9" to room "8" when the annotation would not fit inside. Expect these fractions to be larger than wall dimensions on hand-drawn plans.
- Interpret "1ж" and "2ж" as living rooms, Roman numerals I–XI as auxiliary rooms, and "С/У" or "S/U" as a bathroom/WC.
- If no bathroom/WC is identified by a label or fixture symbol, name the smallest apartment room "Санузел". Exclude balconies, loggias, cupboards and shafts from this selection.
- Treat large or bold "2/54,5" or "2 35,3/65,3 (66,5)" as apartment summaries, and "№309" or "№310" as apartment numbers.
- Read an underlined number inside a room as its area even without "м²". Read "H=2,55" as ceiling height and store it in level.height.

Scale
- Establish scale from printed dimensions, then printed room areas, then the apartment total area; use an interior door of 0.8 m only as the last resort.
- Apply a dimension alongside a wall to that wall; stop at the bend when the dimension covers only the segment before it. A printed room dimension is usually the clear length between wall faces (on construction drawings with grid axes it may run between axes): your centreline coordinates are longer than a clear dimension by half a wall thickness at each end.
- Check the scope of an apartment total: modern statutory totals exclude balconies and loggias, while older BTI totals may include their reduced areas.

Typical layout
- Expect the largest room usually to be the living room, often combined with the kitchen. Keep them as one room when no wall separates them, even if their functions have separate labels.
- Identify the entrance hall as a separate room when a partial partition sets it off; extend its boundary to the partition tip. Look for an inner corridor in apartments with three or more rooms.
- Accept an apartment consisting of one room and a bathroom/WC.
- Treat a staircase as communal unless the apartment is duplex. In a 3D view where walls are drawn with height, trace walls (and their pixel points) where they meet the floor; this is not the same as a photo taken at an angle ("sheet_view").

Drafting conventions
- Exclude columns, shafts and ventilation ducts from rooms. Treat a small closed service contour without a door as a shaft; do not require an entrance.
- Recognise circled letters or numbers at dash-dot line ends as building grid axes, and "Д1" or "ОК1" as door/window marks.
- Infer dimension units from the sheet: construction drawings commonly use millimetres ("3600"), BTI plans metres. Distinguish grid-axis spacing from clear room dimensions, and level marks such as "+2,800" or "±0,000" from ceiling heights.
- Consult BTI stamps when interpreting red alteration marks; do not override the apartment-selection rule above.
