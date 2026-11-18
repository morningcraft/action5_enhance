#ifndef A5_PHOTO_LUT_H
#define A5_PHOTO_LUT_H

/* Apply a compiled A5LT 3D LUT to a tightly packed NV12 frame.
 * Returns 0 on success and a non-zero value on invalid input or I/O failure. */
int a5_photo_lut_nv12_file(const char *input, const char *output,
                           unsigned w, unsigned h, const char *lut,
                           int strength, int matrix, int limited, int threads);

#endif
