#ifndef A5_PHOTO_FEATURES_H
#define A5_PHOTO_FEATURES_H

enum {
    A5_FEATURE_LUT = 1U << 0,
    A5_FEATURE_LUT_PREVIEW = 1U << 1,
    A5_FEATURE_LUT_QUICK_SWITCH = 1U << 2,
    A5_FEATURE_ZOOM = 1U << 3,
    A5_FEATURE_CROP = 1U << 4,
    A5_FEATURE_JPEG_RAW = 1U << 5,
    A5_FEATURE_ALL = (1U << 6) - 1U,
    A5_FEATURE_JPEG = A5_FEATURE_LUT | A5_FEATURE_ZOOM | A5_FEATURE_CROP,
    A5_FEATURE_PHOTO_VIEW = A5_FEATURE_LUT_PREVIEW | A5_FEATURE_ZOOM | A5_FEATURE_CROP,
};

/* Private to each preload. Read once before its factory process starts. */
__attribute__((visibility("hidden"))) extern unsigned a5_photo_features;

static inline int a5_photo_feature(unsigned wanted) {
    return (a5_photo_features & wanted) != 0;
}

#endif
