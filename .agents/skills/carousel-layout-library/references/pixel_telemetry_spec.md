# Pixel-by-Pixel Layout Telemetry Specification

All spatial telemetry in `design_system/layouts/` is computed deterministically via `carousel_engine.design_system.analyzer.measure_slide_pixels` (Pillow RGBA/RGB scan + Canny structural edge detection):

1. **Outer Safe Margin Detection (`margin_top_pct`, `margin_right_pct`, `margin_bottom_pct`, `margin_left_pct`):**
   Median background RGB is sampled from all four corners (`100x125` normalized scan). Every pixel exceeding Manhattan delta `> 32` forms the active foreground bounding box `fg_bbox`.
2. **True Canvas Whitespace % (`whitespace_pct`):**
   Percentage of total slide pixels matching the dominant corner canvas tone within Manhattan delta `<= 36`.
3. **Canny Edge Density (`edge_density_pct`):**
   Top-12% autocontrasted contour map from `extract_canny_edges` measuring typography weight, card borders, and UI complexity.
4. **4-Band Vertical Rhythm (`band_activity`):**
   - `header` (`y=0.00..0.16`): Top badge, slide index counter, brand wordmark.
   - `headline` (`y=0.16..0.60`): Primary hook/claim display corridor.
   - `visual_body` (`y=0.58..0.88`): Diagrams, nested cards, charts, or hero 3D props.
   - `footer` (`y=0.88..1.00`): Author handle + swipe arrow indicator.
5. **Vertical Column Split Detection (`split_columns`):**
   Scans horizontal foreground density across `y=0.22..0.84`; a center column valley `< 8%` flanked by `> 24%` left/right peaks flags a `split-comparison` frame.
