/* Reads an NSRL RDSv3 SQLite database from standard input and writes the SHA-256 of every file row, 32 raw bytes
   each, to 256 files named by the first byte: FOLDER/00 to FOLDER/ff.

   The database is about 180 GB unpacked and its zip cannot be queried, so the rows are read as the zip is unpacked.
   In every row of the FILE table the columns sha256, sha1, md5 and crc32 come first and stand side by side: 144 hex
   characters in a row, straight after the row's header. The header gives the lengths of the first four (64, 40, 32 and
   8 characters: the bytes 81 0D 5D 4D 1D) and then at most six small numbers, none of which is a hex character. A long
   file name made of hex characters has no such header before it and is not taken. The caller checks the number of different hashes against the number NIST publishes. */
#include <stdio.h>
#include <stdlib.h>

#define RUN 144
static unsigned char in[1 << 22], run[64];
static signed char value[256];

static int is_row(unsigned __int128 before) {  /* the 16 bytes before the run */
    for (int after = 3; after <= 6; after++)
        if (((before >> (8 * after)) & 0xFFFFFFFFFFULL) == 0x810D5D4D1DULL) return 1;
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    FILE *out[256];
    char path[4096];
    for (int i = 0; i < 256; i++) {
        snprintf(path, sizeof path, "%s/%02x", argv[1], i);
        if (!(out[i] = fopen(path, "wb"))) { perror(path); return 1; }
        value[i] = -1;
    }
    for (int i = 0; i < 10; i++) value['0' + i] = i;
    for (int i = 0; i < 6; i++) value['A' + i] = value['a' + i] = 10 + i;
    unsigned __int128 last = 0, before = 0;
    size_t got, length = 0, rows = 0;
    while ((got = fread(in, 1, sizeof in, stdin)) > 0)
        for (size_t i = 0; i < got; i++) {
            signed char v = value[in[i]];
            if (v < 0) { length = 0; last = last << 8 | in[i]; continue; }
            if (length == 0) before = last;
            last = last << 8 | in[i];
            if (length < 64) run[length] = v;
            if (++length == RUN && is_row(before)) {
                unsigned char hash[32];
                for (int k = 0; k < 32; k++) hash[k] = run[2 * k] << 4 | run[2 * k + 1];
                if (fwrite(hash, 32, 1, out[hash[0]]) != 1) { perror("write"); return 1; }
                rows++;
            }
        }
    if (ferror(stdin)) { perror("read"); return 1; }
    for (int i = 0; i < 256; i++) if (fclose(out[i])) { perror("close"); return 1; }
    printf("%zu\n", rows);
    return 0;
}
