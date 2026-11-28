#include <errno.h>
#include <zlib.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../image.h"
#include "../png_load.h"

#define DEFAULT_INPUT_PATH "tests/assets/pride-wit.png"
#define DEFAULT_OUTPUT_PATH "target/image.svg"
#define LARGE_TRIANGLE_COUNT 2000

static int parse_u32(const char* text, uint32_t* value) {
    char* end = NULL;
    errno = 0;
    unsigned long parsed = strtoul(text, &end, 10);
    if (errno == ERANGE || text == end || *end != '\0' || parsed > UINT32_MAX) return 0;
    *value = (uint32_t) parsed;
    return 1;
}

#define MAX_SIDE 512

static int failures = 0;

#define CHECK(condition, ...) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "%s:%d: check failed: %s: ", __FILE__, __LINE__, #condition); \
            fprintf(stderr, __VA_ARGS__); \
            fprintf(stderr, "\n"); \
            failures++; \
        } \
    } while (0)

// Reads a whole file into memory. The caller has to free the buffer.
static int read_file(const char* path, unsigned char** buffer, size_t* length) {
    FILE* file = fopen(path, "rb");
    if (file == NULL) {
        perror(path);
        return 0;
    }

    size_t capacity = 1 << 16;
    size_t used = 0;
    unsigned char* data = malloc(capacity);
    while (data != NULL) {
        size_t read = fread(data + used, 1, capacity - used, file);
        used += read;
        if (used < capacity) break;
        capacity *= 2;
        unsigned char* grown = realloc(data, capacity);
        if (grown == NULL) free(data);
        data = grown;
    }

    int ok = data != NULL && !ferror(file);
    fclose(file);
    if (!ok) {
        fprintf(stderr, "Could not read '%s'\n", path);
        free(data);
        return 0;
    }

    *buffer = data;
    *length = used;
    return 1;
}

static int load_png(const char* path, image_t* image, uint32_t* orig_width, uint32_t* orig_height) {
    unsigned char* data = NULL;
    size_t length = 0;
    if (!read_file(path, &data, &length)) return 0;

    const char* error = NULL;
    int ok = png_load_from_memory(data, length, MAX_SIDE, image, orig_width, orig_height, &error);
    if (!ok) fprintf(stderr, "Could not load PNG '%s': %s\n", path, error);
    free(data);
    return ok;
}

// Appends a PNG chunk (length, type, data, CRC) to `out`, returns the new length.
static size_t append_chunk(unsigned char* out, size_t used, const char* type, const unsigned char* data, uint32_t length) {
    out[used++] = (unsigned char) (length >> 24);
    out[used++] = (unsigned char) (length >> 16);
    out[used++] = (unsigned char) (length >> 8);
    out[used++] = (unsigned char) length;
    size_t crc_start = used;
    memcpy(out + used, type, 4);
    used += 4;
    if (length > 0) memcpy(out + used, data, length);
    used += length;
    uint32_t crc = (uint32_t) crc32(0, out + crc_start, (uInt) (used - crc_start));
    out[used++] = (unsigned char) (crc >> 24);
    out[used++] = (unsigned char) (crc >> 16);
    out[used++] = (unsigned char) (crc >> 8);
    out[used++] = (unsigned char) crc;
    return used;
}

// Builds a PNG signature and an IHDR chunk with a valid CRC, but no image data.
static size_t build_header_only_png(unsigned char* out, uint32_t width, uint32_t height) {
    static const unsigned char signature[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
    memcpy(out, signature, sizeof(signature));

    unsigned char ihdr[13] = {
        (unsigned char) (width >> 24), (unsigned char) (width >> 16), (unsigned char) (width >> 8), (unsigned char) width,
        (unsigned char) (height >> 24), (unsigned char) (height >> 16), (unsigned char) (height >> 8), (unsigned char) height,
        8, 6, 0, 0, 0,
    };
    return append_chunk(out, sizeof(signature), "IHDR", ihdr, sizeof(ihdr));
}

static void expect_rejected(const char* name, const unsigned char* data, size_t length, const char* expected_error) {
    image_t image = {0};
    uint32_t orig_width = 123, orig_height = 456;
    const char* error = NULL;
    int ok = png_load_from_memory(data, length, MAX_SIDE, &image, &orig_width, &orig_height, &error);
    CHECK(!ok, "%s was accepted", name);
    CHECK(error != NULL, "%s has no error message", name);
    CHECK(image.buffer == NULL, "%s left a buffer behind", name);
    if (error != NULL && expected_error != NULL) {
        CHECK(strstr(error, expected_error) != NULL, "%s: expected error '%s', got '%s'", name, expected_error, error);
    }
    if (ok) image_free(&image);
}

static void test_rejections(void) {
    unsigned char* png = NULL;
    size_t png_length = 0;
    if (!read_file(DEFAULT_INPUT_PATH, &png, &png_length)) {
        failures++;
        return;
    }

    // Truncated files, in the middle of the image data and right after the signature.
    expect_rejected("truncated PNG", png, png_length / 2, "truncated");
    expect_rejected("signature only", png, 8, "header");
    expect_rejected("short buffer", png, 3, "not a PNG");
    expect_rejected("empty buffer", png, 0, "not a PNG");
    free(png);

    const unsigned char text[] = "This is definitely not a PNG file, just some text.";
    expect_rejected("text", text, sizeof(text), "not a PNG");

    // Valid header, but the data it promises is missing.
    unsigned char header[64];
    size_t header_length = build_header_only_png(header, 1, 1);
    expect_rejected("header without data", header, header_length, "truncated");

    // Headers that claim a size that is too large or empty.
    header_length = build_header_only_png(header, 5000, 5000);
    expect_rejected("5000x5000", header, header_length, "too many pixels");
    header_length = build_header_only_png(header, 0xFFFFFFFF, 0xFFFFFFFF);
    expect_rejected("huge", header, header_length, "too many pixels");
    header_length = build_header_only_png(header, 1, 16 * 1024 * 1024 + 1);
    expect_rejected("tall", header, header_length, "too many pixels");
    header_length = build_header_only_png(header, 0, 10);
    expect_rejected("zero width", header, header_length, "empty");
    header_length = build_header_only_png(header, 10, 0);
    expect_rejected("zero height", header, header_length, "empty");

    // Invalid arguments.
    image_t image = {0};
    CHECK(!png_load_from_memory(NULL, 100, MAX_SIDE, &image, NULL, NULL, NULL), "NULL buffer was accepted");
    CHECK(!png_load_from_memory(header, header_length, 0, &image, NULL, NULL, NULL), "max_side 0 was accepted");
    CHECK(!png_load_from_memory(header, header_length, MAX_SIDE, NULL, NULL, NULL, NULL), "NULL output was accepted");
}

static void test_scaling(void) {
    // A palette image, which is also taller than wide.
    image_t image = {0};
    uint32_t orig_width = 0, orig_height = 0;
    if (!load_png("tests/assets/Mona-Lisa-PNG-89877924.png", &image, &orig_width, &orig_height)) {
        failures++;
        return;
    }
    CHECK(orig_width == 409 && orig_height == 610, "original size is %ux%u", orig_width, orig_height);
    CHECK(image.height == MAX_SIDE && image.width == 343, "scaled size is %ux%u", image.width, image.height);

    canvas_t canvas = generate_image_triangles(&image, 42, 5, 5);
    canvas.output_dimensions = (point_t) {.x = (float) orig_width, .y = (float) orig_height};
    char* svg = render_image_to_svg(&canvas, NULL, 0);
    CHECK(svg != NULL, "could not render");
    if (svg != NULL) {
        CHECK(strstr(svg, "width=\"409\" height=\"610\" viewBox=\"0 0 343 512\"") != NULL, "unexpected SVG root");
    }
    free(svg);
    canvas_free(&canvas);
    image_free(&image);

    // Images that already fit are not scaled.
    unsigned char* data = NULL;
    size_t length = 0;
    if (!read_file(DEFAULT_INPUT_PATH, &data, &length)) {
        failures++;
        return;
    }
    const char* error = NULL;
    CHECK(png_load_from_memory(data, length, 4096, &image, &orig_width, &orig_height, &error), "load failed: %s", error);
    CHECK(image.width == 1806 && image.height == 980 && orig_width == 1806 && orig_height == 980, "unexpected size %ux%u", image.width, image.height);
    image_free(&image);

    // Extreme downscaling keeps both sides at least 1.
    CHECK(png_load_from_memory(data, length, 1, &image, &orig_width, &orig_height, &error), "load failed: %s", error);
    CHECK(image.width == 1 && image.height == 1, "unexpected size %ux%u", image.width, image.height);
    image_free(&image);
    free(data);
}

int main(int argc, char** argv) {
    if (argc > 5) {
        fprintf(stderr, "Usage: %s [input.png [output.svg [triangle-per-try [triangle-count]]]]\n", argv[0]);
        return 2;
    }

    const char* input_path = argc >= 2 ? argv[1] : DEFAULT_INPUT_PATH;
    const char* output_path = argc >= 3 ? argv[2] : DEFAULT_OUTPUT_PATH;
    uint32_t triangle_per_try = 100;
    uint32_t triangle_count = 100;
    if ((argc >= 4 && !parse_u32(argv[3], &triangle_per_try)) ||
        (argc >= 5 && !parse_u32(argv[4], &triangle_count))) {
        fprintf(stderr, "Triangle settings must be unsigned 32-bit integers\n");
        return 2;
    }

    test_rejections();
    test_scaling();
    if (failures > 0) return 1;

    image_t image = {0};
    uint32_t orig_width = 0, orig_height = 0;
    if (!load_png(input_path, &image, &orig_width, &orig_height)) return 1;

    canvas_t canvas = generate_image_triangles(
        &image, 42, triangle_per_try, triangle_count
    );
    // The SVG gets the size of the original PNG, even though the canvas uses the downscaled size.
    canvas.output_dimensions = (point_t) {.x = (float) orig_width, .y = (float) orig_height};

    // Strings that need escaping to stay well-formed XML.
    const char* const metadata[] = {
        "plain string",
        "<&\"'",
        "]]> <script>alert(1)</script>",
        "ctrl:\x01\x08\x1f end, bad utf8: \xff\xc3",
        "unicode: caf\xc3\xa9 \xe2\x9c\x93",
    };
    const size_t metadata_count = sizeof(metadata) / sizeof(metadata[0]);

    char* svg = render_image_to_svg(&canvas, metadata, metadata_count);
    if (svg == NULL) {
        fprintf(stderr, "Could not render image to SVG\n");
        canvas_free(&canvas);
        image_free(&image);
        return 1;
    }

    FILE* output = fopen(output_path, "w");
    if (output == NULL) {
        perror(output_path);
        free(svg);
        canvas_free(&canvas);
        image_free(&image);
        return 1;
    }

    int success = fputs(svg, output) >= 0;
    if (fclose(output) != 0) success = 0;
    if (!success) perror(output_path);
    else fprintf(stdout, "Wrote %ux%u SVG with %u triangles to %s\n",
                  image.width, image.height, canvas.triangle_count, output_path);

    free(svg);
    canvas_free(&canvas);

    // Large triangle counts have to render as well, with the default output size and no metadata.
    // The triangles are synthetic, since generating them under valgrind would take minutes.
    const uint32_t large_counts[] = {LARGE_TRIANGLE_COUNT, 200000};
    for (size_t i = 0; success && i < sizeof(large_counts) / sizeof(large_counts[0]); i++) {
        canvas_t large = canvas_alloc(large_counts[i]);
        large.dimensions = (point_t) {.x = (float) image.width, .y = (float) image.height};
        for (uint32_t j = 0; j < large.triangle_count; j++) {
            float offset = (float) (j % 100);
            large.triangles[j] = (triangle_t) {
                .a = {.x = offset, .y = offset},
                .b = {.x = offset + 1234.5f, .y = offset},
                .c = {.x = offset, .y = offset + 987.25f},
                .color = {.r = (unsigned char) j, .g = (unsigned char) (j >> 8), .b = 7},
            };
        }

        char expected_size[64];
        snprintf(expected_size, sizeof(expected_size), "width=\"%u\" height=\"%u\"", image.width, image.height);

        char* large_svg = render_image_to_svg(&large, NULL, 0);
        if (large_svg == NULL) {
            fprintf(stderr, "Could not render %u triangles to SVG\n", large_counts[i]);
            success = 0;
        } else if (strstr(large_svg, expected_size) == NULL ||
                   strstr(large_svg, "</svg>") == NULL ||
                   strstr(large_svg, "<metadata>") != NULL) {
            fprintf(stderr, "Unexpected SVG for %u triangles\n", large_counts[i]);
            success = 0;
        }
        free(large_svg);
        canvas_free(&large);
    }

    // Invalid arguments are rejected instead of crashing.
    canvas_t empty = {0};
    if (render_image_to_svg(&empty, NULL, 1) != NULL) {
        fprintf(stderr, "Expected NULL metadata with a count to be rejected\n");
        success = 0;
    }

    image_free(&image);
    return success ? 0 : 1;
}
