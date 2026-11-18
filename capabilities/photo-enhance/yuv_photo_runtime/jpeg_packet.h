#ifndef A5_JPEG_PACKET_H
#define A5_JPEG_PACKET_H
#include <stdint.h>
#include <stddef.h>
typedef struct {const unsigned char *data;size_t size;unsigned width,height;} A5JpegPart;
/* Stock image buffers are 24-byte BE inclusive offset pairs + three JPEGs.
 * They are NOT a standalone JPEG file. */
int a5_jpeg_info(const unsigned char *data,size_t size,unsigned *w,unsigned *h);
int a5_packet_parse(const unsigned char *data,size_t size,A5JpegPart parts[3]);
int a5_packet_build(const A5JpegPart parts[3],unsigned char **data,size_t *size);
int a5_packet_replace_main(const unsigned char *packet,size_t packet_size,
                          const unsigned char *jpeg,size_t jpeg_size,unsigned w,unsigned h,
                          unsigned char **output,size_t *output_size);
#endif
