
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "image.h"
#include "repr.h"

static float orient(point_t a, point_t b, point_t p) {
    return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
}

static bool is_in_triangle(point_t point, triangle_t triangle) {
    float e0 = orient(triangle.a, triangle.b, point);
    float e1 = orient(triangle.b, triangle.c, point);
    float e2 = orient(triangle.c, triangle.a, point);

    return (e0 >= 0 && e1 >= 0 && e2 >=0) || (e0 <= 0 && e1 <= 0 && e2 <=0);
}

static float frandf() {
    return (float) rand() / (float) RAND_MAX;
}

static triangle_t random_triangle(uint32_t width, uint32_t height, float scale) {
    point_t middle_point = (point_t) {
        .x = (float) width * frandf(),
        .y = (float) height * frandf(),
    };

    point_t min = (point_t) {.x = 0.0, .y = 0.0};
    point_t max = (point_t) {.x = (float) width, .y = (float) height};

    point_t offset_a = (point_t) {.x = frandf(), .y = frandf()};
    point_t offset_b = (point_t) {.x = frandf(), .y = frandf()};
    point_t offset_c = (point_t) {.x = frandf(), .y = frandf()};

    point_t a = point_add(middle_point, point_scale(offset_a, scale));
    point_t b = point_add(middle_point, point_scale(offset_b, scale));
    point_t c = point_add(middle_point, point_scale(offset_c, scale));

    return (triangle_t) {
        .a = point_clamp(min, a, max),
        .b = point_clamp(min, b, max),
        .c = point_clamp(min, c, max),
    };
}

static rect_t bounding_rect(triangle_t triangle) {
    float offset_x = fminf(fminf(triangle.a.x, triangle.b.x), triangle.c.x);
    float offset_y = fminf(fminf(triangle.a.y, triangle.b.y), triangle.c.y);
    float max_x = fmaxf(fmaxf(triangle.a.x, triangle.b.x), triangle.c.x);
    float max_y = fmaxf(fmaxf(triangle.a.y, triangle.b.y), triangle.c.y);

    return (rect_t) {
        .offset = {.x = offset_x, .y = offset_y},
        .dimensions = {.x = max_x - offset_x, .y = max_y - offset_y}
    };
}

static rgb_t triangle_sample_color(image_t* image, triangle_t triangle) {
    rect_t box = bounding_rect(triangle);

    uint32_t min_x = (uint32_t) box.offset.x;
    uint32_t min_y = (uint32_t) box.offset.y;
    uint32_t max_x = (uint32_t) fminf((float) image->width, ceilf(box.offset.x + box.dimensions.x));
    uint32_t max_y = (uint32_t) fminf((float) image->height, ceilf(box.offset.y + box.dimensions.y));

    uint64_t pixels = 0;
    uint64_t sum_r = 0;
    uint64_t sum_g = 0;
    uint64_t sum_b = 0;

    for (uint32_t y = min_y; y < max_y; y++) {
        // todo: calculate the first x in the triangle and then break on exit.
        for (uint32_t x = min_x; x < max_x; x++) {
            point_t p = (point_t) {.x = (float) x + 0.5f, .y = (float) y + 0.5f};
            if (is_in_triangle(p, triangle)) {
                rgb_t pixel = image->buffer[(size_t) y * image->width + x];
                pixels++;
                sum_r += pixel.r;
                sum_g += pixel.g;
                sum_b += pixel.b;
            }
        }
    }

    // Triangles covering no pixel centre (slivers, or clamped onto an edge)
    // have no colour to sample; they also score 0, so any colour is fine.
    if (pixels == 0) {
        return (rgb_t) {.r = 0, .g = 0, .b = 0};
    }

    return (rgb_t) {
        .r = (unsigned char) (sum_r / pixels),
        .g = (unsigned char) (sum_g / pixels),
        .b = (unsigned char) (sum_b / pixels),
    };
}

static float geometric_distance(rgb_t a, rgb_t b) {
    float dist_r = (float) a.r - (float) b.r;
    float dist_g = (float) a.g - (float) b.g;
    float dist_b = (float) a.b - (float) b.b;

    return dist_r * dist_r + dist_g * dist_g + dist_b * dist_b;
}

static float calculate_score(
    image_t* image,
    image_t* current_state,
    triangle_t triangle
) {
    rect_t box = bounding_rect(triangle);

    uint32_t min_x = (uint32_t) box.offset.x;
    uint32_t min_y = (uint32_t) box.offset.y;
    uint32_t max_x = (uint32_t) fminf((float) image->width, ceilf(box.offset.x + box.dimensions.x));
    uint32_t max_y = (uint32_t) fminf((float) image->height, ceilf(box.offset.y + box.dimensions.y));

    float score = 0.0f;
    for (uint32_t y = min_y; y < max_y; y++) {
        for (uint32_t x = min_x; x < max_x; x++) {
            point_t point = (point_t) {.x = (float) x + 0.5f, .y = (float) y + 0.5f};
            if (is_in_triangle(point, triangle)) {
                size_t offset = (size_t) image->width * (uint32_t) y + (uint32_t) x;
                rgb_t target = image->buffer[offset];
                rgb_t current = current_state->buffer[offset];
                score += geometric_distance(triangle.color, target);
                score -= geometric_distance(triangle.color, current);
            }
        }
    }

    return score;
}

static triangle_t hill_climb(
    image_t* image,
    image_t* current_state,
    triangle_t best,
    float* best_score,
    int node
) {
    float hill_climb_step = 64.0;
    while (hill_climb_step > 0.5) {
        float shift = frandf() * hill_climb_step;
        triangle_t next_try = best;
        point_t* point =  node == 0 ? &next_try.a :  node == 1 ? &next_try.b : &next_try.c;

        if (rand() & 1) {
            point->x += shift;
        } else {
            point->y += shift;
        }

        next_try.color = triangle_sample_color(image, next_try);
        float new_score = calculate_score(image, current_state, next_try);
        if (new_score < *best_score) {
            *best_score = new_score;
            best = next_try;
            hill_climb_step *= 2.0;
        } else {
            hill_climb_step /= 4.0;
        }
    }

    return best;
}

static triangle_t generate_triangle(
    image_t* image,
    image_t* current_state,
    const uint32_t triangle_per_try,
    const float scale
) {
    triangle_t best = random_triangle(image->width, image->height, scale);
    best.color = triangle_sample_color(image, best);
    float best_score = calculate_score(image, current_state, best);

    for (uint32_t i = 0; i < triangle_per_try; i++) {
        triangle_t next_try = random_triangle(image->width, image->height, scale);
        next_try.color = triangle_sample_color(image, next_try);
        float new_score = calculate_score(image, current_state, next_try);

        if (new_score < best_score) {
            best_score = new_score;
            best = next_try;
        }
    }

    hill_climb(image, current_state, best, &best_score, 0);
    hill_climb(image, current_state, best, &best_score, 1);
    hill_climb(image, current_state, best, &best_score, 2);

    return best;
}

static rgb_t calculate_average_color(image_t* image) {
    uint32_t r = 0;
    uint32_t g = 0;
    uint32_t b = 0;

    uint32_t pixel_count = image->width * image->height;
    for (uint32_t i = 0; i < pixel_count; i++) {
        rgb_t pixel = image->buffer[i];
        r += pixel.r;
        g += pixel.g;
        b += pixel.b;
    }

    return (rgb_t) {
        .r = (unsigned char) (r / pixel_count),
        .g = (unsigned char) (g / pixel_count),
        .b = (unsigned char) (b / pixel_count),
    };
}

static void draw_triangle(image_t* image, triangle_t triangle) {
    rect_t box = bounding_rect(triangle);

    uint32_t min_x = (uint32_t) box.offset.x;
    uint32_t min_y = (uint32_t) box.offset.y;
    uint32_t max_x = (uint32_t) fminf((float) image->width, ceilf(box.offset.x + box.dimensions.x));
    uint32_t max_y = (uint32_t) fminf((float) image->height, ceilf(box.offset.y + box.dimensions.y));

    for (uint32_t y = min_y; y < max_y; y++) {
        for (uint32_t x = min_x; x < max_x; x++) {
            point_t point = (point_t) {.x = (float) x + 0.5f, .y = (float) y + 0.5f};
            if (is_in_triangle(point, triangle)) {
                size_t offset = (size_t) image->width * (uint32_t) y + (uint32_t) x;
                image->buffer[offset] = triangle.color;
            }
        }
    }
}

float scale_decay(uint32_t index, uint32_t total, float decay) {
    return 1.0 - (float) index / ((float) index + (float) total * decay);
}

canvas_t generate_image_triangles(
    image_t* image,
    const uint32_t seed,
    const uint32_t triangle_per_try,
    const uint32_t number_of_triangles
) {
    if (seed != 0) {
        srand(seed);
    }

    // Setup storage for the triangles on the canvas
    canvas_t canvas = canvas_alloc(number_of_triangles);
    canvas.dimensions = (point_t) {.x = (float) image->width, .y = (float) image->height};
    canvas.output_dimensions = canvas.dimensions;
    canvas.background = calculate_average_color(image);

    // Generate the current state of the image.
    image_t current_state = image_alloc(image->width, image->height);
    for (size_t i = 0; i < (size_t) image->width * image->height; i++) {
        current_state.buffer[i] = canvas.background;
    }

    // Generate new triangles
    float max_scale = (float) image->width > image->height ? image->height : image->width;
    for (uint32_t i = 0; i < number_of_triangles; i++) {
        float scale = max_scale * scale_decay(i, number_of_triangles, 0.1);
        canvas.triangles[i] = generate_triangle(image, &current_state, triangle_per_try, scale);
        draw_triangle(&current_state, canvas.triangles[i]);
    }

    image_free(&current_state);
    return canvas;
}

// Refuse to build SVGs larger than this, so a huge request cannot exhaust memory.
#define SVG_MAX_SIZE ((size_t) 256 * 1024 * 1024)

// A growable, always NUL-terminated string buffer. Once an operation fails
// (allocation, overflow, size limit or formatting error) `failed` stays set and
// all further operations are no-ops.
typedef struct {
    char* data;
    size_t length;
    size_t capacity;
    bool failed;
} svg_buffer_t;

static bool svg_buffer_reserve(svg_buffer_t* buffer, size_t extra) {
    if (buffer->failed) return false;

    // Room for the current content, the new content and the terminating NUL.
    if (extra >= SVG_MAX_SIZE || buffer->length > SVG_MAX_SIZE - extra - 1) {
        buffer->failed = true;
        return false;
    }
    size_t needed = buffer->length + extra + 1;
    if (needed <= buffer->capacity) return true;

    size_t capacity = buffer->capacity ? buffer->capacity : 4096;
    while (capacity < needed) {
        capacity = capacity > SVG_MAX_SIZE / 2 ? SVG_MAX_SIZE : capacity * 2;
    }
    char* data = realloc(buffer->data, capacity);
    if (data == NULL) {
        buffer->failed = true;
        return false;
    }
    buffer->data = data;
    buffer->capacity = capacity;
    return true;
}

static void svg_buffer_append(svg_buffer_t* buffer, const char* text, size_t length) {
    if (!svg_buffer_reserve(buffer, length)) return;
    memcpy(buffer->data + buffer->length, text, length);
    buffer->length += length;
    buffer->data[buffer->length] = '\0';
}

static void svg_buffer_printf(svg_buffer_t* buffer, const char* format, ...) {
    if (!svg_buffer_reserve(buffer, 0)) return;

    va_list args;
    va_start(args, format);
    va_list args_copy;
    va_copy(args_copy, args);
    int written = vsnprintf(buffer->data + buffer->length, buffer->capacity - buffer->length, format, args);
    va_end(args);

    if (written < 0) {
        buffer->failed = true;
    } else if ((size_t) written >= buffer->capacity - buffer->length) {
        // Did not fit: grow to the exact size and format again.
        if (svg_buffer_reserve(buffer, (size_t) written)) {
            int rewritten = vsnprintf(buffer->data + buffer->length, buffer->capacity - buffer->length, format, args_copy);
            if (rewritten < 0 || (size_t) rewritten != (size_t) written) {
                buffer->failed = true;
            } else {
                buffer->length += (size_t) written;
            }
        }
    } else {
        buffer->length += (size_t) written;
    }
    va_end(args_copy);
}

// Decodes one UTF-8 sequence from `text`. Returns the number of bytes consumed
// (at least 1 if `remaining` > 0) and stores the code point, or 0xFFFFFFFF if
// the sequence is invalid (overlong, surrogate, out of range or truncated).
static size_t utf8_decode(const unsigned char* text, size_t remaining, uint32_t* code_point) {
    *code_point = 0xFFFFFFFF;
    unsigned char first = text[0];
    if (first < 0x80) {
        *code_point = first;
        return 1;
    }

    size_t length;
    uint32_t value;
    uint32_t minimum;
    if ((first & 0xE0) == 0xC0) {
        length = 2; value = first & 0x1F; minimum = 0x80;
    } else if ((first & 0xF0) == 0xE0) {
        length = 3; value = first & 0x0F; minimum = 0x800;
    } else if ((first & 0xF8) == 0xF0) {
        length = 4; value = first & 0x07; minimum = 0x10000;
    } else {
        return 1;
    }

    if (remaining < length) return 1;
    for (size_t i = 1; i < length; i++) {
        if ((text[i] & 0xC0) != 0x80) return 1;
        value = (value << 6) | (text[i] & 0x3F);
    }
    if (value < minimum || value > 0x10FFFF || (value >= 0xD800 && value <= 0xDFFF)) return 1;

    *code_point = value;
    return length;
}

// Appends `text` escaped so that it is safe as XML 1.0 character data or as an
// attribute value. Markup characters become entities (which also covers `]]>`),
// control characters become a space and invalid UTF-8 becomes U+FFFD.
static void svg_buffer_append_escaped(svg_buffer_t* buffer, const char* text) {
    const unsigned char* bytes = (const unsigned char*) text;
    size_t remaining = strlen(text);

    while (remaining > 0 && !buffer->failed) {
        uint32_t code_point;
        size_t consumed = utf8_decode(bytes, remaining, &code_point);

        switch (code_point) {
            case '&': svg_buffer_append(buffer, "&amp;", 5); break;
            case '<': svg_buffer_append(buffer, "&lt;", 4); break;
            case '>': svg_buffer_append(buffer, "&gt;", 4); break;
            case '"': svg_buffer_append(buffer, "&quot;", 6); break;
            case '\'': svg_buffer_append(buffer, "&apos;", 6); break;
            default:
                if (code_point < 0x20 || (code_point >= 0x7F && code_point <= 0x9F)) {
                    svg_buffer_append(buffer, " ", 1);
                } else if (code_point == 0xFFFFFFFF || code_point == 0xFFFE || code_point == 0xFFFF) {
                    svg_buffer_append(buffer, "\xEF\xBF\xBD", 3);
                } else {
                    svg_buffer_append(buffer, (const char*) bytes, consumed);
                }
        }

        bytes += consumed;
        remaining -= consumed;
    }
}

// Converts a dimension to an integer without invoking undefined behavior for
// negative, NaN or huge values.
static uint32_t dimension_to_u32(float value) {
    if (!(value >= 1.0f)) return 0;
    if (value >= 4294967040.0f) return UINT32_MAX;
    return (uint32_t) value;
}

char* render_image_to_svg(canvas_t* canvas, const char* const* metadata, size_t metadata_count) {
    if (canvas == NULL || (metadata_count > 0 && metadata == NULL)) return NULL;
    if (canvas->triangle_count > 0 && canvas->triangles == NULL) return NULL;
    for (size_t i = 0; i < metadata_count; i++) {
        if (metadata[i] == NULL) return NULL;
    }

    // The viewBox uses the canvas size; width and height use the output size,
    // which defaults to the canvas size.
    uint32_t canvas_width = dimension_to_u32(canvas->dimensions.x);
    uint32_t canvas_height = dimension_to_u32(canvas->dimensions.y);
    uint32_t output_width = dimension_to_u32(canvas->output_dimensions.x);
    uint32_t output_height = dimension_to_u32(canvas->output_dimensions.y);
    if (output_width == 0 || output_height == 0) {
        output_width = canvas_width;
        output_height = canvas_height;
    }

    svg_buffer_t svg = {0};
    svg_buffer_printf(&svg, "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    svg_buffer_printf(
        &svg,
        "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"%u\" height=\"%u\" viewBox=\"0 0 %u %u\">\n",
        output_width, output_height, canvas_width, canvas_height
    );

    if (metadata_count > 0) {
        svg_buffer_printf(&svg, "  <metadata>\n");
        for (size_t i = 0; i < metadata_count; i++) {
            svg_buffer_printf(&svg, "    <entry xmlns=\"urn:art-gallery:profile\">");
            svg_buffer_append_escaped(&svg, metadata[i]);
            svg_buffer_printf(&svg, "</entry>\n");
        }
        svg_buffer_printf(&svg, "  </metadata>\n");
    }

    svg_buffer_printf(
        &svg,
        "  <rect width=\"100%%\" height=\"100%%\" fill=\"#%02x%02x%02x\"/>\n",
        canvas->background.r, canvas->background.g, canvas->background.b
    );

    for (uint32_t i = 0; i < canvas->triangle_count && !svg.failed; i++) {
        triangle_t triangle = canvas->triangles[i];
        svg_buffer_printf(
            &svg,
            "  <polygon points=\"%.2f,%.2f %.2f,%.2f %.2f,%.2f\" fill=\"#%02x%02x%02x\"/>\n",
            triangle.a.x, triangle.a.y,
            triangle.b.x, triangle.b.y,
            triangle.c.x, triangle.c.y,
            triangle.color.r, triangle.color.g, triangle.color.b
        );
    }

    // Visible profile lines in the bottom-left corner, in viewBox coordinates.
    if (metadata_count > 0) {
        float short_side = (float) (canvas_width < canvas_height ? canvas_width : canvas_height);
        float font_size = fmaxf(short_side / 40.0f, 8.0f);
        float line_height = font_size * 1.3f;
        svg_buffer_printf(
            &svg,
            "  <g font-family=\"sans-serif\" font-size=\"%.2f\" fill=\"#ffffff\" stroke=\"#000000\" stroke-width=\"%.2f\" paint-order=\"stroke\">\n",
            font_size, font_size / 8.0f
        );
        for (size_t i = 0; i < metadata_count && !svg.failed; i++) {
            float y = (float) canvas_height - font_size * 0.5f - line_height * (float) (metadata_count - 1 - i);
            svg_buffer_printf(&svg, "    <text x=\"%.2f\" y=\"%.2f\">", font_size * 0.5f, y);
            svg_buffer_append_escaped(&svg, metadata[i]);
            svg_buffer_printf(&svg, "</text>\n");
        }
        svg_buffer_printf(&svg, "  </g>\n");
    }

    svg_buffer_printf(&svg, "</svg>\n");

    if (svg.failed) {
        free(svg.data);
        return NULL;
    }
    return svg.data;
}
