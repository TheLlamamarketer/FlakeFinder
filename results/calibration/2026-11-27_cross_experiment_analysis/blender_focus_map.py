"""Run in Blender's Scripting workspace with Text > Run Script.

One Blender unit represents one millimetre. The mesh uses a local origin
and true proportions. To emphasize the tilt, change Z_EXAGGERATION here or
adjust the parent empty's Z scale in Blender. Import into any scene.
"""

import bpy


Z_EXAGGERATION = 1.0

# Original Tango coordinates and Nikon focus values. Z is in micrometres.
# Columns: site, X, Y, reference-aligned Z, raw Z, plane residual, source group.
POINTS = (
    ('top_left', 43.16618780487806, 25.69786393728223, 625.9339288101529, 625.8875217515406, -0.041513327026564184, 0),
    ('top_right', 41.9664, 25.743585714285715, 627.4780171852799, 627.4316101266676, 0.06502452385950619, 0),
    ('bottom_right', 42.01079756097561, 26.942067073170733, 625.6040331826315, 625.5576261240192, 0.03341629313649719, 0),
    ('bottom_left', 43.210402439024385, 26.898204355400697, 623.9887999171002, 623.9423928584879, -0.14172459184510444, 0),
    ('anchor_west', 42.98879024390244, 26.305068292682925, 625.2408740313728, 625.1944669727604, -0.051997873899722435, 0),
    ('anchor_east', 42.187795121951225, 26.336784146341465, 626.3797981524004, 626.3333910937881, 0.12897344278223954, 0),
    ('anchor_north', 42.57370243902438, 25.92079721254355, 626.3029989562774, 626.2565918976651, -0.08365935549545611, 0),
    ('anchor_south', 42.603090243902436, 26.721096864111498, 625.1246600402443, 625.078252981632, -0.03205601180548001, 0),
    ('holdout_1', 42.97399756097561, 25.905609930313588, 625.7632640148825, 625.7168569562701, -0.14367217636424812, 0),
    ('holdout_2', 42.17301219512195, 25.93568606271777, 626.7566914045651, 626.7102843459528, -0.11062979129883388, 0),
    ('holdout_3', 42.202607317073166, 26.736498780487807, 625.7149157033418, 625.6685086447295, 0.07856180890189535, 0),
    ('holdout_4', 43.00330243902439, 26.704697212543554, 624.5557459656183, 624.5093389070059, -0.12315939893790073, 0),
    ('holdout_5', 42.39589268292683, 26.528501219512197, 625.8200382767097, 625.7736312180974, 0.1161777643063715, 0),
    ('corner_1', 47.0071, 21.3505, 627.5947575997512, 627.5368791325336, -0.04132319169502807, 1),
    ('row_edge_1', 43.402509756097565, 21.28489599303136, 632.2776591852853, 632.2197807180677, 0.020085206560111146, 1),
    ('corner_2', 39.60479268292683, 21.427129790940768, 637.0098368841794, 636.9519584169618, 0.19823713728646908, 1),
    ('row_edge_2', 39.553795121951225, 25.433012717770037, 630.9762034863693, 630.9183250191517, 0.07244487756884155, 1),
    ('corner_3', 39.679709756097566, 28.83224599303136, 625.7750802249029, 625.7172017576853, 0.09681033201616174, 1),
    ('row_edge_3', 43.49180975609756, 29.09067456445993, 620.4728926032137, 620.4150141359961, -0.036006576640488674, 1),
    ('corner_4', 47.289304878048775, 28.949015853658533, 616.3368072288555, 616.2789287616379, 0.3825125940339831, 1),
    ('row_edge_4', 47.333, 24.741621428571428, 622.2939743985222, 622.2360959313046, 0.1222673071376903, 1),
    ('interior_01', 41.02678536585366, 21.974631010452963, 634.3290075745684, 634.3290075745684, 0.11817915227334197, 2),
    ('interior_02', 42.86210243902439, 22.907382926829268, 630.3295602473205, 630.3295602473205, -0.1874631147384207, 2),
    ('interior_03', 45.02480243902439, 21.824454355400697, 629.2043062763526, 629.2043062763526, -0.2129646094913369, 2),
    ('interior_04', 46.27660487804878, 23.18045156794425, 625.8107438904564, 625.8107438904564, -0.014061257857861165, 2),
    ('interior_05', 45.54269512195122, 25.00976986062718, 624.0598014596036, 624.0598014596036, 0.04104258641143588, 2),
    ('interior_06', 44.69119024390244, 23.639089721254354, 627.1463874222187, 627.1463874222187, 0.01563986984933763, 2),
    ('interior_07', 42.91449512195122, 24.307684146341465, 628.3959173399892, 628.3959173399892, 0.03217006910222153, 2),
    ('interior_08', 41.2781, 23.365014285714285, 631.9731710909225, 631.9731710909225, 0.15047670615479092, 2),
    ('interior_09', 40.43529512195122, 27.601962717770036, 626.413633384343, 626.413633384343, -0.15045806147441, 2),
    ('interior_10', 41.471704878048776, 28.56580871080139, 623.6592898089674, 623.6592898089674, -0.16725615044526876, 2),
    ('interior_11', 45.609997560975614, 26.808745644599302, 621.1039356122433, 621.1039356122433, -0.14850442002864384, 2),
    ('interior_12', 45.870092682926824, 28.401644076655053, 618.5658137685315, 618.5658137685315, 0.014430237663759726, 2),
)
TRIANGLES = (
    (19, 31, 20),
    (32, 19, 18),
    (32, 31, 19),
    (31, 25, 20),
    (25, 31, 0),
    (31, 3, 0),
    (3, 32, 18),
    (32, 3, 31),
    (17, 30, 18),
    (30, 3, 18),
    (3, 30, 2),
    (26, 25, 0),
    (29, 30, 17),
    (30, 29, 2),
    (29, 17, 16),
    (1, 29, 16),
    (29, 1, 2),
    (15, 28, 16),
    (28, 1, 16),
    (23, 14, 13),
    (7, 3, 2),
    (1, 5, 2),
    (14, 21, 15),
    (21, 28, 15),
    (23, 22, 14),
    (22, 23, 26),
    (22, 21, 14),
    (21, 22, 28),
    (24, 23, 13),
    (23, 24, 26),
    (24, 13, 20),
    (25, 24, 20),
    (26, 24, 25),
    (7, 11, 3),
    (5, 10, 2),
    (10, 5, 12),
    (10, 7, 2),
    (7, 10, 12),
    (9, 5, 1),
    (27, 26, 0),
    (27, 22, 26),
    (28, 27, 1),
    (22, 27, 28),
    (4, 7, 12),
    (4, 11, 7),
    (4, 8, 0),
    (3, 4, 0),
    (11, 4, 3),
    (5, 6, 12),
    (9, 6, 5),
    (6, 4, 12),
    (4, 6, 8),
    (6, 9, 1),
    (8, 6, 0),
    (6, 27, 0),
    (27, 6, 1),
)
CHIP_OUTLINE = (
    (37.18523019624223, 18.60386304440934),
    (37.66579425120839, 31.172993803575473),
    (49.81109659918249, 30.72914222818147),
    (49.345362667296804, 18.242777135728097),
)


def mesh_object(collection, name, vertices, edges=(), faces=()):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, edges, faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def main():
    scene = bpy.context.scene
    collection = bpy.data.collections.new("FlakeFinder | 50× focus | 2026-11-27")
    scene.collection.children.link(collection)
    root = bpy.data.objects.new("Focus map origin | scale Z to exaggerate", None)
    collection.objects.link(root)
    root.empty_display_size = 0.15
    root.scale.z = Z_EXAGGERATION

    count = len(POINTS)
    x0, y0, z0 = (sum(row[i] for row in POINTS)/count for i in (1, 2, 3))
    root["units"] = "1 Blender unit = 1 mm at Z scale 1"
    root["tango_origin_x_mm"] = x0
    root["tango_origin_y_mm"] = y0
    root["focus_origin_um"] = z0
    vertices = [(x-x0, y-y0, (z-z0)/1000) for _, x, y, z, _, _, _ in POINTS]
    surface = mesh_object(collection, "Interpolated focus surface", vertices, faces=TRIANGLES)
    surface.parent = root
    surface.show_wire = True
    surface.show_all_edges = True
    surface["site_names_in_vertex_order"] = " | ".join(row[0] for row in POINTS)
    surface["source_group_codes"] = "0 = earlier interior, 1 = perimeter, 2 = gap sites"
    for name, column, kind in [
        ("tango_x_mm", 1, "FLOAT"), ("tango_y_mm", 2, "FLOAT"),
        ("focus_aligned_um", 3, "FLOAT"), ("focus_raw_um", 4, "FLOAT"),
        ("plane_residual_um", 5, "FLOAT"), ("source_group", 6, "INT"),
    ]:
        attribute = surface.data.attributes.new(name=name, type=kind, domain="POINT")
        attribute.data.foreach_set("value", [row[column] for row in POINTS])

    marker_vertices, marker_edges = [], []
    radius = 0.040
    for x, y, z in vertices:
        start = len(marker_vertices)
        marker_vertices.extend([(x-radius,y,z), (x+radius,y,z), (x,y-radius,z), (x,y+radius,z)])
        marker_edges.extend([(start,start+1), (start+2,start+3)])
    markers = mesh_object(collection, "33 measured sites", marker_vertices, marker_edges)
    markers.parent = root
    markers.show_in_front = True

    outline = mesh_object(collection, "5× chip outline | XY only",
                          [(x-x0, y-y0, 0) for x,y in CHIP_OUTLINE],
                          [(i, (i+1)%len(CHIP_OUTLINE)) for i in range(len(CHIP_OUTLINE))])
    outline.parent = root
    outline.show_in_front = True

    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    surface.select_set(True)
    bpy.context.view_layer.objects.active = surface
    print(f"FlakeFinder imported {count} heights and {len(TRIANGLES)} triangles.")


if __name__ == "__main__":
    main()
