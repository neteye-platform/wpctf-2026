#pragma once

#include <stdint.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    float x;
    float y;
} point_t;

typedef struct {
    point_t offset;
    point_t dimensions;
} rect_t;

point_t point_add(point_t, point_t);
point_t point_scale(point_t, float);
point_t point_clamp(point_t a, point_t p, point_t b);


typedef struct {
    unsigned char r;
    unsigned char g;
    unsigned char b;
} rgb_t;

typedef struct {
    rgb_t color;
    point_t position;
} sample_color_t;

typedef struct {
    point_t a;
    point_t b;
    point_t c;
    rgb_t color;
} triangle_t;

typedef struct {
    point_t dimensions;
    // The size of the rendered SVG (its width and height). The triangles are
    // still in `dimensions` coordinates. If zero, `dimensions` is used.
    point_t output_dimensions;
    rgb_t background;
    uint32_t triangle_count;
    triangle_t* triangles;
} canvas_t;

canvas_t canvas_alloc(const uint32_t);
void canvas_free(canvas_t*);

typedef struct {
    rgb_t* buffer;
    uint32_t width;
    uint32_t height;
} image_t;

image_t image_alloc(uint32_t, uint32_t);
void image_free(image_t*);
