"""Native source scaffolding/building, independent of installation and devices."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'foundation/runtime'))
from capability_manifest import ABI,API,SLOTS,canonical,decode,identifier,library_name,version


def create(package,slot,output):
    identifier(package)
    if slot not in SLOTS:raise ValueError('unknown native source slot')
    output=Path(output)
    if output.exists():raise ValueError('native project output must be a new directory')
    output.mkdir(parents=True)
    (output/'src').mkdir();(output/'include').mkdir()
    shutil.copyfile(ROOT/'foundation/sdk/include/a5_capability.h',output/'include/a5_capability.h')
    name='liba5_cap_'+package.replace('-','_')+'.so'
    descriptor={'id':package,'version':'0.1.0','kind':'native-capability','api':API,'abi':ABI,
                'slots':[slot],'library':name,'entry':'src/example_slot.c'}
    (output/'capability.json').write_bytes(canonical(descriptor))
    signatures={
      'jpeg-return':'int a5_slot_jpeg_return(A5JpegRequest *request,char *error,size_t error_size)',
      'preview-frame':'int a5_slot_preview_frame(A5PreviewRequest *request,char *error,size_t error_size)',
      'gui-page':'int a5_slot_gui_register(const A5GuiContext *request,char *error,size_t error_size)',
      'device-command':'int a5_slot_device_command(const char *name,const char *input,char *output,size_t capacity,char *error,size_t error_size)',
      'photo-geometry':'int a5_slot_photo_geometry(const A5GeometryRequest *request,A5GeometryResult *result,char *error,size_t error_size)'}
    if slot=='photo-geometry':
        source=(ROOT/'foundation/sdk/templates/native-capability/src/example_slot.c').read_text().replace('sdk-example-geometry',package)
    else:
        source='#include "a5_capability.h"\n'
        source+=f'static const A5CapabilityInfo info={{1,{SLOTS[slot][1]},"{package}","0.1.0"}};\n'
        source+='const A5CapabilityInfo *a5_capability_info(void){return &info;}\n'
        source+=signatures[slot]+'{\n'
        unused={'jpeg-return':['request','error','error_size'],'preview-frame':['request','error','error_size'],
                'gui-page':['request','error','error_size'],'device-command':['name','input','output','capacity','error','error_size']}[slot]
        source+=''.join('(void)'+n+';\n' for n in unused)+'return A5_ENOSYS;\n}\n'
    if slot=='gui-page':
        descriptor['gui_model']='a5-gui-model/v1'
        (output/'capability.json').write_bytes(canonical(descriptor))
        shutil.copyfile(ROOT/'foundation/sdk/include/a5_gui_model.h',output/'include/a5_gui_model.h')
        model=canonical({'schema':'a5-gui-model/v1','pages':[{'id':'hello','title':package,'controls':[{'id':'message','kind':'label','label':'SDK','value':'Own page model'}]}]}).decode().strip()
        source='#include "a5_gui_model.h"\n#include <string.h>\n'
        source+=f'static const A5CapabilityInfo info={{1,4,"{package}","0.1.0"}};\nconst A5CapabilityInfo *a5_capability_info(void){{return &info;}}\n'
        source+='int a5_slot_gui_register(const A5GuiContext *r,char *e,size_t n){(void)e;(void)n;return r->user?A5_EINVAL:0;}\n'
        source+='int a5_slot_gui_model(const char *q,char *out,size_t cap,char *e,size_t n){(void)q;(void)e;(void)n;const char *model='+json.dumps(model)+';if(strlen(model)>=cap)return A5_ESIZE;strcpy(out,model);return 0;}\n'
    (output/'src/example_slot.c').write_text(source)
    (output/'README.md').write_text('# Native capability source\n\nBuild and pack with a5ext. The generated stub is not an installed camera capability.\n')
    return descriptor


def build(source,zig='zig',fixture=False):
    source=Path(source).resolve(strict=True);spec=decode((source/'capability.json').read_bytes())
    identifier(spec['id']);version(spec['version']);name=library_name(spec['library'])
    if spec['api']!=API or spec['abi']!=ABI:raise ValueError('unsupported native source ABI')
    entry=source/spec['entry']
    if (Path(spec['entry']).is_absolute() or '..' in Path(spec['entry']).parts or entry.resolve(strict=True)!=entry
            or not entry.is_file() or entry.suffix!='.c'):raise ValueError('native C entry is indirect or outside the project')
    if subprocess.check_output([zig,'version'],text=True).strip()!='0.16.0':raise ValueError('Zig 0.16.0 is required')
    output=source/'build';output.mkdir(exist_ok=True)
    if output.resolve()!=output:raise ValueError('indirect native output directory')
    target=output/name
    if os.path.lexists(target):raise ValueError('native build output already exists; choose a clean build directory')
    command=[zig,'cc','-shared','-fPIC','-O2','-g0','-Wl,--strip-debug','-Wall','-Wextra','-Werror',
             '-I',str(ROOT/'foundation/sdk/include')]
    if not fixture:command+=['-target','aarch64-linux-gnu','-mbranch-protection=standard']
    subprocess.run([*command,str(entry),'-o',str(target)],check=True)
    return {'library':str(target),'host_fixture':fixture}
