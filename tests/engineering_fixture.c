#include "engineering_gate.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static char page[0xf000], model[0x80], advanced[0x30];
static int labels, hides, pages;
static uint32_t debug_flag = 1;
char __vmt_ArchwayDebugModel;
char __vmt_DeviceTestAdvanced;
char DeviceTestgAdvanced;

void LiveviewLiveviewPage_onShowFactoryText(void *object) {
    assert(object == page);
    ++labels;
}
void CameraCtrlCameraCtrlPage_ShowDebugPage(void *object) {
    assert(object == page);
    ++pages;
}
void CoreGroup__OnSetVisible(void *object, uint8_t visible) {
    assert(object == page + 0xee98 && !visible);
    ++hides;
}
void *CoreView_GetRoot(void *object) {
    return object == page ? page : NULL;
}
void *EwGetAutoObject(void *descriptor, void *type) {
    assert(descriptor == &DeviceTestgAdvanced && type == &__vmt_DeviceTestAdvanced);
    return advanced;
}
void ArchwayDebugModel_onDebugMode(void *object) {
    assert(object == model);
    debug_flag = 2;
}
uint32_t ArchwayDebugModel_OnGetDebugFlag(void *object) {
    assert(object == model);
    return debug_flag;
}

int main(int argc, char **argv) {
    assert(argc == 3);
    int loaded = atoi(argv[1]);
    void *type = &__vmt_ArchwayDebugModel;
    memcpy(model + 0x18, &type, sizeof(type));
    advanced[0x20] = 1;
    a5_engineering_init();
    a5_engineering_slot(model, LiveviewLiveviewPage_onShowFactoryText); /* register the stock debug model */
    A5GuiCallback show = a5_engineering_slot(page, LiveviewLiveviewPage_onShowFactoryText);
    A5GuiCallback open = a5_engineering_slot(page, CameraCtrlCameraCtrlPage_ShowDebugPage);
    show(page);
    open(page);
    assert(hides == 1 && labels == 0 && pages == 0);
    FILE *setting = fopen(argv[2], "w");
    assert(setting);
    fputs("1\n", setting);
    fclose(setting);
    a5_engineering_refresh(1, page);
    a5_engineering_refresh(3100000000ULL, page);
    open(page);
    assert(labels == loaded && pages == loaded && debug_flag == (loaded ? 2U : 1U));
    setting = fopen(argv[2], "w");
    assert(setting);
    fputs("0\n", setting);
    fclose(setting);
    a5_engineering_refresh(4000000000ULL, page);
    open(page);
    assert(hides == 1 + loaded && labels == loaded && pages == loaded);
    return 0;
}
