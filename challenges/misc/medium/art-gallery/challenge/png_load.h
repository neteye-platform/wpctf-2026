#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "repr.h"

// Images with more pixels than this (width * height) are rejected.
#define PNG_LOAD_MAX_PIXELS ((uint64_t) 16 * 1024 * 1024)

// Decodes a PNG from memory. The image is converted to 8-bit RGB with the alpha
// channel blended onto white. If its longest side is larger than `max_side`, it
// is box-filter downscaled (keeping the aspect ratio, each side at least 1).
//
// On success, returns true and `out` owns the pixels (free it with `image_free`).
// `orig_w` and `orig_h` (both optional) receive the size of the PNG before
// downscaling. On failure, returns false, leaves `out` untouched, and `err`
// (optional) points to a static string describing the problem.
bool png_load_from_memory(
    const unsigned char* buf,
    size_t len,
    uint32_t max_side,
    image_t* out,
    uint32_t* orig_w,
    uint32_t* orig_h,
    const char** err
);
