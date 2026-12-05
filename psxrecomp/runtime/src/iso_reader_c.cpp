/*
 * iso_reader_c.cpp — C wrapper for the C++ ISOReader class
 *
 * Provides iso_open() / iso_read_sector() / iso_close() for use by cdrom.c
 */

#include "iso_reader.h"
#include "mod_runtime.h"
#include "disc_sector_log.h"
#include <atomic>
#include <cstdio>
#include <cstring>

#include "cdrom.h"

extern "C" {

void* iso_open(const char* path) {
    auto* reader = new PS1::ISOReader();
    if (!reader->Open(path)) {
        delete reader;
        return nullptr;
    }
    return reader;
}

/* A mod's sectors in front of the disc image (cdrom_set_sector_source). */
static std::atomic<cdrom_sector_source_fn> s_sector_source{nullptr};

void cdrom_set_sector_source(cdrom_sector_source_fn source) {
    s_sector_source.store(source);
}

static int source_sector(uint32_t lba, uint8_t* raw) {
    cdrom_sector_source_fn source = s_sector_source.load();
    if (!source || !source(lba, raw)) return 0;
    disc_sector_log_read(lba);
    return 1;
}

int iso_read_sector(void* handle, uint32_t lba, uint8_t* buffer, int size) {
    if (!handle) return 0;
    uint8_t raw[2352];
    if (source_sector(lba, raw)) {
        std::memcpy(buffer, raw + 24, 2048);
        return 1;
    }
    auto* reader = static_cast<PS1::ISOReader*>(handle);
    (void)size; /* ReadSector always reads 2048 bytes */
    if (!reader->ReadSector(lba, buffer)) return 0;
    disc_sector_log_read(lba);
    mod_runtime_patch_disc_sector(lba, 0, buffer, 2048);
    return 1;
}

int iso_read_raw_sector(void* handle, uint32_t lba, uint8_t* buffer, int size) {
    if (!handle || size < 2352) return 0;
    if (source_sector(lba, buffer)) return 1;
    auto* reader = static_cast<PS1::ISOReader*>(handle);
    if (!reader->ReadRawSector(lba, buffer)) return 0;
    disc_sector_log_read(lba);
    mod_runtime_patch_disc_sector(lba, 1, buffer, 2352);
    return 1;
}

uint32_t iso_sector_count(void* handle) {
    if (!handle) return 0;
    auto* reader = static_cast<PS1::ISOReader*>(handle);
    return reader->GetSectorCount();
}

/* CD-track TOC accessors (multi-track / CD-DA support). track is 1-based. */
int iso_track_count(void* handle) {
    if (!handle) return 1;
    return static_cast<PS1::ISOReader*>(handle)->TrackCount();
}

uint32_t iso_track_start_lba(void* handle, int track) {
    if (!handle) return 0;
    return static_cast<PS1::ISOReader*>(handle)->TrackStartLBA(track);
}

uint32_t iso_track_pregap_lba(void* handle, int track) {
    auto* reader = static_cast<PS1::ISOReader*>(handle);
    return reader ? reader->TrackPregapLBA(track) : 0;
}

int iso_track_is_audio(void* handle, int track) {
    if (!handle) return 0;
    return static_cast<PS1::ISOReader*>(handle)->TrackIsAudio(track) ? 1 : 0;
}

void iso_close(void* handle) {
    if (!handle) return;
    auto* reader = static_cast<PS1::ISOReader*>(handle);
    disc_sector_log_flush();
    reader->Close();
    delete reader;
}

} /* extern "C" */
