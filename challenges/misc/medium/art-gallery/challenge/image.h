#pragma once

#include <stddef.h>
#include <stdint.h>

#include "repr.h"

canvas_t generate_image_triangles(
    image_t* image,
    const uint32_t seed,
    const uint32_t triangle_per_try,
    const uint32_t number_of_triangles
);

// Renders the canvas to a NUL-terminated SVG string, which the caller has to free.
// The `metadata` strings are XML-escaped and written both into a `<metadata>`
// element and as visible `<text>` lines. Returns NULL on failure (invalid
// arguments, allocation failure or the output growing too large).
char* render_image_to_svg(canvas_t* canvas, const char* const* metadata, size_t metadata_count);
