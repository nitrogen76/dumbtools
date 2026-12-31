# Radtel Channel Recovery for Ferrite

Recover the channels and zones from a **stock Radtel RT-950 Pro radio backup** created by Ferrite Console before installing Ferrite firmware.

Ferrite Console creates a full SPI flash backup before replacing the original firmware, but that backup is intended primarily for restoring the radio to stock. This utility extracts the original channel records directly from that backup and converts them into importable CHIRP CSV files and a native Ferrite codeplug. No need to reinstall the stock firmware or connect the radio to the computer.

## Features

- Reads a Ferrite `.fbin` backup directly, without manually extracting the ZIP archive.
- Validates the 4 MiB SPI image against the backup manifest's SHA-256 and CRC32 checksums.
- Recovers up to 990 channel slots across ten stock zones, omitting empty channels.
- Preserves channel numbers, names, RX and TX frequencies, repeater offsets, split frequencies, CTCSS and DCS tones (including polarity and mixed tones), power settings, FM/NFM/AM modes, and scan-skip flags.
- Produces a combined CHIRP CSV, a separate CSV for each populated zone, and a Ferrite version 2 codeplug containing the recovered channels and zones.
- Reports suspicious configurations instead of silently changing them.
- Refuses to overwrite an existing output directory and stages its output to avoid leaving incomplete exports on ordinary failures.

**The tool is read-only with respect to the source backup and never communicates with or writes to a radio.**

## Requirements

- Python 3.9 or later.
- An original stock RT-950 Pro backup created by Ferrite Console in `ferrite-backup` version 1 format, with a 4 MiB `spi.bin` image and checksum manifest.

All dependencies are part of the Python standard library. No `pip install`, CHIRP installation, or radio programming cable is required to run the utility. Ferrite Console is required to import the native codeplug and program the radio.

## Installation

Download `recover-radtel-channels.py` and place it in the same directory as your backup, or anywhere convenient.

On macOS or Linux, optionally make it executable:

```sh
chmod +x recover-radtel-channels.py
```

The script also runs using the Python interpreter directly, including on Windows:

```sh
python3 recover-radtel-channels.py --help
```

On Windows, use `py -3` or `python` instead of `python3` if that is how your Python installation is launched.

## Usage

### Recover a backup

```sh
python3 recover-radtel-channels.py radio-backup.fbin
```

By default, the script creates a directory beside the input file using the backup's name without its extension, followed by `-recovered`. In this example, the output directory is `radio-backup-recovered`.

### Specify an output directory

```sh
python3 recover-radtel-channels.py radio-backup.fbin --output recovered
```

The abbreviated `-o` option is also supported. The destination directory must not already exist.

### Use zone-local channel numbering in separate CSV files

By default, each CSV retains the original global channel numbers (1–990). For example, zone 2 occupies slots 100–198.

To number channels in each individual zone CSV using its original local slot (1–99), run:

```sh
python3 recover-radtel-channels.py radio-backup.fbin \
    -o recovered-local --zone-local-numbering
```

This option does **not** renumber the combined CSV or the Ferrite codeplug. Both always preserve the original global channel numbers. Gaps in the original channel slots remain gaps.

### Command-line options

| Option | Description |
| --- | --- |
| `backup` | Required path to the original stock `.fbin` file. |
| `-o`, `--output DIRECTORY` | Create the recovery files in a new directory of your choice. |
| `--zone-local-numbering` | Use local channel numbers in the individual zone CSVs. |
| `-h`, `--help` | Display command-line usage. |

## Output files

The exact zone filenames depend on the names and populated zones in your backup. A typical recovery directory contains:

```text
recovered/
├── all-channels.csv
├── zone-1-Ham.csv
├── zone-2-GMRS.csv
├── zone-3-Emergency.csv
├── recovered-channels.ferrite
├── recovered-channel-csvs.zip
└── README.txt
```

| File | Purpose |
| --- | --- |
| `all-channels.csv` | CHIRP-format CSV containing every recovered channel, with the original zone identified in the Comment field. |
| `zone-N-NAME.csv` | CHIRP-format CSV corresponding to a populated stock zone. |
| `recovered-channels.ferrite` | Native Ferrite v2 codeplug containing channel and zone records only. |
| `recovered-channel-csvs.zip` | ZIP archive containing the combined and per-zone CSVs and recovery report. |
| `README.txt` | Recovery report, including channel counts, migration limitations, and warnings. |

## Importing into Ferrite Console

### Method 1: Native Ferrite codeplug (preferred)

1. Save a backup of your current Ferrite configuration before making changes.
2. In Ferrite Console, open the generated `recovered-channels.ferrite` codeplug.
3. Review the imported channels, zone assignments, tones, power levels, and transmit frequencies.
4. Resolve any validation errors or warnings before writing the channel configuration to the radio.

The codeplug contains only channels and zones; it is not a full radio configuration or a firmware image.

### Method 2: CHIRP CSV

In Ferrite Console, use **File → Import CHIRP / RepeaterBook…** and select one of the generated CSV files. To retain the original zone organization, import each individual zone CSV into its corresponding zone. The combined CSV is convenient for inspecting or importing the entire channel list, but the standard CHIRP CSV format does not directly encode Ferrite zone membership.

Review the import preview before committing changes. Other versions of Console may present different import options; refer to the [Ferrite user guide](https://ferritefw.dev/manual/) for your version.

## Compatibility and limitations

This utility was developed and tested using a real stock RT-950 Pro backup created by Ferrite Console 0.9.20. It successfully recovered 117 channels across four populated zones. The output was compared against an independent earlier extraction of the same backup.

The script also rejects bad checksums, unsupported backup versions, invalid channel record fields, and non-erased backup markers when present. A successful checksum check establishes file integrity, not compatibility with every possible radio or firmware revision.

**The native codeplug has been structurally validated against the documented Ferrite v2 format, but its import and on-radio operation have not been independently tested in Ferrite Console.** Other Radtel models, clone models, firmware versions, flash sizes, and backups made after installing Ferrite have not been tested. Do not assume they use the same physical flash layout.

The following are important migration considerations:

- Original frequencies and settings are preserved even if they appear unusual. The tool reports detected duplicates, certain receive-only concerns, and repeater-like names with simplex frequencies; warnings are not an exhaustive configuration or safety audit.
- Always verify transmit parameters before programming or using the radio, especially entries intended for reception only.
- The stock channel record does not contain a per-channel tuning step, so the utility selects reasonable defaults. Ferrite squelch, zone scan behavior, and other unspecified settings use defaults.
- The native codeplug maps stock high, middle, and low power levels to the corresponding Ferrite settings, not necessarily identical measured output wattages. CSV power values reflect nominal stock wattages.
- Unsupported stock-specific signaling, scrambler, encryption, FHSS, and similar features are not migrated. Busy lockout is preserved in the native codeplug, not represented by the CSV export.
- Names containing unsupported characters may be normalized to printable ASCII, with warnings and the original decoded name retained in the CSV comment where applicable.
- The additional stock DCS code 645 and nonstandard CTCSS values may not be accepted by all importers.
- APRS is not automatically enabled based on the channel name. Global settings, APRS configuration, VFO settings, calibration, firmware, icons, and other flash contents are not exported.

The original `.fbin` backup should be retained separately. These exports are not replacements for your original full-radio backup.

## Technical details

The `.fbin` file is a ZIP archive. The utility reads `manifest.json` and `spi.bin` and verifies the declared image size and checksums before examining the stock channel table.

| SPI flash offset | Contents |
| --- | --- |
| `0x0000–0x7BBF` | 990 stock channel records, each 32 bytes long. |
| `0xC000–0xC09F` | Ten zone-name records, each 16 bytes long. |

The stock frequency fields use little-endian BCD in 10 Hz units. The script converts the records to standard CHIRP representations and Ferrite's documented binary channel and zone records, packaging the latter into a ZIP-based `.ferrite` codeplug.

## References and acknowledgments

This independent utility builds on existing documentation and reverse-engineering work. It is not an official Ferrite or Radtel utility.

- [Ferrite Firmware](https://github.com/FerriteFW/ferrite) and [Ferrite Console](https://github.com/FerriteFW/console).
- [Ferrite backup documentation](https://github.com/FerriteFW/docs/blob/main/manual/02-backups.md).
- [Ferrite native codeplug format](https://ferritefw.dev/dev/codeplug/).
- [Radtel RT-950 Pro protocol and memory map](https://github.com/michael-muir/radtel-rt950pro-chirp-driver/blob/main/docs/memory_map.md), documenting the reverse-engineered stock channel layout.
- [CHIRP](https://github.com/kk7ds/chirp), for the standard DCS code list and channel data conventions.

