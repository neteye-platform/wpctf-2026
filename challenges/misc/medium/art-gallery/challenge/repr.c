#include <math.h>
#include <stdlib.h>
#include <assert.h>

#include "repr.h"

point_t point_add(point_t a, point_t b) {
    return (point_t) {.x = a.x + b.x, .y = a.y + b.y};
}

point_t point_scale(point_t p, float scale) {
    return (point_t) {.x = p.x *scale, .y = p.y * scale};
}

point_t point_clamp(point_t a, point_t p, point_t b) {
    return (point_t) {
        .x = fmaxf(a.x, fminf(p.x, b.x)),
        .y = fmaxf(a.y, fminf(p.y, b.y)),
    };
}

canvas_t canvas_alloc(const uint32_t triangle_count) {
    triangle_t* triangles = malloc(sizeof(triangle_t) * triangle_count);
    assert(triangles != NULL);

    return (canvas_t) {
        .triangle_count = triangle_count,
        .triangles = triangles
    };
}

void canvas_free(canvas_t* canvas) {
    free(canvas->triangles);
    canvas->triangles = NULL;
    canvas->triangle_count = 0;
}

image_t image_alloc(uint32_t width, uint32_t height) {
    rgb_t* pixels = malloc(sizeof(rgb_t) * width * height);
    return (image_t) {
        .buffer = pixels,
        .width = width,
        .height = height
    };
}

void image_free(image_t* image) {
    free(image->buffer);
    image->buffer = NULL;
    image->width = 0;
    image->height = 0;
}
