#ifndef A5_ENGINEERING_GATE_H
#define A5_ENGINEERING_GATE_H
#include <stdint.h>

typedef void (*A5GuiCallback)(void *);
typedef struct {
    unsigned version;
    int (*enabled)(void);
    void (*observe)(void *object);
    void (*update)(uint64_t now);
} A5EngineeringControls;
typedef const A5EngineeringControls *(*A5EngineeringProvider)(void);

void a5_engineering_init(void);
A5GuiCallback a5_engineering_slot(void *object, A5GuiCallback callback);
void a5_engineering_refresh(uint64_t now, void *liveview);
#endif
