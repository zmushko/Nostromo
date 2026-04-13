// =============================================
// Parametric Soap Dish for Wall Ring Holder
// Author: Claude + Andrey
// Material: PETG recommended
// =============================================

// === MAIN PARAMETERS (adjust to your ring) ===
ring_inner_diameter = 60.00;  // measured inner diameter of the chrome ring

// === DERIVED & DESIGN PARAMETERS ===
// Lip (rim) that rests ON TOP of the ring
lip_diameter = 66;            // outer diameter of the lip (wider than ring)
lip_thickness = 2.5;          // vertical thickness of the lip
lip_overhang = (lip_diameter - ring_inner_diameter) / 2;  // ~4.3mm overhang each side

// Bowl that hangs BELOW the ring
bowl_outer_diameter = 58;     // must be < ring_inner_diameter (57.31)
bowl_depth = 18;              // how deep the bowl hangs below the lip
bowl_wall = 2.0;              // wall thickness
bowl_bottom = 2.0;            // bottom thickness

// Transition from lip to bowl
transition_height = 3;        // smooth taper from lip to bowl

// Drainage holes
drain_hole_diameter = 4;      // diameter of drain holes
drain_holes_count = 6;        // number of drain holes in a circle
drain_ring_radius = 15;       // radius of the drain hole circle
center_drain = true;          // add center drain hole

// Edge rounding
$fn = 80;                     // smoothness (increase for final render)

// =============================================
// MODEL
// =============================================

module soap_dish() {
    difference() {
        // Solid body
        union() {
            // Lip/rim - sits on the ring
            translate([0, 0, 0])
                cylinder(h=lip_thickness, d=lip_diameter);
            
            // Transition cone from lip to bowl
            translate([0, 0, -transition_height])
                cylinder(h=transition_height, d1=bowl_outer_diameter, d2=lip_diameter);
            
            // Bowl body
            translate([0, 0, -(bowl_depth - transition_height)])
                cylinder(h=bowl_depth - transition_height, d=bowl_outer_diameter);
        }
        
        // Hollow out the bowl
        translate([0, 0, -(bowl_depth - transition_height) + bowl_bottom])
            cylinder(
                h=bowl_depth + lip_thickness, 
                d=bowl_outer_diameter - bowl_wall * 2
            );
        
        // Inner taper matching the transition
        translate([0, 0, -transition_height + bowl_wall])
            cylinder(
                h=transition_height + lip_thickness,
                d1=bowl_outer_diameter - bowl_wall * 2,
                d2=lip_diameter - bowl_wall * 2
            );
        
        // Drainage holes
        if (center_drain) {
            translate([0, 0, -(bowl_depth - transition_height)])
                cylinder(h=bowl_bottom + 1, d=drain_hole_diameter);
        }
        
        for (i = [0:drain_holes_count-1]) {
            angle = i * 360 / drain_holes_count;
            translate([
                drain_ring_radius * cos(angle),
                drain_ring_radius * sin(angle),
                -(bowl_depth - transition_height)
            ])
                cylinder(h=bowl_bottom + 1, d=drain_hole_diameter);
        }
    }
}

// Render the dish
// Oriented for printing: lip DOWN (flat on bed), bowl UP
// This gives best surface quality on the lip
translate([0, 0, bowl_depth + lip_thickness - transition_height])
    soap_dish();
