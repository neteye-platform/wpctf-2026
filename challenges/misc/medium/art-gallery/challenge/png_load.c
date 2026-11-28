#include <png.h>
#include <setjmp.h>
#include <stdlib.h>
#include <string.h>

#include "png_load.h"

#define PNG_SIGNATURE_SIZE 8
// Signature, then the IHDR chunk: length (4), type (4), width (4), height (4).
#define PNG_HEADER_SIZE (PNG_SIGNATURE_SIZE + 16)

typedef struct {
    const unsigned char* data;
    size_t length;
    size_t position;
    // Set to a static string before an error is raised. Only ever points to string literals.
    const char* volatile error;
} png_source_t;

static void png_load_on_error(png_structp png, png_const_charp message) {
    (void) message;
    png_longjmp(png, 1);
}

static void png_load_on_warning(png_structp png, png_const_charp message) {
    (void) png;
    (void) message;
}

static void png_load_read(png_structp png, png_bytep out, size_t count) {
    png_source_t* source = png_get_io_ptr(png);
    if (count > source->length - source->position) {
        source->error = "truncated PNG data";
        png_error(png, "read past the end of the buffer");
    }
    memcpy(out, source->data + source->position, count);
    source->position += count;
}

static uint32_t png_load_read_u32(const unsigned char* bytes) {
    return ((uint32_t) bytes[0] << 24) | ((uint32_t) bytes[1] << 16) | ((uint32_t) bytes[2] << 8) | bytes[3];
}

static unsigned char png_load_blend(unsigned char channel, unsigned char alpha) {
    return (unsigned char) ((channel * alpha + 255 * (255 - alpha) + 127) / 255);
}

// Converts RGBA to RGB (blending onto white) and averages every destination
// pixel over the box of source pixels that it covers. Source and destination
// have the same size if no scaling is needed.
static image_t png_load_resize(const unsigned char* rgba, uint32_t width, uint32_t height, uint32_t new_width, uint32_t new_height) {
    image_t image = image_alloc(new_width, new_height);
    if (image.buffer == NULL) {
        return image;
    }

    for (uint32_t dy = 0; dy < new_height; dy++) {
        uint32_t y_begin = (uint32_t) ((uint64_t) dy * height / new_height);
        uint32_t y_end = (uint32_t) ((uint64_t) (dy + 1) * height / new_height);
        for (uint32_t dx = 0; dx < new_width; dx++) {
            uint32_t x_begin = (uint32_t) ((uint64_t) dx * width / new_width);
            uint32_t x_end = (uint32_t) ((uint64_t) (dx + 1) * width / new_width);

            uint64_t sum_r = 0, sum_g = 0, sum_b = 0;
            for (uint32_t y = y_begin; y < y_end; y++) {
                const unsigned char* pixel = rgba + ((size_t) y * width + x_begin) * 4;
                for (uint32_t x = x_begin; x < x_end; x++, pixel += 4) {
                    sum_r += png_load_blend(pixel[0], pixel[3]);
                    sum_g += png_load_blend(pixel[1], pixel[3]);
                    sum_b += png_load_blend(pixel[2], pixel[3]);
                }
            }

            // Both ranges are non-empty, since the new size is never larger than the old size.
            uint64_t count = (uint64_t) (y_end - y_begin) * (x_end - x_begin);
            image.buffer[(size_t) dy * new_width + dx] = (rgb_t) {
                .r = (unsigned char) ((sum_r + count / 2) / count),
                .g = (unsigned char) ((sum_g + count / 2) / count),
                .b = (unsigned char) ((sum_b + count / 2) / count),
            };
        }
    }

    return image;
}

bool png_load_from_memory(
    const unsigned char* buf,
    size_t len,
    uint32_t max_side,
    image_t* out,
    uint32_t* orig_w,
    uint32_t* orig_h,
    const char** err
) {
    const char* dummy_error;
    if (err == NULL) err = &dummy_error;
    *err = NULL;

    if (buf == NULL || out == NULL || max_side == 0) {
        *err = "invalid arguments";
        return false;
    }
    if (len < PNG_SIGNATURE_SIZE || png_sig_cmp(buf, 0, PNG_SIGNATURE_SIZE) != 0) {
        *err = "not a PNG file";
        return false;
    }

    // Check the size from the header before libpng allocates anything.
    if (len < PNG_HEADER_SIZE || memcmp(buf + PNG_SIGNATURE_SIZE + 4, "IHDR", 4) != 0) {
        *err = "missing PNG header";
        return false;
    }
    uint32_t width = png_load_read_u32(buf + PNG_SIGNATURE_SIZE + 8);
    uint32_t height = png_load_read_u32(buf + PNG_SIGNATURE_SIZE + 12);
    if (width == 0 || height == 0) {
        *err = "PNG has an empty dimension";
        return false;
    }
    if ((uint64_t) width * height > PNG_LOAD_MAX_PIXELS) {
        *err = "PNG has too many pixels";
        return false;
    }

    png_source_t source = {.data = buf, .length = len};
    png_structp png = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, png_load_on_error, png_load_on_warning);
    png_infop info = png != NULL ? png_create_info_struct(png) : NULL;
    if (png == NULL || info == NULL) {
        png_destroy_read_struct(&png, &info, NULL);
        *err = "out of memory";
        return false;
    }

    // Modified after `setjmp` and used after a `longjmp`, so these have to be volatile.
    unsigned char* volatile rgba = NULL;
    image_t decoded = {0};

    if (setjmp(png_jmpbuf(png))) {
        free(rgba);
        png_destroy_read_struct(&png, &info, NULL);
        *err = source.error != NULL ? source.error : "invalid or corrupt PNG data";
        return false;
    }

    png_set_read_fn(png, &source, png_load_read);
    png_set_user_limits(png, (png_uint_32) PNG_LOAD_MAX_PIXELS, (png_uint_32) PNG_LOAD_MAX_PIXELS);
#ifdef PNG_CHUNK_MALLOC_MAX_SUPPORTED
    png_set_chunk_malloc_max(png, 1024 * 1024);
#endif
#ifdef PNG_CHUNK_CACHE_MAX_SUPPORTED
    png_set_chunk_cache_max(png, 128);
#endif

    png_read_info(png, info);
    png_uint_32 png_width, png_height;
    int bit_depth, color_type;
    png_get_IHDR(png, info, &png_width, &png_height, &bit_depth, &color_type, NULL, NULL, NULL);
    if (png_width != width || png_height != height) {
        png_error(png, "unexpected size");
    }

    // Normalize everything to 8-bit RGBA.
    if (color_type == PNG_COLOR_TYPE_PALETTE) png_set_palette_to_rgb(png);
    if (color_type == PNG_COLOR_TYPE_GRAY && bit_depth < 8) png_set_expand_gray_1_2_4_to_8(png);
    if (png_get_valid(png, info, PNG_INFO_tRNS)) png_set_tRNS_to_alpha(png);
    if (bit_depth == 16) png_set_scale_16(png);
    if (color_type == PNG_COLOR_TYPE_GRAY || color_type == PNG_COLOR_TYPE_GRAY_ALPHA) png_set_gray_to_rgb(png);
    if (!(color_type & PNG_COLOR_MASK_ALPHA) && !png_get_valid(png, info, PNG_INFO_tRNS)) {
        png_set_add_alpha(png, 0xFF, PNG_FILLER_AFTER);
    }
    int passes = png_set_interlace_handling(png);
    png_read_update_info(png, info);

    if (png_get_rowbytes(png, info) != (size_t) width * 4) {
        png_error(png, "unexpected row size");
    }

    // At most 64 MiB, thanks to the pixel limit.
    rgba = malloc((size_t) width * height * 4);
    if (rgba == NULL) {
        source.error = "out of memory";
        png_error(png, "out of memory");
    }

    // Reading row by row also works for interlaced images, so no array of row pointers is needed.
    for (int pass = 0; pass < passes; pass++) {
        for (uint32_t y = 0; y < height; y++) {
            png_read_row(png, rgba + (size_t) y * width * 4, NULL);
        }
    }
    png_destroy_read_struct(&png, &info, NULL);

    // Only downscale if the longest side is too long, keeping the aspect ratio.
    uint32_t new_width = width;
    uint32_t new_height = height;
    uint32_t longest = width > height ? width : height;
    if (longest > max_side) {
        new_width = (uint32_t) ((uint64_t) width * max_side / longest);
        new_height = (uint32_t) ((uint64_t) height * max_side / longest);
        if (new_width == 0) new_width = 1;
        if (new_height == 0) new_height = 1;
    }

    decoded = png_load_resize(rgba, width, height, new_width, new_height);
    free(rgba);
    rgba = NULL;
    if (decoded.buffer == NULL) {
        *err = "out of memory";
        return false;
    }

    *out = decoded;
    if (orig_w != NULL) *orig_w = width;
    if (orig_h != NULL) *orig_h = height;
    return true;
}
