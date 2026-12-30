/*
 * sync_ipod — Copia audio al iPod Nano 6G y escribe la DB con libgpod.
 *
 * El Nano 6G exige iTunesCDB firmado con hashAB (libhashab.so en
 * /usr/lib/libgpod/) y SysInfoExtended real (plist USB). itdb_write() genera
 * CDB + sqlite en iTunes Library.itlp/ + ArtworkDB. HashInfo es opcional si
 * libhashab está instalado. NUNCA usar itdb_write_file para el CDB.
 *
 * Uso:
 *   sync_ipod --mount PATH --source DIR [opciones]
 *   sync_ipod --mount PATH --manifest FILE [opciones]
 *   sync_ipod --mount PATH --init-only [--replace]
 *
 * Docs: Docs/04-Arquitectura-iPod.md, Docs/05-Arquitectura-herramienta.md
 */

#include <gpod/itdb.h>
#include <glib.h>
#include <glib/gstdio.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

typedef struct {
    gchar *mount;
    gchar *source;
    gchar *manifest;
    gchar *playlist_name;
    gchar *device_name;
    gchar *model;
    gchar *firewire_guid;
    gchar *serial;
    gchar *collabs;
    gboolean replace;
    gboolean init_only;
} Options;

/* --collabs artists: añade alias por colaborador (ver add_artist_alias). */
static gboolean alias_collabs = FALSE;

static void print_usage(void) {
    fprintf(stderr,
            "Uso: sync_ipod --mount PATH [--source DIR] [opciones]\n"
            "  --mount PATH           Punto de montaje del iPod\n"
            "  --source DIR           Carpeta con archivos .m4a/.mp3\n"
            "  --manifest FILE        TSV: path\\ttitle\\tartists\\talbum\\talbumartist\\tgenre\\tms\\ttrack_nr\\tartwork\n"
            "                         (artists = nombres unidos con '|'; p.ej. Bad Bunny|JHAYCO)\n"
            "  --playlist-name NAME   Playlist personalizada (default: Playlist)\n"
            "  --device-name NAME     Nombre MPL / dispositivo (default: IPOD)\n"
            "  --model STR            ModelNumStr (default: MC525)\n"
            "  --firewire-guid HEX    FirewireGuid (opcional si existe en SysInfo)\n"
            "  --serial STR           SerialNum (opcional si existe en SysInfo)\n"
            "  --collabs MODE         artists = colaboración bajo cada artista\n"
            "                         none    = solo el artista principal (default)\n"
            "  --replace              Ignora DB existente y crea una limpia\n"
            "  --init-only            Solo crea/reescribe DB vacía (sin copiar)\n");
}

static gboolean parse_args(int argc, char **argv, Options *opt, GError **error) {
    opt->mount = NULL;
    opt->source = NULL;
    opt->manifest = NULL;
    opt->playlist_name = g_strdup("Playlist");
    opt->device_name = g_strdup("IPOD");
    opt->model = g_strdup("MC525");
    opt->firewire_guid = NULL;
    opt->serial = NULL;
    opt->collabs = g_strdup("none");
    opt->replace = FALSE;
    opt->init_only = FALSE;

    for (int i = 1; i < argc; i++) {
        if (g_strcmp0(argv[i], "--mount") == 0 && i + 1 < argc) {
            g_free(opt->mount);
            opt->mount = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--source") == 0 && i + 1 < argc) {
            g_free(opt->source);
            opt->source = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--manifest") == 0 && i + 1 < argc) {
            g_free(opt->manifest);
            opt->manifest = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--playlist-name") == 0 && i + 1 < argc) {
            g_free(opt->playlist_name);
            opt->playlist_name = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--device-name") == 0 && i + 1 < argc) {
            g_free(opt->device_name);
            opt->device_name = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--model") == 0 && i + 1 < argc) {
            g_free(opt->model);
            opt->model = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--firewire-guid") == 0 && i + 1 < argc) {
            g_free(opt->firewire_guid);
            opt->firewire_guid = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--serial") == 0 && i + 1 < argc) {
            g_free(opt->serial);
            opt->serial = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--collabs") == 0 && i + 1 < argc) {
            g_free(opt->collabs);
            opt->collabs = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--replace") == 0) {
            opt->replace = TRUE;
        } else if (g_strcmp0(argv[i], "--init-only") == 0) {
            opt->init_only = TRUE;
        } else if (g_strcmp0(argv[i], "--help") == 0 || g_strcmp0(argv[i], "-h") == 0) {
            print_usage();
            exit(0);
        } else {
            g_set_error(error, G_FILE_ERROR, G_FILE_ERROR_FAILED,
                        "Argumento desconocido: %s", argv[i]);
            return FALSE;
        }
    }

    if (!opt->mount) {
        g_set_error(error, G_FILE_ERROR, G_FILE_ERROR_FAILED, "Falta --mount");
        return FALSE;
    }
    if (!opt->init_only && !opt->source && !opt->manifest) {
        g_set_error(error, G_FILE_ERROR, G_FILE_ERROR_FAILED,
                    "Falta --source o --manifest (o usa --init-only)");
        return FALSE;
    }
    return TRUE;
}

static void free_options(Options *opt) {
    g_free(opt->mount);
    g_free(opt->source);
    g_free(opt->manifest);
    g_free(opt->playlist_name);
    g_free(opt->device_name);
    g_free(opt->model);
    g_free(opt->firewire_guid);
    g_free(opt->serial);
    g_free(opt->collabs);
}

static void ensure_music_folders(const char *mount) {
    for (int i = 0; i < 50; i++) {
        gchar *path = g_strdup_printf("%s/iPod_Control/Music/F%02d", mount, i);
        g_mkdir_with_parents(path, 0755);
        g_free(path);
    }
    gchar *itunes = g_strdup_printf("%s/iPod_Control/iTunes", mount);
    g_mkdir_with_parents(itunes, 0755);
    g_free(itunes);
}

static void apply_sysinfo(Itdb_iTunesDB *db, const Options *opt) {
    if (opt->model && opt->model[0] != '\0') {
        itdb_device_set_sysinfo(db->device, "ModelNumStr", opt->model);
    }
    if (opt->firewire_guid && opt->firewire_guid[0] != '\0') {
        itdb_device_set_sysinfo(db->device, "FirewireGuid", opt->firewire_guid);
    }
    if (opt->serial && opt->serial[0] != '\0') {
        itdb_device_set_sysinfo(db->device, "SerialNum", opt->serial);
    }
    /* Re-read SysInfo/SysInfoExtended/HashInfo from disk if present */
    itdb_device_read_sysinfo(db->device);
}

static gboolean has_hashinfo(const char *mount) {
    gchar *path = g_build_filename(mount, "iPod_Control", "Device", "HashInfo", NULL);
    gboolean ok = g_file_test(path, G_FILE_TEST_IS_REGULAR);
    g_free(path);
    return ok;
}

static Itdb_Playlist *ensure_mpl(Itdb_iTunesDB *db, const char *name) {
    /* No llamar itdb_playlist_mpl() con playlists vacía: hace g_return assert */
    if (db->playlists) {
        Itdb_Playlist *existing = itdb_playlist_mpl(db);
        if (existing) {
            return existing;
        }
        for (GList *l = db->playlists; l; l = l->next) {
            Itdb_Playlist *pl = (Itdb_Playlist *)l->data;
            if (itdb_playlist_is_mpl(pl)) {
                return pl;
            }
        }
    }
    Itdb_Playlist *mpl = itdb_playlist_new(name, FALSE);
    itdb_playlist_set_mpl(mpl);
    itdb_playlist_add(db, mpl, 0);
    return mpl;
}

static Itdb_Playlist *ensure_named_playlist(Itdb_iTunesDB *db, const char *name) {
    for (GList *l = db->playlists; l; l = l->next) {
        Itdb_Playlist *pl = (Itdb_Playlist *)l->data;
        if (!itdb_playlist_is_mpl(pl) && g_strcmp0(pl->name, name) == 0) {
            return pl;
        }
    }
    Itdb_Playlist *pl = itdb_playlist_new(name, FALSE);
    itdb_playlist_add(db, pl, -1);
    return pl;
}

/* "01 - Artista - Título.m4a" → artist/title; si no coincide, title = stem */
static void guess_from_filename(const char *path, gchar **title, gchar **artist) {
    gchar *base = g_path_get_basename(path);
    gchar *dot = strrchr(base, '.');
    if (dot) {
        *dot = '\0';
    }
    const char *p = base;
    while (g_ascii_isdigit(*p)) {
        p++;
    }
    if (p > base && strncmp(p, " - ", 3) == 0) {
        p += 3;
    } else {
        p = base;
    }
    const char *sep = strstr(p, " - ");
    if (sep) {
        *artist = g_strndup(p, sep - p);
        *title = g_strdup(sep + 3);
    } else {
        *artist = NULL;
        *title = g_strdup(p);
    }
    g_free(base);
}

/* Parte "Bad Bunny|JHAYCO" (manifest) o "A, B & C" (filename). No parte " Y ". */
static gchar **split_artists(const char *artists, guint *out_n) {
    if (!artists || !*artists) {
        *out_n = 0;
        return NULL;
    }

    GPtrArray *list = g_ptr_array_new_with_free_func(g_free);
    gchar *work = g_strdup(artists);
    /* Unifica separadores a '|' sin romper "Jowell Y Randy". */
    for (gchar *p = work; *p; p++) {
        if (*p == '|') {
            continue;
        }
        if (*p == ',') {
            *p = '|';
            continue;
        }
        if (*p == '&' && (p == work || g_ascii_isspace(p[-1])) &&
            g_ascii_isspace(p[1])) {
            *p = '|';
        }
    }

    gchar **parts = g_strsplit(work, "|", -1);
    g_free(work);
    for (gchar **p = parts; *p; p++) {
        g_strstrip(*p);
        if (!**p) {
            continue;
        }
        gboolean dup = FALSE;
        for (guint i = 0; i < list->len; i++) {
            if (g_ascii_strcasecmp((const char *)list->pdata[i], *p) == 0) {
                dup = TRUE;
                break;
            }
        }
        if (!dup) {
            g_ptr_array_add(list, g_strdup(*p));
        }
    }
    g_strfreev(parts);

    *out_n = list->len;
    if (list->len == 0) {
        g_ptr_array_free(list, TRUE);
        return NULL;
    }
    g_ptr_array_add(list, NULL);
    return (gchar **)g_ptr_array_free(list, FALSE);
}

static gboolean same_ci(const char *a, const char *b) {
    if (!a || !b) {
        return FALSE;
    }
    gchar *ca = g_utf8_casefold(a, -1);
    gchar *cb = g_utf8_casefold(b, -1);
    gboolean eq = g_strcmp0(ca, cb) == 0;
    g_free(ca);
    g_free(cb);
    return eq;
}

static Itdb_Track *find_track(Itdb_iTunesDB *db, const char *title,
                              const char *artist) {
    if (!title || !*title || !artist || !*artist) {
        return NULL;
    }
    for (GList *l = db->tracks; l; l = l->next) {
        Itdb_Track *t = (Itdb_Track *)l->data;
        if (same_ci(t->title, title) && same_ci(t->artist, artist)) {
            return t;
        }
    }
    return NULL;
}

static gboolean track_in_playlist(Itdb_Playlist *pl, Itdb_Track *track) {
    if (!pl || !track) {
        return FALSE;
    }
    for (GList *l = pl->members; l; l = l->next) {
        if (l->data == track) {
            return TRUE;
        }
    }
    return FALSE;
}

static void wipe_artwork_dir(const char *mount) {
    gchar *art = g_build_filename(mount, "iPod_Control", "Artwork", NULL);
    g_mkdir_with_parents(art, 0755);
    GDir *dir = g_dir_open(art, 0, NULL);
    if (dir) {
        const gchar *name;
        while ((name = g_dir_read_name(dir)) != NULL) {
            gchar *path = g_build_filename(art, name, NULL);
            g_unlink(path);
            g_free(path);
        }
        g_dir_close(dir);
    }
    g_free(art);
}

/* Extrae portada del audio a memoria (JPEG). NULL si no hay cover usable. */
static GBytes *extract_cover_bytes(const char *audio) {
    const char *cache_dir = "/tmp/ipod_cover_cache";
    g_mkdir_with_parents(cache_dir, 0755);

    gchar *bname = g_path_get_basename(audio);
    gchar *cached_jpg = g_strdup_printf("%s/%s.jpg", cache_dir, bname);
    g_free(bname);

    gchar *data = NULL;
    gsize len = 0;
    if (g_file_get_contents(cached_jpg, &data, &len, NULL) && len >= 2000 &&
        (guchar)data[0] == 0xFF && (guchar)data[1] == 0xD8) {
        g_free(cached_jpg);
        return g_bytes_new_take(data, len);
    }
    g_free(data);

    gchar *argv[] = {
        "ffmpeg", "-y", "-v", "error", "-i", (gchar *)audio,
        "-an", "-frames:v", "1", cached_jpg, NULL
    };
    gint status = 0;
    GError *err = NULL;
    if (!g_spawn_sync(NULL, argv, NULL,
                      G_SPAWN_SEARCH_PATH | G_SPAWN_STDOUT_TO_DEV_NULL |
                          G_SPAWN_STDERR_TO_DEV_NULL,
                      NULL, NULL, NULL, NULL, &status, &err)) {
        if (err) {
            g_error_free(err);
        }
        g_unlink(cached_jpg);
        g_free(cached_jpg);
        return NULL;
    }
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        g_unlink(cached_jpg);
        g_free(cached_jpg);
        return NULL;
    }

    data = NULL;
    len = 0;
    if (!g_file_get_contents(cached_jpg, &data, &len, NULL) || len < 2000 ||
        (guchar)data[0] != 0xFF || (guchar)data[1] != 0xD8) {
        g_free(data);
        g_unlink(cached_jpg);
        g_free(cached_jpg);
        return NULL;
    }
    g_free(cached_jpg);
    return g_bytes_new_take(data, len);
}

/*
 * Regenera portadas ANTES de itdb_write al anexar playlists.
 * Usa set_thumbnails_from_data (bytes en memoria, un JPEG por archivo físico)
 * — el rebuild anterior borraba los JPG temp antes del write y/o reutilizaba
 * mal ArtworkDB, dejando UNA portada fea en todas las canciones.
 */
static void rebuild_all_artwork(Itdb_iTunesDB *db) {
    const gchar *mount = itdb_get_mountpoint(db);
    if (!mount) {
        return;
    }

    guint n_tracks = g_list_length(db->tracks);
    if (n_tracks == 0) {
        return;
    }

    fprintf(stdout, "REBUILD artwork for %u tracks…\n", n_tracks);
    fflush(stdout);

    for (GList *l = db->tracks; l; l = l->next) {
        itdb_track_remove_thumbnails((Itdb_Track *)l->data);
    }
    wipe_artwork_dir(mount);

    /* path_en_ipod → GBytes JPEG (una vez por archivo físico) */
    GHashTable *covers =
        g_hash_table_new_full(g_str_hash, g_str_equal, g_free,
                              (GDestroyNotify)g_bytes_unref);
    guint ok = 0;
    guint fail = 0;

    for (GList *l = db->tracks; l; l = l->next) {
        Itdb_Track *track = (Itdb_Track *)l->data;
        if (!track->ipod_path || !*track->ipod_path) {
            continue;
        }
        gchar *abspath = itdb_filename_on_ipod(track);
        if (!abspath || !g_file_test(abspath, G_FILE_TEST_IS_REGULAR)) {
            g_free(abspath);
            fail++;
            continue;
        }

        GBytes *bytes = (GBytes *)g_hash_table_lookup(covers, abspath);
        if (!bytes) {
            bytes = extract_cover_bytes(abspath);
            if (!bytes) {
                g_free(abspath);
                fail++;
                continue;
            }
            g_hash_table_insert(covers, g_strdup(abspath), bytes);
        }

        gsize len = 0;
        const guchar *data = g_bytes_get_data(bytes, &len);
        if (itdb_track_set_thumbnails_from_data(track, data, len)) {
            ok++;
        } else {
            fail++;
        }
        g_free(abspath);
    }

    fprintf(stdout, "REBUILD artwork done set=%u fail=%u unique_files=%u\n", ok,
            fail, g_hash_table_size(covers));
    fflush(stdout);

    /* Los bytes siguen vivos hasta destroy; itdb_write ya copió a ArtworkDB. */
    g_hash_table_destroy(covers);
}

/* Misma pista en disco, otro artista: aparece en Artists sin re-copiar el archivo.
 * Sin álbum ni número de pista: así el álbum real no lista la canción una vez
 * por colaborador. Solo va al MPL, no a la playlist custom. */
static void add_artist_alias(Itdb_iTunesDB *db, Itdb_Playlist *mpl,
                             Itdb_Track *primary, const char *artist,
                             const char *artwork) {
    Itdb_Track *existing = find_track(db, primary->title, artist);
    if (existing) {
        if (artwork && *artwork && g_file_test(artwork, G_FILE_TEST_IS_REGULAR)) {
            itdb_track_remove_thumbnails(existing);
            itdb_track_set_thumbnails(existing, artwork);
        }
        if (!track_in_playlist(mpl, existing)) {
            itdb_playlist_add_track(mpl, existing, -1);
        }
        fprintf(stdout, "ALIAS-EXISTS %s | %s\n", artist,
                existing->title ? existing->title : "?");
        fflush(stdout);
        return;
    }
    Itdb_Track *track = itdb_track_new();
    itdb_track_add(db, track, -1);

    track->title = g_strdup(primary->title ? primary->title : "");
    track->artist = g_strdup(artist);
    if (primary->genre) {
        track->genre = g_strdup(primary->genre);
    }
    track->tracklen = primary->tracklen;
    track->mediatype = primary->mediatype;
    track->size = primary->size;
    if (primary->filetype) {
        track->filetype = g_strdup(primary->filetype);
    }
    if (primary->ipod_path) {
        track->ipod_path = g_strdup(primary->ipod_path);
    }
    track->transferred = TRUE;

    if (artwork && *artwork && g_file_test(artwork, G_FILE_TEST_IS_REGULAR)) {
        itdb_track_set_thumbnails(track, artwork);
    }

    itdb_playlist_add_track(mpl, track, -1);
    fprintf(stdout, "ALIAS %s | %s\n", artist,
            track->title ? track->title : "?");
    fflush(stdout);
}

static gboolean add_one_track(Itdb_iTunesDB *db, Itdb_Playlist *mpl,
                              Itdb_Playlist *playlist, const char *path,
                              const char *title, const char *artists,
                              const char *album, const char *albumartist,
                              const char *genre, gint tracklen_ms, gint track_nr,
                              const char *artwork) {
    gchar *g_title = NULL;
    gchar *g_artist = NULL;
    if (!title || !*title) {
        guess_from_filename(path, &g_title, &g_artist);
        title = g_title;
        if (!artists || !*artists) {
            artists = g_artist;
        }
    }

    guint n_artists = 0;
    gchar **artist_list = split_artists(artists, &n_artists);
    const char *primary_artist =
        (n_artists > 0 && artist_list[0] && *artist_list[0]) ? artist_list[0]
                                                             : artists;

    /* Dedupe: re-sync de la misma carpeta no debe volver a copiar. */
    Itdb_Track *existing =
        find_track(db, title ? title : "", primary_artist ? primary_artist : "");
    if (existing && existing->ipod_path && *existing->ipod_path) {
        if (album && *album) {
            g_free(existing->album);
            existing->album = g_strdup(album);
        }
        if (albumartist && *albumartist) {
            g_free(existing->albumartist);
            existing->albumartist = g_strdup(albumartist);
        } else if (primary_artist && *primary_artist && !existing->albumartist) {
            existing->albumartist = g_strdup(primary_artist);
        }
        if (genre && *genre) {
            g_free(existing->genre);
            existing->genre = g_strdup(genre);
        }
        if (tracklen_ms > 0) {
            existing->tracklen = tracklen_ms;
        }
        if (artwork && *artwork && g_file_test(artwork, G_FILE_TEST_IS_REGULAR)) {
            itdb_track_remove_thumbnails(existing);
            itdb_track_set_thumbnails(existing, artwork);
        }
        if (!track_in_playlist(mpl, existing)) {
            itdb_playlist_add_track(mpl, existing, -1);
        }
        if (!track_in_playlist(playlist, existing)) {
            itdb_playlist_add_track(playlist, existing, -1);
        }
        fprintf(stdout, "SKIP-EXISTS %s | %s — %s\n", path,
                existing->artist ? existing->artist : "?",
                existing->title ? existing->title : "?");
        fflush(stdout);
        if (alias_collabs) {
            for (guint i = 1; i < n_artists; i++) {
                if (artist_list[i] && *artist_list[i]) {
                    add_artist_alias(db, mpl, existing, artist_list[i], artwork);
                }
            }
        }
        g_strfreev(artist_list);
        g_free(g_title);
        g_free(g_artist);
        return TRUE;
    }

    Itdb_Track *track = itdb_track_new();
    itdb_track_add(db, track, -1);

    track->title = g_strdup(title ? title : "");
    if (primary_artist && *primary_artist) {
        track->artist = g_strdup(primary_artist);
    }
    if (album && *album) {
        track->album = g_strdup(album);
    }
    if (albumartist && *albumartist) {
        track->albumartist = g_strdup(albumartist);
    } else if (primary_artist && *primary_artist) {
        /* Sin albumartist el Nano parte el mismo álbum por cada crédito distinto. */
        track->albumartist = g_strdup(primary_artist);
    }
    if (genre && *genre) {
        track->genre = g_strdup(genre);
    }
    if (tracklen_ms > 0) {
        track->tracklen = tracklen_ms;
    }
    if (track_nr > 0) {
        track->track_nr = track_nr;
    }
    track->mediatype = ITDB_MEDIATYPE_AUDIO;

    if (artwork && *artwork && g_file_test(artwork, G_FILE_TEST_IS_REGULAR)) {
        if (!itdb_track_set_thumbnails(track, artwork)) {
            fprintf(stderr, "WARN sin portada para %s\n", path);
        }
    }

    g_free(g_title);
    g_free(g_artist);

    GError *cp_err = NULL;
    if (itdb_cp_track_to_ipod(track, path, &cp_err)) {
        itdb_playlist_add_track(mpl, track, -1);
        itdb_playlist_add_track(playlist, track, -1);
        fprintf(stdout, "COPIED %s | %s — %s\n", path,
                track->artist ? track->artist : "?", track->title);
        fflush(stdout);

        /* Colaboraciones: misma pista bajo cada artista restante. */
        if (alias_collabs) {
            for (guint i = 1; i < n_artists; i++) {
                if (artist_list[i] && *artist_list[i]) {
                    add_artist_alias(db, mpl, track, artist_list[i], artwork);
                }
            }
        }
        g_strfreev(artist_list);
        return TRUE;
    }
    fprintf(stderr, "FAIL %s: %s\n", path,
            cp_err ? cp_err->message : "error desconocido");
    if (cp_err) {
        g_error_free(cp_err);
    }
    g_strfreev(artist_list);
    itdb_track_remove(track);
    return FALSE;
}

static gboolean is_audio_file(const char *name) {
    return g_str_has_suffix(name, ".m4a") || g_str_has_suffix(name, ".M4A") ||
           g_str_has_suffix(name, ".mp3") || g_str_has_suffix(name, ".MP3") ||
           g_str_has_suffix(name, ".aac") || g_str_has_suffix(name, ".AAC");
}

static int copy_from_manifest(Itdb_iTunesDB *db, Itdb_Playlist *mpl,
                              Itdb_Playlist *playlist, const char *manifest) {
    gchar *contents = NULL;
    if (!g_file_get_contents(manifest, &contents, NULL, NULL)) {
        fprintf(stderr, "ERROR: no se pudo leer manifest: %s\n", manifest);
        return -1;
    }
    int ok = 0;
    int fail = 0;
    gchar **lines = g_strsplit(contents, "\n", -1);
    for (gchar **l = lines; *l; l++) {
        if (!**l) {
            continue;
        }
        /* 9 columnas: path title artists album albumartist genre ms nr artwork */
        gchar **f = g_strsplit(*l, "\t", 9);
        guint n = g_strv_length(f);
        if (n >= 1 && f[0][0]) {
            const char *title = n > 1 ? f[1] : NULL;
            const char *artists = n > 2 ? f[2] : NULL;
            const char *album = n > 3 ? f[3] : NULL;
            const char *albumartist = n > 4 ? f[4] : NULL;
            const char *genre = n > 5 ? f[5] : NULL;
            gint ms = n > 6 ? atoi(f[6]) : 0;
            gint nr = n > 7 ? atoi(f[7]) : 0;
            const char *artwork = n > 8 ? f[8] : NULL;
            if (add_one_track(db, mpl, playlist, f[0], title, artists, album,
                              albumartist, genre, ms, nr, artwork)) {
                ok++;
            } else {
                fail++;
            }
        }
        g_strfreev(f);
    }
    g_strfreev(lines);
    g_free(contents);
    fprintf(stdout, "SUMMARY copied=%d failed=%d\n", ok, fail);
    fflush(stdout);
    return fail > 0 && ok == 0 ? -1 : ok;
}

static int copy_tracks(Itdb_iTunesDB *db, Itdb_Playlist *mpl, Itdb_Playlist *playlist,
                       const char *source_dir) {
    GDir *dir = g_dir_open(source_dir, 0, NULL);
    if (!dir) {
        fprintf(stderr, "ERROR: no se pudo abrir source: %s\n", source_dir);
        return -1;
    }

    int ok = 0;
    int fail = 0;
    const gchar *filename;
    while ((filename = g_dir_read_name(dir))) {
        if (!is_audio_file(filename)) {
            continue;
        }
        gchar *full_path = g_build_filename(source_dir, filename, NULL);
        if (add_one_track(db, mpl, playlist, full_path, NULL, NULL, NULL, NULL,
                          NULL, 0, 0, NULL)) {
            ok++;
        } else {
            fail++;
        }
        g_free(full_path);
    }
    g_dir_close(dir);

    fprintf(stdout, "SUMMARY copied=%d failed=%d\n", ok, fail);
    fflush(stdout);
    return fail > 0 && ok == 0 ? -1 : ok;
}

static void report_db_files(const char *mount) {
    gchar *db = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesDB", NULL);
    gchar *cdb = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesCDB", NULL);
    gchar *hash = g_build_filename(mount, "iPod_Control", "Device", "HashInfo", NULL);

    for (int i = 0; i < 3; i++) {
        const char *p = (i == 0) ? db : (i == 1) ? cdb : hash;
        if (g_file_test(p, G_FILE_TEST_IS_REGULAR)) {
            GStatBuf st;
            if (g_stat(p, &st) == 0) {
                fprintf(stdout, "FILE %s size=%ld\n", p, (long)st.st_size);
            }
        } else {
            fprintf(stdout, "FILE %s MISSING\n", p);
        }
    }
    g_free(db);
    g_free(cdb);
    g_free(hash);
    fflush(stdout);
}

/* El CDB del Nano 6G lo escribe itdb_write() con hashAB (requiere
 * /usr/lib/libgpod/libhashab.so). Solo avisamos si quedó desfasado. */
static void warn_if_cdb_stale(const char *mount) {
    gchar *db = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesDB", NULL);
    gchar *cdb = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesCDB", NULL);
    GStatBuf st_db, st_cdb;

    if (g_stat(db, &st_db) == 0) {
        if (!g_file_test(cdb, G_FILE_TEST_IS_REGULAR) ||
            (g_stat(cdb, &st_cdb) == 0 && st_cdb.st_mtime < st_db.st_mtime)) {
            fprintf(stderr,
                    "WARN: iTunesCDB ausente o más viejo que iTunesDB.\n"
                    "      Verifica que /usr/lib/libgpod/libhashab.so esté instalado\n"
                    "      (paquete AUR libhashab-git) para que libgpod firme el CDB.\n");
        }
    }
    g_free(db);
    g_free(cdb);
}

int main(int argc, char **argv) {
    Options opt;
    GError *error = NULL;

    if (!parse_args(argc, argv, &opt, &error)) {
        fprintf(stderr, "ERROR: %s\n", error->message);
        g_error_free(error);
        print_usage();
        free_options(&opt);
        return 2;
    }

    alias_collabs = g_strcmp0(opt.collabs, "none") != 0;

    if (access(opt.mount, W_OK) != 0) {
        fprintf(stderr, "ERROR: mount no escribible: %s\n", opt.mount);
        free_options(&opt);
        return 3;
    }

    ensure_music_folders(opt.mount);

    if (!has_hashinfo(opt.mount) &&
        !g_file_test("/usr/lib/libgpod/libhashab.so", G_FILE_TEST_IS_REGULAR)) {
        fprintf(stderr,
                "WARN: no hay HashInfo ni libhashab instalado.\n"
                "      El Nano 6G necesita libhashab.so (AUR: libhashab-git)\n"
                "      para firmar la base con hashAB.\n");
    }

    Itdb_iTunesDB *db = NULL;
    if (!opt.replace) {
        GError *parse_err = NULL;
        db = itdb_parse(opt.mount, &parse_err);
        if (!db) {
            if (parse_err) {
                fprintf(stderr, "WARN: no se pudo parsear DB existente: %s\n",
                        parse_err->message);
                g_error_free(parse_err);
            }
        } else {
            fprintf(stdout, "PARSED existing DB tracks=%u\n",
                    g_list_length(db->tracks));
            fflush(stdout);
            /* Parsing a valid iTunes DB extracts HashInfo if missing */
            if (has_hashinfo(opt.mount)) {
                fprintf(stdout, "OK HashInfo presente tras parse\n");
                fflush(stdout);
            }
        }
    }

    if (!db) {
        db = itdb_new();
        itdb_set_mountpoint(db, opt.mount);
    } else {
        itdb_set_mountpoint(db, opt.mount);
    }

    apply_sysinfo(db, &opt);

    Itdb_Playlist *mpl = ensure_mpl(db, opt.device_name);
    if (!mpl) {
        itdb_free(db);
        free_options(&opt);
        return 6;
    }
    Itdb_Playlist *playlist = ensure_named_playlist(db, opt.playlist_name);

    int copied = 0;
    if (!opt.init_only) {
        if (opt.manifest) {
            copied = copy_from_manifest(db, mpl, playlist, opt.manifest);
        } else {
            copied = copy_tracks(db, mpl, playlist, opt.source);
        }
        if (copied < 0) {
            itdb_free(db);
            free_options(&opt);
            return 4;
        }
    }

    /* Siempre regenerar portadas antes de escribir: evita ArtworkDB corrupto
     * al anexar playlist 2 (las covers de playlist 1 quedaban rotas/cruzadas). */
    if (!opt.init_only) {
        rebuild_all_artwork(db);
    }

    error = NULL;
    /* itdb_write escribe iTunesDB / iTunesCDB / sqlite según el modelo */
    if (!itdb_write(db, &error)) {
        fprintf(stderr, "ERROR escribiendo DB: %s\n",
                error ? error->message : "desconocido");
        if (error && strstr(error->message, "checksum")) {
            fprintf(stderr,
                    "HINT: Conecta el iPod tras una restauración iTunes, deja que\n"
                    "      libgpod lea la DB original (genera HashInfo) y reintenta.\n"
                    "      No borres iPod_Control/Device/HashInfo ni SysInfoExtended.\n");
        }
        if (error) {
            g_error_free(error);
        }
        itdb_free(db);
        free_options(&opt);
        return 5;
    }

    warn_if_cdb_stale(opt.mount);

    report_db_files(opt.mount);
    fprintf(stdout, "DONE tracks_in_db=%u copied_this_run=%d\n",
            g_list_length(db->tracks), copied);
    fflush(stdout);

    itdb_free(db);
    free_options(&opt);
    return 0;
}
