/*
 * sync_ipod — Copia audio al iPod Nano 6G y escribe la DB con libgpod.
 *
 * El Nano 6G requiere HashInfo (extraído de una DB firmada por iTunes) para
 * poder generar checksums hash72 / sqlite .cbk. Sin ese archivo, itdb_write
 * falla con "Unsupported checksum type".
 *
 * Uso:
 *   sync_ipod --mount PATH --source DIR [opciones]
 *   sync_ipod --mount PATH --init-only [--replace]
 */

#include <gpod/itdb.h>
#include <glib.h>
#include <glib/gstdio.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    gchar *mount;
    gchar *source;
    gchar *playlist_name;
    gchar *device_name;
    gchar *model;
    gchar *firewire_guid;
    gchar *serial;
    gboolean replace;
    gboolean init_only;
} Options;

static void print_usage(void) {
    fprintf(stderr,
            "Uso: sync_ipod --mount PATH [--source DIR] [opciones]\n"
            "  --mount PATH           Punto de montaje del iPod\n"
            "  --source DIR           Carpeta con archivos .m4a/.mp3\n"
            "  --playlist-name NAME   Playlist personalizada (default: Playlist)\n"
            "  --device-name NAME     Nombre MPL / dispositivo (default: IPOD)\n"
            "  --model STR            ModelNumStr (default: MC525)\n"
            "  --firewire-guid HEX    FirewireGuid (default: 0x000a270020d94f8b)\n"
            "  --serial STR           SerialNum\n"
            "  --replace              Ignora DB existente y crea una limpia\n"
            "  --init-only            Solo crea/reescribe DB vacía (sin copiar)\n");
}

static gboolean parse_args(int argc, char **argv, Options *opt, GError **error) {
    opt->mount = NULL;
    opt->source = NULL;
    opt->playlist_name = g_strdup("Playlist");
    opt->device_name = g_strdup("IPOD");
    opt->model = g_strdup("MC525");
    opt->firewire_guid = g_strdup("0x000a270020d94f8b");
    opt->serial = g_strdup("000A270020D94F8B");
    opt->replace = FALSE;
    opt->init_only = FALSE;

    for (int i = 1; i < argc; i++) {
        if (g_strcmp0(argv[i], "--mount") == 0 && i + 1 < argc) {
            g_free(opt->mount);
            opt->mount = g_strdup(argv[++i]);
        } else if (g_strcmp0(argv[i], "--source") == 0 && i + 1 < argc) {
            g_free(opt->source);
            opt->source = g_strdup(argv[++i]);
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
    if (!opt->init_only && !opt->source) {
        g_set_error(error, G_FILE_ERROR, G_FILE_ERROR_FAILED,
                    "Falta --source (o usa --init-only)");
        return FALSE;
    }
    return TRUE;
}

static void free_options(Options *opt) {
    g_free(opt->mount);
    g_free(opt->source);
    g_free(opt->playlist_name);
    g_free(opt->device_name);
    g_free(opt->model);
    g_free(opt->firewire_guid);
    g_free(opt->serial);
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
    itdb_device_set_sysinfo(db->device, "ModelNumStr", opt->model);
    itdb_device_set_sysinfo(db->device, "FirewireGuid", opt->firewire_guid);
    itdb_device_set_sysinfo(db->device, "SerialNum", opt->serial);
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
        if (!g_str_has_suffix(filename, ".m4a") &&
            !g_str_has_suffix(filename, ".M4A") &&
            !g_str_has_suffix(filename, ".mp3") &&
            !g_str_has_suffix(filename, ".MP3") &&
            !g_str_has_suffix(filename, ".aac") &&
            !g_str_has_suffix(filename, ".AAC")) {
            continue;
        }

        gchar *full_path = g_build_filename(source_dir, filename, NULL);
        Itdb_Track *track = itdb_track_new();
        itdb_track_add(db, track, -1);

        GError *cp_err = NULL;
        if (itdb_cp_track_to_ipod(track, full_path, &cp_err)) {
            itdb_playlist_add_track(mpl, track, -1);
            itdb_playlist_add_track(playlist, track, -1);
            ok++;
            fprintf(stdout, "COPIED %s\n", filename);
            fflush(stdout);
        } else {
            fail++;
            fprintf(stderr, "FAIL %s: %s\n", filename,
                    cp_err ? cp_err->message : "error desconocido");
            if (cp_err) {
                g_error_free(cp_err);
            }
            itdb_track_remove(track);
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

/* Nano 6G ignora iTunesDB si iTunesCDB está vacío/desfasado.
 * Sin HashInfo, itdb_write a veces no regenera el CDB: espejamos el DB. */
static gboolean mirror_db_to_cdb(const char *mount, GError **error) {
    gchar *db = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesDB", NULL);
    gchar *cdb = g_build_filename(mount, "iPod_Control", "iTunes", "iTunesCDB", NULL);
    gboolean ok = TRUE;

    if (!g_file_test(db, G_FILE_TEST_IS_REGULAR)) {
        g_set_error(error, G_FILE_ERROR, G_FILE_ERROR_NOENT, "iTunesDB ausente tras write");
        ok = FALSE;
    } else {
        GStatBuf st_db, st_cdb;
        gboolean need = TRUE;
        if (g_stat(db, &st_db) == 0 && g_file_test(cdb, G_FILE_TEST_IS_REGULAR) &&
            g_stat(cdb, &st_cdb) == 0 && st_db.st_size == st_cdb.st_size &&
            st_cdb.st_mtime >= st_db.st_mtime) {
            need = FALSE;
        }
        if (need) {
            gchar *contents = NULL;
            gsize length = 0;
            if (!g_file_get_contents(db, &contents, &length, error)) {
                ok = FALSE;
            } else if (!g_file_set_contents(cdb, contents, length, error)) {
                ok = FALSE;
            } else {
                fprintf(stdout, "OK mirrored iTunesDB -> iTunesCDB (%zu bytes)\n", (size_t)length);
                fflush(stdout);
            }
            g_free(contents);
        }
    }
    g_free(db);
    g_free(cdb);
    return ok;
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

    if (access(opt.mount, W_OK) != 0) {
        fprintf(stderr, "ERROR: mount no escribible: %s\n", opt.mount);
        free_options(&opt);
        return 3;
    }

    ensure_music_folders(opt.mount);

    if (!has_hashinfo(opt.mount)) {
        fprintf(stderr,
                "WARN: falta iPod_Control/Device/HashInfo.\n"
                "      El Nano 6G necesita este archivo (libgpod lo crea al leer\n"
                "      una iTunesDB/iTunesCDB firmada por iTunes). Sin él, la\n"
                "      escritura puede fallar con 'Unsupported checksum type'.\n"
                "      Solución: restaurar con iTunes una vez, o recuperar HashInfo.\n");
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
        copied = copy_tracks(db, mpl, playlist, opt.source);
        if (copied < 0) {
            itdb_free(db);
            free_options(&opt);
            return 4;
        }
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

    error = NULL;
    if (!mirror_db_to_cdb(opt.mount, &error)) {
        fprintf(stderr, "ERROR espejando CDB: %s\n",
                error ? error->message : "desconocido");
        if (error) {
            g_error_free(error);
        }
        itdb_free(db);
        free_options(&opt);
        return 5;
    }

    report_db_files(opt.mount);
    fprintf(stdout, "DONE tracks_in_db=%u copied_this_run=%d\n",
            g_list_length(db->tracks), copied);
    fflush(stdout);

    itdb_free(db);
    free_options(&opt);
    return 0;
}
