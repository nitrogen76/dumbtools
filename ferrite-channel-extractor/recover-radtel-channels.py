#!/usr/bin/env python3
"""Recover RT-950 Pro stock channels from a Ferrite v1 .fbin backup.

Python 3.9+, standard library only. Never writes to the input or the radio.
Format references:
https://github.com/michael-muir/radtel-rt950pro-chirp-driver/blob/main/docs/memory_map.md
https://ferritefw.dev/dev/codeplug/
https://github.com/kk7ds/chirp/blob/master/chirp/chirp_common.py
"""
import argparse
import csv
import hashlib
import json
import re
import struct
import sys
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

FLASH_SIZE = 4 * 1024 * 1024
CHANNEL_SIZE = 32
ZONE_SIZE = 99
ZONE_COUNT = 10
ZONE_NAMES_OFFSET = 0xC000
# CHIRP's standard DTCS list plus the additional stock Radtel code 645.
DCS_CODES = sorted((23,25,26,31,32,36,43,47,51,53,54,65,71,72,73,74,
    114,115,116,122,125,131,132,134,143,145,152,155,156,162,165,172,174,
    205,212,223,225,226,243,244,245,246,251,252,255,261,263,265,266,271,
    274,306,311,315,325,331,332,343,346,351,356,364,365,371,411,412,413,
    423,431,432,445,446,452,454,455,462,464,465,466,503,506,516,523,526,
    532,546,565,606,612,624,627,631,632,645,654,662,664,703,712,723,731,
    732,734,743,754))
CSV_FIELDS = ['Location','Name','Frequency','Duplex','Offset','Tone',
    'rToneFreq','cToneFreq','DtcsCode','DtcsPolarity','RxDtcsCode','CrossMode',
    'Mode','TStep','Skip','Power','Comment']

@dataclass(frozen=True)
class Tone:
    kind: str = ''
    value: int = 0  # CTCSS tenths of Hz, or DCS decimal representation of octal digits
    inverted: bool = False

    def ferrite(self):
        if self.kind == 'DTCS':
            return 0x8000 | (int(self.inverted) << 14) | int(str(self.value), 8)
        return self.value

@dataclass(frozen=True)
class Channel:
    number: int
    zone: int
    name: str
    original_name: str
    rx: int  # 10 Hz units
    tx: Optional[int]
    rx_tone: Tone
    tx_tone: Tone
    power: int  # stock: 0 high, 1 middle, 2 low
    mode: str
    skip: bool
    busy_lockout: bool


def read_backup(path):
    """Only accept a verified stock-format 4 MiB flash payload."""
    with zipfile.ZipFile(path) as archive:
        if archive.namelist().count('manifest.json') != 1:
            raise ValueError('missing or duplicate manifest.json')
        if archive.getinfo('manifest.json').file_size > 65536:
            raise ValueError('manifest too large')
        manifest = json.loads(archive.read('manifest.json'))
        if manifest.get('format') != 'ferrite-backup' or manifest.get('version') != 1:
            raise ValueError('unsupported backup format/version (expected ferrite-backup v1)')
        spi = manifest['spi']
        name = spi['file']
        if name != 'spi.bin' or archive.namelist().count(name) != 1:
            raise ValueError('expected exactly one spi.bin entry')
        if spi['bytes'] != FLASH_SIZE or archive.getinfo(name).file_size != FLASH_SIZE:
            raise ValueError('unexpected SPI image size; only 4 MiB RT-950 Pro supported')
        data = archive.read(name)  # zipfile validates archive CRC as well
    if len(data) != FLASH_SIZE:
        raise ValueError('truncated flash image')
    if hashlib.sha256(data).hexdigest() != spi['sha256'].lower():
        raise ValueError('SPI SHA-256 mismatch')
    if f'{zlib.crc32(data):08X}' != spi['crc32'].upper():
        raise ValueError('SPI CRC32 mismatch')
    # Marker is all FF in a stock backup; refuse unknown/Ferrite-marked images.
    marker = manifest.get('marker')
    if marker is not None and marker.lower() != 'f' * 32:
        raise ValueError('backup marker is not stock/erased; refusing to guess the layout')
    return manifest, data


def bcd(raw):
    digits = raw[::-1].hex()
    if not digits.isdecimal():
        raise ValueError(f'invalid BCD frequency {raw.hex()}')
    value = int(digits)
    # Conservative sanity bounds for this radio layout. Never guess a frequency.
    if not 100_000 <= value <= 130_000_000:
        raise ValueError(f'implausible frequency {value * 10} Hz')
    return value


def stock_tone(value):
    if value == 0:
        return Tone()
    if 1 <= value <= 2 * len(DCS_CODES):
        return Tone('DTCS', DCS_CODES[(value - 1) % len(DCS_CODES)], value > len(DCS_CODES))
    if 600 <= value <= 2600:
        return Tone('Tone', value)
    raise ValueError(f'unrecognized stock tone 0x{value:04x}')


def stock_name(raw):
    return re.split(b'[\x00\xff]', raw, maxsplit=1)[0].decode('gb2312', errors='replace')


def safe_name(name, default):
    # Ferrite v2 names accept printable ASCII only. Don't silently drop a name.
    return ''.join(c if 32 <= ord(c) <= 126 else '-' for c in name)[:16].strip() or default


def parse_flash(data):
    channels, warnings = [], []
    names = {}
    for z in range(ZONE_COUNT):
        i = ZONE_NAMES_OFFSET + z * 16
        original = stock_name(data[i:i+12])
        names[z+1] = safe_name(original, f'Zone {z+1}')
        if original and names[z+1] != original:
            warnings.append(f'Zone {z+1}: name normalized from {original!r} to {names[z+1]!r}')
    for i in range(ZONE_SIZE * ZONE_COUNT):
        r = data[i*CHANNEL_SIZE:(i+1)*CHANNEL_SIZE]
        if r[:4] in (b'\x00'*4, b'\xff'*4):
            continue
        try:
            rx = bcd(r[:4]); tx = None if r[4:8] == b'\xff'*4 else bcd(r[4:8])
            rx_tone, tx_tone = map(stock_tone, struct.unpack_from('<HH', r, 8))
            power = r[14] & 15
            if power not in (0,1,2):
                raise ValueError(f'unrecognized power {power}')
            original = stock_name(r[20:32]); name = safe_name(original, f'CH {i+1}')
            if name != original:
                warnings.append(f'Channel {i+1}: name normalized from {original!r} to {name!r}')
            flag = r[15]
            mode = 'AM' if flag & 1 else 'NFM' if flag & 0x40 else 'FM'
            if r[12] & 15 or r[13] & 15 or r[14] & 0xf0 or flag & 0xb0:
                warnings.append(f'Channel {i+1}: stock-specific signaling/security/FHSS flags not migrated')
            channels.append(Channel(i+1, i//ZONE_SIZE+1, name, original, rx, tx,
                                    rx_tone, tx_tone, power, mode, not bool(flag&4), bool(flag&8)))
        except ValueError as exc:
            raise ValueError(f'Channel slot {i+1}: {exc}; no output written') from exc
    if not channels:
        raise ValueError('no programmed channels found; verify this is a stock RT-950 Pro backup')
    # Preserve suspicious data, but make it visible before writing to the radio.
    seen = {}
    for ch in channels:
        key = (ch.zone, ch.rx, ch.tx, ch.rx_tone, ch.tx_tone)
        if key in seen:
            warnings.append(f'Channels {seen[key]} and {ch.number}: same frequencies and tones in zone {ch.zone}')
        else:
            seen[key] = ch.number
        if ch.tx is not None and 16_240_000 <= ch.rx <= 16_255_000:
            warnings.append(f'Channel {ch.number} ({ch.name}): weather-band channel is not marked receive-only in stock')
        if 'RP' in ch.name.upper() and ch.tx == ch.rx:
            warnings.append(f'Channel {ch.number} ({ch.name}): repeater-like name but RX equals TX')
    return channels, names, warnings


def mhz(value):
    return f'{value // 100000}.{value % 100000:05d}0'


def step(rx):
    # Original channel record does not encode a step. Use a conventional grid.
    if rx % 1250 == 0: return 12.5,10
    if rx % 500 == 0: return 5.0,6
    if rx % 625 == 0: return 6.25,7
    if rx % 250 == 0: return 2.5,5
    return 5.0,6  # fallback; does not round or change stored RX/TX


def csv_row(ch, names, renumber=False):
    rt, tt = ch.rx_tone, ch.tx_tone
    if not rt.kind and not tt.kind: tm = ''
    elif tt.kind == 'Tone' and not rt.kind: tm = 'Tone'
    elif tt.kind == rt.kind == 'Tone' and tt.value == rt.value: tm = 'TSQL'
    elif tt.kind == rt.kind == 'DTCS' and tt.value == rt.value: tm = 'DTCS'
    else: tm = 'Cross'
    cross = f'{tt.kind}->{rt.kind}' if tm == 'Cross' else 'Tone->Tone'
    offset = 0 if ch.tx is None else ch.tx-ch.rx
    duplex = 'off' if ch.tx is None else '+' if offset>0 else '-' if offset<0 else ''
    if ch.tx is not None and abs(offset)>1_000_000:
        duplex, offset = 'split', ch.tx
    comment = f'Stock zone {ch.zone}: {names[ch.zone]}'
    if ch.name != ch.original_name: comment += f'; original name: {ch.original_name}'
    if renumber: comment += f'; original channel {ch.number}'
    return dict(zip(CSV_FIELDS,[
        (ch.number-1)%ZONE_SIZE+1 if renumber else ch.number, ch.name, mhz(ch.rx),
        duplex,mhz(abs(offset)),tm,f'{tt.value/10 if tt.kind=="Tone" else 88.5:.1f}',
        f'{rt.value/10 if rt.kind=="Tone" else 88.5:.1f}',
        f'{tt.value if tt.kind=="DTCS" else 23:03d}',
        ('R' if tt.inverted else 'N')+('R' if rt.inverted else 'N'),
        f'{rt.value if rt.kind=="DTCS" else 23:03d}',cross,ch.mode,f'{step(ch.rx)[0]:.2f}',
        'S' if ch.skip else '',{0:'8W',1:'4W',2:'1W'}[ch.power],comment]))


def native_channel(ch):
    mode = {'FM':0,'NFM':1,'AM':2}[ch.mode]
    offset = 0 if ch.tx is None else ch.tx-ch.rx
    split = abs(offset)>1_000_000
    if split: offset = ch.tx
    record = struct.pack('<HHI16sBBHHiBBBBBBB',
        ch.number-1,ch.zone-1,ch.rx,ch.name.encode('ascii').ljust(16,b'\0'),
        mode,int(mode==1),ch.rx_tone.ferrite(),ch.tx_tone.ferrite(),offset,
        2-ch.power,step(ch.rx)[1],10,int(ch.busy_lockout),2 if split else 0,
        int(ch.skip)|(4 if ch.tx is None else 0),0)
    assert len(record)==41
    return {'number':ch.number,'name':ch.name,'record':record.hex()}


def native_zone(number, name):
    rec = struct.pack('<16sBBBBBBHH',name.encode('ascii').ljust(16,b'\0'),
                      1,1,0,0,255,0,65535,65535)
    assert len(rec)==26
    return {'number':number,'name':name,'record':rec.hex()}


def write_csv(path, channels, names, renumber=False):
    with path.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(csv_row(ch,names,renumber) for ch in channels)


def export(out, channels, names, warnings, renumber):
    populated=sorted({ch.zone for ch in channels})
    write_csv(out/'all-channels.csv',channels,names)
    for z in populated:
        slug=re.sub(r'[^A-Za-z0-9_-]+','_',names[z]).strip('_') or 'zone'
        write_csv(out/f'zone-{z}-{slug}.csv',[ch for ch in channels if ch.zone==z],names,renumber)
    # Ferrite requires sequential zone numbers, so retain empty intervening zones.
    zones=[native_zone(z,names[z]) for z in range(1,max(populated)+1)]
    saved=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
    manifest={'format':'ferrite-codeplug','version':2,'created':saved,'console':'recover-radtel-channels/1.0','radio':{},'parts':['channels']}
    part={'format':'ferrite-console-channels','version':2,'saved':saved,'radio':{},'zones':zones,'channels':[native_channel(ch) for ch in channels]}
    with zipfile.ZipFile(out/'recovered-channels.ferrite','w',zipfile.ZIP_DEFLATED) as z:
        for name,value in [('manifest.json',manifest),('channels.json',part)]:
            z.writestr(name,json.dumps(value,indent=2))
    with zipfile.ZipFile(out/'recovered-channels.ferrite') as z:
        if z.testzip() is not None: raise ValueError('generated codeplug failed zip integrity check')
        check=json.loads(z.read('channels.json'))
        if check!=part: raise ValueError('generated codeplug failed JSON round trip')
    counts=Counter(ch.zone for ch in channels)
    text=['RT-950 Pro stock channel recovery',f'{len(channels)} channels recovered.',
          *(f'Zone {n}: {names[n]} ({counts[n]})' for n in populated),'',
          'Open recovered-channels.ferrite in Ferrite Console, or import the CSVs.',
          'The native codeplug includes channels and zones ONLY. It has not been tested on your radio.',
          'Check all settings in Console before writing. The program does not connect to or modify a radio.',
          'Source SPI SHA-256 and CRC32 verified. Original RX/TX values preserved, including unusual settings.',
          'Stock has no per-channel tuning step: chosen defaults; squelch and zone scan behavior use defaults.',
          'Stock-specific signaling, scrambler, FHSS and other unsupported settings are not migrated.',
          'APRS is not automatically enabled from the channel name.',
          'CSV power is stock nominal watts; Ferrite codeplug maps stock High/Mid/Low to Ferrite equivalents.',
          'Per-zone CSV locations: '+('zone-local' if renumber else 'original global')+'; combined CSV and codeplug always retain global numbers.',
          'The stock 645 DCS code and nonstandard CTCSS tones may not be accepted by every importer.',
          '', 'Warnings:'] + (warnings or ['None detected.'])
    (out/'README.txt').write_text('\n'.join(text)+'\n',encoding='utf-8')
    with zipfile.ZipFile(out/'recovered-channel-csvs.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(out.glob('*.csv')): z.write(p,p.name)
        z.write(out/'README.txt','README.txt')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('backup',type=Path,help='stock Ferrite .fbin backup')
    parser.add_argument('-o','--output',type=Path,help='new output directory (default: BACKUP-stem-recovered next to backup)')
    parser.add_argument('--zone-local-numbering',action='store_true',help='number separate zone CSVs 1–99 rather than using original global numbering')
    args=parser.parse_args(argv)
    out=args.output or args.backup.with_suffix('').with_name(args.backup.stem+'-recovered')
    try:
        if out.exists(): raise ValueError(f'output directory already exists: {out} (choose another with -o)')
        _, flash=read_backup(args.backup)
        channels,names,warnings=parse_flash(flash)
        out.parent.mkdir(parents=True,exist_ok=True)
        # Generate in a sibling temporary directory; don't leave partial results on failure.
        with TemporaryDirectory(prefix='.radtel-',dir=out.parent) as tmp:
            stage=Path(tmp)/'export'; stage.mkdir()
            export(stage,channels,names,warnings,args.zone_local_numbering)
            if out.exists(): raise ValueError(f'output directory already exists: {out}')
            stage.rename(out)
        print(f'Recovered {len(channels)} channels from verified SPI flash:')
        for zone,count in sorted(Counter(ch.zone for ch in channels).items()):
            print(f'  Zone {zone}: {names[zone]} ({count})')
        print(f'Output: {out.resolve()}')
        for w in warnings: print(f'Warning: {w}',file=sys.stderr)
        return 0
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, struct.error) as exc:
        print(f'Error: {exc}',file=sys.stderr); return 1

if __name__=='__main__':
    sys.exit(main())
