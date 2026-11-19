"""ELF64 little-endian dependency inventory using the section and dynamic tables."""
import struct

def inventory(data):
    if data[:6] != b'\x7fELF\x02\x01':
        raise ValueError('expected ELF64 little-endian binary')
    machine=struct.unpack_from('<H',data,18)[0]
    shoff=struct.unpack_from('<Q',data,40)[0]
    shentsize,shnum=struct.unpack_from('<HH',data,58)
    sections=[struct.unpack_from('<IIQQQQIIQQ',data,shoff+i*shentsize) for i in range(shnum)]
    needed=[]
    for row in sections:
        if row[1]!=6:continue
        strings=sections[row[6]]
        table=data[strings[4]:strings[4]+strings[5]]
        for offset in range(row[4],row[4]+row[5],row[9] or 16):
            tag,value=struct.unpack_from('<qQ',data,offset)
            if tag==1:
                needed.append(table[value:].split(b'\0',1)[0].decode('ascii'))
    return {'machine':machine,'needed':needed,'static':not needed}
